"""Pydantic v2 schema for static rules.yaml and dynamic AccountRegistry."""

from __future__ import annotations

from datetime import date, datetime
from typing import Dict, List, Literal, Optional
import yaml
from pydantic import BaseModel, Field, model_validator

AccountType = Literal["cash", "bank", "wallet", "credit_line", "brokerage_cash", "unknown"]
AccountStatus = Literal["active", "archived"]

FALLBACK_PALETTE = [
    "#0EA5E9", "#8B5CF6", "#EC4899", "#10B981", "#F97316",
    "#6366F1", "#84CC16", "#06B6D4", "#E11D48", "#A855F7",
]


class BalanceAnchorConfig(BaseModel):
    as_of: datetime
    balances: Dict[str, float] = Field(default_factory=dict)


class AccountConfig(BaseModel):
    id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    aliases: List[str] = Field(default_factory=list)
    type: AccountType
    status: AccountStatus = "active"
    include_in_liquidity: bool = True
    credit_limit: Optional[float] = Field(default=None, gt=0)
    color: Optional[str] = None

    @model_validator(mode="after")
    def validate_credit_limit(self) -> "AccountConfig":
        if self.credit_limit is not None and self.type != "credit_line":
            raise ValueError(f"Account '{self.name}' sets credit_limit but type is '{self.type}'.")
        return self


class CategoryMapConfig(BaseModel):
    income_primary: List[str] = Field(default_factory=lambda: ["Salary"])
    income_other: List[str] = Field(default_factory=list)
    wealth_building: List[str] = Field(default_factory=lambda: ["Investment"])
    debt_servicing: List[str] = Field(default_factory=lambda: ["EMI", "Tax"])
    fixed_essential: List[str] = Field(default_factory=list)
    variable_essential: List[str] = Field(default_factory=list)
    discretionary: List[str] = Field(default_factory=list)
    leakage: List[str] = Field(default_factory=lambda: ["MISC"])


class AmountSplitRule(BaseModel):
    threshold: float = Field(..., gt=0)
    below_label: str
    above_label: str


class GuardrailsConfig(BaseModel):
    monthly_discretionary_budget: float = Field(12000.0, gt=0)
    target_monthly_investment: float = Field(10000.0, ge=0)
    max_credit_utilization_pct: float = Field(30.0, gt=0, le=100)
    min_liquidity_coverage_pct: float = Field(100.0, ge=0)
    max_fixed_obligation_pct: float = Field(50.0, gt=0, le=100)
    gst_rate_on_debt_tax: float = Field(0.18, gt=0, lt=1)
    high_velocity_swipes_per_day: int = Field(7, ge=1)
    anomaly_min_samples: int = Field(8, ge=3)
    anomaly_modified_z_threshold: float = Field(3.5, gt=0)


class RulesConfig(BaseModel):
    schema_version: str = "2.1"
    currency_symbol: str = "₹"
    faithful_tracking_start: date
    balance_anchor: BalanceAnchorConfig
    accounts: List[AccountConfig] = Field(..., min_length=1)
    category_map: CategoryMapConfig = Field(default_factory=CategoryMapConfig)
    amount_splits: Dict[str, AmountSplitRule] = Field(default_factory=dict)
    guardrails: GuardrailsConfig = Field(default_factory=GuardrailsConfig)

    @model_validator(mode="after")
    def validate_unique_accounts(self) -> "RulesConfig":
        seen_ids, seen_names = set(), {}
        for acc in self.accounts:
            if acc.id in seen_ids:
                raise ValueError(f"Duplicate account id: '{acc.id}'")
            seen_ids.add(acc.id)
            for label in [acc.name, *acc.aliases]:
                key = label.strip().lower()
                if key in seen_names:
                    raise ValueError(f"Account name/alias collision: '{label}'")
                seen_names[key] = acc.name
        return self


class AccountRegistry:
    """Resolves account names/aliases, resolves anchor balances, and auto-discovers unknown accounts."""

    def __init__(self, config: RulesConfig):
        self.config = config
        self._lookup: Dict[str, AccountConfig] = {}
        self.accounts_by_name: Dict[str, AccountConfig] = {}
        self.unregistered_accounts: Dict[str, AccountConfig] = {}
        self._palette_idx = 0

        for acc in config.accounts:
            if not acc.color:
                acc.color = self._next_color()
            self.accounts_by_name[acc.name] = acc
            for label in [acc.name, *acc.aliases]:
                self._lookup[label.strip().lower()] = acc

        # Map anchor balances to canonical account names
        self._anchor_balances: Dict[str, float] = {}
        for raw_name, bal in config.balance_anchor.balances.items():
            canon = self.resolve(raw_name).name
            self._anchor_balances[canon] = float(bal)

    def _next_color(self) -> str:
        c = FALLBACK_PALETTE[self._palette_idx % len(FALLBACK_PALETTE)]
        self._palette_idx += 1
        return c

    def resolve(self, raw_name: str) -> AccountConfig:
        clean = (raw_name or "").strip()
        key = clean.lower()
        if key in self._lookup:
            return self._lookup[key]

        if clean not in self.unregistered_accounts:
            auto_acc = AccountConfig(
                id=f"unregistered_{len(self.unregistered_accounts) + 1}",
                name=clean or "EMPTY_ACCOUNT",
                type="unknown",
                status="active",
                include_in_liquidity=False,
                color=self._next_color(),
            )
            self.unregistered_accounts[clean] = auto_acc
            self._lookup[key] = auto_acc
            self.accounts_by_name[auto_acc.name] = auto_acc
        return self.unregistered_accounts[clean]

    def canonical_name(self, raw_name: str) -> str:
        return self.resolve(raw_name).name

    def anchor_balance(self, canonical_name: str) -> float:
        return self._anchor_balances.get(canonical_name, 0.0)

    def color_map(self) -> Dict[str, str]:
        return {name: (acc.color or "#64748B") for name, acc in self.accounts_by_name.items()}

    def yaml_snippets_for_unregistered(self) -> str:
        if not self.unregistered_accounts:
            return ""
        lines = ["# Discovered in CSV — add to config/rules.yaml under accounts:"]
        for name in sorted(self.unregistered_accounts.keys()):
            slug = "".join(c if c.isalnum() else "_" for c in name.lower()).strip("_") or "new_acc"
            lines.append(f'  - {{ id: {slug}, name: "{name}", type: bank, status: active }}')
        return "\n".join(lines)


def load_rules(path: str) -> RulesConfig:
    with open(path, "r", encoding="utf-8") as f:
        return RulesConfig.model_validate(yaml.safe_load(f))