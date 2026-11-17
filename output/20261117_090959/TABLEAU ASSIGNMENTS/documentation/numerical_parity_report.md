# Numerical Parity Validation

- Status: **PASS_WITH_REVIEW**
- Validation mode: `STATIC_EMULATION_PLUS_OPTIONAL_POWER_BI_RUNTIME_SNAPSHOT`
- Data tables checked: 5
- Data table mismatches: 0
- Calculations statically checked: 11
- Calculation static matches: 1
- Calculation mismatches: 0
- Review-required calculation checks: 9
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
| NOT_EVALUABLE | 9 | one side could not be computed; the reason is listed below |
| NOT_APPLICABLE | 1 | no Tableau formula to compare |

| Calculation | Verdict | Reason |
|---|---|---|
| Profit Margin | CONFIRMED | BOTH_SIDES_COMPUTED_AND_EQUAL |
| Metric Title | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| selected metric value | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| Calculation4 | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| Dummy | NOT_APPLICABLE | CONSTANT_FORMULA_NO_DATA_REFERENCE |
| Select Metric CF | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| View By | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| Calculation5 | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| Product metric tools | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| Order as per customer (bin) | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_DEPENDENCY_NOT_EVALUABLE |
| % growth | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_DEPENDENCY_NOT_EVALUABLE |

## Review required

- **Metric Title**: UNSUPPORTED_SOURCE_EXPRESSION
- **selected metric value**: UNSUPPORTED_SOURCE_EXPRESSION
- **Calculation4**: UNSUPPORTED_SOURCE_EXPRESSION
- **Select Metric CF**: UNSUPPORTED_SOURCE_EXPRESSION
- **View By**: UNSUPPORTED_SOURCE_EXPRESSION
- **Calculation5**: UNSUPPORTED_SOURCE_EXPRESSION
- **Product metric tools**: UNSUPPORTED_SOURCE_EXPRESSION
- **Order as per customer (bin)**: UNSUPPORTED_SOURCE_EXPRESSION
- **% growth**: UNSUPPORTED_SOURCE_EXPRESSION
