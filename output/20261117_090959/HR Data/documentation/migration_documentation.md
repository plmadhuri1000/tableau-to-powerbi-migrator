# Tableau to Power BI Migration Documentation

**Workbook:** HR Data

**Migration readiness:** `READY_WITH_REVIEW`

## Executive Summary

The HR Data migration is READY_WITH_REVIEW. A PBIP artifact was generated and validation passed with review, but two source worksheet visuals were suppressed, two remain review-required, and security has not been assessed. The artifact is not evidence of functional or numerical parity.

## Migration Scope

The source model plan includes 1 table with 39 fields, 1 parameter, and no relationships. The migration covers 8 worksheets and 1 dashboard; 6 worksheets are planned and 2 require review.

| Migration object | Count |
|---|---:|
| Source/target tables | 1 |
| Mapped fields | 39 |
| Relationships | 0 |
| Parameters | 1 |
| Tableau calculations | 6 |
| Tableau worksheets | 8 |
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

The PBIP artifact is present at the supplied path. It contains 2 pages, 13 visuals, 3 semantic tables, 2 measures, and no relationships. Six worksheet visuals were generated, none are marked as previews, and 2 were suppressed. These structural counts do not establish functional worksheet migration.

| Artifact item | Result |
|---|---:|
| PBIP generated | Yes |
| Report pages | 2 |
| Generated visuals | 13 |
| Generated worksheet visuals (not parity verified) | 6 |
| Review-only worksheet previews (not migrated) | 0 |
| Suppressed source worksheets | 2 |
| Semantic-model tables | 3 |
| Measures | 2 |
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

- **GENERATED:** 5
- **REVIEW_REQUIRED:** 1

## Visual Migration

- **PLANNED:** 6
- **REVIEW_REQUIRED:** 2

Review-required visuals may be present in the generated PBIP as best-effort implementations. Their business semantics remain subject to developer validation.

### Visual Fidelity and Interactions

Compare axis roles, aggregation grain, sorting, top-N logic, parameter controls, legends,
formatting, drill behavior, dashboard actions and filter context with the source design.
For table calculations, verify Tableau partitioning and addressing across selections.
For FIXED/INCLUDE/EXCLUDE expressions, verify filter precedence and relationship effects.
A visual that renders but drops a critical binding should remain review-required.

## Validation

Validation status is PASS_WITH_REVIEW, with 0 errors, 3 warnings, and 0 deployment blockers. Warnings cover suppressed worksheet visuals, visuals requiring developer review, and security review. Five of 6 DAX calculations were generated; 1 requires review.

| Validation metric | Result |
|---|---:|
| Status | PASS_WITH_REVIEW |
| Errors | 0 |
| Warnings | 3 |
| Artifact-validator blocker signals | 0 |

The deterministic validator checks the generated PBIP source structure, references, coverage, semantic-model objects, and review outputs. Power BI Desktop runtime behavior remains a separate validation/sign-off gate.

## Security

Security status is NOT_ASSESSED, based on 2 evidence items with 0 high-confidence items. RLS was not generated. A Power BI developer must review security before deployment.

- Security status: **NOT_ASSESSED**
- Security evidence count: **2**
- RLS generated automatically: **No**

Absence of detected security evidence must not be interpreted as proof that the source Tableau solution has no security requirements.

## Optimization

Optimization is COMPLETED_WITH_RECOMMENDATIONS: 5 recommendations, comprising 2 high-, 2 medium-, and 1 low-priority items. There are no optimization deployment blockers.

| Priority | Count |
|---|---:|
| High | 2 |
| Medium | 2 |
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

Developer review is required for the 2 semantically review-required worksheet visuals, the 1 DAX translation marked REVIEW_REQUIRED, and security. Runtime review reports 1 visual binding removed; validate the affected visual and its source evidence. Review items require Power BI developer validation.

See `powerbi_developer_review.md` for the detailed review checklist.

## Deployment

Readiness is READY_WITH_REVIEW, not production-ready. Validation reports no deployment blockers, but resolve the review items—especially functional coverage and security—before deployment.

Current readiness: **READY_WITH_REVIEW**

A `.pbix` may be produced from the generated PBIP using Power BI Desktop after the required developer review and validation activities are complete.
