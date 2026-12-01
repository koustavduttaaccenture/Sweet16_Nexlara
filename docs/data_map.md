# Data map (Step 0)

All files are in `data/` and are read-only (synthetic stand-in for a D365 Sales / CPQ export). Counts below were measured with the stdlib `csv` module, not taken from the brief.

| File | Rows | Primary key | Foreign keys | Notes |
|---|---|---|---|---|
| `opportunity_pipeline.csv` | 120 | `opp_id` | `sales_rep_id` (AE-nnn) | `deal_motion`: Renewal 36, Net New 26, Upsell 24, Cross-sell 22, Restructure 12. `account_name` is unique per opportunity (120 distinct). `renewal_risk_score` is filled only for Renewal rows (36/36). `close_date_target` is the *target close date*, not the contract expiry. |
| `quote_header.csv` | 85 | `quote_id` | `opp_id` -> opportunity, `first_approver_id` (APPR-001..010) | One opp can have up to 4 quote versions (`quote_version`). `deal_motion` always equals the opportunity's. Status: Rejected 49, Approved 18, Submitted 13, Draft 5. Holds `contract_start_date`/`contract_end_date`, `total_acv_eur`, `license_model`, `mcca_status`, `t_and_c_type`, `ml_approval_score`. |
| `bom_line_items.csv` | 354 | `bom_id` | `quote_id` -> quote, `sku_id` -> catalogue | The brief says ~640 lines; the file has 354 rows. Price/LEP/discount/phasing/SSP per line. |
| `sku_catalogue.csv` | 65 | `sku_id` | `successor_sku_id` -> sku_id | The brief says 68; the file has 65. Authoritative for list price, LEP, discount ceiling, SSP, lifecycle and successor. |
| `dhi_flags.csv` | 174 | `flag_id` | `quote_id`, `triggered_by_sku` | Used as the historical truth for the agreement report. |
| `approval_events.csv` | 300 | `event_id` | `quote_id`, `actor_id` | Roles: AE 117, First Approver 183. `approver_ooo_flag` true on 13 events. |
| `renewal_risk_signals.csv` | 48 | none (see below) | `account_name` -> opportunity | 48 rows but only 36 distinct accounts (26 once, 8 twice, 2 three times): one row per expiring *contract*, not per account. |
| `kpi_benchmarks.csv` | 18 | `metric_name` | none | Targets and benchmarks (cycle time, FBS cost, ...). |

## How the files join

```
opportunity_pipeline.opp_id ──1:N── quote_header.opp_id ──1:N── bom_line_items.quote_id
                                          │                         └── sku_id ──N:1── sku_catalogue.sku_id
                                          ├──1:N── dhi_flags.quote_id
                                          └──1:N── approval_events.quote_id
opportunity_pipeline.account_name ──1:N── renewal_risk_signals.account_name   (name join only, no id)
```

## What marks a renewal

`opportunity_pipeline.deal_motion == "Renewal"` (36 opportunities; stages: Closed Won 10, Approval 8, Qualification 8, Negotiation 6, Proposal 2, Closed Lost 2). The quote-side flag `quote_header.deal_motion == "Renewal"` (21 quotes on 13 opportunities) agrees with the opportunity for every quote. Only 13 of the 36 renewal opportunities have any quote yet, so 23 have "no draft".

"Plus any opportunity linked to an expiring prior contract" (from the prompt) matches nothing extra today: every account with a risk row is already a Renewal opportunity (all 36 names match), and no non-Renewal opportunity shares an account name with a risk row. The rule stays in the filter code but currently adds 0 rows.

## How a renewal links to its prior contract and quote

There is no explicit "prior contract id". Available links:

1. **Prior quote (existing code, `repo.previous_contract`)**: the last *Approved* quote on the same `opp_id` with a lower `quote_version`. Its BOM lines, `contract_end_date` and ACV are the prior contract. Only 6 renewal quotes are Approved, so most renewals have no prior quote at all.
2. **Contract expiry and current ARR**: `renewal_risk_signals.contract_end_date` / `current_arr_eur`, joined by normalised `account_name`. Because an account can have 2–3 rows, a rule is needed to pick one. Proposed: the row with the earliest `contract_end_date` on or after `as_of_date - grace`, else the most recent past one; the other rows are shown as "other contracts of this account". **This needs your OK.**
3. **Fallbacks when no prior quote exists**: opportunity `estimated_acv_eur` and `contract_years` (CRM estimate, unaudited), flagged "no prior BOM".

Weak-match flag: because the join is name-only, every renewal row carries `match_quality = name_exact | name_normalised | none`. Today all 36 are `name_exact`.

## Data caveats to design around

- **Dates are in 2025–2026 and `days_to_expiry` in the risk file is a stale snapshot.** `contract_end_date` ranges 2025-06-10 to 2026-09-19, so with `AS_OF_DATE` = today (2026-12-01) every row is Overdue. The code must recompute days from `contract_end_date` and `as_of_date`, never read the stored column. Demos should set `AS_OF_DATE` (e.g. 2025-05-01) to see a realistic spread of buckets.
- **Two risk scores per renewal.** `opportunity_pipeline.renewal_risk_score` and `renewal_risk_signals.renewal_risk_score` disagree (e.g. OPP-2025-00002: 0.11 vs 0.37). The prompt says the page-1 risk comes from the risk-signals file; the opportunity value will be shown as secondary on page 2.
- **Currency.** Quote headers are in USD/EUR/..., while the columns are named `_eur`. The existing code treats `_eur` columns as EUR; we keep that and note it.
- **Row counts differ from the brief** (BOM 354 vs ~640, SKUs 65 vs 68, flags 174 vs ~180, events 300 vs ~310).
- **No approver master data, no AE names, no OOO calendar.** Approvers exist only as ids; `config/approvers.csv` must be created and seeded.
