# -*- coding: utf-8 -*-
"""
Real-Time Web Scraper for Supply Chain Intelligence (CounterVerse).
Scrapes live news from Google News RSS and GDELT 2.0 Document API,
validates publication dates (<= 365 days), source URLs, and publisher metadata,
deduplicates across providers, and NEVER injects synthetic fallback articles.
"""

from __future__ import annotations

import html
import logging
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Any, Dict, List

from src.news_verification import (
    deduplicate_and_rank_articles,
    normalize_and_validate_article,
)

logger = logging.getLogger(__name__)

# Focused search queries (NOT prewritten news headlines)
SCRAPE_QUERIES = [
    "Gallium Germanium export restrictions China",
    "semiconductor manufacturing disruption automotive",
    "automotive MCU microcontroller chip shortage",
    "wafer fabrication shutdown semiconductor",
    "port congestion semiconductor shipments",
    "China semiconductor export controls automotive",
    "Indian automotive component supply chain disruption",
]

DISRUPTION_KEYWORDS = {
    "high": [
        "halt", "halts", "halted", "shutdown", "bans", "ban", "restricts", "restriction",
        "curbs", "crisis", "shortage", "stoppage", "blockade", "sanctions", "earthquake",
        "explosion", "fire", "embargo", "critical", "severe", "choke point",
    ],
    "medium": [
        "delay", "delays", "delayed", "disrupt", "disruption", "bottleneck", "divert",
        "diverted", "tariff", "tariffs", "constraint", "constrained", "starved", "congestion",
        "backorder", "backlog", "vulnerable", "strike",
    ],
    "low": [
        "monitor", "review", "caution", "forecast", "fluctuation", "inventory", "shift",
    ],
}


def _strip_html(raw_html: str) -> str:
    """Removes HTML tags and unescapes HTML entities."""
    if not raw_html:
        return ""
    clean = re.sub(r"<[^>]+>", " ", raw_html)
    clean = html.unescape(clean)
    clean = re.sub(r"\s+", " ", clean).strip()
    return clean


def calculate_disruption_score(title: str, description: str = "") -> Dict[str, Any]:
    """
    Evaluates news text for CounterVerse supply chain disruption relevance.
    This is a CounterVerse-computed relevance/risk heuristic, NOT a publisher-provided fact.
    """
    text = f"{title} {description}".lower()
    detected_high = [kw for kw in DISRUPTION_KEYWORDS["high"] if re.search(r"\b" + re.escape(kw) + r"\b", text)]
    detected_med = [kw for kw in DISRUPTION_KEYWORDS["medium"] if re.search(r"\b" + re.escape(kw) + r"\b", text)]
    detected_low = [kw for kw in DISRUPTION_KEYWORDS["low"] if re.search(r"\b" + re.escape(kw) + r"\b", text)]

    raw_score = (len(detected_high) * 28) + (len(detected_med) * 14) + (len(detected_low) * 6)

    if "gallium" in text or "germanium" in text:
        raw_score += 25
    if "tsmc" in text or "wafer" in text:
        raw_score += 20
    if "automotive" in text or "auto" in text or "ecu" in text:
        raw_score += 15
    if "red sea" in text or "suez" in text or "strait" in text:
        raw_score += 20
    if "india" in text or "maruti" in text or "tata" in text:
        raw_score += 15

    score = min(98, max(20, raw_score))

    if score >= 70 or detected_high:
        severity = "HIGH"
        level = 3
    elif score >= 45 or detected_med:
        severity = "MEDIUM"
        level = 2
    else:
        severity = "LOW"
        level = 1

    return {
        "disruption_score": score,
        "severity": severity,
        "severity_level": level,
        "matched_keywords": detected_high + detected_med + detected_low,
    }


def _infer_chokepoint_and_vector(title: str, text: str = "") -> tuple[str, str]:
    t = f"{title} {text}".lower()
    if any(k in t for k in ["gallium", "germanium", "lithium", "cobalt", "raw material", "mineral", "mining"]):
        return "Raw Material Supplier", "Export restriction"
    if any(k in t for k in ["tsmc", "fab", "wafer", "foundry", "lithography", "semiconductor fab", "cleanroom"]):
        return "Semiconductor Fab", "Semiconductor fab shutdown"
    if any(k in t for k in ["port", "dock", "berth", "container", "vessel", "shipping", "red sea", "suez", "shanghai"]):
        return "Port/Logistics", "Maritime disruption"
    if any(k in t for k in ["strike", "worker", "union", "labour", "walkout"]):
        return "Tier-2 Supplier", "Labour strike"
    if any(k in t for k in ["ecu", "microcontroller", "mcu", "chip", "semiconductor", "automotive"]):
        return "Tier-1 Supplier", "Component allocation"
    return "Supply Node", "Supply chain disruption"


def _classify_exception_status(exc: Exception) -> str:
    msg = str(exc).lower()
    if isinstance(exc, ET.ParseError) or "xml" in msg or "parse" in msg:
        return "parse_error"
    if "timed out" in msg or "timeout" in msg:
        return "timeout"
    if "http" in msg or "403" in msg or "429" in msg or "status" in msg:
        return "http_error"
    return "unavailable"


def scrape_google_news_rss(
    query: str,
    max_items: int = 6,
    resolve_redirects: bool = True,
    diag_out: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """
    Scrapes real-time headlines from Google News RSS and validates each item's
    publication date, URL, and publisher metadata. Never fabricates missing fields.
    """
    encoded_query = urllib.parse.quote(query)
    rss_url = f"https://news.google.com/rss/search?q={encoded_query}&hl=en-IN&gl=IN&ceid=IN:en"

    headers = {
        "User-Agent": "Mozilla/5.0 (compatible; CounterVerseIngest/2.0)",
        "Accept": "application/rss+xml, application/xml, text/xml;q=0.9, */*;q=0.8",
    }

    if diag_out is not None:
        diag_out["requests_attempted"] = diag_out.get("requests_attempted", 0) + 1

    articles: List[Dict[str, Any]] = []
    content = ""
    try:
        last_fetch_exc: Optional[Exception] = None
        try:
            import requests
            resp = requests.get(rss_url, headers=headers, timeout=7.0)
            if resp.status_code == 200:
                content = resp.text
            else:
                last_fetch_exc = RuntimeError(f"HTTP {resp.status_code}")
        except Exception as exc:
            last_fetch_exc = exc
            logger.debug(f"requests RSS fetch fallback to urllib for '{query}': {exc}")

        if not content:
            req = urllib.request.Request(rss_url, headers=headers)
            with urllib.request.urlopen(req, timeout=7.0) as resp:
                content = resp.read().decode("utf-8", errors="replace")

        if diag_out is not None:
            diag_out["successful_responses"] = diag_out.get("successful_responses", 0) + 1

        root = ET.fromstring(content)
        items = root.findall(".//item")

        for item in items[:max_items]:
            title_el = item.find("title")
            link_el = item.find("link")
            pubdate_el = item.find("pubDate")
            desc_el = item.find("description")
            source_el = item.find("source")

            raw_title = _strip_html(title_el.text or "") if title_el is not None else ""
            publisher = _strip_html(source_el.text or "") if source_el is not None else ""
            publisher_url = source_el.attrib.get("url", "").strip() if source_el is not None else ""

            clean_title = raw_title
            if not publisher and " - " in clean_title:
                parts = clean_title.rsplit(" - ", 1)
                clean_title = parts[0].strip()
                publisher = parts[1].strip()

            clean_desc = _strip_html(desc_el.text or "") if desc_el is not None else ""
            link = (link_el.text or "").strip() if link_el is not None else ""
            raw_pub_date = (pubdate_el.text or "").strip() if pubdate_el is not None else None

            if not clean_title:
                continue

            normalized = normalize_and_validate_article(
                {
                    "title": clean_title,
                    "article_snippet": clean_desc,
                    "publisher": publisher,
                    "publisher_url": publisher_url,
                    "original_url": link,
                    "published_at": raw_pub_date,
                    "language": "en",
                    "is_synthetic": False,
                },
                provider="Google News RSS",
                resolve_redirects=resolve_redirects,
            )

            eval_meta = calculate_disruption_score(clean_title, clean_desc)
            score = eval_meta["disruption_score"]
            polarity = normalized.get("event_polarity", "uncertain")
            occurrence = normalized.get("occurrence_type", "unknown")
            is_confirmed_adverse = (polarity == "adverse" and occurrence == "observed")
            if is_confirmed_adverse:
                ui_severity = "CRITICAL" if score >= 80 else ("SEVERE" if score >= 60 else "MODERATE")
            else:
                ui_severity = "MODERATE"
            choke_point, vector = _infer_chokepoint_and_vector(clean_title, clean_desc)

            normalized.update({
                "query_topic": query,
                "topic": query.split()[0].title() if query else "Supply Chain",
                "counterverse_relevance_score": score,
                "disruption_score": score if is_confirmed_adverse else 0,
                "disruptionScore": score if is_confirmed_adverse else 0,
                "severity": ui_severity,
                "severity_level": eval_meta["severity_level"] if is_confirmed_adverse else 1,
                "matched_keywords": eval_meta["matched_keywords"],
                "chokePoint": choke_point,
                "vector": vector,
            })
            articles.append(normalized)
    except ET.ParseError as e:
        logger.warning(f"Google News RSS invalid XML for query '{query}': {e}")
        if diag_out is not None:
            diag_out["last_status"] = "parse_error"
            diag_out["last_error"] = str(e)
    except Exception as e:
        logger.warning(f"Google News RSS scrape failed for query '{query}': {e}")
        if diag_out is not None:
            diag_out["last_status"] = _classify_exception_status(e)
            diag_out["last_error"] = str(e)

    return articles


def scrape_gdelt_live(
    max_items: int = 6,
    diag_out: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """
    Scrapes news articles from GDELT Document 2.0 API.
    Strictly preserves `seendate` as `first_seen_at` and NEVER treats it as `published_at`.
    Tracks actual retry attempts from fetch_live_gdelt_headlines().
    """
    try:
        from .data_sources import fetch_live_gdelt_headlines
        gdelt_res = fetch_live_gdelt_headlines(max_records=max_items)
        if diag_out is not None:
            attempts = int(gdelt_res.get("attempts_made", 1)) if isinstance(gdelt_res, dict) else 1
            diag_out["requests_attempted"] = diag_out.get("requests_attempted", 0) + max(1, attempts)
        if gdelt_res and gdelt_res.get("success"):
            if diag_out is not None:
                diag_out["successful_responses"] = diag_out.get("successful_responses", 0) + 1
            articles: List[Dict[str, Any]] = []
            for a in gdelt_res.get("articles", []):
                t = (a.get("title") or "").strip()
                if not t:
                    continue
                normalized = normalize_and_validate_article(
                    {
                        "title": t,
                        "article_snippet": "",
                        "publisher": a.get("domain") or "",
                        "original_url": a.get("url") or "",
                        "published_at": a.get("published_at"),
                        "first_seen_at": a.get("seendate"),
                        "language": a.get("language") or "en",
                        "is_synthetic": False,
                    },
                    provider="GDELT",
                    resolve_redirects=False,
                )
                eval_meta = calculate_disruption_score(t)
                score = eval_meta["disruption_score"]
                ui_severity = "CRITICAL" if score >= 80 else ("SEVERE" if score >= 60 else "MODERATE")
                choke_point, vector = _infer_chokepoint_and_vector(t)
                normalized.update({
                    "query_topic": "GDELT Document 2.0",
                    "topic": "Semiconductor / Auto Supply",
                    "counterverse_relevance_score": score,
                    "disruption_score": score,
                    "disruptionScore": score,
                    "severity": ui_severity,
                    "severity_level": eval_meta["severity_level"],
                    "matched_keywords": eval_meta["matched_keywords"],
                    "chokePoint": choke_point,
                    "vector": vector,
                })
                articles.append(normalized)
            return articles
        elif diag_out is not None:
            msg = str(gdelt_res.get("message") or "GDELT unavailable")
            diag_out["last_status"] = "timeout" if "timeout" in msg.lower() else ("http_error" if "429" in msg or "http" in msg.lower() else "unavailable")
            diag_out["last_error"] = msg
    except Exception as e:
        logger.warning(f"GDELT live scrape failed: {e}")
        if diag_out is not None:
            diag_out["last_status"] = _classify_exception_status(e)
            diag_out["last_error"] = str(e)
    return []


def scrape_live_supply_chain_news(
    max_total: int = 10,
    resolve_redirects: bool = True,
) -> Dict[str, Any]:
    """
    Primary verified news scraping coordinator.
    - Fetches independently from Google News RSS and GDELT 2.0.
    - Excludes unverified, >365-day, future-dated, malformed-URL, and synthetic items.
    - Deduplicates across providers.
    - Falls back ONLY to previously validated, in-window SQLite cache if live providers yield 0 verified items.
    - Never injects synthetic fallback headlines.
    """
    rss_diag: Dict[str, Any] = {
        "provider": "Google News RSS",
        "requests_attempted": 0,
        "successful_responses": 0,
        "raw_article_count": 0,
        "provider_accepted_candidate_count": 0,
        "rejected_article_count": 0,
        "last_status": "empty",
        "last_error": None,
    }
    gdelt_diag: Dict[str, Any] = {
        "provider": "GDELT",
        "requests_attempted": 0,
        "successful_responses": 0,
        "raw_article_count": 0,
        "provider_accepted_candidate_count": 0,
        "rejected_article_count": 0,
        "last_status": "empty",
        "last_error": None,
    }

    rss_candidates: List[Dict[str, Any]] = []
    for q in SCRAPE_QUERIES[:4]:
        rss_candidates.extend(
            scrape_google_news_rss(q, max_items=4, resolve_redirects=resolve_redirects, diag_out=rss_diag)
        )
    rss_diag["raw_article_count"] = len(rss_candidates)

    gdelt_candidates = scrape_gdelt_live(max_items=6, diag_out=gdelt_diag)
    gdelt_diag["raw_article_count"] = len(gdelt_candidates)

    raw_candidates = rss_candidates + gdelt_candidates
    verified_live: List[Dict[str, Any]] = []
    rejected: List[Dict[str, Any]] = []
    rejection_reasons_summary: Dict[str, int] = {}
    non_blocking_warnings_summary: Dict[str, int] = {}

    for item in raw_candidates:
        is_ok = item.get("verification_status") == "verified_live" and not item.get("is_synthetic")
        prov = item.get("provider", "")
        diag_ref = rss_diag if prov == "Google News RSS" else gdelt_diag
        if is_ok:
            verified_live.append(item)
            diag_ref["provider_accepted_candidate_count"] += 1
            for w in item.get("non_blocking_validation_warnings", []):
                non_blocking_warnings_summary[w] = non_blocking_warnings_summary.get(w, 0) + 1
        else:
            rejected.append(item)
            diag_ref["rejected_article_count"] += 1
            for r in item.get("blocking_rejection_reasons", item.get("verification_reasons", [])):
                rejection_reasons_summary[r] = rejection_reasons_summary.get(r, 0) + 1

    for d in (rss_diag, gdelt_diag):
        if d["successful_responses"] > 0:
            d["status"] = "success" if d["raw_article_count"] > 0 else "empty"
        else:
            d["status"] = d["last_status"] if d["last_status"] != "empty" else "unavailable"

    deduped_live, dedup_removed = deduplicate_and_rank_articles(verified_live)
    top_articles = deduped_live[:max_total]
    truncated_count = max(0, len(deduped_live) - len(top_articles))

    feed_mode = "verified_live"
    if top_articles:
        if any(not a.get("original_url_resolved", False) for a in top_articles):
            feed_mode = "live_rss_metadata_validated"
        try:
            from .data_sources import cache_headlines
            cache_headlines(top_articles)
        except Exception as exc:
            logger.warning(f"Failed to cache verified live articles: {exc}")
    else:
        try:
            from .data_sources import load_cached_headlines
            cached = load_cached_headlines(max_records=max_total, max_age_days=365, verified_only=True)
            if cached:
                for c in cached:
                    c["verification_status"] = "cached_verified"
                    c["source_metadata_validated"] = True
                    c["independently_corroborated"] = False
                    if "disruptionScore" not in c:
                        sc = calculate_disruption_score(c.get("title", ""), c.get("article_snippet", ""))
                        c["disruptionScore"] = sc["disruption_score"]
                        c["disruption_score"] = sc["disruption_score"]
                        c["counterverse_relevance_score"] = sc["disruption_score"]
                        c["severity"] = "CRITICAL" if sc["disruption_score"] >= 80 else ("SEVERE" if sc["disruption_score"] >= 60 else "MODERATE")
                        choke, vec = _infer_chokepoint_and_vector(c.get("title", ""), c.get("article_snippet", ""))
                        c["chokePoint"] = choke
                        c["vector"] = vec
                top_articles = cached[:max_total]
                feed_mode = "cached_verified"
        except Exception as exc:
            logger.warning(f"Failed to load verified cache fallback: {exc}")

    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    stats = {
        "requests_attempted": rss_diag["requests_attempted"] + gdelt_diag["requests_attempted"],
        "successful_responses": rss_diag["successful_responses"] + gdelt_diag["successful_responses"],
        "raw_article_count": len(raw_candidates),
        "provider_accepted_candidate_count": len(verified_live),
        "rejected_article_count": len(rejected),
        "deduplicated_article_count": dedup_removed,
        "returned_article_count": len(top_articles),
        "truncated_article_count": truncated_count,
        "rejection_reasons_summary": rejection_reasons_summary,
        "non_blocking_warnings_summary": non_blocking_warnings_summary,
    }
    provider_diagnostics = {
        "google_news_rss": rss_diag,
        "gdelt": gdelt_diag,
    }

    if not top_articles:
        return {
            "success": False,
            "feed_mode": "unavailable",
            "scrape_timestamp_utc": now_utc,
            "total_extracted": 0,
            "articles": [],
            "rejected_articles": rejected[:10],
            "top_disruption_candidate": None,
            "message": "No verified live news articles are currently available. Please retry later.",
            "stats": stats,
            "provider_diagnostics": provider_diagnostics,
        }

    return {
        "success": True,
        "feed_mode": feed_mode,
        "scrape_timestamp_utc": now_utc,
        "total_extracted": len(top_articles),
        "articles": top_articles,
        "rejected_articles": rejected[:10],
        "top_disruption_candidate": top_articles[0],
        "message": (
            f"Retrieved {len(top_articles)} live articles with validated original URLs & 365-day dates."
            if feed_mode == "verified_live"
            else (
                f"Retrieved {len(top_articles)} live articles with validated RSS metadata & 365-day dates (original publisher URLs unresolved; not independently fact-checked)."
                if feed_mode == "live_rss_metadata_validated"
                else f"Live providers returned 0 validated articles; serving {len(top_articles)} cached validated articles within 365 days."
            )
        ),
        "stats": stats,
        "provider_diagnostics": provider_diagnostics,
    }


def auto_extract_top_disruption_headline() -> str:
    """
    Returns the highest-relevance verified article title, or empty string if none are available.
    Never returns synthetic archive text.
    """
    res = scrape_live_supply_chain_news(max_total=5)
    top = res.get("top_disruption_candidate")
    if top and top.get("title"):
        return top["title"]
    return ""
