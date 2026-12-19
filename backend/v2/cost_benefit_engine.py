"""Milestone 3: Transparent user-parameterized cost-benefit estimation engine.

Strictly enforces:
- data_type = USER_CONFIGURED_COST_BENEFIT_ESTIMATE
- yield_forecasted = False, price_forecasted = False, guaranteed_return = False
- All economic inputs are strictly user-supplied (zero fabricated mandi forecasts or yields).
- Rejects NaN, Inf, negatives, and inconsistent low/base/high yield ranges.
- Exposes stale single-day Agmarknet snapshot metadata only (never auto-injected into budgets).
"""

from __future__ import annotations

import csv
import math
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parent.parent
MARKET_PRICES_CSV = BACKEND_DIR / "data" / "processed" / "telangana_market_prices.csv"
STANDARD_IRRIGATION_EVENTS = (0, 1, 2, 4)
PRICE_SENSITIVITY_PCTS = (-20, -10, 0, 10, 20)


def _require_finite_nonneg(value: float, name: str) -> float:
    f = float(value)
    if not math.isfinite(f) or f < 0.0:
        raise ValueError(f"{name} must be a finite number >= 0.")
    return f


def calculate_cost_benefit(
    acreage: float,
    inputs_inr_per_acre: dict[str, float],
    irrigation_cost_per_event_inr: float,
    planned_irrigation_events: int,
    price_per_quintal_inr: float,
    price_source: str,
    yield_range_qtl_per_acre: dict[str, float],
    mitigation_actions_inr: list[dict[str, Any]] | None = None,
    dry_run: bool = True,
) -> dict[str, Any]:
    """Compute transparent per-acre and total-farm cost-benefit estimates from user inputs."""
    acres = float(acreage)
    if not math.isfinite(acres) or acres <= 0.0 or acres > 10000.0:
        raise ValueError("acreage must be a finite number in (0, 10000].")

    price = float(price_per_quintal_inr)
    if not math.isfinite(price) or price <= 0.0:
        raise ValueError("price_per_quintal_inr must be a finite number > 0.")

    irr_cost = _require_finite_nonneg(irrigation_cost_per_event_inr, "irrigation_cost_per_event_inr")
    if not isinstance(planned_irrigation_events, int) or not (0 <= planned_irrigation_events <= 20):
        raise ValueError("planned_irrigation_events must be an integer between 0 and 20.")

    cost_keys = ("seed", "fertilizer", "pesticide", "labor", "land_prep", "other")
    itemized: dict[str, float] = {}
    for k in cost_keys:
        itemized[k] = round(_require_finite_nonneg(inputs_inr_per_acre.get(k, 0.0), f"inputs.{k}"), 2)
    base_non_irr_cost = sum(itemized.values())
    irrigation_total_per_acre = round(irr_cost * planned_irrigation_events, 2)

    mitigation_out: list[dict[str, Any]] = []
    mitigation_total_per_acre = 0.0
    for act in mitigation_actions_inr or []:
        extra = _require_finite_nonneg(act["extra_cost_per_acre"], f"mitigation.{act['name']}")
        mitigation_total_per_acre += extra
        mitigation_out.append(
            {
                "name": str(act["name"]).strip(),
                "extra_cost_per_acre_inr": round(extra, 2),
                "extra_cost_farm_inr": round(extra * acres, 2),
                "extra_quintals_to_breakeven_per_acre": round(extra / price, 3),
            }
        )

    total_cost_per_acre = round(base_non_irr_cost + irrigation_total_per_acre + mitigation_total_per_acre, 2)
    total_cost_farm = round(total_cost_per_acre * acres, 2)

    y_low = _require_finite_nonneg(yield_range_qtl_per_acre["low"], "yield_range.low")
    y_base = _require_finite_nonneg(yield_range_qtl_per_acre["base"], "yield_range.base")
    y_high = _require_finite_nonneg(yield_range_qtl_per_acre["high"], "yield_range.high")
    if not (y_low <= y_base <= y_high):
        raise ValueError("yield_range_qtl_per_acre must satisfy low <= base <= high.")

    rev_per_acre = {
        "low": round(y_low * price, 2),
        "base": round(y_base * price, 2),
        "high": round(y_high * price, 2),
    }
    rev_farm = {k: round(v * acres, 2) for k, v in rev_per_acre.items()}

    net_per_acre = {k: round(rev_per_acre[k] - total_cost_per_acre, 2) for k in ("low", "base", "high")}
    net_farm = {k: round(v * acres, 2) for k, v in net_per_acre.items()}

    breakeven_yield = round(total_cost_per_acre / price, 3)
    breakeven_price = round(total_cost_per_acre / y_base, 2) if y_base > 0.0 else None
    breakeven_price_note = (
        None if y_base > 0.0 else "Undefined because user-supplied base yield is 0 qtl/acre."
    )

    # Irrigation cost comparison across standard event budgets (cost delta only, NO fake yield gain!)
    irrigation_cost_comparison = []
    for ev_count in STANDARD_IRRIGATION_EVENTS:
        ev_cost_per_acre = round(base_non_irr_cost + mitigation_total_per_acre + irr_cost * ev_count, 2)
        delta_vs_planned = round(ev_cost_per_acre - total_cost_per_acre, 2)
        irrigation_cost_comparison.append(
            {
                "events_per_season": ev_count,
                "irrigation_cost_per_acre_inr": round(irr_cost * ev_count, 2),
                "total_cost_per_acre_inr": ev_cost_per_acre,
                "total_cost_farm_inr": round(ev_cost_per_acre * acres, 2),
                "delta_vs_planned_per_acre_inr": delta_vs_planned,
                "breakeven_yield_qtl_per_acre": round(ev_cost_per_acre / price, 3),
                "extra_qtl_to_offset_vs_rainfed": round((irr_cost * ev_count) / price, 3),
            }
        )

    # Price sensitivity matrix (-20% .. +20% around user price)
    price_sensitivity = []
    for pct in PRICE_SENSITIVITY_PCTS:
        adj_price = round(price * (1.0 + pct / 100.0), 2)
        adj_rev_base = adj_price * y_base
        price_sensitivity.append(
            {
                "price_change_pct": pct,
                "price_per_quintal_inr": adj_price,
                "base_revenue_per_acre_inr": round(adj_rev_base, 2),
                "base_net_margin_per_acre_inr": round(adj_rev_base - total_cost_per_acre, 2),
                "base_net_margin_farm_inr": round((adj_rev_base - total_cost_per_acre) * acres, 2),
                "breakeven_yield_qtl_per_acre": round(total_cost_per_acre / adj_price, 3),
            }
        )

    return {
        "data_type": "USER_CONFIGURED_COST_BENEFIT_ESTIMATE",
        "dry_run": bool(dry_run),
        "yield_forecasted": False,
        "price_forecasted": False,
        "guaranteed_return": False,
        "acreage": round(acres, 3),
        "price_per_quintal_inr": round(price, 2),
        "price_source": price_source,
        "yield_range_qtl_per_acre": {"low": y_low, "base": y_base, "high": y_high},
        "itemized_cost_per_acre_inr": {
            **itemized,
            "irrigation_planned": irrigation_total_per_acre,
            "mitigation_actions": round(mitigation_total_per_acre, 2),
        },
        "total_cost_per_acre_inr": total_cost_per_acre,
        "total_cost_farm_inr": total_cost_farm,
        "gross_revenue_range_per_acre_inr": rev_per_acre,
        "gross_revenue_range_farm_inr": rev_farm,
        "net_margin_range_per_acre_inr": net_per_acre,
        "net_margin_range_farm_inr": net_farm,
        "breakeven_yield_qtl_per_acre": breakeven_yield,
        "breakeven_price_per_quintal_inr": breakeven_price,
        "breakeven_price_note": breakeven_price_note,
        "mitigation_actions": mitigation_out,
        "irrigation_cost_comparison": irrigation_cost_comparison,
        "price_sensitivity_matrix": price_sensitivity,
        "assumptions": [
            "All cultivation costs, irrigation cost per event, yield range, and harvest price are strictly user-provided.",
            "Revenue = user_yield_qtl_per_acre * user_price_per_quintal_inr; net margin excludes unentered taxes, transport, interest, or land rent.",
            "Irrigation event comparison shows incremental cost & break-even yield only — NOT assumed yield gains.",
        ],
        "limitations": [
            "Repository has NO multi-year mandi price series, NO MSP table, NO CACP cost curves, and NO district yield ground truth.",
            "telangana_market_prices.csv is a stale single-day snapshot (2026-12-18) and is NOT auto-used in calculations.",
            "Do not treat estimated margins as guaranteed financial returns.",
        ],
    }


def get_market_snapshot_metadata(commodity: str | None = None) -> dict[str, Any]:
    """Return read-only metadata about the stale single-day Agmarknet snapshot CSV."""
    if not MARKET_PRICES_CSV.exists():
        return {
            "available": False,
            "data_type": "MARKET_SNAPSHOT_UNAVAILABLE",
            "stale_single_day_snapshot": True,
        }

    arrival_dates: set[str] = set()
    commodities: dict[str, int] = {}
    row_count = 0
    filt = commodity.strip().lower() if commodity and commodity.strip() else None

    with MARKET_PRICES_CSV.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        for row in reader:
            comm = (row.get("Commodity") or "").strip()
            if filt and filt not in comm.lower():
                continue
            row_count += 1
            ad = (row.get("Arrival_Date") or "").strip()
            if ad:
                arrival_dates.add(ad)
            if comm:
                commodities[comm] = commodities.get(comm, 0) + 1

    sorted_comms = [
        {"commodity": k, "row_count": commodities[k]}
        for k in sorted(commodities.keys())
    ]
    return {
        "available": True,
        "data_type": "STALE_SINGLE_DAY_MARKET_SNAPSHOT_METADATA",
        "source_file": "telangana_market_prices.csv",
        "stale_single_day_snapshot": True,
        "arrival_dates": sorted(arrival_dates),
        "commodity_filter": commodity.strip() if commodity and commodity.strip() else None,
        "row_count": row_count,
        "distinct_commodities_count": len(sorted_comms),
        "available_commodities": sorted_comms,
        "suitable_for_harvest_price_forecast": False,
        "warning": (
            "Single-day Agmarknet snapshot only (no multi-year price history or MSP series). "
            "NOT suitable as a harvest price forecast; NOT auto-injected into cost-benefit calculations."
        ),
    }
