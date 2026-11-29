# Synthetic dataset audit

## Primary source

Console Systems, Inc publishes [Console-AI/IT-helpdesk-synthetic-tickets](https://huggingface.co/datasets/Console-AI/IT-helpdesk-synthetic-tickets) under **MIT** in its dataset card. Audited revision `165693849d955c6da4c00bc8be8e541afec0514e`, file `tickets.csv`, SHA-256 `27ffa4446d557278a8e1922b8f639fb9d104c13676c18927793e52e3f45c0151`. MIT permits reuse and requires retaining the copyright and permission notice with copies or substantial portions. The pinned dataset card contains the license declaration only. The title identifies synthetic tickets, and the records use repeated example-company personas. The publisher does not provide a generation script, template family IDs, a human annotation guide, or per-record provenance. Use the release for offline experimentation and treat the synthetic label as publisher-provided provenance. [Pinned release](https://huggingface.co/datasets/Console-AI/IT-helpdesk-synthetic-tickets/tree/165693849d955c6da4c00bc8be8e541afec0514e) · [MIT license](https://opensource.org/license/mit)

Fields are `id`, `subject`, `description`, `priority`, `category`, `createdAt`, and `requesterEmail`. All 500 records had usable subject, description, ID, and category, and IDs were unique. The model uses subject and description only.

| Source label | Original rows | Experiment |
| --- | ---: | --- |
| Software | 231 | Retained |
| Account | 71 | Retained |
| Network | 68 | Retained |
| Security | 42 | Retained |
| Communication | 24 | Retained |
| Hardware | 22 | Retained |
| RemoteWork | 20 | Retained |
| Training | 12 | Retained |
| Infrastructure | 7 | Retained |
| Licensing | 2 | Excluded |
| Performance | 1 | Excluded |

The 497 retained rows use the nine original names. Licensing and Performance have fewer than five groups, the minimum to support this experiment's five group-aware folds. Their records remain in the raw audit corpus. Excluded categories were neither relabeled nor pooled into Other.

No exact or normalized duplicate copies, conflicting exact labels, or full-text near-only pairs were detected. The near rule requires at least three shared word trigrams and Jaccard similarity of at least 0.80. Grouping by masked subject, masked description, and full-text near matches found 484 connected groups. Eleven groups repeat, the largest has five rows, and three have mixed labels. These are ambiguity signals, not independent proof of errors. Lower-similarity rewrites may still share a generation template across groups. The source's concentration in Software and overlap between Account, RemoteWork, Network, and Security limit broad routing claims.

Combined text has median length 352.5 characters. Language screening identified 496 English, one Catalan prediction, and three undetermined texts. The single non-English prediction is not a confirmed language label. Subject/body term matches include **17 VPN, 3 Wi-Fi/wireless, 1 DNS, 45 hardware, 136 software, and 60 account-access** rows. The Network class accounts for 11 of the VPN, two of the Wi-Fi/wireless, and the one DNS hit. Matches are coverage indicators and can cross categories.

All 500 rows have requester-email fields with 59 distinct tokens. Subject/body screening flagged 92 email-format, 10 phone-format, 69 URL, and one credential-assignment match, and zero IPv4 matches. Expected synthetic patterns do not establish that every value is harmless. Contact-format values and credential-assignment matches are redacted before tokenization. Free-form names and contextual identifiers can survive regex screening. Raw and prepared data and the trained artifact stay local. [Aggregate audit](console-audit.json)

## Secondary source

The publisher `cngchis` declares **Apache-2.0** for [Support-Ticket-Router-12K-Cleaned](https://huggingface.co/datasets/cngchis/Support-Ticket-Router-12K-Cleaned), pinned at `9ead84d6777385b987b5a78c83f62333857eb7b0`. The card describes GPT-4-class prompting and manual and automated cleanup. The exact generator, prompts, and record-level review history were unavailable. If redistributing, preserve applicable notices, provide the license, and identify modified files as required. [Apache license terms](https://www.apache.org/licenses/LICENSE-2.0)

The cleaned file has **11,693 rows** with `text`, `label`, and `length`. Counts are api 1,968, billing 1,972, cancellation 1,872, complaint 1,949, technical 1,974, and upgrade 1,958. There were zero invalid or blank records. The audit found 63 excess normalized copies and 179 near-only pairs. The published train, validation, and test sizes are 9,354, 1,169, and 1,170. Nine normalized texts appear in both train and test, so a future study should regroup before splitting. Language screening found 496 English and four undetermined in 500 sampled rows. No sensitive-format pattern hits were observed. This remains a separate customer-support audit. No secondary rows entered the employee model. [Secondary aggregate audit](secondary-customer-audit.json)
