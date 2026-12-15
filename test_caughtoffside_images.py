import unittest

from image.image_caughtoffside import extract_caughtoffside_candidates


ARTICLE_URL = (
    "https://www.caughtoffside.com/2026/12/15/"
    "arsenal-and-chelsea-eye-18-year-old-winger-this-season/"
)


class TestCaughtOffsideImageExtraction(unittest.TestCase):
    def test_uses_article_og_image_not_unrelated_body_images(self):
        page = """
        <html><head>
          <meta property="og:image" content="https://cdn.example.com/misanga.jpg">
        </head><body>
          <img src="https://cdn.example.com/haaland.jpg">
          <img src="https://cdn.example.com/related-story.jpg">
        </body></html>
        """
        candidates = extract_caughtoffside_candidates(page, ARTICLE_URL)
        self.assertEqual(
            [item["url"] for item in candidates],
            ["https://cdn.example.com/misanga.jpg"],
        )

    def test_uses_only_jsonld_for_matching_article_url(self):
        page = """
        <script type="application/ld+json">
        {
          "@context": "https://schema.org",
          "@graph": [
            {
              "@type": "NewsArticle",
              "url": "https://www.caughtoffside.com/2026/12/14/other-story/",
              "image": "https://cdn.example.com/haaland.jpg"
            },
            {
              "@type": "NewsArticle",
              "url": "https://www.caughtoffside.com/2026/12/15/arsenal-and-chelsea-eye-18-year-old-winger-this-season/",
              "image": {"url": "https://cdn.example.com/misanga-jsonld.jpg"}
            }
          ]
        }
        </script>
        """
        candidates = extract_caughtoffside_candidates(page, ARTICLE_URL)
        self.assertEqual(
            [item["url"] for item in candidates],
            ["https://cdn.example.com/misanga-jsonld.jpg"],
        )

    def test_returns_empty_when_only_body_images_exist(self):
        page = '<img src="https://cdn.example.com/haaland.jpg">'
        self.assertEqual(
            extract_caughtoffside_candidates(page, ARTICLE_URL),
            [],
        )


if __name__ == "__main__":
    unittest.main()
