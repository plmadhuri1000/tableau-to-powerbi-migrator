# Numerical Parity Validation

- Status: **PASS_WITH_REVIEW**
- Validation mode: `STATIC_EMULATION_PLUS_OPTIONAL_POWER_BI_RUNTIME_SNAPSHOT`
- Data tables checked: 3
- Data table mismatches: 0
- Calculations statically checked: 28
- Calculation static matches: 0
- Calculation mismatches: 0
- Review-required calculation checks: 28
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
| NOT_EVALUABLE | 28 | one side could not be computed; the reason is listed below |
| NOT_APPLICABLE | 0 | no Tableau formula to compare |

| Calculation | Verdict | Reason |
|---|---|---|
| Sales CY | NOT_EVALUABLE | TABLEAU:TABLEAU_LOD_FILTER_CONTEXT; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| Last 12 months | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| sales | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| profit | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| Avg discount | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| kpi calculation | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| Quantity CY | NOT_EVALUABLE | TABLEAU:TABLEAU_LOD_FILTER_CONTEXT; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| Discount CY | NOT_EVALUABLE | TABLEAU:TABLEAU_LOD_FILTER_CONTEXT; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| Quanity PY | NOT_EVALUABLE | TABLEAU:TABLEAU_LOD_FILTER_CONTEXT; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| Discount PY | NOT_EVALUABLE | TABLEAU:TABLEAU_LOD_FILTER_CONTEXT; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| Sales PY trial | NOT_EVALUABLE | TABLEAU:TABLEAU_LOD_FILTER_CONTEXT; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| Profit CY (2) | NOT_EVALUABLE | TABLEAU:TABLEAU_LOD_FILTER_CONTEXT; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| Profit PY | NOT_EVALUABLE | TABLEAU:TABLEAU_LOD_FILTER_CONTEXT; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| kpi suffix | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| kpi prefix | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| Sales CY (2) | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_DEPENDENCY_NOT_EVALUABLE |
| bottom_rank_asc | NOT_EVALUABLE | TABLEAU:TABLEAU_TABLE_CALCULATION_CONTEXT; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| top_rank_desc | NOT_EVALUABLE | TABLEAU:TABLEAU_TABLE_CALCULATION_CONTEXT; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| Avg discount CY | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_DEPENDENCY_NOT_EVALUABLE |
| dis CY | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_DEPENDENCY_NOT_EVALUABLE |
| Quantity % change | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_DEPENDENCY_NOT_EVALUABLE |
| Discount % change | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_DEPENDENCY_NOT_EVALUABLE |
| Sales % change | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_DEPENDENCY_NOT_EVALUABLE |
| profit CY | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_DEPENDENCY_NOT_EVALUABLE |
| Profit % change | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_DEPENDENCY_NOT_EVALUABLE |
| kpi combine | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_DEPENDENCY_NOT_EVALUABLE |
| top_bottom_ranks | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| % change kpi | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |

## Review required

- **Sales CY**: TABLEAU_LOD_FILTER_CONTEXT
- **Last 12 months**: UNSUPPORTED_SOURCE_EXPRESSION
- **sales**: UNSUPPORTED_SOURCE_EXPRESSION
- **profit**: UNSUPPORTED_SOURCE_EXPRESSION
- **Avg discount**: UNSUPPORTED_SOURCE_EXPRESSION
- **kpi calculation**: UNSUPPORTED_SOURCE_EXPRESSION
- **Quantity CY**: TABLEAU_LOD_FILTER_CONTEXT
- **Discount CY**: TABLEAU_LOD_FILTER_CONTEXT
- **Quanity PY**: TABLEAU_LOD_FILTER_CONTEXT
- **Discount PY**: TABLEAU_LOD_FILTER_CONTEXT
- **Sales PY trial**: TABLEAU_LOD_FILTER_CONTEXT
- **Profit CY (2)**: TABLEAU_LOD_FILTER_CONTEXT
- **Profit PY**: TABLEAU_LOD_FILTER_CONTEXT
- **kpi suffix**: UNSUPPORTED_SOURCE_EXPRESSION
- **kpi prefix**: UNSUPPORTED_SOURCE_EXPRESSION
- **Sales CY (2)**: UNSUPPORTED_SOURCE_EXPRESSION
- **bottom_rank_asc**: TABLEAU_TABLE_CALCULATION_CONTEXT
- **top_rank_desc**: TABLEAU_TABLE_CALCULATION_CONTEXT
- **Avg discount CY**: UNSUPPORTED_SOURCE_EXPRESSION
- **dis CY**: UNSUPPORTED_SOURCE_EXPRESSION
- **Quantity % change**: UNSUPPORTED_SOURCE_EXPRESSION
- **Discount % change**: UNSUPPORTED_SOURCE_EXPRESSION
- **Sales % change**: UNSUPPORTED_SOURCE_EXPRESSION
- **profit CY**: UNSUPPORTED_SOURCE_EXPRESSION
- **Profit % change**: UNSUPPORTED_SOURCE_EXPRESSION
- **kpi combine**: UNSUPPORTED_SOURCE_EXPRESSION
- **top_bottom_ranks**: UNSUPPORTED_SOURCE_EXPRESSION
- **% change kpi**: UNSUPPORTED_SOURCE_EXPRESSION
