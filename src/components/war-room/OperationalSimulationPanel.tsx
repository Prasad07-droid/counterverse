import React, { useEffect, useMemo, useState } from 'react';
import {
  Activity,
  AlertCircle,
  AlertTriangle,
  Boxes,
  CheckCircle2,
  Factory,
  Info,
  Loader2,
  Play,
  Plus,
  ShieldCheck,
  Trash2,
  Truck,
} from 'lucide-react';
import { postSimulateOperations, isLiveApiConfigured } from '../../api/client';
import { simulateOperationsLocal } from '../../utils/opsSimFallback';
import { OEMProfile } from '../../types';

interface OperationalSimulationPanelProps {
  selectedOEM: OEMProfile;
  activeAnalysis?: any | null;
  onSimulationComplete?: (result: any) => void;
}

interface ComponentFormRow {
  component_id: string;
  component_name: string;
  opening_inventory_units: string;
  daily_demand_units: string;
  baseline_daily_supply_units: string;
  affected_supply_share: string;
  unit_cost_inr: string;
  unit_cost_verified: boolean;
}

interface ShipmentFormRow {
  shipment_id: string;
  component_id: string;
  quantity_units: string;
  arrival_day: string;
}

interface BomItemFormRow {
  component_id: string;
  units_per_vehicle: string;
}

export const OperationalSimulationPanel: React.FC<OperationalSimulationPanelProps> = ({
  selectedOEM,
  activeAnalysis,
  onSimulationComplete,
}) => {
  const analyzedDuration =
    typeof activeAnalysis?.signal?.duration_days === 'number' &&
    activeAnalysis.signal.duration_days >= 0 &&
    activeAnalysis.signal.duration_days <= 60
      ? activeAnalysis.signal.duration_days
      : null;

  const analyzedHeadline = activeAnalysis?.headline || null;
  const analyzedComponent = activeAnalysis?.signal?.component || null;

  const [horizonDays, setHorizonDays] = useState<string>('30');
  const [disruptionDurationDays, setDisruptionDurationDays] = useState<string>(
    analyzedDuration !== null ? String(analyzedDuration) : '14'
  );
  // Explicit operational supply reduction % — never auto-mapped from SLM severity_pct
  const [supplyReductionPct, setSupplyReductionPct] = useState<string>('60');
  const [assumptionsMode, setAssumptionsMode] = useState<
    'caller_supplied' | 'illustrative_corridor_default'
  >('caller_supplied');

  const [components, setComponents] = useState<ComponentFormRow[]>([
    {
      component_id: 'IC-8542',
      component_name: analyzedComponent || 'Automotive MCU (HS 8542)',
      opening_inventory_units: '2400',
      daily_demand_units: '400',
      baseline_daily_supply_units: '400',
      affected_supply_share: '0.80',
      unit_cost_inr: '1850',
      unit_cost_verified: false,
    },
  ]);

  const [shipments, setShipments] = useState<ShipmentFormRow[]>([
    {
      shipment_id: 'SHP-001',
      component_id: 'IC-8542',
      quantity_units: '600',
      arrival_day: '5',
    },
  ]);

  const [enableAlternative, setEnableAlternative] = useState<boolean>(true);
  const [altSupplierId, setAltSupplierId] = useState<string>('ALT-SUP-EU');
  const [altSpareCapacity, setAltSpareCapacity] = useState<string>('180');
  const [altCapacityVerified, setAltCapacityVerified] = useState<boolean>(true);
  const [altComponentId, setAltComponentId] = useState<string>('IC-8542');
  const [altRequestedUnits, setAltRequestedUnits] = useState<string>('200');
  const [altLeadTimeDays, setAltLeadTimeDays] = useState<string>('4');

  const [enableBom, setEnableBom] = useState<boolean>(false);
  const [vehicleProgramId, setVehicleProgramId] = useState<string>('PV-ECU-PROG-1');
  const [vehicleProgramName, setVehicleProgramName] = useState<string>(
    `${selectedOEM.name} Passenger Vehicle Program`
  );
  const [plannedDailyVehicles, setPlannedDailyVehicles] = useState<string>('200');
  const [dailyOemRevenueCrore, setDailyOemRevenueCrore] = useState<string>('');
  const [dailyOemRevenueVerified, setDailyOemRevenueVerified] = useState<boolean>(false);
  const [bomItems, setBomItems] = useState<BomItemFormRow[]>([
    { component_id: 'IC-8542', units_per_vehicle: '2' },
  ]);

  const [isLoading, setIsLoading] = useState<boolean>(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [simResult, setSimResult] = useState<any | null>(null);

  useEffect(() => {
    if (analyzedDuration !== null) {
      setDisruptionDurationDays(String(analyzedDuration));
    }
  }, [analyzedDuration]);

  const handleAddComponent = () => {
    const idx = components.length + 1;
    setComponents((prev) => [
      ...prev,
      {
        component_id: `COMP-${idx}`,
        component_name: `ECU Sub-Component ${idx}`,
        opening_inventory_units: '1000',
        daily_demand_units: '200',
        baseline_daily_supply_units: '200',
        affected_supply_share: '0.50',
        unit_cost_inr: '',
        unit_cost_verified: false,
      },
    ]);
  };

  const handleRemoveComponent = (idx: number) => {
    if (components.length <= 1) return;
    const removedId = components[idx].component_id;
    setComponents((prev) => prev.filter((_, i) => i !== idx));
    setShipments((prev) => prev.filter((s) => s.component_id !== removedId));
    setBomItems((prev) => prev.filter((b) => b.component_id !== removedId));
  };

  const handleRunSimulation = async (e: React.FormEvent) => {
    e.preventDefault();
    if (isLoading) return;

    setErrorMsg(null);

    const hDays = Number(horizonDays);
    const dDays = Number(disruptionDurationDays);
    const redPct = Number(supplyReductionPct);

    if (!Number.isInteger(hDays) || hDays < 1 || hDays > 60) {
      setErrorMsg('Horizon days must be an integer between 1 and 60.');
      return;
    }
    if (!Number.isInteger(dDays) || dDays < 0 || dDays > hDays) {
      setErrorMsg('Disruption duration days must be an integer between 0 and horizon days.');
      return;
    }
    if (!Number.isFinite(redPct) || redPct < 0 || redPct > 100) {
      setErrorMsg('Supply reduction % must be explicitly entered between 0 and 100.');
      return;
    }

    for (const c of components) {
      if (!c.component_id.trim() || !c.component_name.trim()) {
        setErrorMsg('Each component must have a non-empty ID and name.');
        return;
      }
      const stock = Number(c.opening_inventory_units);
      const demand = Number(c.daily_demand_units);
      const supply = Number(c.baseline_daily_supply_units);
      const share = Number(c.affected_supply_share);
      if (!Number.isFinite(stock) || stock < 0) {
        setErrorMsg(`${c.component_id}: Opening stock must be >= 0.`);
        return;
      }
      if (!Number.isFinite(demand) || demand < 0) {
        setErrorMsg(`${c.component_id}: Daily demand must be >= 0.`);
        return;
      }
      if (!Number.isFinite(supply) || supply < 0) {
        setErrorMsg(`${c.component_id}: Baseline daily supply must be >= 0.`);
        return;
      }
      if (!Number.isFinite(share) || share < 0 || share > 1) {
        setErrorMsg(`${c.component_id}: Affected share must be a fraction between 0 and 1 (e.g. 0.80, not 80).`);
        return;
      }
      if (c.unit_cost_inr.trim() !== '' && (!Number.isFinite(Number(c.unit_cost_inr)) || Number(c.unit_cost_inr) < 0)) {
        setErrorMsg(`${c.component_id}: Unit cost (INR) must be >= 0.`);
        return;
      }
    }

    if (enableAlternative) {
      if (altSpareCapacity.trim() !== '' && (!Number.isFinite(Number(altSpareCapacity)) || Number(altSpareCapacity) < 0)) {
        setErrorMsg('Alternative supplier spare capacity must be >= 0.');
        return;
      }
      const reqUnits = Number(altRequestedUnits);
      const leadDays = Number(altLeadTimeDays);
      if (!Number.isFinite(reqUnits) || reqUnits < 0) {
        setErrorMsg('Requested daily alternative units must be >= 0.');
        return;
      }
      if (!Number.isInteger(leadDays) || leadDays < 0 || leadDays > 60) {
        setErrorMsg('Alternative lead time must be an integer between 0 and 60 days.');
        return;
      }
    }

    if (enableBom) {
      const plannedVeh = Number(plannedDailyVehicles);
      if (!Number.isFinite(plannedVeh) || plannedVeh < 1) {
        setErrorMsg('Planned daily vehicles must be >= 1 when BOM mode is enabled.');
        return;
      }
    }

    const payloadComponents = components.map((c) => ({
      component_id: c.component_id.trim(),
      component_name: c.component_name.trim(),
      opening_inventory_units: Number(c.opening_inventory_units),
      daily_demand_units: Number(c.daily_demand_units),
      baseline_daily_supply_units: Number(c.baseline_daily_supply_units),
      affected_supply_share: Number(c.affected_supply_share),
      initial_in_transit_shipments: shipments
        .filter((s) => s.component_id === c.component_id && s.shipment_id.trim())
        .map((s) => ({
          shipment_id: s.shipment_id.trim(),
          quantity_units: Number(s.quantity_units),
          arrival_day: Number(s.arrival_day),
        })),
      unit_cost_inr: c.unit_cost_inr.trim() !== '' ? Number(c.unit_cost_inr) : null,
      unit_cost_verified: c.unit_cost_verified,
    }));

    const payload: Record<string, any> = {
      horizon_days: hDays,
      disruption_duration_days: dDays,
      supply_reduction_pct: redPct,
      event_id: activeAnalysis?.event_id || undefined,
      event_description: analyzedHeadline || undefined,
      source_event_reference: activeAnalysis
        ? {
            headline: analyzedHeadline,
            component: analyzedComponent,
            duration_days: analyzedDuration,
            risk_score: activeAnalysis?.simulation?.risk_score,
          }
        : undefined,
      assumptions_mode: assumptionsMode,
      components: payloadComponents,
      alternative_suppliers: enableAlternative
        ? [
            {
              supplier_id: altSupplierId.trim(),
              spare_daily_capacity_units:
                altSpareCapacity.trim() !== '' ? Number(altSpareCapacity) : null,
              capacity_verified: altCapacityVerified,
            },
          ]
        : [],
      alternative_allocations: enableAlternative
        ? [
            {
              supplier_id: altSupplierId.trim(),
              component_id: altComponentId,
              requested_daily_units: Number(altRequestedUnits),
              lead_time_days: Number(altLeadTimeDays),
              start_day: 1,
              end_day: hDays,
              lead_time_source: 'caller_supplied_assumption',
            },
          ]
        : [],
      pcar_context: activeAnalysis?.simulation?.pcar
        ? {
            pcar_95_crore: activeAnalysis.simulation.pcar.pcar_95_crore,
            mean_loss_crore: activeAnalysis.simulation.pcar.mean_loss_crore,
          }
        : null,
    };

    if (enableBom) {
      payload.vehicle_program_bom = {
        vehicle_program_id: vehicleProgramId.trim(),
        vehicle_program_name: vehicleProgramName.trim(),
        planned_daily_vehicle_units: Number(plannedDailyVehicles),
        daily_oem_revenue_crore:
          dailyOemRevenueCrore.trim() !== '' ? Number(dailyOemRevenueCrore) : null,
        daily_oem_revenue_verified: dailyOemRevenueVerified,
        bom_items: bomItems.map((b) => ({
          component_id: b.component_id,
          units_per_vehicle: Number(b.units_per_vehicle),
        })),
      };
    }

    setIsLoading(true);
    let resultData: any = null;

    if (isLiveApiConfigured()) {
      const res = await postSimulateOperations(payload);
      if (!res.ok) {
        setIsLoading(false);
        setSimResult(null);
        setErrorMsg(res.error);
        return;
      }
      resultData = res.data;
    } else {
      try {
        resultData = simulateOperationsLocal(payload);
      } catch (err: any) {
        setIsLoading(false);
        setSimResult(null);
        setErrorMsg(err?.message || 'Invalid operational simulation inputs.');
        return;
      }
    }

    setIsLoading(false);
    setSimResult(resultData);
    if (onSimulationComplete) {
      onSimulationComplete(resultData);
    }
  };

  // Build SVG trajectory points for the primary component
  const chartData = useMemo(() => {
    if (!simResult || !components[0]) return null;
    const compId = components[0].component_id;
    const baseTraj = simResult.baseline?.components?.[compId]?.trajectory || [];
    const unmitTraj = simResult.unmitigated?.components?.[compId]?.trajectory || [];
    const mitTraj = simResult.mitigated?.components?.[compId]?.trajectory || [];
    if (baseTraj.length === 0) return null;

    const maxInv = Math.max(
      10,
      ...baseTraj.map((d: any) => d.closing_inventory),
      ...unmitTraj.map((d: any) => d.closing_inventory),
      ...mitTraj.map((d: any) => d.closing_inventory)
    );

    const width = 640;
    const height = 180;
    const padX = 36;
    const padY = 18;
    const plotW = width - padX * 2;
    const plotH = height - padY * 2;

    const toPoints = (arr: any[], key: string) =>
      arr
        .map((d, idx) => {
          const x = padX + (arr.length > 1 ? (idx / (arr.length - 1)) * plotW : 0);
          const y = padY + plotH - (Number(d[key] || 0) / maxInv) * plotH;
          return `${x.toFixed(1)},${y.toFixed(1)}`;
        })
        .join(' ');

    return {
      compId,
      width,
      height,
      maxInv,
      basePoints: toPoints(baseTraj, 'closing_inventory'),
      unmitPoints: toPoints(unmitTraj, 'closing_inventory'),
      mitPoints: toPoints(mitTraj, 'closing_inventory'),
      days: baseTraj.length,
    };
  }, [simResult, components]);

  return (
    <section
      aria-label="Operational Inventory Simulation (Module F)"
      className="rounded-lg border border-[#222222] bg-[#070707] p-5 space-y-5"
    >
      {/* Header */}
      <div className="flex flex-col gap-2 border-b border-[#1a1a1a] pb-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <div className="flex items-center gap-2">
            <Boxes className="h-4 w-4 text-[#00df8f]" />
            <h2 className="text-sm font-semibold text-[#f7f7f7]">
              Operational Inventory &amp; BOM Bottleneck Simulator (Module F)
            </h2>
            <span className="rounded border border-[#00c8ff]/40 bg-[#00c8ff]/10 px-2 py-0.5 text-[10px] font-mono text-[#00c8ff]">
              Deterministic What-If
            </span>
          </div>
          <p className="mt-1 text-xs text-[#a5a5a5]">
            Complements Monte Carlo PCaR with day-by-day inventory conservation, shared alternative supplier capacity, and lead-time arrivals.
          </p>
        </div>

        {analyzedHeadline && (
          <div className="rounded border border-[#1787ff]/30 bg-[#1787ff]/10 px-2.5 py-1 text-[10px] text-[#00c8ff] max-w-md truncate">
            Event Handoff: {analyzedHeadline}
          </div>
        )}
      </div>

      {/* Handoff Boundary Notice */}
      <div className="flex items-start gap-2 rounded border border-[#222222] bg-[#0c0c0c] p-3 text-[11px] text-[#a5a5a5]">
        <Info className="h-4 w-4 text-[#00c8ff] shrink-0 mt-0.5" />
        <div>
          <strong className="text-[#f7f7f7]">Assumption Boundary:</strong>{' '}
          {analyzedDuration !== null
            ? `Disruption duration (${analyzedDuration}d) prefilled from analyzed event signal. `
            : ''}
          Physical <code>supply_reduction_pct</code>, inventory stock, daily demand, and supplier spare capacity are never inferred from SLM severity scores and require explicit operational inputs.
        </div>
      </div>

      {/* Input Form */}
      <form onSubmit={handleRunSimulation} className="space-y-4">
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
          <label className="block space-y-1">
            <span className="text-[#a5a5a5]">Horizon Days (1-60)</span>
            <input
              type="number"
              min={1}
              max={60}
              value={horizonDays}
              onChange={(e) => setHorizonDays(e.target.value)}
              className="w-full rounded border border-[#2a2a2a] bg-[#0d0d0d] px-2.5 py-1.5 font-mono text-[#f7f7f7]"
            />
          </label>
          <label className="block space-y-1">
            <span className="text-[#a5a5a5]">
              Disruption Duration (Days){' '}
              {analyzedDuration !== null && (
                <span className="text-[10px] text-[#00c8ff]">(prefilled)</span>
              )}
            </span>
            <input
              type="number"
              min={0}
              max={60}
              value={disruptionDurationDays}
              onChange={(e) => setDisruptionDurationDays(e.target.value)}
              className="w-full rounded border border-[#2a2a2a] bg-[#0d0d0d] px-2.5 py-1.5 font-mono text-[#f7f7f7]"
            />
          </label>
          <label className="block space-y-1">
            <span className="text-[#a5a5a5]">Physical Supply Reduction (%) *</span>
            <input
              type="number"
              min={0}
              max={100}
              step="0.1"
              value={supplyReductionPct}
              onChange={(e) => setSupplyReductionPct(e.target.value)}
              className="w-full rounded border border-[#2a2a2a] bg-[#0d0d0d] px-2.5 py-1.5 font-mono text-[#f7f7f7]"
            />
          </label>
          <label className="block space-y-1">
            <span className="text-[#a5a5a5]">Assumptions Mode</span>
            <select
              value={assumptionsMode}
              onChange={(e) => setAssumptionsMode(e.target.value as any)}
              className="w-full rounded border border-[#2a2a2a] bg-[#0d0d0d] px-2.5 py-1.5 font-mono text-[#f7f7f7]"
            >
              <option value="caller_supplied">Caller-Supplied Data</option>
              <option value="illustrative_corridor_default">Illustrative Corridor Default</option>
            </select>
          </label>
        </div>

        {/* Components Table */}
        <div className="space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-[#f7f7f7]">Component Inventory &amp; Demand</span>
            <button
              type="button"
              onClick={handleAddComponent}
              className="inline-flex items-center gap-1 rounded border border-[#2a2a2a] bg-[#111111] px-2 py-1 text-[11px] text-[#00c8ff] hover:bg-[#191919]"
            >
              <Plus className="h-3 w-3" /> Add Component
            </button>
          </div>
          <div className="space-y-2">
            {components.map((c, idx) => (
              <div
                key={`${c.component_id}-${idx}`}
                className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-8 gap-2 rounded border border-[#1f1f1f] bg-[#0b0b0b] p-2.5 text-[11px]"
              >
                <label className="space-y-1">
                  <span className="text-[#666666]">ID</span>
                  <input
                    value={c.component_id}
                    onChange={(e) =>
                      setComponents((prev) =>
                        prev.map((row, i) => (i === idx ? { ...row, component_id: e.target.value } : row))
                      )
                    }
                    className="w-full rounded border border-[#252525] bg-[#111] px-2 py-1 font-mono text-[#f7f7f7]"
                  />
                </label>
                <label className="space-y-1 col-span-2 sm:col-span-1">
                  <span className="text-[#666666]">Name</span>
                  <input
                    value={c.component_name}
                    onChange={(e) =>
                      setComponents((prev) =>
                        prev.map((row, i) => (i === idx ? { ...row, component_name: e.target.value } : row))
                      )
                    }
                    className="w-full rounded border border-[#252525] bg-[#111] px-2 py-1 text-[#f7f7f7]"
                  />
                </label>
                <label className="space-y-1">
                  <span className="text-[#666666]">Opening Stock</span>
                  <input
                    type="number"
                    min={0}
                    value={c.opening_inventory_units}
                    onChange={(e) =>
                      setComponents((prev) =>
                        prev.map((row, i) =>
                          i === idx ? { ...row, opening_inventory_units: e.target.value } : row
                        )
                      )
                    }
                    className="w-full rounded border border-[#252525] bg-[#111] px-2 py-1 font-mono text-[#f7f7f7]"
                  />
                </label>
                <label className="space-y-1">
                  <span className="text-[#666666]">Daily Demand</span>
                  <input
                    type="number"
                    min={0}
                    value={c.daily_demand_units}
                    onChange={(e) =>
                      setComponents((prev) =>
                        prev.map((row, i) =>
                          i === idx ? { ...row, daily_demand_units: e.target.value } : row
                        )
                      )
                    }
                    className="w-full rounded border border-[#252525] bg-[#111] px-2 py-1 font-mono text-[#f7f7f7]"
                  />
                </label>
                <label className="space-y-1">
                  <span className="text-[#666666]">Daily Supply</span>
                  <input
                    type="number"
                    min={0}
                    value={c.baseline_daily_supply_units}
                    onChange={(e) =>
                      setComponents((prev) =>
                        prev.map((row, i) =>
                          i === idx ? { ...row, baseline_daily_supply_units: e.target.value } : row
                        )
                      )
                    }
                    className="w-full rounded border border-[#252525] bg-[#111] px-2 py-1 font-mono text-[#f7f7f7]"
                  />
                </label>
                <label className="space-y-1">
                  <span className="text-[#666666]">Affected Share (0-1)</span>
                  <input
                    type="number"
                    min={0}
                    max={1}
                    step="0.05"
                    value={c.affected_supply_share}
                    onChange={(e) =>
                      setComponents((prev) =>
                        prev.map((row, i) =>
                          i === idx ? { ...row, affected_supply_share: e.target.value } : row
                        )
                      )
                    }
                    className="w-full rounded border border-[#252525] bg-[#111] px-2 py-1 font-mono text-[#f7f7f7]"
                  />
                </label>
                <div className="space-y-1 flex flex-col justify-between">
                  <span className="text-[#666666]">Unit Cost (INR)</span>
                  <div className="flex items-center gap-1">
                    <input
                      type="number"
                      min={0}
                      placeholder="Optional"
                      value={c.unit_cost_inr}
                      onChange={(e) =>
                        setComponents((prev) =>
                          prev.map((row, i) => (i === idx ? { ...row, unit_cost_inr: e.target.value } : row))
                        )
                      }
                      className="w-full rounded border border-[#252525] bg-[#111] px-2 py-1 font-mono text-[#f7f7f7]"
                    />
                    <input
                      type="checkbox"
                      title="Unit Cost Verified"
                      checked={c.unit_cost_verified}
                      onChange={(e) =>
                        setComponents((prev) =>
                          prev.map((row, i) =>
                            i === idx ? { ...row, unit_cost_verified: e.target.checked } : row
                          )
                        )
                      }
                    />
                    {components.length > 1 && (
                      <button
                        type="button"
                        onClick={() => handleRemoveComponent(idx)}
                        className="text-[#ee0000] hover:text-[#ff4444]"
                        title="Remove component"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </div>
                </div>
              </div>
            ))}
          </div>
        </div>

        {/* Alternative Supplier & BOM Toggles */}
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 text-xs">
          {/* Alternative Supplier */}
          <div className="rounded border border-[#1f1f1f] bg-[#0b0b0b] p-3 space-y-2.5">
            <label className="flex items-center justify-between cursor-pointer">
              <span className="flex items-center gap-1.5 font-semibold text-[#f7f7f7]">
                <Truck className="h-3.5 w-3.5 text-[#00c8ff]" />
                Alternative Supplier &amp; Lead-Time Allocation
              </span>
              <input
                type="checkbox"
                checked={enableAlternative}
                onChange={(e) => setEnableAlternative(e.target.checked)}
              />
            </label>
            {enableAlternative && (
              <div className="grid grid-cols-2 sm:grid-cols-3 gap-2 text-[11px]">
                <label className="space-y-1">
                  <span className="text-[#666666]">Supplier ID</span>
                  <input
                    value={altSupplierId}
                    onChange={(e) => setAltSupplierId(e.target.value)}
                    className="w-full rounded border border-[#252525] bg-[#111] px-2 py-1 font-mono text-[#f7f7f7]"
                  />
                </label>
                <label className="space-y-1">
                  <span className="text-[#666666]">Spare Cap/Day</span>
                  <input
                    type="number"
                    min={0}
                    value={altSpareCapacity}
                    onChange={(e) => setAltSpareCapacity(e.target.value)}
                    className="w-full rounded border border-[#252525] bg-[#111] px-2 py-1 font-mono text-[#f7f7f7]"
                  />
                </label>
                <label className="space-y-1">
                  <span className="text-[#666666]">Requested/Day</span>
                  <input
                    type="number"
                    min={0}
                    value={altRequestedUnits}
                    onChange={(e) => setAltRequestedUnits(e.target.value)}
                    className="w-full rounded border border-[#252525] bg-[#111] px-2 py-1 font-mono text-[#f7f7f7]"
                  />
                </label>
                <label className="space-y-1">
                  <span className="text-[#666666]">Lead Time (Days)</span>
                  <input
                    type="number"
                    min={0}
                    max={60}
                    value={altLeadTimeDays}
                    onChange={(e) => setAltLeadTimeDays(e.target.value)}
                    className="w-full rounded border border-[#252525] bg-[#111] px-2 py-1 font-mono text-[#f7f7f7]"
                  />
                </label>
                <label className="space-y-1">
                  <span className="text-[#666666]">Target Component</span>
                  <select
                    value={altComponentId}
                    onChange={(e) => setAltComponentId(e.target.value)}
                    className="w-full rounded border border-[#252525] bg-[#111] px-2 py-1 font-mono text-[#f7f7f7]"
                  >
                    {components.map((c) => (
                      <option key={c.component_id} value={c.component_id}>
                        {c.component_id}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="flex items-center gap-1.5 pt-4 text-[#a5a5a5]">
                  <input
                    type="checkbox"
                    checked={altCapacityVerified}
                    onChange={(e) => setAltCapacityVerified(e.target.checked)}
                  />
                  <span>Capacity Verified</span>
                </label>
              </div>
            )}
          </div>

          {/* Optional Vehicle Program BOM */}
          <div className="rounded border border-[#1f1f1f] bg-[#0b0b0b] p-3 space-y-2.5">
            <label className="flex items-center justify-between cursor-pointer">
              <span className="flex items-center gap-1.5 font-semibold text-[#f7f7f7]">
                <Factory className="h-3.5 w-3.5 text-[#f5a623]" />
                Vehicle Program BOM Bottleneck (Optional)
              </span>
              <input
                type="checkbox"
                checked={enableBom}
                onChange={(e) => setEnableBom(e.target.checked)}
              />
            </label>
            {enableBom && (
              <div className="grid grid-cols-2 gap-2 text-[11px]">
                <label className="space-y-1">
                  <span className="text-[#666666]">Program Name</span>
                  <input
                    value={vehicleProgramName}
                    onChange={(e) => setVehicleProgramName(e.target.value)}
                    className="w-full rounded border border-[#252525] bg-[#111] px-2 py-1 text-[#f7f7f7]"
                  />
                </label>
                <label className="space-y-1">
                  <span className="text-[#666666]">Planned Vehicles/Day</span>
                  <input
                    type="number"
                    min={1}
                    value={plannedDailyVehicles}
                    onChange={(e) => setPlannedDailyVehicles(e.target.value)}
                    className="w-full rounded border border-[#252525] bg-[#111] px-2 py-1 font-mono text-[#f7f7f7]"
                  />
                </label>
                <label className="space-y-1">
                  <span className="text-[#666666]">Daily OEM Revenue (Cr)</span>
                  <input
                    type="number"
                    min={0}
                    step="0.01"
                    placeholder="Optional (verified only)"
                    value={dailyOemRevenueCrore}
                    onChange={(e) => setDailyOemRevenueCrore(e.target.value)}
                    className="w-full rounded border border-[#252525] bg-[#111] px-2 py-1 font-mono text-[#f7f7f7]"
                  />
                </label>
                <label className="flex items-center gap-1.5 pt-4 text-[#a5a5a5]">
                  <input
                    type="checkbox"
                    checked={dailyOemRevenueVerified}
                    onChange={(e) => setDailyOemRevenueVerified(e.target.checked)}
                  />
                  <span>OEM Revenue Verified</span>
                </label>
              </div>
            )}
          </div>
        </div>

        {/* Submit */}
        <div className="flex items-center gap-3">
          <button
            type="submit"
            disabled={isLoading}
            className="inline-flex items-center gap-2 rounded bg-[#00c8ff] px-4 py-2 text-xs font-bold text-[#050505] hover:bg-[#33d4ff] disabled:opacity-50 transition"
          >
            {isLoading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
            <span>{isLoading ? 'Simulating Operations...' : 'Run Operational Simulation'}</span>
          </button>
          <span className="text-[11px] text-[#666666]">
            Calls <code>POST /api/v1/simulate-operations</code> (never uses mock results)
          </span>
        </div>
      </form>

      {/* Error Banner */}
      {errorMsg && (
        <div className="flex items-center gap-2 rounded border border-[#ee0000]/40 bg-[#ee0000]/10 p-3 text-xs text-[#ee0000]">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{errorMsg}</span>
        </div>
      )}

      {/* Empty State */}
      {!simResult && !errorMsg && !isLoading && (
        <div className="rounded border border-dashed border-[#222222] bg-[#0a0a0a] p-4 text-center text-xs text-[#666666]">
          Enter operational inventory parameters above and click <strong>Run Operational Simulation</strong> to compare Baseline, Unmitigated, and Mitigated trajectories.
        </div>
      )}

      {/* Simulation Output */}
      {simResult && (
        <div className="space-y-4 pt-2 border-t border-[#1a1a1a]">
          {/* Warnings */}
          {Array.isArray(simResult.warnings) && simResult.warnings.length > 0 && (
            <div className="rounded border border-[#f5a623]/30 bg-[#f5a623]/10 p-3 space-y-1 text-[11px] text-[#f5a623]">
              {simResult.warnings.map((w: string, i: number) => (
                <div key={i} className="flex items-center gap-1.5">
                  <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                  <span>{w}</span>
                </div>
              ))}
            </div>
          )}

          {/* KPI Cards */}
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
            <div className="rounded border border-[#222222] bg-[#0b0b0b] p-3">
              <span className="text-[#666666] text-[10px] uppercase">Unmitigated Unmet</span>
              <strong className="block font-mono text-base text-[#ee0000] mt-0.5">
                {simResult.operational_comparison?.unmitigated_unmet_units?.toLocaleString()} units
              </strong>
              <span className="text-[10px] text-[#a5a5a5]">
                First stockout: Day {simResult.operational_comparison?.unmitigated_first_stockout_day ?? 'None'}
              </span>
            </div>
            <div className="rounded border border-[#222222] bg-[#0b0b0b] p-3">
              <span className="text-[#666666] text-[10px] uppercase">Mitigated Unmet</span>
              <strong className="block font-mono text-base text-[#00c8ff] mt-0.5">
                {simResult.operational_comparison?.mitigated_unmet_units?.toLocaleString()} units
              </strong>
              <span className="text-[10px] text-[#00df8f]">
                Recovered: {simResult.operational_comparison?.mitigation_recovery_pct}%
              </span>
            </div>
            <div className="rounded border border-[#222222] bg-[#0b0b0b] p-3">
              <span className="text-[#666666] text-[10px] uppercase">Component Value Exposed</span>
              <strong className="block font-mono text-base text-[#f7f7f7] mt-0.5">
                {simResult.component_value_exposure?.unmitigated?.total_exposed_crore !== null
                  ? `₹${simResult.component_value_exposure.unmitigated.total_exposed_crore} Cr`
                  : 'Unavailable (null)'}
              </strong>
              <span className="text-[10px] text-[#a5a5a5]">
                {simResult.component_value_exposure?.unmitigated?.status}
              </span>
            </div>
            <div className="rounded border border-[#222222] bg-[#0b0b0b] p-3">
              <span className="text-[#666666] text-[10px] uppercase">OEM Revenue-at-Risk</span>
              <strong className="block font-mono text-base text-[#f5a623] mt-0.5">
                {simResult.oem_revenue_at_risk?.unmitigated?.oem_revenue_at_risk_crore !== null
                  ? `₹${simResult.oem_revenue_at_risk.unmitigated.oem_revenue_at_risk_crore} Cr`
                  : 'Unavailable (null)'}
              </strong>
              <span className="text-[10px] text-[#a5a5a5]">
                {simResult.oem_revenue_at_risk?.unmitigated?.status}
              </span>
            </div>
          </div>

          {/* Inventory Trajectory SVG Chart */}
          {chartData && (
            <div className="rounded border border-[#1f1f1f] bg-[#090d16] p-3 space-y-2">
              <div className="flex items-center justify-between text-xs">
                <span className="font-semibold text-[#f7f7f7] flex items-center gap-1.5">
                  <Activity className="h-3.5 w-3.5 text-[#00c8ff]" />
                  Closing Inventory Trajectory — {chartData.compId} ({chartData.days} Days)
                </span>
                <div className="flex items-center gap-3 text-[10px] font-mono">
                  <span className="text-[#00df8f]">— Baseline</span>
                  <span className="text-[#ee0000]">— Unmitigated</span>
                  <span className="text-[#00c8ff]">— Mitigated</span>
                </div>
              </div>
              <svg viewBox={`0 0 ${chartData.width} ${chartData.height}`} className="w-full h-44">
                <polyline
                  fill="none"
                  stroke="#00df8f"
                  strokeWidth="2"
                  strokeDasharray="4 3"
                  points={chartData.basePoints}
                />
                <polyline
                  fill="none"
                  stroke="#ee0000"
                  strokeWidth="2"
                  points={chartData.unmitPoints}
                />
                <polyline
                  fill="none"
                  stroke="#00c8ff"
                  strokeWidth="2.5"
                  points={chartData.mitPoints}
                />
              </svg>
            </div>
          )}

          {/* Conservation & Financial Separation Footnote */}
          <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-[#a5a5a5]">
            <span className="inline-flex items-center gap-1 text-[#00df8f]">
              <ShieldCheck className="h-3.5 w-3.5" />
              Inventory Conservation Verified:{' '}
              {String(simResult.validation_checks?.mitigated_conservation_verified)}
            </span>
            <span>
              PCaR, Component Value Exposed, and OEM Revenue-at-Risk are strictly non-additive metrics.
            </span>
          </div>
        </div>
      )}
    </section>
  );
};
