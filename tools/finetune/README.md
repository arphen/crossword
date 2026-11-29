# Local NYT Clue Fine-Tuning & Archive Deduplication Pipeline

Strictly local-only dataset curation, QLoRA fine-tuning (`mlx-lm` 4-bit on Apple Silicon), evaluation, and serving for private crossword clue generation.

## Guardrails

- **Local-only**: Curated datasets, trained LoRA adapters, evaluation receipts, and `archive_index.sqlite` live exclusively under `instance/finetune/` (which is gitignored).
- **Zero leakage into git**: Never commit or copy real NYT clue text, datasets, or trained adapters into git or `docs/evidence/`. All receipts emitted by these scripts are strictly counts-only.
- **Loopback-only serving**: `serve_mlx_lora.sh` and `eval_mlx_lora.py` enforce loopback addresses (`127.0.0.1`, `localhost`, `::1`).

## Prerequisites

The base `crossword` virtualenv does not bundle `mlx-lm` (macOS Apple Silicon only). Create or use a local Python 3.13 venv with `mlx-lm` installed:

```sh
python3 -m venv instance/finetune/.mlx-venv
instance/finetune/.mlx-venv/bin/pip install -U mlx-lm
```

## 1. Curate Dataset & Build Archive Deduplication Index

Scans the local puzzle archive (default `/Users/swozny/projects/crossword_clue_answer_examples`), indexes **all** archive `(answer, clue)` pairs into `instance/finetune/archive_index.sqlite`, filters cross-references / theme-dependent / malformed / answer-leaking clues, balances weekdays and clue styles, and splits strictly by answer into `train.jsonl`, `valid.jsonl`, and `test.jsonl`:

```sh
uv run --no-sync python tools/finetune/curate_nyt_clues.py \
  --source-dir /Users/swozny/projects/crossword_clue_answer_examples \
  --min-year 2000 \
  --max-year 2018 \
  --out-dir instance/finetune/dataset \
  --dedup-db instance/finetune/archive_index.sqlite \
  --max-examples 80000 \
  --seed 42
```

## 2. Dry-Run & 4-Bit QLoRA Training (16 GB Apple M3)

Validate the curated JSONL files, generate `lora_config.yaml`, and check Apple Silicon / `mlx-lm` readiness without touching the GPU:

```sh
uv run --no-sync python tools/finetune/train_mlx_lora.py --dry-run
```

Run training using the MLX venv Python:

```sh
instance/finetune/.mlx-venv/bin/python tools/finetune/train_mlx_lora.py \
  --model mlx-community/Qwen3-8B-4bit \
  --run-name nyt-clue-qwen3-8b \
  --iters 1500
```

Other 16 GB-friendly 4-bit defaults include `mlx-community/Qwen3.5-9B-MLX-4bit` and `mlx-community/gemma-4-e4b-it-4bit`.

## 3. Serve Locally & Connect `crossword`

Launch `mlx_lm.server` on `127.0.0.1:8080`:

```sh
MLX_PYTHON=instance/finetune/.mlx-venv/bin/python \
MLX_MODEL=mlx-community/Qwen3-8B-4bit \
MLX_ADAPTER_PATH=instance/finetune/adapters/nyt-clue-qwen3-8b \
bash tools/finetune/serve_mlx_lora.sh
```

Then run `crossword` with:

```sh
export CROSSWORD_LOCAL_OPENAI_URL=http://127.0.0.1:8080/v1
export CROSSWORD_PUZZLE_MODEL=local:mlx-community/Qwen3-8B-4bit
export CROSSWORD_ARCHIVE_DEDUP_DB=instance/finetune/archive_index.sqlite
```

## 4. Evaluate Originality, Style Adherence & Answer-Leak Rate

Evaluate any local OpenAI-compatible server (`mlx_lm.server`) or Ollama model against `test.jsonl` (outputs counts-only metrics):

```sh
uv run --no-sync python tools/finetune/eval_mlx_lora.py \
  --backend openai \
  --model mlx-community/Qwen3-8B-4bit \
  --test-file instance/finetune/dataset/test.jsonl \
  --dedup-db instance/finetune/archive_index.sqlite \
  --limit 200
```
