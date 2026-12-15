import math
import os
import re
import time
from collections import Counter
from functools import lru_cache

from django.db import transaction
from django.db.models import Exists, OuterRef
from django.utils import timezone

from .models import Paper, PaperChunk, PaperDocument


TOKEN_PATTERN = re.compile(r"[a-z0-9]+(?:[-_.][a-z0-9]+)*")


def tokenize(text):
    return TOKEN_PATTERN.findall((text or "").lower())


def minmax_normalize(values):
    if not values:
        return []
    low, high = min(values), max(values)
    if math.isclose(low, high):
        return [1.0 if high > 0 else 0.0 for _ in values]
    return [(value - low) / (high - low) for value in values]


def bm25_scores(query, texts, k1=1.5, b=0.75):
    query_terms = tokenize(query)
    documents = [tokenize(text) for text in texts]
    if not query_terms or not documents:
        return [0.0] * len(documents)

    document_frequency = Counter()
    for document in documents:
        document_frequency.update(set(document))

    average_length = sum(len(document) for document in documents) / max(1, len(documents))
    scores = []
    for document in documents:
        frequencies = Counter(document)
        document_length = len(document)
        score = 0.0
        for term in query_terms:
            frequency = frequencies.get(term, 0)
            if not frequency:
                continue
            df = document_frequency.get(term, 0)
            inverse_document_frequency = math.log(1 + (len(documents) - df + 0.5) / (df + 0.5))
            denominator = frequency + k1 * (1 - b + b * document_length / max(1, average_length))
            score += inverse_document_frequency * (frequency * (k1 + 1)) / denominator
        scores.append(score)
    return scores


def cosine_similarity(vector_a, vector_b):
    if not vector_a or not vector_b:
        return 0.0
    dot = sum(a * b for a, b in zip(vector_a, vector_b))
    norm_a = math.sqrt(sum(value * value for value in vector_a))
    norm_b = math.sqrt(sum(value * value for value in vector_b))
    return dot / (norm_a * norm_b) if norm_a and norm_b else 0.0


@lru_cache(maxsize=1)
def get_embedding_model():
    from sentence_transformers import SentenceTransformer

    model_name = os.environ.get("LITE_RAG_EMBEDDING_MODEL", "all-MiniLM-L6-v2")
    return SentenceTransformer(model_name, device=os.getenv('LITE_EMBEDDING_DEVICE', 'cpu'))


@lru_cache(maxsize=1)
def get_reranker():
    from sentence_transformers import CrossEncoder

    model_name = os.environ.get(
        "LITE_RAG_RERANKER_MODEL",
        "cross-encoder/ms-marco-MiniLM-L-6-v2",
    )
    return CrossEncoder(model_name, device=os.getenv('LITE_EMBEDDING_DEVICE', 'cpu'))


def build_abstract_index(queryset=None, batch_size=64):
    papers = queryset if queryset is not None else Paper.objects.all()
    papers = list(
        papers.annotate(has_chunks=Exists(PaperChunk.objects.filter(paper=OuterRef("pk"))))
        .filter(has_chunks=False)
        .exclude(abstract="")
    )
    if not papers:
        return 0

    texts = [f"{paper.title}\n\n{paper.abstract}".strip() for paper in papers]
    embeddings = get_embedding_model().encode(
        texts,
        batch_size=batch_size,
        show_progress_bar=False,
        convert_to_numpy=True,
        normalize_embeddings=True,
    )

    with transaction.atomic():
        for paper, text, embedding in zip(papers, texts, embeddings):
            document, _ = PaperDocument.objects.get_or_create(paper=paper)
            document.status = "abstract_only"
            document.full_text = text
            document.extracted_at = timezone.now()
            document.metadata = {
                **document.metadata,
                "source": "abstract",
                "chunk_count": 1,
                "embedding_model": os.environ.get("LITE_RAG_EMBEDDING_MODEL", "all-MiniLM-L6-v2"),
            }
            document.save()
            PaperChunk.objects.update_or_create(
                document=document,
                chunk_index=0,
                defaults={
                    "paper": paper,
                    "text": text,
                    "embedding": embedding.tolist(),
                    "token_estimate": max(1, len(text.split())),
                },
            )
    return len(papers)


def _candidate_chunks(max_chunks):
    return list(
        PaperChunk.objects.select_related("paper", "document")
        .exclude(text="")
        .order_by("paper_id", "chunk_index")[:max_chunks]
    )


def retrieve(question, candidate_limit=20, result_limit=5, use_reranker=True, strategy="hybrid"):
    started_at = time.perf_counter()
    max_chunks = int(os.environ.get("LITE_RAG_MAX_INDEX_CHUNKS", "5000"))
    chunks = _candidate_chunks(max_chunks)
    if not chunks:
        build_abstract_index()
        chunks = _candidate_chunks(max_chunks)
    if not chunks:
        return [], {"retrieval_ms": 0, "rerank_ms": 0, "candidate_count": 0}

    question_embedding = get_embedding_model().encode(
        [question],
        show_progress_bar=False,
        convert_to_numpy=True,
        normalize_embeddings=True,
    )[0].tolist()
    lexical = bm25_scores(question, [chunk.text for chunk in chunks])
    dense = [cosine_similarity(question_embedding, chunk.embedding) for chunk in chunks]
    lexical_normalized = minmax_normalize(lexical)
    dense_normalized = minmax_normalize(dense)

    ranked = []
    for chunk, lexical_score, dense_score, lexical_norm, dense_norm in zip(
        chunks, lexical, dense, lexical_normalized, dense_normalized
    ):
        ranked.append({
            "chunk": chunk,
            "bm25_score": lexical_score,
            "dense_score": dense_score,
            "hybrid_score": 0.45 * lexical_norm + 0.55 * dense_norm,
            "reranker_score": None,
        })
    if strategy not in {"dense", "hybrid"}:
        raise ValueError("strategy must be 'dense' or 'hybrid'")
    ranking_key = "dense_score" if strategy == "dense" else "hybrid_score"
    ranked.sort(key=lambda item: item[ranking_key], reverse=True)
    candidates = ranked[:max(result_limit, candidate_limit)]
    retrieval_ms = (time.perf_counter() - started_at) * 1000

    rerank_started_at = time.perf_counter()
    reranker_used = False
    reranker_error = ""
    if use_reranker and len(candidates) > 1:
        try:
            scores = get_reranker().predict(
                [(question, item["chunk"].text) for item in candidates],
                show_progress_bar=False,
            )
            for item, score in zip(candidates, scores):
                item["reranker_score"] = float(score)
            candidates.sort(key=lambda item: item["reranker_score"], reverse=True)
            reranker_used = True
        except Exception as exc:
            reranker_error = str(exc)
    rerank_ms = (time.perf_counter() - rerank_started_at) * 1000

    # Keep evidence diverse so a multi-document answer is not dominated by one paper.
    selected = []
    per_paper = Counter()
    for item in candidates:
        paper_id = item["chunk"].paper_id
        if per_paper[paper_id] >= 2:
            continue
        selected.append(item)
        per_paper[paper_id] += 1
        if len(selected) >= result_limit:
            break

    return selected, {
        "retrieval_ms": round(retrieval_ms, 2),
        "rerank_ms": round(rerank_ms, 2),
        "candidate_count": len(candidates),
        "indexed_chunks": len(chunks),
        "reranker_used": reranker_used,
        "reranker_error": reranker_error,
        "strategy": strategy,
    }


def synthesize_answer(question, evidence, comparison=False, generation_provider=None):
    context_parts = []
    for index, item in enumerate(evidence, start=1):
        chunk = item["chunk"]
        context_parts.append(
            f"[{index}] Paper: {chunk.paper.title}\n"
            f"Paper ID: {chunk.paper.arxiv_id}; Chunk: {chunk.chunk_index}\n"
            f"Evidence: {chunk.text}"
        )
    context = "\n\n".join(context_parts)
    task = (
        "Compare the papers' methods, findings, agreements, disagreements, and limitations."
        if comparison
        else "Answer the research question using evidence from the retrieved papers."
    )
    prompt = (
        "You are a research intelligence assistant. "
        f"{task} Cite every factual claim with one or more bracketed evidence IDs such as [1] or [1][3]. "
        "Do not cite evidence that does not support the claim. If the evidence is insufficient, say so. "
        "Be concise: use at most six bullets and 350 words.\n\n"
        f"Question: {question}\n\nEvidence:\n{context}\n\nAnswer:"
    )

    provider = generation_provider or os.environ.get("LITE_GENERATION_PROVIDER", "ollama")
    max_tokens = int(os.environ.get("LITE_RAG_MAX_ANSWER_TOKENS", "420"))

    if provider == "mlx_lora":
        mlx_url = os.environ.get("LITE_MLX_URL", "http://127.0.0.1:8081/v1/chat/completions")
        try:
            import requests

            response = requests.post(
                mlx_url,
                json={
                    "messages": [
                        {
                            "role": "system",
                            "content": (
                                "You are LITE, a citation-grounded research assistant. "
                                "End every factual answer with at least one evidence marker such as [1]."
                            ),
                        },
                        {"role": "user", "content": prompt},
                    ],
                    "temperature": 0.1,
                    "max_tokens": max_tokens,
                },
                timeout=90,
            )
            response.raise_for_status()
            answer = response.json()["choices"][0]["message"]["content"].strip()
            if answer:
                return answer, "mlx_lora"
        except Exception:
            pass

    ollama_url = os.environ.get("OLLAMA_URL", "http://localhost:11434/api/generate")
    ollama_model = os.environ.get("OLLAMA_MODEL", "llama3.2:3b")
    try:
        import requests

        response = requests.post(
            ollama_url,
            json={
                "model": ollama_model,
                "prompt": prompt,
                "stream": False,
                "options": {
                    "temperature": 0.1,
                    "num_predict": max_tokens,
                },
            },
            timeout=90,
        )
        response.raise_for_status()
        answer = response.json().get("response", "").strip()
        if answer:
            return answer, "ollama"
    except Exception:
        pass

    summaries = []
    for index, item in enumerate(evidence[:3], start=1):
        chunk = item["chunk"]
        summaries.append(f"[{index}] {chunk.paper.title}: {chunk.text[:450].strip()}")
    return "Local Llama is unavailable. Most relevant grounded evidence:\n\n" + "\n\n".join(summaries), "retrieval_fallback"


def answer_research_question(
    question,
    candidate_limit=20,
    result_limit=5,
    comparison=False,
    use_reranker=True,
    generation_provider=None,
):
    evidence, metrics = retrieve(
        question,
        candidate_limit=candidate_limit,
        result_limit=result_limit,
        use_reranker=use_reranker,
        strategy="hybrid",
    )
    if not evidence:
        return {
            "answer": "No indexed paper evidence was found.",
            "model_source": "none",
            "citations": [],
            "metrics": metrics,
        }

    generation_started_at = time.perf_counter()
    answer, model_source = synthesize_answer(
        question,
        evidence,
        comparison=comparison,
        generation_provider=generation_provider,
    )
    metrics["generation_ms"] = round((time.perf_counter() - generation_started_at) * 1000, 2)
    metrics["total_ms"] = round(
        metrics["retrieval_ms"] + metrics["rerank_ms"] + metrics["generation_ms"], 2
    )

    citations = []
    for index, item in enumerate(evidence, start=1):
        chunk = item["chunk"]
        citations.append({
            "id": index,
            "paper_id": chunk.paper.arxiv_id,
            "title": chunk.paper.title,
            "url": chunk.paper.url,
            "chunk_index": chunk.chunk_index,
            "preview": chunk.text[:360],
            "bm25_score": round(item["bm25_score"], 4),
            "dense_score": round(item["dense_score"], 4),
            "hybrid_score": round(item["hybrid_score"], 4),
            "reranker_score": (
                round(item["reranker_score"], 4) if item["reranker_score"] is not None else None
            ),
        })
    return {
        "answer": answer,
        "model_source": model_source,
        "citations": citations,
        "metrics": metrics,
    }
