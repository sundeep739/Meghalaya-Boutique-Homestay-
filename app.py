import json
from dataclasses import dataclass, asdict
from io import BytesIO

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

st.set_page_config(page_title="Homestay Model V3", layout="wide")

# =========================================================
# Helpers
# =========================================================

def inr(x):
    if x is None or (isinstance(x, float) and np.isnan(x)):
        return "NA"
    return f"₹{x:,.0f}"


def pct(x):
    if x is None or (isinstance(x, float) and np.isnan(x)):
        return "NA"
    return f"{x*100:.1f}%"


def xnpv(rate_annual, cashflows):
    monthly_rate = rate_annual / 12
    return sum(cf / ((1 + monthly_rate) ** i) for i, cf in enumerate(cashflows))


def xirr_monthly(cashflows):
    if not any(cf < 0 for cf in cashflows) or not any(cf > 0 for cf in cashflows):
        return np.nan
    low, high = -0.99, 1.0
    for _ in range(200):
        mid = (low + high) / 2
        val = sum(cf / ((1 + mid) ** i) for i, cf in enumerate(cashflows))
        if abs(val) < 1e-7:
            return mid
        if val > 0:
            low = mid
        else:
            high = mid
    return mid


def annualize_monthly_irr(monthly_irr):
    if monthly_irr is None or (isinstance(monthly_irr, float) and np.isnan(monthly_irr)):
        return np.nan
    return (1 + monthly_irr) ** 12 - 1


def build_seasonality(name):
    profiles = {
        "Balanced": np.array([0.80, 0.82, 0.88, 0.92, 1.00, 1.08, 1.15, 1.18, 1.05, 0.95, 0.88, 0.85]),
        "Peak Summer": np.array([0.75, 0.78, 0.85, 0.95, 1.05, 1.18, 1.25, 1.22, 1.02, 0.92, 0.85, 0.78]),
        "Monsoon Dip": np.array([0.88, 0.90, 0.95, 1.00, 1.02, 0.92, 0.75, 0.78, 1.00, 1.08, 1.15, 1.12]),
        "Flat": np.array([1.0] * 12),
    }
    arr = profiles[name].astype(float)
    return arr / arr.mean()


def location_defaults(location):
    presets = {
        "Shillong": {"adr": 4500, "land_rate": 7000, "payroll": 1200000, "utilities": 360000, "marketing": 250000, "site_dev": 700000, "lease_yield": 0.070, "jv_share": 0.16},
        "Tura": {"adr": 3800, "land_rate": 3000, "payroll": 900000, "utilities": 300000, "marketing": 180000, "site_dev": 500000, "lease_yield": 0.065, "jv_share": 0.14},
        "Jowai": {"adr": 3500, "land_rate": 2500, "payroll": 840000, "utilities": 280000, "marketing": 160000, "site_dev": 450000, "lease_yield": 0.060, "jv_share": 0.13},
        "Custom": {"adr": 3800, "land_rate": 3000, "payroll": 900000, "utilities": 300000, "marketing": 180000, "site_dev": 500000, "lease_yield": 0.065, "jv_share": 0.14},
    }
    return presets[location]


def pmt(principal, annual_rate, months):
    if principal <= 0 or months <= 0:
        return 0.0
    r = annual_rate / 12
    if r == 0:
        return principal / months
    return principal * r / (1 - (1 + r) ** (-months))


def df_to_excel_bytes(named_dfs):
    output = BytesIO()
    with pd.ExcelWriter(output, engine="openpyxl") as writer:
        for name, df in named_dfs.items():
            df.to_excel(writer, sheet_name=name[:31], index=False)
    output.seek(0)
    return output.getvalue()

# =========================================================
# Config
# =========================================================

@dataclass
class ModelConfig:
    location: str
    years: int
    rooms: int
    plot_size: int
    seasonality_name: str

    adr_y1: float
    occupancy_y1: float
    occupancy_y2: float
    occupancy_stabilized: float
    adr_growth: float

    leakage_pct: float
    fnb_pct: float
    tours_pct: float
    other_pct: float

    payroll_annual: float
    utilities_annual: float
    repairs_annual: float
    admin_annual: float
    marketing_annual: float
    insurance_annual: float
    transport_annual: float
    ota_pct: float
    hk_pct: float
    fnb_cost_pct: float
    other_var_cost_pct: float
    replacement_reserve_pct: float
    cost_inflation: float

    project_cost: float
    contingency_pct: float
    preopening_burn_per_month: float
    construction_months: int

    project_debt_pct: float
    land_debt_pct: float
    project_rate: float
    land_rate_interest: float
    moratorium_months: int
    repayment_months: int
    land_loan_months: int
    processing_fee_pct: float
    loan_misc: float

    land_rate: float
    stamp_pct: float
    legal_cost: float
    site_dev_cost: float
    annual_lease_rent: float
    lease_escalation: float
    jv_revenue_share: float

    tax_rate: float
    discount_rate: float
    exit_ebitda_multiple: float

    # incentive assumptions
    tourism_emi_support: float
    tourism_bonus: float
    unnati_capex_pct: float
    unnati_capex_cap: float
    unnati_interest_subvention: float
    miipp_interest_subvention: float
    gst_reimbursement_annual: float
    incentive_delay_months: int

# =========================================================
# Incentives engine
# =========================================================

def incentive_profile(level: str):
    profiles = {
        "None": {
            "tourism_emi_factor": 0.0,
            "bonus_factor": 0.0,
            "unnati_capex_factor": 0.0,
            "interest_subvention_factor": 0.0,
            "gst_factor": 0.0,
            "delay_add": 12,
        },
        "Conservative": {
            "tourism_emi_factor": 1.0,
            "bonus_factor": 0.0,
            "unnati_capex_factor": 0.0,
            "interest_subvention_factor": 0.25,
            "gst_factor": 0.0,
            "delay_add": 6,
        },
        "Base": {
            "tourism_emi_factor": 1.0,
            "bonus_factor": 0.5,
            "unnati_capex_factor": 0.50,
            "interest_subvention_factor": 0.50,
            "gst_factor": 0.50,
            "delay_add": 3,
        },
        "Optimistic": {
            "tourism_emi_factor": 1.0,
            "bonus_factor": 1.0,
            "unnati_capex_factor": 1.0,
            "interest_subvention_factor": 1.0,
            "gst_factor": 1.0,
            "delay_add": 0,
        },
    }
    return profiles[level]

# =========================================================
# Core model
# =========================================================

def run_model(cfg: ModelConfig, mode: str, incentive_level: str):
    months = cfg.years * 12
    seasonality = np.tile(build_seasonality(cfg.seasonality_name), cfg.years)
    days = np.array([31,28,31,30,31,30,31,31,30,31,30,31] * cfg.years)
    years_idx = np.arange(months) // 12
    labels = [f"Y{(i//12)+1}-M{(i%12)+1}" for i in range(months)]

    ip = incentive_profile(incentive_level)

    # Capital
    land_cost = cfg.plot_size * cfg.land_rate if mode == "Buy" else 0
    stamp_cost = land_cost * cfg.stamp_pct if mode == "Buy" else 0
    project_cost_total = cfg.project_cost * (1 + cfg.contingency_pct)
    land_acq_total = (land_cost + stamp_cost + cfg.legal_cost + cfg.site_dev_cost) if mode == "Buy" else (cfg.legal_cost + cfg.site_dev_cost)

    project_loan = project_cost_total * cfg.project_debt_pct
    project_equity = project_cost_total - project_loan

    land_loan = land_cost * cfg.land_debt_pct if mode == "Buy" else 0
    land_equity = land_cost - land_loan if mode == "Buy" else 0

    upfront_fees = project_loan * cfg.processing_fee_pct + cfg.loan_misc
    initial_equity = project_equity + land_equity + stamp_cost + cfg.legal_cost + cfg.site_dev_cost + upfront_fees

    # Debt service
    effective_project_rate = max(0.0, cfg.project_rate - (cfg.unnati_interest_subvention + cfg.miipp_interest_subvention) * ip["interest_subvention_factor"])
    accrued_interest = project_loan * effective_project_rate * (cfg.moratorium_months / 12)
    adj_project_loan = project_loan + accrued_interest
    project_emi = pmt(adj_project_loan, effective_project_rate, cfg.repayment_months)
    land_emi = pmt(land_loan, cfg.land_rate_interest, cfg.land_loan_months) if land_loan > 0 else 0

    # Revenue schedule
    occ = np.zeros(months)
    adr = np.zeros(months)
    total_revenue = np.zeros(months)
    net_room_revenue = np.zeros(months)
    fnb_revenue = np.zeros(months)
    tours_revenue = np.zeros(months)
    other_revenue = np.zeros(months)

    operations_start = cfg.construction_months

    for m in range(months):
        y = years_idx[m]
        if m < operations_start:
            continue
        if y == 0:
            base_occ = cfg.occupancy_y1
        elif y == 1:
            base_occ = cfg.occupancy_y2
        else:
            base_occ = cfg.occupancy_stabilized
        occ[m] = min(0.95, base_occ * seasonality[m])
        adr[m] = cfg.adr_y1 * ((1 + cfg.adr_growth) ** y)
        gross_room = cfg.rooms * days[m] * occ[m] * adr[m]
        net_room = gross_room * (1 - cfg.leakage_pct)
        fnb = net_room * cfg.fnb_pct
        tours = net_room * cfg.tours_pct
        other = net_room * cfg.other_pct
        net_room_revenue[m] = net_room
        fnb_revenue[m] = fnb
        tours_revenue[m] = tours
        other_revenue[m] = other
        total_revenue[m] = net_room + fnb + tours + other

    # Opex
    ota_cost = net_room_revenue * cfg.ota_pct
    hk_cost = net_room_revenue * cfg.hk_pct
    fnb_cost = fnb_revenue * cfg.fnb_cost_pct
    other_var_cost = (tours_revenue + other_revenue) * cfg.other_var_cost_pct
    replacement_reserve = total_revenue * cfg.replacement_reserve_pct

    fixed_cost = np.zeros(months)
    lease_cost = np.zeros(months)
    jv_cost = np.zeros(months)
    preopening = np.zeros(months)

    for m in range(months):
        y = years_idx[m]
        infl = (1 + cfg.cost_inflation) ** y
        fixed_cost[m] = (
            cfg.payroll_annual + cfg.utilities_annual + cfg.repairs_annual + cfg.admin_annual +
            cfg.marketing_annual + cfg.insurance_annual + cfg.transport_annual
        ) * infl / 12
        if m < operations_start:
            preopening[m] = cfg.preopening_burn_per_month
        if mode == "Lease" and m >= operations_start:
            lease_cost[m] = (cfg.annual_lease_rent * ((1 + cfg.lease_escalation) ** y)) / 12
        if mode == "JV" and m >= operations_start:
            jv_cost[m] = total_revenue[m] * cfg.jv_revenue_share

    total_opex = ota_cost + hk_cost + fnb_cost + other_var_cost + replacement_reserve + fixed_cost + lease_cost + jv_cost
    ebitda = total_revenue - total_opex

    # Incentives cash flow
    emi_support = np.zeros(months)
    bonus = np.zeros(months)
    capex_subsidy = np.zeros(months)
    gst_reimbursement = np.zeros(months)

    delay = cfg.incentive_delay_months + ip["delay_add"]
    support_start = operations_start + delay

    tourism_emi_total = cfg.tourism_emi_support * ip["tourism_emi_factor"]
    for i in range(12):
        idx = support_start + i
        if idx < months:
            emi_support[idx] = tourism_emi_total / 12

    if support_start < months:
        bonus[min(months - 1, support_start)] = cfg.tourism_bonus * ip["bonus_factor"]

    eligible_capex_subsidy = min(project_cost_total * cfg.unnati_capex_pct, cfg.unnati_capex_cap)
    capex_subsidy_month = min(months - 1, support_start + 2)
    capex_subsidy[capex_subsidy_month] = eligible_capex_subsidy * ip["unnati_capex_factor"]

    for m in range(months):
        if m >= support_start:
            gst_reimbursement[m] = (cfg.gst_reimbursement_annual * ip["gst_factor"]) / 12

    total_incentives = emi_support + bonus + capex_subsidy + gst_reimbursement

    # Debt service timing
    project_debt_service = np.zeros(months)
    project_start = cfg.construction_months + cfg.moratorium_months
    for m in range(project_start, min(months, project_start + cfg.repayment_months)):
        project_debt_service[m] = project_emi

    land_debt_service = np.zeros(months)
    if land_loan > 0:
        for m in range(min(months, cfg.land_loan_months)):
            land_debt_service[m] = land_emi

    total_debt_service = project_debt_service + land_debt_service

    # Tax proxy
    depreciation = np.zeros(months)
    annual_dep = cfg.project_cost / 15
    for m in range(operations_start, months):
        depreciation[m] = annual_dep / 12
    interest_proxy = total_debt_service * 0.55  # simplified placeholder
    taxable_income = ebitda - depreciation - interest_proxy
    tax = np.where(taxable_income > 0, taxable_income * cfg.tax_rate, 0)

    # Equity cash flow
    cash_flow = ebitda - total_debt_service - tax + total_incentives - preopening
    cash_flow[0] -= initial_equity

    # Terminal value
    trailing_12_ebitda = ebitda[max(0, months - 12):].sum()
    terminal_value = trailing_12_ebitda * cfg.exit_ebitda_multiple
    if mode == "Lease":
        terminal_value *= 0.75
    if mode == "JV":
        terminal_value *= 0.70
    cash_flow[-1] += terminal_value

    monthly_irr = xirr_monthly(cash_flow.tolist())
    annual_irr = annualize_monthly_irr(monthly_irr)
    npv = xnpv(cfg.discount_rate, cash_flow.tolist())
    cumulative_cf = np.cumsum(cash_flow)
    payback_month = next((i + 1 for i, v in enumerate(cumulative_cf) if v > 0), None)

    annual = pd.DataFrame({
        "Year": np.arange(1, cfg.years + 1),
        "Revenue": [total_revenue[i*12:(i+1)*12].sum() for i in range(cfg.years)],
        "EBITDA": [ebitda[i*12:(i+1)*12].sum() for i in range(cfg.years)],
        "Debt Service": [total_debt_service[i*12:(i+1)*12].sum() for i in range(cfg.years)],
        "Incentives": [total_incentives[i*12:(i+1)*12].sum() for i in range(cfg.years)],
        "Tax": [tax[i*12:(i+1)*12].sum() for i in range(cfg.years)],
        "Cash Flow": [cash_flow[i*12:(i+1)*12].sum() for i in range(cfg.years)],
        "Avg Occupancy": [occ[i*12:(i+1)*12].mean() for i in range(cfg.years)],
        "Avg ADR": [adr[i*12:(i+1)*12].mean() for i in range(cfg.years)],
    })
    annual["EBITDA Margin"] = annual["EBITDA"] / annual["Revenue"].replace(0, np.nan)
    annual["DSCR"] = annual["EBITDA"] / annual["Debt Service"].replace(0, np.nan)
    annual["Cash ROI"] = annual["Cash Flow"] / initial_equity if initial_equity > 0 else np.nan

    stab_year = 3 if cfg.years >= 3 else cfg.years
    stab = annual[annual["Year"] == stab_year].iloc[0]

    cash_roi = stab["Cash Flow"] / initial_equity if initial_equity > 0 else np.nan
    contribution_margin_ratio = 1 - (cfg.ota_pct + cfg.hk_pct + cfg.fnb_pct * cfg.fnb_cost_pct + (cfg.tours_pct + cfg.other_pct) * cfg.other_var_cost_pct)
    annual_room_capacity_value = cfg.rooms * 365 * max(stab["Avg ADR"], 1) * (1 - cfg.leakage_pct) * contribution_margin_ratio
    fixed_commitment = stab["Debt Service"] + stab["Revenue"] * cfg.replacement_reserve_pct + (cfg.payroll_annual + cfg.utilities_annual + cfg.repairs_annual + cfg.admin_annual + cfg.marketing_annual + cfg.insurance_annual + cfg.transport_annual)
    if mode == "Lease":
        fixed_commitment += cfg.annual_lease_rent
    breakeven_occ = fixed_commitment / annual_room_capacity_value if annual_room_capacity_value > 0 else np.nan

    # Thresholds
    min_adr_needed = fixed_commitment / max(cfg.rooms * 365 * max(stab["Avg Occupancy"], 0.01) * (1 - cfg.leakage_pct) * contribution_margin_ratio, 1)
    max_land_price = np.nan
    if mode == "Buy":
        target_equity = initial_equity
        if cash_roi < 0.18:
            excess_equity = max(0, initial_equity - (stab["Cash Flow"] / 0.18 if stab["Cash Flow"] > 0 else 0))
            max_land_total = max(0, land_cost - excess_equity)
            max_land_price = max_land_total / cfg.plot_size if cfg.plot_size > 0 else np.nan
        else:
            max_land_price = cfg.land_rate

    # Decision logic
    decision = "MAYBE"
    reasons = []
    if pd.isna(annual_irr) or annual_irr < 0.12 or npv < 0 or (payback_month is None or payback_month > 120) or (not pd.isna(breakeven_occ) and breakeven_occ > 0.55):
        decision = "NO-GO"
    elif annual_irr > 0.18 and npv > 0 and payback_month is not None and payback_month < 96 and (pd.isna(stab["DSCR"]) or stab["DSCR"] > 1.5) and (pd.isna(breakeven_occ) or breakeven_occ < 0.45):
        decision = "GO"

    if pd.notna(annual_irr):
        reasons.append(f"Equity IRR is {pct(annual_irr)}")
    if pd.notna(npv):
        reasons.append(f"NPV is {inr(npv)}")
    if payback_month:
        reasons.append(f"Payback is about {payback_month} months")
    else:
        reasons.append("Project does not pay back within the model period")
    if pd.notna(breakeven_occ):
        reasons.append(f"Break-even occupancy is {pct(breakeven_occ)}")
    if incentive_level != "None":
        reasons.append(f"Decision includes {incentive_level.lower()} incentive assumptions")

    # Plain-English viability explanation
    viability_text = []
    viability_text.append(f"This project needs about {pct(breakeven_occ)} occupancy to cover fixed commitments." if pd.notna(breakeven_occ) else "Break-even occupancy could not be calculated.")
    viability_text.append(f"At stabilized performance, annual cash ROI is {pct(cash_roi)}." if pd.notna(cash_roi) else "Cash ROI could not be calculated.")
    viability_text.append(f"Minimum ADR needed at current occupancy is about {inr(min_adr_needed)}.")
    if mode == "Buy" and pd.notna(max_land_price):
        viability_text.append(f"To meet a rough 18% cash ROI target, max land price is around {inr(max_land_price)}/sq ft.")

    monthly_df = pd.DataFrame({
        "Label": labels,
        "Month": np.arange(1, months + 1),
        "Occupancy": occ,
        "ADR": adr,
        "Revenue": total_revenue,
        "EBITDA": ebitda,
        "Debt Service": total_debt_service,
        "Incentives": total_incentives,
        "Tax": tax,
        "Cash Flow": cash_flow,
    })

    metrics = {
        "Mode": mode,
        "Incentives": incentive_level,
        "Initial Equity": initial_equity,
        "Stabilized Revenue": stab["Revenue"],
        "Stabilized EBITDA": stab["EBITDA"],
        "Stabilized DSCR": stab["DSCR"],
        "Cash ROI": cash_roi,
        "IRR": annual_irr,
        "NPV": npv,
        "Payback Month": payback_month,
        "Break-even Occupancy": breakeven_occ,
        "Min ADR Needed": min_adr_needed,
        "Max Land Price": max_land_price,
        "Decision": decision,
        "Reasons": reasons,
        "Viability Text": viability_text,
    }
    return monthly_df, annual, metrics

# =========================================================
# UI
# =========================================================

st.title("Meghalaya Boutique Homestay Model V3")
st.caption("Simple decision-maker mode plus expert underwriting mode")

if "saved_scenarios" not in st.session_state:
    st.session_state.saved_scenarios = {}

mode_ui = st.radio("Choose Interface", ["Simple Mode", "Expert Mode"], horizontal=True)
location = st.selectbox("Location", ["Shillong", "Tura", "Jowai", "Custom"], index=1)
defs = location_defaults(location)

with st.sidebar:
    st.header("Scenario")
    scenario_name = st.text_input("Scenario Name", "Base Case")
    incentive_level = st.selectbox("Incentive View", ["None", "Conservative", "Base", "Optimistic"], index=2)
    structure_mode_default = st.selectbox("Primary Structure", ["Lease", "JV", "Buy"], index=0)

    if mode_ui == "Simple Mode":
        st.header("Simple Inputs")
        years = st.slider("Model Years", 5, 15, 10)
        rooms = st.number_input("Rooms", 5, 50, 10)
        plot_size = st.number_input("Plot Size (sq ft)", 2000, 50000, 5000, step=500)
        adr_y1 = st.number_input("Expected Average Room Rate", 1000, 20000, int(defs["adr"]), step=100)
        occupancy_stabilized = st.slider("Expected Stabilized Occupancy", 0.10, 0.95, 0.48, 0.01)
        occupancy_y1 = max(0.10, occupancy_stabilized - 0.13)
        occupancy_y2 = max(0.10, occupancy_stabilized - 0.06)
        project_cost = st.number_input("Estimated Project Cost", 1000000, 100000000, 8000000, step=100000)
        land_rate = st.number_input("Land Rate / sq ft", 100, 50000, int(defs["land_rate"]), step=100)
        annual_lease_rent = st.number_input("Annual Lease Rent", 0, 30000000, int(plot_size * land_rate * defs["lease_yield"]), step=50000)
        jv_revenue_share = st.slider("JV Revenue Share", 0.00, 0.50, float(defs["jv_share"]), 0.01)
        project_rate = st.slider("Loan Rate", 0.00, 0.20, 0.115, 0.0025)
        seasonality_name = "Balanced"
        # guided defaults
        adr_growth = 0.05
        leakage_pct = 0.03
        fnb_pct = 0.12
        tours_pct = 0.04
        other_pct = 0.02
        payroll_annual = defs["payroll"]
        utilities_annual = defs["utilities"]
        repairs_annual = 240000
        admin_annual = 180000
        marketing_annual = defs["marketing"]
        insurance_annual = 60000
        transport_annual = 120000
        ota_pct = 0.18
        hk_pct = 0.05
        fnb_cost_pct = 0.35
        other_var_cost_pct = 0.20
        replacement_reserve_pct = 0.03
        cost_inflation = 0.06
        contingency_pct = 0.10
        preopening_burn_per_month = 100000
        construction_months = 9
        project_debt_pct = 0.90
        land_debt_pct = 0.00
        land_rate_interest = 0.125
        moratorium_months = 12
        repayment_months = 108
        land_loan_months = 120
        processing_fee_pct = 0.015
        loan_misc = 75000
        stamp_pct = 0.08
        legal_cost = 300000
        site_dev_cost = defs["site_dev"]
        lease_escalation = 0.05
        tax_rate = 0.25
        discount_rate = 0.14
        exit_ebitda_multiple = 8.0
        tourism_emi_support = 1000000
        tourism_bonus = 500000
        unnati_capex_pct = 0.30
        unnati_capex_cap = 3000000
        unnati_interest_subvention = 0.03
        miipp_interest_subvention = 0.02
        gst_reimbursement_annual = 300000
        incentive_delay_months = 3
    else:
        st.header("Expert Inputs")
        years = st.slider("Model Years", 5, 15, 10)
        rooms = st.number_input("Rooms", 5, 50, 10)
        plot_size = st.number_input("Plot Size (sq ft)", 2000, 50000, 5000, step=500)
        seasonality_name = st.selectbox("Seasonality", ["Balanced", "Peak Summer", "Monsoon Dip", "Flat"], index=0)
        adr_y1 = st.number_input("ADR Year 1", 1000, 20000, int(defs["adr"]), step=100)
        occupancy_y1 = st.slider("Occupancy Y1", 0.10, 0.90, 0.35, 0.01)
        occupancy_y2 = st.slider("Occupancy Y2", 0.10, 0.90, 0.42, 0.01)
        occupancy_stabilized = st.slider("Occupancy Stabilized", 0.10, 0.95, 0.48, 0.01)
        adr_growth = st.slider("ADR Growth", 0.00, 0.15, 0.05, 0.005)
        leakage_pct = st.slider("Leakage", 0.00, 0.20, 0.03, 0.005)
        fnb_pct = st.slider("F&B %", 0.00, 0.50, 0.12, 0.01)
        tours_pct = st.slider("Tours %", 0.00, 0.20, 0.04, 0.01)
        other_pct = st.slider("Other %", 0.00, 0.20, 0.02, 0.01)
        payroll_annual = st.number_input("Payroll", 300000, 7000000, int(defs["payroll"]), step=50000)
        utilities_annual = st.number_input("Utilities", 100000, 2000000, int(defs["utilities"]), step=25000)
        repairs_annual = st.number_input("Repairs", 100000, 2000000, 240000, step=25000)
        admin_annual = st.number_input("Admin", 50000, 1000000, 180000, step=25000)
        marketing_annual = st.number_input("Marketing", 50000, 2500000, int(defs["marketing"]), step=25000)
        insurance_annual = st.number_input("Insurance", 25000, 500000, 60000, step=5000)
        transport_annual = st.number_input("Transport", 25000, 1000000, 120000, step=10000)
        ota_pct = st.slider("OTA %", 0.00, 0.35, 0.18, 0.01)
        hk_pct = st.slider("Housekeeping %", 0.00, 0.15, 0.05, 0.005)
        fnb_cost_pct = st.slider("F&B Cost %", 0.00, 0.80, 0.35, 0.01)
        other_var_cost_pct = st.slider("Other Var Cost %", 0.00, 0.80, 0.20, 0.01)
        replacement_reserve_pct = st.slider("Replacement Reserve %", 0.00, 0.10, 0.03, 0.005)
        cost_inflation = st.slider("Cost Inflation", 0.00, 0.15, 0.06, 0.005)
        project_cost = st.number_input("Project Cost", 1000000, 100000000, 8000000, step=100000)
        contingency_pct = st.slider("Contingency %", 0.00, 0.30, 0.10, 0.01)
        preopening_burn_per_month = st.number_input("Preopening Burn / Month", 0, 1000000, 100000, step=10000)
        construction_months = st.slider("Construction Months", 3, 24, 9)
        project_debt_pct = st.slider("Project Debt %", 0.00, 0.95, 0.90, 0.01)
        land_debt_pct = st.slider("Land Debt %", 0.00, 0.80, 0.00, 0.01)
        project_rate = st.slider("Project Rate", 0.00, 0.20, 0.115, 0.0025)
        land_rate_interest = st.slider("Land Loan Rate", 0.00, 0.20, 0.125, 0.0025)
        moratorium_months = st.slider("Moratorium", 0, 24, 12)
        repayment_months = st.slider("Repayment Months", 12, 240, 108)
        land_loan_months = st.slider("Land Loan Months", 12, 240, 120)
        processing_fee_pct = st.slider("Processing Fee %", 0.00, 0.05, 0.015, 0.001)
        loan_misc = st.number_input("Loan Misc", 0, 1000000, 75000, step=5000)
        land_rate = st.number_input("Land Rate / sq ft", 100, 50000, int(defs["land_rate"]), step=100)
        stamp_pct = st.slider("Stamp %", 0.00, 0.15, 0.08, 0.005)
        legal_cost = st.number_input("Legal Cost", 0, 2000000, 300000, step=25000)
        site_dev_cost = st.number_input("Site Dev Cost", 0, 5000000, int(defs["site_dev"]), step=25000)
        annual_lease_rent = st.number_input("Annual Lease Rent", 0, 30000000, int(plot_size * land_rate * defs["lease_yield"]), step=50000)
        lease_escalation = st.slider("Lease Escalation", 0.00, 0.15, 0.05, 0.005)
        jv_revenue_share = st.slider("JV Revenue Share", 0.00, 0.50, float(defs["jv_share"]), 0.01)
        tax_rate = st.slider("Tax Rate", 0.00, 0.40, 0.25, 0.01)
        discount_rate = st.slider("Discount Rate", 0.00, 0.30, 0.14, 0.01)
        exit_ebitda_multiple = st.slider("Exit EBITDA Multiple", 0.0, 15.0, 8.0, 0.5)
        st.subheader("Incentive Inputs")
        tourism_emi_support = st.number_input("Tourism EMI Support", 0, 5000000, 1000000, step=50000)
        tourism_bonus = st.number_input("Tourism Bonus", 0, 5000000, 500000, step=50000)
        unnati_capex_pct = st.slider("UNNATI Capex Subsidy %", 0.00, 0.50, 0.30, 0.01)
        unnati_capex_cap = st.number_input("UNNATI Capex Cap", 0, 10000000, 3000000, step=50000)
        unnati_interest_subvention = st.slider("UNNATI Interest Subvention", 0.00, 0.10, 0.03, 0.005)
        miipp_interest_subvention = st.slider("MIIPP Interest Subvention", 0.00, 0.10, 0.02, 0.005)
        gst_reimbursement_annual = st.number_input("GST Reimbursement Annual", 0, 5000000, 300000, step=25000)
        incentive_delay_months = st.slider("Incentive Delay Months", 0, 24, 3)

cfg = ModelConfig(
    location=location, years=years, rooms=rooms, plot_size=plot_size, seasonality_name=seasonality_name,
    adr_y1=adr_y1, occupancy_y1=occupancy_y1, occupancy_y2=occupancy_y2, occupancy_stabilized=occupancy_stabilized,
    adr_growth=adr_growth, leakage_pct=leakage_pct, fnb_pct=fnb_pct, tours_pct=tours_pct, other_pct=other_pct,
    payroll_annual=payroll_annual, utilities_annual=utilities_annual, repairs_annual=repairs_annual, admin_annual=admin_annual,
    marketing_annual=marketing_annual, insurance_annual=insurance_annual, transport_annual=transport_annual,
    ota_pct=ota_pct, hk_pct=hk_pct, fnb_cost_pct=fnb_cost_pct, other_var_cost_pct=other_var_cost_pct,
    replacement_reserve_pct=replacement_reserve_pct, cost_inflation=cost_inflation,
    project_cost=project_cost, contingency_pct=contingency_pct, preopening_burn_per_month=preopening_burn_per_month,
    construction_months=construction_months, project_debt_pct=project_debt_pct, land_debt_pct=land_debt_pct,
    project_rate=project_rate, land_rate_interest=land_rate_interest, moratorium_months=moratorium_months,
    repayment_months=repayment_months, land_loan_months=land_loan_months, processing_fee_pct=processing_fee_pct,
    loan_misc=loan_misc, land_rate=land_rate, stamp_pct=stamp_pct, legal_cost=legal_cost, site_dev_cost=site_dev_cost,
    annual_lease_rent=annual_lease_rent, lease_escalation=lease_escalation, jv_revenue_share=jv_revenue_share,
    tax_rate=tax_rate, discount_rate=discount_rate, exit_ebitda_multiple=exit_ebitda_multiple,
    tourism_emi_support=tourism_emi_support, tourism_bonus=tourism_bonus, unnati_capex_pct=unnati_capex_pct,
    unnati_capex_cap=unnati_capex_cap, unnati_interest_subvention=unnati_interest_subvention,
    miipp_interest_subvention=miipp_interest_subvention, gst_reimbursement_annual=gst_reimbursement_annual,
    incentive_delay_months=incentive_delay_months,
)

results = {m: run_model(cfg, m, incentive_level) for m in ["Buy", "Lease", "JV"]}
summary = pd.DataFrame([v[2] for v in results.values()])

# =========================================================
# Top decision section
# =========================================================

st.subheader("Should I Do This?")
primary_metrics = results[structure_mode_default][2]

c1, c2, c3, c4, c5, c6 = st.columns(6)
c1.metric("Decision", primary_metrics["Decision"])
c2.metric("Cash ROI", pct(primary_metrics["Cash ROI"]))
c3.metric("IRR", pct(primary_metrics["IRR"]))
c4.metric("NPV", inr(primary_metrics["NPV"]))
c5.metric("Payback", f'{primary_metrics["Payback Month"]} mo' if primary_metrics["Payback Month"] else "No payback")
c6.metric("Break-even Occ.", pct(primary_metrics["Break-even Occupancy"]))

if primary_metrics["Decision"] == "GO":
    st.success("GO: This structure looks investable on the current assumptions.")
elif primary_metrics["Decision"] == "MAYBE":
    st.warning("MAYBE: This could work, but depends on structure, incentives, or better operating assumptions.")
else:
    st.error("NO-GO: On current assumptions this does not look investable.")

st.markdown("### Why this decision?")
for r in primary_metrics["Reasons"]:
    st.write(f"- {r}")

st.markdown("### What makes it viable or not?")
for t in primary_metrics["Viability Text"]:
    st.write(f"- {t}")

# =========================================================
# Comparison section
# =========================================================

tab1, tab2, tab3, tab4 = st.tabs(["Decision Dashboard", "Structure Comparison", "Monthly Detail", "Downloads"])

with tab1:
    st.subheader("Decision Dashboard")
    st.dataframe(summary.style.format({
        "Initial Equity": "₹{:,.0f}",
        "Stabilized Revenue": "₹{:,.0f}",
        "Stabilized EBITDA": "₹{:,.0f}",
        "Stabilized DSCR": "{:.2f}",
        "Cash ROI": "{:.1%}",
        "IRR": "{:.1%}",
        "NPV": "₹{:,.0f}",
        "Break-even Occupancy": "{:.1%}",
        "Min ADR Needed": "₹{:,.0f}",
        "Max Land Price": "₹{:,.0f}",
    }))

    fig = px.bar(summary, x="Mode", y=["Cash ROI", "IRR", "Break-even Occupancy"], barmode="group", title="Returns and Viability")
    st.plotly_chart(fig, use_container_width=True)

    fig2 = px.bar(summary, x="Mode", y=["Initial Equity", "NPV", "Stabilized EBITDA"], barmode="group", title="Capital and Value")
    st.plotly_chart(fig2, use_container_width=True)

with tab2:
    st.subheader("Buy vs Lease vs JV")
    chosen = st.selectbox("Choose structure for deep view", ["Buy", "Lease", "JV"], index=0)
    monthly_df, annual_df, metrics = results[chosen]

    c1, c2 = st.columns(2)
    c1.metric("Initial Cash Needed", inr(metrics["Initial Equity"]))
    c2.metric("Annual Owner Cash Return", inr(annual_df.loc[min(2, len(annual_df)-1), "Cash Flow"]))

    st.markdown("#### Decision thresholds")
    st.write(f"- Minimum occupancy needed: {pct(metrics['Break-even Occupancy'])}")
    st.write(f"- Minimum ADR needed: {inr(metrics['Min ADR Needed'])}")
    if chosen == "Buy" and not pd.isna(metrics["Max Land Price"]):
        st.write(f"- Maximum land price you should pay: {inr(metrics['Max Land Price'])}/sq ft")

    fig3 = go.Figure()
    fig3.add_trace(go.Scatter(x=monthly_df["Label"], y=monthly_df["Revenue"], name="Revenue"))
    fig3.add_trace(go.Scatter(x=monthly_df["Label"], y=monthly_df["EBITDA"], name="EBITDA"))
    fig3.add_trace(go.Scatter(x=monthly_df["Label"], y=monthly_df["Debt Service"], name="Debt Service"))
    fig3.add_trace(go.Scatter(x=monthly_df["Label"], y=monthly_df["Incentives"], name="Incentives"))
    st.plotly_chart(fig3, use_container_width=True)

with tab3:
    st.subheader("Monthly and Annual Detail")
    chosen = st.selectbox("Mode", ["Buy", "Lease", "JV"], key="detail_mode")
    monthly_df, annual_df, metrics = results[chosen]
    st.markdown("#### Annual Summary")
    st.dataframe(annual_df.style.format({
        "Revenue": "₹{:,.0f}",
        "EBITDA": "₹{:,.0f}",
        "Debt Service": "₹{:,.0f}",
        "Incentives": "₹{:,.0f}",
        "Tax": "₹{:,.0f}",
        "Cash Flow": "₹{:,.0f}",
        "Avg Occupancy": "{:.1%}",
        "Avg ADR": "₹{:,.0f}",
        "EBITDA Margin": "{:.1%}",
        "DSCR": "{:.2f}",
        "Cash ROI": "{:.1%}",
    }))
    st.markdown("#### Monthly Detail")
    st.dataframe(monthly_df)

with tab4:
    st.subheader("Downloads")
    chosen = st.selectbox("Download structure", ["Buy", "Lease", "JV"], key="download_mode")
    monthly_df, annual_df, metrics = results[chosen]

    st.download_button("Download Monthly CSV", monthly_df.to_csv(index=False).encode("utf-8"), file_name=f"monthly_{chosen.lower()}.csv", mime="text/csv")
    st.download_button("Download Annual CSV", annual_df.to_csv(index=False).encode("utf-8"), file_name=f"annual_{chosen.lower()}.csv", mime="text/csv")
    excel_bytes = df_to_excel_bytes({"Summary": summary, "Monthly": monthly_df, "Annual": annual_df})
    st.download_button("Download Excel Pack", excel_bytes, file_name=f"homestay_v3_{chosen.lower()}.xlsx", mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    st.download_button("Download Scenario JSON", json.dumps(asdict(cfg), indent=2), file_name=f"{scenario_name}.json", mime="application/json")

st.caption("This app is a decision-support tool. It is not legal, tax, or underwriting advice.")