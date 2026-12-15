#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
MLX_PYTHON="${LITE_MLX_PYTHON:-$PROJECT_ROOT/.venv/bin/python}"
MODEL="${LITE_LORA_BASE_MODEL:-mlx-community/Qwen2.5-0.5B-Instruct-4bit}"
ADAPTER_PATH="${LITE_LORA_ADAPTER_PATH:-$SCRIPT_DIR/models/lite-research-lora-v2}"
PORT="${LITE_MLX_PORT:-8081}"
if [[ "${LITE_MLX_MODE:-lora}" == "base" ]]; then
  exec "$MLX_PYTHON" -m mlx_lm server --model "$MODEL" --port "${LITE_MLX_PORT:-8082}"
fi

if [[ ! -f "$ADAPTER_PATH/adapters.safetensors" ]]; then
  echo "Missing adapter weights: $ADAPTER_PATH/adapters.safetensors" >&2
  exit 1
fi

exec "$MLX_PYTHON" -m mlx_lm server \
  --model "$MODEL" \
  --adapter-path "$ADAPTER_PATH" \
  --port "$PORT"
