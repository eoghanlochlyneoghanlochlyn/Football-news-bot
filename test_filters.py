import unittest

from filters import is_blocked_news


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


if __name__ == "__main__":
    unittest.main()
