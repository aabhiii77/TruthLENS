# DataPrecept dataset card

The controlled benchmark uses the default `google/civil_comments` dataset at revision `f2970eb3a55777454c94069077cc8d9b5866312d`. Civil Comments archived public comments from English-language news sites in 2015–2017. Jigsaw added annotation attributes. The sources identify CC0 1.0. Public comments can contain offensive or identifying content. Avoid reproducing raw text in reports or release assets. [Dataset card](https://huggingface.co/datasets/google/civil_comments) · [TensorFlow provenance](https://www.tensorflow.org/datasets/catalog/civil_comments)

| Split | Bounded source | Eligible |
|---|---:|---:|
| Train | 5,000 | 4,987 |
| Validation | 1,000 | 1,000 |
| Frozen test | 1,000 | 1,000 |

Sampling streamed the official splits using seed 42 and a bounded shuffle buffer of 10,000. It does not establish population representativeness. Thirteen training rows were removed through exact-text duplicate policy. Train and validation had zero exact-text overlap. Near duplicates and discussion-level overlap remain possible.

Seven scores quantify the fractions of annotators assigning toxicity, severe toxicity, obscene, threat, insult, identity attack or sexual explicitness attributes. Identity attack is a content attribute. Demographic membership, individual votes and paired human labels under two guidelines are unavailable.

Five versioned numerical experiments evaluate each record against old and new rules. Affected rows change label. Invalid or missing evidence is excluded from binary scoring. A05 has one affected validation row and is LOW_SUPPORT. Track B has a protocol and lacks genuine paired labels. [Stage E validation aggregates](../reports/STAGE_E_VALIDATION_METRICS.csv)
