# End-to-end migration workflow and developer handoff

This is the operational procedure for **any** Tableau `.twb` or `.twbx` workbook. It deliberately separates **what exists in the input**, **what the accelerator emitted**, and **what has been verified**. See [PROJECT_DOCUMENTATION.md](PROJECT_DOCUMENTATION.md) for implementation concepts and the 20 pipeline stages.

## Phase 1 — Intake and preparation

**Objective:** obtain source evidence and avoid an invalid comparison later.

1. Confirm the workbook file is authorized for local processing and external AI use, where applicable. Store it securely; packaged extracts and workbook metadata can contain confidential information.
2. Check that the workbook is `.twb` (XML definition, usually external data required) or `.twbx` (ZIP package with workbook and optionally extracts/resources). A packaged workbook does not necessarily contain every referenced external data source.
3. Record the intended comparison scope: pages, worksheets, measures, parameters, filters, relationships, date calendars, source refresh point, and security/row-level rules.
4. If Tableau Desktop/Server is available, capture screenshot and numerical reference evidence at specified filters. If not available, mark source runtime behavior as **not independently verified**; do not treat inferred extract totals as Tableau runtime proof.
5. Start with an otherwise empty `input/` or confirm the exact staged list, since all staged files will be included.

**Acceptance checkpoint:** eligible file, data-access assumptions, and verification scope are documented. No migration outcome is claimed at intake.

## Phase 2 — Environment and provider

From the project root on Windows:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m pip install streamlit pandas openpyxl
```

Select Gemini explicitly or use the default authenticated Copilot provider. Example with Gemini:

```powershell
$env:TABLEAU_MIGRATION_AI_PROVIDER = 'gemini'
$env:GEMINI_API_KEY = '<your-secret-key>'
$env:TABLEAU_MIGRATION_AI_MODEL = '<compatible-model-id>'  # optional
```

Do not embed credentials in scripts or output. Confirm the selected provider is reachable in the **same process environment** that starts the pipeline. AI calls may incur usage costs; use the cache and test/offline review where appropriate.

## Phase 3 — Optional preflight assessment

```powershell
python -m src.assess
```

This performs deterministic workbook assessment before an AI-driven migration. Read the generated assessment for workbook inventory, complexity and potential risks. **Complexity is a heuristic**, not a guarantee of conversion coverage, cost or duration.

## Phase 4 — Execute the pipeline

**Dashboard:** `python -m streamlit run app/results_app.py`, stage workbooks and select **Start migration**.

**CLI:** `python -m src.main` (run from project root). Both paths execute the pipeline in `src/main.py`.

The pipeline is organized into 20 stages:

| Stages | Workflow block | Question |
|---|---|---|
| 1–5 | Discovery, metadata, canonical model, validation, graph | What exactly does Tableau define? |
| 6–10 | Complexity, AI assessment, model/DAX/visual planning | What translations are proposed and what risks exist? |
| 11–14 | Data materialization, DAX resolution, visual resolution, security | Can proposals be backed by actual data and source semantics? |
| 15–17 | Artifact generation, optimization, validation | Were valid Power BI project objects written and inspected? |
| 18–20 | AI review, documentation, numerical parity | What is usable, unverified or blocking? |

A stage may succeed even when individual calculations or visuals are deferred. Process `PASS` and migration `READY` are distinct questions.

## Phase 5 — Read the generated output in order

Each run creates `output/<timestamp>/`. Begin with `run_manifest.json` and the run `scoreboard.md` / `.json`, then open the folder for each workbook.

| Evidence | What to examine |
|---|---|
| `metadata/` and `canonical/` | Source sheets, calculations, fields, tables, relationships, graph linkage |
| `planning/model_plan.json`, `planning/visual_plan.json` | Proposed Power BI objects and unresolved source mappings |
| `generation/dax_plan.json`, `generation/dax_review_resolution.json` | Translated formulas, dependencies, deferred DAX semantics |
| `planning/visual_review_resolution.json` | Source worksheets accepted or held for review |
| `materialized_source/` | Which source tables/rows were available locally |
| `generation/runtime_safe_artifact_review.json` | Bindings/expressions removed or adjusted for runtime safety |
| `powerbi_artifact/` | PBIP entry point, semantic model, report definition |
| `validation/artifact_validation.json` | Static structural findings and error/warning counts |
| `validation/numerical_parity.json` | Numerical checks and unverified scopes |
| `documentation/summary.md`, `actions.csv` | Human-readable outcome, unresolved work and priorities |
| `documentation/powerbi_developer_review.md` | Developer checks and deployment gate |

File availability depends on how far the particular workbook progressed. A failed run may lack later-stage outputs.

## Phase 6 — Reconcile source worksheet coverage

Do **not** estimate completion from the number of chart objects alone. One Tableau worksheet can be reused on multiple dashboards; Power BI can also hold technical visuals unrelated to a source worksheet.

For every distinct source worksheet, assign exactly one primary outcome:

1. **Native emitted:** a PBIR-native visual exists with usable source bindings (still not equivalent until reviewed).
2. **Review-only preview:** diagnostic visual/evidence, not counted as complete native conversion.
3. **Suppressed/deferred:** translation incomplete or unsafe; record reason.
4. **Planned but not emitted:** pipeline handoff/emission defect; treat separately from a supported Tableau feature gap.

Check calculation dependencies, role mappings (category/values/series), filters, mark labels/colors, parameter uses, axes and aggregation. If a visual was emitted with required field bindings dropped, it should not be treated as semantically complete.

Compute coverage using a declared denominator:

```text
native worksheet coverage (%) =
  100 * number of distinct eligible Tableau worksheets with emitted native visuals
      / number of distinct eligible Tableau worksheets
```

Include eligible-sheet inclusion/exclusion rules, and show the **actual counts** from the selected migration run. No fixed target or workbook-specific assumption belongs in reusable reports.

## Phase 7 — Open and inspect PBIP in Power BI Desktop

Open the generated `.pbip` from `powerbi_artifact/`. After the model's data source is available, refresh where required. Inspect:

- **Model:** tables, data types, relationships, cardinalities, cross-filter direction, null/blank semantics, calculated columns, measures, and date grain.
- **Report:** correct pages, worksheet placement, chart type, category/measure axes, labels, legends, tooltips, geographic semantics, sorting, Top N, and slicers.
- **Interactions:** filter propagation, navigation, parameter selection, actions, and cross-highlighting where relevant.
- **Data:** nonempty rows and measures, refreshed sources and consistent time periods.
- **Errors:** DAX evaluation, unsupported metadata, missing column/measure references, malformed visual definitions, and disconnected tables.

A PBIP that opens or renders is **not** proof of Tableau parity. Capture concrete failures and affected pages/fields in the developer review document.

## Phase 8 — Numerical and semantic parity

For a fair comparison, use the same source refresh snapshot, grain, filter context, dates, parameter values, null handling, and aggregation. Test at least the key totals plus representative groupings and filtered contexts. Include known risks such as LOD calculations, `WINDOW_*`, `INDEX`, running totals, previous-year ratios, conditional counts, and distinct counts.

The project includes a semi-manual runtime harness:

```powershell
python -m src.runtime_parity prepare --workbook <workbook-name>
```

Inspect its generated files and follow the on-disk CLI help (`python -m src.runtime_parity --help`) for your version. Run the generated DAX query in a refreshed Power BI Desktop model and supply independent Tableau values where available. Import and reconcile results using the supported `runtime_parity` import arguments. Missing comparison values remain **not verified**. A grand-total match does not prove parity under slicers, groups or table-calculation partitioning.

## Phase 9 — Review and sign-off

Read `documentation/powerbi_developer_review.md` and take each `BLOCKER`, `MUST_REVIEW`, and `CHECKLIST` item to an accountable reviewer.

| Tier | Meaning | Default consequence |
|---|---|---|
| `BLOCKER` | Confirmed error or high-risk structural/semantic violation | `BLOCKED` |
| `MUST_REVIEW` | Equivalence or behavior not yet demonstrated | `REVIEW_PENDING` |
| `CHECKLIST` | Manual confirmation or improvement that need not independently gate | Informational / follow-up |

For tooling that supports review sign-off:

```powershell
python -m src.review_signoff --list
python -m src.review_signoff --help
```

Document reviewer, evidence, scope, and date. Sign-off does not retroactively make an untested scenario verified. If a blocker remains open, do not describe the project as deployment-ready.

## Phase 10 — Regression and release decision

For code changes, run focused tests during development and full tests before publication:

```powershell
python scripts/run_tests.py
python scripts/run_tests.py --full
```

For release qualification, regenerate from representative **actual source workbooks**, compare native worksheet coverage and emission results against a baseline, recheck binding correctness, and open the PBIP in Desktop. A test count alone does not measure migration quality. Record known unsupported constructs and remaining reviews in current-run outputs, not in hardcoded dashboard text.

## Troubleshooting by failure boundary

| Boundary | Symptom | First diagnostic |
|---|---|---|
| Source intake | `.twbx` rejected | Archive integrity/safety, members and paths |
| Metadata | Incorrect worksheet or relationship counts | XML discovery and canonical validation |
| AI planning | Timeout, empty DAX/visual plan | Provider credentials, model, rate limit, AI provenance and prompt response checks |
| DAX resolution | Missing measures or wrong results | Dependency graph, Tableau LOD/table-calculation context, resolver review reason |
| Visual resolution | Many planned, few emitted | Visual review resolution, semantic binding contract and emission audit |
| Data | PBIP shows blank visuals | Materialization/source credentials, model refresh, field type and filters |
| Artifact | PBIP fails to open | Structural validator plus actual Desktop error |
| Parity | Different KPIs | Compare row grain, `COUNTD`, date boundaries, `FIXED`, filter order and aggregation |
| Reporting | Status/counters inconsistent | Read actual run evidence; check denominator and distinct source object IDs |

## Handoff checklist

A responsible delivery should include the PBIP location, source inventory, native/review/deferred worksheet counts, translated and unresolved DAX, source data assumptions, validation details, parity scope, evidence of Desktop opening, unresolved issues with owners, and final gate status. **Avoid the phrase “100% migrated” when unsupported items or runtime checks remain.**


---

## Operational playbook: detailed decisions and recovery

### A. Intake evidence that makes parity possible

A workbook is the *specification input*, not automatically a complete source of truth. Before starting, establish whether extracts are packaged, whether live database credentials will be required, and whether trusted Tableau numeric reference results are available. If no such references exist, label runtime parity **unverified** rather than failing all artifact creation or claiming success. Capture the source workbook's modification date, selected baseline filters, relevant locale/timezone and source refresh point when they affect calculations.

### B. Understand each handoff

1. **Intake → discovery.** Verify the input inventory, file integrity and archive safety. Fail early on unreadable packages instead of manufacturing empty worksheets.
2. **Discovery → canonical.** Compare extracted worksheet, field, datasource, relationship and parameter counts against the source. Check for collisions between display captions and stable identities.
3. **Canonical → AI plans.** Give the agent sufficient field types, dependency and grain context. A proposed mapping is an *hypothesis* until deterministic checks accept it.
4. **DAX plan → DAX resolver.** Confirm every measure has compatible source columns, grouping/filter assumptions and dependencies. Review any approximate LOD or table calculation.
5. **DAX resolution → visual resolution.** Re-evaluate visual field roles after calculation resolution; charts should not bind to unavailable measures.
6. **Visual resolution → artifact.** Compare planned, accepted, emitted and removed visuals worksheet by worksheet. Identify sanitizer actions; do not count a preview as native.
7. **Artifact → validation.** Check model files, report definitions, relationships, measure bindings and structural consistency.
8. **Validation → Desktop.** Open and refresh the PBIP; inspect native visuals, aggregation totals and interactions with actual data. Save findings with filter context.
9. **Desktop → release gate.** Reconcile runtime evidence, review sign-offs and remaining blockers. A clear static gate alone is insufficient production approval.

### C. If a workbook produces no native visuals

Check in this order: Was the worksheet discovered? Did visual planning produce a candidate? Does the candidate reference exact canonical field identities? Were dependent measures promoted? Was a supported visual type and role chosen? Did visual review accept it? Was it emitted into PBIR? Did the sanitizer remove it? Does it render in Desktop? Preserve the rejection reason from each step. **Do not** bypass safety checks or substitute a fixed chart merely to increase coverage.

### D. If processing appears stalled

Look for which workbook and stage is active; distinguish a slow AI request from a hung local process. Check provider authentication, model availability, rate limits, retries and network restrictions without exposing API keys. Progress counts are stage counts, not visual-conversion percentages. If an AI request times out, keep the failure trace and ensure the workbook's status is truthful.

### E. If figures in the Translation Summary look wrong

Verify the selected run timestamp, the workbook directory, the source count denominators and the artifact manifest. The summary should use **source worksheets** as a denominator for native worksheet coverage, deduplicate repeated visuals by worksheet for that metric and separately show total native visual objects. Exclude review-only previews and unsupported/failed mappings from native coverage. Distinguish requested, generated, validated and runtime-confirmed outputs.

### F. Acceptance worksheet for a production reviewer

| Check | Evidence to save | Decision rule |
|---|---|---|
| Inputs complete | run manifest, source inventory | All intended workbooks staged |
| Model faithful | canonical and relationship audit | No unexplained missing sources/fields |
| DAX trustworthy | resolved measures and calculation review | High-risk semantics checked against source |
| Visuals native | per-worksheet mapping and PBIR artifact | Emitted native visuals with valid roles |
| Structural checks | artifact validator output | No unresolved deployment-blocking errors |
| Numeric parity | reference results and filter/grain context | Deviations explained and approved |
| Interactions | Desktop screenshots/checklist | Slicers, filters, sorting and drill behavior checked |
| Security | independent security review | No inferred security approvals |
| Release | sign-offs and open-issue list | Relevant owners accept remaining limitations |

### G. Repeatable release discipline

Keep inputs immutable per comparison run, preserve run manifests and output directories, compare old and new worksheet-level visual outcomes, and inspect regressions *before* claiming improvement. A targeted code correction should be followed by focused tests, full regression checks as needed, actual offline artifact regeneration and Power BI Desktop runtime validation. A rise in unit-test count is not a substitute for a better translated workbook.
