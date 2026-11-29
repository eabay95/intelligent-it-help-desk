# Kaggle v1 replacement audit and experiment preparation

**Decision: keep the current serving model.** The pinned release was retrieved from Kaggle and inspected. Adison Goh is the listed owner and creator, and the publisher metadata names release v1 and states CC0: Public Domain. CC0 covers commercial reuse and redistribution within the publisher's rights without an attribution requirement. Keep the citation for provenance. The listing does not identify the underlying collector or organization, describe the original operational or synthetic collection, verify the uploader's authority over the processed tickets, or explain redaction and annotation. Those unresolved upstream and privacy questions block new training and activation for this project. The archive remains in temporary storage. [Publisher release](https://www.kaggle.com/datasets/adisongoh/it-service-ticket-classification-dataset/versions/1) · [Publisher metadata](https://www.kaggle.com/api/v1/datasets/view/adisongoh/it-service-ticket-classification-dataset) · [CC0 deed](https://creativecommons.org/publicdomain/zero/1.0/)

The archive SHA-256 is `1e6c2508dba84f737ef30f589c2e4f7b2b27a4bbec753e6b5c84183a5f91ed4f`. Its only CSV is `all_tickets_processed_improved_v3.csv` with text `Document` and topic `Topic_group`. The filename revision is distinct from the Kaggle release version. All 47,837 rows passed the schema, nonblank normalized text, and known-label checks. The audit found zero exact or normalized duplicate copies, and 6,192 near-only pairs affecting 1,940 rows. Of the near pairs, 397 have different labels. These are review signals rather than established annotation mistakes. Pattern screening found zero matches for the five tested sensitive formats. The absence of those formats in preprocessed text cannot establish that contextual identifiers were removed. The file has no VPN or DNS term matches and 409 Wi-Fi or wireless matches under the audit patterns. [Full corpus audit](licensed-dataset-comparison.md)

| Original category | Scope suggested by its name | Total | Train | Validation | Held-out test |
| --- | --- | ---: | ---: | ---: | ---: |
| Access | Access requests and issues | 7,125 | 4,275 | 1,425 | 1,425 |
| Administrative rights | Administrator privileges | 1,760 | 1,056 | 352 | 352 |
| HR Support | HR support requests | 10,915 | 6,549 | 2,183 | 2,183 |
| Hardware | Hardware support queue | 13,617 | 8,170 | 2,724 | 2,723 |
| Internal Project | Internal project work | 2,119 | 1,272 | 423 | 424 |
| Miscellaneous | Miscellaneous requests as defined by the source | 7,060 | 4,236 | 1,412 | 1,412 |
| Purchase | Purchasing requests | 2,464 | 1,479 | 493 | 492 |
| Storage | Storage requests and issues | 2,777 | 1,667 | 555 | 555 |
| **Total** | | **47,837** | **28,704** | **9,567** | **9,566** |

Those descriptions are interpretations of queue names. A source annotation guide was unavailable. The eight exact source names are the experimental targets. None are relabeled into the legacy categories. Network and Software have no direct target in this release. A model could achieve strong source-label agreement and still fail VPN, Wi-Fi, and DNS routing for the existing help desk.

## Frozen split and R experiment

The preparation script removes invalid or empty input, excludes exact normalized groups with conflicting labels, and retains one copy of compatible exact normalized texts. None required exclusion in this release. It builds connected groups across identifier/number-masked templates and near-only pairs with word-trigram Jaccard similarity of at least 0.8 and at least three shared distinct trigrams. Seed 42 and class-aware assignment balance five folds. The first three folds form training, the fourth is validation, and the fifth is reserved test. The 46,345 groups include 448 multirow groups and 28 mixed-label groups. The largest contains 211 records. Mixed-label near neighbors stay in the same partition and retain their source labels. [Exact partition counts](kaggle-group-split-summary.json)

The R evaluator trains TF-IDF Naive Bayes, logistic regression, and linear SVM on the training partition. Its linear grid compares unigrams with unigrams plus bigrams and costs 0.1, 1, and 10. Validation selects by macro F1 with accuracy as the tiebreaker and fits a confidence temperature. Only the selected configuration enters held-out scoring, which reports accuracy, macro F1, per-category precision and recall, confusion matrix, and high-confidence errors. The evaluator prints results and has no model export or database path. The Kaggle partition was reserved and has not been scored. The R self-test exercises all three model families on synthetic fixture data and rejects a group that crosses partitions. Fixture scores are not dataset results.

| Existing model | Original published benchmark accuracy | Macro F1 |
| --- | ---: | ---: |
| Serving Naive Bayes `tfidf-nb-v1` | 71.99% | 0.6704 |
| Logistic challenger `tfidf-logreg-v2` | 80.06% | 0.7401 |
| Kaggle candidate | Not fitted | Not measured |

The incumbent metrics measure a different dataset and taxonomy. Any later Kaggle scores describe agreement with its eight source queues. They cannot establish an improvement against the incumbent benchmark or the 20 synthetic scenarios.

## Commands

From `ml-r/`, put the official [v1 export](https://www.kaggle.com/api/v1/datasets/download/adisongoh/it-service-ticket-classification-dataset?datasetVersionNumber=1) in a temporary directory as `kaggle.zip`. The command below uses the location from the [licensed audit](licensed-dataset-comparison.md). Install the existing R training dependencies from the [ML guide](../README.md#train-and-run).

```powershell
$dir = Join-Path ([IO.Path]::GetTempPath()) 'helpdesk-licensed-audit'
$archive = Join-Path $dir 'kaggle.zip'
python scripts/prepare_kaggle.py $archive
python -m unittest discover -s scripts -p 'test_*.py'
Rscript scripts/evaluate_kaggle.R --self-test
```

The preparation command verifies the archive pin and writes the row-index-only split next to the ZIP. After resolving upstream reuse and privacy clearance, the offline training command is:

```powershell
Rscript scripts/evaluate_kaggle.R $archive (Join-Path $dir 'kaggle-group-split.csv')
```

## Promotion checks if a replacement qualifies

The current Plumber loader and FastAPI category type accept the legacy taxonomy. The technician dropdown uses the same list. A future rollout would add the eight verbatim labels alongside legacy values so historical tickets remain valid, then assign explicit team owners for each queue including HR Support and Purchase. Those queues need authorization and visibility review before routing employee tickets. Verify the deployed PostgreSQL constraints before planning a reversible migration. The repository migration uses a `VARCHAR(40)` category column without a category enumeration constraint, so a database schema change is not indicated by the repository alone.

Keep the existing Unclassified fallback. Before promoting any new artifact, verify ownership and role protections, historical ticket views and filters, team assignments, disabled-model behavior, and operational routing quality under the approved taxonomy. The active model, FastAPI routing, React filters, and database were left in place.
