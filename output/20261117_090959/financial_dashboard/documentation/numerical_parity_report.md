# Numerical Parity Validation

- Status: **PASS_WITH_REVIEW**
- Validation mode: `STATIC_EMULATION_PLUS_OPTIONAL_POWER_BI_RUNTIME_SNAPSHOT`
- Data tables checked: 5
- Data table mismatches: 0
- Calculations statically checked: 31
- Calculation static matches: 1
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
| CONFIRMED | 1 | both sides computed and equal; no review flag |
| MATCH_NEEDS_REVIEW | 0 | both sides computed and equal on the default context, but review is still required |
| MISMATCH | 0 | both sides computed and different |
| NOT_EVALUABLE | 21 | one side could not be computed; the reason is listed below |
| NOT_APPLICABLE | 9 | no Tableau formula to compare |

| Calculation | Verdict | Reason |
|---|---|---|
| Day | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| Path (bin) | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| [X Axis - Rank] | NOT_APPLICABLE | CONSTANT_FORMULA_NO_DATA_REFERENCE |
| X Axis - Text | NOT_APPLICABLE | CONSTANT_FORMULA_NO_DATA_REFERENCE |
| X Axis - Bar | NOT_APPLICABLE | CONSTANT_FORMULA_NO_DATA_REFERENCE |
| Min(0.0) | NOT_APPLICABLE | CONSTANT_FORMULA_NO_DATA_REFERENCE |
| Current Year Profit | NOT_EVALUABLE | POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| Current Year trx | NOT_EVALUABLE | POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| Previous Year trx | NOT_EVALUABLE | POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| Total Volume | CONFIRMED | BOTH_SIDES_COMPUTED_AND_EQUAL |
| X | NOT_APPLICABLE | CONSTANT_FORMULA_NO_DATA_REFERENCE |
| Y | NOT_APPLICABLE | CONSTANT_FORMULA_NO_DATA_REFERENCE |
| Current Year Profit Volume | NOT_EVALUABLE | POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| Current Year Profit Avg | NOT_EVALUABLE | POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| Current Year Avg | NOT_EVALUABLE | POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| Current Year Volume | NOT_EVALUABLE | POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| Previous Year Avg | NOT_EVALUABLE | POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| Previous Year Volume | NOT_EVALUABLE | POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| Tx Year (copy) | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| Min(-1.0) | NOT_APPLICABLE | CONSTANT_FORMULA_NO_DATA_REFERENCE |
| Risk | int | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| Risk | TF | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| TRUE | NOT_APPLICABLE | CONSTANT_FORMULA_NO_DATA_REFERENCE |
| FALSE | NOT_APPLICABLE | CONSTANT_FORMULA_NO_DATA_REFERENCE |
| Rows | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_DEPENDENCY_NOT_EVALUABLE |
| Differences trx | NOT_EVALUABLE | POWERBI:DAX_DEPENDENCY_NOT_EVALUABLE |
| Percentage Difference In trx | NOT_EVALUABLE | POWERBI:DAX_DEPENDENCY_NOT_EVALUABLE |
| Percentage Difference In Avg | NOT_EVALUABLE | POWERBI:DAX_DEPENDENCY_NOT_EVALUABLE |
| Percentage Difference In Volume | NOT_EVALUABLE | POWERBI:DAX_DEPENDENCY_NOT_EVALUABLE |
| [Tx Year (copy) (date)] | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| Color difference in trx | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_DEPENDENCY_NOT_EVALUABLE |

## Review required

- **Day**: UNSUPPORTED_SOURCE_EXPRESSION
- **Path (bin)**: UNSUPPORTED_SOURCE_EXPRESSION
- **Current Year Profit**: DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE
- **Current Year trx**: DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE
- **Previous Year trx**: DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE
- **Current Year Profit Volume**: DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE
- **Current Year Profit Avg**: DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE
- **Current Year Avg**: DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE
- **Current Year Volume**: DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE
- **Previous Year Avg**: DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE
- **Previous Year Volume**: DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE
- **Tx Year (copy)**: UNSUPPORTED_SOURCE_EXPRESSION
- **Risk | int**: UNSUPPORTED_SOURCE_EXPRESSION
- **Risk | TF**: UNSUPPORTED_SOURCE_EXPRESSION
- **Rows**: UNSUPPORTED_SOURCE_EXPRESSION
- **Differences trx**: DAX_DEPENDENCY_NOT_EVALUABLE
- **Percentage Difference In trx**: DAX_DEPENDENCY_NOT_EVALUABLE
- **Percentage Difference In Avg**: DAX_DEPENDENCY_NOT_EVALUABLE
- **Percentage Difference In Volume**: DAX_DEPENDENCY_NOT_EVALUABLE
- **[Tx Year (copy) (date)]**: UNSUPPORTED_SOURCE_EXPRESSION
- **Color difference in trx**: UNSUPPORTED_SOURCE_EXPRESSION
