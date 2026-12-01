# -*- coding: utf-8 -*-
"""
Comprehensive tests for Real-World News Ingestion & Source Verification Engine:
- 365-day rolling publication date window
- Future-dated and missing-date rejection
- GDELT seendate vs published_at separation
- Malformed / homepage / synthetic URL rejection
- Cross-provider deduplication vs distinct article preservation
- RSS and GDELT timeout handling & empty honest state when both fail
- Verified-only in-window SQLite cache fallback
- Module B claim grounding (no invented numerical facts)
"""

from datetime import datetime, timedelta, timezone
from unittest.mock import patch
import pytest

from src.news_verification import (
    deduplicate_and_rank_articles,
    normalize_and_validate_article,
    validate_publication_date,
)
from src.news_scraper import (
    auto_extract_top_disruption_headline,
    scrape_live_supply_chain_news,
)
from src.data_sources import (
    cache_headlines,
    fetch_headlines_resilient,
    load_cached_headlines,
)
from src.module_b_slm import extract_signal_fast


def _rfc_date(days_ago: int) -> str:
    dt = datetime.now(timezone.utc) - timedelta(days=days_ago)
    return dt.strftime("%a, %d %b %Y %H:%M:%S GMT")


def test_accepts_article_within_365_days():
    now = datetime.now(timezone.utc)
    pub = (now - timedelta(days=20)).strftime("%Y-%m-%dT%H:%M:%SZ")
    art = normalize_and_validate_article(
        {
            "title": "Semiconductor fab faces wafer delay",
            "publisher": "Nikkei Asia",
            "original_url": "https://asia.nikkei.com/Business/Tech/Semiconductors/wafer-delay-2026",
            "published_at": pub,
        },
        provider="Google News RSS",
        now_utc=now,
    )
    assert art["date_verified"] is True
    assert art["source_verified"] is True
    assert art["verification_status"] == "verified_live"
    assert art["publisher"] == "Nikkei Asia"
    assert art["original_url"].startswith("https://asia.nikkei.com/")


def test_rejects_article_older_than_365_days():
    now = datetime.now(timezone.utc)
    old_pub = (now - timedelta(days=366)).strftime("%Y-%m-%dT%H:%M:%SZ")
    art = normalize_and_validate_article(
        {
            "title": "Old chip shortage report",
            "publisher": "Reuters",
            "original_url": "https://www.reuters.com/technology/old-chip-report-2024/",
            "published_at": old_pub,
        },
        provider="Google News RSS",
        now_utc=now,
    )
    assert art["date_verified"] is False
    assert art["verification_status"] == "unverified"
    assert "older_than_365_days" in art["verification_reasons"]


def test_rejects_future_dated_article():
    now = datetime.now(timezone.utc)
    future_pub = (now + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    ok, _, reasons = validate_publication_date(future_pub, now_utc=now)
    assert ok is False
    assert "future_publication_date" in reasons


def test_rejects_missing_publication_date_and_does_not_substitute_gdelt_seendate():
    now = datetime.now(timezone.utc)
    art = normalize_and_validate_article(
        {
            "title": "Automotive chip makers monitor supply",
            "publisher": "reuters.com",
            "original_url": "https://www.reuters.com/business/autos-transportation/chip-supply-2026/",
            "published_at": None,
            "first_seen_at": now.strftime("%Y%m%dT%H%M%SZ"),
        },
        provider="GDELT",
        now_utc=now,
    )
    assert art["published_at"] is None
    assert art["first_seen_at"] is not None
    assert art["date_verified"] is False
    assert art["verification_status"] == "unverified"


def test_rejects_malformed_homepage_and_synthetic_records():
    now = datetime.now(timezone.utc)
    pub = (now - timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ")

    bad_url = normalize_and_validate_article(
        {"title": "T", "publisher": "Reuters", "original_url": "not-a-url", "published_at": pub},
        provider="Google News RSS",
        now_utc=now,
    )
    homepage = normalize_and_validate_article(
        {"title": "T", "publisher": "Reuters", "original_url": "https://www.reuters.com", "published_at": pub},
        provider="Google News RSS",
        now_utc=now,
    )
    synthetic = normalize_and_validate_article(
        {
            "title": "Synthetic headline",
            "publisher": "Reuters",
            "original_url": "https://www.reuters.com/article/123",
            "published_at": pub,
            "is_synthetic": True,
        },
        provider="Google News RSS",
        now_utc=now,
    )
    assert bad_url["verification_status"] == "unverified"
    assert homepage["verification_status"] == "unverified"
    assert synthetic["verification_status"] == "unverified"


def test_deduplicates_same_article_across_providers_and_keeps_distinct():
    now = datetime.now(timezone.utc)
    pub = (now - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    a1 = normalize_and_validate_article(
        {
            "title": "China restricts gallium exports",
            "publisher": "Reuters",
            "original_url": "https://www.reuters.com/markets/gallium-2026/?utm_source=gn",
            "published_at": pub,
        },
        provider="Google News RSS",
        now_utc=now,
    )
    a2 = normalize_and_validate_article(
        {
            "title": "China restricts gallium exports",
            "publisher": "reuters.com",
            "original_url": "https://www.reuters.com/markets/gallium-2026/",
            "published_at": pub,
        },
        provider="GDELT",
        now_utc=now,
    )
    a3 = normalize_and_validate_article(
        {
            "title": "Taiwan wafer plant power outage",
            "publisher": "Nikkei Asia",
            "original_url": "https://asia.nikkei.com/Business/Tech/taiwan-wafer-outage",
            "published_at": pub,
        },
        provider="Google News RSS",
        now_utc=now,
    )
    deduped, removed = deduplicate_and_rank_articles([a1, a2, a3], now_utc=now)
    assert removed == 1
    assert len(deduped) == 2


def test_scraper_returns_empty_honest_feed_when_both_providers_fail(monkeypatch, tmp_path):
    monkeypatch.setattr("src.data_sources._CACHE_DB_PATH", tmp_path / "empty_cache.db")
    with patch("src.news_scraper.scrape_google_news_rss", return_value=[]):
        with patch("src.news_scraper.scrape_gdelt_live", return_value=[]):
            res = scrape_live_supply_chain_news(max_total=6, resolve_redirects=False)
            top_hl = auto_extract_top_disruption_headline()

    assert res["success"] is False
    assert res["feed_mode"] == "unavailable"
    assert res["articles"] == []
    assert "No verified live news articles" in res["message"]
    assert top_hl == ""


def test_resilient_fetcher_never_returns_static_synthetic_when_all_fail(monkeypatch, tmp_path):
    monkeypatch.setattr("src.data_sources._CACHE_DB_PATH", tmp_path / "empty_resilient.db")
    with patch("src.data_sources.fetch_live_gdelt_headlines", return_value={"success": False, "articles": []}):
        with patch("src.data_sources.fetch_rss_headlines", return_value={"success": False, "articles": []}):
            res = fetch_headlines_resilient(max_records=5)

    assert res["success"] is False
    assert res["fallback_tier"] == "UNAVAILABLE"
    assert res["articles"] == []


def test_verified_cache_only_returns_in_window_non_synthetic(monkeypatch, tmp_path):
    monkeypatch.setattr("src.data_sources._CACHE_DB_PATH", tmp_path / "verified_cache.db")
    now = datetime.now(timezone.utc)
    recent_pub = (now - timedelta(days=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    old_pub = (now - timedelta(days=400)).strftime("%Y-%m-%dT%H:%M:%SZ")

    cache_headlines([
        {
            "title": "Recent verified chip article",
            "original_url": "https://www.reuters.com/tech/recent-chip-2026/",
            "publisher": "Reuters",
            "source_domain": "reuters.com",
            "published_at": recent_pub,
            "date_verified": True,
            "source_verified": True,
            "verification_status": "verified_live",
            "is_synthetic": False,
        },
        {
            "title": "Expired 400 day article",
            "original_url": "https://www.reuters.com/tech/old-chip-2025/",
            "publisher": "Reuters",
            "source_domain": "reuters.com",
            "published_at": old_pub,
            "date_verified": True,
            "source_verified": True,
            "verification_status": "verified_live",
            "is_synthetic": False,
        },
        {
            "title": "Synthetic item must not cache",
            "original_url": "https://www.reuters.com/tech/synth/",
            "publisher": "Reuters",
            "published_at": recent_pub,
            "date_verified": True,
            "source_verified": True,
            "is_synthetic": True,
        },
    ])

    loaded = load_cached_headlines(max_records=10, verified_only=True)
    assert len(loaded) == 1
    assert loaded[0]["title"] == "Recent verified chip article"
    assert loaded[0]["verification_status"] == "cached_verified"


def test_module_b_claim_grounding_does_not_invent_numbers_or_locations():
    sig = extract_signal_fast(
        "Semiconductor supplier reports production disruption",
        article_context={
            "title": "Semiconductor supplier reports production disruption",
            "article_snippet": "",
            "publisher": "Nikkei Asia",
            "published_at": _rfc_date(1),
            "original_url": "https://asia.nikkei.com/Business/Tech/semi-disruption",
        },
    )
    cg = sig["claim_grounding"]
    assert cg["extraction_scope"] == "headline_only"
    assert cg["observed_numbers"] == []
    assert cg["observed_numeric_supply_reduction_pct"] is None
    assert cg["observed_locations"] == []
    assert cg["location_verified"] is False
    assert cg["rubric_parameters_are_model_assumptions"] is True
    assert cg["independently_corroborated"] is False
    assert any(c["grounding_status"] == "model_assumption" for c in cg["claims"])


def test_module_b_rejects_numeric_context_mismatch_increase_vs_disruption():
    sig = extract_signal_fast(
        "Automaker reports chip disruption while regional wafer production increased by 42%",
        article_context={
            "title": "Automaker reports chip disruption while regional wafer production increased by 42%",
            "article_snippet": "",
            "publisher": "Reuters",
            "published_at": _rfc_date(1),
            "original_url": "https://www.reuters.com/tech/wafer-42-increase",
        },
    )
    cg = sig["claim_grounding"]
    assert cg["observed_numeric_supply_reduction_pct"] is None
    assert cg["claim_grounding_verified"] is False
    mismatch = [c for c in cg["claims"] if c["field"] == "numeric_metric" and c["grounding_status"] == "unsupported"]
    assert len(mismatch) == 1
    assert mismatch[0]["rejection_reason"] == "numeric_context_mismatch_increase_vs_disruption"


def test_source_metadata_flags_separate_from_corroboration_and_provider_diagnostics(monkeypatch, tmp_path):
    now = datetime.now(timezone.utc)
    pub = (now - timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
    art = normalize_and_validate_article(
        {
            "title": "Chip shortage affects ECU assembly",
            "publisher": "Reuters",
            "original_url": "https://www.reuters.com/business/autos/chip-ecu-2026/",
            "published_at": pub,
        },
        provider="Google News RSS",
        now_utc=now,
    )
    assert art["source_metadata_validated"] is True
    assert art["claim_grounded"] is None
    assert art["independently_corroborated"] is False
    assert art["verification_scope"] == "original_url_and_metadata_validated_not_fact_checked"

    monkeypatch.setattr("src.data_sources._CACHE_DB_PATH", tmp_path / "diag_cache.db")
    with patch("src.news_scraper.scrape_google_news_rss", return_value=[]):
        with patch("src.news_scraper.scrape_gdelt_live", return_value=[]):
            res = scrape_live_supply_chain_news(max_total=5, resolve_redirects=False)
    assert "provider_diagnostics" in res
    assert res["provider_diagnostics"]["google_news_rss"]["status"] in ("empty", "unavailable")
    assert res["provider_diagnostics"]["gdelt"]["status"] in ("empty", "unavailable")


def test_google_news_redirect_resolved_vs_unresolved():
    now = datetime.now(timezone.utc)
    pub = (now - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")

    # 1. Resolved redirect -> real publisher article URL
    with patch(
        "src.news_verification.resolve_google_news_redirect",
        return_value="https://www.reuters.com/markets/commodities/gallium-curbs-2026-11-15/",
    ):
        resolved_art = normalize_and_validate_article(
            {
                "title": "China restricts gallium exports",
                "publisher": "Reuters",
                "publisher_url": "https://www.reuters.com",
                "original_url": "https://news.google.com/rss/articles/CBMiWWh0dHBzOi8vd3d3LnJldXRlcnMuY29t",
                "published_at": pub,
            },
            provider="Google News RSS",
            now_utc=now,
            resolve_redirects=True,
        )
    assert resolved_art["publisher"] == "Reuters"
    assert resolved_art["publisher_domain"] == "reuters.com"
    assert resolved_art["provider_domain"] == "news.google.com"
    assert resolved_art["original_article_url"] == "https://www.reuters.com/markets/commodities/gallium-curbs-2026-11-15/"
    assert resolved_art["original_url_resolved"] is True
    assert resolved_art["source_metadata_validated"] is True

    # 2. Unresolved redirect -> preserves provider_url, never treats news.google.com as publisher_domain
    with patch("src.news_verification.resolve_google_news_redirect", return_value=None):
        unresolved_art = normalize_and_validate_article(
            {
                "title": "China restricts gallium exports",
                "publisher": "Reuters",
                "publisher_url": "https://www.reuters.com",
                "original_url": "https://news.google.com/rss/articles/CBMiWWh0dHBzOi8vd3d3LnJldXRlcnMuY29t",
                "published_at": pub,
            },
            provider="Google News RSS",
            now_utc=now,
            resolve_redirects=True,
        )
    assert unresolved_art["provider_url"].startswith("https://news.google.com/")
    assert unresolved_art["provider_domain"] == "news.google.com"
    assert unresolved_art["publisher_domain"] == "reuters.com"
    assert unresolved_art["original_article_url"] is None
    assert unresolved_art["original_url_resolved"] is False
    assert unresolved_art["source_metadata_validated"] is True
    assert "original_article_url_unresolved" in unresolved_art["verification_reasons"]


def test_event_polarity_classification_cases():
    from src.news_verification import classify_event_polarity

    p_adv = classify_event_polarity("China restricts gallium exports")
    assert p_adv["event_polarity"] == "adverse"
    assert p_adv["polarity_confidence_label"] == "CounterVerse Model Estimate"

    p_mit1 = classify_event_polarity("China extends suspension of US-bound gallium export restrictions")
    assert p_mit1["event_polarity"] == "mitigating"

    p_mit2 = classify_event_polarity("Semiconductor company announces new factory in Gujarat")
    assert p_mit2["event_polarity"] == "mitigating"

    p_neu = classify_event_polarity("Automotive chip market overview for 2026")
    assert p_neu["event_polarity"] == "neutral"

    p_unc = classify_event_polarity("Gallium semiconductor export control shortage")
    assert p_unc["event_polarity"] == "uncertain"
    assert p_unc["needs_human_review"] is True


def test_gdelt_retry_count_matches_attempts_made(monkeypatch, tmp_path):
    monkeypatch.setattr("src.data_sources._CACHE_DB_PATH", tmp_path / "retry_cache.db")
    mocked_gdelt = {
        "success": False,
        "articles": [],
        "attempts_made": 3,
        "message": "GDELT live API failed after 3 attempts (SSL handshake timeout).",
    }
    with patch("src.news_scraper.scrape_google_news_rss", return_value=[]):
        with patch("src.data_sources.fetch_live_gdelt_headlines", return_value=mocked_gdelt):
            res = scrape_live_supply_chain_news(max_total=5, resolve_redirects=False)

    gdelt_diag = res["provider_diagnostics"]["gdelt"]
    assert gdelt_diag["requests_attempted"] == 3
    assert gdelt_diag["successful_responses"] == 0
    assert gdelt_diag["status"] == "timeout"


def test_article_count_semantics_and_non_blocking_warnings(monkeypatch, tmp_path):
    monkeypatch.setattr("src.data_sources._CACHE_DB_PATH", tmp_path / "counts_cache.db")
    now = datetime.now(timezone.utc)
    recent_pub = (now - timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    old_pub = (now - timedelta(days=400)).strftime("%Y-%m-%dT%H:%M:%SZ")

    # 13 valid Google News RSS items (with unresolved original URL -> non-blocking warning) + 3 expired (>365d)
    mocked_rss = []
    for i in range(13):
        mocked_rss.append(
            normalize_and_validate_article(
                {
                    "title": f"Automotive semiconductor update {i}",
                    "publisher": "Reuters",
                    "publisher_url": "https://www.reuters.com",
                    "original_url": f"https://news.google.com/rss/articles/item-{i}",
                    "published_at": recent_pub,
                },
                provider="Google News RSS",
                now_utc=now,
                resolve_redirects=False,
            )
        )
    for j in range(3):
        mocked_rss.append(
            normalize_and_validate_article(
                {
                    "title": f"Old semiconductor update {j}",
                    "publisher": "Reuters",
                    "publisher_url": "https://www.reuters.com",
                    "original_url": f"https://news.google.com/rss/articles/old-{j}",
                    "published_at": old_pub,
                },
                provider="Google News RSS",
                now_utc=now,
                resolve_redirects=False,
            )
        )

    # First query returns all 16, remaining 3 queries return []
    call_idx = {"n": 0}
    def _fake_rss(q, max_items=4, resolve_redirects=True, diag_out=None):
        if diag_out is not None:
            diag_out["requests_attempted"] += 1
            diag_out["successful_responses"] += 1
        call_idx["n"] += 1
        return mocked_rss if call_idx["n"] == 1 else []

    with patch("src.news_scraper.scrape_google_news_rss", side_effect=_fake_rss):
        with patch("src.news_scraper.scrape_gdelt_live", return_value=[]):
            res = scrape_live_supply_chain_news(max_total=10, resolve_redirects=False)

    stats = res["stats"]
    assert stats["raw_article_count"] == 16
    assert stats["provider_accepted_candidate_count"] == 13
    assert stats["rejected_article_count"] == 3
    assert stats["deduplicated_article_count"] == 0
    assert stats["returned_article_count"] == 10
    assert stats["truncated_article_count"] == 3
    assert stats["rejection_reasons_summary"] == {"older_than_365_days": 3}
    assert stats["non_blocking_warnings_summary"] == {"original_article_url_unresolved": 13}
    assert mocked_rss[0]["blocking_rejection_reasons"] == []
    assert mocked_rss[0]["non_blocking_validation_warnings"] == ["original_article_url_unresolved"]


def test_event_occurrence_and_geographic_relevance():
    from src.news_verification import classify_event_occurrence, classify_geographic_relevance

    occ_pot = classify_event_occurrence("How the Iran war could disrupt helium supply")
    assert occ_pot["occurrence_type"] == "potential"
    assert occ_pot["needs_human_review"] is True

    occ_obs = classify_event_occurrence("China restricts gallium exports")
    assert occ_obs["occurrence_type"] == "observed"

    occ_fc = classify_event_occurrence("Semiconductor demand outlook and forecast for 2027")
    assert occ_fc["occurrence_type"] == "forecast"

    geo_ind = classify_geographic_relevance("Maruti Suzuki monitors ECU chip inventory in India")
    assert geo_ind["geographic_relevance"] == "India direct"

    geo_glob = classify_geographic_relevance("China restricts gallium exports")
    assert geo_glob["geographic_relevance"] == "India indirect / global exposure"

    geo_us = classify_geographic_relevance("China extends suspension of US-bound gallium export restrictions")
    assert geo_us["geographic_relevance"] == "Other market"

    geo_unk = classify_geographic_relevance("Supplier reports quarterly update")
    assert geo_unk["geographic_relevance"] == "Unknown"


def test_feed_mode_live_rss_metadata_validated_when_original_urls_unresolved(monkeypatch, tmp_path):
    monkeypatch.setattr("src.data_sources._CACHE_DB_PATH", tmp_path / "meta_mode_cache.db")
    now = datetime.now(timezone.utc)
    pub = (now - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")

    art = normalize_and_validate_article(
        {
            "title": "China restricts gallium exports",
            "publisher": "Reuters",
            "publisher_url": "https://www.reuters.com",
            "original_url": "https://news.google.com/rss/articles/item-meta-1",
            "published_at": pub,
        },
        provider="Google News RSS",
        now_utc=now,
        resolve_redirects=False,
    )
    assert art["original_url_resolved"] is False
    assert art["original_article_url"] is None
    assert art["provider_url"].startswith("https://news.google.com/")

    call_idx = {"n": 0}
    def _fake_rss(q, max_items=4, resolve_redirects=True, diag_out=None):
        if diag_out is not None:
            diag_out["requests_attempted"] += 1
            diag_out["successful_responses"] += 1
        call_idx["n"] += 1
        return [art] if call_idx["n"] == 1 else []

    with patch("src.news_scraper.scrape_google_news_rss", side_effect=_fake_rss):
        with patch("src.news_scraper.scrape_gdelt_live", return_value=[]):
            res = scrape_live_supply_chain_news(max_total=5, resolve_redirects=False)

    assert res["success"] is True
    assert res["feed_mode"] == "live_rss_metadata_validated"
    assert "unresolved" in res["message"].lower()


def test_geographic_consistency_across_publishers_and_no_over_inference():
    from src.news_verification import classify_geographic_relevance

    g_reuters = classify_geographic_relevance(
        "China extends suspension of US-bound gallium export restrictions"
    )
    g_bloomberg = classify_geographic_relevance(
        "China extends suspension of US-bound gallium export restrictions"
    )
    assert g_reuters["event_geography"] == "United States"
    assert g_reuters["counterverse_scope_relevance"] == "Outside scope"
    assert g_reuters["event_geography"] == g_bloomberg["event_geography"]
    assert g_reuters["counterverse_scope_relevance"] == g_bloomberg["counterverse_scope_relevance"]

    # Bare keyword 'semiconductor' + 'China' in market overview must NOT infer India exposure
    g_overview = classify_geographic_relevance("China semiconductor market overview 2026")
    assert g_overview["event_geography"] == "China"
    assert g_overview["counterverse_scope_relevance"] == "Outside scope"


def test_no_confirmed_adverse_score_for_mitigating_or_potential_rss_events():
    from src.news_scraper import scrape_google_news_rss

    rss_xml = f"""<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel>
      <item>
        <title>Semiconductor company announces new factory in Taiwan - Nikkei Asia</title>
        <link>https://news.google.com/rss/articles/mit-1</link>
        <pubDate>{_rfc_date(2)}</pubDate>
        <source url="https://asia.nikkei.com">Nikkei Asia</source>
      </item>
      <item>
        <title>How regional tensions could disrupt helium supply - Reuters</title>
        <link>https://news.google.com/rss/articles/pot-1</link>
        <pubDate>{_rfc_date(2)}</pubDate>
        <source url="https://www.reuters.com">Reuters</source>
      </item>
    </channel></rss>"""

    class _MockResp:
        status_code = 200
        text = rss_xml

    with patch("requests.get", return_value=_MockResp()):
        items = scrape_google_news_rss("semiconductor", max_items=4, resolve_redirects=False)

    assert len(items) == 2
    assert items[0]["event_polarity"] == "mitigating"
    assert items[0]["disruptionScore"] == 0
    assert items[1]["occurrence_type"] == "potential"
    assert items[1]["disruptionScore"] == 0
