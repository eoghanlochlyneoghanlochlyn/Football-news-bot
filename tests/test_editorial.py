import unittest
from unittest.mock import patch

import editorial


class EditorialValidationTests(unittest.TestCase):

    def test_rejects_scores_below_threshold(self):
        result = editorial._validate_selection(
            {
                "selected": [
                    {
                        "id": 0,
                        "score": 71,
                        "category": "official_transfer",
                        "reason": "Not sufficiently important.",
                    },
                    {
                        "id": 1,
                        "score": 72,
                        "category": "injury_suspension",
                        "reason": "A significant injury update.",
                    },
                ]
            },
            {0, 1},
        )
        self.assertEqual([item["id"] for item in result], [1])

    def test_rejects_unknown_or_duplicate_ids(self):
        with self.assertRaises(ValueError):
            editorial._validate_selection(
                {
                    "selected": [
                        {
                            "id": 5,
                            "score": 90,
                            "category": "official_transfer",
                            "reason": "Official announcement.",
                        }
                    ]
                },
                {0},
            )

        with self.assertRaises(ValueError):
            editorial._validate_selection(
                {
                    "selected": [
                        {
                            "id": 0,
                            "score": 90,
                            "category": "official_transfer",
                            "reason": "Official announcement.",
                        },
                        {
                            "id": 0,
                            "score": 91,
                            "category": "official_transfer",
                            "reason": "Duplicate decision.",
                        },
                    ]
                },
                {0},
            )

    def test_preserves_original_indices_when_invalid_items_are_skipped(self):
        news = [
            {"title": "Major club confirms new manager", "link": "https://a.test/1"},
            None,
            {"title": "Star player ruled out for months", "link": "https://a.test/2"},
        ]
        decisions = [
            {
                "id": 0,
                "score": 92,
                "category": "club_decision",
                "reason": "Confirmed managerial appointment.",
            },
            {
                "id": 2,
                "score": 88,
                "category": "injury_suspension",
                "reason": "Major injury confirmed.",
            },
        ]
        with patch.object(editorial, "_classify_batch", return_value=decisions):
            selected = editorial.select_important_news(news)

        self.assertEqual(
            [item["title"] for item in selected],
            [
                "Major club confirms new manager",
                "Star player ruled out for months",
            ],
        )

    def test_missing_summary_is_not_invented(self):
        prepared = editorial._prepare_batch(
            [{"title": "A headline", "source": "Test"}]
        )
        self.assertEqual(prepared[0]["summary"], "")


if __name__ == "__main__":
    unittest.main()
