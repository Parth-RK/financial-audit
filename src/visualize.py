"""Dynamic, auto-scaling Plotly executive charts."""

from __future__ import annotations

import calendar
from typing import Any, Dict
import pandas as pd
import plotly.graph_objects as go
from .models import AccountRegistry

LAYOUT = dict(
    template="plotly_white",
    font=dict(family="Inter, system-ui, -apple-system, sans-serif", size=12, color="#0F172A"),
    margin=dict(l=45, r=25, t=55, b=40),
    paper_bgcolor="white",
    plot_bgcolor="white",
)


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
        title="Daily Liquidity Trajectory (Computed from Balance Anchor + Transactions)",
        yaxis_tickprefix=sym, yaxis_tickformat=",.0f", height=370,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        **LAYOUT,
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

    total_out = kpis["tot_op_burn"] + kpis["tot_debt"] + kpis["tot_wealth"]
    if total_out > kpis["tot_income"]:
        src.append(node("Credit / Opening Drawdown")); dst.append(pool); val.append(float(total_out - kpis["tot_income"]))

    for bucket in ["Operating Burn", "Debt Servicing", "Wealth Building"]:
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

    fig = go.Figure(go.Sankey(
        node=dict(pad=16, thickness=18, line=dict(color="#CBD5E1", width=0.5), label=labels),
        link=dict(source=src, target=dst, value=val, color="rgba(148,163,184,0.35)"),
    ))
    fig.update_layout(title=f"4-Bucket Cash Flow Architecture ({sym})", height=400, **LAYOUT)
    return fig


def _chart_monthly_cashflow(faithful: pd.DataFrame, months: list[str], sym: str) -> go.Figure:
    def m_sum(b: str) -> list[float]:
        s = faithful[faithful["ECONOMIC_BUCKET"] == b].groupby("MONTH")["AMOUNT"].sum()
        return [float(s.get(m, 0.0)) for m in months]

    inc_m, op_m, debt_m, wlt_m = m_sum("Income"), m_sum("Operating Burn"), m_sum("Debt Servicing"), m_sum("Wealth Building")
    fig = go.Figure()
    fig.add_trace(go.Bar(name="Operating Burn", x=months, y=op_m, marker_color="#F59E0B", offsetgroup=0))
    fig.add_trace(go.Bar(name="Debt Servicing", x=months, y=debt_m, base=op_m, marker_color="#DC2626", offsetgroup=0))
    fig.add_trace(go.Bar(name="Wealth Building", x=months, y=wlt_m, base=[o + d for o, d in zip(op_m, debt_m)], marker_color="#0D9488", offsetgroup=0))
    fig.add_trace(go.Bar(name="Recorded Income", x=months, y=inc_m, marker_color="#334155", offsetgroup=1))
    fig.update_layout(
        title="Monthly 4-Bucket Outflows vs. Income", barmode="group",
        yaxis_tickprefix=sym, yaxis_tickformat=",.0f", height=380,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1), **LAYOUT,
    )
    return fig


def _chart_rail_migration(faithful: pd.DataFrame, months: list[str], registry: AccountRegistry) -> go.Figure:
    op = faithful[(faithful["ECONOMIC_BUCKET"] == "Operating Burn") & (faithful["SUB_BUCKET"] != "Fixed Essential")]
    piv = op.pivot_table(index="MONTH", columns="SOURCE_ACCOUNT", values="AMOUNT", aggfunc="count", fill_value=0).reindex(months, fill_value=0)
    colors = registry.color_map()
    fig = go.Figure()
    for acc in piv.sum().sort_values(ascending=False).index:
        fig.add_trace(go.Bar(name=acc, x=months, y=piv[acc].tolist(), marker_color=colors.get(acc, "#64748B")))
    fig.update_layout(
        title="Payment Rail Migration (Variable Swipes / Month)", barmode="stack",
        yaxis_title="Transactions", height=380,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1), **LAYOUT,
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
    fig.add_trace(go.Scatter(x=all_days, y=pace, mode="lines", name=f"Budget Pace ({sym}{budget:,.0f})", line=dict(color="#94A3B8", dash="dash")))

    m_df = faithful[(faithful["MONTH"] == latest) & (faithful["ECONOMIC_BUCKET"] == "Operating Burn") & (faithful["SUB_BUCKET"] != "Fixed Essential")].copy()
    if not m_df.empty:
        m_df["DAY"] = m_df["DATETIME"].dt.day
        max_d = int(m_df["DAY"].max())
        cum = m_df.groupby("DAY")["AMOUNT"].sum().reindex(range(1, max_d + 1), fill_value=0.0).cumsum()
        fig.add_trace(go.Scatter(
            x=list(cum.index), y=cum.values.tolist(), mode="lines+markers", name=f"Actual ({latest})",
            line=dict(color="#DC2626" if cum.iloc[-1] > pace[max_d - 1] else "#0D9488", width=3),
        ))
    fig.update_layout(
        title=f"Variable Burn Pacing Curve ({latest})", xaxis_title="Day of Month",
        yaxis_tickprefix=sym, yaxis_tickformat=",.0f", height=360,
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1), **LAYOUT,
    )
    return fig


def _chart_heatmap(faithful: pd.DataFrame, sym: str) -> go.Figure:
    op = faithful[(faithful["ECONOMIC_BUCKET"] == "Operating Burn") & (faithful["SUB_BUCKET"] != "Fixed Essential")]
    days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    piv = op.pivot_table(index="DAY_NAME", columns="HOUR", values="AMOUNT", aggfunc="sum", fill_value=0.0).reindex(index=days, fill_value=0.0).reindex(columns=range(24), fill_value=0.0)
    fig = go.Figure(go.Heatmap(
        z=piv.values, x=[f"{h:02d}:00" for h in range(24)], y=days, colorscale="YlOrRd",
        hovertemplate="Day: %{y}<br>Hour: %{x}<br>Spend: " + sym + "%{z:,.0f}<extra></extra>",
    ))
    fig.update_layout(title="Behavioral Spending Heatmap (Day × Hour)", xaxis_title="Hour", height=360, **LAYOUT)
    return fig