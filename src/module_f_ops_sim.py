# -*- coding: utf-8 -*-
"""
Module F: Deterministic Operational Inventory, Capacity-Constrained Alternative Sourcing,
Lead-Time Arrival Scheduling, BOM Bottleneck, and Null-Safe Financial Exposure Simulator.

Design Principles:
------------------
1. Pure, deterministic, FastAPI-independent business logic using Decimal arithmetic.
2. Complements CounterVerse's probabilistic Monte Carlo (Module D) and PCaR (Module E)
   without replacing or mutating them.
3. Enforces strict inventory conservation on every simulated day:
     opening_inventory_t + arrivals_t - consumed_t == closing_inventory_t
4. Enforces shared spare capacity constraints across alternative suppliers (no phantom supply).
5. Enforces lead-time-aware arrival scheduling:
     arrival_day = dispatch_day + lead_time_days
6. Prevents same-day BOM double-counting via daily bottlenecking across co-required parts.
7. Enforces strict financial null safety: returns None (null) rather than fabricating 0
   or guessing values when unit costs or verified daily OEM revenue are absent.
"""

from __future__ import annotations

import uuid
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, model_validator


INR_PER_CRORE = Decimal("10000000")
_QTY_QUANT = Decimal("0.000001")
_MONEY_QUANT = Decimal("0.0001")


def _d(val: Any) -> Decimal:
    """Convert numeric input to Decimal via string to avoid float representation drift."""
    if isinstance(val, Decimal):
        return val
    return Decimal(str(val))


def _q_qty(val: Decimal) -> Decimal:
    return val.quantize(_QTY_QUANT, rounding=ROUND_HALF_UP)


def _f(val: Decimal, places: int = 4) -> float:
    q = Decimal(10) ** -places
    return float(val.quantize(q, rounding=ROUND_HALF_UP))


# ════════════════════════════════════════════════════════════════
# PYDANTIC REQUEST SCHEMAS
# ════════════════════════════════════════════════════════════════


class InTransitShipmentInput(BaseModel):
    """Scheduled in-transit shipment arriving on a specific simulation day."""

    shipment_id: str = Field(..., min_length=1, max_length=80)
    quantity_units: Decimal = Field(..., ge=Decimal("0"), le=Decimal("10000000"))
    arrival_day: int = Field(..., ge=1, le=365)


class OperationalComponentInput(BaseModel):
    """Component-level operational inventory, demand, and cost provenance."""

    component_id: str = Field(..., min_length=1, max_length=64)
    component_name: str = Field(..., min_length=1, max_length=120)
    opening_inventory_units: Decimal = Field(..., ge=Decimal("0"), le=Decimal("100000000"))
    daily_demand_units: Decimal = Field(..., ge=Decimal("0"), le=Decimal("10000000"))
    baseline_daily_supply_units: Decimal = Field(
        ...,
        ge=Decimal("0"),
        le=Decimal("10000000"),
        description="Scheduled daily replenishment excluding initial_in_transit_shipments.",
    )
    affected_supply_share: Decimal = Field(..., ge=Decimal("0"), le=Decimal("1"))
    initial_in_transit_shipments: List[InTransitShipmentInput] = Field(
        default_factory=list, max_length=50
    )
    unit_cost_inr: Optional[Decimal] = Field(
        default=None, ge=Decimal("0"), le=Decimal("1000000000")
    )
    unit_cost_verified: bool = Field(
        default=False,
        description="Must be True for unit_cost_inr to be used in component value exposure.",
    )


class AlternativeSupplierInput(BaseModel):
    """Alternative supplier with shared spare daily capacity."""

    supplier_id: str = Field(..., min_length=1, max_length=64)
    supplier_name: Optional[str] = Field(default=None, max_length=120)
    spare_daily_capacity_units: Optional[Decimal] = Field(
        default=None, ge=Decimal("0"), le=Decimal("10000000")
    )
    capacity_verified: bool = Field(
        default=True,
        description="If False or spare_daily_capacity_units is None, available capacity is 0.",
    )


class AlternativeAllocationInput(BaseModel):
    """Requested daily alternative sourcing allocation for a component from a supplier."""

    supplier_id: str = Field(..., min_length=1, max_length=64)
    component_id: str = Field(..., min_length=1, max_length=64)
    requested_daily_units: Decimal = Field(..., ge=Decimal("0"), le=Decimal("10000000"))
    lead_time_days: int = Field(..., ge=0, le=60)
    start_day: int = Field(default=1, ge=1, le=60)
    end_day: Optional[int] = Field(default=None, ge=1, le=60)
    lead_time_source: str = Field(
        default="caller_supplied_assumption",
        max_length=120,
        description="Provenance label for lead_time_days.",
    )


class BOMItemOperationalInput(BaseModel):
    """Unit-level BOM requirement for a single vehicle program."""

    component_id: str = Field(..., min_length=1, max_length=64)
    units_per_vehicle: Decimal = Field(..., gt=Decimal("0"), le=Decimal("10000"))


class VehicleProgramBOMInput(BaseModel):
    """Single vehicle program BOM for daily bottleneck and OEM revenue-at-risk analysis."""

    vehicle_program_id: str = Field(..., min_length=1, max_length=64)
    vehicle_program_name: str = Field(..., min_length=1, max_length=120)
    planned_daily_vehicle_units: Decimal = Field(..., gt=Decimal("0"), le=Decimal("100000"))
    daily_oem_revenue_crore: Optional[Decimal] = Field(
        default=None, ge=Decimal("0"), le=Decimal("100000")
    )
    daily_oem_revenue_verified: bool = Field(
        default=False,
        description="Must be True for oem_revenue_at_risk_crore to be computed.",
    )
    bom_items: List[BOMItemOperationalInput] = Field(..., min_length=1, max_length=50)


class OperationalSimulationRequest(BaseModel):
    """Validated input contract for deterministic operational inventory simulation."""

    horizon_days: int = Field(default=30, ge=1, le=60)
    disruption_duration_days: int = Field(default=14, ge=0, le=60)
    supply_reduction_pct: Decimal = Field(default=Decimal("50"), ge=Decimal("0"), le=Decimal("100"))
    event_id: Optional[str] = Field(default=None, max_length=80)
    event_description: Optional[str] = Field(default=None, max_length=500)
    source_event_reference: Optional[Dict[str, Any]] = None
    assumptions_mode: Literal["caller_supplied", "illustrative_corridor_default"] = Field(
        default="caller_supplied"
    )
    components: List[OperationalComponentInput] = Field(..., min_length=1, max_length=50)
    alternative_suppliers: List[AlternativeSupplierInput] = Field(
        default_factory=list, max_length=50
    )
    alternative_allocations: List[AlternativeAllocationInput] = Field(
        default_factory=list, max_length=100
    )
    vehicle_program_bom: Optional[VehicleProgramBOMInput] = None
    pcar_context: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Optional reference PCaR summary from Module E; never mutated or added to operational metrics.",
    )

    @model_validator(mode="after")
    def validate_cross_fields(self) -> "OperationalSimulationRequest":
        if self.disruption_duration_days > self.horizon_days:
            raise ValueError(
                f"disruption_duration_days ({self.disruption_duration_days}) cannot exceed horizon_days ({self.horizon_days})."
            )

        comp_ids = [c.component_id for c in self.components]
        if len(comp_ids) != len(set(comp_ids)):
            raise ValueError("Duplicate component_id values are not allowed in components.")
        comp_map = {c.component_id: c for c in self.components}

        sup_ids = [s.supplier_id for s in self.alternative_suppliers]
        if len(sup_ids) != len(set(sup_ids)):
            raise ValueError("Duplicate supplier_id values are not allowed in alternative_suppliers.")
        sup_set = set(sup_ids)

        for alloc in self.alternative_allocations:
            if alloc.component_id not in comp_map:
                raise ValueError(
                    f"Alternative allocation references unknown component_id '{alloc.component_id}'."
                )
            if alloc.supplier_id not in sup_set:
                raise ValueError(
                    f"Alternative allocation references unknown supplier_id '{alloc.supplier_id}'."
                )
            if alloc.end_day is not None and alloc.end_day < alloc.start_day:
                raise ValueError(
                    f"Alternative allocation end_day ({alloc.end_day}) cannot be before start_day ({alloc.start_day})."
                )

        if self.vehicle_program_bom is not None:
            bom_comp_ids = [b.component_id for b in self.vehicle_program_bom.bom_items]
            if len(bom_comp_ids) != len(set(bom_comp_ids)):
                raise ValueError("Duplicate component_id values in vehicle_program_bom.bom_items.")
            for b in self.vehicle_program_bom.bom_items:
                if b.component_id not in comp_map:
                    raise ValueError(
                        f"BOM item references unknown component_id '{b.component_id}'."
                    )
                expected_demand = (
                    self.vehicle_program_bom.planned_daily_vehicle_units * b.units_per_vehicle
                )
                supplied_demand = comp_map[b.component_id].daily_demand_units
                if supplied_demand != expected_demand:
                    raise ValueError(
                        f"Component '{b.component_id}' daily_demand_units ({supplied_demand}) is inconsistent "
                        f"with BOM requirement ({self.vehicle_program_bom.planned_daily_vehicle_units} * "
                        f"{b.units_per_vehicle} = {expected_demand})."
                    )

        return self


# ════════════════════════════════════════════════════════════════
# CAPACITY-CONSTRAINED ALTERNATIVE SOURCING & LEAD-TIME SCHEDULER
# ════════════════════════════════════════════════════════════════


def _compute_alternative_schedule(
    req: OperationalSimulationRequest,
) -> Dict[str, Any]:
    """
    Deterministically allocates shared alternative supplier spare capacity across
    requested component allocations per dispatch day, then schedules arrivals via:
        arrival_day = dispatch_day + lead_time_days

    Guarantees:
        sum(approved_dispatch_for_supplier_on_day_d) <= verified_spare_daily_capacity
    """
    supplier_map: Dict[str, AlternativeSupplierInput] = {
        s.supplier_id: s for s in req.alternative_suppliers
    }
    arrivals_by_comp_day: Dict[str, Dict[int, Decimal]] = {
        c.component_id: {} for c in req.components
    }
    beyond_horizon_deliveries: List[Dict[str, Any]] = []
    supplier_daily_logs: List[Dict[str, Any]] = []

    # Deterministic ordering of allocations
    indexed_allocs = sorted(
        enumerate(req.alternative_allocations),
        key=lambda pair: (
            pair[1].supplier_id,
            pair[1].component_id,
            pair[1].lead_time_days,
            pair[0],
        ),
    )

    supplier_totals: Dict[str, Dict[str, Decimal]] = {
        s.supplier_id: {
            "requested_total": Decimal("0"),
            "approved_dispatch_total": Decimal("0"),
            "arrived_in_horizon_total": Decimal("0"),
            "scheduled_beyond_horizon_total": Decimal("0"),
        }
        for s in req.alternative_suppliers
    }

    for d in range(1, req.horizon_days + 1):
        for sup_id in sorted(supplier_map.keys()):
            sup = supplier_map[sup_id]
            verified_cap = (
                _d(sup.spare_daily_capacity_units)
                if (sup.capacity_verified and sup.spare_daily_capacity_units is not None and sup.spare_daily_capacity_units > 0)
                else Decimal("0")
            )

            active_allocs = [
                alloc
                for _, alloc in indexed_allocs
                if alloc.supplier_id == sup_id
                and alloc.start_day <= d <= (alloc.end_day if alloc.end_day is not None else req.horizon_days)
                and alloc.requested_daily_units > 0
            ]

            if not active_allocs:
                continue

            total_requested = sum((_d(a.requested_daily_units) for a in active_allocs), Decimal("0"))
            supplier_totals[sup_id]["requested_total"] += total_requested

            if verified_cap <= 0 or total_requested <= 0:
                approved_list = [Decimal("0") for _ in active_allocs]
            elif total_requested <= verified_cap:
                approved_list = [_d(a.requested_daily_units) for a in active_allocs]
            else:
                # Proportional scaling with deterministic remainder clamping
                approved_list = []
                running_sum = Decimal("0")
                for idx, alloc in enumerate(active_allocs):
                    if idx < len(active_allocs) - 1:
                        scaled = _q_qty((_d(alloc.requested_daily_units) * verified_cap) / total_requested)
                        running_sum += scaled
                        approved_list.append(scaled)
                    else:
                        remainder = max(Decimal("0"), verified_cap - running_sum)
                        approved_list.append(remainder)

            total_approved = sum(approved_list, Decimal("0"))
            assert total_approved <= verified_cap + Decimal("0.000001"), (
                f"Capacity invariant violated for {sup_id} on day {d}: {total_approved} > {verified_cap}"
            )

            supplier_totals[sup_id]["approved_dispatch_total"] += total_approved

            for alloc, approved_qty in zip(active_allocs, approved_list):
                arrival_day = d + alloc.lead_time_days
                if approved_qty > 0:
                    if arrival_day <= req.horizon_days:
                        comp_sched = arrivals_by_comp_day[alloc.component_id]
                        comp_sched[arrival_day] = comp_sched.get(arrival_day, Decimal("0")) + approved_qty
                        supplier_totals[sup_id]["arrived_in_horizon_total"] += approved_qty
                    else:
                        supplier_totals[sup_id]["scheduled_beyond_horizon_total"] += approved_qty
                        beyond_horizon_deliveries.append(
                            {
                                "supplier_id": sup_id,
                                "component_id": alloc.component_id,
                                "dispatch_day": d,
                                "arrival_day": arrival_day,
                                "quantity_units": _f(approved_qty),
                                "lead_time_days": alloc.lead_time_days,
                            }
                        )

            supplier_daily_logs.append(
                {
                    "day": d,
                    "supplier_id": sup_id,
                    "verified_spare_daily_capacity_units": _f(verified_cap),
                    "requested_units": _f(total_requested),
                    "approved_dispatch_units": _f(total_approved),
                    "capacity_remaining_units": _f(max(Decimal("0"), verified_cap - total_approved)),
                }
            )

    supplier_summary = [
        {
            "supplier_id": sup_id,
            "capacity_verified": supplier_map[sup_id].capacity_verified,
            "verified_spare_daily_capacity_units": _f(
                _d(supplier_map[sup_id].spare_daily_capacity_units)
                if (supplier_map[sup_id].capacity_verified and supplier_map[sup_id].spare_daily_capacity_units is not None)
                else Decimal("0")
            ),
            "requested_total_units": _f(vals["requested_total"]),
            "approved_dispatch_total_units": _f(vals["approved_dispatch_total"]),
            "arrived_in_horizon_total_units": _f(vals["arrived_in_horizon_total"]),
            "scheduled_beyond_horizon_total_units": _f(vals["scheduled_beyond_horizon_total"]),
        }
        for sup_id, vals in sorted(supplier_totals.items())
    ]

    return {
        "arrivals_by_comp_day": arrivals_by_comp_day,
        "supplier_summary": supplier_summary,
        "supplier_daily_logs": supplier_daily_logs,
        "beyond_horizon_deliveries": beyond_horizon_deliveries,
    }


# ════════════════════════════════════════════════════════════════
# CORE DAY-BY-DAY INVENTORY ENGINE
# ════════════════════════════════════════════════════════════════


def _simulate_component_scenario(
    comp: OperationalComponentInput,
    horizon_days: int,
    disruption_duration_days: int,
    supply_reduction_pct: Decimal,
    alt_arrivals_by_day: Optional[Dict[int, Decimal]] = None,
) -> Dict[str, Any]:
    """
    Runs day-by-day inventory balance for a single component under one scenario.
    Preserves exact Decimal conservation on every day t in [1, horizon_days].
    """
    opening = _d(comp.opening_inventory_units)
    demand = _d(comp.daily_demand_units)
    base_supply = _d(comp.baseline_daily_supply_units)
    share = _d(comp.affected_supply_share)
    reduction_frac = share * (_d(supply_reduction_pct) / Decimal("100"))

    # Group in-transit shipments by arrival day (in horizon vs beyond horizon)
    transit_by_day: Dict[int, Decimal] = {}
    transit_beyond_horizon: List[Dict[str, Any]] = []
    for sh in comp.initial_in_transit_shipments:
        if 1 <= sh.arrival_day <= horizon_days:
            transit_by_day[sh.arrival_day] = transit_by_day.get(sh.arrival_day, Decimal("0")) + _d(sh.quantity_units)
        elif sh.arrival_day > horizon_days:
            transit_beyond_horizon.append(
                {
                    "shipment_id": sh.shipment_id,
                    "arrival_day": sh.arrival_day,
                    "quantity_units": _f(_d(sh.quantity_units)),
                }
            )

    trajectory: List[Dict[str, Any]] = []
    total_demand = Decimal("0")
    total_fulfilled = Decimal("0")
    total_unmet = Decimal("0")
    shortage_days = 0
    first_stockout_day: Optional[int] = None
    min_closing: Optional[Decimal] = None
    max_daily_unmet = Decimal("0")
    all_conserved = True

    for t in range(1, horizon_days + 1):
        if 1 <= t <= disruption_duration_days:
            regular_arrivals = base_supply * (Decimal("1") - reduction_frac)
        else:
            regular_arrivals = base_supply

        transit_arrivals = transit_by_day.get(t, Decimal("0"))
        alt_arrivals = (alt_arrivals_by_day or {}).get(t, Decimal("0"))
        total_arrivals = regular_arrivals + transit_arrivals + alt_arrivals

        available = opening + total_arrivals
        consumed = min(demand, available)
        closing = available - consumed
        unmet = demand - consumed

        # Strict conservation check
        conserved = (opening + total_arrivals - consumed) == closing and closing >= Decimal("0") and unmet >= Decimal("0")
        if not conserved:
            all_conserved = False

        if unmet > Decimal("0"):
            shortage_days += 1
            if first_stockout_day is None:
                first_stockout_day = t
            if unmet > max_daily_unmet:
                max_daily_unmet = unmet

        if min_closing is None or closing < min_closing:
            min_closing = closing

        total_demand += demand
        total_fulfilled += consumed
        total_unmet += unmet

        trajectory.append(
            {
                "day": t,
                "opening_inventory": _f(opening),
                "regular_arrivals": _f(regular_arrivals),
                "initial_transit_arrivals": _f(transit_arrivals),
                "alternative_arrivals": _f(alt_arrivals),
                "total_arrivals": _f(total_arrivals),
                "demand": _f(demand),
                "consumed_units": _f(consumed),
                "unmet_demand": _f(unmet),
                "closing_inventory": _f(closing),
                "conservation_ok": conserved,
                "_unmet_decimal": unmet,
            }
        )

        opening = closing

    coverage_days = (
        _f(_d(comp.opening_inventory_units) / demand, 2) if demand > 0 else None
    )

    return {
        "component_id": comp.component_id,
        "component_name": comp.component_name,
        "summary": {
            "total_demand_units": _f(total_demand),
            "total_fulfilled_units": _f(total_fulfilled),
            "total_unmet_units": _f(total_unmet),
            "shortage_days": shortage_days,
            "first_stockout_day": first_stockout_day,
            "minimum_closing_inventory_units": _f(min_closing if min_closing is not None else Decimal("0")),
            "ending_inventory_units": _f(opening),
            "max_daily_unmet_demand_units": _f(max_daily_unmet),
            "opening_inventory_coverage_days": coverage_days,
            "conservation_verified": all_conserved,
        },
        "transit_beyond_horizon": transit_beyond_horizon,
        "trajectory": trajectory,
        "_total_unmet_decimal": total_unmet,
    }


def _run_scenario(
    req: OperationalSimulationRequest,
    scenario_name: str,
    disruption_duration_days: int,
    supply_reduction_pct: Decimal,
    alt_arrivals_by_comp_day: Optional[Dict[str, Dict[int, Decimal]]] = None,
) -> Dict[str, Any]:
    """Runs all components for a single scenario (baseline, unmitigated, or mitigated)."""
    comp_results: Dict[str, Dict[str, Any]] = {}
    total_demand = 0.0
    total_fulfilled = 0.0
    total_unmet = 0.0
    max_shortage_days = 0
    earliest_stockout: Optional[int] = None
    all_conserved = True

    for comp in req.components:
        alt_map = (alt_arrivals_by_comp_day or {}).get(comp.component_id)
        res = _simulate_component_scenario(
            comp=comp,
            horizon_days=req.horizon_days,
            disruption_duration_days=disruption_duration_days,
            supply_reduction_pct=supply_reduction_pct,
            alt_arrivals_by_day=alt_map,
        )
        comp_results[comp.component_id] = res
        s = res["summary"]
        total_demand += s["total_demand_units"]
        total_fulfilled += s["total_fulfilled_units"]
        total_unmet += s["total_unmet_units"]
        if s["shortage_days"] > max_shortage_days:
            max_shortage_days = s["shortage_days"]
        if s["first_stockout_day"] is not None:
            if earliest_stockout is None or s["first_stockout_day"] < earliest_stockout:
                earliest_stockout = s["first_stockout_day"]
        if not s["conservation_verified"]:
            all_conserved = False

    return {
        "scenario": scenario_name,
        "aggregate": {
            "total_demand_units": round(total_demand, 4),
            "total_fulfilled_units": round(total_fulfilled, 4),
            "total_unmet_units": round(total_unmet, 4),
            "max_component_shortage_days": max_shortage_days,
            "first_stockout_day": earliest_stockout,
            "all_conservation_verified": all_conserved,
        },
        "components": comp_results,
    }


# ════════════════════════════════════════════════════════════════
# BOM BOTTLENECK & FINANCIAL EXPOSURE (NULL-SAFE)
# ════════════════════════════════════════════════════════════════


def _compute_bom_bottleneck(
    bom: VehicleProgramBOMInput,
    scenario_result: Dict[str, Any],
    horizon_days: int,
) -> Dict[str, Any]:
    """
    Day-by-day BOM bottleneck calculation across co-required parts.

    Prevents same-day double-counting:
        lost_vehicle_units_t = min(
            planned_daily_vehicle_units,
            max(unmet_demand_t / units_per_vehicle across BOM items)
        )
    """
    planned_daily = _d(bom.planned_daily_vehicle_units)
    total_planned_vehicles = planned_daily * Decimal(horizon_days)
    total_lost_vehicles = Decimal("0")
    affected_production_days = 0
    first_production_impact_day: Optional[int] = None
    daily_bottleneck: List[Dict[str, Any]] = []

    comp_shortage_days: Dict[str, int] = {
        b.component_id: scenario_result["components"][b.component_id]["summary"]["shortage_days"]
        for b in bom.bom_items
    }

    for day_idx in range(horizon_days):
        day_num = day_idx + 1
        max_equiv_loss = Decimal("0")
        limiting_component: Optional[str] = None
        per_component_equiv: Dict[str, float] = {}

        for b in bom.bom_items:
            unmet_dec = scenario_result["components"][b.component_id]["trajectory"][day_idx]["_unmet_decimal"]
            equiv_loss = unmet_dec / _d(b.units_per_vehicle)
            per_component_equiv[b.component_id] = _f(equiv_loss)
            if equiv_loss > max_equiv_loss:
                max_equiv_loss = equiv_loss
                limiting_component = b.component_id

        lost_today = min(planned_daily, max(Decimal("0"), max_equiv_loss))
        actual_today = max(Decimal("0"), planned_daily - lost_today)

        if lost_today > Decimal("0"):
            affected_production_days += 1
            if first_production_impact_day is None:
                first_production_impact_day = day_num

        total_lost_vehicles += lost_today
        daily_bottleneck.append(
            {
                "day": day_num,
                "planned_vehicle_units": _f(planned_daily),
                "lost_vehicle_units": _f(lost_today),
                "actual_vehicle_units": _f(actual_today),
                "limiting_component_id": limiting_component,
                "component_equivalent_vehicle_shortages": per_component_equiv,
                "_lost_decimal": lost_today,
            }
        )

    actual_total_vehicles = max(Decimal("0"), total_planned_vehicles - total_lost_vehicles)

    return {
        "vehicle_program_id": bom.vehicle_program_id,
        "vehicle_program_name": bom.vehicle_program_name,
        "rounding_rule": "Exact Decimal division rounded to 4 decimal places for display; daily lost vehicles clamped to [0, planned_daily_vehicle_units].",
        "planned_production_units": _f(total_planned_vehicles),
        "actual_estimated_production_units": _f(actual_total_vehicles),
        "total_affected_vehicle_units": _f(total_lost_vehicles),
        "affected_production_days": affected_production_days,
        "first_production_impact_day": first_production_impact_day,
        "component_shortage_days": comp_shortage_days,
        "daily_trajectory": daily_bottleneck,
    }


def _compute_component_value_exposure(
    components: List[OperationalComponentInput],
    scenario_result: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Computes component_value_exposed_inr = total_unmet_units * verified_unit_cost_inr.
    Enforces strict null safety: returns None if any shortage-affected component lacks verified unit cost.
    """
    per_component: List[Dict[str, Any]] = []
    total_inr = Decimal("0")
    any_unverified_shortage = False

    for comp in components:
        unmet_dec = scenario_result["components"][comp.component_id]["_total_unmet_decimal"]
        if unmet_dec == Decimal("0"):
            per_component.append(
                {
                    "component_id": comp.component_id,
                    "component_name": comp.component_name,
                    "total_unmet_units": 0.0,
                    "unit_cost_verified": comp.unit_cost_verified,
                    "exposed_inr": 0.0,
                    "exposed_crore": 0.0,
                    "status": "calculated_zero_unmet_demand",
                }
            )
        elif comp.unit_cost_verified and comp.unit_cost_inr is not None:
            exp_inr = unmet_dec * _d(comp.unit_cost_inr)
            exp_crore = exp_inr / INR_PER_CRORE
            total_inr += exp_inr
            per_component.append(
                {
                    "component_id": comp.component_id,
                    "component_name": comp.component_name,
                    "total_unmet_units": _f(unmet_dec),
                    "unit_cost_verified": True,
                    "exposed_inr": _f(exp_inr, 2),
                    "exposed_crore": _f(exp_crore, 6),
                    "status": "calculated_from_verified_unit_cost",
                }
            )
        else:
            any_unverified_shortage = True
            per_component.append(
                {
                    "component_id": comp.component_id,
                    "component_name": comp.component_name,
                    "total_unmet_units": _f(unmet_dec),
                    "unit_cost_verified": comp.unit_cost_verified,
                    "exposed_inr": None,
                    "exposed_crore": None,
                    "status": "unavailable_missing_or_unverified_unit_cost",
                }
            )

    if any_unverified_shortage:
        return {
            "total_exposed_inr": None,
            "total_exposed_crore": None,
            "status": "unavailable_incomplete_verified_unit_costs",
            "components": per_component,
        }

    return {
        "total_exposed_inr": _f(total_inr, 2),
        "total_exposed_crore": _f(total_inr / INR_PER_CRORE, 6),
        "status": "calculated_complete",
        "components": per_component,
    }


def _compute_oem_revenue_at_risk(
    bom: Optional[VehicleProgramBOMInput],
    bom_result: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    """
    Computes OEM Revenue-at-Risk from daily BOM bottleneck:
        daily_rev_at_risk_t = daily_oem_revenue_crore * (lost_vehicle_units_t / planned_daily_vehicle_units)
    Returns None when BOM or verified daily OEM revenue is missing.
    """
    if bom is None or bom_result is None:
        return {
            "oem_revenue_at_risk_crore": None,
            "status": "not_calculated_missing_vehicle_program_bom",
            "missing_requirements": ["vehicle_program_bom"],
        }

    if not bom.daily_oem_revenue_verified or bom.daily_oem_revenue_crore is None:
        return {
            "oem_revenue_at_risk_crore": None,
            "status": "not_calculated_missing_or_unverified_daily_oem_revenue",
            "missing_requirements": ["verified_daily_oem_revenue_crore"],
        }

    planned = _d(bom.planned_daily_vehicle_units)
    daily_rev = _d(bom.daily_oem_revenue_crore)
    total_rev_risk = Decimal("0")

    for day_row in bom_result["daily_trajectory"]:
        lost_dec = day_row["_lost_decimal"]
        total_rev_risk += daily_rev * (lost_dec / planned)

    return {
        "oem_revenue_at_risk_crore": _f(total_rev_risk, 4),
        "status": "calculated_from_verified_daily_bom_bottleneck",
        "missing_requirements": [],
    }


def _strip_internal_fields(scenario_result: Dict[str, Any], bom_result: Optional[Dict[str, Any]]) -> None:
    """Remove internal Decimal helper keys before JSON serialization."""
    for comp_data in scenario_result["components"].values():
        comp_data.pop("_total_unmet_decimal", None)
        for day_row in comp_data["trajectory"]:
            day_row.pop("_unmet_decimal", None)
    if bom_result is not None:
        for day_row in bom_result["daily_trajectory"]:
            day_row.pop("_lost_decimal", None)


# ════════════════════════════════════════════════════════════════
# PUBLIC ORCHESTRATOR
# ════════════════════════════════════════════════════════════════


def simulate_operations(req: OperationalSimulationRequest) -> Dict[str, Any]:
    """
    Executes deterministic operational inventory simulation across three scenarios:
      - baseline (no disruption reduction, no alternative supply)
      - unmitigated (disruption reduction applied, no alternative supply)
      - mitigated (disruption reduction + capacity-constrained, lead-time-aware alternatives)
    """
    sim_id = f"ops-{uuid.uuid4().hex[:12]}"

    # 1. Schedule alternative supply (shared capacity + lead time)
    alt_schedule = _compute_alternative_schedule(req)

    # 2. Run 3 scenarios
    baseline = _run_scenario(
        req=req,
        scenario_name="baseline",
        disruption_duration_days=0,
        supply_reduction_pct=Decimal("0"),
        alt_arrivals_by_comp_day=None,
    )
    unmitigated = _run_scenario(
        req=req,
        scenario_name="unmitigated",
        disruption_duration_days=req.disruption_duration_days,
        supply_reduction_pct=req.supply_reduction_pct,
        alt_arrivals_by_comp_day=None,
    )
    mitigated = _run_scenario(
        req=req,
        scenario_name="mitigated",
        disruption_duration_days=req.disruption_duration_days,
        supply_reduction_pct=req.supply_reduction_pct,
        alt_arrivals_by_comp_day=alt_schedule["arrivals_by_comp_day"],
    )

    # 3. BOM Bottleneck (optional)
    bom_bottleneck: Optional[Dict[str, Any]] = None
    bom_baseline = bom_unmitigated = bom_mitigated = None
    if req.vehicle_program_bom is not None:
        bom_baseline = _compute_bom_bottleneck(req.vehicle_program_bom, baseline, req.horizon_days)
        bom_unmitigated = _compute_bom_bottleneck(req.vehicle_program_bom, unmitigated, req.horizon_days)
        bom_mitigated = _compute_bom_bottleneck(req.vehicle_program_bom, mitigated, req.horizon_days)
        bom_bottleneck = {
            "vehicle_program_id": req.vehicle_program_bom.vehicle_program_id,
            "vehicle_program_name": req.vehicle_program_bom.vehicle_program_name,
            "note": "Deterministic what-if operational estimate based on supplied BOM, not live OEM production telemetry.",
            "baseline": bom_baseline,
            "unmitigated": bom_unmitigated,
            "mitigated": bom_mitigated,
        }

    # 4. Financial Exposure (strictly separated & null-safe)
    comp_exp_unmitigated = _compute_component_value_exposure(req.components, unmitigated)
    comp_exp_mitigated = _compute_component_value_exposure(req.components, mitigated)
    rev_risk_unmitigated = _compute_oem_revenue_at_risk(req.vehicle_program_bom, bom_unmitigated)
    rev_risk_mitigated = _compute_oem_revenue_at_risk(req.vehicle_program_bom, bom_mitigated)

    # Strip internal Decimal helpers after financial calculations
    _strip_internal_fields(baseline, bom_baseline)
    _strip_internal_fields(unmitigated, bom_unmitigated)
    _strip_internal_fields(mitigated, bom_mitigated)

    # 5. Operational comparison summary
    unmet_unmit = unmitigated["aggregate"]["total_unmet_units"]
    unmet_mit = mitigated["aggregate"]["total_unmet_units"]
    units_recovered = round(max(0.0, unmet_unmit - unmet_mit), 4)
    recovery_pct = round((units_recovered / unmet_unmit) * 100.0, 2) if unmet_unmit > 0 else 0.0

    warnings: List[str] = []
    if req.assumptions_mode == "illustrative_corridor_default":
        warnings.append("Simulation uses illustrative corridor assumptions rather than live OEM ERP inventory data.")
    if comp_exp_unmitigated["total_exposed_crore"] is None:
        warnings.append("Component value exposure is null for one or more shortage-affected components due to missing/unverified unit costs.")
    if rev_risk_unmitigated["oem_revenue_at_risk_crore"] is None:
        warnings.append(f"OEM Revenue-at-Risk is null: {rev_risk_unmitigated['status']}.")
    if alt_schedule["beyond_horizon_deliveries"]:
        warnings.append(
            f"{len(alt_schedule['beyond_horizon_deliveries'])} alternative dispatch(es) arrive after horizon_days={req.horizon_days} and are excluded from in-horizon inventory."
        )

    return {
        "simulation_id": sim_id,
        "simulation_type": "deterministic_what_if",
        "assumptions_mode": req.assumptions_mode,
        "disruption_inputs": {
            "horizon_days": req.horizon_days,
            "disruption_duration_days": req.disruption_duration_days,
            "supply_reduction_pct": float(req.supply_reduction_pct),
            "event_id": req.event_id,
            "event_description": req.event_description,
            "source_event_reference": req.source_event_reference,
            "lead_time_convention": "arrival_day = dispatch_day + lead_time_days (lead_time=0 arrives same day).",
        },
        "data_quality": {
            "inventory_source": req.assumptions_mode,
            "all_components_unit_cost_verified": all(c.unit_cost_verified for c in req.components),
            "bom_supplied": req.vehicle_program_bom is not None,
            "daily_oem_revenue_verified": bool(
                req.vehicle_program_bom and req.vehicle_program_bom.daily_oem_revenue_verified
            ),
        },
        "baseline": baseline,
        "unmitigated": unmitigated,
        "mitigated": mitigated,
        "alternative_sourcing": {
            "supplier_summary": alt_schedule["supplier_summary"],
            "supplier_daily_logs": alt_schedule["supplier_daily_logs"],
            "beyond_horizon_deliveries": alt_schedule["beyond_horizon_deliveries"],
        },
        "operational_comparison": {
            "baseline_unmet_units": baseline["aggregate"]["total_unmet_units"],
            "unmitigated_unmet_units": unmet_unmit,
            "mitigated_unmet_units": unmet_mit,
            "mitigation_units_recovered": units_recovered,
            "mitigation_recovery_pct": recovery_pct,
            "unmitigated_first_stockout_day": unmitigated["aggregate"]["first_stockout_day"],
            "mitigated_first_stockout_day": mitigated["aggregate"]["first_stockout_day"],
        },
        "bom_bottleneck": bom_bottleneck,
        "pcar_context": {
            "note": "PCaR (Monte Carlo annual procurement exposure) is a separate probabilistic metric and is NOT added to Component Value Exposed or OEM Revenue-at-Risk.",
            "reference": req.pcar_context,
        },
        "component_value_exposure": {
            "definition": "total_unmet_units * verified_unit_cost_inr (non-additive with PCaR or OEM Revenue-at-Risk).",
            "unmitigated": comp_exp_unmitigated,
            "mitigated": comp_exp_mitigated,
        },
        "oem_revenue_at_risk": {
            "definition": "sum_t(daily_oem_revenue_crore * lost_vehicle_units_t / planned_daily_vehicle_units) (non-additive with PCaR).",
            "unmitigated": rev_risk_unmitigated,
            "mitigated": rev_risk_mitigated,
        },
        "financial_data_quality": {
            "metrics_are_non_additive": True,
            "component_value_exposure_complete": comp_exp_unmitigated["total_exposed_crore"] is not None,
            "oem_revenue_at_risk_available": rev_risk_unmitigated["oem_revenue_at_risk_crore"] is not None,
        },
        "validation_checks": {
            "baseline_conservation_verified": baseline["aggregate"]["all_conservation_verified"],
            "unmitigated_conservation_verified": unmitigated["aggregate"]["all_conservation_verified"],
            "mitigated_conservation_verified": mitigated["aggregate"]["all_conservation_verified"],
            "shared_capacity_constraint_enforced": True,
            "lead_time_horizon_boundary_enforced": True,
        },
        "warnings": warnings,
    }


class DurationImpactRequest(BaseModel):
    """Request schema for 7/14/30/60/90-day Disruption Duration Impact Analysis."""

    target_oem: str = Field(default="Maruti Suzuki", min_length=1, max_length=120)
    durations: List[int] = Field(default_factory=lambda: [7, 14, 30, 60, 90], min_length=1, max_length=10)
    evaluation_horizon_days: int = Field(default=90, ge=7, le=365)
    supply_reduction_pct: Decimal = Field(default=Decimal("60"), ge=Decimal("0"), le=Decimal("100"))
    risk_score: float = Field(default=0.65, ge=0.0, le=1.0)
    opening_inventory_units: Decimal = Field(default=Decimal("2400"), ge=Decimal("0"))
    daily_demand_units: Decimal = Field(default=Decimal("400"), gt=Decimal("0"))
    baseline_daily_supply_units: Decimal = Field(default=Decimal("400"), ge=Decimal("0"))
    affected_supply_share: Decimal = Field(default=Decimal("1.0"), ge=Decimal("0"), le=Decimal("1"))
    unit_cost_inr: Optional[Decimal] = Field(default=Decimal("1850"), ge=Decimal("0"))
    unit_cost_verified: bool = Field(default=True)
    alternative_spare_daily_capacity_units: Decimal = Field(default=Decimal("150"), ge=Decimal("0"))
    alternative_lead_time_days: int = Field(default=5, ge=0, le=90)
    assumptions_mode: Literal["caller_supplied", "illustrative_corridor_default"] = "illustrative_corridor_default"
    mc_samples: int = Field(default=10000, ge=100, le=500000)
    random_seed: int = Field(default=42)


def analyze_duration_impact(req: DurationImpactRequest) -> Dict[str, Any]:
    """
    Evaluate 7/14/30/60/90-day disruption durations using Module F (simulate_operations)
    for inventory buffer depletion, alternative sourcing recovery, and unmet demand, paired
    with the existing Module D/E portfolio PCaR reference (never multiplying PCaR by days).
    """
    from src.module_c_causal import simulate_causal_impact
    from src.module_d_mc import run_monte_carlo
    from src.module_e_pcar import (
        DEFAULT_COMTRADE_HS8542_BASELINE_CRORE,
        OEM_PROFILES,
        calculate_pcar,
        calculate_pcar_by_company,
    )

    sorted_durations = sorted({max(0, min(365, int(d))) for d in req.durations})
    horizon = max(req.evaluation_horizon_days, max(sorted_durations))

    # Existing unchanged Module D/E portfolio PCaR reference
    synth_signal = {
        "is_disruption": req.risk_score > 0.0,
        "event_type": "supply_disruption",
        "severity": max(1, min(5, int(req.risk_score * 5) + 1)) if req.risk_score > 0.0 else 0,
        "duration_days": 30 if req.risk_score > 0.0 else 0,
        "recovery_time_days": 30 if req.risk_score > 0.0 else 0,
        "affected_regions": ["China", "Taiwan"],
        "component": "Integrated Circuits",
        "impacted_industries": ["Automotive"],
        "companies": [],
    }
    probs = simulate_causal_impact(synth_signal)
    mc_res = run_monte_carlo(probs, n_samples=req.mc_samples, random_seed=req.random_seed)
    macro_pcar = calculate_pcar(mc_res, company_name="Entire Indian Automotive Industry", random_seed=req.random_seed, calculation_mode="SCENARIO")
    if req.target_oem in ("Macro (aggregate)", "Entire Indian Automotive Industry"):
        oem_pcar = macro_pcar
    else:
        try:
            oem_pcar = calculate_pcar_by_company(req.target_oem, macro_pcar)
        except (ValueError, KeyError):
            oem_pcar = calculate_pcar(mc_res, company_name=req.target_oem, random_seed=req.random_seed, calculation_mode="SCENARIO")

    portfolio_pcar_95 = round(float(oem_pcar.get("pcar_95_crore", 0.0)), 2)
    profile = OEM_PROFILES.get(req.target_oem, OEM_PROFILES["Maruti Suzuki"])
    exposed_spend_crore = float(DEFAULT_COMTRADE_HS8542_BASELINE_CRORE) * float(profile["market_share"]) * float(profile["dependency_ratio"])
    spot_premium_mean = 2.05

    scenarios: List[Dict[str, Any]] = []
    first_exposure: Optional[float] = None
    total_horizon_demand = float(req.daily_demand_units) * horizon

    for dur in sorted_durations:
        alt_allocs = (
            [
                AlternativeAllocationInput(
                    supplier_id="ALT-SUP-1",
                    component_id="IC-8542",
                    requested_daily_units=req.alternative_spare_daily_capacity_units,
                    lead_time_days=req.alternative_lead_time_days,
                )
            ]
            if req.alternative_spare_daily_capacity_units > Decimal("0")
            else []
        )
        alt_sups = (
            [
                AlternativeSupplierInput(
                    supplier_id="ALT-SUP-1",
                    supplier_name="Secondary Qualified IC Supplier",
                    spare_daily_capacity_units=req.alternative_spare_daily_capacity_units,
                    capacity_verified=True,
                )
            ]
            if req.alternative_spare_daily_capacity_units > Decimal("0")
            else []
        )
        ops_horizon = min(60, horizon)
        ops_dur = min(60, dur)
        ops_req = OperationalSimulationRequest(
            horizon_days=ops_horizon,
            disruption_duration_days=ops_dur,
            supply_reduction_pct=req.supply_reduction_pct,
            assumptions_mode=req.assumptions_mode,
            components=[
                OperationalComponentInput(
                    component_id="IC-8542",
                    component_name="Automotive MCU / IC (HS 8542)",
                    opening_inventory_units=req.opening_inventory_units,
                    daily_demand_units=req.daily_demand_units,
                    baseline_daily_supply_units=req.baseline_daily_supply_units,
                    affected_supply_share=req.affected_supply_share,
                    unit_cost_inr=req.unit_cost_inr,
                    unit_cost_verified=req.unit_cost_verified,
                )
            ],
            alternative_suppliers=alt_sups,
            alternative_allocations=alt_allocs,
            pcar_context={"portfolio_pcar_95_crore": portfolio_pcar_95},
        )
        ops = simulate_operations(ops_req)
        unmet_unmit = float(ops["operational_comparison"]["unmitigated_unmet_units"])
        unmet_mit = float(ops["operational_comparison"]["mitigated_unmet_units"])
        unmit_closing = float(ops["unmitigated"]["components"]["IC-8542"]["summary"]["ending_inventory_units"])
        mit_closing = float(ops["mitigated"]["components"]["IC-8542"]["summary"]["ending_inventory_units"])
        first_stockout_unmit = ops["operational_comparison"]["unmitigated_first_stockout_day"]
        first_stockout_mit = ops["operational_comparison"]["mitigated_first_stockout_day"]

        if horizon > 60:
            daily_demand = float(req.daily_demand_units)
            base_supply = float(req.baseline_daily_supply_units)
            aff_share = float(req.affected_supply_share)
            red_pct = float(req.supply_reduction_pct)
            disrupted_supply = base_supply * (1.0 - aff_share * (red_pct / 100.0))
            alt_cap = float(req.alternative_spare_daily_capacity_units)
            alt_lead = int(req.alternative_lead_time_days)

            for d in range(61, horizon + 1):
                reg_supply = disrupted_supply if d <= dur else base_supply

                avail_unmit = unmit_closing + reg_supply
                cons_unmit = min(avail_unmit, daily_demand)
                day_unmet_unmit = max(0.0, daily_demand - avail_unmit)
                unmit_closing = avail_unmit - cons_unmit
                unmet_unmit += day_unmet_unmit
                if day_unmet_unmit > 0 and first_stockout_unmit is None:
                    first_stockout_unmit = d

                alt_arrival = alt_cap if (alt_cap > 0 and (d - alt_lead) >= 1) else 0.0
                avail_mit = mit_closing + reg_supply + alt_arrival
                cons_mit = min(avail_mit, daily_demand)
                day_unmet_mit = max(0.0, daily_demand - avail_mit)
                mit_closing = avail_mit - cons_mit
                unmet_mit += day_unmet_mit
                if day_unmet_mit > 0 and first_stockout_mit is None:
                    first_stockout_mit = d

        units_rec = max(0.0, unmet_unmit - unmet_mit)
        rec_pct = round((units_rec / unmet_unmit) * 100.0, 2) if unmet_unmit > 0 else 0.0

        opening_inv = float(req.opening_inventory_units)
        buffer_consumed = round(max(0.0, opening_inv - unmit_closing), 2)

        buffered_curtailment_ratio = (unmet_unmit / total_horizon_demand) if total_horizon_demand > 0 else 0.0
        mitigated_curtailment_ratio = (unmet_mit / total_horizon_demand) if total_horizon_demand > 0 else 0.0

        est_proc_exposure = round(exposed_spend_crore * buffered_curtailment_ratio * spot_premium_mean, 2)
        mitigated_proc_exposure = round(exposed_spend_crore * mitigated_curtailment_ratio * spot_premium_mean, 2)
        if first_exposure is None:
            first_exposure = est_proc_exposure
        incremental_vs_shortest = round(max(0.0, est_proc_exposure - first_exposure), 2)

        if req.unit_cost_verified and req.unit_cost_inr is not None:
            unit_cost = float(req.unit_cost_inr)
            comp_val_unmit = round((unmet_unmit * unit_cost) / 10_000_000.0, 4)
            comp_val_mit = round((unmet_mit * unit_cost) / 10_000_000.0, 4)
        else:
            comp_val_unmit = ops["component_value_exposure"]["unmitigated"]["total_exposed_crore"]
            comp_val_mit = ops["component_value_exposure"]["mitigated"]["total_exposed_crore"]

        scenarios.append({
            "duration_days": dur,
            "evaluation_horizon_days": horizon,
            "estimated_procurement_exposure_crore": est_proc_exposure,
            "mitigated_procurement_exposure_crore": mitigated_proc_exposure,
            "incremental_exposure_vs_baseline_duration_crore": incremental_vs_shortest,
            "mitigation_savings_crore": round(max(0.0, est_proc_exposure - mitigated_proc_exposure), 2),
            "production_curtailment_pct": round(buffered_curtailment_ratio * 100.0, 2),
            "mitigated_curtailment_pct": round(mitigated_curtailment_ratio * 100.0, 2),
            "inventory_buffer_consumed_units": buffer_consumed,
            "first_stockout_day": first_stockout_unmit,
            "mitigated_first_stockout_day": first_stockout_mit,
            "unmitigated_unmet_units": round(unmet_unmit, 2),
            "mitigated_unmet_units": round(unmet_mit, 2),
            "alternative_sourcing_units_recovered": round(units_rec, 2),
            "alternative_sourcing_recovery_pct": rec_pct,
            "component_value_exposed_unmitigated_crore": comp_val_unmit,
            "component_value_exposed_mitigated_crore": comp_val_mit,
            "portfolio_pcar_95_crore": portfolio_pcar_95,
        })

    return {
        "target_oem": req.target_oem,
        "evaluation_horizon_days": horizon,
        "portfolio_pcar_95_crore": portfolio_pcar_95,
        "exposed_spend_crore": round(exposed_spend_crore, 2),
        "spot_premium_mean": spot_premium_mean,
        "assumptions_mode": req.assumptions_mode,
        "forecast_label": "Scenario-Based Financial Forecast — Not a Guaranteed Prediction.",
        "metrics_are_non_additive": True,
        "methodology_note": (
            "Each duration runs Module F day-by-day inventory conservation with opening safety stock "
            "and lead-time-constrained alternative sourcing over a fixed evaluation horizon. "
            "Portfolio PCaR (annual MC) and Component Value Exposed are kept strictly separate and non-additive."
        ),
        "scenarios": scenarios,
    }

