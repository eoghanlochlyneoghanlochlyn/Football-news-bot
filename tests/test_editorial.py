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
        with patch.object(editorial, "load_seen", return_value={}), \
             patch.object(editorial, "save_seen", return_value=True), \
             patch.object(editorial, "_classify_batch", return_value=decisions):
            selected = editorial.select_important_news(news)

        self.assertEqual(
            [item["title"] for item in selected],
            ["Major club confirms new manager"],
        )


    def test_second_rejection_blacklists_story_and_skips_gemini(self):
        state = {}
        news = {
            "title": "Routine Manchester United training update",
            "link": "https://example.test/man-utd-training",
        }
        rejected = [{
            "id": 0,
            "score": 50,
            "category": "other_important",
            "approved": False,
            "reason": "Routine update without material news.",
        }]
        with patch.object(editorial, "load_seen", side_effect=lambda: state), \
             patch.object(editorial, "save_seen", side_effect=lambda value: state.update(value) or True), \
             patch.object(editorial, "_classify_batch", return_value=rejected) as classify:
            self.assertEqual(editorial.select_important_news([news]), [])
            self.assertIn("_editorial_state", state)
            self.assertEqual(editorial.select_important_news([news]), [])

        self.assertEqual(classify.call_count, 1)
        blacklist = state["_editorial_state"]["blacklist"]
        self.assertIn("url:https://example.test/man-utd-training", blacklist)
        self.assertIn("title:routine manchester united training update", blacklist)

    def test_priority_club_bonus_can_rescue_borderline_story(self):
        news = {
            "title": "Real Madrid receive important injury boost",
            "link": "https://example.test/real-madrid-injury",
        }
        decision = [{
            "id": 0,
            "score": 66,
            "category": "injury_suspension",
            "approved": False,
            "reason": "A relevant but borderline injury update.",
        }]
        with patch.object(editorial, "load_seen", return_value={}), \
             patch.object(editorial, "_classify_batch", return_value=decision):
            selected = editorial.select_important_news([news])

        self.assertEqual(len(selected), 1)
        self.assertEqual(selected[0]["editorial_score"], 74)
        self.assertEqual(selected[0]["editorial_club_bonus"], 8)
        self.assertIn("Real Madrid", selected[0]["editorial_priority_clubs"])

    def test_priority_club_does_not_match_unrelated_substring(self):
        news = {"title": "Interview with a football coach"}
        self.assertEqual(editorial._priority_club_matches(news), [])

    def test_messi_or_ronaldo_in_title_gets_separate_bonus(self):
        for player, title in (
            ("Lionel Messi", "Lionel Messi scores in major comeback"),
            ("Cristiano Ronaldo", "Ronaldo confirms important career decision"),
        ):
            news = {"title": title, "link": "https://example.test/" + player.split()[0].lower()}
            decision = [{
                "id": 0,
                "score": 66,
                "category": "record_milestone",
                "approved": False,
                "reason": "A borderline but relevant development.",
            }]
            with self.subTest(player=player), \
                 patch.object(editorial, "load_seen", return_value={}), \
                 patch.object(editorial, "_classify_batch", return_value=decision):
                selected = editorial.select_important_news([news])
            self.assertEqual(len(selected), 1)
            self.assertEqual(selected[0]["editorial_player_bonus"], 8)
            self.assertIn(player, selected[0]["editorial_priority_players"])

    def test_messi_or_ronaldo_in_summary_does_not_get_bonus(self):
        news = {
            "title": "Club announces a new manager",
            "summary": "The story briefly mentions Lionel Messi.",
            "link": "https://example.test/manager",
        }
        decision = [{
            "id": 0,
            "score": 66,
            "category": "club_decision",
            "approved": False,
            "reason": "A borderline managerial update.",
        }]
        with patch.object(editorial, "load_seen", return_value={}), \
             patch.object(editorial, "_classify_batch", return_value=decision):
            selected = editorial.select_important_news([news])
        self.assertEqual(selected, [])
        self.assertEqual(editorial._priority_player_matches(news), [])

    def test_club_and_player_bonuses_stack(self):
        news = {
            "title": "Real Madrid consider signing Lionel Messi",
            "link": "https://example.test/combined-priority",
        }
        decision = [{
            "id": 0,
            "score": 60,
            "category": "transfer_development",
            "approved": False,
            "reason": "A borderline transfer development.",
        }]
        with patch.object(editorial, "load_seen", return_value={}), \
             patch.object(editorial, "_classify_batch", return_value=decision):
            selected = editorial.select_important_news([news])
        self.assertEqual(len(selected), 1)
        self.assertEqual(selected[0]["editorial_club_bonus"], 8)
        self.assertEqual(selected[0]["editorial_player_bonus"], 8)
        self.assertEqual(selected[0]["editorial_score"], 76)

    def test_missing_summary_is_not_invented(self):
        prepared = editorial._prepare_batch(
            [{"title": "A headline", "source": "Test"}]
        )
        self.assertEqual(prepared[0]["summary"], "")


if __name__ == "__main__":
    unittest.main()
