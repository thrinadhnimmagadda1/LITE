import json
import math
import statistics
import time
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from api.retrieval import retrieve


class Command(BaseCommand):
    help = "Evaluate hybrid retrieval using a JSONL question set."

    def add_arguments(self, parser):
        parser.add_argument("--dataset", required=True)
        parser.add_argument("--output")
        parser.add_argument("--k", type=int, default=10)
        parser.add_argument("--no-reranker", action="store_true")

    def handle(self, *args, **options):
        dataset_path = Path(options["dataset"])
        if not dataset_path.exists():
            raise CommandError(f"Dataset not found: {dataset_path}")

        examples = []
        for line_number, line in enumerate(dataset_path.read_text().splitlines(), start=1):
            if not line.strip():
                continue
            try:
                example = json.loads(line)
            except json.JSONDecodeError as exc:
                raise CommandError(f"Invalid JSON on line {line_number}: {exc}") from exc
            if not example.get("question") or not example.get("relevant_paper_ids"):
                raise CommandError(
                    f"Line {line_number} requires question and relevant_paper_ids"
                )
            examples.append(example)

        if not examples:
            raise CommandError("Dataset has no evaluation examples")

        k = max(1, options["k"])
        rows = []
        for example in examples:
            baseline_started_at = time.perf_counter()
            baseline_evidence, baseline_metrics = retrieve(
                example["question"],
                candidate_limit=max(20, k),
                result_limit=k,
                use_reranker=False,
                strategy="dense",
            )
            baseline_latency = (time.perf_counter() - baseline_started_at) * 1000

            improved_started_at = time.perf_counter()
            improved_evidence, improved_metrics = retrieve(
                example["question"],
                candidate_limit=max(20, k),
                result_limit=k,
                use_reranker=not options["no_reranker"],
                strategy="hybrid",
            )
            improved_latency = (time.perf_counter() - improved_started_at) * 1000

            baseline_ids = list(dict.fromkeys(
                item["chunk"].paper.arxiv_id for item in baseline_evidence
            ))
            improved_ids = list(dict.fromkeys(
                item["chunk"].paper.arxiv_id for item in improved_evidence
            ))
            relevant_ids = set(example["relevant_paper_ids"])
            baseline_rank = next(
                (index for index, paper_id in enumerate(baseline_ids, start=1) if paper_id in relevant_ids),
                None,
            )
            improved_rank = next(
                (index for index, paper_id in enumerate(improved_ids, start=1) if paper_id in relevant_ids),
                None,
            )
            rows.append({
                "question": example["question"],
                "baseline": {
                    "ranked_paper_ids": baseline_ids,
                    f"recall@{k}": len(set(baseline_ids) & relevant_ids) / len(relevant_ids),
                    "reciprocal_rank": 1 / baseline_rank if baseline_rank else 0,
                    "latency_ms": round(baseline_latency, 2),
                    "retrieval_metrics": baseline_metrics,
                },
                "hybrid_reranked": {
                    "ranked_paper_ids": improved_ids,
                    f"recall@{k}": len(set(improved_ids) & relevant_ids) / len(relevant_ids),
                    "reciprocal_rank": 1 / improved_rank if improved_rank else 0,
                    "latency_ms": round(improved_latency, 2),
                    "retrieval_metrics": improved_metrics,
                },
            })

        baseline_recall = statistics.mean(row["baseline"][f"recall@{k}"] for row in rows)
        improved_recall = statistics.mean(row["hybrid_reranked"][f"recall@{k}"] for row in rows)
        baseline_mrr = statistics.mean(row["baseline"]["reciprocal_rank"] for row in rows)
        improved_mrr = statistics.mean(row["hybrid_reranked"]["reciprocal_rank"] for row in rows)
        improved_latencies = [row["hybrid_reranked"]["latency_ms"] for row in rows]
        p95_index = max(0, math.ceil(len(improved_latencies) * 0.95) - 1)
        report = {
            "examples": len(rows),
            "k": k,
            "reranker_enabled": not options["no_reranker"],
            "dense_baseline": {
                f"mean_recall@{k}": round(baseline_recall, 4),
                "mrr": round(baseline_mrr, 4),
                "mean_latency_ms": round(statistics.mean(row["baseline"]["latency_ms"] for row in rows), 2),
            },
            "hybrid_reranked": {
                f"mean_recall@{k}": round(improved_recall, 4),
                "mrr": round(improved_mrr, 4),
                "mean_latency_ms": round(statistics.mean(improved_latencies), 2),
                "p95_latency_ms": round(sorted(improved_latencies)[p95_index], 2),
            },
            "improvement": {
                f"recall@{k}_absolute": round(improved_recall - baseline_recall, 4),
                "mrr_absolute": round(improved_mrr - baseline_mrr, 4),
            },
            "results": rows,
        }
        rendered = json.dumps(report, indent=2)
        if options.get("output"):
            Path(options["output"]).write_text(rendered + "\n")
        self.stdout.write(rendered)
