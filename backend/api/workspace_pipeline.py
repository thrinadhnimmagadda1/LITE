"""Stateless arXiv ingestion and clustering: no CSV or persistent Paper rows."""
import os
import re
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import requests
from defusedxml import ElementTree

from .search_query import expanded_query, matches_expanded
from .workspace_store import WorkspaceError, load, redis_client, update

ATOM = {'a': 'http://www.w3.org/2005/Atom'}
ARXIV_ID = re.compile(r'(?:\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Z]{2})?/\d{7})(?:v\d+)?$')


def arxiv_request(url, **kwargs):
    """Serialize connections across workers; leave >=3 seconds between starts."""
    client = redis_client()
    with client.lock('lite:arxiv-network', timeout=90, blocking_timeout=60):
        wait = 3 - (time.time() - float(client.get('lite:arxiv-last-start') or 0))
        if wait > 0:
            time.sleep(wait)
        client.set('lite:arxiv-last-start', time.time(), ex=180)
        deadline = time.monotonic() + 45
        response = requests.get(url, timeout=(5, 25), allow_redirects=False,
                                headers={'User-Agent': os.getenv('LITE_ARXIV_USER_AGENT', 'LITE-research/1.0')},
                                stream=True, **kwargs)
        try:
            if response.status_code in {429, 502, 503, 504}:
                delay = response.headers.get('Retry-After', '3')
                try:
                    delay = float(delay)
                except ValueError:
                    try:
                        delay = (parsedate_to_datetime(delay) - datetime.now(timezone.utc)).total_seconds()
                    except (TypeError, ValueError):
                        delay = 3
                error = WorkspaceError('arXiv is busy; please retry shortly.', 503)
                error.retry_after = max(3, min(60, delay))
                raise error
            response.raise_for_status()
            limit = 12 * 1024 * 1024 if '/pdf/' in url else 3 * 1024 * 1024
            content = bytearray()
            for block in response.iter_content(65536):
                if time.monotonic() > deadline:
                    raise WorkspaceError('arXiv download exceeded its time budget.', 503)
                content.extend(block)
                if len(content) > limit:
                    raise WorkspaceError('arXiv response exceeded the download limit.', 413)
            return bytes(content)
        finally:
            response.close()


def fetch_papers(terms, match_mode, limit):
    query, groups = expanded_query(terms, match_mode)
    last_error = None
    for attempt in range(3):
        try:
            content = arxiv_request('https://export.arxiv.org/api/query', params={
                'search_query': query, 'start': 0, 'max_results': limit,
                'sortBy': 'relevance', 'sortOrder': 'descending'})
            root = ElementTree.fromstring(content)
            if root.tag != '{http://www.w3.org/2005/Atom}feed':
                raise ValueError('arXiv did not return an Atom feed.')
            papers = {}
            for entry in root.findall('a:entry', ATOM):
                identifier = entry.findtext('a:id', '', ATOM).split('/abs/')[-1]
                if not ARXIV_ID.fullmatch(identifier):
                    raise ValueError('arXiv returned an error entry or invalid paper identifier.')
                title = ' '.join(entry.findtext('a:title', '', ATOM).split())
                abstract = ' '.join(entry.findtext('a:summary', '', ATOM).split())
                if not matches_expanded(title, abstract, terms, match_mode):
                    continue
                papers[identifier] = {
                    'id': identifier, 'title': title, 'abstract': abstract,
                    'authors': ', '.join(node.findtext('a:name', '', ATOM) for node in entry.findall('a:author', ATOM)),
                    'published': entry.findtext('a:published', '', ATOM),
                    'url': f'https://arxiv.org/abs/{identifier}',
                    'pdf_url': f'https://arxiv.org/pdf/{identifier}',
                    'cluster': -1, 'topic_label': 'Pending analysis', 'topic_keywords': '',
                }
            return list(papers.values()), groups, query
        except (requests.RequestException, ValueError, ElementTree.ParseError, WorkspaceError) as exc:
            last_error = exc
            if isinstance(exc, WorkspaceError) and exc.status != 503:
                raise
            if attempt < 2:
                time.sleep(getattr(exc, 'retry_after', 3 * 2 ** attempt))
    raise WorkspaceError(f'arXiv retrieval failed after three attempts: {last_error}', 502)


def cluster_papers(papers, options):
    import numpy as np
    from sklearn.cluster import AgglomerativeClustering
    from sklearn.feature_extraction.text import CountVectorizer
    from sklearn.metrics import silhouette_score
    from .retrieval import get_embedding_model

    texts = [p['title'] + '. ' + p['abstract'] for p in papers]
    if not texts:
        return [], {'clusters': 0, 'noise': 0}
    vectors = get_embedding_model().encode(texts, normalize_embeddings=True, batch_size=32)
    space = vectors
    reduction = options.get('reduction', 'none')
    if len(papers) > 4:
        if reduction == 'pca':
            from sklearn.decomposition import PCA
            space = PCA(n_components=min(10, len(papers) - 1), random_state=42).fit_transform(vectors)
        elif reduction == 'umap':
            import umap
            space = umap.UMAP(n_components=min(5, len(papers) - 2), n_neighbors=min(15, len(papers) - 1),
                              metric='cosine', random_state=42, n_jobs=1).fit_transform(vectors)
    labels = np.full(len(papers), -1)
    if len(papers) >= 5:
        if options.get('clustering_mode') == 'agglomerative':
            labels = AgglomerativeClustering(n_clusters=min(options.get('cluster_count', 8), len(papers) - 1)).fit_predict(space)
        else:
            import hdbscan
            labels = hdbscan.HDBSCAN(min_cluster_size=max(3, min(5, len(papers) // 5)), min_samples=2).fit_predict(space)
    names = {}
    try:
        ids = sorted(set(int(label) for label in labels if label >= 0))
        if ids:
            grouped = [' '.join(texts[i] for i, label in enumerate(labels) if label == group) for group in ids]
            counter = CountVectorizer(stop_words='english', ngram_range=(1, 2), max_features=10000)
            counts = counter.fit_transform(grouped).toarray().astype(float)
            weights = counts / np.maximum(counts.sum(axis=1, keepdims=True), 1)
            weights *= np.log(1 + counts.sum(axis=1).mean() / np.maximum(counts.sum(axis=0), 1))
            vocabulary = counter.get_feature_names_out()
            names = {group: [str(vocabulary[j]) for j in weights[i].argsort()[::-1][:4]] for i, group in enumerate(ids)}
    except ValueError:
        pass
    for paper, label in zip(papers, labels):
        paper['cluster'] = int(label)
        words = names.get(int(label), [])
        paper['topic_label'] = ' / '.join(words[:2]) if words else 'Uncategorized'
        paper['topic_keywords'] = ';'.join(words)
    metrics = {'clusters': len(set(labels) - {-1}), 'noise': int(sum(labels == -1)),
               'reduction': reduction, 'silhouette_original_space': None}
    mask = labels >= 0
    if 1 < len(set(labels[mask])) < int(sum(mask)):
        metrics['silhouette_original_space'] = float(silhouette_score(vectors[mask], labels[mask], metric='cosine'))
    return vectors.tolist(), metrics


def run_search(workspace_id, revision, options):
    started = time.monotonic()
    client = redis_client()
    try:
        with client.lock(f'lite:job:{revision}', timeout=600, blocking_timeout=1):
            state = load(workspace_id)
            if state['revision'] != revision or state['status'] in {'completed', 'failed'}:
                return
            update(workspace_id, lambda d: d.update(status='processing', phase='retrieving'), revision)
            papers, groups, query = fetch_papers(options['search_terms'], options['match_mode'], options['limit'])
            update(workspace_id, lambda d: d.update(papers=papers, phase='clustering',
                   interpretation=groups, arxiv_query=query), revision)
            vectors, metrics = cluster_papers(papers, options)
            update(workspace_id, lambda d: d.update(status='completed', phase='ready', papers=papers,
                   vectors=vectors, metrics=metrics, processing_seconds=round(time.monotonic() - started, 3)), revision)
    except WorkspaceError as exc:
        if exc.status not in {409, 410}:
            fail_search(workspace_id, revision, str(exc))
    except Exception:
        import logging
        logging.getLogger(__name__).exception('Workspace search failed: %s', revision)
        fail_search(workspace_id, revision, 'Paper processing failed. Please retry the search.')
    finally:
        client.zrem('lite:pending-searches', revision)


def fail_search(workspace_id, revision, error):
    try:
        update(workspace_id, lambda d: d.update(status='failed', phase='failed', error=error), revision)
    except WorkspaceError:
        pass
