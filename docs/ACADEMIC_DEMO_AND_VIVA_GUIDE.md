# CounterVerse — Academic Demonstration & Viva Preparation Guide
**Project Title:** Causal AI Estimating Procurement Cost at Risk in Automotive Supply Chain Disruptions  
**Product Name:** CounterVerse (`v2.0.0`) | **Primary UI Label:** Supply Chain Risk Intelligence  

---

## A. Project Explanation

### 1. 30-Second Introduction
> "Our project, **Causal AI Estimating Procurement Cost at Risk in Automotive Supply Chain Disruptions** (CounterVerse), is a supply-chain risk decision-support system for Indian passenger-vehicle OEMs—Maruti Suzuki, Tata Motors, Hyundai India, and Mahindra. It ingests disruption signals via Qwen2.5-0.5B SLM and deterministic NLP, grounds entities against a 30-node/69-edge NetworkX supply-chain graph, scores structural risk with a five-factor formula, and runs a 10,000-iteration Monte Carlo simulation (`seed=42`) over official TradeStat FY 2025–26 and UN Comtrade CY 2022 data to estimate Mean Loss and 95% Procurement Cost at Risk (PCaR) without requiring confidential OEM BOMs."

### 2. 1-Minute Explanation
Indian automotive OEMs depend heavily on imported integrated circuits (`HS 8542`), discrete semiconductor devices (`HS 8541`), and upstream critical metals such as Gallium and Germanium (`HS 8112`), with substantial China sourcing exposure. Because OEM Bills of Materials (BOMs) are confidential, existing tools either block financial estimation or rely on naive national-import allocations. Our system solves this by: (1) extracting structured disruption events from news/RSS/GDELT using Qwen2.5-0.5B + rule-based fallback; (2) verifying entities against a 30-node/69-edge NetworkX grounding graph; (3) computing a deterministic five-factor risk score (`0.35 EB + 0.25 DR + 0.20 DC + 0.10 TC + 0.10 ED`); (4) estimating OEM-specific probabilistic Mean Loss and 95% PCaR using TradeStat FY 2025–26 daily imports, automotive end-use priors, and multi-factor OEM allocation weights across 10,000 Monte Carlo draws; and (5) providing Module F, a deterministic day-by-day inventory and BOM bottleneck simulator.

### 3. 3-Minute Technical Explanation
- **Signal & Grounding Layer (`module_a_ingest.py`, `module_b_slm.py`, `news_verification.py`, `grounding_graph.py`):** Ingests live Google News RSS / GDELT 2.0 (365-day window, metadata/URL validation, no synthetic fallback) or analyst-entered headlines. Extracts component, region, vector, severity, and duration using Qwen2.5-0.5B-Instruct (or deterministic regex parser). Grounds entities against a locked 30-node, 69-edge NetworkX graph (`GRAPH_HASH = 31f67108669b9208`); unverified entities are flagged (`NEEDS_HUMAN_VERIFICATION`) rather than silently dropped.
- **Deterministic Risk & Causal Propagation (`module_c_causal.py`):** Computes the five-factor structural score (`0.35*EB + 0.25*DR + 0.20*DC + 0.10*TC + 0.10*ED`) with thresholds `HIGH >= 0.60`, `MEDIUM >= 0.45`, `LOW < 0.45`, and generates heuristic 4-state curtailment probabilities (`NORMAL`, `LOW`, `MEDIUM`, `HIGH`).
- **Probabilistic Financial Estimation (`module_d_mc.py`, `module_e_pcar.py`, `oem_probabilistic_pcar.py`):** Evaluates `HS 8112`, `HS 8541`, and `HS 8542` independently (never summing overlapping stages). Combines TradeStat `FY 2025–26` daily imports (`annual / 365`), Triangular automotive end-use share (`10%–16%–25%` EY-IESA for `HS 8542`), multi-factor OEM share (SIAM PV share + production volume + semiconductor intensity + dependency + China sensitivity), affected share, duration, and `Uniform[1.3, 2.8]` spot-market premium across `10,000` draws (`seed=42`) to output Mean Loss, P50, 95% PCaR, and P5–P95 uncertainty bounds.
- **Operational What-If Simulator (`module_f_ops_sim.py`):** Deterministic Decimal engine enforcing `opening_inventory + arrivals - consumed = closing_inventory`, shared alternative supplier spare capacity, lead-time arrival scheduling (`dispatch_day + lead_time_days`), and daily BOM bottlenecking.
- **Governance & Role-Based Reporting (`module_i_report.py`, `DecisionModeView.tsx`, `AnalystModeView.tsx`):** Human-in-the-loop approval workflow, Officer vs Analyst raw PDF-1.4 reports (no CounterVerse branding in PDFs), and JSON reproducibility bundle export.

### 4. Problem Statement, Motivation & Objectives
- **Problem Statement:** Automotive supply-chain disruptions trigger severe production curtailment and spot-market cost spikes, yet OEMs lack transparent, auditable procurement risk quantification when confidential BOMs are unavailable.
- **Motivation:** The 2021–2023 global chip shortage and China's 2023 Gallium/Germanium export controls exposed India's automotive import vulnerability.
- **Four Final Objectives:**
  1. Extract and ground unstructured supply-chain disruption signals using an SLM + rule-based parser and NetworkX knowledge graph.
  2. Quantify structural disruption risk deterministically using a transparent five-factor index.
  3. Estimate probabilistic OEM-level Mean Loss and 95% PCaR across `HS 8112`, `HS 8541`, and `HS 8542` from reconciled public trade data without requiring confidential BOMs.
  4. Support operational buffer/dual-sourcing what-if analysis (Module F) with human-in-the-loop governance and role-based PDF reporting.

---

## B. Architecture & Workflow
1. **News Ingestion** (`data_sources.py`, `news_verification.py`) → 2. **Event Extraction** (`module_b_slm.py`: Qwen2.5-0.5B + rule parser) → 3. **Entity & Claim Grounding** (`grounding_graph.py`) → 4. **Graph Validation** (`31f67108669b9208`) → 5. **Five-Factor Scoring** (`module_c_causal.py`) → 6. **State Probabilities** (`module_c_causal.py`) → 7. **Monte Carlo Simulation** (`module_d_mc.py` / `oem_probabilistic_pcar.py`, 10,000 draws, `seed=42`) → 8. **PCaR Estimation** (`module_e_pcar.py`) → 9. **OEM Exposure Allocation** (Maruti `38.52%`, Hyundai `15.52%`, Tata `15.33%`, Mahindra `12.03%`) → 10. **Dashboard & Two-Role PDF** (`ExecutiveWarRoom.tsx`, `module_i_report.py`) → 11. **Module F Deterministic What-If** (`module_f_ops_sim.py`, separate from PCaR).

---

## C. Technical Viva Question Bank (42 Questions)

1. **Why CounterVerse?** Counterfactual + "what-if" universe simulation for automotive supply-chain disruptions.
2. **Why Indian automotive supply chains?** Passenger-vehicle electronics content is rising rapidly (EVs/ADAS) while India relies heavily on imported ICs and upstream critical metals.
3. **Why Gallium and Germanium?** Both are critical semiconductor substrates/precursors (`GaAs`, `GaN`, `SiGe`) subject to Chinese export controls.
4. **Why HS 8112, HS 8541, and HS 8542?** They represent three distinct stages: upstream critical metals (`8112`), discrete semiconductor devices (`8541`), and electronic integrated circuits (`8542`).
5. **Why not sum HS 8112 + 8541 + 8542?** They are overlapping value-chain stages (metals → devices → ICs); summing them would double-count economic exposure.
6. **What is PCaR?** Procurement Cost at Risk: the *q*-th percentile (e.g., 95th percentile) of simulated stressed procurement expenditure under a disruption scenario.
7. **What is Mean Loss?** The average simulated scenario loss across all 10,000 Monte Carlo draws.
8. **What is P95 vs P99?** P95 is the 1-in-20 severe tail loss (`95th percentile`); P99 is the 1-in-100 extreme tail loss (`99th percentile`).
9. **What does the P5–P95 uncertainty range mean?** The 90% central interval of simulated scenario losses reflecting parameter uncertainty in auto share, OEM allocation, duration, affected supply, and spot premium.
10. **Why Monte Carlo with 10,000 iterations?** Provides stable percentile estimates (`P95`) across multi-parameter non-linear distributions while running in milliseconds.
11. **Why seed = 42?** Ensures deterministic reproducibility across repeated runs and academic evaluation checks.
12. **Why can Python and TypeScript Monte Carlo results differ slightly?** Python uses NumPy `PCG64`/`RandomState` while the standalone TypeScript frontend uses `mulberry32` (~0.3%–0.8% sampling variance at `n=10,000`).
13. **Why Qwen2.5-0.5B-Instruct?** Lightweight 0.5B parameter SLM runnable locally with deterministic rule-based fallback for guaranteed offline/CPU execution.
14. **Why combine SLM and rule-based parsing?** SLM handles flexible phrasing; rule-based parsing guarantees deterministic extraction when GPU/weights are unavailable.
15. **What is graph grounding?** Verifying extracted entities (OEMs, suppliers, ports, materials) against known nodes/edges in the NetworkX graph and flagging unknown entities (`NEEDS_HUMAN_VERIFICATION`).
16. **Why NetworkX?** Lightweight, pure-Python graph library ideal for deterministic BFS reachability, centrality, and SHA-256 topology hashing (`31f67108669b9208`).
17. **What is the difference between 8 visual nodes and 30 GraphRAG nodes?** The 8-node/9-conduit SVG is an illustrative UI flow topology; the 30-node/69-edge NetworkX graph is the backend grounding and scoring knowledge graph.
18. **What does "Causal Impact" mean here?** Scenario-conditioned propagation across structural graph dependencies (`module_c_causal.py`), not econometrically identified causal treatment effects.
19. **Is this true causal inference (e.g., Pearl do-calculus / DiD)?** No — we explicitly disclose that state probabilities and structural weights are calibrated/heuristic scenario models, not empirically fitted causal estimators.
20. **What are the five risk factors?** Exposure Breadth (`0.35`), Dependency Ratio (`0.25`), Downstream Criticality (`0.20`), Tier-1 Centrality (`0.10`), and Ecosystem Density (`0.10`).
21. **How are risk thresholds determined?** `HIGH >= 0.60`, `MEDIUM >= 0.45`, `LOW < 0.45` (`src/module_c_causal.py`).
22. **Why are actual OEM BOMs unavailable?** OEM component-level BOMs and supplier contracts are proprietary trade secrets.
23. **How does the system work without a BOM?** It uses official TradeStat `FY 2025–26` imports, EY–IESA/proxy automotive end-use shares, and multi-factor OEM allocation weights.
24. **How are OEM allocation percentages derived?** Weighted blend of SIAM PV market share (`55%`) + production volume weight (`45%`), scaled by semiconductor intensity (`50%`), dependency ratio (`30%`), and China sensitivity (`20%`), capped at top-4 sector share `81.4%`.
25. **Why not allocate by PV market share alone?** Different OEMs have different electronics intensity (e.g., Tata Motors' EV leadership `1.18` vs Maruti's mass-market `0.88`).
26. **Why are HS 8112 and HS 8541 labeled as proxies?** `HS 8112` is a 4-digit broad minor-metals basket (not pure Ga/Ge), and `HS 8541` includes large solar PV cell/module imports.
27. **Why keep TradeStat FY 2025–26 and UN Comtrade CY 2022 separate?** Different reporting calendars (Indian Apr–Mar FY vs Jan–Dec CY) and currencies (INR Crore vs USD×83); summing them would double-count trade.
28. **What is `Uniform[1.3, 2.8]`?** Spot-market surge price multiplier (mean `2.05`) representing expedite/broker price premia during acute shortages.
29. **What does Module F do?** Deterministic day-by-day operational inventory, shared alternative supplier capacity, lead-time arrival, and BOM bottleneck simulation (`module_f_ops_sim.py`).
30. **What is the inventory conservation equation in Module F?** `opening_inventory + arrivals - consumed = closing_inventory` (with `closing >= 0` and `consumed <= available`).
31. **Why keep Module F separate from PCaR?** Module F is deterministic operational planning using caller-supplied unit inventories; PCaR is macro/OEM stochastic financial exposure.
32. **What happens if Module F backend fails when `VITE_API_URL` is configured?** It displays the exact API error (`400`/`422`/`500`/timeout) and never silently substitutes local simulation.
33. **How does the Officer workflow prevent invalid approvals?** `Approve & Resolve` is disabled on `PENDING` threats (requires acknowledgement/review first), empty/duplicate comments are rejected, and backend persistence is distinguished from local session state.
34. **Why separate Officer and Analyst PDFs?** Officers need plain-language operational actions without jargon (`PCaR` replaced by `1-in-20 Bad Case`); Analysts need formulas, seeds, and data-coverage disclosures.
35. **How is PDF branding handled?** All `CounterVerse` branding was removed from generated PDFs (`module_i_report.py`).
36. **How is news verification handled?** Google News RSS / GDELT articles are filtered to `<= 365` days, deduplicated, and separated into `source_metadata_validated` vs `original_url_resolved`; synthetic fallback headlines were removed.
37. **Why does the Streamlit app embed GitHub Pages?** `app/dashboard.py` is a lightweight Streamlit iframe wrapper pointing to the static Vite production bundle on `gh-pages`.
38. **What is the accounting boundary of PCaR?** Covers modeled stressed procurement spend only; excludes line-stop lost vehicle revenue, inventory carrying cost, and FX hedging.
39. **How is this different from Prewave / Resilinc?** Commercial platforms rely on proprietary supplier telemetry and subscription feeds; CounterVerse demonstrates an open, auditable academic pipeline combining SLM + GraphRAG + trade-based PCaR + deterministic Module F.
40. **What is the main technical contribution?** End-to-end integration of grounded NLP disruption extraction with multi-factor trade-based probabilistic PCaR and capacity-constrained Module F without requiring confidential BOMs.
41. **What are the top limitations?** Proxy end-use shares for `HS 8112`/`8541`, unfitted `Uniform[1.3, 2.8]` spot premium, static 30-node graph, and no multi-period bullwhip dynamics.
42. **What is future scope?** Live 8-digit customs data, empirical spot-price distribution fitting, SimPy discrete-event simulation, and ERP/BOM API integration.

---

## D. Honest Limitation Defence (10 Points)

| # | Limitation | Why It Exists | How Current Project Handles It | Production Requirement |
|---|---|---|---|---|
| 1 | No confidential OEM BOM | Proprietary company data | Probabilistic multi-factor trade proxy + optional Custom BOM upload | Direct ERP / PLM BOM integration |
| 2 | No plant-level inventory telemetry | Private OEM operations | Explicit caller-supplied inputs in Module F (`null` if unverified) | Real-time WMS / ERP inventory feeds |
| 3 | 4-digit HS aggregation | Public TradeStat/Comtrade granularity | Independent HS evaluation + explicit broad-basket warnings | 8-digit ITC-HS customs line data |
| 4 | HS 8112 & 8541 end-use proxies | No official auto-share split for 8112/8541 | Triangular proxy priors with `LOW`/`LOW_TO_MODERATE` confidence tags | Sectoral input-output / customs surveys |
| 5 | UN Comtrade CY2022 vintage | Public API lag & CY/FY mismatch | Used strictly as partner cross-reference; TradeStat FY25–26 is primary | Paid live Comtrade / DGCI&S API |
| 6 | Stylized MC distributions | Lack of longitudinal spot-price loss series | `seed=42`, P5–P95 ranges, explicit `calibrated_estimate_unfitted` tag | Econometric fitting to spot indices |
| 7 | Structural graph ≠ causal ID | No randomized/natural-experiment panel | Framed as scenario risk propagation, not causal treatment estimation | Panel econometrics / structural VAR |
| 8 | No bullwhip / hoarding feedback | Single-horizon MC & deterministic Module F | Documented in `limitations_and_future_work.md` | Agent-based / System Dynamics SimPy |
| 9 | No cross-OEM capacity bidding | Independent OEM MC & single-caller Module F | Disclosed in governance & viva docs | Multi-agent game-theoretic allocation |
| 10 | Live browser E2E not executed here | Chrome DevTools `DevToolsActivePort` disabled | All logic tested via `234` pytest + `22` Node/esbuild + `tsc`/`vite` | Playwright/Cypress CI browser suite |

---

## E. Live Demonstration Script (5–7 Minutes)

1. **Standby & Scope (`01 — Supply Chain Risk Intelligence`, 0:45):** Point out clean `Standby` states in Tier 1/2/3, disabled `Generate Decision Report` button, hidden `EXECUTIVE CSCO DIRECTIVE`, and `8 Nodes · 9 Conduits · 30-Node GraphRAG`. *Do not claim* live telemetry or active shortage before running analysis.
2. **Probabilistic OEM Matrix & HS Switching (1:15):** Show Section 4B (`HS 8542`, `HS 8541`, `HS 8112` buttons). Switch between `Maruti Suzuki`, `Tata Motors`, `Hyundai India`, `Mahindra` in sidebar. Point out `P5–P95` range and `Accounting Boundary`. *Explain* multi-factor allocation vs raw market share and no double-counting across HS codes.
3. **Run Disruption Analysis & Report Generation (1:30):** Click sample `"China restricts gallium and germanium exports..."` → click **Analyze Disruption**. Point out Tier 2 `Active Starvation`, Tier 3 Mean/P95 drop, `EXECUTIVE CSCO DIRECTIVE`, and newly enabled **Generate Decision Report** button. Click to generate PDF.
4. **Decision Mode Workflow & Module F (1:30):** Show `Ranked Disruption Event Queue`, click `Acknowledge Threat` → `Approve & Resolve` (noting `Audit Persistence` indicator). Scroll to **Module F**, run simulation, and explain `opening + arrivals - consumed = closing`.
5. **Analyst Mode & Governance / TradeStat (`02`, `03`, `04`, 1:00):** Open **Analyst Mode (Quant)** and click **Export Reproducibility JSON** (point out `active_hs_code`, `tradestat_fy2025_26`, `un_comtrade_cy2022_reference`, `mc_engine`, `p99_status`). Briefly show **03 — Governance** (`30 Nodes · 69 Edges`, `31f67108669b9208`) and **04 — TRADESTAT Intelligence**.

---

## F. One-Page Project Readiness Sheet

- **Backend Startup (Local):** `.\.venv\Scripts\python.exe -m uvicorn api.main:app --host 0.0.0.0 --port 8000`
- **Frontend Startup (Local):** `npm run dev` (connects to `http://localhost:8000` automatically on localhost)
- **Streamlit Wrapper:** `.\.venv\Scripts\streamlit.exe run app/dashboard.py` (embeds `https://prasad07-droid.github.io/counterverse/`)
- **Optional Env Vars:** `COUNTERVERSE_COMTRADE_API_KEY`, `COUNTERVERSE_HUGGINGFACE_TOKEN`, `VITE_API_URL` (no secrets required for offline/fast mode).
- **SLM / News Feeds:** Qwen2.5-0.5B optional (`fast` rule parser always available); Google News RSS / GDELT require outbound internet.
- **Verification Commands:**
  - `.\.venv\Scripts\python.exe -m pytest tests/ -q --tb=short` (`234 passed`)
  - `npx tsc --noEmit` (`0 errors`)
  - `npm run build` (`dist/` production bundle)
- **Key Outputs:** Role-based PDFs (Officer / Analyst, no `CounterVerse` branding) + Analyst Reproducibility JSON bundle.
