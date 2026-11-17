# Validation framework, evidence and limitations

## 1. Fundamental distinction

The accelerator can produce an artifact that is syntactically valid while being **semantically incomplete**. Every quality claim should identify the **subject**, **check performed**, **evidence**, **context**, and **remaining uncertainty**. Neither hundreds of passing unit tests nor a successful 20-stage run proves Tableau/Power BI equivalence.

## 2. The six validation layers

| Layer | Evidence | Examples of defects caught | What remains unproved |
|---|---|---|---|
| A — Source discovery | Workbook XML and discovery/canonical files | Missing sheet/field, invalid relationship metadata, unsafe ZIP input | Source system/runtime behavior |
| B — Translation plan | AI plans and deterministic review resolution | Missing DAX, unresolved LOD or table-calc semantics, unsupported mark mapping | Correct PBIR emission and rendered values |
| C — Artifact structural validity | PBIP/PBIR/TMDL files and `artifact_validation.json` | Bad references, malformed structure, missing required objects | Desktop rendering, semantic parity |
| D — Visual emission and binding | Worksheet provenance, report definitions, emission/sanitizer audit | Planned-but-not-emitted visuals, missing axes/values, dropped dependencies | All interactivity and numeric correctness |
| E — Numeric/semantic parity | `numerical_parity.json`, independent reference values, filter/grain records | Some mismatched calculations and aggregates | Untested contexts, row-level security, actions |
| F — Desktop user acceptance | Actual Power BI Desktop run, refreshed data, captured checks | Invalid DAX at runtime, empty charts, layout and filter issues | Unsupported/untested scenarios outside acceptance scope |

These checks are cumulative rather than interchangeable. A failure or missing evidence at one layer cannot be replaced by a passing score at another.

## 3. Status vocabulary

- `GENERATED`: an object was written; **not** automatically semantically valid.
- `REVIEW_REQUIRED`: emitted or proposed behavior needs verification.
- `UNSUPPORTED`: no safe implementation is available based on current evidence.
- `NOT_ASSESSED`: relevant evidence is absent; do not render as a pass.
- `BLOCKED`: unresolved blocking finding exists.
- `REVIEW_PENDING`: must-review issues remain with no current blockers.
- `CLEAR_FOR_RUNTIME_VALIDATION`: static/review gate permits runtime checking, **not** production approval.

If status fields differ across artifacts, prefer the most specific current-run evidence and surface the inconsistency as a defect; do not silently average statuses.

## 4. Coverage metrics — numerator, denominator and exclusions

**Worksheet coverage** is computed from distinct source Tableau worksheets, not the count of Power BI visual containers. When an eligible Tableau worksheet is used twice on dashboards, that reuse does not increase its denominator or numerator. Technical/decorative visuals and review previews cannot inflate native coverage.

```text
eligible source worksheet count = source worksheet IDs selected by the published eligibility rule
native emitted worksheet count = distinct eligible source IDs with actual native PBIR visual evidence
native emitted coverage (%) = 100 * native emitted / eligible source worksheet count
```

When the denominator is zero, display **N/A**, not 100%. When a worksheet was planned but not emitted, explicitly classify it as a **cross-stage loss**. Count dropped required field bindings separately. Never count a diagnostic preview as a native migrated worksheet.

**Calculation coverage** should distinguish: source calculations detected; proposed DAX; emitted DAX; semantically trusted DAX; independently verified DAX; review/deferred/unsupported DAX. Percentages should name their denominator; generated/accepted is not equivalent to verified.

**Dashboard coverage** should reflect source dashboards, emitted Power BI pages, and whether required worksheet content/interactions survived. A generated page does not prove a complete migrated dashboard.

## 5. Calculation correctness and evaluation context

Tableau and DAX have different evaluation rules. For each important measure inspect:

1. Row-level expression versus aggregate expression (`SUM`, `AVG`, `COUNT`, `COUNTD`).
2. Tableau `FIXED`, `INCLUDE`, and `EXCLUDE` LOD evaluation order versus DAX `CALCULATE`/filter removal.
3. `WINDOW_*`, `RUNNING_SUM`, `INDEX`, `LOOKUP`, `TOTAL`: addressing, partitioning, sort order and marks in view.
4. Context-sensitive filters, relative dates, custom week starts, nulls/blank values and zero-rows.
5. Parameters, disconnected selector tables, selected values, and default behavior.
6. Relationships, cardinality and propagation direction, particularly many-to-many.

**Worked generic example:** Suppose Tableau displays `COUNTD([Entity ID])` by calendar month. A DAX `DISTINCTCOUNT` measure may agree at a grand total but disagree by month if the date relationship or blank handling differs. Compare monthly groups using the **same date field and filtered source snapshot**, not just one total.

## 6. Visual fidelity checklist

For each eligible Tableau worksheet and each mapped report visual, inspect mark type, category/values, series/legend, aggregation, date grain, sort order, Top N, filters, tooltips, labels, colors, parameters, interactions, geography and placement. Record missing functionality even if a PBIR visual exists. For layered or custom marks, a review-only approximation is not equivalent to the original source visual.

Separate these outcomes:

- **Not planned**: source structure not safely translated.
- **Planned but rejected**: resolver found insufficient support or dependency.
- **Planned but not emitted**: artifact-generation/handoff failure.
- **Emitted with lost binding**: structurally valid but visibly/semantically incomplete.
- **Emitted and inspected**: existence/structure accepted; still requires data and behavior checks.

## 7. Parity evidence requirements

A credible numerical parity result includes (a) original source snapshot, (b) source value and how it was obtained, (c) Power BI result and model refresh state, (d) measure/field identities, (e) filter/parameter/context grain, (f) numeric tolerance, (g) result and date. Static parity based on source extracts is **not** a DAX engine execution. If no independent Tableau number or runtime Power BI number is available, report **not runtime verified**.

An equality result for `SUM([Amount])` at overall total does not establish parity for `FIXED` group totals, a `WINDOW_AVG` over a sorted partition, or an interactive parameter-driven chart.

## 8. Test strategy

- **Focused tests** (`python scripts/run_tests.py`): fast checks of migration-critical paths (source parsing, DAX and visuals, binding contracts, PBIR emission, validators, reporting gates).
- **Full regression** (`python scripts/run_tests.py --full`): broader cases; run after semantic logic changes or before release.
- **Offline workbook regeneration**: replay representative actual workbook evidence and compare emitted native coverage, binding validity, and review reasons against a baseline. Replaying saved AI plans does not prove fresh provider behavior.
- **End-to-end live migration**: run real `.twb`/`.twbx` input through the chosen provider and pipeline. Captures rate-limit/integration behavior.
- **Power BI Desktop review**: confirms actual model/visual loading and selected functional parity.

Counts of passing tests are not a product KPI. Any claim of “coverage improved” must cite real current-run numerator/denominator and the scope of regeneration.

## 9. Release acceptance gate

A deliverable can be considered **ready for an agreed deployment scope** only after:

- Source inventory and eligibility denominator are reconciled.
- No unresolved structural/artifact blocker affects that scope.
- All emitted native visuals have valid required model and report bindings.
- Required calculations, relationships, filters and parameter scenarios are checked against agreed evidence.
- The PBIP opens, data refresh succeeds, and representative report pages render in Desktop.
- Material parity discrepancies are either corrected or explicitly accepted through organizational review.
- Unconverted/review-only worksheets, unsupported features and runtime limitations are prominently disclosed.
- Review approvals and remaining tasks have owners; confidential output handling is approved.

Passing static checks alone may permit **runtime validation**, never automatic deployment approval.

## 10. Known limitations and risk areas

Source workbooks cannot reveal all Tableau Server permissions or live-service behavior. External connections and extracts may be unavailable. Custom Tableau extensions, rich dashboard actions, text/color encoding, complex table calculations, LOD and filter-order semantics, custom time calendars, layered marks, geographic roles, and exact canvas layout can require manual work. Gemini/Copilot responses are nondeterministic unless constrained/cached, and deterministic translators also have supported-expression boundaries. The accelerator does not execute a Tableau Server or Power BI Desktop renderer during its normal Python pipeline.

## 11. Evidence log template

For a review record, capture:

```text
Run ID / workbook identifier:
Source worksheet or calculation ID:
Expected Tableau behavior + exact filter/parameter state:
Generated Power BI object / binding:
Evidence files and source snapshot:
Static check outcome:
Desktop runtime outcome:
Numeric comparison (units, tolerance):
Review tier / issue ID / reviewer / evidence date:
Decision, limitation, follow-up owner:
```

Avoid embedding client names, environment secrets, previous test runs, and project-development history in generic documentation. Put **actual** results only in the current run's generated reports.


---

## 8. Validation scenarios and expected evidence

### 8.1 Source and identity verification

Verify that source worksheet count comes from discovery rather than the number of produced pages or visuals. Track Tableau fields using stable source identity; check table ownership and aliases so repeated field captions do not cause cross-table binding. Confirm that a `.twbx` contains usable data before claiming numeric parity.

### 8.2 Semantic DAX verification

For each important measure, write down source formula, target formula, grouping keys, relevant filters, expected null/blank behavior, and the available comparison data. Compare results at more than one dimensional slice where possible. Test distinctions among `SUM`, `COUNT`, `COUNTD`, `AVG` and row-level calculations. Treat LOD and table-calculation migrations as high-risk unless partitioning, order and filter behavior are explicit.

### 8.3 Native visual emission verification

For each source worksheet, inspect the chain **discovered → candidate → accepted → emitted → field-bound → Desktop-rendered**. Record a reason at every stopped transition. Count a worksheet toward structural native coverage only when a native PBIR visual associated with that worksheet exists and has required valid bindings. A generated preview, placeholder or review-only tile is not a native translation.

### 8.4 Interaction and layout verification

Static files alone cannot prove slicer behavior, parameter interaction, sorting, drill-down, cross-filtering, tooltip behavior, layout fidelity or refresh reliability. Validate them in Power BI Desktop under representative inputs. Note deviations explicitly; a visually similar chart can still compute the wrong aggregation.

### 8.5 Failure classification

| Failure class | Example | Correct handling |
|---|---|---|
| Input failure | Corrupt archive, absent workbook definition | Fail discovery with actionable reason |
| Metadata gap | Unresolved field or data source | Stop unsafe translation and record missing identity |
| Unsupported semantics | Table calc without addressing order | Defer and request review; do not invent an answer |
| Binding failure | Proposed visual refers to missing measure | Reject emission or revise when provably safe |
| Artifact invalid | Broken PBIR/TMDL reference | Validator error and deployment blocker |
| Numeric mismatch | Different total at same filter/grain | Preserve both values and context; investigate |
| Runtime-only defect | Desktop errors or blank charts | Record Desktop evidence and block production approval |
| Evidence missing | No Tableau reference to compare | `NOT_ASSESSED`, not `PASS` |

## 9. Coverage measurement contract

Report at least four distinct counts when visual outcomes matter: discovered source worksheets, visual-plan candidates, accepted/translatable worksheets, and distinct source worksheets with emitted native visual definitions. Supplement with preview-only and not-emitted counts. The numerator and denominator must be calculated for the same workbook and same run.

`native worksheet coverage (%) = 100 × number of distinct source worksheets with qualifying native visuals / number of discovered source worksheets`

If no worksheets are discovered, report coverage as not applicable and investigate the source; do not report 100%. A native PBIR definition and validated binding is still **static coverage** until Power BI Desktop has opened it. Report runtime-verified coverage separately if Desktop evidence exists.

## 10. Regression comparisons and release acceptance

A regression comparison should align the same source workbook identity or verified input hash before contrasting two output runs. Look for visual loss, new missing fields, relationships omitted, added gate blockers, numerical mismatch, report-open failures and data loss. A new successful test does not offset a lost native chart. Capture validator findings with issue IDs and review decisions; do not erase unresolved items because an acceptable headline percentage was reached.

Recommended evidence per qualifying visual: source worksheet identity, chart type, emitted PBIR location, resolved fields/measures, the outcome of static binding checks, any sanitizer action and runtime screenshots if performed. This allows reviewers to separate output generation from output fidelity.

## 11. Sign-off boundaries

A developer may approve an explicitly documented approximation after reviewing its data grain, formula and end-user effect. They should not approve a missing source reference, a structurally invalid project or an unexplained numeric mismatch as though it passed. Security and RLS claims require independent evidence. Clear deployment readiness only when the configured quality gate and relevant human acceptance checks are satisfied, and retain open nonblocking limitations in the handoff.

## CSV evidence and attribution validation

The generated `migration_complete_summary.csv` reports accepted AI-authored formulas, accepted formulas whose original AI DAX was later promoted by deterministic review, confirmed Python-authored formulas, and formulas with unknown authorship as disjoint counts. A Python promotion is a **validation decision**, not evidence of Python authorship. Visual generation authorship is shown as unknown unless explicitly recorded at emission. `migration_object_details.csv` retains calculation/worksheet statuses so workbook totals can be traced to objects. Blank denominators yield a blank coverage percentage; missing pipeline artifacts are shown in `source_evidence_status` rather than silently considered complete. For release decisions, verify output provenance, check numerical parity against source data, and perform runtime verification independently.
