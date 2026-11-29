"""Score the live priority rules against local CSVs and print aggregate results."""

import argparse
import csv
from collections import Counter
from pathlib import Path

from app.services.routing import initial_priority

PRIORITIES = ("Low", "Medium", "High", "Critical")
CONSOLE_LABELS = {"Low": "Low", "Medium": "Medium", "High": "High", "Urgent": "Critical"}
MENDELEY_LABELS = {
    "Lowest": "Low", "Low": "Low", "Medium": "Medium", "High": "High",
    "Highest": "Critical", "Blocker": "Critical",
}


def read_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        yield from csv.DictReader(stream)


def console_examples(path):
    for row in read_rows(path):
        if row["description"].strip():
            yield f"{row['subject']}\n{row['description']}", CONSOLE_LABELS[row["priority"]]


def mendeley_examples(directory):
    priorities = {
        row["id"]: MENDELEY_LABELS[row["issue_priority"]]
        for row in read_rows(directory / "issues.csv")
        if row["issue_type"] in ("Ticket", "HD Service") and row["issue_priority"] in MENDELEY_LABELS
    }
    first_comments = {}
    for row in read_rows(directory / "sample_utterances.csv"):
        issue_id = row["issueid"]
        if issue_id not in priorities or row["author_role"] != "reporter" or row["is_private"] != "0.0":
            continue
        sequence = int(float(row["comment_seq"]))
        if issue_id not in first_comments or sequence < first_comments[issue_id][0]:
            first_comments[issue_id] = (sequence, [])
        first_sequence, parts = first_comments[issue_id]
        if sequence == first_sequence:
            parts.append((int(float(row["utr_seq"])), row["actionbody"]))
    for issue_id, (_, parts) in first_comments.items():
        description = " ".join(text for _, text in sorted(parts))
        if description.strip():
            yield description, priorities[issue_id]


def report(name, examples):
    matrix = Counter((label, initial_priority(None, None, text)) for text, label in examples)
    total = sum(matrix.values())
    if not total:
        raise ValueError(f"{name} has no examples with text and priority labels.")
    print(f"\n{name} ({total} tickets)")
    print(f"{'Actual / predicted':<20}" + "".join(f"{priority:>10}" for priority in PRIORITIES))
    f1_scores = []
    for actual in PRIORITIES:
        counts = [matrix[actual, predicted] for predicted in PRIORITIES]
        print(f"{actual:<20}" + "".join(f"{count:>10}" for count in counts))
        support = sum(counts)
        predicted = sum(matrix[label, actual] for label in PRIORITIES)
        if support or predicted:
            f1_scores.append(2 * matrix[actual, actual] / (support + predicted))
    correct = sum(matrix[priority, priority] for priority in PRIORITIES)
    print(f"Exact agreement: {correct}/{total} ({correct / total:.1%})")
    baseline_correct = sum(matrix["Medium", priority] for priority in PRIORITIES)
    print(f"Previous rules without form inputs: {baseline_correct}/{total} ({baseline_correct / total:.1%})")
    print(f"Macro F1: {sum(f1_scores) / len(f1_scores):.3f}")
    high_priorities = ("High", "Critical")
    flagged = sum(count for (_, predicted), count in matrix.items() if predicted in high_priorities)
    expected = sum(count for (actual, _), count in matrix.items() if actual in high_priorities)
    true_flags = sum(matrix[actual, predicted] for actual in high_priorities for predicted in high_priorities)
    if flagged:
        print(f"High/Critical review precision: {true_flags}/{flagged} ({true_flags / flagged:.1%})")
    if expected:
        print(f"High/Critical review recall: {true_flags}/{expected} ({true_flags / expected:.1%})")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--console", type=Path, help="Console AI tickets.csv")
    parser.add_argument("--mendeley", type=Path, help="Folder containing issues.csv and sample_utterances.csv")
    args = parser.parse_args()
    if not args.console and not args.mendeley:
        parser.error("provide --console, --mendeley, or both")
    if args.console:
        report("Console AI synthetic priority labels", console_examples(args.console))
    if args.mendeley:
        report("Mendeley operational priority labels", mendeley_examples(args.mendeley))


if __name__ == "__main__":
    main()
