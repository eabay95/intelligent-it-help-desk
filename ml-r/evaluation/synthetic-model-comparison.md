# Console synthetic experiment results

The experiment uses 497 retained records and 481 connected groups. Fold 5 is the held-out partition with **99 rows across 97 groups**. The other four folds contain **398 rows across 384 groups**. Class-aware grouping uses seed 42, and no detected group spans the two partitions. Only training folds determine vocabulary, IDF, hyperparameters, calibration, and model selection. The held-out test was scored after freezing the winner. The tokenizer uses the existing Unicode normalization, case folding, placeholder removal, and word features. Redaction is applied before tokenization for training, held-out, and diagnostic input.

| Best configuration per family | Training-only CV accuracy | CV macro F1 |
| --- | ---: | ---: |
| Naive Bayes, unigrams | 63.07% | 0.4930 |
| Logistic regression, weighted unigrams and bigrams, cost 10 | 73.12% | 0.5771 |
| Linear SVM, weighted unigrams and bigrams, cost 1 | **73.87%** | **0.6024** |

Validation ranks by macro F1 and then accuracy. The linear grid compares costs 0.1, 1, and 10, optional bigrams, and uniform versus inverse-square-root class weighting, with minimum document frequency two. The selected SVM artifact is `console-ai-svm-exp-v1.rds`. Only the selected model was evaluated on the final test.

### Held-out synthetic results

**Accuracy 77.78%, macro F1 0.6190.** Temperature scaling on training out-of-fold scores, with temperature 0.2587, reduced held-out log loss from 1.3976 to 0.6417 and multiclass Brier score from 0.6205 to 0.2908. There was one wrong prediction at 90% confidence or higher after calibration.

| Source class | Train | Test | Recall |
| --- | ---: | ---: | ---: |
| Account | 57 | 14 | 71.43% |
| Communication | 19 | 5 | 20.00% |
| Hardware | 18 | 4 | 100.00% |
| Infrastructure | 6 | 1 | 0.00% |
| Network | 54 | 14 | 92.86% |
| RemoteWork | 16 | 4 | 50.00% |
| Security | 34 | 8 | 75.00% |
| Software | 185 | 46 | 86.96% |
| Training | 9 | 3 | 33.33% |

Four Hardware cases and one Infrastructure case make those recall estimates fragile. The [full R report](console-model-results.txt) includes precision, F1, and the confusion matrix. Naive Bayes's 71.99% / 0.6704 and the incumbent logistic model's 80.06% / 0.7401 come from a different corpus and taxonomy. The Console numbers are estimates on grouped synthetic tickets.

### Existing ticket scenarios

Diagnostic projections are Network to Network, Hardware to Hardware, Software to Software, and Account to Account Access. The two scenarios labeled Other have no comparable target and are reported as unsupported. Unsupported predictions on compatible inputs count as misses.

| Expected category | Scenarios | Console SVM | Existing NB | Existing logistic |
| --- | ---: | ---: | ---: | ---: |
| Network | 6 | 5 | 0 | 0 |
| Hardware | 4 | 2 | 2 | 1 |
| Software | 4 | 3 | 3 | 4 |
| Account Access | 4 | 2 | 1 | 1 |
| **Comparable total** | **18** | **12** | **6** | **6** |

The original VPN example reached Network at 68.72% confidence. DNS also reached Network. The Wi-Fi scenario predicted Software, and the MFA scenario predicted Software. The clicking-drive fault predicted Network. No diagnostic was used to choose the model. See [all scenario predictions](console-scenario-predictions.csv).

### Reproduce

From `ml-r/` in PowerShell:

```powershell
$folder = Join-Path ([IO.Path]::GetTempPath()) 'helpdesk-console-audit'
python -m pip install --target (Join-Path $folder 'audit-deps') langdetect==1.0.9
$env:PYTHONPATH = Join-Path $folder 'audit-deps'
$env:LC_ALL = 'C'
python scripts/prepare_console.py --language-sample 500
python scripts/audit_customer_support.py --language-sample 500
python -m unittest discover -s scripts -p 'test_*.py'
Rscript scripts/train_console.R $folder
Rscript test.R
Rscript test-api.R
```

The Python audit scripts download pinned inputs to temporary storage and print aggregate JSON. The trainer writes the comparison and diagnostics under `evaluation/` and the candidate envelope to the temporary directory. It also reloads the artifact, compares predictions after loading, and asserts that the production model loader rejects the research envelope. Actual runs used R 4.6.2 and LiblineaR 2.50-2. To check the live baseline through Plumber, run the API test with the existing service running.
