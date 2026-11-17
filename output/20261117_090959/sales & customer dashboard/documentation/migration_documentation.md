# Tableau to Power BI Migration Documentation

**Workbook:** sales dashboard

**Migration readiness:** `READY_WITH_REVIEW`

## Executive Summary

The sales dashboard migration is READY_WITH_REVIEW. A PBIP artifact was generated and validation passed with review, but worksheet coverage, semantic translations, relationships, and security require Power BI developer review.

## Migration Scope

The source scope includes 4 planned tables, 24 fields, 3 relationships requiring review, 1 planned parameter, 44 calculations, 12 worksheets, and 2 dashboards. The migration plan marks 21 calculations as generated and 23 as review-required; worksheet statuses include 2 planned and 10 review-required.

| Migration object | Count |
|---|---:|
| Source/target tables | 4 |
| Mapped fields | 24 |
| Relationships | 3 |
| Parameters | 1 |
| Tableau calculations | 44 |
| Tableau worksheets | 12 |
| Tableau dashboards | 2 |

## How to Interpret This Migration

This report describes the current workbook and run only. Inventory counts describe source objects;
generated counts describe files or objects emitted by the accelerator; and verification
counts describe evidence of correctness. These three types of metrics are not interchangeable.
A generated worksheet visual is a native report artifact, not proof of visual or numeric parity.
Review-only previews are diagnostic aids and must never be counted as successful conversions.
A missing or unassessed check means evidence is unavailable, not that the check passed.

### Processing and Evidence Flow

1. Tableau discovery extracts workbook inventory, dependencies, relationships and interactions.
2. Planning and AI translation propose the model, DAX calculations and visual mappings.
3. Deterministic review enforces calculation semantics, field bindings and artifact safety.
4. Generation writes the Power BI project, with unsupported objects withheld or review-gated.
5. Static validation checks the produced files; numerical and Desktop runtime parity are separate gates.
6. Documentation summarizes measured results, unresolved risks and developer decisions.

## Generated Power BI Artifact

A PBIP artifact is present with 4 pages, 48 visuals, 7 semantic tables, 27 measures, and 3 relationships. Of the 12 source worksheet visuals, 0 were generated, 3 are previews, and 9 were suppressed. Artifact presence and structural validity do not establish functional worksheet migration.

| Artifact item | Result |
|---|---:|
| PBIP generated | Yes |
| Report pages | 4 |
| Generated visuals | 48 |
| Generated worksheet visuals (not parity verified) | 0 |
| Review-only worksheet previews (not migrated) | 3 |
| Suppressed source worksheets | 9 |
| Semantic-model tables | 7 |
| Measures | 27 |
| Relationships | 3 |

### Worksheet Coverage Interpretation

A *generated* worksheet is one with a normal native Power BI visual backed by the emitted report.
A *preview* is a review-only visual and is excluded from generated worksheet coverage.
A *suppressed* worksheet has no ordinary native representation in the generated report.
Where the source worksheet count is known, the generation coverage is the number of
generated source worksheets divided by that source count; it is not a parity score.
Missing fields, calculations, filters, sort context or unsupported marks can reduce fidelity
even when a visual exists. Verify actual PBIR definitions and semantic bindings.

## Calculation Migration

DAX translation statuses:

- **GENERATED:** 21
- **REVIEW_REQUIRED:** 23

## Visual Migration

- **PLANNED:** 2
- **REVIEW_REQUIRED:** 10

Review-required visuals may be present in the generated PBIP as best-effort implementations. Their business semantics remain subject to developer validation.

### Visual Fidelity and Interactions

Compare axis roles, aggregation grain, sorting, top-N logic, parameter controls, legends,
formatting, drill behavior, dashboard actions and filter context with the source design.
For table calculations, verify Tableau partitioning and addressing across selections.
For FIXED/INCLUDE/EXCLUDE expressions, verify filter precedence and relationship effects.
A visual that renders but drops a critical binding should remain review-required.

## Validation

Validation status is PASS_WITH_REVIEW, with 0 errors, 3 warnings, and 0 deployment blockers. Warnings identify 9 suppressed worksheet visuals, 10 worksheet visuals requiring semantic review, and required security review.

| Validation metric | Result |
|---|---:|
| Status | PASS_WITH_REVIEW |
| Errors | 0 |
| Warnings | 3 |
| Artifact-validator blocker signals | 0 |

The deterministic validator checks the generated PBIP source structure, references, coverage, semantic-model objects, and review outputs. Power BI Desktop runtime behavior remains a separate validation/sign-off gate.

## Security

Security status is NOT_ASSESSED, with 0 evidence items and no high-confidence evidence. RLS was not generated. A Power BI developer must review security before deployment.

- Security status: **NOT_ASSESSED**
- Security evidence count: **0**
- RLS generated automatically: **No**

Absence of detected security evidence must not be interpreted as proof that the source Tableau solution has no security requirements.

## Optimization

Optimization is COMPLETED_WITH_RECOMMENDATIONS. There are 9 recommendations: 4 high priority, 4 medium priority, and 1 low priority. None are deployment blockers.

| Priority | Count |
|---|---:|
| High | 4 |
| Medium | 4 |
| Low | 1 |
| Optimization blocker signals | 0 |

Optimization recommendations do not automatically alter business logic.

## Evidence and Machine-Readable Reports

- `documentation/documentation_manifest.json` records the documented facts, review items,
  provenance of narrative generation and gate decisions. Its fact fields are authoritative
  over prose if a summary disagrees.
- `review/migration_review.json` holds the AI-assisted risk assessment. AI confidence is not
  an accuracy or numerical-parity certificate; review recommendations remain advisory.
- `optimization/optimization_report.json` holds prioritized model, DAX and report recommendations.
  Recommendations are not automatically applied; only explicitly identified blocker signals
  should participate in the deployment decision.
- `validation/artifact_validation.json` records structural checks, severity and specific errors.
  Static success does not establish that Power BI Desktop can refresh or render every visual.
- `documentation/numerical_parity_report.md`, when present, separates static evidence from
  real Power BI execution. A calculation marked not evaluable has not been proven equivalent.
- `documentation/summary.md` and `documentation/workbook_summary.xlsx`, when generated,
  provide decision-oriented and worksheet-level views of the same migration outcome.

## Developer Review

Power BI developer validation is required for the 23 review-required calculations, 3 relationships, 10 review-required worksheet visuals, and security. Review the 3 worksheet previews as appropriate; the 9 suppressed worksheet visuals are not generated functioning data visuals. The review reports 9 review items with 0.98 confidence.

See `powerbi_developer_review.md` for the detailed review checklist.

## Deployment

Readiness is READY_WITH_REVIEW, not production-ready. Validation reports 0 deployment blockers, but security review and unresolved semantic and visual review items remain. Confirm these items in Power BI before deployment.

Current readiness: **READY_WITH_REVIEW**

A `.pbix` may be produced from the generated PBIP using Power BI Desktop after the required developer review and validation activities are complete.
