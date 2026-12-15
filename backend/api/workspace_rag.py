"""Retrieval confined to a workspace and an explicit paper selection."""
import re
from collections import Counter
from io import BytesIO

from .paper_generation import generate_paper_answer, GenerationUnavailable
from .retrieval import bm25_scores, get_embedding_model, get_reranker, minmax_normalize
from .workspace_pipeline import ARXIV_ID, arxiv_request
from .workspace_store import WorkspaceError, load, update
from .search_query import equivalent_terms


def selected_papers(state, ids):
    if ids is None:
        return state['papers']
    if not isinstance(ids, list) or len(ids) > 100 or not all(isinstance(i, str) for i in ids):
        raise WorkspaceError('paper_ids must be a list of up to 100 identifiers.')
    available = {p['id']: p for p in state['papers']}
    if any(i not in available for i in ids):
        raise WorkspaceError('A selected paper is not in this workspace.', 404)
    return [available[i] for i in dict.fromkeys(ids)]


def hybrid_rank(question, texts, vectors=None, rerank=True):
    import numpy as np
    if not texts:
        return []
    model = get_embedding_model()
    if vectors is None or len(vectors) != len(texts):
        vectors = model.encode(texts, normalize_embeddings=True, batch_size=32).tolist()
    query = model.encode([question], normalize_embeddings=True)[0]
    dense = np.asarray(vectors) @ query
    lexical = bm25_scores(question, texts)
    combined = [0.55 * d + 0.45 * b for d, b in zip(minmax_normalize(dense.tolist()), minmax_normalize(lexical))]
    indices = sorted(range(len(texts)), key=lambda i: combined[i], reverse=True)[:20 if rerank else len(texts)]
    reranked = None
    if rerank and indices:
        try:
            reranked = get_reranker().predict([(question, texts[i]) for i in indices]).tolist()
        except Exception as exc:
            raise GenerationUnavailable('The reranker is unavailable. Check the model cache and retry.') from exc
        indices = [i for _, i in sorted(zip(reranked, indices), reverse=True)]
    return [{'index': i, 'score': float(combined[i]), 'semantic_score': float(dense[i]),
             'lexical_score': float(lexical[i])} for i in indices]


def refine(state, question):
    # Domain aliases here support follow-up phrasing; this never contacts arXiv.
    focus = re.sub(r'\b(show|find|me|papers?|related|about|only|the|which|are|to|on|please|research|using|for|with|in|that|is|a|an|i|want|similar|topics?|having|of)\b', ' ', question.lower())
    focus = ' '.join(focus.split())
    if not focus:
        raise WorkspaceError('Please include the topic to filter by.')
    concepts = focus.replace('machine learning', 'ml').replace('large language models', 'llm').replace('large language model', 'llm')
    terms = [term for term in re.findall(r'[a-z0-9]+', concepts) if term not in {'and', 'or'}]
    if not terms:
        raise WorkspaceError('Please include the topic to filter by.')
    aliases = {'cancer': ['cancer', 'oncology', 'tumor', 'tumour', 'neoplasm', 'carcinoma'],
               'medical': ['medical', 'medicine', 'clinical', 'oncology', 'cancer', 'diagnosis']}
    groups = [aliases.get(term, equivalent_terms(term)) for term in terms]
    expanded = ' '.join(alias for group in groups for alias in group)
    papers = state['papers']
    texts = [p['title'] + '. ' + p['abstract'] for p in papers]
    # No reranking needed for this interactive filter; raw cosine is not a probability.
    ranks = hybrid_rank(expanded, texts, state.get('vectors'), rerank=False)
    def includes_concepts(text):
        matches = [any(re.search(r'(?<!\w)' + re.escape(alias) + r's?(?!\w)', text.lower())
                       for alias in group) for group in groups]
        return (any if re.search(r'\bor\b', focus) else all)(matches)
    # Compound requests must preserve each concept, not match the broadest word.
    matched = [row for row in ranks if includes_concepts(texts[row['index']]) or
               (row['lexical_score'] == 0 and row['semantic_score'] >= 0.55)]
    ids = [papers[row['index']]['id'] for row in matched]
    return {'paper_ids': ids, 'matches': matched, 'scope': 'current_collection',
            'answer': f'Found {len(ids)} related papers in the current collection.' if ids else
            'No matching papers in the current collection. Start a new search to look beyond it.',
            'external_search_performed': False}


def prepare_document(workspace_id, state, paper_id):
    paper = selected_papers(state, [paper_id])[0]
    cached = state['documents'].get(paper_id)
    if cached and cached['status'] == 'ready':
        return cached
    if len(state['documents']) >= 5 and paper_id not in state['documents']:
        raise WorkspaceError('At most five full PDFs can be prepared per workspace.', 413)
    if not ARXIV_ID.fullmatch(paper_id):
        raise WorkspaceError('Invalid arXiv identifier.')
    content = arxiv_request(f'https://arxiv.org/pdf/{paper_id}')
    if not content.startswith(b'%PDF'):
        raise WorkspaceError('The publisher did not return a PDF. Only the abstract is available.', 422)
    from pypdf import PdfReader
    from .views import chunk_text
    try:
        reader = PdfReader(BytesIO(content))
    except Exception as exc:
        raise WorkspaceError('PDF parsing failed. The abstract is still available.', 422) from exc
    if reader.is_encrypted or len(reader.pages) > 120:
        raise WorkspaceError('This PDF is encrypted or exceeds the 120-page limit.', 422)
    chunks = []
    for number, page in enumerate(reader.pages, 1):
        for text in chunk_text(page.extract_text() or ''):
            chunks.append({'text': text, 'page': number, 'paper_id': paper_id, 'title': paper['title']})
            if len(chunks) >= 120:
                break
        if len(chunks) >= 120:
            break
    if not chunks:
        raise WorkspaceError('No text could be extracted. Scanned PDFs require OCR; only the abstract is available.', 422)
    vectors = get_embedding_model().encode([c['text'] for c in chunks], normalize_embeddings=True, batch_size=32)
    document = {'status': 'ready', 'chunks': chunks, 'vectors': vectors.tolist(),
                'pages': len(reader.pages), 'truncated': len(chunks) >= 120}
    def save(current):
        if len(current['documents']) >= 5 and paper_id not in current['documents']:
            raise WorkspaceError('Full-PDF capacity reached.', 413)
        current['documents'][paper_id] = document
    update(workspace_id, save, state['revision'])
    return document


def answer(state, question, ids, provider, comparison=False):
    papers = selected_papers(state, ids)
    if not papers:
        raise WorkspaceError('No papers selected. Clear the filter or run a new search.')
    chunks, vectors = [], []
    for paper in papers:
        document = state['documents'].get(paper['id'])
        if document:
            chunks.extend(document['chunks'])
            vectors.extend(document['vectors'])
        else:
            chunks.append({'text': paper['abstract'], 'page': None, 'paper_id': paper['id'], 'title': paper['title']})
            vectors.append(None)
    texts = [c['text'] for c in chunks]
    # Mixed abstract/PDF selections are encoded together only when necessary.
    ranking = hybrid_rank(question, texts, None if any(v is None for v in vectors) else vectors)
    evidence, per_paper = [], {}
    for row in ranking:
        chunk = chunks[row['index']]
        if per_paper.get(chunk['paper_id'], 0) >= (6 if len(papers) == 1 else 2):
            continue
        evidence.append(chunk)
        per_paper[chunk['paper_id']] = per_paper.get(chunk['paper_id'], 0) + 1
        if len(evidence) >= 6:
            break
    citations = [{'id': i, 'paper_id': chunk['paper_id'], 'title': chunk['title'], 'page': chunk['page'],
                  'text': chunk['text'], 'url': f"https://arxiv.org/pdf/{chunk['paper_id']}" +
                  (f"#page={chunk['page']}" if chunk['page'] else '')} for i, chunk in enumerate(evidence, 1)]
    context = '\n\n'.join(f"[{c['id']}] {c['title']} (page {c['page'] or 'abstract'})\n{c['text']}" for c in citations)
    prompt = ('Compare methods, findings and limitations. ' if comparison else '') + \
             'Use only the supplied evidence; distinguish abstracts from full text. Cite each supported claim.\n' + \
             f'Question: {question}\nEvidence:\n{context[:14000]}'
    generated, source = generate_paper_answer(prompt, provider)
    cited = {int(i) for i in re.findall(r'\[(\d+)\]', generated)}
    valid = set(range(1, len(citations) + 1))
    warning = None if cited and cited <= valid else 'Missing or invalid inline citations. Verify against the source passages.'
    lines = [re.sub(r'^\d+[.)]\s*', '', line.strip()).lower() for line in generated.splitlines() if line.strip()]
    repetitive = any(count >= 3 and len(line) > 12 for line, count in Counter(lines).items())
    if repetitive:
        warning = 'Repetitive model output was withheld. Review the retrieved source passages.'
    if warning:
        generated = 'I could not produce a reliable, cited answer. Please review the source passages below or retry with another model.'
    return {'answer': generated, 'model_source': source, 'citations': citations,
            'answer_status': 'needs_review' if warning else 'generated',
            'citation_warning': warning, 'chunks_used': len(evidence),
            'document_status': 'ready' if all(c['page'] for c in evidence) else 'abstract_only',
            'scope': 'current_selection', 'papers_considered': len(papers)}
