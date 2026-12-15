import json
import random
import re
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand

from api.models import Paper


SYSTEM_PROMPT = (
    "You are LITE, a citation-grounded research assistant. Answer only from the "
    "supplied evidence, use [1] after factual statements, and explicitly state "
    "when the evidence does not establish an answer."
)


def sentences(text):
    return [part.strip() for part in re.split(r"(?<=[.!?])\s+", text or "") if part.strip()]


def limitation_from(abstract):
    terms = ("limitation", "limited", "however", "challenge", "bottleneck", "future work")
    for sentence in sentences(abstract):
        if any(term in sentence.lower() for term in terms):
            return sentence
    return "The supplied evidence does not state a specific limitation."


def example_for(paper, task):
    evidence = f"[1] Paper title: {paper.title}\nEvidence: {paper.abstract.strip()}"
    summary = " ".join(sentences(paper.abstract)[:2]).strip()
    if task == "summary":
        instruction = "Give a concise evidence-grounded summary of the paper's main contribution."
        response = f"Key contribution: {summary} [1]"
    elif task == "limitation":
        instruction = "What limitation or unresolved issue is explicitly supported by the evidence?"
        response = f"Limitation: {limitation_from(paper.abstract)} [1]"
    else:
        instruction = "Write a two-part research briefing with an evidence summary and a caution."
        response = (
            f"Evidence summary: {summary} [1]\n"
            f"Caution: {limitation_from(paper.abstract)} [1]"
        )
    return {
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"{instruction}\n\n{evidence}"},
            {"role": "assistant", "content": response},
        ],
        "metadata": {
            "paper_id": paper.arxiv_id,
            "task": task,
            "synthetic": True,
            "expected_citation": "[1]",
        },
    }


class Command(BaseCommand):
    help = "Create a synthetic, citation-format LoRA dataset from imported paper abstracts."

    def add_arguments(self, parser):
        parser.add_argument("--output-dir", default="finetuning/data")
        parser.add_argument("--seed", type=int, default=42)
        parser.add_argument("--max-papers", type=int, default=0)
        parser.add_argument(
            "--include-limitations",
            action="store_true",
            help="Include experimental limitation labels derived from abstracts.",
        )

    def handle(self, *args, **options):
        papers = list(Paper.objects.exclude(abstract="").order_by("arxiv_id"))
        if options["max_papers"]:
            papers = papers[:options["max_papers"]]
        if len(papers) < 10:
            self.stderr.write("At least 10 papers with abstracts are required.")
            return

        tasks = ["summary", "briefing"]
        if options["include_limitations"]:
            tasks.append("limitation")
        random.Random(options['seed']).shuffle(papers)
        train_end = int(len(papers) * 0.8)
        valid_end = int(len(papers) * 0.9)
        paper_splits = {'train': papers[:train_end], 'valid': papers[train_end:valid_end], 'test': papers[valid_end:]}
        splits = {
            split: [example_for(paper, task) for paper in group for task in tasks]
            for split, group in paper_splits.items()
        }

        output_dir = Path(settings.BASE_DIR) / options["output_dir"]
        output_dir.mkdir(parents=True, exist_ok=True)
        for split, rows in splits.items():
            (output_dir / f"{split}.jsonl").write_text(
                "".join(json.dumps(row) + "\n" for row in rows)
            )
        manifest = {
            "dataset_type": "synthetic citation-format supervision",
            "source": "LITE paper titles and abstracts",
            "tasks": tasks,
            "seed": options["seed"],
            "papers": len(papers),
            "split_unit": "paper_id",
            "paper_ids": {split: [paper.arxiv_id for paper in group] for split, group in paper_splits.items()},
            "examples": {split: len(rows) for split, rows in splits.items()},
            "warning": "Do not represent this dataset as human-labelled research reasoning data.",
        }
        (output_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        self.stdout.write(self.style.SUCCESS(json.dumps(manifest, indent=2)))
