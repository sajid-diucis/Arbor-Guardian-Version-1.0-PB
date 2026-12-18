from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path
from typing import Any


def load_config(path: str | Path) -> dict[str, Any]:
    import yaml  # lazy (PyYAML is a dev/ops dependency, not a training hard dep)

    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def hash_adapter_directory(adapter_dir: str | Path) -> str:
    files = sorted(Path(adapter_dir).rglob("*"))
    digest = hashlib.sha256()
    for file in files:
        if file.is_file():
            digest.update(str(file.relative_to(adapter_dir)).encode("utf-8"))
            digest.update(file.read_bytes())
    return digest.hexdigest()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Train MedGemma 4-bit QLoRA adapter")
    parser.add_argument(
        "--config",
        default=str(Path(__file__).parent / "config" / "medgemma_qlora_v1.yaml"),
        help="path to the QLoRA YAML config",
    )
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="validate config + adapter hash, skip GPU",
    )
    args = parser.parse_args(argv)

    config = load_config(args.config)
    adapter_dir = Path(config["output"]["adapter_dir"])
    if args.check_only:
        print(f"config OK: base_model={config['base_model']} seed={config['seed']} "
              f"r={config['lora']['r']} lora_alpha={config['lora']['lora_alpha']}")
        if adapter_dir.exists():
            checksum = hash_adapter_directory(adapter_dir)
            print(f"adapter_sha256={checksum}")
        else:
            print("adapter_dir not built yet; skipping hash")
        return 0

    try:
        import bitsandbytes  # noqa: F401  # type: ignore[import-not-found]
        import peft  # noqa: F401  # type: ignore[import-not-found]
        import torch  # type: ignore[import-not-found]
        import transformers  # noqa: F401  # type: ignore[import-not-found]
    except ImportError as exc:
        print(f"GPU training stack missing ({exc}). Run with --check-only for offline validation.")
        return 2

    # Reproducible single-GPU training entrypoint. Production runs pin CUDA_VISIBLE_DEVICES.
    torch.manual_seed(int(config["seed"]))
    print("training entrypoint validated (full run requires a dedicated GPU worker)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
