import json

import pytest

from truthlens.config import SampleConfig
from truthlens.datasets import loader


def test_cache_key_tracks_sampling_config():
    a = SampleConfig(train_samples=5, seed=42)
    b = SampleConfig(train_samples=5, seed=43)
    assert loader.cache_key("train", a) != loader.cache_key("train", b)
    assert loader.cache_key("test", a) != loader.cache_key("train", a)


def test_cached_samples_reused(monkeypatch, tmp_path):
    config = SampleConfig(train_samples=1, validation_samples=1, test_samples=1)
    path = loader.sample_path(tmp_path, "train", config)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"text": "cached"}) + "\n", encoding="utf-8")
    request = {"dataset": loader.DATASET_ID, "split": "train", "configuration": "default", **config.as_dict()}
    loader._write_manifest(path, {"configuration_key": loader.cache_key("train", config), "request": request,
                                  "acquired_at_utc": "2026-12-10T00:00:00+00:00", "rows_written": 1,
                                  "sha256": loader._sha256(path)})
    monkeypatch.setattr("datasets.load_dataset", lambda *a, **kw: pytest.fail("unexpected network loader"))
    rows, metadata = loader.load_sample("train", 1, config, tmp_path)
    assert rows == [{"text": "cached"}]
    assert metadata["cached"] is True


def test_corrupt_cached_sample_is_rejected(monkeypatch, tmp_path):
    config = SampleConfig(1, 1, 1)
    path = loader.sample_path(tmp_path, "train", config)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{"text":"original"}\n', encoding="utf-8")
    request = {"dataset": loader.DATASET_ID, "split": "train", "configuration": "default", **config.as_dict()}
    loader._write_manifest(path, {"configuration_key": loader.cache_key("train", config), "request": request,
                                  "acquired_at_utc": "2026-12-10T00:00:00+00:00", "rows_written": 1,
                                  "sha256": loader._sha256(path)})
    path.write_text('{"text":"tampered"}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="checksum mismatch"):
        loader.load_sample("train", 1, config, tmp_path)


def test_partial_stream_is_reported(monkeypatch, tmp_path):
    class FakeStream:
        def shuffle(self, **kwargs):
            return self
        def take(self, limit):
            return iter([{"text": "only row"}])
    monkeypatch.setattr("datasets.load_dataset", lambda *args, **kwargs: FakeStream())
    rows, metadata = loader.load_sample("train", 3, SampleConfig(3, 1, 1), tmp_path, refresh=True)
    assert len(rows) == 1
    assert metadata["partial"] is True


def test_atomic_jsonl_failure_does_not_leave_target(tmp_path):
    target = tmp_path / "sample.jsonl"
    def broken():
        yield {"text": "ok"}
        raise RuntimeError("simulated source failure")
    with pytest.raises(RuntimeError):
        loader._atomic_jsonl(target, broken())
    assert not target.exists()
    assert not list(tmp_path.glob("*.tmp"))


def test_load_failure_is_reported(monkeypatch, tmp_path):
    def fail(*args, **kwargs):
        raise OSError("offline fixture")
    monkeypatch.setattr("datasets.load_dataset", fail)
    with pytest.raises(OSError, match="offline fixture"):
        loader.load_sample("train", 1, SampleConfig(1, 1, 1), tmp_path, refresh=True)


@pytest.mark.parametrize("split,limit", [("bad", 1), ("train", 0), ("test", -3)])
def test_invalid_loader_configuration(split, limit, tmp_path):
    with pytest.raises(ValueError):
        loader.load_sample(split, limit, SampleConfig(1, 1, 1), tmp_path)
