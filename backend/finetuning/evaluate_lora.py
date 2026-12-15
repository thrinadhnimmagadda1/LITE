#!/usr/bin/env python3
"""Compare base and LoRA outputs on the synthetic held-out split."""

import argparse
import json
import re
import time
from collections import Counter
from pathlib import Path

from mlx_lm import generate, load
from mlx_lm.sample_utils import make_logits_processors


def token_f1(prediction, reference):
    predicted = Counter(re.findall(r"[a-z0-9]+", prediction.lower()))
    expected = Counter(re.findall(r"[a-z0-9]+", reference.lower()))
    overlap = sum((predicted & expected).values())
    if not overlap:
        return 0.0
    precision = overlap / max(1, sum(predicted.values()))
    recall = overlap / max(1, sum(expected.values()))
    return 2 * precision * recall / (precision + recall)


def prompt_from(example, tokenizer):
    return tokenizer.apply_chat_template(
        example["messages"][:-1], tokenize=False, add_generation_prompt=True
    )


def evaluate(model_name, adapter_path, examples, max_tokens):
    model, tokenizer = load(model_name, adapter_path=adapter_path)
    outputs, latencies = [], []
    for example in examples:
        started = time.perf_counter()
        output = generate(
            model, tokenizer, prompt_from(example, tokenizer),
            max_tokens=max_tokens,
            logits_processors=make_logits_processors(repetition_penalty=1.12),
            verbose=False,
        ).strip()
        latencies.append((time.perf_counter() - started) * 1000)
        reference = example["messages"][-1]["content"]
        outputs.append({
            "paper_id": example["metadata"]["paper_id"],
            "task": example["metadata"]["task"],
            "citation_valid": "[1]" in output,
            "reference_token_f1": round(token_f1(output, reference), 4),
            "output": output,
        })
    return {
        "examples": len(outputs),
        "citation_format_rate": round(sum(row["citation_valid"] for row in outputs) / len(outputs), 4),
        "mean_reference_token_f1": round(
            sum(row["reference_token_f1"] for row in outputs) / len(outputs), 4
        ),
        "mean_latency_ms": round(sum(latencies) / len(latencies), 2),
        "outputs": outputs,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default="mlx-community/Qwen2.5-0.5B-Instruct-4bit")
    parser.add_argument("--adapter-path", required=True)
    parser.add_argument("--data", default="data/test.jsonl")
    parser.add_argument("--max-examples", type=int, default=12)
    parser.add_argument("--max-tokens", type=int, default=96)
    parser.add_argument("--output", default="evaluation/lora_synthetic_report.json")
    args = parser.parse_args()

    examples = [json.loads(line) for line in Path(args.data).read_text().splitlines() if line.strip()]
    examples = examples[:args.max_examples]
    if not examples:
        raise SystemExit("No held-out examples found")
    report = {
        "dataset_type": "synthetic citation-format supervision",
        "warning": "These metrics measure held-out formatting/reference overlap, not general research truthfulness.",
        "base": evaluate(args.model, None, examples, args.max_tokens),
        "lora": evaluate(args.model, args.adapter_path, examples, args.max_tokens),
    }
    report["improvement"] = {
        "citation_format_rate_absolute": round(
            report["lora"]["citation_format_rate"] - report["base"]["citation_format_rate"], 4
        ),
        "reference_token_f1_absolute": round(
            report["lora"]["mean_reference_token_f1"] - report["base"]["mean_reference_token_f1"], 4
        ),
    }
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
