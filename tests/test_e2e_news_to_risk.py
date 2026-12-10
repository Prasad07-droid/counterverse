"""End-to-end deterministic tests for Live RSS -> News Verification -> Module B -> Grounding -> Module C -> Module D -> Module E."""

import sys
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from api.main import app
from src.grounding_graph import EXPECTED_GRAPH_HASH, build_grounding_graph, ground_entities, verify_graph_integrity
from src.news_verification import normalize_and_validate_article

client = TestClient(app)


def _build_rss_article(title: str, snippet: str, publisher: str = "Reuters") -> dict:
    now_utc = datetime(2026, 11, 25, 12, 0, 0, tzinfo=timezone.utc)
    raw = {
        "title": title,
        "snippet": snippet,
        "publisher": publisher,
        "publisher_url": "https://www.reuters.com",
        "url": "https://news.google.com/rss/articles/CBMiTestArticle123?oc=5",
        "published_at": "2026-11-20T08:00:00Z",
    }
    return normalize_and_validate_article(
        raw,
        provider="Google News RSS",
        now_utc=now_utc,
        resolve_redirects=False,
    )


def _run_e2e_api_pipeline(
    title: str,
    snippet: str,
    publisher: str = "Reuters",
    company: str = "Maruti Suzuki",
    source_type: str = "human_officer_confirmed",
    independently_corroborated: bool = True,
) -> dict:
    from api.main import register_trusted_article_record

    article = _build_rss_article(title, snippet, publisher=publisher)
    prov_id = register_trusted_article_record(
        title=article["title"],
        source_type=source_type,
        publisher=article["publisher"],
        published_at=article["published_at"],
        independently_corroborated=independently_corroborated,
        confirmed_by="officer" if source_type == "human_officer_confirmed" else "",
    )
    article_context = {
        "publisher": article["publisher"],
        "publisher_domain": article["publisher_domain"],
        "provider": article["provider"],
        "provider_url": article["provider_url"],
        "original_url": article["original_url"],
        "original_url_resolved": article["original_url_resolved"],
        "published_at": article["published_at"],
        "snippet": article.get("snippet") or article.get("summary") or snippet,
    }

    sig_resp = client.post(
        "/api/v1/signal",
        json={
            "headline": article["title"],
            "engine": "fast",
            "article_context": article_context,
            "trusted_provenance_id": prov_id,
        },
    )
    assert sig_resp.status_code == 200, sig_resp.text
    signal = sig_resp.json()["signal"]
    signal["headline"] = article["title"]

    grounding = ground_entities(signal)
    signal["grounding"] = grounding

    sim_resp = client.post(
        "/api/v1/simulate",
        json={
            "signal": signal,
            "company": company,
            "trusted_provenance_id": prov_id,
        },
    )
    assert sim_resp.status_code == 200, sim_resp.text
    sim_data = sim_resp.json()

    pcar_resp = client.post(
        "/api/v1/pcar/calculate",
        json={
            "risk_score": sim_data["risk_score"],
            "risk_state": sim_data["risk_state"],
            "validated_signal_id": sim_data.get("validated_signal_id"),
            "headline": article["title"],
            "company": company,
            "mc_samples": 10000,
            "calculation_mode": "SCENARIO",
        },
    )
    assert pcar_resp.status_code == 200, pcar_resp.text
    pcar_data = pcar_resp.json()

    return {
        "article": article,
        "signal": signal,
        "grounding": grounding,
        "sim": sim_data,
        "pcar": pcar_data,
    }


def test_graph_integrity_hash_unchanged():
    assert EXPECTED_GRAPH_HASH == "31f67108669b9208"
    assert verify_graph_integrity(build_grounding_graph()) is True


def test_scenario_a_mitigating_event_suppressed():
    res = _run_e2e_api_pipeline(
        title="China extends a suspension of selected gallium and germanium export restrictions",
        snippet="Beijing extended its suspension of export curbs on gallium and germanium.",
    )
    sig = res["signal"]
    cg = sig["claim_grounding"]
    assert res["article"]["original_url_resolved"] is False
    assert cg["event_polarity"] == "mitigating"
    assert cg["rubric_parameters_are_model_assumptions"] is True
    assert sig["is_disruption"] is False
    assert sig["propagation_status"] == "suppressed_non_disruptive"
    assert res["sim"]["risk_score"] == 0.0
    assert res["sim"]["risk_label"] == "LOW"
    assert res["sim"]["risk_state"] == "suppressed_signal"
    assert res["sim"]["confirmed_alert_eligible"] is False
    assert res["sim"]["confirmed_disruption_count_eligible"] is False
    attr = res["pcar"]["pcar_attribution"]
    assert attr["event_attributable_pcar_eligible"] is False
    assert attr["event_attributable_pcar_95_crore"] is None
    assert attr["incremental_pcar_95_crore"] == 0.0
    assert attr["baseline_pcar_95_crore"] > 0.0
    assert attr["pcar_attribution_status"] == "not_established_suppressed_signal"


def test_scenario_b_observed_adverse_propagates_high_risk():
    res = _run_e2e_api_pipeline(
        title="China restricts gallium and germanium exports, sparking chip shortage fears in India",
        snippet="Export controls on gallium and germanium took effect today.",
    )
    sig = res["signal"]
    cg = sig["claim_grounding"]
    assert res["article"]["original_url_resolved"] is False
    assert cg["event_polarity"] == "adverse"
    assert cg["occurrence_type"] == "observed"
    assert cg["counterverse_scope_relevance"] == "India direct"
    assert sig["is_disruption"] is True
    assert sig["propagation_status"] == "confirmed_observed_disruption"
    assert res["sim"]["risk_score"] >= 0.60
    assert res["sim"]["risk_label"] == "HIGH"
    assert res["sim"]["risk_state"] == "confirmed_observed_disruption"
    assert res["sim"]["confirmed_alert_eligible"] is True
    assert res["sim"]["confirmed_disruption_count_eligible"] is True
    assert res["pcar"]["pcar_95_crore"] > 0.0
    attr = res["pcar"]["pcar_attribution"]
    assert attr["event_attributable_pcar_eligible"] is True
    assert attr["incremental_pcar_95_crore"] > 0.0
    assert attr["event_attributable_pcar_95_crore"] == attr["incremental_pcar_95_crore"]
    assert attr["pcar_attribution_status"] == "confirmed_incremental_exposure"


def test_scenario_c_potential_disruption_flagged_for_confirmation():
    res = _run_e2e_api_pipeline(
        title="Red Sea shipping disruption could threaten Indian automotive ECU imports",
        snippet="Analysts warn shipping delays may escalate if attacks resume.",
        publisher="Bloomberg",
    )
    sig = res["signal"]
    cg = sig["claim_grounding"]
    assert cg["event_polarity"] == "adverse"
    assert cg["occurrence_type"] == "potential"
    assert cg["counterverse_scope_relevance"] == "India direct"
    assert sig["is_disruption"] is True
    assert sig["requires_human_confirmation"] is True
    assert sig["propagation_status"] == "potential_what_if_unconfirmed"
    assert res["sim"]["risk_score"] >= 0.60
    assert res["sim"]["risk_state"] == "potential_scenario"
    assert res["sim"]["confirmed_alert_eligible"] is False
    assert res["sim"]["confirmed_disruption_count_eligible"] is False
    assert res["sim"]["requires_human_confirmation"] is True
    attr = res["pcar"]["pcar_attribution"]
    assert attr["event_attributable_pcar_eligible"] is False
    assert attr["event_attributable_pcar_95_crore"] is None
    assert attr["pcar_attribution_status"] == "conditional_potential_scenario"


def test_scenario_d_unrelated_market_overview_suppressed():
    res = _run_e2e_api_pipeline(
        title="Semiconductor market overview 2026: US consumer PC demand trends",
        snippet="US consumer laptop demand stabilized in Q3 2026.",
        publisher="MarketWatch",
    )
    sig = res["signal"]
    cg = sig["claim_grounding"]
    assert cg["event_polarity"] == "neutral"
    assert cg["counterverse_scope_relevance"] == "Outside scope"
    assert sig["is_disruption"] is False
    assert sig["outside_counterverse_scope"] is True
    assert sig["propagation_status"] in ("suppressed_non_disruptive", "suppressed_outside_scope")
    assert res["sim"]["risk_score"] == 0.0
    assert res["sim"]["risk_label"] == "LOW"
    assert res["sim"]["risk_state"] == "suppressed_signal"
    assert res["sim"]["confirmed_alert_eligible"] is False
    attr = res["pcar"]["pcar_attribution"]
    assert attr["event_attributable_pcar_eligible"] is False
    assert attr["event_attributable_pcar_95_crore"] is None


def test_scenario_e_contradictory_numeric_increase_suppressed():
    res = _run_e2e_api_pipeline(
        title="Semiconductor production increased by 42% across Asian foundries in Q3",
        snippet="Foundry output jumped 42% year-on-year.",
        publisher="Nikkei Asia",
    )
    sig = res["signal"]
    cg = sig["claim_grounding"]
    assert cg["claim_grounding_verified"] is False
    assert cg["observed_numeric_supply_reduction_pct"] is None
    assert any(
        c.get("rejection_reason") == "numeric_context_mismatch_increase_vs_disruption"
        for c in cg.get("claims", [])
    )
    assert sig["is_disruption"] is False
    assert sig["propagation_status"] == "suppressed_contradictory_numeric"
    assert res["sim"]["risk_score"] == 0.0
    assert res["sim"]["risk_label"] == "LOW"
    assert res["sim"]["risk_state"] == "suppressed_signal"
    assert res["sim"]["confirmed_alert_eligible"] is False
    attr = res["pcar"]["pcar_attribution"]
    assert attr["event_attributable_pcar_eligible"] is False
    assert attr["event_attributable_pcar_95_crore"] is None


def test_potential_and_suppressed_scenarios_never_fire_confirmed_alerts(monkeypatch):
    from api.main import _SENT_ALERT_KEYS, register_trusted_article_record

    _SENT_ALERT_KEYS.clear()
    monkeypatch.setenv("COUNTERVERSE_ALERTS_ENABLED", "true")

    with patch("api.main.alert_slack", return_value=True) as mock_slack, \
         patch("api.main.alert_teams", return_value=True) as mock_teams:
        # Scenario C (Potential HIGH risk) must NOT trigger confirmed alert
        r_pot = client.post(
            "/api/v1/analyze-headline",
            json={"headline": "Red Sea shipping disruption could threaten Indian automotive ECU imports", "engine": "fast"},
        )
        assert r_pot.status_code == 200
        assert r_pot.json()["risk_state"] == "potential_scenario"
        assert r_pot.json()["confirmed_alert_eligible"] is False
        assert not mock_slack.called
        assert not mock_teams.called

        # Scenario A (Mitigating) must NOT trigger confirmed alert
        r_mit = client.post(
            "/api/v1/analyze-headline",
            json={"headline": "China extends a suspension of selected gallium and germanium export restrictions", "engine": "fast"},
        )
        assert r_mit.status_code == 200
        assert r_mit.json()["risk_state"] == "suppressed_signal"
        assert not mock_slack.called

        # Unconfirmed raw text for Scenario B must NOT trigger confirmed alert
        hl_b = "China restricts gallium and germanium exports, sparking chip shortage fears in India"
        r_unconf = client.post(
            "/api/v1/analyze-headline",
            json={"headline": hl_b, "engine": "fast"},
        )
        assert r_unconf.status_code == 200
        assert r_unconf.json()["confirmed_alert_eligible"] is False
        assert not mock_slack.called

        # Scenario B with human_officer_confirmed provenance MUST trigger confirmed alert
        prov_b = register_trusted_article_record(
            title=hl_b,
            source_type="human_officer_confirmed",
            independently_corroborated=True,
            confirmed_by="officer",
        )
        r_obs = client.post(
            "/api/v1/analyze-headline",
            json={"headline": hl_b, "engine": "fast", "trusted_provenance_id": prov_b},
        )
        assert r_obs.status_code == 200
        assert r_obs.json()["risk_state"] == "confirmed_observed_disruption"
        assert r_obs.json()["confirmed_alert_eligible"] is True
        assert mock_slack.called
        assert mock_teams.called


def test_direct_pcar_omitted_and_spoofed_risk_state_blocked():
    # 1. Omitted risk_state with risk_score=0.748 -> unconfirmed_standalone_scenario
    r_omitted = client.post(
        "/api/v1/pcar/calculate",
        json={"company": "Maruti Suzuki", "risk_score": 0.748, "mc_samples": 10000, "calculation_mode": "SCENARIO"},
    )
    assert r_omitted.status_code == 200
    a_omitted = r_omitted.json()["pcar_attribution"]
    assert a_omitted["risk_state"] == "unconfirmed_standalone_scenario"
    assert a_omitted["event_attributable_pcar_eligible"] is False
    assert a_omitted["event_attributable_pcar_95_crore"] is None
    assert a_omitted["scenario_pcar_95_crore"] > 0.0

    # 2. Caller-supplied confirmed_observed_disruption + signal_confirmed_observed=True without server validated_signal_id is downgraded
    r_spoof = client.post(
        "/api/v1/pcar/calculate",
        json={
            "company": "Maruti Suzuki",
            "risk_score": 0.748,
            "risk_state": "confirmed_observed_disruption",
            "signal_confirmed_observed": True,
            "validated_signal_id": "forged-client-id-123",
            "mc_samples": 10000,
        },
    )
    assert r_spoof.status_code == 200
    a_spoof = r_spoof.json()["pcar_attribution"]
    assert a_spoof["risk_state"] == "unconfirmed_standalone_scenario"
    assert a_spoof["event_attributable_pcar_eligible"] is False
    assert a_spoof["event_attributable_pcar_95_crore"] is None

    # 3. Explicit unconfirmed_standalone_scenario, potential_scenario, suppressed_signal
    for state, expected_status in [
        ("unconfirmed_standalone_scenario", "standalone_conditional_scenario"),
        ("potential_scenario", "conditional_potential_scenario"),
        ("suppressed_signal", "not_established_suppressed_signal"),
    ]:
        r_state = client.post(
            "/api/v1/pcar/calculate",
            json={"company": "Maruti Suzuki", "risk_score": 0.65, "risk_state": state, "mc_samples": 10000, "calculation_mode": "SCENARIO"},
        )
        assert r_state.status_code == 200
        a_state = r_state.json()["pcar_attribution"]
        assert a_state["risk_state"] == state
        assert a_state["pcar_attribution_status"] == expected_status
        assert a_state["event_attributable_pcar_eligible"] is False
        assert a_state["event_attributable_pcar_95_crore"] is None

    # 4. Standalone slider (/api/v1/simulate-risk) compatibility
    r_slider = client.post(
        "/api/v1/simulate-risk",
        json={"event_type": "supply_disruption", "severity": 3, "duration_days": 30, "mc_samples": 10000, "random_seed": 42},
    )
    assert r_slider.status_code == 200


def test_custom_bom_attribution_disclosure():
    r_bom = client.post(
        "/api/v1/calculate-custom-bom",
        json={
            "company_name": "Test Auto OEM",
            "components": [{"component_name": "Microcontrollers", "hs_code": "8542", "annual_spend_crore": 500.0}],
            "risk_score": 0.65,
            "mc_samples": 10000,
        },
    )
    assert r_bom.status_code == 200
    data = r_bom.json()
    assert data["pcar_95_crore"] > 0.0
    attr = data["pcar_attribution"]
    assert attr["risk_state"] == "unconfirmed_standalone_scenario"
    assert attr["event_attributable_pcar_eligible"] is False
    assert attr["event_attributable_pcar_95_crore"] is None
    assert "Event Attribution Not Available" in attr["pcar_attribution_label"]


def test_generate_report_discloses_all_risk_states():
    from api.main import register_trusted_article_record
    from src.module_i_report import generate_report

    # Confirmed observed (only with human_officer_confirmed provenance)
    hl_conf = "China restricts gallium and germanium exports, sparking chip shortage fears in India"
    prov_conf = register_trusted_article_record(
        title=hl_conf,
        source_type="human_officer_confirmed",
        independently_corroborated=True,
        confirmed_by="officer",
    )
    r_conf = client.post(
        "/api/v1/generate-report",
        json={"headline": hl_conf, "oem": "Maruti Suzuki", "engine": "fast", "mc_samples": 10000, "trusted_provenance_id": prov_conf},
    )
    assert r_conf.status_code == 200
    d_conf = r_conf.json()
    assert d_conf["risk_state"] == "confirmed_observed_disruption"
    assert d_conf["confirmed_alert_eligible"] is True
    assert "CONFIRMED OBSERVED DISRUPTION" in d_conf["explanation"]

    # Potential scenario
    r_pot = client.post(
        "/api/v1/generate-report",
        json={"headline": "Red Sea shipping disruption could threaten Indian automotive ECU imports", "oem": "Maruti Suzuki", "engine": "fast", "mc_samples": 10000},
    )
    assert r_pot.status_code == 200
    d_pot = r_pot.json()
    assert d_pot["risk_state"] == "potential_scenario"
    assert d_pot["requires_human_confirmation"] is True
    assert d_pot["confirmed_alert_eligible"] is False
    assert "POTENTIAL SCENARIO" in d_pot["explanation"]
    assert d_pot["pcar_attribution"]["event_attributable_pcar_eligible"] is False

    # Suppressed signal
    r_sup = client.post(
        "/api/v1/generate-report",
        json={"headline": "China extends a suspension of selected gallium and germanium export restrictions", "oem": "Maruti Suzuki", "engine": "fast", "mc_samples": 10000},
    )
    assert r_sup.status_code == 200
    d_sup = r_sup.json()
    assert d_sup["risk_state"] == "suppressed_signal"
    assert d_sup["confirmed_alert_eligible"] is False
    assert "SUPPRESSED SIGNAL" in d_sup["explanation"]
    assert "Not Established" in d_sup["estimated_impact"]

    # Standalone what-if report
    rep_standalone = generate_report({"headline": "Standalone slider test", "target_oem": "Maruti Suzuki", "risk_score": 0.65})
    assert rep_standalone["data"]["risk"]["risk_state"] == "unconfirmed_standalone_scenario"
    assert "STANDALONE WHAT-IF SCENARIO" in rep_standalone["explanation"]


def _extract_pdf_text(report_url: str) -> str:
    import re
    pdf_path = _PROJECT_ROOT / report_url.lstrip("/")
    raw = pdf_path.read_bytes().decode("latin1", errors="ignore")
    chunks = re.findall(r"\(((?:\\.|[^\\()])*)\)\s*Tj", raw)
    return " ".join(c.replace(r"\(", "(").replace(r"\)", ")").replace(r"\\", "\\") for c in chunks)


def test_generated_pdf_bytes_contain_risk_state_and_attribution_text():
    from src.module_i_report import generate_report

    # A. Confirmed observed (requires human_officer_confirmed provenance)
    from api.main import register_trusted_article_record
    hl_conf = "China restricts gallium and germanium exports, sparking chip shortage fears in India"
    prov_conf = register_trusted_article_record(
        title=hl_conf,
        source_type="human_officer_confirmed",
        independently_corroborated=True,
        confirmed_by="officer",
    )
    r_conf = client.post(
        "/api/v1/generate-report",
        json={"headline": hl_conf, "oem": "Maruti Suzuki", "engine": "fast", "mc_samples": 10000, "trusted_provenance_id": prov_conf, "calculation_mode": "SCENARIO"},
    ).json()
    pdf_conf = _extract_pdf_text(r_conf["report_url"])
    assert "CONFIRMED OBSERVED DISRUPTION" in pdf_conf
    assert "Event-Attributable P95 PCaR" in pdf_conf
    assert "confirmed_incremental_exposure" in pdf_conf

    # B. Potential scenario
    r_pot = client.post(
        "/api/v1/generate-report",
        json={"headline": "Red Sea shipping disruption could threaten Indian automotive ECU imports", "oem": "Maruti Suzuki", "engine": "fast", "mc_samples": 10000, "calculation_mode": "SCENARIO"},
    ).json()
    pdf_pot = _extract_pdf_text(r_pot["report_url"])
    assert "POTENTIAL SCENARIO - CONFIRMATION REQUIRED" in pdf_pot
    assert "conditional_potential_scenario" in pdf_pot
    assert "Not Established" in pdf_pot
    assert "Confirmed incident summary inclusion: False" in pdf_pot

    # C. Suppressed signal
    r_sup = client.post(
        "/api/v1/generate-report",
        json={"headline": "China extends a suspension of selected gallium and germanium export restrictions", "oem": "Maruti Suzuki", "engine": "fast", "mc_samples": 10000, "calculation_mode": "SCENARIO"},
    ).json()
    pdf_sup = _extract_pdf_text(r_sup["report_url"])
    assert "SUPPRESSED SIGNAL - NO CONFIRMED DISRUPTION" in pdf_sup
    assert "not_established_suppressed_signal" in pdf_sup
    assert "Not Established" in pdf_sup
    assert "Confirmed incident summary inclusion: False" in pdf_sup

    # D. Standalone what-if
    rep_s = generate_report({"headline": "Standalone slider test", "target_oem": "Maruti Suzuki", "risk_score": 0.65})
    pdf_s = _extract_pdf_text(rep_s["report_url"])
    assert "STANDALONE WHAT-IF SCENARIO - NOT A VERIFIED NEWS EVENT" in pdf_s
    assert "Not Established" in pdf_s


def test_token_binding_replay_expiry_and_caller_fabrication_blocked():
    import time
    from api.main import _VALIDATED_SIGNAL_REGISTRY, register_trusted_article_record

    hl = "China restricts gallium and germanium exports, sparking chip shortage fears in India"
    prov_rss = register_trusted_article_record(
        title=hl,
        source_type="server_ingested_rss_gdelt",
        independently_corroborated=False,
    )
    prov_id = register_trusted_article_record(
        title=hl,
        source_type="human_officer_confirmed",
        independently_corroborated=True,
        confirmed_by="officer",
    )

    # 0. RSS ingestion alone CANNOT authorize confirmed_observed_disruption or validated_signal_id
    sig_rss = client.post(
        "/api/v1/signal",
        json={"headline": hl, "engine": "fast", "trusted_provenance_id": prov_rss},
    ).json()
    assert sig_rss["signal_provenance"] == "server_ingested_rss_gdelt"
    sim_rss = client.post(
        "/api/v1/simulate",
        json={"signal": {**sig_rss["signal"], "headline": hl}, "company": "Maruti Suzuki", "trusted_provenance_id": prov_rss},
    ).json()
    assert sim_rss["provenance_verified"] is False
    assert sim_rss["validated_signal_id"] is None
    assert sim_rss["confirmed_alert_eligible"] is False
    assert sim_rss["requires_human_confirmation"] is True
    assert sim_rss["pcar_attribution"]["event_attributable_pcar_eligible"] is False

    # 0b. /api/v1/signal/confirm rejects ineligible potential/mitigating/outside-scope signals
    for bad_hl in [
        "Red Sea shipping disruption could threaten Indian automotive ECU imports",
        "China extends a suspension of selected gallium and germanium export restrictions",
        "Semiconductor market overview 2026: US consumer PC demand trends",
    ]:
        r_bad_confirm = client.post("/api/v1/signal/confirm", json={"headline": bad_hl})
        assert r_bad_confirm.status_code == 400

    # 0c. /api/v1/signal/confirm succeeds for eligible adverse observed in-scope signal
    r_ok_confirm = client.post(
        "/api/v1/signal/confirm",
        json={"headline": hl, "source_evidence": "https://reuters.example/verified-doc"},
    )
    assert r_ok_confirm.status_code == 200
    assert r_ok_confirm.json()["signal_provenance"] == "human_officer_confirmed"
    assert r_ok_confirm.json()["confirmed_by"]
    assert r_ok_confirm.json()["confirmation_timestamp"]

    # 1. Fabricated caller-submitted signal WITHOUT trusted_provenance_id cannot mint a validated_signal_id
    sig_caller = client.post("/api/v1/signal", json={"headline": hl, "engine": "fast"}).json()
    assert sig_caller["signal_provenance"] == "caller_supplied_text"
    assert sig_caller["trusted_provenance_id"] is None
    sim_caller = client.post(
        "/api/v1/simulate",
        json={"signal": sig_caller["signal"], "company": "Maruti Suzuki"},
    ).json()
    assert sim_caller["provenance_verified"] is False
    assert sim_caller["validated_signal_id"] is None

    # 2. Trusted signal mints a token bound to Maruti Suzuki, mc_samples=10000, random_seed=42, and hl
    sig_trusted = client.post(
        "/api/v1/signal",
        json={"headline": hl, "engine": "fast", "trusted_provenance_id": prov_id},
    ).json()
    assert sig_trusted["signal_provenance"] == "human_officer_confirmed"
    sim_trusted = client.post(
        "/api/v1/simulate",
        json={
            "signal": {**sig_trusted["signal"], "headline": hl},
            "company": "Maruti Suzuki",
            "mc_samples": 10000,
            "trusted_provenance_id": prov_id,
        },
    ).json()
    tok = sim_trusted["validated_signal_id"]
    assert tok is not None
    rscore = sim_trusted["risk_score"]

    # 2a. Cross-company reuse blocked (Maruti Suzuki token used for Tata Motors)
    r_cross_co = client.post(
        "/api/v1/pcar/calculate",
        json={
            "company": "Tata Motors",
            "risk_score": rscore,
            "risk_state": "confirmed_observed_disruption",
            "validated_signal_id": tok,
            "headline": hl,
            "mc_samples": 10000,
        },
    ).json()
    assert r_cross_co["pcar_attribution"]["event_attributable_pcar_eligible"] is False
    assert r_cross_co["pcar_attribution"]["risk_state"] == "unconfirmed_standalone_scenario"

    # 2b. Cross-event reuse blocked (different headline with same risk_score)
    r_cross_ev = client.post(
        "/api/v1/pcar/calculate",
        json={
            "company": "Maruti Suzuki",
            "risk_score": rscore,
            "risk_state": "confirmed_observed_disruption",
            "validated_signal_id": tok,
            "headline": "Different fabricated event headline with identical score",
            "mc_samples": 10000,
        },
    ).json()
    assert r_cross_ev["pcar_attribution"]["event_attributable_pcar_eligible"] is False

    # 2c. Cross-BOM / parameter reuse blocked (custom_baseline_crore or mc_samples mismatch)
    r_cross_bom = client.post(
        "/api/v1/pcar/calculate",
        json={
            "company": "Maruti Suzuki",
            "risk_score": rscore,
            "risk_state": "confirmed_observed_disruption",
            "validated_signal_id": tok,
            "headline": hl,
            "custom_baseline_crore": 9999.0,
            "mc_samples": 10000,
        },
    ).json()
    assert r_cross_bom["pcar_attribution"]["event_attributable_pcar_eligible"] is False

    # 2c-2. Altered random_seed or bom_components mismatch rejected
    r_cross_seed = client.post(
        "/api/v1/pcar/calculate",
        json={
            "company": "Maruti Suzuki",
            "risk_score": rscore,
            "risk_state": "confirmed_observed_disruption",
            "validated_signal_id": tok,
            "headline": hl,
            "random_seed": 99,
            "mc_samples": 10000,
        },
    ).json()
    assert r_cross_seed["pcar_attribution"]["event_attributable_pcar_eligible"] is False

    r_cross_comp = client.post(
        "/api/v1/pcar/calculate",
        json={
            "company": "Maruti Suzuki",
            "risk_score": rscore,
            "risk_state": "confirmed_observed_disruption",
            "validated_signal_id": tok,
            "headline": hl,
            "bom_components": [{"component_name": "ECU", "hs_code": "8542", "annual_spend_crore": 100.0}],
            "mc_samples": 10000,
        },
    ).json()
    assert r_cross_comp["pcar_attribution"]["event_attributable_pcar_eligible"] is False

    # 2d. Expired token is rejected
    _VALIDATED_SIGNAL_REGISTRY[tok]["expires_at"] = time.time() - 5.0
    r_expired = client.post(
        "/api/v1/pcar/calculate",
        json={
            "company": "Maruti Suzuki",
            "risk_score": rscore,
            "risk_state": "confirmed_observed_disruption",
            "validated_signal_id": tok,
            "headline": hl,
            "mc_samples": 10000,
        },
    ).json()
    assert r_expired["pcar_attribution"]["event_attributable_pcar_eligible"] is False

    # 2e. Valid unexpired token succeeds once, then replay is rejected
    _VALIDATED_SIGNAL_REGISTRY[tok]["expires_at"] = time.time() + 600.0
    r_valid = client.post(
        "/api/v1/pcar/calculate",
        json={
            "company": "Maruti Suzuki",
            "risk_score": rscore,
            "risk_state": "confirmed_observed_disruption",
            "validated_signal_id": tok,
            "headline": hl,
            "mc_samples": 10000,
            "calculation_mode": "SCENARIO",
        },
    ).json()
    assert r_valid["pcar_attribution"]["event_attributable_pcar_eligible"] is True
    assert r_valid["pcar_attribution"]["risk_state"] == "confirmed_observed_disruption"

    # Replay with same consumed token must fail
    r_replay = client.post(
        "/api/v1/pcar/calculate",
        json={
            "company": "Maruti Suzuki",
            "risk_score": rscore,
            "risk_state": "confirmed_observed_disruption",
            "validated_signal_id": tok,
            "headline": hl,
            "mc_samples": 10000,
            "calculation_mode": "SCENARIO",
        },
    ).json()
    assert r_replay["pcar_attribution"]["event_attributable_pcar_eligible"] is False
    assert r_replay["pcar_attribution"]["risk_state"] == "unconfirmed_standalone_scenario"


def test_default_maruti_pcar_unavailable_and_pdf_disclosure():
    """Default Maruti PCaR without SCENARIO or CUSTOM_BOM must be UNAVAILABLE (never ₹3,392.69 Cr)."""
    resp = client.post(
        "/api/v1/pcar/calculate",
        json={"company": "Maruti Suzuki", "risk_score": 0.748, "mc_samples": 1000},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["pcar_mode"] == "UNAVAILABLE"
    assert body["evidence_status"] == "UNAVAILABLE"
    assert body["allocation_status"] == "MARUTI_SPECIFIC_ALLOCATION_UNAVAILABLE"
    assert body["national_import_label"] == "INDIA_WIDE_IMPORT_EXPOSURE"
    assert body["effective_base_crore"] is None
    assert body["mean_loss_crore"] is None
    assert body["pcar_95_crore"] is None
    assert body["pcar_99_crore"] is None
    assert body["pcar_attribution"]["pcar_attribution_status"] == "unavailable_missing_oem_allocation"

    # Default PDF must disclose MARUTI_SPECIFIC_ALLOCATION_UNAVAILABLE and INDIA-WIDE IMPORT EXPOSURE
    rpt = client.post(
        "/api/v1/generate-report",
        json={
            "headline": "China restricts gallium and germanium exports, sparking chip shortage fears in India",
            "oem": "Maruti Suzuki",
            "engine": "fast",
            "mc_samples": 1000,
        },
    ).json()
    pdf_txt = _extract_pdf_text(rpt["report_url"])
    assert "MARUTI_SPECIFIC_ALLOCATION_UNAVAILABLE" in pdf_txt
    assert "INDIA-WIDE IMPORT EXPOSURE" in pdf_txt
    assert "3,392.69" not in pdf_txt
