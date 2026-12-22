"""Dataset constants and deterministic sample configuration."""
from dataclasses import asdict, dataclass

DATASET_ID = "google/civil_comments"
DATASET_URL = "https://huggingface.co/datasets/google/civil_comments"
TFDS_URL = "https://www.tensorflow.org/datasets/catalog/civil_comments"
LABELS = ("toxicity", "severe_toxicity", "obscene", "threat", "insult", "identity_attack", "sexual_explicit")
EXPECTED_SPLITS = {"train": 1_804_874, "validation": 97_320, "test": 97_320}


@dataclass(frozen=True)
class SampleConfig:
    train_samples: int = 5000
    validation_samples: int = 1000
    test_samples: int = 1000
    seed: int = 42
    revision: str | None = None
    shuffle_buffer: int = 10000

    def __post_init__(self):
        for field in ("train_samples", "validation_samples", "test_samples", "shuffle_buffer"):
            value = getattr(self, field)
            if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
                raise ValueError(f"{field} must be a positive integer")
        if not isinstance(self.seed, int) or isinstance(self.seed, bool) or self.seed < 0:
            raise ValueError("seed must be a non-negative integer")

    def as_dict(self):
        return asdict(self)
