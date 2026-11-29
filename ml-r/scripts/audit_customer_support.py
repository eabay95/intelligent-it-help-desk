"""Audit the secondary SaaS customer-support release without passing rows to IT training."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import tempfile
from urllib.request import Request, urlopen

from audit_licensed import normalize, summarize

BASE = ("https://huggingface.co/datasets/cngchis/Support-Ticket-Router-12K-Cleaned/"
        "resolve/9ead84d6777385b987b5a78c83f62333857eb7b0/processed/")
FILES = {
    "clean_dataset": "baa42588b23ad06ee2759756d624c1bb46d32b5c724256ab0feb99b191286984",
    "train": "64ddbfcb79585d545bcd2abc76ad14160fd7b2ac92a0c21700be4f206b291136",
    "val": "06e4cb65e314d737815e8174de7a93d956efcc57518d281ee67df8d0d0e65d3e",
    "test": "b384f14f42dc1c3b2ca0177033abce1281fdf0b59376a371be33769fac249cc6",
}


def read_split(folder, split, expected):
    filename = split + ".jsonl"
    path = folder / ("cngchis-" + filename)
    if path.exists():
        content = path.read_bytes()
    else:
        with urlopen(Request(BASE + filename, headers={"User-Agent": "helpdesk-audit"}),
                     timeout=90) as response:
            content = response.read()
    if sha256(content).hexdigest() != expected:
        raise ValueError(f"Unexpected secondary release digest for {split}.")
    if not path.exists():
        path.write_bytes(content)
    return [json.loads(line) for line in content.splitlines() if line.strip()]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--language-sample", type=int, default=0)
    args = parser.parse_args()
    folder = Path(tempfile.gettempdir()) / "helpdesk-console-audit"
    folder.mkdir(exist_ok=True)
    splits = {split: read_split(folder, split, digest) for split, digest in FILES.items()}
    all_rows = splits["clean_dataset"]
    normalized = {split: {normalize(row["text"]) for row in splits[split]}
                  for split in ("train", "val", "test")}
    report = {
        "columns": sorted(all_rows[0]),
        "invalid_rows": sum(not row.get("label") or not isinstance(row.get("text"), str)
                            for row in all_rows),
        "published_splits": {part: len(splits[part]) for part in normalized},
        "normalized_exact_overlap": {
            f"{left}_{right}": len(normalized[left] & normalized[right])
            for left, right in (("train", "val"), ("train", "test"), ("val", "test"))
        },
        "clean_equals_split_multiset": (
            Counter((row["text"], row["label"]) for row in all_rows)
            == Counter((row["text"], row["label"]) for split in normalized for row in splits[split])
        ),
        "audit": summarize(((row["text"], row["label"]) for row in all_rows), args.language_sample),
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
