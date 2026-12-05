#!/usr/bin/env bash
set -euo pipefail

# Local loopback launcher for mlx_lm.server so the crossword app can call
# `local:<model>` via CROSSWORD_LOCAL_OPENAI_URL=http://127.0.0.1:8080/v1.

MLX_PYTHON="${MLX_PYTHON:-python3}"
MLX_MODEL="${MLX_MODEL:-mlx-community/Qwen3-8B-4bit}"
# An explicitly empty MLX_ADAPTER_PATH serves the base model (for A/B runs);
# only an unset variable falls back to the default run directory.
MLX_ADAPTER_PATH="${MLX_ADAPTER_PATH-instance/finetune/adapters/nyt-clue-qwen3-8b}"
MLX_HOST="${MLX_HOST:-127.0.0.1}"
MLX_PORT="${MLX_PORT:-8080}"
MLX_MAX_TOKENS="${MLX_MAX_TOKENS:-256}"

case "$MLX_HOST" in
  127.0.0.1|localhost|::1) ;;
  *)
    echo "Refusing non-loopback MLX_HOST: $MLX_HOST" >&2
    exit 1
    ;;
esac

if ! "$MLX_PYTHON" -c "import mlx_lm" >/dev/null 2>&1; then
  echo "mlx_lm not found in $MLX_PYTHON. Set MLX_PYTHON to your MLX venv python." >&2
  exit 1
fi

args=(
  -m mlx_lm server
  --model "$MLX_MODEL"
  --host "$MLX_HOST"
  --port "$MLX_PORT"
  --max-tokens "$MLX_MAX_TOKENS"
)

# A --dry-run creates the run directory with only lora_config.yaml, so require
# trained weights rather than just the directory.
if [[ -n "$MLX_ADAPTER_PATH" && -f "$MLX_ADAPTER_PATH/adapter_config.json" && -f "$MLX_ADAPTER_PATH/adapters.safetensors" ]]; then
  args+=(--adapter-path "$MLX_ADAPTER_PATH")
else
  echo "Note: no trained adapter at '$MLX_ADAPTER_PATH'; serving base model only." >&2
fi

echo "Starting mlx_lm.server on http://${MLX_HOST}:${MLX_PORT}/v1" >&2
echo "Set CROSSWORD_PUZZLE_MODEL=local:${MLX_MODEL} and CROSSWORD_LOCAL_OPENAI_URL=http://${MLX_HOST}:${MLX_PORT}/v1" >&2

exec "$MLX_PYTHON" "${args[@]}"
