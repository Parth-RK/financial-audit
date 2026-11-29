# Personal Financial Audit Cockpit

Turn raw expense-tracker CSV exports into an **interactive financial dashboard** with live account balances, spending pacing, anomaly detection, and risk alerts—opened directly in your browser.

---

## Features

* **Interactive Executive Dashboard (`HTML`):** Opens locally in any browser with hover tooltips, zoomable charts, and clean print-to-PDF formatting.
* **Automatic Balance Tracking:** Set your account balances **once** for a known date—every past day and every future CSV export calculates balances automatically from transactions.
* **6 Decision-Making Charts:**
  * **Daily Liquidity Trajectory:** Track Liquid Cash vs. Credit Debt and Net Position day by day.
  * **Cash Flow Sankey:** Visualize exactly how income splits across Fixed Essentials, Discretionary Spend, Debt Servicing, and Investments.
  * **Monthly Outflows vs. Income:** Compare monthly consumption, EMI/debt, and investments against income.
  * **Payment Rail Migration:** See how your everyday swipes shift across UPI Lite, Bank, Cash, and Credit Cards month over month.
  * **Current-Month Pacing Curve:** Track whether your month-to-date spending is ahead of or behind your monthly budget.
  * **Behavioral Spending Heatmap:** Spot which days of the week and hours of the day drive impulse spending.
* **Automatic Leak & Spike Detection:**
  * Detects recurring bills, EMIs, and subscriptions repeating across 2+ months.
  * Highlights high-frequency micro-spends (e.g., daily snacks/beverages).
  * Flags statistically unusual transactions in each category.
* **Actionable Guardrail Alerts:** Red / Amber / Green banners warn you about low cash coverage, high credit utilization, overspending pace, or uncategorized rows.
* **Flexible Accounts & Optional `#tags`:** Add, rename, or archive accounts anytime; override any individual transaction directly from your expense app's `NOTES` field using `#p2p`, `#fixed`, `#wealth`, `#debt`, or `#luxury`.

---

## Quick Start

### 1. Install
Requires **Python 3.10+**.
```bash
pip install -r requirements.txt
```

### 2. Configure `config/rules.yaml`
Update `config/rules.yaml` once with:
* Your `faithful_tracking_start` date (ignores messy earlier onboarding records).
* Your `balance_anchor` (your account balances on a single known date).
* Your accounts, credit limits, and monthly budget targets under `guardrails`.

Verify your setup before running:
```bash
python run_audit.py --rules config/rules.yaml --validate-only
```

### 3. Run an Audit
```bash
python run_audit.py path/to/expenses.csv --rules config/rules.yaml --output-dir ./audit_output
```

### 4. Open Your Dashboard
Open **`./audit_output/audit_report_YYYY-MM.html`** in any web browser.

---

## Command-Line Options

| Option | Default | Description |
| :--- | :--- | :--- |
| `csv_path` | *(required)* | Path to your exported transaction CSV file. |
| `--rules` | `config/rules.yaml` | Path to your rules and account settings file. |
| `--output-dir` | `./audit_output` | Folder where the dashboard, CSV, and JSON files are saved. |
| `--validate-only` | `False` | Checks `rules.yaml` for typos or errors without running an audit. |

---

## Output Files

Every run creates three files inside `--output-dir`:

| File | What It Is |
| :--- | :--- |
| `audit_report_YYYY-MM.html` | Interactive dashboard with KPI cards, alerts, 6 charts, and audit tables. Print to PDF (`Ctrl+P`) to archive monthly snapshots. |
| `reconciled_ledger.csv` | Your full transaction history enriched with assigned financial buckets, categories, unique transaction IDs, and anomaly scores. |
| `audit_summary.json` | Compact JSON snapshot of all KPIs and triggered alerts. |

---

## Supported CSV Format

Export a standard 6-column CSV from your expense tracker:

```csv
"TIME","TYPE","AMOUNT","CATEGORY","ACCOUNT","NOTES"
"May 01, 2026 11:46 AM","(-) Expense","10000.00","Rent","Savings",""
"May 01, 2026 1:17 PM","(-) Expense","300.00","Food","UPI Lite","brownie"
"May 02, 2026 9:00 AM","(+) Income","102000.00","Salary","SalaryAcc",""
"May 03, 2026 6:15 PM","(*) Transfer","5000.00","Transfer","SalaryAcc->Credit Card","bill pay"
```

* **`TYPE` values:** `(+) Income`, `(-) Expense`, `(*) Transfer`.
* **Transfers:** Format `ACCOUNT` as `SourceAccount->DestinationAccount`.
* **Inline `#tags` (Optional):** Add `#p2p`, `#fixed`, `#wealth`, `#debt`, or `#luxury` inside `NOTES` to override how a specific transaction is classified.

---

## Customizing Accounts & Rules (`config/rules.yaml`)

### Account Types
Every account uses one of 5 types:
* `cash` — Physical cash on hand.
* `bank` — Checking, salary, or savings accounts.
* `wallet` — Prepaid/micro-payment wallets (e.g., UPI Lite).
* `credit_line` — Credit cards and BNPL lines (supports `credit_limit`).
* `brokerage_cash` — Uninvested cash sitting in a demat/broker account.

### Common Changes
* **Add an account:** Add a line under `accounts:` in `config/rules.yaml`:
  ```yaml
  - { id: hdfc_cc, name: "HDFC Millennia", type: credit_line, status: active, credit_limit: 80000 }
  ```
  *(If you forget, the audit still includes the new account automatically and prints the exact line to copy-paste.)*
* **Rename an account:** Change `name:` and keep the old name in `aliases: ["Old Name"]` so historical rows still match.
* **Remove/Close an account:** Set `status: archived` instead of deleting the entry so past charts and transfers stay accurate.
* **Split a category by amount:** Use `amount_splits:` (e.g., split `Food` at `200.0` to separate everyday snacks from dining-out spikes).

---

## Glossary

### Key Metrics & KPIs
| Term | Meaning |
| :--- | :--- |
| **Liquid Net Position** | `(Liquid Cash + Bank + Wallet + Brokerage Cash) − Total Credit Debt`. Shows your immediate short-term cash standing (excludes invested equity/mutual funds). |
| **Cash Cover (Liquidity Coverage %)** | `Liquid Cash ÷ Total Credit Debt × 100`. Below `100%` means your available cash cannot immediately pay off all current credit balances. |
| **Net Position (Incl. Invested)** | `Liquid Net Position + Cumulative Invested Cost Basis`. Adds back money you invested so investing doesn't make you look "in deficit." |
| **Pro-Forma Income** | Recorded income for the period plus an estimated salary (trailing 3-month median) if the latest partial month hasn't received salary yet. |
| **Operating Burn** | Total true consumption spending (`Fixed Essential + Variable Essential + Discretionary + Leakage`). Excludes investments and internal transfers. |
| **Net Operating Burn (after P2P)** | Operating Burn minus detected P2P split-bill reimbursements, giving a closer picture of your true personal spend. |
| **Wealth Building Rate (%)** | Percentage of Pro-Forma Income allocated to investments (SIPs, stocks, mutual funds). |
| **Debt Servicing & Est. Implied Interest** | Total EMI + debt tax outflows. Implied interest is estimated from EMI GST charges (`Tax ÷ GST Rate`, e.g., `Tax ÷ 0.18`). |
| **Safe-to-Spend (Daily)** | `(Month Income − Fixed Essentials − Debt − Target Investment − Month-to-Date Variable Spend) ÷ Days Remaining`. Shows how much variable money you can safely spend per day for the rest of the month. |
| **Fixed Obligation Ratio (%)** | `(Fixed Essentials + Debt Servicing) ÷ Pro-Forma Income × 100`. Measures how much of your income is locked into non-negotiable commitments. |
| **Credit Utilization (%)** | `Current Credit Balance Owed ÷ Credit Limit × 100` per credit card or BNPL line. |

### Audit Concepts & Alerts
| Term | Meaning |
| :--- | :--- |
| **Balance Anchor** | A single fixed date and set of known account balances in `rules.yaml` used as the reference point to calculate balances backwards and forwards from transactions. |
| **Faithful Tracking Window** | Transactions on or after `faithful_tracking_start`. Earlier rows are excluded from averages and KPIs so incomplete setup history doesn't skew your report. |
| **P2P Split Reimbursement** | Transfers flowing *out* of a credit line into a bank/wallet (or tagged `#p2p`), typically representing friends paying you back for shared bills. |
| **Modified Z-Score (Anomalies)** | A robust outlier score based on category **median** rather than average. Transactions exceeding your threshold (default `3.5`) are flagged as unusual spikes. |
| **Recurring Commitments** | Expenses with the exact same category and amount appearing across **2 or more distinct months** (e.g., subscriptions, premiums, telecom plans, EMIs). |
| **Taxonomy Coverage (%)** | Percentage of transactions cleanly matched to a configured category in `rules.yaml`. |
| **Alert Colors** | **Red:** Immediate financial risk (low cash cover, high credit utilization, budget exhausted). **Amber:** Structural warning or config action needed (unregistered account, unmapped category, high fixed costs). **Green:** All guardrails healthy. |

---

## Troubleshooting

* **`Safe-to-Spend` shows `N/A`:** Your CSV slice contains no income/salary rows yet to compute a monthly budget baseline.
* **Amber alert — `Balance Anchor Outside CSV Date Range`:** Your `balance_anchor.as_of` date is earlier or later than the dates in the CSV you passed. Export the full date range covering the anchor date for exact balances.
* **Amber alert — `New Account(s) Auto-Discovered`:** Your CSV contains an account not listed in `config/rules.yaml`. Copy the suggested YAML line printed in the dashboard into `accounts:` and set its proper `type`.
* **Amber alert — `Unmapped CSV Category(s)`:** You used a new category name in your tracker. Add it to the appropriate list under `category_map:` in `config/rules.yaml`.

## Project Structure

```text
financial_audit/
├── requirements.txt
├── config/
│   └── rules.yaml            # Static accounts, balance anchor, category map, guardrails
├── src/
│   ├── __init__.py
│   ├── models.py             # Pydantic v2 config validation & AccountRegistry
│   ├── ingest.py             # CSV cleaning, TX_HASH fingerprinting, #tag & transfer parsing
│   ├── classifier.py         # 4-bucket & account-type topology classifier
│   ├── analytics.py          # Bidirectional balances, recurrence, MAD Z-scores, KPIs & alerts
│   ├── visualize.py          # Dynamic Plotly chart builders
│   └── report.py             # Self-contained HTML cockpit, CSV & JSON exporters
├── tests/
│   └── test_audit.py         # Pytest verification suite
└── run_audit.py              # CLI entrypoint