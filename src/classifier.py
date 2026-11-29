"""Structural, category-first classification engine (zero keyword lists, zero hardcoded amounts)."""

from __future__ import annotations

from typing import Dict, Tuple
import pandas as pd
from .models import RulesConfig


def _build_expense_lookup(cfg: RulesConfig) -> Dict[str, Tuple[str, str]]:
    """Maps lowercase CSV category -> (ECONOMIC_BUCKET, SUB_BUCKET)."""
    cm = cfg.category_map
    lookup: Dict[str, Tuple[str, str]] = {}
    for c in cm.wealth_building:
        lookup[c.lower()] = ("Wealth Building", "Wealth Building")
    for c in cm.debt_servicing:
        lookup[c.lower()] = ("Debt Servicing", "Debt Servicing")
    for c in cm.fixed_essential:
        lookup[c.lower()] = ("Operating Burn", "Fixed Essential")
    for c in cm.variable_essential:
        lookup[c.lower()] = ("Operating Burn", "Variable Essential")
    for c in cm.discretionary:
        lookup[c.lower()] = ("Operating Burn", "Discretionary")
    for c in cm.leakage:
        lookup[c.lower()] = ("Operating Burn", "Accounting Leakage")
    return lookup


def apply_classification(df: pd.DataFrame, cfg: RulesConfig) -> pd.DataFrame:
    exp_lookup = _build_expense_lookup(cfg)
    primary_inc = {c.lower() for c in cfg.category_map.income_primary}
    other_inc = {c.lower() for c in cfg.category_map.income_other}
    splits = {k.lower(): v for k, v in cfg.amount_splits.items()}

    # Wealth building categories also handle redemptions (capital withdrawals)
    wealth_cats = {c.lower() for c in cfg.category_map.wealth_building}

    buckets, sub_buckets, audit_cats, rule_ids = [], [], [], []

    for row in df.itertuples(index=False):
        t_type = row.TYPE
        orig_cat = row.CATEGORY
        cat_key = orig_cat.lower()
        amt = float(row.AMOUNT)
        tags = set(row.TAGS)
        src_type = row.SOURCE_TYPE
        dst_type = row.DEST_TYPE

        if not row.IS_FAITHFUL_WINDOW:
            buckets.append("Pre-Tracker Artifact")
            sub_buckets.append("Pre-Tracker")
            audit_cats.append(f"Pre-Tracker ({orig_cat or t_type})")
            rule_ids.append("PRE_WINDOW")
            continue

        # 1. Income (or Wealth Redemption if category is in wealth_building)
        if t_type == "(+) Income":
            if "dividend" in tags or "yield" in tags:
                buckets.append("Income")
                sub_buckets.append("Other Income")
                audit_cats.append("Dividend / Yield (Tagged)")
                rule_ids.append("TAG_DIVIDEND")
            elif cat_key in wealth_cats:
                # Capital withdrawal from investment = Wealth Redemption, NOT income
                buckets.append("Wealth Redemption")
                sub_buckets.append("Wealth Redemption")
                audit_cats.append(f"Investment Redemption ({orig_cat})")
                rule_ids.append("WLT_REDEEM")
            elif cat_key in primary_inc:
                buckets.append("Income")
                sub_buckets.append("Primary Income")
                audit_cats.append(f"Primary Income ({orig_cat})")
                rule_ids.append("INC_PRIMARY")
            elif cat_key in other_inc:
                buckets.append("Income")
                sub_buckets.append("Other Income")
                audit_cats.append(f"Other Income ({orig_cat})")
                rule_ids.append("INC_OTHER")
            else:
                buckets.append("Income")
                sub_buckets.append("Unmapped Income")
                audit_cats.append(f"Unmapped Income ({orig_cat or 'Blank'})")
                rule_ids.append("INC_UNMAPPED")
            continue

        # 2. Transfers (100% Topology-Driven — no friend name lists!)
        if t_type == "(*) Transfer":
            buckets.append("Transfer")
            if "p2p" in tags or "split" in tags:
                sub_buckets.append("P2P Split")
                audit_cats.append("P2P Split Reimbursement (Tagged)")
                rule_ids.append("TRF_TAG_P2P")
            elif dst_type == "credit_line":
                sub_buckets.append("Credit Settlement")
                audit_cats.append("Debt & Credit Bill Settlement")
                rule_ids.append("TRF_CREDIT_PAY")
            elif src_type == "credit_line" and dst_type in {"bank", "wallet", "cash"}:
                # Money flowing OUT of a credit card into bank/wallet is structurally a split/reimbursement or cash-out
                sub_buckets.append("P2P Split")
                audit_cats.append("Credit-to-Cash / P2P Split Reimbursement")
                rule_ids.append("TRF_CREDIT_OUTFLOW")
            elif src_type == "brokerage_cash" or dst_type == "brokerage_cash":
                sub_buckets.append("Investment Routing")
                audit_cats.append("Investment Capital Routing")
                rule_ids.append("TRF_BROKER")
            else:
                sub_buckets.append("Internal Liquidity")
                audit_cats.append("Internal Liquidity Routing")
                rule_ids.append("TRF_INTERNAL")
            continue

        # 3. Expenses -> Optional #tag overrides first, then Category Map + Numeric Splitters
        if "fee" in tags or "charges" in tags:
            bucket, sub, rid = "Operating Burn", "Variable Essential", "TAG_FEE"
        elif "fixed" in tags:
            bucket, sub, rid = "Operating Burn", "Fixed Essential", "TAG_FIXED"
        elif "wealth" in tags:
            bucket, sub, rid = "Wealth Building", "Wealth Building", "TAG_WEALTH"
        elif "debt" in tags:
            bucket, sub, rid = "Debt Servicing", "Debt Servicing", "TAG_DEBT"
        elif "discretionary" in tags or "luxury" in tags:
            bucket, sub, rid = "Operating Burn", "Discretionary", "TAG_DISC"
        elif cat_key in exp_lookup:
            bucket, sub = exp_lookup[cat_key]
            rid = f"CAT_{sub.upper().replace(' ', '_')}"
        else:
            bucket, sub, rid = "Operating Burn", "Unmapped Expense", "EXP_UNMAPPED"

        # Apply generic numeric amount split (e.g., Food <200 vs >=200)
        if cat_key in splits:
            sp = splits[cat_key]
            label = sp.above_label if amt >= sp.threshold else sp.below_label
            rid = f"{rid}_SPLIT"
        else:
            label = orig_cat or "Unlabeled Expense"

        buckets.append(bucket)
        sub_buckets.append(sub)
        audit_cats.append(label)
        rule_ids.append(rid)

    out = df.copy()
    out["ECONOMIC_BUCKET"] = buckets
    out["SUB_BUCKET"] = sub_buckets
    out["AUDIT_CATEGORY"] = audit_cats
    out["MATCHED_RULE_ID"] = rule_ids
    return out