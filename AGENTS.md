# FamilyFund agent guidance

## Shared configuration

- Read `~/.claude/CLAUDE.md` and applicable repository `CLAUDE.md` / `CLAUDE.local.md` files before substantive work. Follow their explicit imports and applicable rules.
- Reuse relevant original skills exposed through `~/.agents/skills/claude`; apply only tools actually available in the current harness.
- Do not add `Co-authored-by` trailers automatically. Keep credentials, private connection details and personal identifiers out of documentation and commits.

## Investment research must start with the actual account

Before evaluating an existing holding, its next purchase tranche, an exit, or a change in allocation:

1. Locate the live data directory from `$FAMILYFUND_DATA`. Read the latest `portfolio.csv` snapshot and the relevant `transaction.csv` records; consult the FamilyFund MCP when available. Do not substitute archived report copies or conversation recollection for the live account.
2. Match by asset code, allowing only verified code aliases and historical category changes. Establish current shares, market value, cost convention, last transaction and snapshot date. For tranche plans, reconcile transaction amounts and fees with snapshot share changes and asset NCF.
3. Read the current research decision, its history and the original tranche conditions. State which tranches were actually executed, which remain pending and how much room remains under the agreed target. A research recommendation is not evidence of execution.
4. Calculate portfolio weights using explicit denominators: total financial assets, equity assets or individual stocks. Include Cash when assessing the economic allocation even where a Dashboard visualization excludes it. Keep fund assets distinct from household net worth.
5. Separate account snapshot dates, transaction dates, financial reporting cutoffs and live quote times. Repricing a holding for a scenario does not refresh the rest of the portfolio. Never present the calculation date as the underlying snapshot date.
6. Independently check connector output for units, percentage formatting and aggregation errors. Prefer verified underlying data when rendered tool output conflicts with it.

If these sources disagree, describe the concrete discrepancy and the parts already verified. Continue research that does not depend on resolving it. Do not fabricate trades, repair records silently or ask the user to repeat information already available in the account.

## ESPP cost and salary reconciliation

- Inspect the actual Own SAP input formula before interpreting CNY, Cost_CNY or Discount_Ratio. The current formula uses Purchase cost = P × (1 − t), Match cost = M × t, and ESPP capital = their sum; t is the entered tax rate. These ratios are tax adjustments, not stock price discounts.
- Cost_CNY is the model's foregone net cash, including its assumed matching-tax burden, rather than the gross payroll deduction. Do not apply the marginal tax rate to it again. Reconcile dated source activities with the saved Company_Stock NCF, allowing verified delayed updates and same-period RSU entries.
- Separate acquisition-time tax savings and net matching benefits from later market-price, FX and dividend returns. Salary and investment totals must share the same period and count the plan benefit once. A generated CSV and matching NCF verify bookkeeping consistency, not the actual payroll tax-withholding path or legal sale-tax basis.
- Preserve current data and investment rules during a terminology correction. Check actual payroll evidence before changing assumptions about where matching taxes are paid.

## Keep research revisions and agreed execution rules distinct

- Do not recommend executing a tranche already completed. An elapsed report date never makes an old recommendation a new order.
- Before changing an action or trigger, compare the old rule with the current evidence. Identify separately: genuinely new information, corrected calculation errors, reinterpretation of previously known facts and a proposed change in the valuation framework.
- Check the original rule as written. Do not replace year-on-year growth with sequential growth, a price multiple with an old fixed price, or a group cash-flow measure with owner earnings without explaining the change.
- Update a multiple-based price reference when its verified denominator changes, while preserving the original rule and its historical price. Price movement alone is not evidence of deteriorating business quality.
- A more cautious interpretation does not automatically invalidate an agreed tranche plan. Explain any evidence that actually defeats the original premise. Changes to an agreed investment strategy require explicit discussion and consensus; distinguish proposed revisions from rules already in force. This does not require renewed permission for factual corrections or other work the user has already authorized.
- A target allocation is a ceiling or a planning reference, not an obligation to fill a position. Explain valuation uncertainty and portfolio loss exposure separately; a small position controls loss size but does not create a margin of safety.
- Label normalized earnings, discount rates, valuation multiples, safety discounts and stress losses as assumptions unless supported by independently verified evidence. Keep sensitivity tests consistent across cases and never treat an unsupported pessimistic parameter as proof that a purchase must be rejected.
- Update factual execution status and research history without recording transactions. Preserve previous decisions and reports. Follow the repository's backup, atomic-write and Obsidian/index synchronization rules.

## Completion checks

- For research source archiving, read docs/DESIGN_RESEARCH_LIBRARY.md and the shared CLAUDE.md rule. Keep original PDFs in iCloud FamilyFund reports/; sync reports, source references, excerpts and calculation workpapers to Obsidian/GitHub/GCP. Existing sources, _sources and dated workpaper directories are all valid. Verify archive files and evidence before treating a missing vault PDF or directory name as missing research.
- For research updates, verify source facts, arithmetic, mirror consistency and index metadata; software tests are unnecessary for Markdown-only work.
- Report the actual current account state, the evidence behind a changed judgment, and which proposed strategy questions remain unsettled.
