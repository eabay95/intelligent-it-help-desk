"""Audit pinned Kaggle v1 and assign text groups without fitting a classifier."""
import argparse
from collections import Counter, defaultdict
import csv
from hashlib import sha256
import io
import json
from pathlib import Path
import random
import zipfile

from audit_licensed import near_pairs, normalize, template_key
from fetch_licensed import FILES

MEMBER = "all_tickets_processed_improved_v3.csv"
CLASSES = {"Hardware", "HR Support", "Access", "Miscellaneous", "Storage", "Purchase",
           "Internal Project", "Administrative rights"}


def read_rows(archive_path):
    digest = sha256(archive_path.read_bytes()).hexdigest()
    if digest != FILES["kaggle.zip"][1]:
        raise ValueError("Archive does not match the pinned Kaggle v1 SHA-256.")
    with zipfile.ZipFile(archive_path) as archive, archive.open(MEMBER) as raw:
        with io.TextIOWrapper(raw, encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            if reader.fieldnames != ["Document", "Topic_group"]:
                raise ValueError("Unexpected Kaggle schema.")
            return list(reader)


def prepare(rows):
    by_key = defaultdict(list)
    rejected = Counter()
    for source_row, row in enumerate(rows, 1):
        text, label = row.get("Document"), row.get("Topic_group")
        if None in row or label not in CLASSES or text is None:
            rejected["invalid_row"] += 1
            continue
        key = normalize(text)
        if not key:
            rejected["empty_normalized_text"] += 1
            continue
        by_key[key].append((source_row, label, text))

    unique = []
    keys = []
    for key, matches in by_key.items():
        if len({entry[1] for entry in matches}) > 1:
            rejected["conflicting_exact_text"] += len(matches)
            continue
        unique.append(matches[0])
        keys.append(key)
        rejected["excess_exact_normalized_copies"] += len(matches) - 1

    parent = list(range(len(keys)))

    def root(index):
        while index != parent[index]:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    def merge(i, j):
        parent[root(i)] = root(j)

    template_index = {}
    for index, (_, _, text) in enumerate(unique):
        template = template_key(text)
        if template:
            merge(index, template_index.setdefault(template, index))
    pairs = 0
    for i, j in near_pairs(keys):
        merge(i, j)
        pairs += 1

    groups = defaultdict(list)
    for i, row in enumerate(unique):
        groups[root(i)].append(row)
    ordered = list(groups.values())
    random.Random(42).shuffle(ordered)
    ordered.sort(key=len, reverse=True)
    totals = Counter(label for _, label, _ in unique)
    fold_labels = [Counter() for _ in range(5)]
    manifest = []
    for group in ordered:
        counts = Counter(label for _, label, _ in group)
        fold = min(range(5), key=lambda i: (
            sum(count * fold_labels[i][label] / totals[label] for label, count in counts.items()),
            sum(fold_labels[i].values()), i
        ))
        fold_labels[fold].update(counts)
        group_id = min(source_row for source_row, _, _ in group)
        partition = ("train", "train", "train", "validation", "test")[fold]
        manifest.extend((source_row, group_id, partition) for source_row, _, _ in group)

    return sorted(manifest), {
        "source_rows": len(rows), "valid_rows": len(unique),
        "exclusions": dict(sorted(rejected.items())), "source_label_counts": dict(sorted(totals.items())),
        "groups": len(groups), "multirow_groups": sum(len(group) > 1 for group in ordered),
        "largest_group": max(map(len, ordered), default=0), "near_pairs": pairs,
        "mixed_label_groups": sum(len({label for _, label, _ in group}) > 1 for group in ordered),
        "partitions": {name: {"rows": sum(counts.values()), "labels": dict(sorted(counts.items()))}
                       for name, counts in (
                           ("train", sum(fold_labels[:3], Counter())),
                           ("validation", fold_labels[3]), ("test", fold_labels[4]),
                       )},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    args = parser.parse_args()
    manifest, report = prepare(read_rows(args.archive))
    if any(set(part["labels"]) != CLASSES for part in report["partitions"].values()):
        raise ValueError("Every partition must contain all eight source categories.")
    destination = args.archive.with_name("kaggle-group-split.csv")
    with destination.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["source_row", "group_id", "partition"])
        writer.writerows(manifest)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
