# Numerical Parity Validation

- Status: **PASS_WITH_REVIEW**
- Validation mode: `STATIC_EMULATION_PLUS_OPTIONAL_POWER_BI_RUNTIME_SNAPSHOT`
- Data tables checked: 1
- Data table mismatches: 0
- Calculations statically checked: 5
- Calculation static matches: 0
- Calculation mismatches: 0
- Review-required calculation checks: 5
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
| NOT_EVALUABLE | 5 | one side could not be computed; the reason is listed below |
| NOT_APPLICABLE | 0 | no Tableau formula to compare |

| Calculation | Verdict | Reason |
|---|---|---|
| Age (bin) | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| Attrition Count | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| Attrition Count (2) | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |
| Attrition Rate | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_TABLE_OR_COLUMN_NOT_EVALUABLE |
| Active Employees | NOT_EVALUABLE | TABLEAU:UNSUPPORTED_SOURCE_EXPRESSION; POWERBI:DAX_ROW_CONTEXT_OR_COLUMN_REFERENCE |

## Review required

- **Age (bin)**: UNSUPPORTED_SOURCE_EXPRESSION
- **Attrition Count**: UNSUPPORTED_SOURCE_EXPRESSION
- **Attrition Count (2)**: UNSUPPORTED_SOURCE_EXPRESSION
- **Attrition Rate**: UNSUPPORTED_SOURCE_EXPRESSION
- **Active Employees**: UNSUPPORTED_SOURCE_EXPRESSION
