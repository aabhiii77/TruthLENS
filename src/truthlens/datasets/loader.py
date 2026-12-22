"""Bounded Hugging Face streaming loader and configuration-keyed JSONL cache."""
import hashlib
import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from truthlens.config import DATASET_ID


def cache_key(split, config):
    payload = {"dataset": DATASET_ID, "split": split, **config.as_dict()}
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:20]


def sample_path(cache_dir, split, config):
    return Path(cache_dir) / f"{split}-{cache_key(split, config)}.jsonl"


def _atomic_jsonl(path, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    count = 0
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as out:
            for record in records:
                out.write(json.dumps(dict(record), ensure_ascii=False, allow_nan=False) + "\n")
                count += 1
        os.replace(temp, path)
        return count
    except Exception:
        try:
            os.unlink(temp)
        except OSError:
            pass
        raise


def _sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _manifest_path(path):
    return path.with_suffix(".meta.json")


def _write_manifest(path, manifest):
    meta = _manifest_path(path)
    fd, temp = tempfile.mkstemp(prefix=meta.name + ".", suffix=".tmp", dir=meta.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump(manifest, out, indent=2, allow_nan=False)
            out.write("\n")
        os.replace(temp, meta)
    except Exception:
        try:
            os.unlink(temp)
        except OSError:
            pass
        raise


def load_sample(split, limit, config, cache_dir=Path("data/raw"), refresh=False):
    """Fetch at most limit rows from one official split; never materialize full split."""
    if split not in ("train", "validation", "test"):
        raise ValueError(f"unsupported split: {split}")
    if not isinstance(limit, int) or isinstance(limit, bool) or limit <= 0:
        raise ValueError("sample limit must be a positive integer")
    destination = sample_path(cache_dir, split, config)
    if destination.exists() and not refresh:
        manifest_path = _manifest_path(destination)
        if not manifest_path.exists():
            raise ValueError(f"matching cache lacks integrity metadata; rerun with --refresh: {destination.name}")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        actual_hash = _sha256(destination)
        expected = {"dataset": DATASET_ID, "split": split, "configuration": "default", **config.as_dict()}
        if manifest.get("configuration_key") != cache_key(split, config) or manifest.get("request") != expected:
            raise ValueError(f"cache manifest does not match requested configuration: {destination.name}")
        if manifest.get("sha256") != actual_hash:
            raise ValueError(f"cached sample checksum mismatch; rerun with --refresh: {destination.name}")
        with destination.open(encoding="utf-8") as stream:
            rows = [json.loads(line) for line in stream if line.strip()]
        limit_rows = getattr(config, {"train": "train_samples", "validation": "validation_samples", "test": "test_samples"}[split])
        return rows, {"cached": True, "integrity_verified": True, "path": str(destination), "rows_written": len(rows), "sha256": actual_hash,
                      "acquired_at_utc": manifest["acquired_at_utc"], "partial": len(rows) < limit_rows}
    try:
        from datasets import load_dataset
    except ImportError as exc:
        raise RuntimeError("Install dependencies with: python -m pip install -e .[dev]") from exc
    kwargs = {"split": split, "streaming": True}
    if config.revision:
        kwargs["revision"] = config.revision
    stream = load_dataset(DATASET_ID, **kwargs)
    stream = stream.shuffle(seed=config.seed, buffer_size=config.shuffle_buffer)
    written = _atomic_jsonl(destination, stream.take(limit))
    digest = _sha256(destination)
    request = {"dataset": DATASET_ID, "split": split, "configuration": "default", **config.as_dict()}
    acquired = datetime.now(timezone.utc).isoformat()
    _write_manifest(destination, {"configuration_key": cache_key(split, config), "request": request,
                                  "acquired_at_utc": acquired, "rows_written": written, "sha256": digest})
    with destination.open(encoding="utf-8") as source:
        rows = [json.loads(line) for line in source if line.strip()]
    return rows, {"cached": False, "integrity_verified": True, "path": str(destination), "rows_written": written, "sha256": digest,
                  "acquired_at_utc": acquired, "partial": written < limit}
