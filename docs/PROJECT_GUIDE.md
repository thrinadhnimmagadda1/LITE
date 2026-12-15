# LITE: Complete Project Guide

## 1. The Problem and the Product

Searching a literature catalog can produce a long list that is difficult to
understand. LITE combines paper discovery, topic organization, a publication
timeline, current-collection filtering and evidence-based paper questions.

In simple terms: find a pile of papers, organize that pile, then read and ask
questions about particular papers. A follow-up filter changes the pile on screen;
it does not secretly search the internet again.

Research-library integration is an environment-specific deployment concern. This
repository alone does not establish an institution's endorsement, production
traffic, a library-domain deployment, or the developer's individual ownership
within an internship/team. Those claims need separate supporting records.

## 2. Current Versus Legacy Application

`src/index.js` mounts `ResearchWorkspace`, not the older `App` screens.
The workspace UI calls `/api/workspaces/` and uses temporary Redis data.

Older Django models, CSV import commands, the extraction script, global paper
views and research-index commands remain for compatibility. They are not the new
workspace storage layer. `config.workspace_settings` disables legacy global
endpoints in deployment. Do not run both paths and assume their results share
the same scope, data-retention policy or metrics.

The older documentation is archived in `LEGACY_ARCHITECTURE.md`. It includes
historical numbers that are not current performance claims.

## 3. Technology and Model Choices

| Component | Implementation | Purpose |
| --- | --- | --- |
| Frontend | React 19, react-icons, Chart.js | Search, lists, topics, timeline, reader and chat |
| HTTP API | Django REST Framework | Validation, capability checks, admission and polling |
| Temporary state | Redis | Expiring metadata, vectors, chunks and operation state |
| Background execution | Celery | Search, refinement, PDF extraction and answering |
| Paper source | arXiv Atom API | Candidate discovery by title/abstract query |
| Embeddings | all-MiniLM-L6-v2 | Normalized 384-dimensional text representations |
| Reduction | None by default; PCA or UMAP optional | Alternative clustering spaces |
| Automatic clustering | HDBSCAN | Density-based groups and uncategorized/noise papers |
| Chosen-count clustering | AgglomerativeClustering | User-selected topic count |
| Topic labels | Class-based TF-IDF | Keywords from grouped title/abstract text |
| Lexical retrieval | BM25 | Exact terminology and acronym evidence |
| Reranking | cross-encoder/ms-marco-MiniLM-L-6-v2 | Joint question/passage relevance scoring |
| PDF parsing | pypdf | Page-aware text extraction |
| Local base | MLX Qwen2.5-0.5B-Instruct-4bit | Small local generation option, not quality-validated |
| Optional adapter | MLX LoRA | Experimental answer-format adaptation |
| Other generators | Ollama or configured Bedrock model | Alternative inference deployments |

MiniLM is an encoder, not the chatbot. UMAP is dimensionality reduction, not a
paper search engine or relevance guarantee. LoRA changes generation behavior;
it does not automatically improve paper discovery, embeddings or clustering.

## 4. New Search, Step by Step

1. The browser creates or resumes its active workspace. The server returns an
   unpredictable ID, a separate bearer token and a fixed expiry timestamp.
2. React sends keyword/phrase chips, all/any semantics, a candidate limit and
   clustering settings as JSON. A request accepts up to twenty phrases.
3. Django validates the body, capacity and current workspace state. It assigns
   a search revision and queues a job. It does not start an ML subprocess for
   every request or overwrite a global CSV/config file.
4. The worker expands controlled equivalent terms. ML includes machine learning;
   LLM includes large language model(s); NLP, RAG and AI have their own groups.
   ML is not expanded to all artificial intelligence.
5. OR joins equivalents within one concept; AND or OR joins the original concepts
   according to the user's setting. The query targets arXiv titles/abstracts.
6. All arXiv calls on this path share one Redis network lock and a minimum
   three-second interval between starts. This is a shared upstream constraint,
   not something to bypass with extra workers.
7. The worker validates the Atom feed and paper identifiers, deduplicates IDs,
   applies equivalent-aware local matching and normalizes metadata into JSON.
8. Metadata is saved to the workspace immediately with a clustering phase. The
   frontend polls and can display papers before topic analysis finishes.
9. The worker embeds title plus abstract, optionally reduces dimensions, clusters
   papers, extracts topic terms and updates workspace state to completed.
10. The UI displays the list, topic groups and publication-date timeline. A fresh
    explicit search replaces only that workspace's collection and PDF cache.

The API retrieves up to 100 candidates, not the entirety of arXiv. Equivalent
phrases improve lexical coverage but cannot guarantee all relevant papers were
retrieved. Dense search is applied to local candidates/chunks, not to an arXiv
vector index supplied by the upstream API.

## 5. Clustering and Timeline

The default works directly on normalized embeddings. Optional PCA and UMAP let
the user compare alternative spaces; UMAP adds compute and can change apparent
separation. HDBSCAN can legitimately leave many or all papers uncategorized.
The application does not invent balanced groups when the data lacks clear ones.

Agglomerative mode chooses a requested number of groups, bounded by the number
of available papers. This is a different assumption, not evidence of better
semantic quality. Class-based TF-IDF finds distinctive words/phrases per group;
the first terms form the displayed label. Labels remain imperfect heuristics.

The timeline positions actual publication dates against topic groups. It helps
explore the retrieved sample over time; it does not show complete publication
volume, causal trends, citation influence or research quality.

The worker reports cluster count, noise count and original-embedding cosine
silhouette where mathematically defined. Silhouette is an internal separation
metric, not topic-label accuracy. Do not compare scores after dropping different
numbers of noise papers as though they describe the same population.

## 6. Follow-Up Filtering Without a New Search

Example: an existing collection has 100 ML/cancer papers. The user selects
Filter current collection and asks for pancreatic-cancer papers.

The worker removes common request words, extracts topic concepts, adds a small
set of controlled aliases and ranks the existing abstracts using lexical and
dense signals. Compound topics require each concept unless OR is explicit.
A semantic-only fallback uses raw cosine >= 0.55 when there is no lexical match.
That threshold is heuristic, not a calibrated relevance probability.

The response contains matching existing paper IDs. React narrows the list and
retains the original collection so Clear refinement restores it. A live smoke
check narrowed 100 papers to two for this example. That observation does not
establish recall or precision across other questions.

No matches means no matches in this collection. Looking beyond it requires an
explicit new search. The filter does not download additional papers or query a
global historical corpus.

## 7. Full-PDF RAG and Citations

The reader initially shows metadata and abstract. Preparing a paper downloads
only its canonical arXiv PDF, validates size/type, extracts text page by page,
and splits it into overlapping passages of approximately 220 words with a
45-word overlap. Short fragments are dropped. Chunk sizing is word-based,
not exact generation-token accounting.

A single-paper question lazily prepares that PDF if necessary. The worker stores
passages, page numbers and embeddings in the workspace, not the PDF bytes.
Multi-paper questions use the selected abstracts and any already-prepared PDF
chunks; they do not automatically download every paper's PDF.

Retrieval combines per-query min/max-normalized BM25 and dense scores with
weights 0.45 and 0.55. These are relevance heuristics, not probabilities. It
reranks the top twenty passages with a cross-encoder and uses up to six passages.
For a multi-paper selection it caps evidence at two passages per paper; a
single-paper answer may use up to six from that paper.

Generation receives a question, bounded evidence and evidence IDs. Returned
source records identify the paper, passage and page when available. PDF links
include `#page=N`. Abstract evidence has no fabricated page number.

The output check withholds answers lacking valid inline evidence IDs or showing
obvious repeated-line degeneration. It retains retrieved source passages and
marks the answer `needs_review`. Correctly formatted citations still do not
prove a claim is supported; semantic faithfulness needs separate evaluation.

## 8. Temporary Storage and Isolation

Default workspace retention is one hour, fixed from creation. Reads/writes do
not renew it. The browser stores only its capability in sessionStorage and keeps
bookmarks in memory. The UI clears collection state when its expiry timer fires.
Closing a tab does not immediately delete Redis data; the fixed TTL still applies.

Redis stores the capability hash, current search revision, papers, vectors,
document chunks, latest research operation, errors and timestamps. The API omits
private hashes, vectors, internal documents and queue details from normal reads.
Responses use private/no-store caching and vary by authorization.

Capability access is not account login: anyone holding a valid token can access
that workspace. Random IDs alone are not authorization. Production needs HTTPS,
private Redis, ingress abuse protection and optionally institutional SSO/OIDC.
Search history is not newly persisted by this path, but backups, proxy logs and
historical databases require their own retention review.

## 9. Queueing, Limits and Failure Handling

| Condition or limit | Current behavior |
| --- | --- |
| Active workspaces | Default maximum 100; not a load-test result |
| Workspace payload | At most 20 MiB serialized JSON |
| Search queue admission | At most 20 outstanding searches |
| Research-operation admission | At most 20 outstanding operations |
| Work within one workspace | One active search; one active research operation |
| PDF / generation slots | Shared Redis leases, at most two each |
| Default worker | One worker process; local solo, Linux Compose prefork |
| Search candidate count | 1-100 |
| PDF cache | Up to five documents per workspace |
| PDF download / extraction | 12 MiB, 120 pages, 120 chunks per document |
| Generation | 320 output tokens; 18,000-character prompt ceiling |
| Rate limits | 30 creations/min per direct address; 120 requests/min per workspace |
| Expired workspace | HTTP 410; start a new workspace/search |
| Wrong/missing capability | HTTP 403/401 |
| Invalid body/settings | HTTP 400 |
| Busy/full admission | HTTP 429 |
| Stale revision | HTTP 409; old work cannot overwrite a newer search |
| Search upstream failure | Bounded retries and visible failed search state |
| Research-operation failure | Poll result reports failure; no silent generator substitution |

PDFs that are encrypted, scanned without usable text, too large or otherwise
unreadable are not presented as successfully indexed full text. Preparation
reports truncation for capped chunk extraction. OCR is not implemented.

Celery serializes JSON only, uses late acknowledgement and bounded task settings.
Redis locks guard updates, duplicate deliveries and shared resources. Network
calls have timeouts and bounded payloads. Admission bounds keep a burst from
creating unlimited subprocesses or model copies. Local solo workers do not
enforce prefork hard time limits; production process supervision still matters.

## 10. Workspace API Contract

All workspace-specific calls require `Authorization: Bearer <token>`. Tokens
must not go in URLs. Use JSON request bodies. Development defaults use `/api`.

| Method and route | Purpose |
| --- | --- |
| POST /workspaces/ | Create capability and expiring workspace |
| GET /workspaces/{id}/ | Read current phase, metadata and search revision |
| POST /workspaces/{id}/search/ | Validate and queue fresh search |
| POST /workspaces/{id}/refine/ | Queue current-collection filtering |
| POST /workspaces/{id}/prepare/ | Queue selected-PDF preparation |
| POST /workspaces/{id}/ask/ | Queue selection-scoped answering |
| GET /workspaces/{id}/result/?operation_id=... | Poll latest research operation |

Example search body:

```json
{
  "search_terms": ["ml", "cancer"],
  "match_mode": "all",
  "limit": 100,
  "clustering_mode": "hdbscan",
  "reduction": "none"
}
```

The search responds 202 with a revision. Poll the workspace until completed or
failed. For Agglomerative mode, send `cluster_count` from 2 to 20.

Example research request after completing that search:

```json
{
  "revision": "the-current-search-revision",
  "question": "Compare the methods supported by these papers.",
  "paper_ids": ["2605.00001", "2605.00002"],
  "provider": "mlx_base",
  "comparison": true
}
```

The identifiers above are placeholders, not a claim these papers were retrieved.
Use IDs from the current workspace. A research request responds 202 with an
operation ID; poll its result. The frontend service implements that protocol.
Preparation takes a `paper_id` and the current `revision`; refinement takes a
`question` and `revision`. Questions are limited to 2,000 characters.

## 11. Running Models and Fine-Tuning

The CPU embedding/reranker models are reused inside the background worker and
preloaded through a startup task. First boot can download weights. Model caches
are different from search-history caches and may persist to avoid repeated
downloads. More workers imply more model memory copies.

Ollama requires its service and a configured model, for example `llama3.2:3b`.
The current workspace variables are `LITE_OLLAMA_URL` and `LITE_OLLAMA_MODEL`;
older `OLLAMA_*` names belong to the legacy path.

For MLX, install the separate compatible runtime using
`backend/finetuning/requirements-mlx.txt`, then set `LITE_MLX_PYTHON` to that
interpreter if it is not at `backend/.venv/bin/python`. From `backend`:

```sh
LITE_MLX_MODE=base ./finetuning/serve_lora.sh
```

The base listens on 8082 by default. The adapter server listens on 8081 and
requires locally trained adapter weights:

```sh
./finetuning/serve_lora.sh
```

Weights and generated datasets are intentionally excluded from Git. A fresh
clone cannot serve a missing adapter until it is trained or supplied separately.
MLX is an Apple Silicon option, not a portable Linux EC2 inference server.

The included LoRA experiment uses a small quantized Qwen base with rank-eight
adapters. Its dataset generator uses imported legacy database abstracts and now
splits paper IDs disjointly across train/validation/test. It does not consume the
temporary workspace automatically. Training is not required for normal search.

The old experiment split examples, allowing paper overlap across splits, and
used synthetic abstract-format targets. Its citation-format/token-F1 numbers
must not be presented as unseen-paper reasoning or full-PDF faithfulness gains.
Both local base and LoRA showed poor answers in live checks. Fine-tuning needs
a real failure hypothesis, held-out papers and a better evaluation set.

Bedrock needs a supported configured model ID, region, IAM permissions and model
access. Credentials belong to a server role or secure backend configuration,
never frontend JavaScript. Its live AWS inference path has not been verified here.

## 12. Evidence, Metrics and Honest Claims

Verified in the last local run: 46 backend tests, 10 frontend tests and a successful
React production build. Live smoke checks fetched 100 real papers, narrowed a
pancreatic-cancer follow-up to two, restored the collection, rendered a nonblank
timeline and showed no horizontal overflow at a 390px mobile width. A 23-page
PDF yielded 46 page-aware chunks. These are functional checks, not accuracy rates.

Ten simultaneous HTTP clients passed workspace creation/read and rejection of
other workspaces' tokens. That test excludes arXiv, PDF processing and generation.
It cannot be described as ten-user RAG throughput or 100-user capacity.

The included retrieval evaluator compares dense-only and hybrid/reranked retrieval
on the legacy persistent index. Its three-question example is a smoke fixture.
Workspace retrieval needs a properly labeled, representative evaluation before
claiming Recall@K, MRR or relevance gains. Keep retrieval evaluation distinct from
generator factuality, citation support and output-format compliance.

For before/after performance, retain the same workload, machine budget, model,
paper corpus and measurement boundaries. Record request count, failures and
rejections, queue wait, total latency, p50/p95, tokens, throughput and memory.
Do not report successful-request latency alone while hiding rejected jobs.

## 13. Scaling Toward 100 Active Users

This is a roadmap, not completed capacity validation. A hundred users browsing
loaded collections is different from a hundred simultaneous PDF/chat jobs.
The current queues and worker configuration deliberately bound concurrency.

A next stage separates arXiv fetching, clustering, PDF work and inference queues;
adds redundant API instances behind a load balancer; uses shared private Redis;
and scales CPU workers according to queue age/backlog and memory. Generation
concurrency must follow the chosen provider's measured capacity and quotas.

The shared upstream delay remains: under the current three-second rule, one
hundred distinct one-request searches have a best-case last-start separation of
about 297 seconds, before accounting for request duration/retries. More servers
cannot remove that limit. Identical in-flight searches could be coalesced in a
future change without retaining permanent history; that is not implemented yet.

Test 10, 25, 50 and 100 mixed-workflow clients before increasing admission limits.
Report accepted jobs, 429s, timeouts, p95 queue wait, p95 completion latency and
cost per successful answer. No X-to-Y capacity or latency improvement is currently
established. Cloud deployment instructions are in the deployment guide.

## 14. Key Files

| Path | Responsibility |
| --- | --- |
| src/index.js | Active frontend entry |
| src/components/ResearchWorkspace.js | Collection, search, reader and chat UI |
| src/services/workspace.js | Capability lifecycle and operation polling |
| backend/api/workspace_views.py | Workspace HTTP contract and admission |
| backend/api/workspace_store.py | Redis state, TTL, locks and rate limits |
| backend/api/search_query.py | Normalization and controlled query equivalents |
| backend/api/workspace_pipeline.py | arXiv retrieval and topic analysis |
| backend/api/workspace_tasks.py | Worker preloading and background operations |
| backend/api/workspace_rag.py | Selection filtering, PDF preparation and retrieval |
| backend/api/paper_generation.py | Explicit inference providers |
| backend/api/retrieval.py | Shared retrieval/model helpers; legacy index functions |
| backend/config/celery.py | Queue and task configuration |
| backend/config/workspace_settings.py | Restricted deployment settings |
| backend/api/test_workspaces.py | Isolation, failure and behavior tests |
| backend/scripts/smoke_workspaces.py | Live HTTP workspace-isolation check |
| compose.workspace.yml | Single-host starter, not high availability |

## 15. Practical Limitations

No complete arXiv vector index, guaranteed exhaustive retrieval, OCR, institutional
SSO, production AWS provisioning, verified 100-user load, semantic citation
entailment checker or demonstrated LoRA improvement is included. Topic labels
and refinement remain heuristic. Retained legacy code should not be exposed as
a production multi-user interface. These boundaries are part of the engineering
story, not metrics to conceal.
