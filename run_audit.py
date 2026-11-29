#!/usr/bin/env python3
"""CLI entrypoint for the v2.1 Transaction-Driven Financial Audit System."""

import argparse
import os
import sys
from pydantic import ValidationError
from src.models import AccountRegistry, load_rules
from src.ingest import load_and_clean_ledger
from src.classifier import apply_classification
from src.analytics import run_analytics
from src.visualize import build_charts
from src.report import export_artifacts


def main() -> None:
    parser = argparse.ArgumentParser(description="Financial Audit System v2.1 (Anchor + Rules Driven)")
    parser.add_argument("csv_path", nargs="?", help="Path to transaction CSV export")
    parser.add_argument("--rules", default="config/rules.yaml", help="Path to static rules.yaml")
    parser.add_argument("--output-dir", default="./audit_output", help="Output directory")
    parser.add_argument("--validate-only", action="store_true", help="Validate rules.yaml and exit")
    args = parser.parse_args()

    try:
        cfg = load_rules(args.rules)
    except (FileNotFoundError, ValidationError, ValueError) as exc:
        print(f"[RULES ERROR] Invalid '{args.rules}':\n{exc}", file=sys.stderr)
        sys.exit(1)

    print(f"[OK] Rules validated ({len(cfg.accounts)} accounts | anchor: {cfg.balance_anchor.as_of}).")
    if args.validate_only:
        sys.exit(0)
    if not args.csv_path:
        parser.error("csv_path is required unless --validate-only is passed.")

    registry = AccountRegistry(cfg)
    df = load_and_clean_ledger(args.csv_path, registry)
    df = apply_classification(df, cfg)
    results = run_analytics(df, registry)
    charts = build_charts(results, registry)
    outputs = export_artifacts(results, charts, registry, args.output_dir)

    k = results["kpis"]
    sym = cfg.currency_symbol
    print("=" * 72)
    print(f"AUDIT COMPLETE | {k['faithful_rows']:,} faithful rows | {len(k['months_covered'])} months")
    print("=" * 72)
    print(f"Liquid Net Position : {sym}{k['liquid_net_position']:,.2f} (Cash Cover: {k['liquidity_coverage_pct']:.1f}%)")
    print(f"Incl. Invested Cost : {sym}{k['est_net_position_incl_inv']:,.2f}")
    print(f"Pro-Forma Income    : {sym}{k['pro_forma_income']:,.2f} | Operating Burn: {sym}{k['tot_op_burn']:,.2f}")
    print(f"Safe-to-Spend       : {sym}{k['safe_to_spend_daily']:,.0f}/day ({k['days_remaining']} days left)" if k['safe_to_spend_daily'] is not None else "Safe-to-Spend       : N/A ({k['days_remaining']} days left)")
    print("-" * 72)
    for a in results["alerts"]:
        print(f"[{a['level'].upper():5s}] {a['title']} — {a['detail']}")
    print("-" * 72)
    print(f"Dashboard : {os.path.abspath(outputs['html'])}")


if __name__ == "__main__":
    main()