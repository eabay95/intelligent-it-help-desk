"""Fetch and audit pinned synthetic datasets. Only Console rows enter the R study."""
import argparse
from collections import Counter, defaultdict
import csv
from hashlib import sha256
import json
from pathlib import Path
import tempfile
from urllib.request import Request, urlopen

from audit_licensed import PATTERNS, near_pairs, normalize, summarize, template_key

PRIMARY = "https://huggingface.co/datasets/Console-AI/IT-helpdesk-synthetic-tickets/resolve/165693849d955c6da4c00bc8be8e541afec0514e/tickets.csv"
PRIMARY_SHA = "27ffa4446d557278a8e1922b8f639fb9d104c13676c18927793e52e3f45c0151"


def redact(text):
    for pattern in PATTERNS.values():
        text = pattern.sub(" [redacted] ", text)
    return text


def group_rows(rows):
    parent = list(range(len(rows)))

    def root(index):
        while index != parent[index]:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    def merge(left, right):
        parent[root(left)] = root(right)

    # Reused subjects and masked descriptions can link paraphrased versions of the same issue.
    for field in ("subject", "description"):
        seen = {}
        for index, row in enumerate(rows):
            key = template_key(redact(row[field]))
            if len(key.split()) >= 3:
                merge(index, seen.setdefault(key, index))
    for left, right in near_pairs([normalize(row["text"]) for row in rows]):
        merge(left, right)
    return [root(index) + 1 for index in range(len(rows))]


def investigate(path, training_path, language_sample):
    if sha256(path.read_bytes()).hexdigest() != PRIMARY_SHA:
        raise ValueError("Console CSV does not match the pinned SHA-256.")
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        columns = reader.fieldnames
        rows = list(reader)
    invalid = Counter()
    valid = []
    for row in rows:
        if not row.get("category") or not row.get("id"):
            invalid["missing_label_or_id"] += 1
            continue
        if not all(normalize(row.get(field) or "") for field in ("subject", "description")):
            invalid["missing_or_empty_subject_or_description"] += 1
            continue
        row["text"] = redact(row["subject"] + "\n" + row["description"])
        if not normalize(row["text"]):
            invalid["empty_after_redaction"] += 1
            continue
        valid.append(row)

    groups = group_rows(valid)
    categories = defaultdict(set)
    group_labels = defaultdict(set)
    for row, group in zip(valid, groups):
        categories[row["category"]].add(group)
        group_labels[group].add(row["category"])
    unsupported = sorted(label for label, ids in categories.items() if len(ids) < 5)

    unique = {}
    conflicting = set()
    for row, group in zip(valid, groups):
        key = normalize(row["text"])
        if key in unique and unique[key][0] != row["category"]:
            conflicting.add(key)
        unique.setdefault(key, (row["category"], group, row["text"]))

    eligible = [record for key, record in unique.items()
                if key not in conflicting and record[0] not in unsupported]
    with training_path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["category", "group", "text"])
        writer.writerows(eligible)

    raw = summarize(
        ((row["subject"] + "\n" + row["description"], row["category"]) for row in valid),
        language_sample,
    )
    return {
        "rows": len(rows), "columns": columns,
        "labels": Counter(row["category"] for row in rows),
        "invalid": invalid, "duplicate_ids": len(rows) - len({row["id"] for row in rows}),
        "requester_email_present": sum(bool(row["requesterEmail"]) for row in rows),
        "distinct_requester_tokens": len({row["requesterEmail"] for row in rows}),
        "text_audit": raw, "groups": len(set(groups)),
        "repeated_groups": sum(count > 1 for count in Counter(groups).values()),
        "largest_group": max(Counter(groups).values()),
        "mixed_label_groups": sum(len(labels) > 1 for labels in group_labels.values()),
        "groups_per_source_label": {label: len(ids) for label, ids in categories.items()},
        "conflicting_redacted_exact_groups": len(conflicting),
        "unsupported_labels": unsupported,
        "retained_rows": len(eligible),
        "retained_labels": Counter(record[0] for record in eligible),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--language-sample", type=int, default=0)
    args = parser.parse_args()
    folder = Path(tempfile.gettempdir()) / "helpdesk-console-audit"
    folder.mkdir(exist_ok=True)
    raw = folder / "Console-AI-tickets.csv"
    if not raw.exists():
        with urlopen(Request(PRIMARY, headers={"User-Agent": "helpdesk-audit"}), timeout=90) as response:
            content = response.read()
        if sha256(content).hexdigest() != PRIMARY_SHA:
            raise ValueError("Unexpected Console release digest.")
        raw.write_bytes(content)
    report = investigate(raw, folder / "console-prepared.csv", args.language_sample)
    with Path("evaluation/scenarios.csv").open(encoding="utf-8", newline="") as stream:
        scenarios = list(csv.DictReader(stream))
    with (folder / "console-scenarios.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["id", "text"])
        writer.writerows((row["id"], redact(row["title"] + "\n" + row["description"]))
                         for row in scenarios)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
