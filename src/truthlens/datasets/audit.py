"""Provenance facts and suitability against annotation migration use cases."""
from truthlens.config import DATASET_ID, DATASET_URL, EXPECTED_SPLITS, TFDS_URL


def provenance():
    return {"dataset_id": DATASET_ID, "configuration": "default (Hugging Face)",
            "source_urls": [DATASET_URL, TFDS_URL], "revision": "UNKNOWN until resolved from Hub",
            "license": "CC0 1.0 (Hugging Face dataset card)",
            "usage_restrictions": "Card declares CC0 1.0; comments remain third-party user generated content. No user IDs are documented. Retain source citation and assess downstream privacy and content obligations.",
            "original_publisher": "Civil Comments archive; toxicity and identity annotation extension by Jigsaw/Conversation AI",
            "expected_split_sizes_documented": EXPECTED_SPLITS,
            "observed_population_split_sizes": "UNKNOWN; this audit streams bounded samples and does not count full split populations.",
            "annotation_fields": ["toxicity", "severe_toxicity", "obscene", "threat", "insult", "identity_attack", "sexual_explicit"],
            "metadata_status": "Documentation-derived; live metadata verification pending"}


def suitability():
    return {"general_nlp_training": "SUPPORTED", "classification_experiments": "SUPPORTED",
            "annotation_uncertainty_research": "PARTIALLY SUPPORTED",
            "controlled_threshold_change_experiments": "PARTIALLY SUPPORTED",
            "semantic_annotation_guideline_migration": "NOT SUPPORTED",
            "genuine_historical_relabelling_evaluation": "NOT SUPPORTED",
            "evidence": {"original_annotation_instructions": "Not included in the Hugging Face default dataset files or card.",
                         "multiple_guideline_versions": "Not documented.",
                         "individual_annotator_decisions": "Not documented in default configuration.",
                         "aggregated_annotation_scores": "Present; each score is a fraction of raters assigning an attribute.",
                         "annotation_timestamps": "Not documented in the Hugging Face default schema.",
                         "historical_label_revisions": "Not documented.",
                         "paired_before_after_labels": "Not documented.",
                         "same_record_across_versions": "Not verifiable from this dataset."},
            "caveat": "Thresholding existing scores creates derived targets, not historical human relabeling. A model that sees those scores can trivially predict threshold-derived labels; this alone does not show semantic guideline understanding."}
