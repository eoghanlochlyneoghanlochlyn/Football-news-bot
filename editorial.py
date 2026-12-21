"""Editorial selection for Football News Bot.

Only high-value or genuinely distinctive football stories are sent to translation.
The classifier evaluates RSS title + available RSS summary; it does not pretend that
an unavailable full article has been read. Any API/validation failure is fail-closed.
"""
import html
import json
import re
import time
from typing import Any

import requests

from seen import load_seen, save_seen
from utils import normalize_url, normalize_title

from translator import (
    GEMINI_API_KEYS,
    GEMINI_API_URL,
    GEMINI_RATE_LIMIT_DELAY,
    REQUEST_TIMEOUT,
    clean_model_response,
    extract_gemini_text,
)

BATCH_SIZE = 30
MIN_PUBLISH_SCORE = 72
MAX_SUMMARY_LENGTH = 1800
MAX_TITLE_LENGTH = 350
EDITORIAL_STATE_KEY = "_editorial_state"
REJECTION_BLACKLIST_THRESHOLD = 2
PRIORITY_CLUB_BONUS = 8
PRIORITY_PLAYER_BONUS = 8
PRIORITY_PLAYER_ALIASES = {
    "Lionel Messi": ("lionel messi", "messi"),
    "Cristiano Ronaldo": ("cristiano ronaldo", "ronaldo"),
}

PRIORITY_CLUB_ALIASES = {
    "Real Madrid": ("real madrid", "real madrid cf"),
    "Barcelona": ("fc barcelona", "barcelona", "barça", "barca"),
    "Manchester United": ("manchester united", "man united", "man utd", "man u"),
    "Manchester City": ("manchester city", "man city"),
    "Chelsea": ("chelsea fc", "chelsea"),
    "Arsenal": ("arsenal fc", "arsenal"),
    "Liverpool": ("liverpool fc", "liverpool"),
    "Bayern Munich": ("bayern munich", "fc bayern", "bayern"),
    "Borussia Dortmund": ("borussia dortmund", "dortmund", "bvb"),
    "Paris Saint-Germain": ("paris saint-germain", "paris saint germain", "psg"),
    "Juventus": ("juventus", "juve"),
    "AC Milan": ("ac milan", "a.c. milan", "milan"),
    "Inter Milan": ("inter milan", "internazionale", "inter"),
}

EDITORIAL_PROMPT = """You are the senior editor of a high-quality Persian football news channel.
Your job is to select ONLY stories that are genuinely important OR unusually distinctive.
The channel already has separate match-results, fixtures and live-event coverage. Be selective.

PUBLISH when the supplied title/summary supports at least one of these:
- Official or near-official major transfers, signed contracts, confirmed bids or decisive negotiations.
- Major club/manager decisions: appointment, dismissal, resignation, takeover, serious sanctions.
- Significant injuries, suspensions, returns or availability news affecting important players/teams.
- Major competition, governance, disciplinary, financial or legal developments.
- Important match-related developments that are actual news (not routine previews, lineups, predictions or watch guides).
- Exceptional records, milestones, unusual incidents, or genuinely exclusive/distinctive reporting.
- A credible report that adds material new information to an ongoing story.

DO NOT PUBLISH:
- Routine transfer speculation, vague interest, recycled rumours or unsupported claims.
- Generic opinion, tactical analysis, player ratings, routine interviews or promotional content.
- Match previews, predictions, probable/confirmed lineups, live blogs, schedules, where-to-watch guides.
- Quizzes, polls, fantasy football, rankings/lists without a meaningful news event, merchandise or ads.
- Routine training updates, routine press-conference quotes, generic injury roundups or evergreen explainers.
Editorial rules:
1. Judge the actual news value, not merely the fame of a club/player or the source's name.
   Stories genuinely concerning Real Madrid, Barcelona, Manchester United, Manchester City,
   Chelsea, Arsenal, Liverpool, Bayern Munich, Borussia Dortmund, Paris Saint-Germain,
   Juventus, AC Milan or Inter Milan receive a modest priority bonus in the bot's scoring.
   A headline mentioning Lionel Messi or Cristiano Ronaldo also receives a separate modest bonus.
   This bonus must not turn routine fixtures, lineups, recycled rumours or generic content into news.
2. A small source can carry an important official announcement; a famous source can publish low-value content.
3. Evaluate every supplied RSS item independently for news value. Do not reject an item because another
   article, source, or earlier report covers the same event or subject. Duplicate publication prevention
   is handled separately by the bot after Gemini's editorial review.
4. Do not infer facts that are absent from the supplied RSS data.
5. When the summary is missing or too vague to establish importance, reject it.
6. Be conservative: select only items with score >= 72. Scores reflect news value, distinctiveness,
   credibility indicated by the supplied text, and freshness.
7. Do not impose a daily publication quota. Return every item that independently meets the bar.

Return ONLY valid JSON in this exact structure:
{"decisions":[{"id":0,"score":88,"category":"official_transfer","approved":true,"reason":"Short factual explanation"}]}

Allowed categories:
official_transfer, transfer_development, club_decision, injury_suspension,
competition_governance, match_development, record_milestone, exclusive_report,
other_important.

Return exactly one decision for EVERY supplied item ID, including rejected items.
Set approved=true only when score >= 72; otherwise set approved=false.
For rejected items, provide a concise factual reason explaining why the supplied information
does not meet the publication threshold. Do not omit rejected items.
Reason must be based only on supplied information.
"""

_ALLOWED_CATEGORIES = {
    "official_transfer",
    "transfer_development",
    "club_decision",
    "injury_suspension",
    "competition_governance",
    "match_development",
    "record_milestone",
    "exclusive_report",
    "other_important",
}


def _plain_text(value: Any) -> str:
    """Convert common RSS values to bounded plain text."""
    if value is None:
        return ""
    if isinstance(value, list):
        parts = []
        for item in value:
            if isinstance(item, dict):
                item = item.get("value", "")
            if item:
                parts.append(str(item))
        value = " ".join(parts)
    elif isinstance(value, dict):
        value = value.get("value", "")
    text = html.unescape(str(value))
    text = re.sub(r"(?is)<(script|style)\b[^>]*>.*?</\1>", " ", text)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _news_summary(news: dict) -> str:
    parts = []
    for key in ("summary", "description", "content", "text"):
        value = _plain_text(news.get(key))
        if value and value not in parts:
            parts.append(value)
    entry = news.get("entry")
    if isinstance(entry, dict):
        for key in ("summary", "description", "content"):
            value = _plain_text(entry.get(key))
            if value and value not in parts:
                parts.append(value)
    return " ".join(parts)[:MAX_SUMMARY_LENGTH]


def _prepare_batch(batch: list[dict]) -> list[dict]:
    prepared = []
    for local_id, news in enumerate(batch):
        if not isinstance(news, dict):
            continue
        title = _plain_text(news.get("title"))[:MAX_TITLE_LENGTH]
        if not title:
            continue
        prepared.append({
            "id": local_id,
            "title": title,
            "source": _plain_text(news.get("source"))[:100],
            "summary": _news_summary(news),
        })
    return prepared


def _validate_selection(payload: Any, valid_ids: set[int]) -> list[dict]:
    if not isinstance(payload, dict) or not isinstance(payload.get("decisions"), list):
        raise ValueError("Editorial response must contain a decisions array.")

    decisions = []
    seen_ids = set()
    for item in payload["decisions"]:
        if not isinstance(item, dict):
            raise ValueError("Editorial decision item is not an object.")
        item_id = item.get("id")
        score = item.get("score")
        category = item.get("category")
        reason = item.get("reason")

        if isinstance(item_id, bool) or not isinstance(item_id, int) or item_id not in valid_ids:
            raise ValueError("Editorial response contains an unknown item id.")
        if item_id in seen_ids:
            raise ValueError("Editorial response contains a duplicate item id.")
        if isinstance(score, bool) or not isinstance(score, int) or not 0 <= score <= 100:
            raise ValueError("Editorial score is invalid.")
        if category not in _ALLOWED_CATEGORIES:
            raise ValueError("Editorial category is invalid.")
        if not isinstance(reason, str) or not reason.strip() or len(reason) > 300:
            raise ValueError("Editorial reason is invalid.")

        seen_ids.add(item_id)
        decisions.append({
            "id": item_id,
            "score": score,
            "category": category,
            "approved": score >= MIN_PUBLISH_SCORE,
            "reason": reason.strip(),
        })

    if seen_ids != valid_ids:
        missing_ids = sorted(valid_ids - seen_ids)
        raise ValueError(f"Editorial response omitted item IDs: {missing_ids}")

    return decisions


def _classify_batch(batch: list[dict]) -> list[dict]:
    if not GEMINI_API_KEYS:
        raise RuntimeError("No Gemini API key is configured for editorial selection.")

    prepared = _prepare_batch(batch)
    if not prepared:
        return []

    prompt = (
        EDITORIAL_PROMPT
        + "\n\nRSS items (JSON):\n"
        + json.dumps(prepared, ensure_ascii=False)
    )
    request_payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.1,
            "responseMimeType": "application/json",
        },
    }

    errors = []
    attempts = len(GEMINI_API_KEYS)
    for offset in range(attempts):
        api_key = GEMINI_API_KEYS[offset]
        try:
            time.sleep(GEMINI_RATE_LIMIT_DELAY)
            response = requests.post(
                GEMINI_API_URL + "?key=" + api_key,
                json=request_payload,
                headers={"Content-Type": "application/json"},
                timeout=REQUEST_TIMEOUT,
            )
            response.raise_for_status()
            raw_text = extract_gemini_text(response.json())
            if not raw_text:
                raise ValueError("Gemini returned an empty editorial response.")
            decoded = json.loads(clean_model_response(raw_text))
            decisions = _validate_selection(
                decoded,
                {item["id"] for item in prepared},
            )
            return decisions
        except Exception as error:
            errors.append(f"attempt {offset + 1}: {error}")

    raise RuntimeError("Editorial classification failed: " + " | ".join(errors))


def _editorial_state(seen: dict) -> dict:
    state = seen.get(EDITORIAL_STATE_KEY, {})
    if not isinstance(state, dict):
        state = {}
    state.setdefault("rejections", {})
    state.setdefault("blacklist", {})
    return state


def _news_identity(news: dict) -> str:
    link = normalize_url(news.get("link", ""))
    if link:
        return "url:" + link
    title = normalize_title(news.get("title", ""))
    return "title:" + title if title else ""


def _is_blacklisted(news: dict, blacklist: dict) -> bool:
    identity = _news_identity(news)
    if identity and identity in blacklist:
        return True
    title_identity = "title:" + normalize_title(news.get("title", ""))
    return bool(title_identity != "title:" and title_identity in blacklist)


def _priority_club_matches(news: dict) -> list[str]:
    text = normalize_title(" ".join(
        _plain_text(news.get(key))
        for key in ("title", "summary", "description", "content", "text")
    ))
    matches = []
    for club, aliases in PRIORITY_CLUB_ALIASES.items():
        for alias in aliases:
            alias_normalized = normalize_title(alias)
            if re.search(r"(?<![a-z0-9])" + re.escape(alias_normalized) + r"(?![a-z0-9])", text):
                matches.append(club)
                break
    return matches


def _priority_player_matches(news: dict) -> list[str]:
    """Match Messi/Ronaldo only in the headline, not the RSS summary."""
    title = normalize_title(_plain_text(news.get("title")))
    matches = []
    for player, aliases in PRIORITY_PLAYER_ALIASES.items():
        for alias in aliases:
            alias_normalized = normalize_title(alias)
            if re.search(r"(?<![a-z0-9])" + re.escape(alias_normalized) + r"(?![a-z0-9])", title):
                matches.append(player)
                break
    return matches


def _record_rejection(news: dict, decision: dict, state: dict) -> bool:
    identity = _news_identity(news)
    if not identity:
        return False
    rejections = state["rejections"]
    title_identity = "title:" + normalize_title(news.get("title", ""))
    identities = [identity]
    if title_identity != "title:" and title_identity != identity:
        identities.append(title_identity)

    # Count by URL and title so feed URL changes do not reset repeat rejections.
    previous_counts = [
        int(rejections.get(key, {}).get("count", 0))
        for key in identities
    ]
    count = max(previous_counts, default=0) + 1
    rejection_record = {
        "count": count,
        "title": _plain_text(news.get("title"))[:MAX_TITLE_LENGTH],
        "link": normalize_url(news.get("link", "")),
        "last_score": decision["score"],
        "last_reason": decision["reason"],
    }
    for key in identities:
        rejections[key] = rejection_record

    if count >= REJECTION_BLACKLIST_THRESHOLD:
        blacklist_record = {
            "title": _plain_text(news.get("title"))[:MAX_TITLE_LENGTH],
            "link": normalize_url(news.get("link", "")),
            "rejections": count,
            "reason": decision["reason"],
        }
        for key in identities:
            state["blacklist"][key] = blacklist_record
        print("🚫 Editorial blacklist: "
              f"title={_plain_text(news.get('title'))} | rejections={count}")
        return True
    return False


def select_important_news(news_list: list[dict]) -> list[dict]:
    """Select high-value stories and persist repeated editorial rejections."""
    if not isinstance(news_list, list) or not news_list:
        return []

    seen = load_seen()
    state = _editorial_state(seen)
    blacklist = state["blacklist"]
    eligible_news = []
    skipped_blacklist = 0
    for news in news_list:
        if isinstance(news, dict) and _is_blacklisted(news, blacklist):
            skipped_blacklist += 1
            print(f"⏭ Editorial blacklist skip: {_plain_text(news.get('title'))}")
            continue
        eligible_news.append(news)
    if skipped_blacklist:
        print(f"🚫 {skipped_blacklist} blacklisted stories skipped before Gemini.")
    if not eligible_news:
        return []

    selected = []
    for start in range(0, len(eligible_news), BATCH_SIZE):
        batch = eligible_news[start:start + BATCH_SIZE]
        decisions = _classify_batch(batch)
        state_changed = False
        for decision in decisions:
            item_id = decision["id"]
            if item_id < 0 or item_id >= len(batch):
                continue
            news = batch[item_id]
            if not isinstance(news, dict):
                continue
            clubs = _priority_club_matches(news)
            players = _priority_player_matches(news)
            club_bonus = PRIORITY_CLUB_BONUS if clubs else 0
            player_bonus = PRIORITY_PLAYER_BONUS if players else 0
            bonus = club_bonus + player_bonus
            final_score = min(100, decision["score"] + bonus)
            if bonus:
                print("⭐ Editorial priority boost: "
                      f"title={_plain_text(news.get('title'))} | "
                      f"clubs={', '.join(clubs) or '-'} | players={', '.join(players) or '-'} | "
                      f"club_bonus=+{club_bonus} | player_bonus=+{player_bonus} | "
                      f"score={decision['score']}->{final_score}")
            if final_score >= MIN_PUBLISH_SCORE:
                approved_news = dict(news)
                approved_news["editorial_score"] = final_score
                approved_news["editorial_base_score"] = decision["score"]
                approved_news["editorial_club_bonus"] = club_bonus
                approved_news["editorial_priority_clubs"] = clubs
                approved_news["editorial_player_bonus"] = player_bonus
                approved_news["editorial_priority_players"] = players
                approved_news["editorial_category"] = decision["category"]
                approved_news["editorial_reason"] = decision["reason"]
                selected.append(approved_news)
            else:
                print("🧠 Editorial rejected: "
                      f"title={_plain_text(news.get('title'))} | score={final_score} | "
                      f"category={decision['category']} | reason={decision['reason']}")
                _record_rejection(news, {**decision, "score": final_score}, state)
                state_changed = True
        if state_changed:
            seen[EDITORIAL_STATE_KEY] = state
            if not save_seen(seen):
                raise RuntimeError("Could not persist editorial rejection history.")

    print(f"🧠 Editorial selection: {len(selected)} of {len(eligible_news)} stories approved "
          f"(minimum score {MIN_PUBLISH_SCORE}; club/player bonuses +{PRIORITY_CLUB_BONUS}/+{PRIORITY_PLAYER_BONUS}).")
    return selected
