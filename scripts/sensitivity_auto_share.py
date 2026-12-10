"""Auto Sector Share Sensitivity Analysis (10% / 16% / 25%) across target OEMs."""

import json
import sys
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from src.config import settings
from src.module_c_causal import simulate_causal_impact
from src.module_d_mc import run_monte_carlo
from src.module_e_pcar import (
    AUTO_SECTOR_SHARE_SOURCE,
    DEFAULT_COMTRADE_HS8542_BASELINE_CRORE,
    SUPPORTED_OEM_COMPANIES,
    calculate_pcar,
)


def run_auto_share_sensitivity() -> dict:
    shares = {
        "low": float(getattr(settings, "auto_sector_share_low", 0.10)),
        "default": float(getattr(settings, "auto_sector_share", 0.16)),
        "high": float(getattr(settings, "auto_sector_share_high", 0.25)),
    }
    probs = simulate_causal_impact({
        "is_disruption": True,
        "severity": 3,
        "duration_days": 90,
        "affected_node": "Semiconductor Fab",
    })
    mc = run_monte_carlo(probs, n_samples=10000, random_seed=42)

    oems = {}
    for oem in SUPPORTED_OEM_COMPANIES:
        oem_rows = {}
        for label, share_val in shares.items():
            res = calculate_pcar(
                mc,
                baseline_revenue_crore=DEFAULT_COMTRADE_HS8542_BASELINE_CRORE,
                company_name=oem,
                random_seed=42,
                auto_sector_share=share_val,
                calculation_mode="SCENARIO",
            )
            oem_rows[label] = {
                "auto_sector_share": share_val,
                "effective_base_crore": round(res["effective_base_crore"], 2),
                "mean_loss_crore": round(res["mean_loss_crore"], 2),
                "pcar_95_crore": round(res["pcar_95_crore"], 2),
            }
        oems[oem] = oem_rows

    return {
        "metadata": {
            "hs8542_baseline_crore": DEFAULT_COMTRADE_HS8542_BASELINE_CRORE,
            "mc_n_samples": 10000,
            "mc_seed": 42,
            "shares": shares,
            "source": AUTO_SECTOR_SHARE_SOURCE,
            "note": "Auto share is a sourced sector-level assumption, not OEM-level BOM data; DR and auto share are both assumptions and compound.",
        },
        "oems": oems,
    }


if __name__ == "__main__":
    output = run_auto_share_sensitivity()
    out_path = _PROJECT_ROOT / "data" / "sensitivity_auto_share_results.json"
    out_path.write_text(json.dumps(output, indent=2), encoding="utf-8")
    print(f"Wrote {out_path}")
    print(json.dumps(output["oems"]["Maruti Suzuki"], indent=2))
