# LITE Research LoRA

## Paper Chat Integration

Expand a paper and use **Answer model** to choose Ollama, Qwen base, or Qwen +
Research LoRA. Both Qwen choices receive the same retrieved PDF evidence and
prompt. The adapter is an existing experimental abstract-format adapter, not a
model validated for full-PDF reasoning. Missing citations are reported, never
inserted to make an answer look grounded. An unavailable selected Qwen server
returns an explicit error rather than silently using another model.

From `backend`, start the adapter server:

```bash
./finetuning/serve_lora.sh
```

For the same-model base comparison, start a second server:

```bash
LITE_MLX_MODE=base ./finetuning/serve_lora.sh
```

Ports default to 8081 (adapter) and 8082 (base). Override Django endpoints using
`LITE_MLX_URL` and `LITE_MLX_BASE_URL`. No API key is needed. LoRA does not improve
clustering or retrieval by itself. Verify citation support manually; syntactically
valid evidence markers do not establish factual correctness.

The dataset generator now keeps paper IDs disjoint across train/validation/test.
Use a new output directory to preserve the historical experiment artifacts, e.g.
`manage.py prepare_lora_dataset --output-dir finetuning/data-paper-split`.
Old metrics used example-level splits and do not establish unseen-paper gains.

This optional adapter is intended to adapt a small local model to LITE's research-answering format: concise evidence summaries and structured briefings with `[1]` citations. It does **not** replace hybrid retrieval. Fine-tuning can memorize training material, so paper-disjoint splits and held-out evaluation are necessary; format supervision alone does not establish factual accuracy.

## 1. Create the synthetic starter dataset

```bash
cd backend
venv/bin/python manage.py prepare_lora_dataset
```

The generated dataset is synthetic supervision derived from titles and abstracts. It is suitable for validating the fine-tuning pipeline and citation format, but must not be presented as human-labelled research reasoning data. Experimental limitation labels can be added with `--include-limitations`, but they are intentionally excluded from the default small-model adapter.

## 2. Train on Apple Silicon

```bash
cd backend
./finetuning/train_lora.sh
```

The default base model is `mlx-community/Qwen2.5-0.5B-Instruct-4bit`, chosen to fit on an M-series Mac with 16 GB memory. The adapter is written to `finetuning/models/lite-research-lora-v2/`.

## 3. Evaluate base versus LoRA

```bash
./.venv/bin/python finetuning/evaluate_lora.py \
  --adapter-path finetuning/models/lite-research-lora-v2 \
  --data finetuning/data/test.jsonl
```

This reports citation-format rate, held-out reference-token F1, and mean generation latency. Build a manually judged evaluation set before making claims about factuality, faithfulness, or general research quality.

## 4. Serve the adapter

```bash
./finetuning/serve_lora.sh
```

Set the Django environment variables below to use the adapter in LITE:

```text
LITE_GENERATION_PROVIDER=mlx_lora
LITE_MLX_URL=http://127.0.0.1:8081/v1/chat/completions
```
