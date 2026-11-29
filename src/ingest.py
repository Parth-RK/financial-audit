"""Deterministic CSV ingestion, optional #tag parsing, idempotent hashing, and account discovery."""

from __future__ import annotations

import hashlib
import io
import os
import re
from typing import Tuple
import pandas as pd
from .models import AccountRegistry

REQUIRED_COLS = {"TIME", "TYPE", "AMOUNT", "CATEGORY", "ACCOUNT", "NOTES"}
TAG_PATTERN = re.compile(r"#([a-zA-Z0-9_-]+)")


def _parse_transfer_pair(t_type: str, account_str: str) -> Tuple[str, str]:
    if t_type == "(*) Transfer" and "->" in account_str:
        src, dst = account_str.split("->", 1)
        return src.strip(), dst.strip()
    return account_str.strip(), ""


def load_and_clean_ledger(csv_path: str, registry: AccountRegistry) -> pd.DataFrame:
    if not os.path.isfile(csv_path):
        raise FileNotFoundError(f"Transaction CSV not found: {csv_path}")

    with open(csv_path, "r", encoding="utf-8-sig") as f:
        cleaned_text = "\n".join(line.rstrip(" \t\r\n") for line in f if line.strip())

    df = pd.read_csv(io.StringIO(cleaned_text), skipinitialspace=True)
    df.columns = df.columns.str.strip()
    missing = REQUIRED_COLS - set(df.columns)
    if missing:
        raise ValueError(f"CSV is missing required columns: {sorted(missing)}")

    for col in ["TIME", "TYPE", "CATEGORY", "ACCOUNT", "NOTES"]:
        df[col] = df[col].fillna("").astype(str).str.strip()

    df["AMOUNT"] = (
        df["AMOUNT"].astype(str).str.replace(",", "", regex=False).str.strip()
    )
    df["AMOUNT"] = pd.to_numeric(df["AMOUNT"], errors="coerce").fillna(0.0)
    df["DATETIME"] = pd.to_datetime(df["TIME"], format="%b %d, %Y %I:%M %p", errors="coerce")
    if df["DATETIME"].isna().any():
        mask = df["DATETIME"].isna()
        df.loc[mask, "DATETIME"] = pd.to_datetime(df.loc[mask, "TIME"], errors="coerce")

    df["DATE"] = df["DATETIME"].dt.date
    df["MONTH"] = df["DATETIME"].dt.to_period("M").astype(str)
    df["HOUR"] = df["DATETIME"].dt.hour
    df["DAY_NAME"] = df["DATETIME"].dt.day_name()

    # Optional lightweight #tags in NOTES (e.g., #p2p, #fixed, #work) — zero YAML upkeep
    df["TAGS"] = df["NOTES"].map(lambda s: [t.lower() for t in TAG_PATTERN.findall(s)])

    # Deterministic idempotent row fingerprint
    key_cols = ["TIME", "TYPE", "AMOUNT", "CATEGORY", "ACCOUNT", "NOTES"]
    occ_idx = df.groupby(key_cols, dropna=False).cumcount()
    raw_keys = (
        df["TIME"] + "|" + df["TYPE"] + "|" + df["AMOUNT"].map(lambda x: f"{x:.2f}")
        + "|" + df["CATEGORY"] + "|" + df["ACCOUNT"] + "|" + df["NOTES"]
        + "|" + occ_idx.astype(str)
    )
    df["TX_HASH"] = raw_keys.map(lambda s: hashlib.sha256(s.encode("utf-8")).hexdigest()[:16])

    # Split transfers and resolve canonical account names + types
    pairs = [_parse_transfer_pair(t, a) for t, a in zip(df["TYPE"], df["ACCOUNT"])]
    src_raw = [p[0] for p in pairs]
    dst_raw = [p[1] for p in pairs]

    df["SOURCE_ACCOUNT"] = [registry.canonical_name(s) if s else "" for s in src_raw]
    df["DEST_ACCOUNT"] = [registry.canonical_name(d) if d else "" for d in dst_raw]
    df["SOURCE_TYPE"] = [registry.resolve(s).type if s else "" for s in src_raw]
    df["DEST_TYPE"] = [registry.resolve(d).type if d else "" for d in dst_raw]

    cutoff = pd.Timestamp(registry.config.faithful_tracking_start)
    df["IS_FAITHFUL_WINDOW"] = df["DATETIME"].notna() & (df["DATETIME"] >= cutoff)
    return df