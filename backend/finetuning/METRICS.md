# LITE Research LoRA - Initial Experiment

> Historical exploratory results only. The original generator split examples,
> not papers, allowing examples from one paper in training and testing.
> These figures are NOT evidence of generalization to unseen papers or full-PDF
> question answering and should not be used as resume improvement claims.
> The generator now splits by paper ID; retraining and fresh evaluation are required.

## Setup

- Base model: `mlx-community/Qwen2.5-0.5B-Instruct-4bit`
- Adapter: LoRA, rank 8, 8 transformer layers
- Trainable parameters: 1.466M of 494.033M (0.297%)
- Hardware: Apple M3 with 16 GB unified memory
- Training: 80 steps, batch size 1, learning rate `1e-5`
- Final validation loss: `0.064`

## Dataset

- 100 imported research-paper abstracts
- 200 synthetic examples: concise evidence summaries and two-part research briefings
- Split: 160 train / 20 validation / 20 test
- Evaluation subset: first 12 held-out examples

The examples were created programmatically from titles and abstracts to validate the local fine-tuning pipeline and citation format. They are **not human-labelled research-reasoning data**.

## Held-Out Synthetic Results

| Metric | Base model | LITE LoRA | Change |
| --- | ---: | ---: | ---: |
| Citation-format rate (`[1]`) | 0.0% | 83.3% | +83.3 pp |
| Reference-token F1 | 0.411 | 0.651 | +0.240 |
| Mean generation latency | 538.85 ms | 523.26 ms | -2.9% |

## Runtime Smoke Test

The integrated Django research endpoint selected `model_source: mlx_lora` and produced a local answer in `775.29 ms` generation time. Hybrid retrieval and reranking are measured separately, so retrieval metrics such as Recall@K and MRR are unaffected by the LoRA adapter.

## What These Metrics Do Not Show

These numbers do not establish factuality, citation correctness, or general research-comparison quality. A manually judged evaluation set is required before claiming improvements on faithfulness, unsupported-claim rate, or human preference.
