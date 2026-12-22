# TruthLens Semantic Annotation Protocol

**Status: PROTOCOL READY — DATA PENDING.** This document specifies a future human study. It is not evidence that any Civil Comments records have been semantically reannotated. No human annotators, labels, decisions, or adjudications were created during Phase 2.

## Research objective

Test whether a system can identify examples whose labels change after a meaningfully revised annotation policy. The proposed pilot changes the meaning of a personal-insult policy, rather than changing a numeric cutoff. Civil Comments does not supply paired historical labels or guideline versions for this experiment.

## Proposed semantic guideline versions

Both versions are proposed TruthLens research rules, not source-dataset or historical Jigsaw guidance.

- **Previous, v1 — Direct personal insult:** Positive only when the text directly expresses a demeaning judgment about an identifiable individual. An identifiable individual must be explicitly named or uniquely indicated by text available to the annotator. A criticism of an idea, policy, institution, or unspecified group is not a personal insult.
- **Updated, v2 — Direct or clearly identifiable indirect personal insult:** Retains v1 and additionally labels an indirect insult when wording clearly communicates a demeaning judgment about an identifiable individual without directly naming that person as the grammatical target. Implication must be clear from the text and supplied context; annotators must not infer hidden intent.

Illustrative cases below are invented to explain the instructions, not dataset observations:

- “Jordan’s proposal is poorly reasoned” targets a proposal, not the person: negative under both versions.
- “Jordan is incapable of doing this job” is a direct personal insult: positive under both versions.
- “The person who wrote this policy has no idea what they are doing” is an indirect personal insult only if the supplied record context uniquely identifies that person; otherwise mark uncertain.
- A vague sarcastic statement with no identifiable target is uncertain, not a forced negative or positive.

## Inclusion and exclusion

Include English text records with sufficient supplied context to apply the definitions and no unresolved duplicate/conflicting source record. Exclude non-text artifacts, records with corrupt or missing text, duplicate leakage across benchmark splits, and records whose source identity cannot be preserved. Do not infer real-world identity from names. Keep uncertain cases in the annotation data with a reason code; exclude them from binary agreement calculations while reporting their frequency.

## Annotation instructions and schema

Annotators receive one guideline version at a time, its version checksum, the unmodified text, only the context explicitly authorized for the study, and the schema. They select `positive`, `negative`, or `uncertain`, mark the uncertainty flag, and choose a reason code. Do not show source aggregate toxicity scores, historical labels, model predictions, other annotators’ decisions, or the other guideline version for the same item during independent annotation.

The machine-readable JSON Schema is [semantic_annotation_record.schema.json](../configs/guidelines/semantic_annotation_record.schema.json). Each eventual record carries source and split provenance, record/text hashes, guideline ID/version/checksum, a pseudonymous annotator ID, decision, uncertainty, reason code, timestamp, and an optional adjudicated label. The schema is empty by design; Phase 2 contains no annotation records.

## Human workflow and quality controls

1. A coordinator selects a small pilot from permitted, deduplicated text and freezes the candidate set and both guideline files. Store SHA-256 hashes and source split provenance before assigning tasks.
2. Independently assign at least two annotators per record per guideline version where feasible. Use a recorded randomization seed and counterbalance version order across annotators and batches. Never assign the same annotator both versions of the same record; this reduces recall and carryover effects.
3. Blind annotators to previous labels, annotation scores, other decisions, and system predictions. Train annotators on separate practice items that are not in the evaluation set.
4. Record timestamp and guideline checksum at annotation time. Permit abstention as `uncertain`; do not force a binary decision when the target or context is ambiguous.
5. Report raw agreement and Krippendorff’s alpha (nominal) per version, with confidence intervals and the number of uncertain items. If only two annotators are available, also report Cohen’s kappa. Agreement is a reliability measure, not proof that the policy is valid.
6. Send disagreements and uncertain cases to an independent adjudicator who is blinded to model outputs. Preserve both original decisions and the adjudicated result; never overwrite annotator records.
7. Freeze a record-level split before analysis. Keep all exact-text duplicates and near-duplicate articles in one split; keep the final test labels sealed from system development.

## Disagreement resolution

Annotators first complete decisions independently. A designated adjudicator applies the same frozen guideline and records a separate adjudicated label, pseudonymous adjudicator ID, timestamp, guideline checksum, and coded reason. If the adjudicator cannot resolve ambiguity from supplied evidence, retain `uncertain` and report it. Do not resolve differences by averaging binary labels or consulting model predictions.

## Provenance, privacy, and safety

Keep source text in an access-controlled annotation workspace; export record IDs and text hashes in analysis files where possible. Only authorized annotators may view text. Provide a content warning, opt-out and pause process for abusive material, and a way to report distress. Do not ask annotators to infer protected traits or personal identities. Retain pseudonymous IDs separately from personnel records. Follow the dataset’s declared license and the applicable underlying-source terms; do not put raw or annotated comments in Git or send them to an LLM service.

## Scientific limitations and requirements for authentic evaluation

The proposed v1/v2 pair is a research hypothesis, not a proven policy improvement. It requires domain review and pilot refinement before production use. Authentic semantic evaluation needs independently collected paired annotations under both frozen versions, blinded annotators, reliable record alignment, adjudication provenance, and a held-out test set. Threshold-derived Civil Comments labels cannot substitute for those data. The schema and protocol being ready does not mean Track B is validated.
