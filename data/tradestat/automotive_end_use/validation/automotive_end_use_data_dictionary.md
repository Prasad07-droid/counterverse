# Automotive End-Use Intelligence — Data Dictionary

## Scope & Protection
Separate intelligence layer connecting TRADESTAT (HS 8542, 8541, 8112) with MoSPI SUT (2022-23, 2023-24), EY-IESA Semicon India 2.0, ICRA June 2026 Compendium, PIB/SIAM production, ACMA FY25 review, and the preserved SIAM 2021 backtest. Does not alter PCaR, Dependency Ratios, Monte Carlo, or grounding graph.

## Standardized Feed Schema (`processed/automotive_end_use_feed.csv`)
- `financial_year`: Indian Financial Year (`2021-22` to `2025-26`).
- `hs_code`: `8542`, `8541`, or `8112`.
- `india_total_imports_inr_cr`: Official TRADESTAT India total imports (INR Crore).
- `china_imports_inr_cr`: Official TRADESTAT China-origin imports (INR Crore).
- `china_import_share_pct`: China share of India imports (%).
- `sut_product_category`: Nearest MoSPI SUT product category (broad proxy; not 1:1 HS mapping).
- `automotive_industry_category`: Closest MoSPI SUT industry (`Manufacture of Transport`).
- `automotive_end_use_share_pct`: Null (`N/A — Evidence unavailable`) because China-origin automotive share is not established.
- `automotive_end_use_value_inr_cr`: Null (`N/A — Evidence unavailable`).
- `semiconductor_benchmark_pct`: Separate EY-IESA 2025 Indian automotive market share (`16.0%`) for HS 8542/8541 context only.
- `evidence_status` / `confidence_level`: Traceable evidence classification.
