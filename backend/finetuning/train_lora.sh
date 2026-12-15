#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
MLX_PYTHON="${LITE_MLX_PYTHON:-$PROJECT_ROOT/.venv/bin/python}"
MODEL="${LITE_LORA_BASE_MODEL:-mlx-community/Qwen2.5-0.5B-Instruct-4bit}"
DATA_DIR="${LITE_LORA_DATA_DIR:-$SCRIPT_DIR/data}"
ADAPTER_PATH="${LITE_LORA_ADAPTER_PATH:-$SCRIPT_DIR/models/lite-research-lora-v2}"
ITERS="${LITE_LORA_ITERS:-150}"

mkdir -p "$ADAPTER_PATH"
exec "$MLX_PYTHON" -m mlx_lm lora \
  --model "$MODEL" \
  --train \
  --data "$DATA_DIR" \
  --adapter-path "$ADAPTER_PATH" \
  --iters "$ITERS" \
  --batch-size 1 \
  --num-layers 8 \
  --learning-rate 1e-5 \
  --steps-per-report 10 \
  --steps-per-eval 25 \
  --save-every 50 \
  --max-seq-length 768 \
  --mask-prompt
