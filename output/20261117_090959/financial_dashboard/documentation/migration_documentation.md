# Tableau to Power BI Migration Documentation

**Workbook:** Portfolio

**Migration readiness:** `READY_WITH_REVIEW`

## Executive Summary

The Portfolio migration has a PBIP artifact and is READY_WITH_REVIEW. Validation passed with review items, but worksheet coverage, semantic translations, security, and deployment suitability require Power BI developer review.

## Migration Scope

The source scope includes 5 planned tables, 37 fields, 2 planned parameters, no relationships, 13 worksheets, and 1 dashboard. The migration plan contains 37 calculations: 30 generated and 7 requiring review.

| Migration object | Count |
|---|---:|
| Source/target tables | 5 |
| Mapped fields | 37 |
| Relationships | 0 |
| Parameters | 2 |
| Tableau calculations | 37 |
| Tableau worksheets | 13 |
| Tableau dashboards | 1 |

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

A PBIP artifact is present with 4 pages, 32 visuals, 8 semantic tables, 24 measures, and no relationships. Of the source worksheets, 4 were generated, 2 have previews, and 7 were suppressed. These artifact counts do not establish functional or semantic equivalence.

| Artifact item | Result |
|---|---:|
| PBIP generated | Yes |
| Report pages | 4 |
| Generated visuals | 32 |
| Generated worksheet visuals (not parity verified) | 4 |
| Review-only worksheet previews (not migrated) | 2 |
| Suppressed source worksheets | 7 |
| Semantic-model tables | 8 |
| Measures | 24 |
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

- **GENERATED:** 30
- **REVIEW_REQUIRED:** 7

## Visual Migration

- **PLANNED:** 3
- **REVIEW_REQUIRED:** 10

Review-required visuals may be present in the generated PBIP as best-effort implementations. Their business semantics remain subject to developer validation.

### Visual Fidelity and Interactions

Compare axis roles, aggregation grain, sorting, top-N logic, parameter controls, legends,
formatting, drill behavior, dashboard actions and filter context with the source design.
For table calculations, verify Tableau partitioning and addressing across selections.
For FIXED/INCLUDE/EXCLUDE expressions, verify filter precedence and relationship effects.
A visual that renders but drops a critical binding should remain review-required.

## Validation

Validation status is PASS_WITH_REVIEW, with 0 errors, 3 warnings, and 0 deployment blockers. Warnings cover suppressed worksheet visuals, worksheet visuals requiring semantic review, and security review. Structural validity does not establish functional dashboard migration.

| Validation metric | Result |
|---|---:|
| Status | PASS_WITH_REVIEW |
| Errors | 0 |
| Warnings | 3 |
| Artifact-validator blocker signals | 0 |

The deterministic validator checks the generated PBIP source structure, references, coverage, semantic-model objects, and review outputs. Power BI Desktop runtime behavior remains a separate validation/sign-off gate.

## Security

Security is NOT_ASSESSED, with 0 evidence items and no generated RLS. A Power BI developer must review security before deployment.

- Security status: **NOT_ASSESSED**
- Security evidence count: **0**
- RLS generated automatically: **No**

Absence of detected security evidence must not be interpreted as proof that the source Tableau solution has no security requirements.

## Optimization

Optimization is COMPLETED_WITH_RECOMMENDATIONS: 7 recommendations, including 3 high-priority and 4 medium-priority items. No optimization deployment blockers were reported.

| Priority | Count |
|---|---:|
| High | 3 |
| Medium | 4 |
| Low | 0 |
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

Developer review is required for 7 calculation translations and 10 worksheet visuals. Runtime review reports 1 deferred DAX item and 2 removed visual bindings; validate the affected semantics and bindings in Power BI. Best-effort review items require Power BI developer validation.

See `powerbi_developer_review.md` for the detailed review checklist.

## Deployment

No deployment blockers were reported, but the readiness status is READY_WITH_REVIEW, not production-ready. Complete the required visual, calculation, and security reviews before deployment.

Current readiness: **READY_WITH_REVIEW**

A `.pbix` may be produced from the generated PBIP using Power BI Desktop after the required developer review and validation activities are complete.
