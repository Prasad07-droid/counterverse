"""Role-specific PDF report tests (Officer vs Analyst) and RBAC provenance enforcement."""

import re
import sys
from pathlib import Path

from fastapi.testclient import TestClient

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from api.main import app, register_trusted_article_record
from src.auth import create_access_token
from src.grounding_graph import EXPECTED_GRAPH_HASH, build_grounding_graph, _compute_graph_hash
from src.module_i_report import (
    FOOTER_TEXT,
    build_report_data,
    generate_report,
    render_pdf_bytes,
    resolve_report_role,
)

client = TestClient(app)


def _extract_pdf_text(pdf_bytes: bytes) -> str:
    raw = pdf_bytes.decode("ascii")
    chunks = re.findall(r"\(((?:\\.|[^\\()])*)\)\s*Tj", raw)
    return " ".join(
        c.replace(r"\(", "(").replace(r"\)", ")").replace(r"\\", "\\") for c in chunks
    )


def _sample_payload():
    return {
        "headline": "China restricts gallium and germanium exports citing national security",
        "target_oem": "Maruti Suzuki",
        "engine_used": "fast",
        "risk_score": 0.75,
        "risk_result": {
            "risk_score": 0.75,
            "risk_level": "HIGH",
            "recommended_action": "Replace Supplier / Qualify Dual-Sourcing Immediately (CSCO Directive)",
            "breakdown": {
                "exposure_breadth": {"value": 0.90},
                "dependency_ratio": {"value": 0.793},
                "downstream_criticality": {"value": 0.95},
                "tier1_centrality": {"value": 0.75},
                "exposure_depth": {"value": 1.00},
            },
        },
        "mc_result": {
            "mean_drop": 27.1,
            "median_drop": 26.5,
            "p95_drop": 40.3,
            "p99_drop": 48.2,
            "n_samples": 10000,
            "seed": 42,
            "distribution_source": "beta_distribution",
        },
        "pcar_metrics": {
            "effective_base_crore": 21204.12,
            "mean_loss_crore": 11780.50,
            "median_loss_crore": 11400.00,
            "pcar_95_crore": 17749.25,
            "pcar_99_crore": 21500.00,
            "worst_case_loss_crore": 24000.00,
            "extra_procurement_cost_mean_crore": 6033.10,
        },
    }


def test_1_officer_report_sections_and_no_jargon():
    data = build_report_data(_sample_payload())
    pdf_bytes = render_pdf_bytes(data, role="officer")
    text = _extract_pdf_text(pdf_bytes)

    for heading in (
        "OFFICER DECISION REPORT",
        "2. EXECUTIVE SUMMARY",
        "3. INCIDENT INTELLIGENCE AND SIGNAL DETAILS",
        "4. EVENT VERIFICATION STATUS",
        "5. RISK SEVERITY AND EVIDENCE CONFIDENCE",
        "6. AFFECTED SUPPLY CHAIN ENTITIES",
        "7. OPERATIONAL EXPOSURE AND SUPPLIER DEPENDENCY",
        "8. FINANCIAL EXPOSURE AND EXPOSURE AVAILABILITY",
        "9. DISRUPTION SCENARIO ASSESSMENT",
        "10. RECOMMENDED OPERATIONAL ACTIONS",
        "11. HUMAN APPROVAL AND ESCALATION REQUIREMENTS",
        "12. LIMITATIONS AND REQUIRED VERIFICATION",
        "Acknowledge Threat",
        "Assign to Triage Desk",
        "Approve / Resolve",
        "This is a what-if estimate, NOT a loss that has happened.",
    ):
        assert heading in text, f"Missing Officer heading/line: {heading}"

    assert "60-second" not in text.lower()
    assert "60 second" not in text.lower()

    # Strip official project title before checking banned jargon
    title = "Causal AI Estimating Procurement Cost at Risk in Automotive Supply Chain Disruptions"
    body_only = text.replace(title, "")
    for banned in ("DAG", "P99", "PCaR", "Deterministic Score"):
        assert banned not in body_only, f"Banned jargon '{banned}' leaked into Officer report"


def test_2_analyst_report_glossary_and_sections_1_to_11():
    data = build_report_data(_sample_payload())
    pdf_bytes = render_pdf_bytes(data, role="analyst")
    text = _extract_pdf_text(pdf_bytes)

    assert "Glossary:" in text
    for sec_num in (
        "ANALYST DECISION REPORT",
        "2. EXECUTIVE SUMMARY",
        "3. SIGNAL EXTRACTION AND EVIDENCE VERIFICATION",
        "4. SUPPLY CHAIN EXPOSURE AND GRAPH GROUNDING",
        "5. DETERMINISTIC FIVE-FACTOR RISK ASSESSMENT",
        "6. TRADESTAT IMPORT ANALYSIS",
        "7. NATIONAL AUTOMOTIVE BENCHMARK AND INDUSTRY PROXY ANALYSIS",
        "8. CHINA-ORIGIN AUTOMOTIVE END-USE COVERAGE",
        "9. PCaR METHODOLOGY AND AVAILABILITY",
        "10. MONTE CARLO SCENARIO ANALYSIS",
        "11. SCENARIO RESULTS AND FINANCIAL INTERPRETATION",
        "12. MITIGATION OPTIONS AND BENEFIT STATUS",
        "13. DECISION SENSITIVITY ANALYSIS",
        "14. METHODOLOGY GOVERNANCE, LIMITATIONS AND DATA PROVENANCE",
    ):
        assert sec_num in text, f"Missing Analyst section: {sec_num}"

    assert "Only DR is partly UN Comtrade data-informed" in text
    assert "Worked Check:" in text


def test_3_numeric_values_match_build_report_data():
    data = build_report_data(_sample_payload())
    officer_text = _extract_pdf_text(render_pdf_bytes(data, role="officer"))
    analyst_text = _extract_pdf_text(render_pdf_bytes(data, role="analyst"))

    # Officer uses Indian grouping for >=10,000 Cr
    assert "17,749.25" in officer_text
    assert "11,780.50" in officer_text
    assert "27.1%" in officer_text
    assert "40.3%" in officer_text
    assert f"{data['risk']['risk_score']:.3f}" in officer_text

    # Analyst preserves exact ungrouped table values from build_report_data()
    assert f"{data['pcar']['pcar_95_crore']:.2f}" in analyst_text
    assert f"{data['pcar']['mean_loss_crore']:.2f}" in analyst_text
    assert f"{data['pcar']['effective_base_crore']:.2f}" in analyst_text
    assert f"{data['pcar']['pcar_99_crore']:.2f}" in analyst_text
    assert f"{data['mc']['mean_drop']:.1f}%" in analyst_text
    assert f"{data['mc']['p95_drop']:.1f}%" in analyst_text


def test_4_footer_disclaimer_complete_and_not_truncated():
    data = build_report_data(_sample_payload())
    for r in ("officer", "analyst"):
        text = _extract_pdf_text(render_pdf_bytes(data, role=r))
        # Wrapped across lines -> normalize whitespace and check full phrase
        norm = " ".join(text.split())
        assert "Academic Decision-Support Output | Scenario-Based Analysis | Not Audited OEM Procurement or Accounting Data | Human Verification Required" in norm
        assert FOOTER_TEXT in norm


def test_5_unknown_or_missing_role_defaults_to_officer():
    assert resolve_report_role(None) == "officer"
    assert resolve_report_role("") == "officer"
    assert resolve_report_role("guest") == "officer"
    assert resolve_report_role("admin") == "analyst"
    assert resolve_report_role("analyst") == "analyst"
    assert resolve_report_role("officer") == "officer"

    rep = generate_report(_sample_payload())
    assert rep["report_role"] == "officer"
    assert "_officer_" in rep["report_url"]


def test_6_officer_cannot_spoof_analyst_role_via_body():
    officer_token = create_access_token({"sub": "officer_user", "roles": ["officer"]})
    resp = client.post(
        "/api/v1/generate-report",
        headers={"Authorization": f"Bearer {officer_token}"},
        json={
            "headline": "China restricts gallium and germanium exports citing national security",
            "oem": "Maruti Suzuki",
            "engine": "fast",
            "role": "analyst",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["report_role"] == "officer"
    pdf_path = _PROJECT_ROOT / body["report_url"].lstrip("/")
    text = _extract_pdf_text(pdf_path.read_bytes())
    assert "OFFICER DECISION REPORT" in text
    assert "READING GUIDE / GLOSSARY" not in text


def test_7_suppressed_and_confirmed_render_for_both_roles():
    suppressed = build_report_data({
        "headline": "China extends suspension of gallium export restrictions",
        "target_oem": "Maruti Suzuki",
        "risk_score": 0.0,
        "risk_state": "suppressed_signal",
        "risk_result": {"risk_score": 0.0, "risk_level": "LOW", "risk_state": "suppressed_signal"},
    })
    for r in ("officer", "analyst"):
        pdf = render_pdf_bytes(suppressed, role=r)
        text = _extract_pdf_text(pdf)
        assert "SUPPRESSED SIGNAL" in text
        assert "0.000" in text

    hl = "China restricts gallium and germanium exports, sparking chip shortage fears in India"
    prov_id = register_trusted_article_record(
        title=hl,
        source_type="human_officer_confirmed",
        independently_corroborated=True,
        confirmed_by="officer",
    )
    officer_token = create_access_token({"sub": "officer_user", "roles": ["officer"]})
    analyst_token = create_access_token({"sub": "analyst_user", "roles": ["analyst"]})

    r_off = client.post(
        "/api/v1/generate-report",
        headers={"Authorization": f"Bearer {officer_token}"},
        json={"headline": hl, "oem": "Maruti Suzuki", "trusted_provenance_id": prov_id},
    ).json()
    r_ana = client.post(
        "/api/v1/generate-report",
        headers={"Authorization": f"Bearer {analyst_token}"},
        json={"headline": hl, "oem": "Maruti Suzuki", "trusted_provenance_id": prov_id},
    ).json()

    assert r_off["report_role"] == "officer"
    assert r_ana["report_role"] == "analyst"
    assert "CONFIRMED OBSERVED DISRUPTION" in _extract_pdf_text((_PROJECT_ROOT / r_off["report_url"].lstrip("/")).read_bytes())
    assert "CONFIRMED OBSERVED DISRUPTION" in _extract_pdf_text((_PROJECT_ROOT / r_ana["report_url"].lstrip("/")).read_bytes())


def test_8_grounding_graph_hash_unchanged():
    g = build_grounding_graph()
    assert _compute_graph_hash(g) == EXPECTED_GRAPH_HASH == "31f67108669b9208"


def test_9_two_role_rbac_no_admin_report_and_explicit_rejection():
    admin_token = create_access_token({"sub": "admin_user", "roles": ["admin"]})
    officer_token = create_access_token({"sub": "officer_user", "roles": ["officer"]})
    analyst_token = create_access_token({"sub": "analyst_user", "roles": ["analyst"]})
    hl = "China restricts gallium and germanium exports citing national security"

    # Admin defaults to analyst report (no third Admin report type)
    r_adm = client.post(
        "/api/v1/generate-report",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={"headline": hl, "oem": "Maruti Suzuki"},
    )
    assert r_adm.status_code == 200
    b_adm = r_adm.json()
    assert b_adm["report_role"] == "analyst"
    adm_txt = _extract_pdf_text((_PROJECT_ROOT / b_adm["report_url"].lstrip("/")).read_bytes())
    assert "ANALYST DECISION REPORT" in adm_txt
    assert "ADMIN DECISION REPORT" not in adm_txt
    assert "2. EXECUTIVE SUMMARY" in adm_txt

    # Admin can preview officer and analyst views via ?view=
    for pv in ("officer", "analyst"):
        rp = client.post(
            f"/api/v1/generate-report?view={pv}",
            headers={"Authorization": f"Bearer {admin_token}"},
            json={"headline": hl, "oem": "Maruti Suzuki"},
        )
        assert rp.status_code == 200
        assert rp.json()["report_role"] == pv

    # Unsupported views (?view=admin, ?view=guest) are explicitly rejected with 400 (no silent fallback)
    for bad_view in ("admin", "guest"):
        r_bad = client.post(
            f"/api/v1/generate-report?view={bad_view}",
            headers={"Authorization": f"Bearer {admin_token}"},
            json={"headline": hl, "oem": "Maruti Suzuki"},
        )
        assert r_bad.status_code == 400

    # Officer requesting ?view=analyst or Analyst requesting ?view=officer is explicitly rejected with 403
    r_off_esc = client.post(
        "/api/v1/generate-report?view=analyst",
        headers={"Authorization": f"Bearer {officer_token}"},
        json={"headline": hl, "oem": "Maruti Suzuki"},
    )
    assert r_off_esc.status_code == 403

    r_ana_esc = client.post(
        "/api/v1/generate-report?view=officer",
        headers={"Authorization": f"Bearer {analyst_token}"},
        json={"headline": hl, "oem": "Maruti Suzuki"},
    )
    assert r_ana_esc.status_code == 403

    # No 60-second briefing in either role; Executive Summary present in both
    data = build_report_data(_sample_payload())
    for r in ("officer", "analyst"):
        txt = _extract_pdf_text(render_pdf_bytes(data, role=r))
        assert "60-second" not in txt.lower()
        assert "60 second" not in txt.lower()
        assert "2. EXECUTIVE SUMMARY" in txt
        assert "ADMIN DECISION REPORT" not in txt
