import re
from urllib.parse import urlsplit

BLOCKED_URL_PATTERNS = [
    # AS.com: مطالب رأی‌گیری Biwenger / Superpica درباره بهترین بازیکن هر مسابقه.
    r"^https?://(?:www\\.)?as\\.com/futbol/primera/[^?#]*(?:superpica|biwenger)[^?#]*(?:[/?#]|$)",
    # AS.com: صفحه جدول رده‌بندی لالیگا، نه خبر قابل انتشار.
    r"^https?://(?:www\\.)?as\\.com/resultados/futbol/primera/clasificacion(?:/|$)",
    r"^https?://(?:www\\.)?101greatgoals\\.com/match-previews/",
    r"^https?://(?:www\\.)?101greatgoals\\.com/live/",
    r"^https?://(?:www\\.)?101greatgoals\\.com/.*/line-ups-confirmed(?:/|$)",
    r"^https?://(?:www\\.)?101greatgoals\\.com/.*/where-to-watch(?:/|$)",
    r"^https?://(?:www\\.)?101greatgoals\\.com/.*/prediction(?:/|$)",
    r"^https?://(?:www\\.)?football-italia\\.net/serie-a-week-\\d+-liveblog-",
    r"^https?://(?:www\\.)?fourfourtwo\\.com/products-kit(?:/|$)",
    # FourFourTwo quiz articles are non-news content and should not be published.
    r"^https?://(?:www\\.)?fourfourtwo\\.com/quiz(?:/|$)",
    r"^https?://(?:www\\.)?fourfourtwo\\.com/.*/watch-.*",
    r"^https?://(?:www\\.)?bulinews\\.com/confirmed-lineups-.*",
    # Bulinews confirmed lineups for the 2. Bundesliga are also non-news posts.
    r"^https?://(?:www\\.)?bulinews\\.com/confirmed-2-bundesliga-lineups(?:-|/|$)",
    # Bulinews fantasy-football content (tips, scout squads, fantasy shows, etc.)
    # appears under both legacy slugs and /news/<id>/fantasy-... URLs.
    r"^https?://(?:www\\.)?bulinews\\.com/(?:news/\\d+/)?fantasy(?:[-/]|$)",
    # French Football Weekly has republished match line-ups after the fixture was played.
    # Its RSS publication date alone cannot distinguish these stale match posts.
    r"^https?://(?:www\\.)?frenchfootballweekly\\.com/\\d{4}/\\d{2}/\\d{2}/[^?#]*(?:official-line-ups|probable-compositions|line-ups|lineup|compositions)(?:/|$)",
]


def is_blocked_news(news):
    """
    فیلتر اعلام دسته‌جمعی برنامه مسابقات همراه با پخش تلویزیونی
    فقط برای منبع 101GreatGoals.
    """
    if not isinstance(news, dict):
        return False

    url = str(news.get("link", "") or "").strip()
    try:
        parsed = urlsplit(url)
        hostname = (parsed.hostname or "").lower()
        path = (parsed.path or "").lower()
    except Exception:
        return False

    # BBC Sport: آزمون‌ها و مسابقه‌های دانستنی (Quiz / Quizzes) خبر محسوب نمی‌شوند.
    if hostname in {"bbc.co.uk", "www.bbc.co.uk", "bbc.com", "www.bbc.com"}:
        title = str(news.get("title", "") or "")
        if re.search(r"\\b(?:quiz|quizzes|quizz(?:ed|ing))\\b", title, flags=re.IGNORECASE):
            print(f"⛔ Blocked BBC quiz headline: {title}")
            return True

    # CBS Sports: راهنماهای تماشای مسابقات و پخش زنده
    # فقط مقاله‌های فوتبال با موضوع راهنمای تماشا مسدود می‌شوند.
    if hostname in {"cbssports.com", "www.cbssports.com"}:
        entry = news.get("entry") or {}
        parts = [
            news.get("title", ""),
            news.get("summary", ""),
            news.get("description", ""),
        ]
        for field in ("title", "summary", "description"):
            try:
                parts.append(entry.get(field, ""))
            except Exception:
                pass

        text = " ".join(str(part or "") for part in parts).lower()
        is_soccer_article = path.startswith("/soccer/")
        is_watch_guide = (
            "where-to-watch" in path
            or (
                any(term in text for term in (
                    "where to watch", "live stream", "kickoff time",
                    "how to watch",
                ))
                and any(term in text for term in (
                    "games", "matches", "schedule", "carabao cup",
                    "league cup", "fa cup", "champions league",
                    "premier league",
                ))
            )
        )

        if is_soccer_article and is_watch_guide:
            print(f"⛔ Blocked CBS Sports soccer viewing guide: {url}")
            return True

        return False

    if hostname not in {"101greatgoals.com", "www.101greatgoals.com"}:
        return False

    entry = news.get("entry") or {}
    parts = [
        news.get("title", ""),
        news.get("summary", ""),
        news.get("description", ""),
    ]
    for field in ("title", "summary", "description"):
        try:
            parts.append(entry.get(field, ""))
        except Exception:
            pass

    text = " ".join(str(part or "") for part in parts).lower()

    fixture_terms = (
        "fixture", "fixtures", "schedule", "schedules",
        "برنامه مسابقات", "برنامه کامل مسابقات",
        "فهرست کامل دیدارها", "زمان‌بندی مسابقات",
        "تغییرات برنامه مسابقات",
    )
    broadcast_terms = (
        "tv", "television", "broadcast", "broadcasting",
        "sky sports", "tnt sports", "live on", "where to watch",
        "پخش تلویزیونی", "پخش زنده تلویزیونی",
        "شبکه پخش", "حق پخش",
    )

    has_fixtures = any(term in path or term in text for term in fixture_terms)
    has_broadcast = any(term in path or term in text for term in broadcast_terms)
    seasonal_terms = (
        "boxing-day", "christmas", "new-year", "january",
        "december", "holiday", "holidays",
    )
    has_seasonal_context = any(term in path for term in seasonal_terms)

    if has_fixtures and has_broadcast:
        print(f"⛔ Blocked 101GreatGoals TV fixture announcement: {url}")
        return True

    bulk_announcement = any(term in text for term in (
        "اعلام برنامه کامل", "فهرست کامل دیدارها",
        "complete fixture list", "full fixture list",
        "fixture changes", "tv fixture announcement",
    ))
    if bulk_announcement and (has_broadcast or has_seasonal_context):
        print(f"⛔ Blocked 101GreatGoals bulk fixture announcement: {url}")
        return True

    return False


def is_blocked_url(url):
    """اگر URL جزو صفحات غیرقابل انتشار باشد True برمی‌گرداند."""
    if not url:
        return False
    url = url.strip().lower()
    for pattern in BLOCKED_URL_PATTERNS:
        if re.match(pattern, url):
            print(f"⛔ Blocked URL: {url}")
            return True
    return False
