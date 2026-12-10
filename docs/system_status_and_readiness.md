# Causal AI and Small Language Models for Supply Chain Disruption Forecasting and Procurement Cost at Risk Estimation for Indian Automotive Component Sourcing System Status & Readiness Assessment
===================================================

**Status Classification:** `PILOT CANDIDATE`  
*(Not Production-Ready · Requires Documented Human Verification Gates Prior to Autonomous Enterprise Deployment)*

---

## 1. Executive Summary

Causal AI and Small Language Models for Supply Chain Disruption Forecasting and Procurement Cost at Risk Estimation for Indian Automotive Component Sourcing has completed comprehensive architectural, quantitative, and operational upgrades across Phases 0 through 8. The system transitions from a preliminary research prototype to an enterprise **Pilot Candidate**.

The platform is suitable for **controlled pilot deployments** with active human-in-the-loop oversight (Procurement Officers and Quantitative Analysts). It must **not** be deployed autonomously without satisfying the explicit verification gates detailed below.

---

## 2. Technical Evidence for Pilot Candidate Status

| Dimension | Technical Evidence | Verification Artifact |
|---|---|---|
| **Headless Backend** | FastAPI application serving 15 REST endpoints with OpenAPI documentation, strict Pydantic schemas, and request ID structured logging. | [`api/main.py`](file:///c:/Users/Dattaprasad/Videos/sem%207/api/main.py) |
| **User Interface** | React 18 + Vite + Tailwind CSS interface supporting Decision Mode (officer triage and directives) and Analyst Mode (exact factor math, seed isolation, and JSON bundle export). | [`src/components/war-room/`](file:///c:/Users/Dattaprasad/Videos/sem%207/src/components/war-room/) |
| **Data Honesty & News Verification** | Real-world news ingestion (`Google News RSS` & `GDELT 2.0`) with rolling 365-day `published_at` validation, `seendate` (`first_seen_at`) separation, URL/publisher verification, cross-provider deduplication, and SQLite verified cache (`src/news_verification.py`). Zero synthetic fallback in live feed; empty honest state when providers fail. Synthetic scenarios are strictly separated. *Limitation: URL/publisher verification does not independently prove factual truth of article claims.* | [`src/news_verification.py`](file:///c:/Users/Dattaprasad/Videos/sem%207/src/news_verification.py), [`src/news_scraper.py`](file:///c:/Users/Dattaprasad/Videos/sem%207/src/news_scraper.py), [`src/data_sources.py`](file:///c:/Users/Dattaprasad/Videos/sem%207/src/data_sources.py) |
| **Risk Engine** | Deterministic 5-factor scoring (AlMahri et al., 2026 §3.2.5) with centralized thresholds (`HIGH=0.60`, `MEDIUM=0.45`). | [`src/module_c_causal.py`](file:///c:/Users/Dattaprasad/Videos/sem%207/src/module_c_causal.py) |
| **Stochastic Engine** | Isolated Monte Carlo simulation using local `RandomState` instances with user-controlled seed and sample count ($N=100$ to $500,000$). | [`src/module_d_mc.py`](file:///c:/Users/Dattaprasad/Videos/sem%207/src/module_d_mc.py) |
| **Financial Quantification** | Procurement Cost at Risk (PCaR) grounded in cached 2022 UN Comtrade HS 8542 / broad-basket HS 8112 baselines, plus Custom BOM upload wired to `POST /api/v1/calculate-custom-bom` (`bomParser.ts` + `FinancialExposureView.tsx`). *Verified in code & automated tests.* | [`src/module_e_pcar.py`](file:///c:/Users/Dattaprasad/Videos/sem%207/src/module_e_pcar.py), [`src/utils/bomParser.ts`](file:///c:/Users/Dattaprasad/Videos/sem%207/src/utils/bomParser.ts) |
| **Operational Simulation (Module F)** | Deterministic `Decimal` day-by-day inventory conservation, shared-capacity alternative sourcing, lead-time arrivals, single-program BOM bottlenecking, and strictly non-additive, null-safe Component Value Exposed & OEM Revenue-at-Risk via `POST /api/v1/simulate-operations` and `OperationalSimulationPanel.tsx`. *Verified in code & automated tests (no live OEM ERP telemetry).* | [`src/module_f_ops_sim.py`](file:///c:/Users/Dattaprasad/Videos/sem%207/src/module_f_ops_sim.py), [`tests/test_module_f_ops_sim.py`](file:///c:/Users/Dattaprasad/Videos/sem%207/tests/test_module_f_ops_sim.py) |
| **Security & RBAC** | Role-based dependencies (`officer`, `analyst`, `admin`), restricted CORS, and startup abort on default secrets outside dev mode. *Verified in code & automated tests.* | [`src/auth.py`](file:///c:/Users/Dattaprasad/Videos/sem%207/src/auth.py) |
| **Operations** | Automated backup/restore scripts, healthcheck diagnostics (`healthy`, `degraded`, `unhealthy`), opt-in non-blocking Slack/Teams alerts, and report retention cleanup (including optional Module F Page 4). *Verified in code & automated tests.* | [`scripts/backup.py`](file:///c:/Users/Dattaprasad/Videos/sem%207/scripts/backup.py), [`src/module_i_report.py`](file:///c:/Users/Dattaprasad/Videos/sem%207/src/module_i_report.py) |
| **Verification Suite** | Full pytest suite (including golden graph hash `31f67108669b9208` and Module F invariants) and `npm run build` (`tsc && vite build`). *Pending human validation for empirical gates in `HUMAN_TODO.md`.* | [`tests/`](file:///c:/Users/Dattaprasad/Videos/sem%207/tests/) |

---

## 3. Human Verification Gates (Mandatory for Production Readiness)

The following items from [`HUMAN_TODO.md`](file:///c:/Users/Dattaprasad/Videos/sem%207/HUMAN_TODO.md) remain pending and require human domain-expert and empirical completion before moving to **Production Candidate**:

### Gate 1: Automotive Multi-Tier Domain Expert Review
- **Requirement:** Conduct structured review interviews with experienced automotive supply chain and procurement directors.
- **Scope:** Validate realism of CSCO directives ("Qualify Dual Source", "Buffer Inventory"), supplier switching lead times (currently modeled at 60–180 days), and graph connectivity across Tier-1/Tier-2 Indian auto suppliers.

### Gate 2: Two-Annotator Held-Out Evaluation Dataset
- **Status:** Current benchmark results (Macro F1 = 0.933, Recall = 1.0) are derived from a small-sample set ($N = 15$, single annotator).
- **Requirement:** Label an independent held-out set of $\ge 50$ real-world automotive disruption headlines with two independent annotators, calculate inter-annotator agreement (Cohen's $\kappa$), and adjudicate disagreements.

### Gate 3: Primary-Source Empirical Evidence
- **SIAM Historical Target:** Archive original SIAM official press releases from September 2021 supporting production drop figures.
- **China Minmetals Supplier Edge:** Verify via primary corporate filings or trade records whether China Minmetals represents an active gallium export supplier to Indian component manufacturers.
- **OEM Dependency Ratios:** Replace heuristic dependency ratios (0.38–0.45) with enterprise BOM spend filings or audited Tier-1 supplier disclosures.

### Gate 4: Reference Paper Audit (arXiv:2601.09680)
- **Requirement:** Conduct page-by-page verification of the final published text of AlMahri et al. (2026) to cross-reference the five risk factor weights and classification thresholds.

---

## 4. Deployment Constraints & Recommendations

1. **Human-in-the-Loop Policy:** Under no circumstances should the system auto-execute purchase orders or switch supply contracts autonomously. All actions require officer sign-off via Decision Mode.
2. **Environment Isolation:** Deploy with `ENVIRONMENT=production` and strong secrets (`COUNTERVERSE_JWT_SECRET` and custom admin passwords).
3. **Data Provenance Transparency:** Keep the `OFFLINE DEMO DATA` and `Local illustrative estimate` badges visible whenever unconfigured feeds or local heuristic baselines are active.

---

## 5. Evaluator Enhancement Status

| Enhancement | Status | Implementation |
|---|---|---|
| Core Modules A–F, Custom BOM, JWT/RBAC, PDF Report | **ALREADY IMPLEMENTED** | Preserved intact (`31f67108669b9208`, `10,000` MC draws, `seed=42`) |
| Disruption Duration Impact Analysis (`7/14/30/60/90` days) | **NEWLY IMPLEMENTED** | `analyze_duration_impact()` in `src/module_f_ops_sim.py`, `POST /api/v1/duration-impact`, `FinancialExposureView.tsx` |
| Temporal Context & News Freshness (`0–7`d Fresh, `8–30`d Aging, `>30`d Historical) | **NEWLY IMPLEMENTED** | `classify_news_freshness()` in `src/news_verification.py`, `FinancialExposureView.tsx`, `src/module_i_report.py` |
| Data Limitations (10 points) & Future Roadmap | **NEWLY IMPLEMENTED** / **PROPOSED / FUTURE WORK** | `GovernanceView.tsx` (explicitly separates current limitations from proposed future work) |
