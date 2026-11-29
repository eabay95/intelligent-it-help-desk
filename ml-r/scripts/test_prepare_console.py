import unittest

from prepare_console import group_rows, redact


class ConsolePreparationTest(unittest.TestCase):
    def test_masks_personal_format_and_does_not_keep_the_value(self):
        output = redact("VPN contact example@example.invalid or visit https://example.invalid")
        self.assertNotIn("example.invalid", output)
        self.assertIn("VPN", output)

    def test_template_variants_share_group_even_with_different_metadata(self):
        rows = [
            {"subject": "Replace network gateway 123", "description": "First team affected",
             "text": "Replace network gateway 123 First team affected"},
            {"subject": "Replace network gateway 456", "description": "Second team affected",
             "text": "Replace network gateway 456 Second team affected"},
            {"subject": "Separate printer jam", "description": "Paper feed stopped",
             "text": "Separate printer jam Paper feed stopped"},
        ]
        first, second, third = group_rows(rows)
        self.assertEqual(first, second)
        self.assertNotEqual(second, third)


if __name__ == "__main__":
    unittest.main()
