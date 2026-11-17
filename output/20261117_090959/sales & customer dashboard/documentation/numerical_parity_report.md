# Numerical Parity Validation

- Status: **PASS_WITH_REVIEW**
- Validation mode: `STATIC_EMULATION_PLUS_OPTIONAL_POWER_BI_RUNTIME_SNAPSHOT`
- Data tables checked: 4
- Data table mismatches: 0
- Calculations statically checked: 21
- Calculation static matches: 0
- Calculation mismatches: 0
- Review-required calculation checks: 21
- Power BI runtime queried/snapshot checked: NO

## Evidence Categories

- **Static materialization:** compares locally available source and generated model data.
- **Static calculation evaluation:** checks only formulas and filter contexts supported by
  the local evaluator. It does not execute the Power BI DAX engine.
- **Runtime parity:** requires a Power BI execution result or an explicitly supplied
  runtime snapshot. Do not infer runtime success from static checks.
- **Not evaluable:** a missing input, unsupported expression or absent context prevents
  a conclusion; it is not evidence of a match or mismatch.

## Recommended Validation Procedure

1. Investigate every mismatch, preserving the original source and output values.
2. Review complex calculations at grouped and filtered levels, not grand totals alone.
3. Verify partition/addressing, LOD scope, date logic and parameter dependencies.
4. Capture the Power BI runtime output when runtime parity is required.
5. Record evidence and a reviewer decision for every unresolved item.

## Interpretation

Static parity validates source materialization and a conservative subset of Tableau/DAX semantics over the local data. It does not claim that the Power BI formula engine was executed unless a runtime snapshot is explicitly supplied.

## Verdict per calculation

| Verdict | Count | Meaning |
|---|---:|---|
| CONFIRMED | 0 | both sides computed and equal; no review flag |
| MATCH_NEEDS_REVIEW | 0 | both sides computed and equal on the default context, but review is still required |
| MISMATCH | 0 | both sides computed and different |
| NOT_EVALUABLE | 21 | one side could not be computed; the reason is listed below |
| NOT_APPLICABLE | 0 | no Tableau formula to compare |

| Calculation | Verdict | Reason |
|---|---|---|
| PY Profit | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION |
| PY Quantity | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION |
| PY Sales | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION |
| CY Sales | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION |
| Order Date (Year) | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| Current Year | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| Previous Year | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| PY Sales per Customer | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| % Diff Sales | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| {SUM([CY Sales])} | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| CY Sales per Customer | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| % Diff Customers | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| {COUNTD([CY Customers])} | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| % Diff Orders | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| {COUNTD([CY Orders])} | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| % Diff Profit | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| {SUM([CY Profit])} | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| % Diff Quantity | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| % Diff Sales per Customer | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_DEPENDENCY_NOT_EVALUABLE |
| {[% Diff Quantity]} | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_DEPENDENCY_NOT_EVALUABLE |
| {[% Diff Sales per Customer]} | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_DEPENDENCY_NOT_EVALUABLE |

## Review required

- **PY Profit**: UNSUPPORTED_SOURCE_EXPRESSION
- **PY Quantity**: UNSUPPORTED_SOURCE_EXPRESSION
- **PY Sales**: UNSUPPORTED_SOURCE_EXPRESSION
- **CY Sales**: UNSUPPORTED_SOURCE_EXPRESSION
- **Order Date (Year)**: UNSUPPORTED_SOURCE_EXPRESSION
- **Current Year**: UNSUPPORTED_SOURCE_EXPRESSION
- **Previous Year**: UNSUPPORTED_SOURCE_EXPRESSION
- **PY Sales per Customer**: UNSUPPORTED_SOURCE_EXPRESSION
- **% Diff Sales**: UNSUPPORTED_SOURCE_EXPRESSION
- **{SUM([CY Sales])}**: UNSUPPORTED_SOURCE_EXPRESSION
- **CY Sales per Customer**: UNSUPPORTED_SOURCE_EXPRESSION
- **% Diff Customers**: UNSUPPORTED_SOURCE_EXPRESSION
- **{COUNTD([CY Customers])}**: UNSUPPORTED_SOURCE_EXPRESSION
- **% Diff Orders**: UNSUPPORTED_SOURCE_EXPRESSION
- **{COUNTD([CY Orders])}**: UNSUPPORTED_SOURCE_EXPRESSION
- **% Diff Profit**: UNSUPPORTED_SOURCE_EXPRESSION
- **{SUM([CY Profit])}**: UNSUPPORTED_SOURCE_EXPRESSION
- **% Diff Quantity**: UNSUPPORTED_SOURCE_EXPRESSION
- **% Diff Sales per Customer**: UNSUPPORTED_SOURCE_EXPRESSION
- **{[% Diff Quantity]}**: UNSUPPORTED_SOURCE_EXPRESSION
- **{[% Diff Sales per Customer]}**: UNSUPPORTED_SOURCE_EXPRESSION
