# LITE - Literature Intelligence, Timeline, and Exploration

LITE is a React and Django research-paper discovery application. Search arXiv,
explore automatically discovered topics and publication timelines, refine the
current collection, and ask questions against selected paper evidence.

The active application uses private, expiring Redis workspaces and bounded
Celery background jobs. It does not write search results to CSV or persist
workspace search history in Django tables.

## Documentation

- [Complete project guide](docs/PROJECT_GUIDE.md): behavior, architecture, models,
  request lifecycle, API examples, failure handling, metrics and limitations.
- [Workspace deployment and AWS rollout](deploy/WORKSPACE_DEPLOYMENT.md).
- [Experimental LoRA setup](backend/finetuning/README.md).
- [Historical LoRA experiment caveats](backend/finetuning/METRICS.md).
- [Archived architecture](docs/LEGACY_ARCHITECTURE.md): older implementation only.

## Features

- Up to 20 keyword/phrase chips with all/any matching and controlled equivalents:
  for example, ML OR machine learning, without treating all AI as an ML synonym.
- Up to 100 arXiv candidates per search, with metadata visible before clustering
  completes. The new path does not force the legacy cs.AI category restriction.
- MiniLM embeddings, optional PCA/UMAP, automatic HDBSCAN or a specified
  Agglomerative cluster count, and class-based TF-IDF topic keywords.
- Interactive paper lists, topic browsing, publication timelines, and JSON export.
- Follow-up topic refinement within existing papers, without another arXiv search.
- Selection-scoped BM25 + dense retrieval, cross-encoder reranking, and PDF page
  citations. Single-paper questions prepare that PDF lazily.
- Explicit Qwen base, experimental MLX LoRA, Ollama and Bedrock provider choices.
- Missing/invalid citation markers and obvious repetitive output are withheld;
  this is a basic output check, not a factuality guarantee.

## Quick Start

Requirements: Python 3.12+, Node.js 18+, npm and a local Redis server. Local MLX
inference additionally requires Apple Silicon and a separate compatible runtime.

```sh
npm ci
python3 -m venv backend/venv
backend/venv/bin/pip install -r backend/requirements.txt
```

Optional backend configuration belongs in `backend/.env`; placeholder settings
are in `backend/.env.example`. Never put private keys in `REACT_APP_*` variables.

Start Redis in its own terminal:

```sh
redis-server --bind 127.0.0.1 --save '' --appendonly no
```

Start the worker in another terminal:

```sh
cd backend
venv/bin/celery -A config.celery:app worker --pool=solo --concurrency=1 --loglevel=INFO
```

Start the development API in another terminal:

```sh
cd backend
venv/bin/python manage.py migrate
venv/bin/python manage.py runserver 127.0.0.1:8000 --noreload
```

Build and serve the frontend from the repository root:

```sh
npm run build
npm run server
```

Open http://localhost:3000. The frontend server proxies `/api` to Django. Search,
clustering and filtering do not require a generation API key. Paper answers do
require a running configured generation provider; see the guide for model setup.
Redis defaults: database 2 for workspace state, database 3 for the local broker.

## Architecture

```text
React -> Django workspace API -> Redis state + Celery jobs
                                      |
                           rate-limited arXiv retrieval
                                      |
                              metadata -> frontend
                                      |
                      embeddings -> clustering -> labels

Follow-up filter -> current collection only -> updated visible paper IDs
Question -> selected abstracts/prepared PDFs -> hybrid retrieval -> reranking
         -> generation -> source passages + page links + output checks
```

Workspace access uses random bearer capabilities, not user accounts. A capability
holder can access that workspace. Workspaces expire after one hour by default;
browser bookmarks are memory-only and PDF bytes are not retained.

## Verification and Metrics

Last local verification: December 14, 2026.

| Check | Observed result | What it does not establish |
| --- | --- | --- |
| Backend tests | 46 passing | Production load capacity |
| Frontend tests | 10 passing | All browser/device combinations |
| React production build | Successful | Cloud deployment |
| Real search/refinement | 100 papers narrowed to 2 for a pancreatic-cancer follow-up | Labeled retrieval accuracy |
| PDF extraction smoke check | 23 pages, 46 page-aware chunks | All PDFs or scanned-document support |
| Ten-workspace HTTP check | Creation/read and cross-token rejection passed | Ten simultaneous PDF/chat jobs |

There is no verified 100-concurrent-user benchmark, before/after latency gain,
Recall@K/MRR improvement, or new LoRA quality improvement for this architecture.
The existing small base model and adapter both showed answer-quality failures;
evaluate a more capable generator and a labeled dataset before production use.

```sh
backend/venv/bin/pip install -r backend/requirements-dev.txt
backend/venv/bin/python backend/manage.py test api.tests api.test_workspaces --noinput
CI=true npm test -- --watchAll=false --runInBand
npm run build
backend/venv/bin/python backend/scripts/smoke_workspaces.py --users 10
```

## Deployment Status

Docker and Compose scaffolding, restricted workspace settings, SQS-compatible
Celery configuration and a Bedrock integration path are included. AWS resources
have not been provisioned or verified by these changes. A configured limit of
100 workspaces is not a claim of 100-user throughput. Read the deployment guide
before publishing; legacy global endpoints must not be exposed publicly.
