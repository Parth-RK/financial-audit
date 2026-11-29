"""Interactive HTML cockpit, reconciled CSV, and JSON summary exporter (v2.1)."""

from __future__ import annotations

import html
import json
import os
from typing import Any, Dict
import pandas as pd
from .models import AccountRegistry


def _tbl(df: pd.DataFrame, empty: str = "No records.") -> str:
    if df.empty:
        return f"<p class='muted'>{html.escape(empty)}</p>"
    return df.to_html(
        index=False,
        classes="audit-table",
        border=0,
        float_format=lambda x: f"{x:,.2f}",
        na_rep="—",
    )


def export_artifacts(
    results: Dict[str, Any],
    charts: Dict[str, Any],
    registry: AccountRegistry,
    output_dir: str,
) -> Dict[str, str]:
    os.makedirs(output_dir, exist_ok=True)
    cfg = registry.config
    sym = cfg.currency_symbol
    k = results["kpis"]

    csv_out = os.path.join(output_dir, "reconciled_ledger.csv")
    results["df"].to_csv(csv_out, index=False)

    json_out = os.path.join(output_dir, "audit_summary.json")
    with open(json_out, "w", encoding="utf-8") as f:
        json.dump({"kpis": k, "alerts": results["alerts"]}, f, indent=2, default=str)

    html_out = os.path.join(output_dir, f"audit_report_{k['latest_month'] or 'all'}.html")

    alerts_html = "".join(
        f"<div class='alert alert-{a['level']}'><strong>{html.escape(a['title'])}</strong> — {html.escape(a['detail'])}</div>"
        for a in results["alerts"]
    )
    unreg = registry.yaml_snippets_for_unregistered()
    unreg_html = f"<pre class='code-box'>{html.escape(unreg)}</pre>" if unreg else ""

    c = {
        n: fig.to_html(full_html=False, include_plotlyjs=False, config={"responsive": True})
        for n, fig in charts.items()
    }

    # Defensive column selection for account balances & anomalies
    acc_cols = [
        col for col in [
            "account", "type", "status", "anchor_balance",
            "post_anchor_net_flow", "computed_balance", "credit_limit", "utilization_pct",
        ]
        if col in results["account_balances"].columns
    ]
    acc_view = results["account_balances"][acc_cols] if acc_cols else results["account_balances"]

    anom_view = (
        results["anomalies"][
            ["TIME", "CATEGORY", "SOURCE_ACCOUNT", "AMOUNT", "CAT_MEDIAN", "MODIFIED_Z", "NOTES"]
        ].head(25)
        if not results["anomalies"].empty
        else pd.DataFrame()
    )

    sts = k.get("safe_to_spend_daily")
    sts_val = f"{sym}{sts:,.0f}/day" if sts is not None else "N/A"
    sts_cls = ("pos" if sts >= 0 else "neg") if sts is not None else "muted"
    sts_sub = (
        f"{k['days_remaining']} days left | MTD Var: {sym}{k['mtd_disc_spend']:,.0f}"
        if sts is not None
        else f"No income/salary in window | MTD Var: {sym}{k['mtd_disc_spend']:,.0f}"
    )

    doc = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8">
<title>Financial Audit Cockpit — {html.escape(str(k['latest_month'] or 'All'))}</title>
<script src="https://cdn.plot.ly/plotly-2.32.0.min.js"></script>
<style>
  body {{ font-family: Inter, system-ui, -apple-system, sans-serif; background: #F8FAFC; color: #0F172A; margin: 0; padding: 24px; }}
  .container {{ max-width: 1280px; margin: 0 auto; }}
  h1 {{ margin: 0 0 4px 0; font-size: 24px; }} .sub {{ color: #64748B; margin-bottom: 18px; font-size: 13px; }}
  .kpis {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 14px; margin-bottom: 18px; }}
  .card {{ background: #FFF; border: 1px solid #E2E8F0; border-radius: 12px; padding: 16px; box-shadow: 0 1px 2px rgba(0,0,0,0.03); }}
  .k-lbl {{ font-size: 11px; text-transform: uppercase; letter-spacing: 0.04em; color: #64748B; font-weight: 600; }}
  .k-val {{ font-size: 21px; font-weight: 700; margin-top: 6px; }} .k-sub {{ font-size: 12px; color: #64748B; margin-top: 4px; }}
  .pos {{ color: #0D9488; }} .neg {{ color: #DC2626; }} .warn {{ color: #D97706; }}
  .alert {{ padding: 10px 14px; border-radius: 8px; margin-bottom: 8px; font-size: 13px; border-left: 4px solid; }}
  .alert-red {{ background: #FEF2F2; border-color: #DC2626; color: #991B1B; }}
  .alert-amber {{ background: #FFFBEB; border-color: #D97706; color: #92400E; }}
  .alert-green {{ background: #F0FDF4; border-color: #16A34A; color: #166534; }}
  .grid-2 {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(540px, 1fr)); gap: 16px; margin-bottom: 16px; }}
  .sec {{ margin-bottom: 18px; }} h2 {{ font-size: 16px; margin: 0 0 10px 0; border-bottom: 1px solid #E2E8F0; padding-bottom: 6px; }}
  .audit-table {{ width: 100%; border-collapse: collapse; font-size: 12.5px; }}
  .audit-table th {{ background: #F1F5F9; text-align: left; padding: 8px; border-bottom: 2px solid #CBD5E1; }}
  .audit-table td {{ padding: 7px 8px; border-bottom: 1px solid #E2E8F0; }}
  .code-box {{ background: #0F172A; color: #E2E8F0; padding: 12px; border-radius: 8px; font-size: 12px; overflow-x: auto; }}
  .muted {{ color: #64748B; font-size: 13px; }}
  @media print {{ body {{ background: #FFF; padding: 0; }} .card {{ break-inside: avoid; }} }}
</style></head>
<body><div class="container">
  <h1>Personal Financial Audit Cockpit</h1>
  <div class="sub">
    Faithful Window: {cfg.faithful_tracking_start} → {html.escape(str(k['latest_month']))}
    | Balance Anchor: {html.escape(k['anchor_as_of'])}
    | Rows: {k['faithful_rows']:,}/{k['total_rows']:,}
    | Taxonomy Coverage: {k['taxonomy_coverage_pct']:.1f}%
  </div>

  <div class="sec">{alerts_html}{unreg_html}</div>

  <div class="kpis">
    <div class="card"><div class="k-lbl">Liquid Net Position</div>
      <div class="k-val {'pos' if k['liquid_net_position'] >= 0 else 'neg'}">{sym}{k['liquid_net_position']:,.2f}</div>
      <div class="k-sub">Cash Cover: {k['liquidity_coverage_pct']:.1f}% of Credit Debt</div></div>
    <div class="card"><div class="k-lbl">Net Position (Incl. Invested)</div>
      <div class="k-val {'pos' if k['est_net_position_incl_inv'] >= 0 else 'neg'}">{sym}{k['est_net_position_incl_inv']:,.2f}</div>
      <div class="k-sub">Net Inv: {sym}{k['invested_cost_basis']:,.0f} (In {sym}{k['gross_wealth']:,.0f} − Out {sym}{k['wealth_redemptions']:,.0f})</div></div>
    <div class="card"><div class="k-lbl">Pro-Forma Income</div>
      <div class="k-val">{sym}{k['pro_forma_income']:,.2f}</div>
      <div class="k-sub">Recorded: {sym}{k['tot_income']:,.2f} (+{sym}{k['pro_forma_added_salary']:,.0f} est.)</div></div>
    <div class="card"><div class="k-lbl">Operating Burn</div>
      <div class="k-val warn">{sym}{k['tot_op_burn']:,.2f}</div>
      <div class="k-sub">Net after P2P splits: {sym}{k['net_op_burn_after_p2p']:,.2f}</div></div>
    <div class="card"><div class="k-lbl">Wealth / Debt Servicing</div>
      <div class="k-val pos">{k['investment_rate_pct']:.1f}% Invested</div>
      <div class="k-sub">Debt Svc: {sym}{k['tot_debt']:,.0f} (Est Int: {sym}{k['implied_debt_interest']:,.0f})</div></div>
    <div class="card"><div class="k-lbl">Safe-to-Spend ({html.escape(str(k['latest_month']))})</div>
      <div class="k-val {sts_cls}">{sts_val}</div>
      <div class="k-sub">{sts_sub}</div></div>
  </div>

  <div class="sec card">{c.get('balance_trajectory', '')}</div>
  <div class="sec card">{c.get('sankey', '')}</div>
  <div class="grid-2"><div class="card">{c.get('monthly_cashflow', '')}</div><div class="card">{c.get('rail_migration', '')}</div></div>
  <div class="grid-2"><div class="card">{c.get('pacing', '')}</div><div class="card">{c.get('heatmap', '')}</div></div>

  <div class="sec card"><h2>1. Transaction-Computed Account Balances</h2>{_tbl(acc_view)}</div>
  <div class="sec card"><h2>2. 4-Bucket Categorical Breakdown</h2>{_tbl(results['cat_summary'])}</div>
  <div class="grid-2">
    <div class="card"><h2>3. Auto-Detected Recurring Commitments (≥2 Months)</h2>{_tbl(results.get('recurring', pd.DataFrame()), "None detected yet.")}</div>
    <div class="card"><h2>4. High-Frequency Micro-Leaks (Top 15)</h2>{_tbl(results['micro_leaks'])}</div>
  </div>
  <div class="sec card"><h2>5. Statistical Anomalies (Modified Z-Score / IQR)</h2>{_tbl(anom_view, "No anomalies detected.")}</div>
</div></body></html>"""

    with open(html_out, "w", encoding="utf-8") as f:
        f.write(doc)
    return {"html": html_out, "csv": csv_out, "json": json_out}