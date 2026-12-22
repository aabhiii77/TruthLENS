"""Allowlisted, reproducible sparse text features."""
import unicodedata

from scipy.sparse import hstack, csr_matrix
from sklearn.feature_extraction.text import TfidfVectorizer

ALLOWED = {
    "SETTING_1": {"record_id", "source_dataset_id", "source_dataset_revision", "source_split", "scenario_id", "previous_guideline", "updated_guideline", "text"},
    "SETTING_2": {"record_id", "source_dataset_id", "source_dataset_revision", "source_split", "scenario_id", "previous_guideline", "updated_guideline", "text", "previous_label"},
}


def normalize_text(value):
    if not isinstance(value, str):
        raise ValueError("text must be a string")
    return " ".join(unicodedata.normalize("NFC", value).split())


def candidate_texts(rows, setting):
    if setting not in ALLOWED:
        raise ValueError(f"unsupported setting: {setting}")
    texts = []
    for row in rows:
        extra = set(row) - ALLOWED[setting]
        if extra:
            raise ValueError(f"unauthorized candidate fields: {sorted(extra)}")
        if not ALLOWED[setting].issubset(row):
            raise ValueError("candidate missing required setting fields")
        if row["scenario_id"] not in {"A01", "A02", "A03", "A04"}:
            raise ValueError("unsupported scenario")
        if setting == "SETTING_2" and type(row["previous_label"]) is not int or setting == "SETTING_2" and row["previous_label"] not in (0, 1):
            raise ValueError("previous_label must be binary")
        texts.append(normalize_text(row["text"]))
    return texts


def make_vectorizer(config):
    return TfidfVectorizer(analyzer="word", ngram_range=tuple(config["ngram_range"]), max_features=config["max_features"], min_df=config["min_df"], sublinear_tf=config["sublinear_tf"], lowercase=True, stop_words=None, dtype=__import__("numpy").float64)


def matrix_for(rows, setting, vectorizer, *, fit=False, config=None):
    texts = candidate_texts(rows, setting)
    text_matrix = vectorizer.fit_transform(texts) if fit else vectorizer.transform(texts)
    if setting == "SETTING_2":
        return hstack([text_matrix, csr_matrix([[r["previous_label"]] for r in rows])], format="csr")
    return text_matrix.tocsr()
