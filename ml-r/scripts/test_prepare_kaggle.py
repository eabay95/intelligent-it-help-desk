import unittest

from prepare_kaggle import prepare


class PrepareKaggleTest(unittest.TestCase):
    def test_groups_near_copies_and_preserves_mixed_source_labels(self):
        base = "one two three four five six seven eight nine ten"
        rows = [
            {"Document": base, "Topic_group": "Access"},
            {"Document": base + " eleven", "Topic_group": "Hardware"},
            {"Document": base.upper() + ".", "Topic_group": "Access"},
            {"Document": "   ", "Topic_group": "Access"},
            {"Document": "ticket", "Topic_group": "Unsupported"},
        ]
        manifest, report = prepare(rows)
        self.assertEqual(manifest, [(1, 1, "train"), (2, 1, "train")])
        self.assertEqual(report["mixed_label_groups"], 1)
        self.assertEqual(report["near_pairs"], 1)
        self.assertEqual(report["exclusions"], {
            "empty_normalized_text": 1,
            "excess_exact_normalized_copies": 1,
            "invalid_row": 1,
        })
        self.assertEqual(report["source_label_counts"], {"Access": 1, "Hardware": 1})

    def test_excludes_conflicting_exact_text_without_relabeling(self):
        rows = [
            {"Document": "Duplicate ticket text", "Topic_group": "Access"},
            {"Document": "Duplicate ticket text!", "Topic_group": "Hardware"},
        ]
        manifest, report = prepare(rows)
        self.assertEqual(manifest, [])
        self.assertEqual(report["exclusions"], {"conflicting_exact_text": 2})


if __name__ == "__main__":
    unittest.main()
