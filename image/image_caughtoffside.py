import html
import json
import re
from urllib.parse import urljoin, urlsplit, urlunsplit

from config import MIN_IMAGE_HEIGHT, MIN_IMAGE_WIDTH
from image.image_dimensions import get_real_image_dimensions
from image.image_filters import looks_like_site_asset_url, looks_like_thumbnail_url
from image.image_page import fetch_article_page
from image.image_rss import get_best_rss_image


def _normalize_article_url(url):
    parsed = urlsplit(url)
    return urlunsplit((
        parsed.scheme.lower(),
        (parsed.hostname or "").lower(),
        parsed.path.rstrip("/"),
        "",
        "",
    ))


def _meta_attributes(tag):
    return {
        key.lower(): html.unescape(value.strip())
        for key, value in re.findall(
            r"""([\w:-]+)\s*=\s*["']([^"']*)["']""",
            tag,
            re.IGNORECASE,
        )
    }


def extract_caughtoffside_candidates(content, article_url):
    """
    فقط تصویرهای معرفی‌شده به‌عنوان تصویر همان مقاله را می‌پذیرد:
    og:image، twitter:image و image در JSON-LD مقاله‌ای که URL آن
    با URL خبر یکی باشد. تصاویر بدنه، مطالب مرتبط و RSS بررسی نمی‌شوند.
    """
    candidates = []
    meta_values = {}

    for tag in re.findall(r"<meta\b[^>]*>", content, re.IGNORECASE):
        attrs = _meta_attributes(tag)
        key = (attrs.get("property") or attrs.get("name") or "").lower()
        value = attrs.get("content", "").strip()
        if key and value:
            meta_values.setdefault(key, value)

    for key, source, priority in (
        ("og:image", "og:image", 300),
        ("og:image:url", "og:image:url", 280),
        ("twitter:image", "twitter:image", 220),
        ("twitter:image:src", "twitter:image", 210),
    ):
        value = meta_values.get(key)
        if value:
            candidates.append({
                "url": urljoin(article_url, value),
                "source": source,
                "priority": priority,
            })

    article_url_normalized = _normalize_article_url(article_url)

    blocks = re.findall(
        r'<script\b[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
        content,
        re.IGNORECASE | re.DOTALL,
    )

    def walk_objects(value):
        if isinstance(value, dict):
            yield value
            graph = value.get("@graph")
            if isinstance(graph, list):
                for item in graph:
                    yield from walk_objects(item)
        elif isinstance(value, list):
            for item in value:
                yield from walk_objects(item)

    for block in blocks:
        try:
            data = json.loads(html.unescape(block.strip()))
        except Exception:
            continue

        for obj in walk_objects(data):
            obj_type = obj.get("@type", [])
            if isinstance(obj_type, str):
                obj_type = [obj_type]
            if not any(
                str(item).lower() in {
                    "article", "newsarticle", "reportagenewsarticle"
                }
                for item in obj_type
            ):
                continue

            article_urls = []
            obj_url = obj.get("url")
            if isinstance(obj_url, str):
                article_urls.append(obj_url)
            main_entity = obj.get("mainEntityOfPage")
            if isinstance(main_entity, str):
                article_urls.append(main_entity)
            elif isinstance(main_entity, dict):
                main_url = main_entity.get("@id") or main_entity.get("url")
                if isinstance(main_url, str):
                    article_urls.append(main_url)

            if not any(
                _normalize_article_url(url) == article_url_normalized
                for url in article_urls
            ):
                continue

            images = obj.get("image", [])
            if isinstance(images, (str, dict)):
                images = [images]

            for image in images if isinstance(images, list) else []:
                if isinstance(image, str):
                    image_url = image
                elif isinstance(image, dict):
                    image_url = image.get("url") or image.get("contentUrl") or ""
                else:
                    continue

                if image_url:
                    candidates.append({
                        "url": urljoin(article_url, image_url),
                        "source": "article-jsonld",
                        "priority": 260,
                    })

    # حذف آدرس‌های تکراری با حفظ اولویت ترتیب منبع
    unique = []
    seen = set()
    for candidate in candidates:
        url = candidate["url"].strip()
        if not url or url in seen:
            continue
        seen.add(url)
        candidate["url"] = url
        unique.append(candidate)

    return unique


def get_caughtoffside_image(article_url, entry=None):
    if not article_url:
        return ""

    content = fetch_article_page(article_url)
    if not content:
        print("⚠️ CaughtOffside: صفحه خبر دریافت نشد؛ تصویر ارسال نمی‌شود.")
        return ""

    candidates = extract_caughtoffside_candidates(content, article_url)
    if not candidates:
        print("⚠️ CaughtOffside: تصویر اختصاصی مقاله در metadata پیدا نشد.")
        return _get_caughtoffside_rss_fallback(entry)

    for candidate in candidates:
        image_url = candidate["url"]
        if looks_like_site_asset_url(image_url) or looks_like_thumbnail_url(image_url):
            print(f"⛔ CaughtOffside: تصویر لوگو/thumbnail رد شد: {image_url}")
            continue

        width, height = get_real_image_dimensions(image_url)
        if width < MIN_IMAGE_WIDTH or height < MIN_IMAGE_HEIGHT:
            print(
                "⛔ CaughtOffside: ابعاد تصویر تأیید نشد؛ "
                f"{width}x{height}: {image_url}"
            )
            continue

        print(
            "✓ CaughtOffside: تصویر مقاله از metadata انتخاب شد "
            f"({candidate['source']}, {width}x{height})."
        )
        print(image_url)
        return image_url

    print("⚠️ CaughtOffside: تصویر معتبر از metadata پیدا نشد.")
    return _get_caughtoffside_rss_fallback(entry)


def _get_caughtoffside_rss_fallback(entry):
    """
    فقط در صورت شکست تصویر metadata مقاله، از تصویر همان آیتم RSS
    استفاده می‌کند؛ تصاویر بدنه و مطالب مرتبط صفحه هرگز fallback نیستند.
    """
    if entry is None:
        print("⚠️ CaughtOffside: آیتم RSS برای fallback در دسترس نیست.")
        return ""

    try:
        result = get_best_rss_image(entry) or {}
        image_url = (result.get("url") or "").strip()
        if not image_url:
            print("⚠️ CaughtOffside: تصویر در RSS این خبر هم پیدا نشد.")
            return ""

        if looks_like_site_asset_url(image_url) or looks_like_thumbnail_url(image_url):
            print(f"⛔ CaughtOffside: تصویر RSS لوگو/thumbnail است: {image_url}")
            return ""

        width, height = get_real_image_dimensions(image_url)
        if width > 0 and height > 0 and (
            width < MIN_IMAGE_WIDTH or height < MIN_IMAGE_HEIGHT
        ):
            print(
                "⛔ CaughtOffside: تصویر RSS کوچک است؛ "
                f"{width}x{height}: {image_url}"
            )
            return ""

        print(
            "✓ CaughtOffside: تصویر از RSS همان خبر به‌عنوان fallback انتخاب شد "
            f"({width}x{height})."
        )
        print(image_url)
        return image_url

    except Exception as error:
        print(f"⚠️ CaughtOffside: خطا در fallback تصویر RSS: {error}")
        return ""
