import unittest
from unittest.mock import patch

import editorial


class EditorialValidationTests(unittest.TestCase):

    def test_returns_approved_and_rejected_decisions(self):
        result = editorial._validate_selection(
            {
                "decisions": [
                    {
                        "id": 0,
                        "score": 71,
                        "category": "official_transfer",
                        "approved": False,
                        "reason": "Not sufficiently important.",
                    },
                    {
                        "id": 1,
                        "score": 72,
                        "category": "injury_suspension",
                        "approved": True,
                        "reason": "A significant injury update.",
                    },
                ]
            },
            {0, 1},
        )
        self.assertEqual([item["approved"] for item in result], [False, True])
        self.assertEqual([item["id"] for item in result], [0, 1])

    def test_rejects_unknown_duplicate_or_missing_ids(self):
        with self.assertRaises(ValueError):
            editorial._validate_selection(
                {
                    "decisions": [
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
                    "decisions": [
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

        with self.assertRaises(ValueError):
            editorial._validate_selection(
                {
                    "decisions": [
                        {
                            "id": 0,
                            "score": 90,
                            "category": "official_transfer",
                            "reason": "Official announcement.",
                        }
                    ]
                },
                {0, 1},
            )

    def test_preserves_original_indices_and_only_publishes_approved(self):
        news = [
            {"title": "Major club confirms new manager", "link": "https://a.test/1"},
            None,
            {"title": "Routine training update", "link": "https://a.test/2"},
        ]
        decisions = [
            {
                "id": 0,
                "score": 92,
                "category": "club_decision",
                "approved": True,
                "reason": "Confirmed managerial appointment.",
            },
            {
                "id": 2,
                "score": 40,
                "category": "other_important",
                "approved": False,
                "reason": "Routine training update.",
            },
        ]
        with patch.object(editorial, "_classify_batch", return_value=decisions):
            selected = editorial.select_important_news(news)

        self.assertEqual(
            [item["title"] for item in selected],
            ["Major club confirms new manager"],
        )

    def test_missing_summary_is_not_invented(self):
        prepared = editorial._prepare_batch(
            [{"title": "A headline", "source": "Test"}]
        )
        self.assertEqual(prepared[0]["summary"], "")


if __name__ == "__main__":
    unittest.main()
