"""Reproducible mlx-lm 4-bit QLoRA trainer tailored for 16 GB Apple Silicon.

Generates an ``mlx_lm.lora`` YAML configuration, validates curated chat JSONL
splits (``train.jsonl``, ``valid.jsonl``, ``test.jsonl``), checks local runtime
readiness, and either exits cleanly on ``--dry-run`` or launches ``mlx_lm lora``.

All outputs (adapters, configs, receipts) stay under ``instance/finetune/``
and never enter git.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import platform
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_BASE_MODEL = "mlx-community/Qwen3-8B-4bit"
RECOMMENDED_MODELS = (
    "mlx-community/Qwen3-8B-4bit",
    "mlx-community/Qwen3.5-9B-MLX-4bit",
    "mlx-community/gemma-4-e4b-it-4bit",
)

DEFAULT_DATA_DIR = Path("instance/finetune/dataset")
DEFAULT_ADAPTER_ROOT = Path("instance/finetune/adapters")
DEFAULT_RUN_NAME = "nyt-clue-qwen3-8b"

_SAFE_RUN_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")


@dataclass(frozen=True)
class LoraTrainConfig:
    """Hyperparameters for 16 GB M3 4-bit QLoRA fine-tuning."""

    model: str = DEFAULT_BASE_MODEL
    data_dir: Path = DEFAULT_DATA_DIR
    adapter_path: Path = DEFAULT_ADAPTER_ROOT / DEFAULT_RUN_NAME
    max_seq_length: int = 256
    batch_size: int = 2
    grad_checkpoint: bool = True
    lora_layers: int = 16
    lora_rank: int = 16
    lora_alpha: int = 32
    lora_dropout: float = 0.05
    lora_scale: float = 2.0
    learning_rate: float = 1e-4
    iters: int = 1500
    val_batches: int = 25
    steps_per_report: int = 25
    steps_per_eval: int = 100
    save_every: int = 250
    seed: int = 42
    mask_prompt: bool = True

    def to_mlx_dict(self) -> dict[str, Any]:
        """Return the ``mlx_lm lora`` YAML config dictionary."""
        return {
            "model": self.model,
            "train": True,
            "data": str(self.data_dir),
            "fine_tune_type": "lora",
            "optimizer": "adamw",
            "seed": self.seed,
            "num_layers": self.lora_layers,
            "batch_size": self.batch_size,
            "iters": self.iters,
            "val_batches": self.val_batches,
            "learning_rate": self.learning_rate,
            "steps_per_report": self.steps_per_report,
            "steps_per_eval": self.steps_per_eval,
            "save_every": self.save_every,
            "max_seq_length": self.max_seq_length,
            "grad_checkpoint": self.grad_checkpoint,
            "adapter_path": str(self.adapter_path),
            "mask_prompt": self.mask_prompt,
            "lora_parameters": {
                "rank": self.lora_rank,
                "alpha": self.lora_alpha,
                "dropout": self.lora_dropout,
                "scale": self.lora_scale,
            },
        }


def _yaml_scalar(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    return json.dumps(str(value), ensure_ascii=False)


def dump_yaml(mapping: dict[str, Any], *, indent: int = 0) -> str:
    """Serialize a nested config dict to clean YAML without external deps."""
    lines: list[str] = []
    prefix = " " * indent
    for key, value in mapping.items():
        if isinstance(value, dict):
            lines.append(f"{prefix}{key}:")
            lines.append(dump_yaml(value, indent=indent + 2).rstrip("\n"))
        elif isinstance(value, list):
            lines.append(f"{prefix}{key}:")
            for item in value:
                lines.append(f"{prefix}  - {_yaml_scalar(item)}")
        else:
            lines.append(f"{prefix}{key}: {_yaml_scalar(value)}")
    return "\n".join(lines) + "\n"


def validate_jsonl_split(path: Path) -> int:
    """Validate an ``mlx-lm`` chat JSONL file and return its line count."""
    if not path.is_file():
        raise FileNotFoundError(f"Missing dataset split: {path}")
    count = 0
    with path.open("r", encoding="utf-8") as handle:
        for lineno, raw in enumerate(handle, start=1):
            stripped = raw.strip()
            if not stripped:
                continue
            try:
                record = json.loads(stripped)
            except ValueError as exc:
                raise ValueError(f"Invalid JSON in {path.name}:{lineno}") from exc
            messages = record.get("messages") if isinstance(record, dict) else None
            if not isinstance(messages, list) or len(messages) < 2:
                raise ValueError(f"Missing messages list in {path.name}:{lineno}")
            roles = [
                msg.get("role")
                for msg in messages
                if isinstance(msg, dict) and isinstance(msg.get("content"), str) and msg.get("content")
            ]
            if "user" not in roles or "assistant" not in roles:
                raise ValueError(f"Missing user/assistant content in {path.name}:{lineno}")
            count += 1
    if count == 0:
        raise ValueError(f"Dataset split is empty: {path.name}")
    return count


def validate_dataset_dir(data_dir: Path) -> dict[str, int]:
    """Validate required dataset JSONL splits and return counts only."""
    counts = {
        "train": validate_jsonl_split(data_dir / "train.jsonl"),
        "valid": validate_jsonl_split(data_dir / "valid.jsonl"),
    }
    test_path = data_dir / "test.jsonl"
    if test_path.is_file():
        counts["test"] = validate_jsonl_split(test_path)
    else:
        counts["test"] = 0
    return counts


def _system_ram_gb() -> float | None:
    try:
        page_size = os.sysconf("SC_PAGE_SIZE")
        pages = os.sysconf("SC_PHYS_PAGES")
    except (AttributeError, OSError, ValueError):
        return None
    if page_size <= 0 or pages <= 0:
        return None
    return round((page_size * pages) / (1024**3), 2)


def check_environment() -> dict[str, Any]:
    """Inspect runtime readiness without touching the GPU."""
    has_mlx = importlib.util.find_spec("mlx") is not None
    has_mlx_lm = importlib.util.find_spec("mlx_lm") is not None
    system = platform.system()
    machine = platform.machine()
    return {
        "python": platform.python_version(),
        "system": system,
        "machine": machine,
        "appleSilicon": system == "Darwin" and machine == "arm64",
        "ramGb": _system_ram_gb(),
        "mlxInstalled": has_mlx,
        "mlxLmInstalled": has_mlx_lm,
        "readyForGpuTrain": system == "Darwin" and machine == "arm64" and has_mlx and has_mlx_lm,
    }


def sanitize_run_name(run_name: str) -> str:
    cleaned = run_name.strip()
    if not cleaned or not _SAFE_RUN_NAME_RE.fullmatch(cleaned):
        raise ValueError("run_name must match ^[A-Za-z0-9._-]+$")
    return cleaned


def write_lora_config(config: LoraTrainConfig) -> Path:
    """Write ``lora_config.yaml`` into ``config.adapter_path``."""
    config.adapter_path.mkdir(parents=True, exist_ok=True)
    yaml_path = config.adapter_path / "lora_config.yaml"
    yaml_path.write_text(dump_yaml(config.to_mlx_dict()), encoding="utf-8")
    return yaml_path


def run_training(
    config: LoraTrainConfig,
    *,
    dry_run: bool = False,
    python_bin: str | None = None,
) -> dict[str, Any]:
    """Validate dataset, write config, and either dry-run or invoke ``mlx_lm lora``."""
    dataset_counts = validate_dataset_dir(config.data_dir)
    env_info = check_environment()
    yaml_path = write_lora_config(config)

    exe = python_bin or sys.executable
    command = [exe, "-m", "mlx_lm", "lora", "--config", str(yaml_path)]

    receipt: dict[str, Any] = {
        "version": "mlx-lora-train-v1",
        "dryRun": dry_run,
        "model": config.model,
        "adapterPath": str(config.adapter_path),
        "configPath": str(yaml_path),
        "datasetCounts": dataset_counts,
        "hyperparams": {
            "maxSeqLength": config.max_seq_length,
            "batchSize": config.batch_size,
            "gradCheckpoint": config.grad_checkpoint,
            "loraLayers": config.lora_layers,
            "loraRank": config.lora_rank,
            "learningRate": config.learning_rate,
            "iters": config.iters,
            "seed": config.seed,
        },
        "environment": env_info,
        "command": command,
        "status": "dry-run-ready" if dry_run else "pending",
    }

    if not dry_run:
        if not env_info["mlxLmInstalled"]:
            raise RuntimeError(
                "mlx_lm is not installed in this Python environment. "
                "Install mlx-lm in a local venv or pass --python-bin."
            )
        completed = subprocess.run(command, check=False)
        receipt["exitCode"] = completed.returncode
        receipt["status"] = "ok" if completed.returncode == 0 else "failed"
        receipt_path = config.adapter_path / "train_receipt.json"
        receipt_path.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        if completed.returncode != 0:
            raise RuntimeError(f"mlx_lm lora exited with code {completed.returncode}")
    else:
        receipt_path = config.adapter_path / "dry_run_receipt.json"
        receipt_path.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    return receipt


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default=DEFAULT_BASE_MODEL, help=f"Recommended: {', '.join(RECOMMENDED_MODELS)}")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    parser.add_argument("--adapter-root", type=Path, default=DEFAULT_ADAPTER_ROOT)
    parser.add_argument("--run-name", default=DEFAULT_RUN_NAME)
    parser.add_argument("--max-seq-length", type=int, default=256)
    parser.add_argument("--batch-size", type=int, default=2)
    parser.add_argument("--no-grad-checkpoint", action="store_true")
    parser.add_argument("--lora-layers", type=int, default=16)
    parser.add_argument("--lora-rank", type=int, default=16)
    parser.add_argument("--lora-alpha", type=int, default=32)
    parser.add_argument("--lora-dropout", type=float, default=0.05)
    parser.add_argument("--lora-scale", type=float, default=2.0)
    parser.add_argument("--learning-rate", type=float, default=1e-4)
    parser.add_argument("--iters", type=int, default=1500)
    parser.add_argument("--val-batches", type=int, default=25)
    parser.add_argument("--steps-per-report", type=int, default=25)
    parser.add_argument("--steps-per-eval", type=int, default=100)
    parser.add_argument("--save-every", type=int, default=250)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--python-bin", default=None)
    parser.add_argument("--dry-run", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    run_name = sanitize_run_name(args.run_name)
    config = LoraTrainConfig(
        model=args.model,
        data_dir=args.data_dir,
        adapter_path=args.adapter_root / run_name,
        max_seq_length=args.max_seq_length,
        batch_size=args.batch_size,
        grad_checkpoint=not args.no_grad_checkpoint,
        lora_layers=args.lora_layers,
        lora_rank=args.lora_rank,
        lora_alpha=args.lora_alpha,
        lora_dropout=args.lora_dropout,
        lora_scale=args.lora_scale,
        learning_rate=args.learning_rate,
        iters=args.iters,
        val_batches=args.val_batches,
        steps_per_report=args.steps_per_report,
        steps_per_eval=args.steps_per_eval,
        save_every=args.save_every,
        seed=args.seed,
    )
    receipt = run_training(config, dry_run=args.dry_run, python_bin=args.python_bin)
    print(json.dumps(receipt, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
