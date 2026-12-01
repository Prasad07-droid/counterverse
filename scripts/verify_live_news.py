# -*- coding: utf-8 -*-
"""
Repeatable Live News Ingestion & Source Verification Diagnostic Script.

Fetches Google News RSS and GDELT 2.0, validates dates (<= 365 days) and
source metadata, prints provider diagnostics, accepted URLs & publication dates,
and rejection reasons. Never generates demonstration articles.
"""

import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.news_scraper import scrape_live_supply_chain_news  # noqa: E402


def main() -> int:
    res = scrape_live_supply_chain_news(max_total=10, resolve_redirects=True)
    print("=== PROVIDER DIAGNOSTICS ===")
    print(json.dumps(res.get("provider_diagnostics", {}), indent=2))
    print("\n=== AGGREGATE STATS ===")
    print(json.dumps(res.get("stats", {}), indent=2))
    print(f"\nFeed Mode: {res.get('feed_mode')} | Success: {res.get('success')}")
    print(f"Message: {res.get('message')}")

    articles = res.get("articles", [])
    print(f"\n=== ACCEPTED ARTICLES ({len(articles)}) ===")
    for idx, a in enumerate(articles, start=1):
        print(
            f"[{idx}] {a.get('title')}\n"
            f"    Publisher: {a.get('publisher')} (publisher_domain={a.get('publisher_domain') or 'unknown'}) | "
            f"Provider: {a.get('provider')} ({a.get('provider_domain')})\n"
            f"    Published: {a.get('published_at')} | Polarity: {a.get('event_polarity')} ({a.get('polarity_confidence')}) "
            f"| Occurrence: {a.get('occurrence_type')} | Geography: {a.get('geographic_relevance')}\n"
            f"    Metadata Validated: {a.get('source_metadata_validated')} | Original URL Resolved: {a.get('original_url_resolved')} "
            f"| Warnings: {a.get('non_blocking_validation_warnings')}\n"
            f"    Original URL: {a.get('original_article_url') or 'UNRESOLVED'} | Provider URL: {a.get('provider_url')}"
        )

    rejected = res.get("rejected_articles", [])
    if rejected:
        print(f"\n=== SAMPLE REJECTED ARTICLES ({len(rejected)}) ===")
        for idx, r in enumerate(rejected, start=1):
            print(
                f"[{idx}] {r.get('title')} | Provider: {r.get('provider')} "
                f"| Reasons: {r.get('verification_reasons')}"
            )

    return 0 if res.get("success") else 1


if __name__ == "__main__":
    raise SystemExit(main())
