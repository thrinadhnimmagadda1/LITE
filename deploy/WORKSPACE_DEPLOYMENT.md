# Expiring workspace architecture

## What changed

The React entry point now uses `/api/workspaces/`, not the global papers API.
Each browser tab receives a random workspace ID and a separate bearer capability.
Only that capability can read or operate on the workspace. The capability lives
in sessionStorage, not a URL. This is anonymous workspace isolation, not account
authentication; anyone possessing the capability can access that workspace.

Paper metadata, vectors, extracted passages and job state live in Redis with a
fixed one-hour expiry. Reads and writes do not renew it. A new explicit search
replaces that workspace's collection and PDF cache. There are no new CSV writes
or persistent Paper/SearchJob database inserts on this path. Existing database
records and the legacy pipeline are preserved, not migrated or deleted.

Flow:

```text
React -> Django -> Redis workspace + bounded Celery queue
                       |
                arXiv Atom / JSON normalization
                       |
                metadata visible to React
                       |
                MiniLM -> optional reduction -> clustering -> c-TF-IDF

Follow-up filter -> existing workspace abstracts -> lexical + semantic ranking
Question -> selected papers only -> BM25 + dense -> top-20 reranker
         -> up to six passages -> configured generator -> page/source citations
```

ML and machine learning are equivalent phrases. AI is not treated as an ML
synonym. OR joins aliases; the user's all/any setting joins original concepts.
Unlike the old script, the new path does not force `cat:cs.AI`, allowing medical
and interdisciplinary papers. Candidate retrieval is still arXiv lexical search:
it is not vector search over all of arXiv and cannot guarantee exhaustive recall.

Filtering never calls arXiv. Clear refinement restores the original collection.
The filter requires all extracted topic concepts (or any when explicitly joined
with OR), using controlled aliases, with a semantic-only fallback at raw cosine
0.55 when there is no lexical evidence. This is not a calibrated probability.
These heuristics need human relevance evaluation and may still miss paraphrases
or admit false positives. RAG uses the currently visible selection. It uses
abstracts unless PDFs have been prepared; a single-paper question lazily prepares
that paper's PDF automatically. Multi-paper questions do not download every PDF.

Full-text extraction is limited to five PDFs per workspace, 12 MB per download,
120 pages per PDF, and 120 chunks per PDF. Very long papers may be partially
indexed; preparation returns `truncated`. Scanned papers need OCR, which is not
implemented. A failed download/extraction returns an explicit error rather than
pretending the abstract is full-text evidence. PDF bytes are not retained.

## Local start

From the repository root, install backend dependencies and start local Redis:

```sh
backend/venv/bin/pip install -r backend/requirements.txt
redis-server --bind 127.0.0.1 --save '' --appendonly no
```

In another terminal:

```sh
cd backend
venv/bin/celery -A config.celery:app worker --pool=solo --concurrency=1 --loglevel=INFO
```

In another terminal:

```sh
cd backend
DJANGO_SETTINGS_MODULE=config.settings venv/bin/gunicorn config.wsgi:application --bind 127.0.0.1:8000 --workers 1 --threads 4 --timeout 180
```

Then run `npm run build` and `npm run server` from the repository root.
Open http://localhost:3000. Backend settings load `backend/.env`; actual process
environment variables take precedence. Default Redis databases are 2 for state
and 3 for the local broker. Keep Redis private and never expose port 6379 publicly.

The worker preloads MiniLM and the cross-encoder on CPU by default. Search,
refinement, extraction and generation operations are queued; the web process
does not load those models. Models are reused inside the worker. Polling adds
up to two seconds to operation delivery, trading some latency for isolation and
bounded memory. More workers multiply model memory usage. macOS local `solo`
workers do not enforce Celery's prefork hard time limits; use bounded inputs and
timeouts, and use Linux prefork workers for enforced process time limits.

## About ten users

Ten separate workspaces are supported by the design, but this is not a measured
ten-user end-to-end throughput guarantee. There are at most twenty outstanding
searches, one active search per workspace, and two active generation/PDF slots.
Busy services return 429, upstream failures return 502/503, and expired
workspaces return 410. Metadata can appear before topic analysis finishes.
Creation is limited to thirty workspaces per minute per direct client address;
authenticated workspace requests have separate 120/minute buckets so ten users
do not share one polling quota. Place an edge limiter in front of the proxy as well.

All arXiv calls through this path share a Redis lock and a minimum three-second
gap between request starts. That deliberately limits upstream concurrency. Ten
simultaneous fresh searches therefore queue, even with spare CPU. Three bounded
retrieval attempts honor Retry-After with a capped delay. A single worker avoids
loading many model copies. Stalled searches are reported after ten minutes.

The 18,000-character prompt ceiling and 320-output-token cap bound inference;
the input ceiling is a conservative character budget, not exact tokenizer-based
accounting. Account/model rate limits and model-specific context windows still
need monitoring. Local inference and network downloads are not latency-free.

## AWS rollout, step by step

1. Build and test the local workspace path first. Create a clean deployment
   branch; do not ship `.env`, local virtual environments, PDFs, DBs or logs.
2. Choose a VPC/private network and an initial CPU EC2 host (8 GB RAM is a
   starting hypothesis, not validated sizing). Restrict SSH and terminate HTTPS
   at an ALB or trusted reverse proxy. Only that proxy may reach Gunicorn.
3. Run the API and a single Celery worker from `backend/Dockerfile`. Create
   `deploy/workspace.env` from the example and supply real allowed hosts,
   origins and a generated Django secret. `compose.workspace.yml` is a local/
   single-host starter, not high availability. It intentionally binds API to
   localhost, does not expose Redis, and requires a separate HTTPS proxy.
4. For production Redis, prefer private ElastiCache/Valkey or an equivalent
   secured Redis-compatible service with TLS (`rediss://`), authentication,
   memory alarms and noeviction. Avoid snapshots/backups if the requirement
   is truly no retained search history. Expiry alone does not erase logs/backups.
5. Use Redis as the initial broker or provision an SQS queue named `lite-search`.
   Set `CELERY_BROKER_URL=sqs://`, `LITE_TASK_QUEUE=lite-search`, and `AWS_REGION`.
   Use an EC2 task/instance role, not hard-coded AWS credentials. Allow only the
   required SQS send/receive/delete/change-visibility/get-attributes operations
   (plus queue discovery/creation only if required). Set an existing queue's
   visibility timeout to at least 900 seconds; Celery's setting does not change
   an existing/predefined queue. Configure a dead-letter queue and alarms.
6. Choose a Linux-compatible generator: Ollama on adequately sized hardware,
   or a Bedrock model with Converse support. Set `LITE_BEDROCK_MODEL_ID` and grant
   the role narrowly scoped model invocation permissions. AWS model access,
   IAM and live inference have not been provisioned or tested here. MLX LoRA
   runs on Apple Silicon; it cannot simply be moved to ordinary Linux EC2.
7. Build React with the API URL configured for your HTTPS API. Upload `build/`
   to a private S3 bucket behind CloudFront with origin access control. Rewrite
   client routes to index.html and do not cache API/workspace responses.
8. Use `config.workspace_settings` for Django. It disables the legacy global
   endpoints and the global CSRF-bypass middleware, limits CORS, requires a
   secret and restricts hosts. Add WAF or ingress rate limits and optionally
   Cognito/OIDC account authentication before opening an unrestricted public
   service. Anonymous capabilities alone are not abuse prevention.
9. Persistent application data is not required by this workspace flow. Add RDS
   PostgreSQL only for accounts, billing or explicit saved libraries, with data
   retention rules. Do not reintroduce global latest-search state in RDS.
10. Add CloudWatch alarms for queue age, 429/5xx rates, memory, model latency,
    Redis capacity and generation usage. Log request/job identifiers and timing,
    never bearer tokens, full PDFs, questions or credentials by default.
11. Run concurrent live load tests with realistic PDFs and generation, record
    p50/p95, failures and memory, then adjust workers and machine size. Test
    dependency outages, expired workspaces and worker restarts. Deploy gradually.

For a single-host container trial after filling the env file:

```sh
docker compose -f compose.workspace.yml up --build -d
```

## Testing and remaining work

```sh
backend/venv/bin/pip install -r backend/requirements-dev.txt
backend/venv/bin/python backend/manage.py test api.tests api.test_workspaces --noinput
CI=true npm test -- --watchAll=false --runInBand
npm run build
```

Unit tests exercise API authorization, ten distinct workspace identities, expiry,
selection scope, stale revisions, limits, queue failures, invalid XML and local
refinement. That is not a substitute for a live multi-user load test.

No AWS resources were created. Existing answering LoRA remains experimental;
there is no new adapter training or demonstrated LoRA gain in this change.
Embedding LoRA needs a paper-disjoint relevance dataset and baseline comparison
before implementation is justified. There is no new Recall@K/MRR result or
before/after speed claim. Citation IDs/page links help verification but are not a
faithfulness guarantee. Missing/invalid citations and obvious repeated-line
generation are withheld (`answer_status=needs_review`); retrieved evidence remains
visible. A syntactically valid citation is not proof its claim is supported.
The local 0.5B base model and existing LoRA both showed answer-quality failures
in live checks, so neither has established production answer quality. Evaluate a
more capable configured generator before release. Full OCR, accounts, exact token accounting, distributed
tracing and a labeled quality benchmark remain future work.

## Latest local verification

46 backend tests and 10 frontend tests pass; the React production build succeeds.

On December 14, 2026, a browser run completed a real 100-paper search, rendered
a nonblank timeline (14,868 nontransparent canvas pixels), narrowed a pancreatic
cancer follow-up to two papers, and restored the original collection. The mobile
390px viewport had no horizontal overflow. A real 23-page PDF produced 46
page-aware chunks; the generation path returned page-linked passages. These are
smoke checks, not retrieval-relevance or answer-faithfulness scores.

The ten-user HTTP smoke command is:

```sh
backend/venv/bin/python backend/scripts/smoke_workspaces.py --users 10
```

One run completed workspace creation/read and cross-token rejection in 0.267s
overall (median creation+read 0.042s, maximum 0.241s). It deliberately excludes
arXiv, PDF extraction and inference, and must not be described as ten-user RAG
throughput. It does not establish p95 generation latency or cloud capacity.

References: [arXiv API guide](https://info.arxiv.org/help/api/user-manual.html),
[Celery SQS](https://docs.celeryq.dev/en/stable/getting-started/backends-and-brokers/sqs.html).
