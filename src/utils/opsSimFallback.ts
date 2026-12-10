/**
 * Deterministic Client-Side Operational Inventory & BOM Bottleneck Simulator (Module F)
 * Mirrors src/module_f_ops_sim.py when FastAPI backend is not configured/reachable.
 * Enforces: opening_inventory + arrivals - consumed = closing_inventory (no negative stock).
 */

export function simulateOperationsLocal(payload: Record<string, any>): Record<string, any> {
  const horizonDays = Number(payload.horizon_days);
  const disruptionDays = Number(payload.disruption_duration_days);
  const supplyReductionPct = Number(payload.supply_reduction_pct);
  if (!Number.isInteger(horizonDays) || horizonDays < 1 || horizonDays > 60) {
    throw new Error('horizon_days must be an integer between 1 and 60.');
  }
  if (!Number.isInteger(disruptionDays) || disruptionDays < 0 || disruptionDays > horizonDays) {
    throw new Error('disruption_duration_days must be an integer between 0 and horizon_days.');
  }
  if (!Number.isFinite(supplyReductionPct) || supplyReductionPct < 0 || supplyReductionPct > 100) {
    throw new Error('supply_reduction_pct must be between 0 and 100.');
  }
  const components: any[] = Array.isArray(payload.components) ? payload.components : [];
  if (components.length === 0) {
    throw new Error('At least one component is required.');
  }
  for (const comp of components) {
    const stock = Number(comp.opening_inventory_units);
    const demand = Number(comp.daily_demand_units);
    const supply = Number(comp.baseline_daily_supply_units);
    const share = Number(comp.affected_supply_share);
    if (!Number.isFinite(stock) || stock < 0) throw new Error(`${comp.component_id}: opening_inventory_units must be >= 0.`);
    if (!Number.isFinite(demand) || demand < 0) throw new Error(`${comp.component_id}: daily_demand_units must be >= 0.`);
    if (!Number.isFinite(supply) || supply < 0) throw new Error(`${comp.component_id}: baseline_daily_supply_units must be >= 0.`);
    if (!Number.isFinite(share) || share < 0 || share > 1) throw new Error(`${comp.component_id}: affected_supply_share must be between 0 and 1.`);
  }
  const altSuppliers: any[] = Array.isArray(payload.alternative_suppliers) ? payload.alternative_suppliers : [];
  const altAllocations: any[] = Array.isArray(payload.alternative_allocations) ? payload.alternative_allocations : [];
  const bom = payload.vehicle_program_bom || null;

  const warnings: string[] = [
    'Computed via local deterministic Module F engine (FastAPI backend not connected).',
  ];

  // Build shared spare capacity per supplier
  const supplierCapacity: Record<string, number> = {};
  for (const sup of altSuppliers) {
    const cap =
      sup.capacity_verified && sup.spare_daily_capacity_units != null
        ? Math.max(0, Number(sup.spare_daily_capacity_units))
        : 0;
    supplierCapacity[sup.supplier_id] = cap;
  }

  // Schedule alternative arrivals by (component_id, day)
  const altArrivalsByCompDay: Record<string, Record<number, number>> = {};
  for (let day = 1; day <= horizonDays; day++) {
    const remainingCap = { ...supplierCapacity };
    for (const alloc of altAllocations) {
      const startDay = Number(alloc.start_day || 1);
      const endDay = Number(alloc.end_day || horizonDays);
      if (day < startDay || day > endDay) continue;
      const supId = alloc.supplier_id;
      const compId = alloc.component_id;
      const reqUnits = Math.max(0, Number(alloc.requested_daily_units || 0));
      const availCap = remainingCap[supId] ?? 0;
      const dispatched = Math.min(reqUnits, availCap);
      remainingCap[supId] = Math.max(0, availCap - dispatched);

      const arrivalDay = day + Math.max(0, Number(alloc.lead_time_days || 0));
      if (arrivalDay <= horizonDays && dispatched > 0) {
        if (!altArrivalsByCompDay[compId]) altArrivalsByCompDay[compId] = {};
        altArrivalsByCompDay[compId][arrivalDay] =
          (altArrivalsByCompDay[compId][arrivalDay] || 0) + dispatched;
      }
    }
  }

  const runScenario = (mode: 'baseline' | 'unmitigated' | 'mitigated') => {
    const compResults: Record<string, any> = {};
    let totalUnmet = 0;
    let firstStockoutDay: number | null = null;
    let totalExposedInr = 0;
    let hasVerifiedUnitCost = false;

    for (const comp of components) {
      const compId = comp.component_id;
      let opening = Math.max(0, Number(comp.opening_inventory_units || 0));
      const dailyDemand = Math.max(0, Number(comp.daily_demand_units || 0));
      const baseSupply = Math.max(0, Number(comp.baseline_daily_supply_units || 0));
      const affectedShare = Math.max(0, Math.min(1, Number(comp.affected_supply_share || 0)));

      const inTransitByDay: Record<number, number> = {};
      for (const shp of comp.initial_in_transit_shipments || []) {
        const d = Number(shp.arrival_day);
        if (d >= 1 && d <= horizonDays) {
          inTransitByDay[d] = (inTransitByDay[d] || 0) + Math.max(0, Number(shp.quantity_units || 0));
        }
      }

      const trajectory: any[] = [];
      let compUnmet = 0;

      for (let day = 1; day <= horizonDays; day++) {
        let regularSupply = baseSupply;
        if (mode !== 'baseline' && day <= disruptionDays) {
          const lossFrac = affectedShare * (supplyReductionPct / 100.0);
          regularSupply = baseSupply * (1.0 - lossFrac);
        }
        const inTransit = inTransitByDay[day] || 0;
        const altArrival = mode === 'mitigated' ? altArrivalsByCompDay[compId]?.[day] || 0 : 0;
        const arrivals = regularSupply + inTransit + altArrival;
        const available = opening + arrivals;
        const consumed = Math.min(available, dailyDemand);
        const unmet = Math.max(0, dailyDemand - consumed);
        const closing = Math.max(0, available - consumed);

        if (unmet > 1e-6 && firstStockoutDay === null) {
          firstStockoutDay = day;
        }
        compUnmet += unmet;
        trajectory.push({
          day,
          opening_inventory: Number(opening.toFixed(2)),
          arrivals: Number(arrivals.toFixed(2)),
          consumed: Number(consumed.toFixed(2)),
          unmet_demand: Number(unmet.toFixed(2)),
          closing_inventory: Number(closing.toFixed(2)),
        });
        opening = closing;
      }

      totalUnmet += compUnmet;
      if (comp.unit_cost_verified && comp.unit_cost_inr != null) {
        hasVerifiedUnitCost = true;
        totalExposedInr += compUnmet * Number(comp.unit_cost_inr);
      }

      compResults[compId] = {
        component_id: compId,
        component_name: comp.component_name,
        total_unmet_units: Number(compUnmet.toFixed(2)),
        closing_inventory_end: trajectory[trajectory.length - 1]?.closing_inventory ?? 0,
        trajectory,
      };
    }

    // BOM bottleneck calculation (daily min across BOM items)
    let lostVehiclesTotal = 0;
    let bottleneckComponent: string | null = null;
    if (bom && Array.isArray(bom.bom_items) && bom.bom_items.length > 0) {
      const plannedDaily = Math.max(0, Number(bom.planned_daily_vehicle_units || 0));
      for (let dayIdx = 0; dayIdx < horizonDays; dayIdx++) {
        let minPossibleVehicles = plannedDaily;
        for (const item of bom.bom_items) {
          const upv = Math.max(0.0001, Number(item.units_per_vehicle || 1));
          const compTraj = compResults[item.component_id]?.trajectory;
          if (!compTraj || !compTraj[dayIdx]) continue;
          const possible = Math.floor(compTraj[dayIdx].consumed / upv);
          if (possible < minPossibleVehicles) {
            minPossibleVehicles = possible;
            bottleneckComponent = item.component_id;
          }
        }
        lostVehiclesTotal += Math.max(0, plannedDaily - minPossibleVehicles);
      }
    }

    return {
      components: compResults,
      total_unmet_units: Number(totalUnmet.toFixed(2)),
      first_stockout_day: firstStockoutDay,
      has_verified_unit_cost: hasVerifiedUnitCost,
      total_exposed_crore: hasVerifiedUnitCost ? Number((totalExposedInr / 1e7).toFixed(4)) : null,
      lost_vehicles_total: lostVehiclesTotal,
      bottleneck_component: bottleneckComponent,
    };
  };

  const baseline = runScenario('baseline');
  const unmitigated = runScenario('unmitigated');
  const mitigated = runScenario('mitigated');

  const recoveryPct =
    unmitigated.total_unmet_units > 0
      ? Number(
          (
            ((unmitigated.total_unmet_units - mitigated.total_unmet_units) /
              unmitigated.total_unmet_units) *
            100
          ).toFixed(2)
        )
      : 0.0;

  const oemRevVerified = Boolean(bom?.daily_oem_revenue_verified && bom?.daily_oem_revenue_crore != null);
  const plannedVehicles = Math.max(1, Number(bom?.planned_daily_vehicle_units || 1));
  const revLossUnmit =
    bom && oemRevVerified
      ? Number(((unmitigated.lost_vehicles_total / plannedVehicles) * Number(bom.daily_oem_revenue_crore)).toFixed(4))
      : null;

  return {
    simulation_id: `OPSIM-LOCAL-${Date.now().toString(36).toUpperCase()}`,
    horizon_days: horizonDays,
    disruption_duration_days: disruptionDays,
    supply_reduction_pct: supplyReductionPct,
    warnings,
    baseline,
    unmitigated,
    mitigated,
    operational_comparison: {
      baseline_unmet_units: baseline.total_unmet_units,
      unmitigated_unmet_units: unmitigated.total_unmet_units,
      mitigated_unmet_units: mitigated.total_unmet_units,
      unmitigated_first_stockout_day: unmitigated.first_stockout_day,
      mitigated_first_stockout_day: mitigated.first_stockout_day,
      mitigation_recovery_pct: recoveryPct,
      bottleneck_component: unmitigated.bottleneck_component,
      unmitigated_lost_vehicles: unmitigated.lost_vehicles_total,
      mitigated_lost_vehicles: mitigated.lost_vehicles_total,
    },
    component_value_exposure: {
      unmitigated: {
        total_exposed_crore: unmitigated.total_exposed_crore,
        status: unmitigated.has_verified_unit_cost
          ? 'calculated_from_verified_unit_cost'
          : 'unavailable_unverified_unit_cost',
      },
      mitigated: {
        total_exposed_crore: mitigated.total_exposed_crore,
        status: mitigated.has_verified_unit_cost
          ? 'calculated_from_verified_unit_cost'
          : 'unavailable_unverified_unit_cost',
      },
    },
    oem_revenue_at_risk: {
      unmitigated: {
        oem_revenue_at_risk_crore: revLossUnmit,
        status: bom
          ? oemRevVerified
            ? 'calculated_from_verified_daily_revenue'
            : 'unavailable_unverified_daily_revenue'
          : 'bom_not_enabled',
      },
    },
  };
}
