import unittest

from filters import is_blocked_news, is_blocked_url


class TestBBCQuizHeadlineFilter(unittest.TestCase):
    def test_blocks_quiz_and_quizzes_headlines(self):
        for title in ("Quiz: Name every Premier League winner", "Quizzes: Test your football knowledge"):
            with self.subTest(title=title):
                self.assertTrue(is_blocked_news({
                    "link": "https://www.bbc.co.uk/sport/football/articles/example",
                    "title": title,
                }))

    def test_does_not_block_bbc_headline_without_quiz_term(self):
        self.assertFalse(is_blocked_news({
            "link": "https://www.bbc.co.uk/sport/football/articles/example",
            "title": "Premier League: Latest team news",
        }))

    def test_does_not_block_quiz_word_from_other_sources(self):
        self.assertFalse(is_blocked_news({
            "link": "https://example.com/football/quiz/",
            "title": "Football quiz",
        }))


class TestCBSSportsViewingGuideFilter(unittest.TestCase):
    def test_blocks_carabao_cup_where_to_watch_article(self):
        news = {
            "link": "https://www.cbssports.com/soccer/news/where-to-watch-carabao-cup-games-live-stream-tv-kickoff-time-storylines-as-man-city-host-bradford-city/",
            "title": "راهنمای تماشای بازی‌های جام اتحادیه انگلیس",
        }
        self.assertTrue(is_blocked_news(news))

    def test_does_not_block_regular_cbs_transfer_news(self):
        news = {
            "link": "https://www.cbssports.com/soccer/news/club-transfer-update/",
            "title": "باشگاه به دنبال جذب بازیکن جدید",
            "summary": "The club is preparing a transfer bid.",
        }
        self.assertFalse(is_blocked_news(news))

    def test_does_not_block_other_sources(self):
        news = {
            "link": "https://example.com/soccer/where-to-watch-games/",
            "title": "Where to watch football games",
        }
        self.assertFalse(is_blocked_news(news))


class TestFourFourTwoQuizUrlFilter(unittest.TestCase):
    def test_blocks_fourfourtwo_quiz_article(self):
        self.assertTrue(is_blocked_url(
            "https://www.fourfourtwo.com/quiz/friday-football-quiz-181226"
        ))

    def test_does_not_block_regular_fourfourtwo_article(self):
        self.assertFalse(is_blocked_url(
            "https://www.fourfourtwo.com/features/premier-league-news"
        ))

    def test_does_not_block_quiz_path_on_other_sites(self):
        self.assertFalse(is_blocked_url(
            "https://example.com/quiz/friday-football-quiz"
        ))


if __name__ == "__main__":
    unittest.main()
