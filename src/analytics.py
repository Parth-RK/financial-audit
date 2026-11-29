"""Bidirectional transaction-computed balances, unsupervised recurrence, robust anomalies, and KPIs."""

from __future__ import annotations

import calendar
from typing import Any, Dict, List, Tuple
import numpy as np
import pandas as pd
from .models import AccountRegistry, RulesConfig


def compute_bidirectional_balances(
    df: pd.DataFrame, registry: AccountRegistry
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """
    Reconstructs daily balance history AND live ending balances for every account purely from
    transactions anchored to a single immutable historical date (rules.balance_anchor).
    Works forwards (future CSV exports) AND backwards (historical trajectory).
    """
    valid = df[df["DATETIME"].notna()].copy()
    if valid.empty:
        return pd.DataFrame(), pd.DataFrame()

    anchor_ts = pd.Timestamp(registry.config.balance_anchor.as_of)
    all_dates = pd.date_range(valid["DATE"].min(), valid["DATE"].max(), freq="D").date

    daily_records: Dict[str, pd.Series] = {}
    summary_rows = []

    is_inc = valid["TYPE"] == "(+) Income"
    is_exp = valid["TYPE"] == "(-) Expense"
    is_trf = valid["TYPE"] == "(*) Transfer"

    for name, acc in registry.accounts_by_name.items():
        # Signed transaction delta for this account
        delta = np.zeros(len(valid), dtype=float)
        delta += np.where(is_inc & (valid["SOURCE_ACCOUNT"] == name), valid["AMOUNT"], 0.0)
        delta -= np.where(is_exp & (valid["SOURCE_ACCOUNT"] == name), valid["AMOUNT"], 0.0)
        delta += np.where(is_trf & (valid["DEST_ACCOUNT"] == name), valid["AMOUNT"], 0.0)
        delta -= np.where(is_trf & (valid["SOURCE_ACCOUNT"] == name), valid["AMOUNT"], 0.0)

        delta_s = pd.Series(delta, index=valid.index)
        anchor_bal = registry.anchor_balance(name)

        # Anchor-invariant starting balance before earliest transaction in CSV
        pre_anchor_net = float(delta_s[valid["DATETIME"] <= anchor_ts].sum())
        b_start = anchor_bal - pre_anchor_net

        # Daily end-of-day balance across the entire timeline
        daily_net = delta_s.groupby(valid["DATE"]).sum().reindex(all_dates, fill_value=0.0)
        daily_bal = b_start + daily_net.cumsum()
        daily_records[name] = daily_bal

        ending_bal = float(daily_bal.iloc[-1])
        post_anchor_net = float(delta_s[valid["DATETIME"] > anchor_ts].sum())
        util_pct = (
            abs(min(ending_bal, 0.0)) / acc.credit_limit * 100.0
            if (acc.type == "credit_line" and acc.credit_limit)
            else np.nan
        )

        summary_rows.append({
            "account": name,
            "type": acc.type,
            "status": acc.status,
            "include_in_liquidity": acc.include_in_liquidity,
            "anchor_balance": anchor_bal,
            "post_anchor_net_flow": post_anchor_net,
            "computed_balance": ending_bal,
            "credit_limit": acc.credit_limit if acc.credit_limit else np.nan,
            "utilization_pct": util_pct,
        })

    daily_df = pd.DataFrame(daily_records, index=pd.to_datetime(all_dates))
    daily_df.index.name = "DATE"
    summary_df = pd.DataFrame(summary_rows).sort_values(by=["type", "account"]).reset_index(drop=True)
    return summary_df, daily_df


def detect_recurring_commitments(faithful: pd.DataFrame) -> pd.DataFrame:
    """Unsupervised detection of monthly/periodic commitments (<=1.5 tx per active month)."""
    exp = faithful[faithful["ECONOMIC_BUCKET"].isin(["Operating Burn", "Debt Servicing", "Wealth Building"])]
    if exp.empty:
        return pd.DataFrame()

    grp = (
        exp.groupby(["CATEGORY", "AMOUNT"])
        .agg(
            months_seen=("MONTH", "nunique"),
            tx_count=("AMOUNT", "count"),
            total_spend=("AMOUNT", "sum"),
            first_seen=("DATE", "min"),
            last_seen=("DATE", "max"),
        )
        .reset_index()
    )
    # Periodic commitment: appears in >=2 distinct months AND averages <=1.5 transactions per month
    rec = grp[
        (grp["months_seen"] >= 2)
        & (grp["tx_count"] <= grp["months_seen"] * 1.5)
        & (grp["AMOUNT"] >= 30.0)
    ].sort_values(by=["months_seen", "total_spend"], ascending=False)
    return rec.head(20)


def compute_robust_anomalies(df: pd.DataFrame, cfg: RulesConfig) -> pd.DataFrame:
    """Modified Z-Score (Median + MAD) with IQR fallback on right-skewed expense categories."""
    out = df.copy()
    out["CAT_MEDIAN"] = np.nan
    out["MODIFIED_Z"] = np.nan
    out["IS_ANOMALY"] = False

    exp_mask = (out["TYPE"] == "(-) Expense") & (out["IS_FAITHFUL_WINDOW"])
    min_n = cfg.guardrails.anomaly_min_samples
    z_thresh = cfg.guardrails.anomaly_modified_z_threshold

    for _, grp in out[exp_mask].groupby("CATEGORY"):
        if len(grp) < min_n:
            continue
        vals = grp["AMOUNT"].astype(float)
        med = float(vals.median())
        mad = float(np.median(np.abs(vals - med)))
        out.loc[grp.index, "CAT_MEDIAN"] = med

        if mad > 0:
            mod_z = 0.6745 * (vals - med) / mad
            out.loc[grp.index, "MODIFIED_Z"] = mod_z
            out.loc[grp.index, "IS_ANOMALY"] = mod_z > z_thresh
        else:
            q1, q3 = float(vals.quantile(0.25)), float(vals.quantile(0.75))
            iqr = q3 - q1
            if iqr > 0:
                out.loc[grp.index, "MODIFIED_Z"] = (vals - q3) / iqr
                out.loc[grp.index, "IS_ANOMALY"] = vals > (q3 + 2.5 * iqr)
    return out


def run_analytics(df: pd.DataFrame, registry: AccountRegistry) -> Dict[str, Any]:
    cfg = registry.config
    df = compute_robust_anomalies(df, cfg)

    acc_summary, daily_balances = compute_bidirectional_balances(df, registry)
    faithful = df[df["IS_FAITHFUL_WINDOW"]].copy()
    months = sorted(faithful["MONTH"].dropna().unique().tolist())
    latest_month = months[-1] if months else None

    # Anchor date-range guard
    valid_dts = df["DATETIME"].dropna()
    anchor_ts = pd.Timestamp(cfg.balance_anchor.as_of)
    grace = pd.Timedelta(days=3)
    anchor_out_of_range = (
        not valid_dts.empty
        and (anchor_ts < valid_dts.min() - grace or anchor_ts > valid_dts.max() + grace)
    )

    # 4-Bucket Cash Flow Totals (includes Wealth Redemption tracking)
    inc_df = faithful[faithful["ECONOMIC_BUCKET"] == "Income"]
    op_df = faithful[faithful["ECONOMIC_BUCKET"] == "Operating Burn"]
    debt_df = faithful[faithful["ECONOMIC_BUCKET"] == "Debt Servicing"]
    wealth_df = faithful[faithful["ECONOMIC_BUCKET"] == "Wealth Building"]
    redeem_df = faithful[faithful["ECONOMIC_BUCKET"] == "Wealth Redemption"]  # Capital withdrawals
    trf_df = faithful[faithful["ECONOMIC_BUCKET"] == "Transfer"]

    tot_income = float(inc_df["AMOUNT"].sum())
    tot_op_burn = float(op_df["AMOUNT"].sum())
    tot_debt = float(debt_df["AMOUNT"].sum())
    gross_wealth = float(wealth_df["AMOUNT"].sum()) if not wealth_df.empty else 0.0
    wealth_redemptions = float(redeem_df["AMOUNT"].sum()) if not redeem_df.empty else 0.0
    tot_wealth = gross_wealth - wealth_redemptions  # True NET invested

    p2p_reimbursements = float(trf_df[trf_df["SUB_BUCKET"] == "P2P Split"]["AMOUNT"].sum())

    # Generic GST-implied debt interest (works for any EMI/Tax without hardcoding loan specs)
    debt_tax = float(debt_df[debt_df["CATEGORY"].str.lower() == "tax"]["AMOUNT"].sum())
    implied_debt_interest = debt_tax / cfg.guardrails.gst_rate_on_debt_tax if debt_tax > 0 else 0.0

    # Dynamic Pro-Forma Salary Estimation (Trailing 3-month median if latest month has no salary)
    primary_inc_df = inc_df[inc_df["SUB_BUCKET"] == "Primary Income"]
    monthly_sal = primary_inc_df.groupby("MONTH")["AMOUNT"].sum()
    trailing_sal = float(monthly_sal.tail(3).median()) if len(monthly_sal) > 0 else 0.0
    latest_has_sal = bool(latest_month in monthly_sal.index and monthly_sal[latest_month] > 0)
    pro_forma_added_sal = 0.0 if latest_has_sal else trailing_sal
    pro_forma_income = tot_income + pro_forma_added_sal

    fixed_burn = float(op_df[op_df["SUB_BUCKET"] == "Fixed Essential"]["AMOUNT"].sum())
    fixed_obligation_pct = ((fixed_burn + tot_debt) / pro_forma_income * 100.0) if pro_forma_income > 0 else 0.0
    investment_rate_pct = (tot_wealth / pro_forma_income * 100.0) if pro_forma_income > 0 else 0.0

    # Transaction-Computed Liquidity & Net Position
    liquid_assets = float(
        acc_summary[(acc_summary["include_in_liquidity"]) & (acc_summary["type"] != "credit_line")]["computed_balance"].sum()
    )
    credit_liabilities = float(
        abs(acc_summary[acc_summary["type"] == "credit_line"]["computed_balance"].clip(upper=0).sum())
    )
    broker_cash = float(acc_summary[acc_summary["type"] == "brokerage_cash"]["computed_balance"].sum())
    liquid_net_position = liquid_assets + broker_cash - credit_liabilities
    liquidity_coverage_pct = (liquid_assets / credit_liabilities * 100.0) if credit_liabilities > 0 else 999.0

    # Net invested cost basis (clamped at 0 if withdrawals exceed principal due to capital gains)
    invested_cost_basis = max(0.0, gross_wealth - wealth_redemptions)
    realized_inv_surplus = max(0.0, wealth_redemptions - gross_wealth)
    est_net_position_incl_inv = liquid_net_position + invested_cost_basis

    # Daily Aggregate Liquid Trajectory (for Charting)
    faithful_daily = pd.DataFrame()
    if not daily_balances.empty:
        cutoff = pd.Timestamp(cfg.faithful_tracking_start)
        d = daily_balances[daily_balances.index >= cutoff]
        liq_cols = [
            a.name for a in registry.accounts_by_name.values()
            if a.include_in_liquidity and a.type != "credit_line" and a.name in d.columns
        ]
        cred_cols = [
            a.name for a in registry.accounts_by_name.values()
            if a.type == "credit_line" and a.name in d.columns
        ]
        faithful_daily = pd.DataFrame(index=d.index)
        faithful_daily["Liquid Cash"] = d[liq_cols].sum(axis=1) if liq_cols else 0.0
        faithful_daily["Credit Debt"] = d[cred_cols].clip(upper=0).abs().sum(axis=1) if cred_cols else 0.0
        faithful_daily["Liquid Net Position"] = faithful_daily["Liquid Cash"] - faithful_daily["Credit Debt"]

    # Safe-to-Spend Daily Allowance (Latest Month)
    safe_to_spend_daily = None
    mtd_disc_spend, days_remaining = 0.0, 0
    if latest_month:
        latest_df = faithful[faithful["MONTH"] == latest_month]
        max_dt = latest_df["DATETIME"].max()
        days_in_mo = calendar.monthrange(max_dt.year, max_dt.month)[1]
        days_remaining = max(1, days_in_mo - max_dt.day + 1)

        latest_inc = float(latest_df[latest_df["ECONOMIC_BUCKET"] == "Income"]["AMOUNT"].sum()) + pro_forma_added_sal
        latest_fixed = float(
            latest_df[
                (latest_df["SUB_BUCKET"] == "Fixed Essential")
                | (latest_df["ECONOMIC_BUCKET"] == "Debt Servicing")
            ]["AMOUNT"].sum()
        )
        mtd_disc_spend = float(
            latest_df[
                (latest_df["ECONOMIC_BUCKET"] == "Operating Burn")
                & (latest_df["SUB_BUCKET"] != "Fixed Essential")
            ]["AMOUNT"].sum()
        )
        disc_pool = latest_inc - latest_fixed - cfg.guardrails.target_monthly_investment
        safe_to_spend_daily = (disc_pool - mtd_disc_spend) / days_remaining

    # Categorical Summary
    outflow_df = faithful[
        faithful["ECONOMIC_BUCKET"].isin(["Operating Burn", "Debt Servicing", "Wealth Building", "Wealth Redemption"])
    ].copy()
    outflow_df["SIGNED_AMOUNT"] = np.where(
        outflow_df["ECONOMIC_BUCKET"] == "Wealth Redemption",
        -outflow_df["AMOUNT"],
        outflow_df["AMOUNT"],
    )
    cat_summary = (
        outflow_df.groupby(["ECONOMIC_BUCKET", "SUB_BUCKET", "AUDIT_CATEGORY"])
        .agg(
            tx_count=("AMOUNT", "count"),
            total_spend=("SIGNED_AMOUNT", "sum"),
            mean_tx=("AMOUNT", "mean"),
            median_tx=("AMOUNT", "median"),
            max_tx=("AMOUNT", "max"),
        )
        .reset_index()
        .sort_values(by="total_spend", ascending=False)
    )
    total_outflows = float(outflow_df["SIGNED_AMOUNT"].sum())
    cat_summary["pct_pro_forma_inc"] = (cat_summary["total_spend"] / pro_forma_income * 100.0) if pro_forma_income > 0 else 0.0
    cat_summary["pct_outflow"] = (cat_summary["total_spend"] / total_outflows * 100.0) if total_outflows > 0 else 0.0

    # Data Hygiene Telemetry (taxonomy coverage)
    unmapped_rows = int(faithful["MATCHED_RULE_ID"].str.contains("UNMAPPED").sum())
    taxonomy_coverage_pct = ((len(faithful) - unmapped_rows) / len(faithful) * 100.0) if len(faithful) else 100.0
    unmapped_cats = sorted(faithful[faithful["MATCHED_RULE_ID"].str.contains("UNMAPPED")]["CATEGORY"].unique().tolist())

    # Unsupervised Recurring Commitments + High-Frequency Micro-Leaks
    recurring_df = detect_recurring_commitments(faithful)
    micro_leaks = (
        op_df.groupby(["CATEGORY", "AMOUNT"])
        .agg(tx_count=("AMOUNT", "count"), total_spend=("AMOUNT", "sum"))
        .reset_index()
        .sort_values(by=["tx_count", "total_spend"], ascending=False)
        .head(15)
    )

    # Decision Guardrail Alerts
    sym = cfg.currency_symbol
    alerts: List[Dict[str, str]] = []
    if registry.unregistered_accounts:
        alerts.append({
            "level": "amber",
            "title": f"{len(registry.unregistered_accounts)} New Account(s) Auto-Discovered",
            "detail": f"Included automatically with 0.00 anchor: {', '.join(sorted(registry.unregistered_accounts.keys()))}",
        })
    if unmapped_cats:
        alerts.append({
            "level": "amber",
            "title": f"{len(unmapped_cats)} Unmapped CSV Category(s)",
            "detail": f"Add to category_map in rules.yaml: {', '.join(unmapped_cats)}",
        })
    if liquidity_coverage_pct < cfg.guardrails.min_liquidity_coverage_pct and credit_liabilities > 0:
        alerts.append({
            "level": "red",
            "title": f"Liquidity Coverage Alert: {liquidity_coverage_pct:.1f}%",
            "detail": f"Liquid cash ({sym}{liquid_assets:,.2f}) covers less than {cfg.guardrails.min_liquidity_coverage_pct:.0f}% of credit debt ({sym}{credit_liabilities:,.2f}).",
        })
    if anchor_out_of_range:
        alerts.append({
            "level": "amber",
            "title": "Balance Anchor Outside CSV Date Range",
            "detail": f"Anchor ({cfg.balance_anchor.as_of}) is outside CSV range ({valid_dts.min().date()} → {valid_dts.max().date()}). Missing intermediate transactions are not reflected.",
        })
    for r in acc_summary[acc_summary["type"] == "credit_line"].itertuples():
        if pd.notna(r.utilization_pct) and r.utilization_pct > cfg.guardrails.max_credit_utilization_pct:
            alerts.append({
                "level": "red",
                "title": f"High Utilization on {r.account}: {r.utilization_pct:.1f}%",
                "detail": f"Limit: {sym}{r.credit_limit:,.0f} (Guardrail: {cfg.guardrails.max_credit_utilization_pct:.0f}%).",
            })
    if safe_to_spend_daily is not None and safe_to_spend_daily < 0:
        alerts.append({
            "level": "red",
            "title": f"Safe-to-Spend Exhausted ({latest_month})",
            "detail": f"{sym}{safe_to_spend_daily:,.0f}/day across remaining {days_remaining} days.",
        })
    if fixed_obligation_pct > cfg.guardrails.max_fixed_obligation_pct:
        alerts.append({
            "level": "amber",
            "title": f"Fixed + Debt Ratio: {fixed_obligation_pct:.1f}%",
            "detail": f"Exceeds {cfg.guardrails.max_fixed_obligation_pct:.0f}% guardrail.",
        })
    if not alerts:
        alerts.append({"level": "green", "title": "All Guardrails Healthy", "detail": "All liquidity, utilization, and pacing metrics are within policy."})

    kpis = {
        "faithful_rows": len(faithful),
        "total_rows": len(df),
        "months_covered": months,
        "latest_month": latest_month,
        "anchor_as_of": str(cfg.balance_anchor.as_of),
        "tot_income": tot_income,
        "pro_forma_income": pro_forma_income,
        "pro_forma_added_salary": pro_forma_added_sal,
        "tot_op_burn": tot_op_burn,
        "net_op_burn_after_p2p": max(0.0, tot_op_burn - p2p_reimbursements),
        "p2p_reimbursements": p2p_reimbursements,
        "tot_debt": tot_debt,
        "debt_tax": debt_tax,
        "implied_debt_interest": implied_debt_interest,
        "tot_wealth": tot_wealth,
        "gross_wealth": gross_wealth,
        "wealth_redemptions": wealth_redemptions,
        "realized_inv_surplus": realized_inv_surplus,
        "investment_rate_pct": investment_rate_pct,
        "fixed_obligation_pct": fixed_obligation_pct,
        "liquid_assets": liquid_assets,
        "credit_liabilities": credit_liabilities,
        "liquid_net_position": liquid_net_position,
        "liquidity_coverage_pct": liquidity_coverage_pct,
        "invested_cost_basis": invested_cost_basis,
        "est_net_position_incl_inv": est_net_position_incl_inv,
        "safe_to_spend_daily": safe_to_spend_daily,
        "mtd_disc_spend": mtd_disc_spend,
        "days_remaining": days_remaining,
        "taxonomy_coverage_pct": taxonomy_coverage_pct,
    }

    return {
        "df": df,
        "kpis": kpis,
        "account_balances": acc_summary,
        "daily_trajectory": faithful_daily,
        "cat_summary": cat_summary,
        "recurring": recurring_df,
        "anomalies": df[df["IS_ANOMALY"]].sort_values(by="MODIFIED_Z", ascending=False),
        "micro_leaks": micro_leaks,
        "alerts": alerts,
    }