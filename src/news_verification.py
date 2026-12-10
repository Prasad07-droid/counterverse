# -*- coding: utf-8 -*-
"""
News Source, URL, and Publication-Date Verification Engine.

Enforces strict authenticity checks for real-world news articles:
1. Rolling 365-day publication window (published_at >= now_utc - 365 days, not in future).
2. Strict separation between publisher/RSS `published_at` and GDELT `first_seen_at` (seendate).
3. Valid HTTP/HTTPS non-homepage, non-placeholder, non-synthetic article URLs.
4. Canonical URL and (normalized_title, source_domain, pub_day) deduplication.
5. Explicit verification_status:
     - "verified_live"
     - "cached_verified"
     - "unverified" (excluded from default live feed)
"""

from __future__ import annotations

import hashlib
import logging
import re
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

MAX_ARTICLE_AGE_DAYS = 365
PREFERRED_RECENT_DAYS = 30
DEFAULT_FRESHNESS_THRESHOLD_DAYS = 7
FUTURE_SKEW_TOLERANCE_SECONDS = 300  # 5 minutes clock skew

PLACEHOLDER_DOMAINS = {
    "counterverse.benchmark",
    "example.com",
    "example.org",
    "example.net",
    "localhost",
    "127.0.0.1",
    "test.local",
}

GENERIC_HOMEPAGE_PATHS = {"", "/", "/index.html", "/index.htm", "/home", "/news", "/search"}

TRACKING_QUERY_PARAMS = {
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "oc",
    "fbclid",
    "gclid",
    "ref",
}


def parse_utc_datetime(raw_value: Optional[str]) -> Optional[datetime]:
    """
    Parse RFC 2822, ISO 8601, or GDELT compact timestamps into a timezone-aware UTC datetime.
    Returns None if empty or unparseable.
    """
    if not raw_value or not isinstance(raw_value, str):
        return None
    text = raw_value.strip()
    if not text or text.lower() in {"live wire", "today", "unknown", "none", "null", "n/a"}:
        return None

    # 1. ISO 8601 (including Z suffix)
    try:
        iso_text = text.replace("Z", "+00:00")
        dt = datetime.fromisoformat(iso_text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        pass

    # 2. RFC 2822 (Google News RSS <pubDate>)
    try:
        dt = parsedate_to_datetime(text)
        if dt is not None:
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc)
    except (ValueError, TypeError):
        pass

    # 3. GDELT compact YYYYMMDDTHHMMSSZ or YYYYMMDD
    m_gdelt = re.fullmatch(r"(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})Z?", text)
    if m_gdelt:
        try:
            y, mo, d, h, mi, s = map(int, m_gdelt.groups())
            return datetime(y, mo, d, h, mi, s, tzinfo=timezone.utc)
        except ValueError:
            return None

    m_ymd = re.fullmatch(r"(\d{4})-?(\d{2})-?(\d{2})", text)
    if m_ymd:
        try:
            y, mo, d = map(int, m_ymd.groups())
            return datetime(y, mo, d, tzinfo=timezone.utc)
        except ValueError:
            return None

    return None


def validate_publication_date(
    raw_published_at: Optional[str],
    now_utc: Optional[datetime] = None,
) -> Tuple[bool, Optional[datetime], List[str]]:
    """
    Validate that `raw_published_at` is a real timestamp within [now - 365 days, now + 5m].
    Returns (is_valid, parsed_utc_datetime, reasons).
    """
    now = now_utc or datetime.now(timezone.utc)
    dt = parse_utc_datetime(raw_published_at)
    if dt is None:
        return False, None, ["missing_or_unparseable_published_at"]

    if dt > now + timedelta(seconds=FUTURE_SKEW_TOLERANCE_SECONDS):
        return False, dt, ["future_publication_date"]

    cutoff = now - timedelta(days=MAX_ARTICLE_AGE_DAYS)
    if dt < cutoff:
        return False, dt, ["older_than_365_days"]

    return True, dt, []


def classify_news_freshness(
    raw_published_at: Optional[str],
    now_utc: Optional[datetime] = None,
    freshness_threshold_days: int = DEFAULT_FRESHNESS_THRESHOLD_DAYS,
) -> Dict[str, Any]:
    """
    Classify article freshness relative to `now_utc`:
      - 0..freshness_threshold_days (default 7): 'Fresh Signal' (current)
      - (threshold+1)..30 days: 'Aging Signal' (current/aging)
      - >30 days: 'Historical Signal' (historical)
      - Missing/invalid/future date: 'Unverified Date'
    Never invents missing dates.
    """
    now = now_utc or datetime.now(timezone.utc)
    threshold = max(1, int(freshness_threshold_days))
    dt = parse_utc_datetime(raw_published_at)
    if dt is None:
        return {
            "freshness_classification": "Unverified Date",
            "news_age_days": None,
            "is_historical_signal": None,
            "freshness_threshold_days": threshold,
            "published_at_utc": None,
        }
    if dt > (now + timedelta(seconds=FUTURE_SKEW_TOLERANCE_SECONDS)):
        return {
            "freshness_classification": "Unverified Date",
            "news_age_days": None,
            "is_historical_signal": None,
            "freshness_threshold_days": threshold,
            "published_at_utc": dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
    age_days = max(0, int((now - dt).total_seconds() // 86400))
    if age_days <= threshold:
        label = "Fresh Signal"
        is_hist = False
    elif age_days <= PREFERRED_RECENT_DAYS:
        label = "Aging Signal"
        is_hist = False
    else:
        label = "Historical Signal"
        is_hist = True
    return {
        "freshness_classification": label,
        "news_age_days": age_days,
        "is_historical_signal": is_hist,
        "freshness_threshold_days": threshold,
        "published_at_utc": dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def canonicalize_url(raw_url: str) -> str:
    """Normalize URL by stripping tracking query parameters and trailing slashes."""
    if not raw_url or not isinstance(raw_url, str):
        return ""
    try:
        parsed = urllib.parse.urlsplit(raw_url.strip())
        if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
            return ""
        qs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=False)
        filtered_qs = [(k, v) for k, v in qs if k.lower() not in TRACKING_QUERY_PARAMS]
        clean_query = urllib.parse.urlencode(filtered_qs)
        path = parsed.path.rstrip("/") or "/"
        return urllib.parse.urlunsplit(
            (parsed.scheme.lower(), parsed.netloc.lower(), path, clean_query, "")
        )
    except Exception:
        return ""


def _extract_registrable_domain(netloc: str) -> str:
    host = netloc.lower().split(":")[0]
    if host.startswith("www."):
        host = host[4:]
    return host


def resolve_google_news_redirect(url: str, timeout: float = 3.0) -> Optional[str]:
    """
    Attempt HTTP redirect resolution for news.google.com links.
    Returns the resolved non-Google-News destination URL, or None if unresolved.
    """
    try:
        parsed = urllib.parse.urlsplit(url)
        if "news.google.com" not in parsed.netloc.lower():
            return url
        try:
            import requests
            resp = requests.get(
                url,
                allow_redirects=True,
                timeout=timeout,
                headers={"User-Agent": "Mozilla/5.0 (compatible; CounterVerseVerifier/2.0)"},
            )
            final_url = resp.url
            if (
                final_url
                and final_url.startswith(("http://", "https://"))
                and "news.google.com" not in urllib.parse.urlsplit(final_url).netloc.lower()
            ):
                return final_url
        except Exception:
            pass

        req = urllib.request.Request(
            url,
            method="HEAD",
            headers={"User-Agent": "Mozilla/5.0 (compatible; CounterVerseVerifier/2.0)"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            final_url = resp.geturl()
            if (
                final_url
                and final_url.startswith(("http://", "https://"))
                and "news.google.com" not in urllib.parse.urlsplit(final_url).netloc.lower()
            ):
                return final_url
    except Exception:
        pass
    return None


def classify_event_polarity(title: str, snippet: str = "") -> Dict[str, Any]:
    """
    Classify event polarity as 'adverse', 'mitigating', 'neutral', or 'uncertain'.
    Never treats bare keywords (gallium, semiconductor, export control, shortage)
    as automatic adverse disruptions without supporting action context.
    """
    text = f"{title} {snippet}".strip()
    text_lower = text.lower()

    mitigating_patterns = [
        r"\b(?:extends?|extended)\s+(?:a\s+|its\s+|the\s+)?suspension\b",
        r"\bsuspension\s+of\b[^.]{0,40}\b(?:restrictions?|controls?|curbs?|bans?|tariffs?)\b",
        r"\bsuspends?\s+(?:export\s+)?(?:restrictions?|controls?|bans?|tariffs?)\b",
        r"\blifts?\s+(?:export\s+)?(?:restrictions?|controls?|bans?|tariffs?)\b",
        r"\beases?\s+(?:export\s+)?(?:restrictions?|controls?|curbs?)\b",
        r"\bresumes?\s+(?:exports?|shipments?|production|operations)\b",
        r"\brestores?\s+supply\b",
        r"\bannounces?\s+new\s+(?:factory|fab|plant|facility)\b",
        r"\bopens?\s+new\s+(?:factory|fab|plant|facility)\b",
        r"\bexpands?\s+(?:fab\s+)?capacity\b",
        r"\bresolves?\s+(?:strike|shortage|bottleneck)\b",
    ]
    adverse_patterns = [
        r"\brestricts?\b[^.]{0,40}\b(?:exports?|shipments?|supply)\b",
        r"\bimposes?\b[^.]{0,40}\b(?:limits?|controls?|bans?|tariffs?|sanctions?)\b",
        r"\bbans?\b[^.]{0,40}\b(?:exports?|shipments?)\b",
        r"\bhalts?\s+(?:production|manufacturing|shipments?|exports?)\b",
        r"\bsuspends?\s+(?:production|manufacturing|operations|lines)\b",
        r"\bshuts?\s*down\b|\bshutdowns?\b",
        r"\bport\s+closure\b|\bwalkout\b|\blabou?r\s+strike\b",
        r"\bacute\s+shortage\b|\bsevere\s+shortage\b|\bdisrupts?\b|\bthreatens?\b",
        r"\bearthquake\b|\btyphoon\b|\bfloods?\b",
    ]
    neutral_patterns = [
        r"\bmarket\s+overview\b",
        r"\bmarket\s+report\b",
        r"\bindustry\s+(?:overview|outlook|analysis)\b",
        r"\bquarterly\s+earnings\b",
        r"\bannual\s+report\b",
        r"\bmarket\s+size\b",
    ]

    mit_matches = [m.group(0) for p in mitigating_patterns if (m := re.search(p, text_lower))]
    adv_matches = [m.group(0) for p in adverse_patterns if (m := re.search(p, text_lower))]
    neu_matches = [m.group(0) for p in neutral_patterns if (m := re.search(p, text_lower))]

    if mit_matches and adv_matches:
        return {
            "event_polarity": "uncertain",
            "supporting_text": f"Mixed cues: mitigating ({mit_matches[0]}) and adverse ({adv_matches[0]})",
            "polarity_confidence": 0.45,
            "polarity_confidence_label": "CounterVerse Model Estimate",
            "needs_human_review": True,
            "polarity_reason": "Both mitigating and adverse action cues appear in text.",
        }
    if mit_matches:
        return {
            "event_polarity": "mitigating",
            "supporting_text": mit_matches[0],
            "polarity_confidence": 0.78,
            "polarity_confidence_label": "CounterVerse Model Estimate",
            "needs_human_review": False,
            "polarity_reason": "Matched mitigating/capacity-expansion or restriction-suspension cue.",
        }
    if neu_matches and not adv_matches:
        return {
            "event_polarity": "neutral",
            "supporting_text": neu_matches[0],
            "polarity_confidence": 0.75,
            "polarity_confidence_label": "CounterVerse Model Estimate",
            "needs_human_review": False,
            "polarity_reason": "Matched informational/market-overview pattern without active disruption.",
        }
    if adv_matches:
        return {
            "event_polarity": "adverse",
            "supporting_text": adv_matches[0],
            "polarity_confidence": 0.80,
            "polarity_confidence_label": "CounterVerse Model Estimate",
            "needs_human_review": False,
            "polarity_reason": "Matched active disruption/restriction/shutdown cue.",
        }
    return {
        "event_polarity": "uncertain",
        "supporting_text": None,
        "polarity_confidence": 0.40,
        "polarity_confidence_label": "CounterVerse Model Estimate",
        "needs_human_review": True,
        "polarity_reason": "No clear adverse, mitigating, or neutral action pattern matched; requires human review.",
    }


def validate_url_and_source(
    raw_url: Optional[str],
    publisher: Optional[str],
    publisher_url: Optional[str] = None,
    resolve_redirects: bool = False,
) -> Dict[str, Any]:
    """
    Validate provider URL, resolve original publisher article URL when possible,
    and separate provider_domain from publisher_domain.
    Never infers publisher_domain from news.google.com and never accepts a homepage as an article URL.
    """
    reasons: List[str] = []
    if not raw_url or not isinstance(raw_url, str):
        return {
            "source_metadata_valid": False,
            "provider_url": "",
            "provider_domain": "",
            "publisher_domain": "",
            "resolved_final_url": None,
            "original_article_url": None,
            "original_url_resolved": False,
            "reasons": ["missing_url"],
        }

    provider_url = raw_url.strip()
    try:
        parsed_prov = urllib.parse.urlsplit(provider_url)
    except Exception:
        return {
            "source_metadata_valid": False,
            "provider_url": provider_url,
            "provider_domain": "",
            "publisher_domain": "",
            "resolved_final_url": None,
            "original_article_url": None,
            "original_url_resolved": False,
            "reasons": ["malformed_url"],
        }

    if parsed_prov.scheme.lower() not in ("http", "https") or not parsed_prov.netloc:
        return {
            "source_metadata_valid": False,
            "provider_url": provider_url,
            "provider_domain": "",
            "publisher_domain": "",
            "resolved_final_url": None,
            "original_article_url": None,
            "original_url_resolved": False,
            "reasons": ["invalid_url_scheme_or_host"],
        }

    provider_domain = _extract_registrable_domain(parsed_prov.netloc)
    if not provider_domain or "." not in provider_domain or provider_domain in PLACEHOLDER_DOMAINS:
        return {
            "source_metadata_valid": False,
            "provider_url": provider_url,
            "provider_domain": provider_domain,
            "publisher_domain": "",
            "resolved_final_url": None,
            "original_article_url": None,
            "original_url_resolved": False,
            "reasons": ["placeholder_or_invalid_domain"],
        }

    pub_clean = (publisher or "").strip()
    if not pub_clean or pub_clean.lower() in {"unknown", "global news wire", "gdelt live wire", "n/a"}:
        reasons.append("missing_or_generic_publisher")

    # Determine publisher_domain from <source url="..."> metadata (never from news.google.com)
    publisher_domain = ""
    if publisher_url:
        try:
            pub_parsed = urllib.parse.urlsplit(publisher_url.strip())
            cand_dom = _extract_registrable_domain(pub_parsed.netloc)
            if cand_dom and "news.google.com" not in cand_dom and cand_dom not in PLACEHOLDER_DOMAINS:
                publisher_domain = cand_dom
        except Exception:
            pass

    is_google_redirect = "news.google.com" in provider_domain
    resolved_final_url: Optional[str] = None
    original_article_url: Optional[str] = None
    original_url_resolved = False

    if is_google_redirect:
        if resolve_redirects:
            resolved_final_url = resolve_google_news_redirect(provider_url)
        if resolved_final_url:
            res_parsed = urllib.parse.urlsplit(resolved_final_url)
            res_dom = _extract_registrable_domain(res_parsed.netloc)
            res_path = (res_parsed.path or "").strip().lower()
            if (
                res_dom
                and "news.google.com" not in res_dom
                and res_dom not in PLACEHOLDER_DOMAINS
                and not (res_path in GENERIC_HOMEPAGE_PATHS and not res_parsed.query)
            ):
                original_article_url = resolved_final_url
                original_url_resolved = True
                if not publisher_domain:
                    publisher_domain = res_dom
                elif publisher_domain not in res_dom and res_dom not in publisher_domain:
                    reasons.append("publisher_domain_mismatch")
        else:
            reasons.append("original_article_url_unresolved")
    else:
        prov_path = (parsed_prov.path or "").strip().lower()
        if prov_path in GENERIC_HOMEPAGE_PATHS and not parsed_prov.query:
            reasons.append("generic_homepage_or_search_url")
        else:
            resolved_final_url = provider_url
            original_article_url = provider_url
            original_url_resolved = True
            if not publisher_domain:
                publisher_domain = provider_domain

    # Blocking metadata/rejection reasons vs non-blocking warnings
    blocking_reasons = [
        r for r in reasons if r != "original_article_url_unresolved"
    ]
    non_blocking_warnings = [
        r for r in reasons if r == "original_article_url_unresolved"
    ]
    return {
        "source_metadata_valid": len(blocking_reasons) == 0,
        "provider_url": provider_url,
        "provider_domain": provider_domain,
        "publisher_domain": publisher_domain,
        "resolved_final_url": resolved_final_url,
        "original_article_url": original_article_url,
        "original_url_resolved": original_url_resolved,
        "reasons": reasons,
        "blocking_reasons": blocking_reasons,
        "non_blocking_warnings": non_blocking_warnings,
    }


def classify_event_occurrence(title: str, snippet: str = "") -> Dict[str, Any]:
    """
    Classify whether an event is already observed vs potential/speculative/forecast/historical.
    Prevents speculative headlines (e.g. 'How the Iran war could disrupt helium supply')
    from being treated as confirmed observed disruptions.
    """
    text = f"{title} {snippet}".strip()
    text_lower = text.lower()

    potential_patterns = [
        r"\bcould\s+\w+",
        r"\bmay\s+\w+",
        r"\bmight\s+\w+",
        r"\bwould\s+\w+",
        r"\bhow\b[^.]{0,50}\bcould\b",
        r"\brisk\s+of\b",
        r"\bthreatens?\s+to\b",
        r"\bfears?\s+of\b",
        r"\bwarns?\s+of\b",
        r"\bpotential\s+(?:disruption|shortage|impact|crisis)\b",
    ]
    forecast_patterns = [
        r"\bforecast(?:s|ed)?\b",
        r"\bprojected?\b",
        r"\bexpected\s+to\b",
        r"\boutlook\b",
        r"\bestimates?\b",
    ]
    historical_patterns = [
        r"\bin\s+202[0-4]\b",
        r"\bpreviously\b",
        r"\blast\s+year\b",
        r"\bhistorical\b",
    ]
    observed_patterns = [
        r"\brestricts?\b",
        r"\bbans?\b|\bbanned\b",
        r"\bimposes?\b|\bimposed\b",
        r"\bhalts?\b|\bhalted\b|\bhalting\b",
        r"\bsuspends?\b|\bsuspended\b",
        r"\bshuts?\s*down\b|\bshut\s*down\b",
        r"\bextends?\s+suspension\b",
        r"\bannounces?\s+new\b",
        r"\bclosed\b|\bclosure\b",
        r"\bdelayed\b|\bdelays\b",
        r"\breports?\s+(?:production\s+)?disruption\b",
    ]

    for p in potential_patterns:
        if m := re.search(p, text_lower):
            return {
                "occurrence_type": "potential",
                "supporting_text": m.group(0),
                "occurrence_confidence": 0.78,
                "occurrence_confidence_label": "CounterVerse Model Estimate",
                "needs_human_review": True,
            }
    for p in forecast_patterns:
        if m := re.search(p, text_lower):
            return {
                "occurrence_type": "forecast",
                "supporting_text": m.group(0),
                "occurrence_confidence": 0.75,
                "occurrence_confidence_label": "CounterVerse Model Estimate",
                "needs_human_review": True,
            }
    for p in historical_patterns:
        if m := re.search(p, text_lower):
            return {
                "occurrence_type": "historical",
                "supporting_text": m.group(0),
                "occurrence_confidence": 0.75,
                "occurrence_confidence_label": "CounterVerse Model Estimate",
                "needs_human_review": False,
            }
    for p in observed_patterns:
        if m := re.search(p, text_lower):
            return {
                "occurrence_type": "observed",
                "supporting_text": m.group(0),
                "occurrence_confidence": 0.80,
                "occurrence_confidence_label": "CounterVerse Model Estimate",
                "needs_human_review": False,
            }

    return {
        "occurrence_type": "unknown",
        "supporting_text": None,
        "occurrence_confidence": 0.40,
        "occurrence_confidence_label": "CounterVerse Model Estimate",
        "needs_human_review": True,
    }


def classify_geographic_relevance(title: str, snippet: str = "") -> Dict[str, Any]:
    """
    Separate stated `event_geography` from `counterverse_scope_relevance`:
      - event_geography: India | United States | China | Taiwan | South Korea | Japan | Europe | Middle East | Global | Unknown
      - counterverse_scope_relevance: India direct | India indirect | Outside scope | Unknown
    Does NOT infer India exposure merely because 'semiconductor', 'gallium', 'germanium', or 'China' appears.
    Two publishers reporting equivalent factual content produce identical geographic classifications.
    """
    text = f"{title} {snippet}".strip()
    text_lower = text.lower()

    # 1. Explicit India direct impact
    india_markers = [
        "india", "indian", "maruti", "tata motors", "mahindra",
        "hyundai india", "pune", "chennai", "gurugram", "nhava sheva", "mumbai",
    ]
    for im in india_markers:
        if m := re.search(r"\b" + re.escape(im) + r"\b", text_lower):
            return {
                "event_geography": "India",
                "counterverse_scope_relevance": "India direct",
                "geographic_relevance": "India direct",
                "geographic_supporting_text": m.group(0),
                "geographic_reason": "Article explicitly references India or Indian automotive OEMs/hubs.",
                "geographic_confidence": 0.90,
            }

    # 2. US-specific bilateral or domestic scope (never assumed to directly affect/relieve India)
    us_specific_markers = [r"\bus-bound\b", r"\bu\.s\.-bound\b", r"\bdomestic\s+us\b", r"\bu\.s\.\s+(?:market|chips|exports?)\b"]
    for um in us_specific_markers:
        if m := re.search(um, text_lower):
            return {
                "event_geography": "United States",
                "counterverse_scope_relevance": "Outside scope",
                "geographic_relevance": "Other market",
                "geographic_supporting_text": m.group(0),
                "geographic_reason": "Stated affected market is US-specific; no documented India supply-chain linkage stated.",
                "geographic_confidence": 0.82,
            }

    # 3. Identify stated event_geography deterministically
    geo_map = [
        ("China", ["china", "chinese", "shanghai", "beijing"]),
        ("Taiwan", ["taiwan", "taiwanese", "hsinchu", "tsmc"]),
        ("South Korea", ["south korea", "korean", "busan", "seoul", "samsung"]),
        ("Japan", ["japan", "japanese", "kyushu", "tokyo", "renesas"]),
        ("Red Sea / Suez", ["red sea", "suez"]),
        ("United States", ["united states", "u.s.", "us ", "america"]),
        ("Europe", ["europe", "european", "eu", "germany", "german"]),
        ("Middle East", ["iran", "middle east", "israel", "gulf"]),
        ("Global", ["global", "worldwide"]),
    ]
    stated_geo = "Unknown"
    geo_span = None
    for geo_name, kws in geo_map:
        for kw in kws:
            if m := re.search(r"\b" + re.escape(kw.strip()) + r"\b", text_lower):
                stated_geo = geo_name
                geo_span = m.group(0)
                break
        if stated_geo != "Unknown":
            break

    # 4. Classify India scope relevance ONLY when a documented supply-chain action/corridor dependency exists
    india_corridor_origins = {"China", "Taiwan", "South Korea", "Japan", "Red Sea / Suez", "Global"}
    has_supply_action = any(
        re.search(p, text_lower)
        for p in [
            r"\brestrict", r"\bexports?\b", r"\bbans?\b", r"\bhalt", r"\bshortage",
            r"\bdisrupt", r"\bshutdown\b", r"\bclosure\b", r"\bdelay", r"\bwafer",
            r"\becu\b", r"\bmcu\b", r"\bmicrocontroller", r"\bcapacity\s+crunch", r"\bpackaging\b",
        ]
    )

    if stated_geo in india_corridor_origins and has_supply_action:
        return {
            "event_geography": stated_geo,
            "counterverse_scope_relevance": "India indirect",
            "geographic_relevance": "India indirect / global exposure",
            "geographic_supporting_text": geo_span,
            "geographic_reason": f"Upstream supply-chain event in {stated_geo} (India import-corridor node).",
            "geographic_confidence": 0.72,
        }

    if stated_geo != "Unknown":
        return {
            "event_geography": stated_geo,
            "counterverse_scope_relevance": "Outside scope",
            "geographic_relevance": "Other market",
            "geographic_supporting_text": geo_span,
            "geographic_reason": f"Stated geography is {stated_geo} without a documented India supply-chain impact.",
            "geographic_confidence": 0.70,
        }

    return {
        "event_geography": "Unknown",
        "counterverse_scope_relevance": "Unknown",
        "geographic_relevance": "Unknown",
        "geographic_supporting_text": None,
        "geographic_reason": "No clear geographic market or corridor cue in article text.",
        "geographic_confidence": 0.30,
    }


def normalize_and_validate_article(
    raw: Dict[str, Any],
    provider: str,
    now_utc: Optional[datetime] = None,
    resolve_redirects: bool = False,
) -> Dict[str, Any]:
    """
    Normalize a raw provider record into the strict verified article contract.
    Never invents publisher names, URLs, or publication dates.
    """
    now = now_utc or datetime.now(timezone.utc)
    retrieved_iso = now.strftime("%Y-%m-%dT%H:%M:%SZ")

    title = str(raw.get("title") or "").strip()
    snippet = str(raw.get("article_snippet") or raw.get("description") or "").strip()
    publisher = str(raw.get("publisher") or raw.get("source") or "").strip()
    publisher_url = raw.get("publisher_url")
    raw_url = str(raw.get("original_url") or raw.get("url") or "").strip()
    language = str(raw.get("language") or raw.get("lang") or "en").strip() or "en"
    is_synthetic = bool(raw.get("is_synthetic", False) or raw.get("is_illustrative", False))

    reasons: List[str] = []
    if not title:
        reasons.append("missing_title")
    if is_synthetic:
        reasons.append("synthetic_record_excluded_from_live_feed")

    # Date validation: GDELT `seendate` is first_seen_at, NEVER published_at
    raw_pub_at = raw.get("published_at")
    raw_seen_at = raw.get("first_seen_at") or raw.get("seendate")
    first_seen_dt = parse_utc_datetime(raw_seen_at) if raw_seen_at else None
    first_seen_iso = first_seen_dt.strftime("%Y-%m-%dT%H:%M:%SZ") if first_seen_dt else None

    date_verified, pub_dt, date_reasons = validate_publication_date(raw_pub_at, now_utc=now)
    reasons.extend(date_reasons)
    published_iso = pub_dt.strftime("%Y-%m-%dT%H:%M:%SZ") if pub_dt else None

    # URL & source validation (strictly separating provider vs publisher domains)
    url_info = validate_url_and_source(
        raw_url=raw_url,
        publisher=publisher,
        publisher_url=publisher_url,
        resolve_redirects=resolve_redirects,
    )
    source_verified = url_info["source_metadata_valid"]
    provider_url = url_info["provider_url"]
    provider_domain = url_info["provider_domain"]
    publisher_domain = url_info["publisher_domain"]
    resolved_final_url = url_info["resolved_final_url"]
    original_article_url = url_info["original_article_url"]
    original_url_resolved = url_info["original_url_resolved"]
    reasons.extend(url_info["reasons"])

    blocking_rejection_reasons: List[str] = []
    if not title:
        blocking_rejection_reasons.append("missing_title")
    if is_synthetic:
        blocking_rejection_reasons.append("synthetic_record_excluded_from_live_feed")
    blocking_rejection_reasons.extend(date_reasons)
    blocking_rejection_reasons.extend(url_info.get("blocking_reasons", url_info.get("reasons", [])))

    non_blocking_validation_warnings: List[str] = list(url_info.get("non_blocking_warnings", []))

    polarity_info = classify_event_polarity(title, snippet)
    occurrence_info = classify_event_occurrence(title, snippet)
    geo_info = classify_geographic_relevance(title, snippet)

    # Ambiguous / potential events should not be treated as confirmed observed adverse disruptions
    if occurrence_info["occurrence_type"] in ("potential", "forecast") and polarity_info["event_polarity"] == "adverse":
        polarity_info["needs_human_review"] = True

    if is_synthetic or not title or not date_verified or not source_verified:
        verification_status = "unverified"
        source_metadata_validated = False
    else:
        verification_status = "verified_live"
        source_metadata_validated = True

    display_url = original_article_url or provider_url
    display_domain = publisher_domain or provider_domain
    canon_url = canonicalize_url(display_url) or display_url
    id_seed = f"{canon_url}|{title.lower()}"
    article_id = hashlib.sha256(id_seed.encode("utf-8")).hexdigest()[:16]

    pub_display = pub_dt.strftime("%d %b %Y %H:%M UTC") if pub_dt else "Unverified Date"
    freshness_info = classify_news_freshness(raw_pub_at, now_utc=now)

    return {
        "article_id": article_id,
        "id": article_id,
        "title": title,
        "publisher": publisher or "Unknown Publisher",
        "source": publisher or "Unknown Publisher",
        "publisher_domain": publisher_domain,
        "provider_domain": provider_domain,
        "source_domain": display_domain,
        "domain": display_domain,
        "provider_url": provider_url,
        "original_article_url": original_article_url,
        "resolved_final_url": resolved_final_url,
        "original_url_resolved": original_url_resolved,
        "original_url": display_url,
        "url": display_url,
        "canonical_url": canon_url,
        "published_at": published_iso,
        "pub_date": pub_display,
        "pubDate": pub_display,
        "freshness_classification": freshness_info["freshness_classification"],
        "news_age_days": freshness_info["news_age_days"],
        "is_historical_signal": freshness_info["is_historical_signal"],
        "freshness_threshold_days": freshness_info["freshness_threshold_days"],
        "first_seen_at": first_seen_iso,
        "seendate": first_seen_iso or "",
        "retrieved_at": retrieved_iso,
        "provider": provider,
        "scraper_engine": provider,
        "language": language,
        "article_snippet": snippet,
        "description": snippet,
        "date_verified": date_verified,
        "source_verified": source_verified,
        "source_metadata_validated": source_metadata_validated,
        "claim_grounded": None,
        "independently_corroborated": False,
        "verification_scope": (
            "original_url_and_metadata_validated_not_fact_checked"
            if (source_metadata_validated and original_url_resolved)
            else "provider_metadata_only_original_url_unresolved"
        ),
        "verification_status": verification_status,
        "blocking_rejection_reasons": sorted(set(blocking_rejection_reasons)),
        "non_blocking_validation_warnings": sorted(set(non_blocking_validation_warnings)),
        "verification_reasons": sorted(set(reasons)),
        "event_polarity": polarity_info["event_polarity"],
        "polarity_supporting_text": polarity_info["supporting_text"],
        "polarity_confidence": polarity_info["polarity_confidence"],
        "polarity_confidence_label": polarity_info["polarity_confidence_label"],
        "polarity_needs_human_review": polarity_info["needs_human_review"],
        "polarity_reason": polarity_info["polarity_reason"],
        "occurrence_type": occurrence_info["occurrence_type"],
        "occurrence_supporting_text": occurrence_info["supporting_text"],
        "occurrence_confidence": occurrence_info["occurrence_confidence"],
        "occurrence_confidence_label": occurrence_info["occurrence_confidence_label"],
        "occurrence_needs_human_review": occurrence_info["needs_human_review"],
        "event_geography": geo_info["event_geography"],
        "counterverse_scope_relevance": geo_info["counterverse_scope_relevance"],
        "geographic_relevance": geo_info["geographic_relevance"],
        "geographic_supporting_text": geo_info["geographic_supporting_text"],
        "geographic_reason": geo_info["geographic_reason"],
        "geographic_confidence": geo_info["geographic_confidence"],
        "is_synthetic": is_synthetic,
        "is_illustrative": is_synthetic,
        "provenance_type": (
            "live_rss_feed"
            if provider == "Google News RSS" and verification_status == "verified_live"
            else ("live_gdelt_feed" if provider == "GDELT" and verification_status == "verified_live" else "unverified")
        ),
    }


def _normalized_title_key(title: str) -> str:
    return re.sub(r"[^a-z0-9]", "", title.lower())


def deduplicate_and_rank_articles(
    articles: List[Dict[str, Any]],
    now_utc: Optional[datetime] = None,
) -> Tuple[List[Dict[str, Any]], int]:
    """
    Deduplicate articles across providers using canonical URL OR
    (normalized_title, source_domain, published_day).
    Prioritizes:
      1. Recent publication date (<= 30 days preferred)
      2. Direct publisher URL (not news.google.com redirect)
      3. Automotive/semiconductor CounterVerse relevance score
      4. Metadata completeness
    Returns (deduplicated_sorted_articles, deduplicated_removed_count).
    """
    now = now_utc or datetime.now(timezone.utc)
    seen_urls: Dict[str, Dict[str, Any]] = {}
    seen_keys: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
    unique: List[Dict[str, Any]] = []
    removed = 0

    def _completeness(art: Dict[str, Any]) -> Tuple[int, int, float, int]:
        is_direct_url = 1 if "news.google.com" not in (art.get("original_url") or "") else 0
        pub_dt = parse_utc_datetime(art.get("published_at"))
        is_recent_30 = 1 if (pub_dt and (now - pub_dt).days <= PREFERRED_RECENT_DAYS) else 0
        pub_ts = pub_dt.timestamp() if pub_dt else 0.0
        rel = int(art.get("counterverse_relevance_score") or art.get("disruptionScore") or 0)
        return (is_recent_30, is_direct_url, pub_ts, rel)

    for art in articles:
        canon = art.get("canonical_url") or canonicalize_url(art.get("original_url", ""))
        norm_title = _normalized_title_key(art.get("title", ""))
        domain = (art.get("source_domain") or "").lower()
        pub_day = (art.get("published_at") or "")[:10]
        composite_key = (norm_title, domain, pub_day)

        existing = seen_urls.get(canon) if canon else None
        if existing is None and norm_title:
            existing = seen_keys.get(composite_key)

        if existing is not None:
            removed += 1
            # Keep the higher-quality / more direct record
            if _completeness(art) > _completeness(existing):
                idx = unique.index(existing)
                unique[idx] = art
                if canon:
                    seen_urls[canon] = art
                if norm_title:
                    seen_keys[composite_key] = art
            continue

        unique.append(art)
        if canon:
            seen_urls[canon] = art
        if norm_title:
            seen_keys[composite_key] = art

    unique.sort(key=_completeness, reverse=True)
    return unique, removed
