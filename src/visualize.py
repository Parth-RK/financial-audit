"""Dynamic, auto-scaling Plotly executive charts with collision-free spacing."""

from __future__ import annotations

import calendar
from typing import Any, Dict
import pandas as pd
import plotly.graph_objects as go
from .models import AccountRegistry

BASE_LAYOUT = dict(
    template="plotly_white",
    font=dict(family="Inter, system-ui, -apple-system, sans-serif", size=12, color="#0F172A"),
    paper_bgcolor="white",
    plot_bgcolor="white",
)


def _title(text: str) -> dict:
    return dict(text=text, x=0.0, xanchor="left", y=0.97, yanchor="top", font=dict(size=15, color="#0F172A"))


def _legend(y: float = -0.20) -> dict:
    return dict(
        orientation="h",
        yanchor="top",
        y=y,
        xanchor="center",
        x=0.5,
        bgcolor="rgba(255,255,255,0)",
        font=dict(size=11.5),
    )


def _fmt_months(months: list[str]) -> list[str]:
    """Converts ['2026-05', ...] -> ["May '26", ...] so every month fits cleanly on the X-axis."""
    return [pd.Period(m, freq="M").strftime("%b '%y") for m in months]


def build_charts(results: Dict[str, Any], registry: AccountRegistry) -> Dict[str, go.Figure]:
    df = results["df"]
    kpis = results["kpis"]
    cfg = registry.config
    sym = cfg.currency_symbol
    faithful = df[df["IS_FAITHFUL_WINDOW"]].copy()
    months = kpis["months_covered"]

    return {
        "balance_trajectory": _chart_balance_trajectory(results["daily_trajectory"], sym),
        "sankey": _chart_sankey(faithful, kpis, sym),
        "monthly_cashflow": _chart_monthly_cashflow(faithful, months, sym),
        "rail_migration": _chart_rail_migration(faithful, months, registry),
        "pacing": _chart_pacing(faithful, kpis, cfg),
        "heatmap": _chart_heatmap(faithful, sym),
    }


def _chart_balance_trajectory(traj: pd.DataFrame, sym: str) -> go.Figure:
    fig = go.Figure()
    if traj.empty:
        return fig

    fig.add_trace(go.Scatter(
        x=traj.index, y=traj["Liquid Cash"], mode="lines",
        name="Liquid Cash", line=dict(color="#0D9488", width=2.2),
    ))
    fig.add_trace(go.Scatter(
        x=traj.index, y=traj["Credit Debt"], mode="lines",
        name="Credit Debt (Overhang)", line=dict(color="#DC2626", width=2.2),
    ))
    fig.add_trace(go.Scatter(
        x=traj.index, y=traj["Liquid Net Position"], mode="lines",
        name="Liquid Net Position", line=dict(color="#1E293B", width=2.5, dash="dot"),
        fill="tozeroy", fillcolor="rgba(30,41,59,0.06)",
    ))
    fig.update_layout(
        title=_title("Daily Liquidity Trajectory (Computed from Balance Anchor + Transactions)"),
        yaxis_tickprefix=sym,
        yaxis_tickformat=",.0f",
        height=400,
        margin=dict(l=60, r=25, t=56, b=76),
        legend=_legend(),
        **BASE_LAYOUT,
    )
    return fig


def _chart_sankey(faithful: pd.DataFrame, kpis: Dict[str, Any], sym: str) -> go.Figure:
    labels, idx = [], {}

    def node(name: str) -> int:
        if name not in idx:
            idx[name] = len(labels)
            labels.append(name)
        return idx[name]

    src, dst, val = [], [], []
    pool = node("Total Cash Pool")

    for cat, amt in faithful[faithful["ECONOMIC_BUCKET"] == "Income"].groupby("AUDIT_CATEGORY")["AMOUNT"].sum().items():
        if amt > 0:
            src.append(node(cat)); dst.append(pool); val.append(float(amt))

    # Net inflow to pool (can be negative if withdrawals > investments)
    net_wlt = kpis["tot_wealth"]
    if net_wlt < 0:
        src.append(node("Net Inv. Withdrawal")); dst.append(pool); val.append(float(abs(net_wlt)))

    total_out = kpis["tot_op_burn"] + kpis["tot_debt"] + max(0.0, net_wlt)
    total_in = kpis["tot_income"] + max(0.0, -net_wlt)
    if total_out > total_in:
        src.append(node("Credit / Opening Drawdown")); dst.append(pool); val.append(float(total_out - total_in))

    for bucket in ["Operating Burn", "Debt Servicing"]:
        b_df = faithful[faithful["ECONOMIC_BUCKET"] == bucket]
        b_sum = float(b_df["AMOUNT"].sum())
        if b_sum <= 0:
            continue
        b_node = node(bucket)
        src.append(pool); dst.append(b_node); val.append(b_sum)
        top = b_df.groupby("AUDIT_CATEGORY")["AMOUNT"].sum().sort_values(ascending=False)
        for cat, amt in top.head(6).items():
            if amt > 0:
                src.append(b_node); dst.append(node(cat)); val.append(float(amt))
        rem = float(top.iloc[6:].sum())
        if rem > 0:
            src.append(b_node); dst.append(node(f"Other {bucket}")); val.append(rem)

    if net_wlt > 0:
        src.append(pool); dst.append(node("Net Wealth Building")); val.append(float(net_wlt))

    fig = go.Figure(go.Sankey(
        node=dict(pad=18, thickness=18, line=dict(color="#CBD5E1", width=0.5), label=labels),
        link=dict(source=src, target=dst, value=val, color="rgba(148,163,184,0.35)"),
    ))
    fig.update_layout(
        title=_title(f"4-Bucket Cash Flow Architecture ({sym})"),
        height=420,
        margin=dict(l=20, r=20, t=58, b=24),
        **BASE_LAYOUT,
    )
    return fig


def _chart_monthly_cashflow(faithful: pd.DataFrame, months: list[str], sym: str) -> go.Figure:
    def m_sum(b: str) -> list[float]:
        s = faithful[faithful["ECONOMIC_BUCKET"] == b].groupby("MONTH")["AMOUNT"].sum()
        return [float(s.get(m, 0.0)) for m in months]

    x_labels = _fmt_months(months)
    inc_m, op_m, debt_m, gross_wlt_m, redeem_m = (
        m_sum("Income"), m_sum("Operating Burn"), m_sum("Debt Servicing"),
        m_sum("Wealth Building"), m_sum("Wealth Redemption")
    )

    # Net wealth: positive = invested, negative = net withdrawal
    net_wlt_out = [max(0.0, g - r) for g, r in zip(gross_wlt_m, redeem_m)]
    net_wlt_in = [max(0.0, r - g) for g, r in zip(gross_wlt_m, redeem_m)]

    fig = go.Figure()
    fig.add_trace(go.Bar(name="Operating Burn", x=x_labels, y=op_m, marker_color="#F59E0B", offsetgroup=0))
    fig.add_trace(go.Bar(name="Debt Servicing", x=x_labels, y=debt_m, base=op_m, marker_color="#DC2626", offsetgroup=0))
    fig.add_trace(go.Bar(
        name="Net Wealth Building", x=x_labels, y=net_wlt_out,
        base=[o + d for o, d in zip(op_m, debt_m)], marker_color="#0D9488", offsetgroup=0,
    ))
    fig.add_trace(go.Bar(name="Recorded Income", x=x_labels, y=inc_m, marker_color="#334155", offsetgroup=1))
    if any(v > 0 for v in net_wlt_in):
        fig.add_trace(go.Bar(
            name="Net Inv. Withdrawal", x=x_labels, y=net_wlt_in,
            base=inc_m, marker_color="#94A3B8", offsetgroup=1,
        ))

    fig.update_layout(
        title=_title("Monthly 4-Bucket Outflows vs. Income"),
        barmode="group",
        xaxis=dict(type="category"),
        yaxis_tickprefix=sym,
        yaxis_tickformat=",.0f",
        height=420,
        margin=dict(l=62, r=20, t=56, b=86),
        legend=_legend(-0.18),
        **BASE_LAYOUT,
    )
    return fig


def _chart_rail_migration(faithful: pd.DataFrame, months: list[str], registry: AccountRegistry) -> go.Figure:
    op = faithful[(faithful["ECONOMIC_BUCKET"] == "Operating Burn") & (faithful["SUB_BUCKET"] != "Fixed Essential")]
    piv = op.pivot_table(index="MONTH", columns="SOURCE_ACCOUNT", values="AMOUNT", aggfunc="count", fill_value=0).reindex(months, fill_value=0)
    colors = registry.color_map()
    x_labels = _fmt_months(months)

    fig = go.Figure()
    for acc in piv.sum().sort_values(ascending=False).index:
        fig.add_trace(go.Bar(name=acc, x=x_labels, y=piv[acc].tolist(), marker_color=colors.get(acc, "#64748B")))

    fig.update_layout(
        title=_title("Payment Rail Migration (Variable Swipes / Month)"),
        barmode="stack",
        xaxis=dict(type="category"),
        yaxis_title="Transactions",
        height=420,
        margin=dict(l=56, r=20, t=56, b=96),
        legend=dict(**_legend(-0.18)),
        **BASE_LAYOUT,
    )
    return fig


def _chart_pacing(faithful: pd.DataFrame, kpis: Dict[str, Any], cfg) -> go.Figure:
    latest, sym = kpis["latest_month"], cfg.currency_symbol
    fig = go.Figure()
    if not latest:
        return fig

    y, m = map(int, latest.split("-"))
    days_in_mo = calendar.monthrange(y, m)[1]
    all_days = list(range(1, days_in_mo + 1))
    budget = cfg.guardrails.monthly_discretionary_budget
    pace = [budget * d / days_in_mo for d in all_days]

    fig.add_trace(go.Scatter(
        x=all_days, y=pace, mode="lines",
        name=f"Budget Pace ({sym}{budget:,.0f})", line=dict(color="#94A3B8", dash="dash", width=2),
    ))

    m_df = faithful[
        (faithful["MONTH"] == latest)
        & (faithful["ECONOMIC_BUCKET"] == "Operating Burn")
        & (faithful["SUB_BUCKET"] != "Fixed Essential")
    ].copy()
    if not m_df.empty:
        m_df["DAY"] = m_df["DATETIME"].dt.day
        max_d = int(m_df["DAY"].max())
        cum = m_df.groupby("DAY")["AMOUNT"].sum().reindex(range(1, max_d + 1), fill_value=0.0).cumsum()
        fig.add_trace(go.Scatter(
            x=list(cum.index), y=cum.values.tolist(), mode="lines+markers", name=f"Actual ({latest})",
            line=dict(color="#DC2626" if cum.iloc[-1] > pace[max_d - 1] else "#0D9488", width=3),
        ))

    fig.update_layout(
        title=_title(f"Variable Burn Pacing Curve ({latest})"),
        xaxis_title="Day of Month",
        yaxis_tickprefix=sym,
        yaxis_tickformat=",.0f",
        height=400,
        margin=dict(l=62, r=20, t=56, b=88),
        legend=dict(**_legend(-0.24)),
        **BASE_LAYOUT,
    )
    return fig


def _chart_heatmap(faithful: pd.DataFrame, sym: str) -> go.Figure:
    op = faithful[(faithful["ECONOMIC_BUCKET"] == "Operating Burn") & (faithful["SUB_BUCKET"] != "Fixed Essential")]
    days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    piv = (
        op.pivot_table(index="DAY_NAME", columns="HOUR", values="AMOUNT", aggfunc="sum", fill_value=0.0)
        .reindex(index=days, fill_value=0.0)
        .reindex(columns=range(24), fill_value=0.0)
    )
    fig = go.Figure(go.Heatmap(
        z=piv.values,
        x=[f"{h:02d}:00" for h in range(24)],
        y=days,
        colorscale="YlOrRd",
        hovertemplate="Day: %{y}<br>Hour: %{x}<br>Spend: " + sym + "%{z:,.0f}<extra></extra>",
    ))
    fig.update_layout(
        title=_title("Behavioral Spending Heatmap (Day × Hour)"),
        xaxis_title="Hour of Day",
        height=400,
        margin=dict(l=88, r=25, t=56, b=64),
        **BASE_LAYOUT,
    )
    return fig