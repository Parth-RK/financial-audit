"""Self-contained interactive HTML executive report and artifact exporter."""

from __future__ import annotations

import html
import json
import os
from typing import Any, Dict
import pandas as pd
from .models import AccountRegistry


def _df_to_html_table(df: pd.DataFrame, empty_msg: str = "No records found.") -> str:
    if df.empty:
        return f"<p class='muted'>{html.escape(empty_msg)}</p>"
    return df.to_html(index=False, classes="audit-table", border=0, float_format=lambda x: f"{x:,.2f}")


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

    # 1. Reconciled CSV
    csv_out = os.path.join(output_dir, "reconciled_ledger.csv")
    results["df"].to_csv(csv_out, index=False)

    # 2. Compact JSON summary (ideal input if you ever want an LLM narrative layer)
    json_out = os.path.join(output_dir, "audit_summary.json")
    summary_payload = {
        "kpis": k,
        "alerts": results["alerts"],
        "unregistered_accounts": sorted(registry.unregistered_accounts.keys()),
    }
    with open(json_out, "w", encoding="utf-8") as f:
        json.dump(summary_payload, f, indent=2, default=str)

    # 3. Interactive Self-Contained HTML Dashboard
    html_out = os.path.join(output_dir, f"audit_report_{k['latest_month'] or 'all'}.html")

    alerts_html = "".join(
        f"<div class='alert alert-{a['level']}'><strong>{html.escape(a['title'])}</strong> — {html.escape(a['detail'])}</div>"
        for a in results["alerts"]
    )

    unreg_yaml = registry.yaml_snippets_for_unregistered()
    unreg_block = f"<pre class='code-box'>{html.escape(unreg_yaml)}</pre>" if unreg_yaml else ""

    chart_divs = {
        name: fig.to_html(full_html=False, include_plotlyjs=False, config={"responsive": True})
        for name, fig in charts.items()
    }

    anomalies_view = results["anomalies"][
        ["TIME", "CATEGORY", "SOURCE_ACCOUNT", "AMOUNT", "CAT_MEDIAN", "MODIFIED_Z", "NOTES"]
    ].head(25) if not results["anomalies"].empty else pd.DataFrame()

    acc_view = results["account_balances"][
        ["account", "type", "status", "computed_balance", "reported_balance", "reconciliation_drift", "utilization_pct"]
    ]

    page_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>Forensic Financial Audit — {html.escape(str(k['latest_month'] or 'Ledger'))}</title>
<script src="https://cdn.plot.ly/plotly-2.32.0.min.js"></script>
<style>
  body {{ font-family: Inter, system-ui, -apple-system, sans-serif; background: #F8FAFC; color: #0F172A; margin: 0; padding: 24px; }}
  .container {{ max-width: 1280px; margin: 0 auto; }}
  h1 {{ margin: 0 0 4px 0; font-size: 24px; }}
  .subtitle {{ color: #64748B; margin-bottom: 20px; font-size: 14px; }}
  .kpi-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 14px; margin-bottom: 20px; }}
  .card {{ background: #FFFFFF; border: 1px solid #E2E8F0; border-radius: 12px; padding: 16px; box-shadow: 0 1px 2px rgba(0,0,0,0.03); }}
  .kpi-label {{ font-size: 11px; text-transform: uppercase; letter-spacing: 0.05em; color: #64748B; font-weight: 600; }}
  .kpi-val {{ font-size: 22px; font-weight: 700; margin-top: 6px; }}
  .kpi-sub {{ font-size: 12px; color: #64748B; margin-top: 4px; }}
  .pos {{ color: #0D9488; }} .neg {{ color: #DC2626; }} .warn {{ color: #D97706; }}
  .alert {{ padding: 12px 14px; border-radius: 8px; margin-bottom: 10px; font-size: 13px; border-left: 4px solid; }}
  .alert-red {{ background: #FEF2F2; border-color: #DC2626; color: #991B1B; }}
  .alert-amber {{ background: #FFFBEB; border-color: #D97706; color: #92400E; }}
  .alert-green {{ background: #F0FDF4; border-color: #16A34A; color: #166534; }}
  .grid-2 {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(540px, 1fr)); gap: 16px; margin-bottom: 18px; }}
  .section {{ margin-bottom: 22px; }}
  h2 {{ font-size: 17px; margin: 0 0 12px 0; border-bottom: 1px solid #E2E8F0; padding-bottom: 6px; }}
  .audit-table {{ width: 100%; border-collapse: collapse; font-size: 12.5px; }}
  .audit-table th {{ background: #F1F5F9; text-align: left; padding: 8px 10px; border-bottom: 2px solid #CBD5E1; }}
  .audit-table td {{ padding: 7px 10px; border-bottom: 1px solid #E2E8F0; }}
  .code-box {{ background: #0F172A; color: #E2E8F0; padding: 12px; border-radius: 8px; font-size: 12px; overflow-x: auto; }}
  .muted {{ color: #64748B; font-size: 13px; }}
  @media print {{ body {{ background: #FFF; padding: 0; }} .card {{ break-inside: avoid; }} }}
</style>
</head>
<body>
<div class="container">
  <h1>Forensic Financial Audit Cockpit</h1>
  <div class="subtitle">
    Faithful Window: {cfg.faithful_tracking_start} → {html.escape(str(k['latest_month']))}
    | Rows Audited: {k['faithful_rows']:,} / {k['total_rows']:,}
    | Taxonomy Coverage: {k['taxonomy_coverage_pct']:.1f}%
    | Discretionary Notes: {k['notes_completeness_pct']:.1f}%
  </div>

  <div class="section">{alerts_html}{unreg_block}</div>

  <div class="kpi-grid">
    <div class="card">
      <div class="kpi-label">Liquid Net Position</div>
      <div class="kpi-val {'pos' if k['liquid_net_position'] >= 0 else 'neg'}">{sym}{k['liquid_net_position']:,.2f}</div>
      <div class="kpi-sub">Cash Cover: {k['liquidity_coverage_pct']:.1f}% of Credit Debt</div>
    </div>
    <div class="card">
      <div class="kpi-label">Est. True Net Worth</div>
      <div class="kpi-val {'pos' if k['est_true_net_worth'] >= 0 else 'neg'}">{sym}{k['est_true_net_worth']:,.2f}</div>
      <div class="kpi-sub">Incl. Inv ({sym}{k['est_portfolio_value']:,.0f}) − Rem EMI ({sym}{k['rem_emi_liability']:,.0f})</div>
    </div>
    <div class="card">
      <div class="kpi-label">Pro-Forma Income</div>
      <div class="kpi-val">{sym}{k['pro_forma_income']:,.2f}</div>
      <div class="kpi-sub">Recorded: {sym}{k['tot_income']:,.2f} (+{sym}{k['pro_forma_added_salary']:,.0f} est.)</div>
    </div>
    <div class="card">
      <div class="kpi-label">True Operating Burn</div>
      <div class="kpi-val warn">{sym}{k['tot_op_burn']:,.2f}</div>
      <div class="kpi-sub">Net after P2P splits: {sym}{k['net_op_burn_after_p2p']:,.2f}</div>
    </div>
    <div class="card">
      <div class="kpi-label">Wealth Building Rate</div>
      <div class="kpi-val pos">{k['investment_rate_pct']:.1f}%</div>
      <div class="kpi-sub">Invested: {sym}{k['tot_wealth']:,.2f} | Debt Svc: {sym}{k['tot_debt']:,.2f}</div>
    </div>
    <div class="card">
      <div class="kpi-label">Safe-to-Spend ({html.escape(str(k['latest_month']))})</div>
      <div class="kpi-val {'pos' if k['safe_to_spend_daily'] >= 0 else 'neg'}">{sym}{k['safe_to_spend_daily']:,.0f}/day</div>
      <div class="kpi-sub">{k['days_remaining']} days left | MTD Disc: {sym}{k['mtd_disc_spend']:,.0f}</div>
    </div>
  </div>

  <div class="section card">{chart_divs['sankey']}</div>

  <div class="grid-2">
    <div class="card">{chart_divs['monthly_cashflow']}</div>
    <div class="card">{chart_divs['rail_migration']}</div>
  </div>

  <div class="grid-2">
    <div class="card">{chart_divs['pacing']}</div>
    <div class="card">{chart_divs['behavioral_heatmap']}</div>
  </div>

  <div class="section card">
    <h2>1. Account Balance Sheet & Conservation Check</h2>
    {_df_to_html_table(acc_view)}
  </div>

  <div class="section card">
    <h2>2. 4-Bucket Categorical Breakdown (Faithful Window)</h2>
    {_df_to_html_table(results['cat_summary'])}
  </div>

  <div class="section card">
    <h2>3. Installment Loan / EMI Forward Liability & GST-Implied Interest</h2>
    {_df_to_html_table(results['emi_tracker'], "No installment loans configured.")}
  </div>

  <div class="grid-2">
    <div class="card">
      <h2>4. Robust Statistical Anomalies (Modified Z-Score / IQR)</h2>
      {_df_to_html_table(anomalies_view, "No statistical anomalies detected.")}
    </div>
    <div class="card">
      <h2>5. Recurring Micro-Transaction Leaks (Top 15)</h2>
      {_df_to_html_table(results['micro_leaks'])}
    </div>
  </div>
</div>
</body>
</html>"""

    with open(html_out, "w", encoding="utf-8") as f:
        f.write(page_html)

    return {"html": html_out, "csv": csv_out, "json": json_out}