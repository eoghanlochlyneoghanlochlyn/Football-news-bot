import html
import json
import re
from urllib.parse import urlsplit

import requests

from config import (
    IMAGE_REQUEST_TIMEOUT,
    MIN_IMAGE_HEIGHT,
    MIN_IMAGE_WIDTH,
    REQUEST_HEADERS,
)
from image.image_page import (
    fetch_article_page,
    get_article_image_candidates,
)
from utils import make_absolute_url
from image.image_rss import get_rss_image_candidates
from image.image_dimensions import get_real_image_dimensions


ALLOWED_IMAGE_HOSTS = {
    "media.thehardtackle.com",
    "thehardtackle.com",
    "www.thehardtackle.com",
}

BLOCKED_IMAGE_TERMS = (
    "newsnow",
    "logo",
    "avatar",
    "author",
    "profile",
    "banner",
    "placeholder",
    "default",
    "advert",
    "ad-",
)

TRUSTED_PAGE_SOURCES = {
    "og:image": 500,
    "og:image:url": 480,
    "twitter:image": 420,
    "article_jsonld": 460,
}

TRUSTED_RSS_SOURCES = {
    "media_content": 350,
    "enclosure": 330,
}


def is_thehardtackle_article(article_url):
    try:
        host = (urlsplit(article_url).hostname or "").lower()
        return host in {"thehardtackle.com", "www.thehardtackle.com"}
    except Exception:
        return False


def _normalise_wordpress_image_url(url):
    """Remove WordPress size suffixes so the original image can be tried."""
    if not url:
        return ""

    url = url.strip()
    return re.sub(
        r"-\d{2,4}x\d{2,4}(?=\.(?:jpe?g|png|webp)$)",
        "",
        url,
        flags=re.IGNORECASE,
    )


def _is_editorial_image_url(url):
    if not url:
        return False

    try:
        parsed = urlsplit(url)
        host = (parsed.hostname or "").lower()
        path = parsed.path.lower()
    except Exception:
        return False

    if host not in ALLOWED_IMAGE_HOSTS:
        return False

    if "/uploads/" not in path:
        return False

    if not path.endswith((".jpg", ".jpeg", ".png", ".webp")):
        return False

    if any(term in path for term in BLOCKED_IMAGE_TERMS):
        return False

    return True



def _extract_article_jsonld_images(page, article_url):
    """Read image fields only from Article/NewsArticle JSON-LD objects."""
    found = []
    blocks = re.findall(
        r'<script[^>]+type=["\\']application/ld\\+json["\\'][^>]*>(.*?)</script>',
        page,
        re.IGNORECASE | re.DOTALL,
    )

    accepted_types = {
        "article",
        "newsarticle",
        "blogposting",
        "reportagenewsarticle",
    }

    def add_image_value(value):
        if isinstance(value, str):
            image_url = value
        elif isinstance(value, dict):
            image_url = value.get("url") or value.get("contentUrl") or ""
        else:
            return

        image_url = make_absolute_url(image_url, article_url)
        if image_url:
            found.append({
                "url": image_url,
                "score": TRUSTED_PAGE_SOURCES["article_jsonld"],
                "source": "article_jsonld",
            })

    for block in blocks:
        try:
            data = json.loads(html.unescape(block.strip()))
        except Exception:
            continue

        objects = data if isinstance(data, list) else [data]
        expanded = []

        for obj in objects:
            if not isinstance(obj, dict):
                continue
            expanded.append(obj)
            graph = obj.get("@graph")
            if isinstance(graph, list):
                expanded.extend(item for item in graph if isinstance(item, dict))

        for obj in expanded:
            if not isinstance(obj, dict):
                continue

            raw_type = obj.get("@type", "")
            types = raw_type if isinstance(raw_type, list) else [raw_type]
            if not any(str(item).lower() in accepted_types for item in types):
                continue

            image = obj.get("image")
            if isinstance(image, list):
                for item in image:
                    add_image_value(item)
            elif image:
                add_image_value(image)

    return found

def _image_is_reachable_and_large_enough(url):
    """Check that the candidate is an actual image and meets poster dimensions."""
    try:
        response = requests.get(
            url,
            headers={
                **REQUEST_HEADERS,
                "Range": "bytes=0-65535",
            },
            timeout=IMAGE_REQUEST_TIMEOUT,
            stream=True,
            allow_redirects=True,
        )

        if not response.ok:
            return False, 0, 0

        content_type = response.headers.get("Content-Type", "").lower()
        if not content_type.startswith("image/"):
            return False, 0, 0

        if "gif" in content_type:
            return False, 0, 0

        response.close()

        width, height = get_real_image_dimensions(url)

        if width < MIN_IMAGE_WIDTH or height < MIN_IMAGE_HEIGHT:
            return False, width, height

        return True, width, height

    except Exception as error:
        print(f"⚠️ بررسی تصویر The Hard Tackle ناموفق بود: {error}")
        return False, 0, 0


def get_thehardtackle_image(entry, article_url):
    """
    Strict image policy for The Hard Tackle:
    - Prefer article-specific Open Graph / Twitter / Article JSON-LD images.
    - Use only RSS media_content/enclosure as secondary evidence.
    - Accept only real editorial uploads hosted by The Hard Tackle.
    - Reject GIFs, logos, site assets, placeholders and undersized images.
    - Never fall back to arbitrary page <img> tags or generic site images.
    - Return an empty string when no reliable image is found.
    """
    print("🔎 اجرای روش اختصاصی تصویر The Hard Tackle...")

    candidates = []

    page = fetch_article_page(article_url) if article_url else ""

    if page:
        for item in get_article_image_candidates(page, article_url):
            source = item.get("source", "")
            if source not in {"og:image", "og:image:url", "twitter:image"}:
                continue

            url = _normalise_wordpress_image_url(item.get("url", ""))
            if not _is_editorial_image_url(url):
                continue

            candidates.append({
                "url": url,
                "score": TRUSTED_PAGE_SOURCES[source],
                "source": source,
            })

        for item in _extract_article_jsonld_images(page, article_url):
            url = _normalise_wordpress_image_url(item.get("url", ""))
            if not _is_editorial_image_url(url):
                continue
            candidates.append({
                **item,
                "url": url,
            })

    # RSS media_content/enclosure is article-scoped and safer than arbitrary
    # images scraped from the page body or its recommendation widgets.
    for item in get_rss_image_candidates(entry):
        source = item.get("source", "")
        if source not in TRUSTED_RSS_SOURCES:
            continue

        url = _normalise_wordpress_image_url(item.get("url", ""))
        if not _is_editorial_image_url(url):
            continue

        candidates.append({
            "url": url,
            "score": TRUSTED_RSS_SOURCES[source],
            "source": source,
        })

    # Deduplicate while preserving the strongest source priority.
    unique = {}
    for item in candidates:
        url = item["url"]
        if url not in unique or item["score"] > unique[url]["score"]:
            unique[url] = item

    ranked = sorted(
        unique.values(),
        key=lambda item: item["score"],
        reverse=True,
    )

    if not ranked:
        print("⚠️ تصویر معتبر و اختصاصی برای این خبر پیدا نشد.")
        return ""

    # Try a few candidates in priority order. Never choose an unverified fallback.
    for item in ranked[:5]:
        url = item["url"]
        print(
            f"بررسی تصویر {item['source']} در The Hard Tackle: {url}"
        )

        valid, width, height = _image_is_reachable_and_large_enough(url)
        if not valid:
            continue

        print(
            f"✓ تصویر معتبر The Hard Tackle انتخاب شد "
            f"({width}x{height}, منبع: {item['source']})."
        )
        return url

    print(
        "⚠️ هیچ تصویر اختصاصیِ قابل‌استفاده‌ای از The Hard Tackle "
        "تأیید نشد؛ خبر بدون تصویر ارسال می‌شود."
    )
    return ""
