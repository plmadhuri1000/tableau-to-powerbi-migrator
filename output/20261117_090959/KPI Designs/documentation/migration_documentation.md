# Tableau to Power BI Migration Documentation

**Workbook:** KPI Designs

**Migration readiness:** `READY_WITH_REVIEW`

## Executive Summary

The KPI Designs migration is READY_WITH_REVIEW. A PBIP artifact was generated and validation passed with review, but worksheet coverage, calculation translations, and security require Power BI developer attention before deployment.

## Migration Scope

The source model plan includes 1 planned table, 22 fields, no relationships, and 5 parameters: 4 planned and 1 requiring review. The migration covers 57 worksheets and 17 dashboards. All 57 worksheet visuals remain semantically review-required.

| Migration object | Count |
|---|---:|
| Source/target tables | 1 |
| Mapped fields | 22 |
| Relationships | 0 |
| Parameters | 5 |
| Tableau calculations | 282 |
| Tableau worksheets | 57 |
| Tableau dashboards | 17 |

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

The PBIP artifact is present at the reported output path. It contains 18 pages, 28 visuals, 6 semantic tables, 30 measures, and no relationships. Of 57 source worksheets, 5 were generated, 0 have previews, and 52 were suppressed; structural validity does not establish functional dashboard migration.

| Artifact item | Result |
|---|---:|
| PBIP generated | Yes |
| Report pages | 18 |
| Generated visuals | 28 |
| Generated worksheet visuals (not parity verified) | 5 |
| Review-only worksheet previews (not migrated) | 0 |
| Suppressed source worksheets | 52 |
| Semantic-model tables | 6 |
| Measures | 30 |
| Relationships | 0 |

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

- **GENERATED:** 105
- **REVIEW_REQUIRED:** 175
- **UNSUPPORTED:** 2

## Visual Migration

- **REVIEW_REQUIRED:** 57

Review-required visuals may be present in the generated PBIP as best-effort implementations. Their business semantics remain subject to developer validation.

### Visual Fidelity and Interactions

Compare axis roles, aggregation grain, sorting, top-N logic, parameter controls, legends,
formatting, drill behavior, dashboard actions and filter context with the source design.
For table calculations, verify Tableau partitioning and addressing across selections.
For FIXED/INCLUDE/EXCLUDE expressions, verify filter precedence and relationship effects.
A visual that renders but drops a critical binding should remain review-required.

## Validation

Validation status is PASS_WITH_REVIEW, with 0 errors, 3 warnings, and 0 deployment blockers. Warnings cover 52 suppressed worksheet visuals, review required for all 57 worksheet visuals, and required security review.

| Validation metric | Result |
|---|---:|
| Status | PASS_WITH_REVIEW |
| Errors | 0 |
| Warnings | 3 |
| Artifact-validator blocker signals | 0 |

The deterministic validator checks the generated PBIP source structure, references, coverage, semantic-model objects, and review outputs. Power BI Desktop runtime behavior remains a separate validation/sign-off gate.

## Security

Security status is NOT_ASSESSED, with 0 evidence items and no generated RLS. Power BI developer security review is required before deployment; security is not established as complete.

- Security status: **NOT_ASSESSED**
- Security evidence count: **0**
- RLS generated automatically: **No**

Absence of detected security evidence must not be interpreted as proof that the source Tableau solution has no security requirements.

## Optimization

Optimization is COMPLETED_WITH_RECOMMENDATIONS: 8 recommendations total, comprising 3 high-, 3 medium-, and 2 low-priority recommendations. There are 0 optimization deployment blockers.

| Priority | Count |
|---|---:|
| High | 3 |
| Medium | 3 |
| Low | 2 |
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

Developer review is required for 175 of 282 calculations marked REVIEW_REQUIRED, 2 marked UNSUPPORTED, and all 57 worksheet visuals. Although 105 calculations are marked GENERATED, this does not establish numerical parity or runtime success. Runtime review records 90 deferred DAX items and 237 removed visual bindings. The final review records 8 review items; best-effort review items require Power BI developer validation.

See `powerbi_developer_review.md` for the detailed review checklist.

## Deployment

No deployment blockers were reported, but readiness remains READY_WITH_REVIEW. The artifact should not be treated as production-ready until required calculation, visual, and security reviews are completed.

Current readiness: **READY_WITH_REVIEW**

A `.pbix` may be produced from the generated PBIP using Power BI Desktop after the required developer review and validation activities are complete.
