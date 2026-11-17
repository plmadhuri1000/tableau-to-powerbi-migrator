# Translation Summary dashboard — user and interpretation guide

## 1. What the dashboard is

`app/results_app.py` is a **Streamlit interface** over local migration files. It stages `.twb` / `.twbx` input, starts the existing Python pipeline, displays process progress, and reads workbook/run results. It is not a separate translation engine: calculation, visual and report semantics are determined in `src/`. Its figures must be derived from the selected run, not from fixed workbook examples or assumed benchmark numbers.

The light visual theme is configured in `.streamlit/config.toml`. The dashboard is named **Translation Summary**; this is a neutral operational report, not a presentation for a specific audience.

## 2. Start and access

From the project root, after installing `requirements.txt` plus `streamlit pandas openpyxl` and setting the AI provider credentials:

```powershell
python -m streamlit run app/results_app.py
```

Open the local URL printed by Streamlit. It runs locally with the user's file permissions. Do not expose it on a public network without additional authentication, upload-size limits, and data-security controls.

## 3. Input staging and running

1. Use **Add Tableau workbooks** in the sidebar, or copy files to `input/` directly. Verify staged names and count; one migration processes **all files presently staged**.
2. When an uploaded name already exists with different contents, explicitly confirm replacement; otherwise the existing staged file remains.
3. Remove unwanted workbooks through **Manage staged workbooks** before starting; this does not delete earlier results.
4. Select **Start migration**. The dashboard starts a local child process. A browser refresh does not mean the process stopped; use the displayed process status and log.
5. While running, review workbook number, current stage within the 20-stage pipeline, latest activity, and live log. The progress bar measures **stage execution**, not semantic conversion quality or remaining runtime work.
6. When complete, choose the timestamped run and workbook. Examine the summary, coverage, open actions, validation, and downloads.

## Migration controls: Start, End, Resume

The Streamlit sidebar provides these controls based on the actual child-process state:

| Control | When available | Behavior |
|---|---|---|
| **Start migration** | No migration is running and Tableau files are staged | Starts a fresh timestamped run over every staged workbook. Does not continue a previous run. |
| **End Migration** | A controllable run is active | Requests **cooperative shutdown after the current workbook finishes**. It does not kill or interrupt an in-flight AI request or stage. The UI displays a pending-stop message until the subprocess exits. |
| **Resume Migration** | The most recent tracked run ended, failed or was interrupted and has a readable manifest | Checks that the original staged workbook names and SHA-256 file content hashes match; skips recorded `COMPLETED` workbooks and restarts any unfinished/failed workbook from **stage one** in its existing run folder. |
| **Refresh status / progress** | A migration is running | Reloads recorded process state and log, without affecting execution. |

**Important limitations:** There is no reliable stage-level resumability. An interrupted workbook may incur Gemini calls again when its stages are retried; completed *workbooks* are not rerun. Before replaying an unfinished workbook, the pipeline archives its partial output under `output/.abandoned_workbooks/<run>/` rather than mixing it with the retried workbook's new output. This archive is not included in the workbook selector. Stop requests are checked between workbooks, so ending a long single-workbook run can take as long as the active workbook requires. A closed browser does not stop the detached process; use End Migration explicitly.

When a user requests End Migration, the manifest records a user-stopped run and the subprocess receipt reports cancellation. Partial outputs remain available for inspection but should not be described as a completed translation. Resume is refused if source file contents have changed or no unfinished workbook remains. The original run's workbook-level manifest and evidence are preserved.

## 4. The meaning of the numbers

| Label or concept | Interpretation | What it does **not** prove |
|---|---|---|
| Discovered workbooks | Number of source files included in a run | That each completed all stages |
| Source worksheets | Tableau worksheets found in source metadata | That each has a Power BI counterpart |
| Generated native visuals | Source worksheets for which actual PBIR-native visual definitions were emitted, subject to audit | That rendering, filters or values match Tableau |
| Review-only previews | Diagnostic representations or proposals for unresolved source visuals | A completed native worksheet migration |
| Omitted/suppressed worksheets | Source sheets not emitted safely; reasons should be available | That the worksheet can never be converted |
| Converted calculations | Calculation artifacts produced in the semantic model | Tableau/DAX semantic or numeric parity |
| Trusted calculations | Generated items without currently identified semantic doubts | Independent runtime proof |
| Verified calculations | Checks with supporting comparison evidence in the declared context | Correctness in every filter/parameter scenario |
| Deployment blocker count | Distinct findings categorized as blockers | Number of missing worksheets or severity of every issue |
| Process completed | Python orchestration finished | Deployment readiness or PBIP Desktop success |

**Coverage arithmetic:** Prefer audited distinct source-worksheet counts. A defensible native visual coverage percentage is `100 × native source worksheets emitted / discovered eligible source worksheets`. State the denominator and eligibility policy; exclude duplicate visual copies, review previews and decorative elements from the numerator. A count of Power BI visuals alone can overstate worksheet migration.

## 5. Understanding the status ladder

- **Source discovery:** counts what the Tableau XML describes.
- **Plan:** the AI and deterministic analysis propose a chart, DAX expression, or model relationship.
- **Generated:** the proposed object was written to a Power BI artifact.
- **Statically validated:** structure and references pass the applicable code checks.
- **Semantically reviewed:** translation details have been checked against source evidence.
- **Runtime verified:** Power BI Desktop and/or real formula-engine results have been examined in a declared context.

Do not collapse these steps into one “successful migration” number. A plan can exist while an emitted visual is absent; a valid visual can still show empty or incorrect results.

## 6. Investigating a worksheet that is missing

1. Find the source worksheet name in the workbook summary's worksheet detail.
2. Inspect `planning/visual_plan.json` and `planning/visual_review_resolution.json` to check whether the worksheet was planned, accepted, or deferred.
3. Inspect `generation/dax_plan.json` and DAX review output if a visual depends on an unresolved calculation.
4. Inspect `generation/runtime_safe_artifact_review.json` for visual bindings removed to keep the PBIR structurally valid.
5. Open the generated report definition and relevant coverage/emission audit, where present. Distinguish *not planned*, *planned but not emitted*, *emitted with lost bindings*, and *emitted with semantics requiring review*.
6. Record the specific field, aggregation, filter, mark type or Tableau interaction that prevents equivalence, rather than using a generic “conversion failed” label.

## 7. Investigating a blocked project

A deployment gate is an evidence-based decision, not a test of whether the UI looks attractive. Read `documentation/powerbi_developer_review.md`, `validation/artifact_validation.json`, `validation/numerical_parity.json`, and any relationship/security findings. Classify the concern as a structural error, source-data limitation, unresolved formula meaning, unverified visual behavior, or runtime parity mismatch. Resolve it or record accountable sign-off where the gate permits; do **not** relabel blocked workbooks as successful just to improve dashboards.

## 8. Downloaded files and privacy

The available downloadable summaries reflect files actually written by the selected run. Some early-stage failures will not produce PBIP, parity, or full documentation. Downloaded artifacts may contain client data or detailed metadata; restrict sharing and remove sensitive output after approved retention.

## 9. Common troubleshooting

| Observation | Investigation |
|---|---|
| No run displayed | Confirm `output/<timestamp>/run_manifest.json` and completed workbook records exist |
| Dashboard says interrupted | Inspect process exit state and the pipeline log; no completion receipt is available |
| Stage progress pauses | Look at AI call timing, retries, connectivity, and current stage before diagnosing |
| Generated visual count is zero | Check worksheet-to-visual bindings, DAX dependencies, source materialization and emission audit |
| PBIP opens with blank charts | Refresh data, inspect model sources, relationship directions, field roles and filter logic |
| Report shows `BLOCKED` | Open blocker/action details; process completion is independent from readiness |
| Values disagree | Compare Tableau/Power BI at the **same grain and filter context** and review parity evidence |

## 10. Principles for reusable dashboards

Use source workbook IDs/names only as keys read from the current run. Avoid workbook-specific rules, fixed success percentages, manual edits to displayed counts, or assumptions about what an AI provider should output. A metric without evidence should display **not assessed** or **unknown**, not zero success or 100% success. Dashboard screenshots are supporting evidence; underlying run JSON and the Power BI Desktop check are authoritative for review.


---

## Dashboard concepts and precise metric definitions

The interface is a **readout of migration evidence**. It must not silently treat an agent's candidate as a generated visual or a structurally valid artifact as a verified report. Use these distinctions when interpreting the selected run.

| Metric | Suggested interpretation | Exclusions / cautions |
|---|---|---|
| Input workbooks | Valid workbooks staged for the run | Do not substitute historical run totals |
| Source worksheets | Discovered Tableau worksheet objects | Dashboards are separate containers |
| Visual candidates | Worksheets/marks for which a mapping was proposed | Not proof of artifact generation |
| Native worksheets emitted | Distinct source worksheets represented by native PBIR visuals | Exclude preview-only pages and unsupported candidates |
| Native visual objects | Count of actually emitted native PBIR visual instances | Can exceed worksheet count for layered translations |
| Native worksheet coverage | `distinct source worksheets with emitted native visuals / source worksheets × 100` | Only meaningful with a verified source denominator |
| Artifact validation | Structure/model/report consistency outcome | Does not establish Power BI Desktop rendering |
| Numerical parity | Checks with matching independently comparable values and context | Unchecked cases must remain visible |
| Deployment gate | Open blockers and semantic review obligations | A cleared static gate is not runtime sign-off |

### Example with fictional numbers

If an input contains 10 Tableau worksheets, with 8 proposed visual mappings, 6 accepted and 5 represented by emitted native PBIR visuals, the **native worksheet coverage is 50%**, regardless of how many visual objects or preview cards appear. If two generated visual instances map to the same source worksheet, the numerator is still one for that worksheet. This example is illustrative only and must never appear as a hardcoded dashboard metric.

## Reading the results without confusing status types

- **Running:** a child process has started; use logs and manifests to determine actual stage progress.
- **Completed pipeline:** code reached the end of its stage orchestration; it may still emit review-required artifacts.
- **Generated:** PBIP/report/model files exist; this does not guarantee they open or display correctly.
- **Validated:** one or more stated static or numerical checks passed; inspect which checks ran.
- **Review required / blocked:** a human decision or an unresolved quality issue remains; do not rename it to success.
- **Runtime verified:** reserve this label for actual Desktop checks and captured evidence, not static estimates.

## Troubleshooting by interface symptom

| Observation | Meaning to investigate | Useful next action |
|---|---|---|
| Count is zero when visuals were planned | Plans did not resolve/emission failed, or run selected incorrectly | Inspect selected workbook visual plan, resolution and PBIR manifest |
| Dashboard and summary disagree | Different run, denominator, stale cache or parsing fallback | Refresh selected run and compare source artifact files |
| Progress remains at one stage | AI retry, local workload, subprocess failure or logging delay | Inspect live log, provider errors and process status |
| Blocked despite valid PBIP | Static errors, unresolved semantic reviews or security gate | Open issue IDs, evidence and owner actions |
| Preview looks correct but native count is low | Preview is not equivalent to a native visual | Inspect PBIR visual objects and field roles |
| One workbook is missing | Input staging, extraction failure or name collision | Check input inventory and run manifest |

## Neutral communication and display rules

The dashboard is for any operator, reviewer or developer. Use neutral labels such as **Translation Summary**, **Workbooks**, **Coverage**, **Validation**, **Review required** and **Next actions**. Do not label the interface for a particular manager, team, workbook, client, release or benchmark. Present actual migration issues and their technical reasons, not internal software-development history. Never insert example chart counts, success rates or statuses into runtime views. When no evidence exists, show `Not assessed` or a clear blank-state explanation rather than zero-as-success.

## Data provenance and confidentiality

All displayed workbook names, metrics, statuses and actions should come from the selected run's manifest and output files. Treat staged extracts and generated output as sensitive; avoid displaying credentials, secrets and full record samples in logs. Permission to open a local dashboard does not imply permission to publish it or share underlying extracts. Keep visual previews clearly marked as previews and ensure cached results cannot cross-contaminate runs.

## Complete migration details (recorded CSV evidence)

The **Migration Details** tab reads two CSV files generated from each completed run:

- `output/<run>/migration_complete_summary.csv`: a workbook comparison with a separate consolidated `TOTAL` row. The `TOTAL` row is used for aggregate metrics only and is never counted as another workbook.
- `output/<run>/migration_object_details.csv`: one record per available calculation or worksheet, including its recorded conversion outcome, review status, generation attribution, and explanation.

Select a run and workbook to see workbook-specific AI, Python, verification, and review details. Where a field or CSV is absent (for example, for older runs), the dashboard shows an **unavailable/not recorded** message; it does not infer success, authorship, or zero errors. The downloadable files are the original run outputs, not reconstructed reports.

### Understanding authorship correctly

The AI-authored DAX column counts accepted formulas explicitly recorded as AI-authored. The AI-authored/Python-promoted column is a distinct subset of authored results, where Python subsequently promoted an AI proposal; it is **not** counted again as Python-authored DAX. Python-authored DAX requires explicit corresponding evidence. The unrecorded category retains results whose origins cannot be established.

Visual authorship cannot generally be inferred from the fact that an AI agent planned a visual or a Python review resolver promoted it. The report separately shows confirmed AI-authored visual records, confirmed Python promotions, and unattributed visual output. A promotion is not proof of original authorship. If the provenance totals cannot be reconciled, the dashboard reports the discrepancy rather than silently adjusting the numbers.

### Interpreting visual success

Native worksheet coverage divides confirmed native worksheet visual outputs by the total source worksheet count. Review-only previews, suppressed worksheets, and unverified outputs are **not** counted as native successes. A structurally valid PBIP does not imply confirmed numerical or runtime parity. The **Verification** tab remains the primary location to check that distinction.


## Workbook-by-workbook tables (Streamlit)

The Streamlit dashboard presents one workbook at a time. After choosing a run, use the **Workbook** selector; changing that selection replaces every workbook-dependent table rather than combining workbook results. The **Overview** tab lists worksheet and calculation outcomes as a table. **Translation Summary** lists each worksheet, its native/review/unconverted status, and recorded reason. **Migration Details** organizes that workbook’s recorded summary into five tables: Tableau source inventory, Power BI translation, DAX outcomes and generation attribution, visual attribution, and technical verification/review. The object-level table and its CSV download also include only the selected workbook. The overall run CSV may still contain a `TOTAL` row for external spreadsheet reporting; that row is **not displayed as a workbook or mixed into Streamlit workbook tables**.

This dashboard intentionally does not promote a **deployment blocker** counter or a deployment gate status as a translation-performance indicator. The technical validation table continues to show artifact errors/warnings and parity evidence, since these are important verification facts. Production deployment checks remain in the generated technical reports. Neither AI authorship nor deterministic Python authorship is guessed when provenance is missing, and Python promotion does not establish authorship.

## Pre-migration analysis (before migration)

In Streamlit, upload only the Tableau `.twb` / `.twbx` files you intend to process, then select **Add selected workbooks**. The app does not automatically select all files already present in `input/`. Choose a specific file in **Workbook to analyze** and click **Analyze chosen workbook**, or click **Analyze all selected workbooks**. Neither action starts a migration or calls the AI translation pipeline.

The main page shows a workbook-specific overview, parsed counts, worksheets, dashboards, data sources, calculations, parameters, relationships, dependency evidence and validation findings. Select each analyzed workbook in the main page's **Analyzed workbook** control, then use **Download Excel analysis for this workbook**. The application produces **one `.xlsx` report per workbook**, with the workbook overview first and technical details on separate tabs. Pre-analysis is static: it does not establish Power BI or numerical parity. Starting a migration is a separate action. Uploaded files remain in the `input/` staging directory; **Clear selection** removes them from the active session without deleting source files.
