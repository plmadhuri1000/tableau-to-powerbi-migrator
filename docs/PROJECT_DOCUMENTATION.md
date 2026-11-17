# Project documentation

Technical documentation for the Tableau to Power BI Migration Accelerator: what it does, how the pipeline is built, what it writes, how to read its results and what it deliberately does not do.

Contents

1. [Purpose and scope](#1-purpose-and-scope)
2. [Design principles](#2-design-principles)
3. [Pipeline stages](#3-pipeline-stages)
4. [Run output layout](#4-run-output-layout)
5. [Review semantics and the deployment gate](#5-review-semantics-and-the-deployment-gate)
6. [Reports and command-line tools](#6-reports-and-command-line-tools)
7. [Configuration](#7-configuration)
8. [Safety and reliability](#8-safety-and-reliability)
9. [Fidelity behaviour](#9-fidelity-behaviour)
10. [Known limits](#10-known-limits)
11. [Glossary](#11-glossary)

---

## 1. Purpose and scope

The accelerator takes a Tableau workbook (`.twb`, or `.twbx` with packaged data) and produces:

* a **Power BI Project** (`.pbip`): a TMDL semantic model and a PBIR report;
* a **migration summary** that inventories what the Tableau workbook contained, what was migrated, what needs review and what percentage converted;
* a **developer review** and **migration documentation** for the person who finishes the migration;
* **verification evidence**: static numerical parity against the workbook's own extract, and a harness for comparing real Power BI values with Tableau values.

It is a migration baseline. It does not publish to a Power BI service, does not create a `.pbix`, and does not claim that a converted calculation equals its Tableau original unless it has been verified.

## 2. Design principles

**AI reasons, deterministic code decides what is true.** AI agents assess the workbook, plan the data model, translate calculations to DAX and plan visuals. The canonical Tableau metadata, the knowledge graph and the validators remain the factual source. Every agent receives a shared governance contract: do not invent objects, defer ambiguous semantics to review, and preserve source-facing Tableau dashboard and worksheet names exactly.

**Migrate when the mapping is defensible; otherwise keep the evidence and require review.** A wrong result that looks right is the worst outcome, so uncertain items stay `REVIEW_REQUIRED`.

**Materializable is not the same as equivalent.** Executable review DAX can be placed in the model while still being review-gated. A calculation moves to "trusted" only when its Tableau semantics are proven by a deterministic rule.

**Say what was measured.** Every percentage in the reports states its numerator and denominator, and *converted*, *trusted* and *verified* are reported separately.

**Evidence over workbook names.** Rules are inferred from Tableau metadata (shelves, marks, filters, geometry). No rule depends on a specific workbook's field or calculation names.

## 3. Pipeline stages

`src/main.py` runs these stages in order for every workbook in `input/`. Stages 1-6, 11 and 14-17 and 20 are deterministic; 7-10 and 18-19 call AI agents; 12-13 are deterministic resolvers over the AI plans. A failed stage, or a failed quality gate, stops that workbook and the run continues with the next one.

| # | Stage | Module | Main output (inside the workbook folder) |
|---:|---|---|---|
| 1 | Discovery | `discovery.py` | `metadata/discovery.json` |
| 2 | Metadata extraction | `metadata_extractor.py` | `metadata/metadata.json` |
| 3 | Canonical model | `canonical_model_builder.py` | `canonical/canonical.json` |
| 4 | Canonical validation | `canonical_validator.py` | `validation/canonical_validation.json` |
| 5 | Knowledge graph | `knowledge_graph_builder.py` | `canonical/knowledge_graph.json` |
| 6 | Complexity assessment | `complexity_assessment.py` | `assessment/complexity.json` |
| 7 | AI assessment | `ai_assessment.py` | `assessment/ai_assessment.json` |
| 8 | Data model planning | `data_model_agent.py` | `planning/model_plan.json` |
| 9 | DAX planning | `dax_agent.py` | `generation/dax_plan.json` |
| 10 | Visual planning | `visual_agent.py` | `planning/visual_plan.json` |
| 11 | Source materialization | `source_materializer.py` | `materialized_source/` |
| 12 | DAX review resolution | `dax_review_resolver.py` | `generation/dax_review_resolution.json` |
| 13 | Visual review resolution | `visual_review_resolver.py` | `planning/visual_review_resolution.json` |
| 14 | Security assessment | `security_assessment.py` | `planning/security_plan.json` |
| 15 | Power BI project generation | `runtime_safe_artifact_builder.py` | `powerbi_artifact/`, `generation/runtime_safe_artifact_review.json`, `generation/model_enrichment.json` |
| 16 | Optimization analysis | `optimization_analyzer.py` | `optimization/optimization_report.json` |
| 17 | Artifact validation | `artifact_validator.py` | `validation/artifact_validation.json` |
| 18 | AI migration review | `review_agent.py` | `review/migration_review.json` |
| 19 | Documentation | `documentation_agent.py` | `documentation/` |
| 20 | Numerical parity validation | `numerical_parity_validator.py` | `validation/numerical_parity.json`, `documentation/numerical_parity_report.md` |

Notes on specific stages:

* **1 Discovery** validates the archive before extraction (traversal paths, entry count, compression ratio, member sizes) and streams Hyper extracts to disk.
* **5 Knowledge graph** has a three-state quality gate: `PASS` continues, `WARN` continues and carries the warning into developer review, `FAIL` stops because downstream reasoning would be unsafe.
* **6 Complexity** scores the data model, calculations, visuals and interactions and classifies the workbook GREEN / AMBER / RED. The thresholds are a proof-of-concept heuristic; across the sample workbooks the class did not predict the share of calculations that converted, so treat it as a rough signal.
* **12 before 13**: DAX review resolution runs first so visual dependency checks use the final artifact-DAX state. It promotes a review-gated calculation to executable DAX only when its Tableau semantics can be proven (for example exact `RUNNING_SUM` / `TOTAL` patterns with explicit addressing), and records what stays blocked and why.
* **15 Generation** sanitizes the plans so the project opens cleanly (removing bindings Power BI cannot use), runs the generator, then applies model enrichment and the count-semantics rule (section 9). The original plans are restored afterwards; every removal is recorded in `runtime_safe_artifact_review.json`.
* **19 Documentation** consolidates equivalent findings from the validator, optimizer, security assessment and AI review into one actionable item per issue, assigns each a tier and writes the documents. `deployment_blocker_count` therefore counts unique blocker concerns, not duplicate reports.
* **20 Parity** compares source materialization with the model, and a conservative subset of Tableau/DAX calculations with the workbook's own data. It does not claim the Power BI formula engine ran unless a runtime snapshot is supplied (section 6).

After stage 20, `main.py` writes the scoreboard and a migration summary for each workbook. Both are read-only reports of artifacts already written; a failure in either cannot fail the migration.

## 4. Run output layout

Each run writes to `output/<YYYYMMDD_HHMMSS>/`:

```text
output/<timestamp>/
├── run_manifest.json               run, input hashes, per-workbook stage status, AI summary
├── ai/ai_calls.jsonl               one record per AI call (hashes, model, cache hit, timing; no raw prompts)
├── scoreboard.md / .json           KPIs for the run
└── <workbook>/
    ├── metadata/                   discovery.json, metadata.json
    ├── canonical/                  canonical.json, knowledge_graph.json
    ├── assessment/                 complexity.json, ai_assessment.json
    ├── planning/                   model_plan.json, visual_plan.json, security_plan.json, visual_review_resolution.json
    ├── generation/                 dax_plan.json, dax_review_resolution.json,
    │                               runtime_safe_artifact_review.json, model_enrichment.json
    ├── materialized_source/        tables/*.csv, source_manifest.json, raw Hyper files
    ├── powerbi_artifact/           <workbook>.pbip, .Report/, .SemanticModel/, artifact_manifest.json
    ├── optimization/               optimization_report.json
    ├── validation/                 canonical_validation.json, artifact_validation.json, numerical_parity.json
    ├── review/                     migration_review.json, review_signoff.json (when you sign off items)
    └── documentation/              summary.md, actions.csv, workbook_summary.xlsx, powerbi_developer_review.md,
                                    migration_documentation.md, documentation_manifest.json,
                                    numerical_parity_report.md
```

`output/scoreboard_history.csv` accumulates one row per workbook per run so results can be compared over time. `output/` is git-ignored because it can contain client data.

## 5. Review semantics and the deployment gate

### Statuses

* `GENERATED` - a deterministic or sufficiently safe result was produced.
* `REVIEW_REQUIRED` - an artifact exists or was proposed, but a developer must validate its meaning.
* `UNSUPPORTED` - the engine cannot safely represent the Tableau behaviour.
* `NOT_ASSESSED` - the workbook evidence is insufficient for a responsible determination (for example security: a workbook file alone cannot show a Tableau Server permission model).

### Tiers

Every review item gets a tier from `review_gate.py`, deterministically (an AI-supplied flag can never lower a blocker):

| Tier | Assigned when | Gate effect |
|---|---|---|
| `BLOCKER` | a numerical parity mismatch, artifact validation errors, a Tableau relationship missing from the model, or security review with high-confidence evidence | `BLOCKED` |
| `MUST_REVIEW` | unproven calculation or visual semantics (`DAX_SEMANTIC_REVIEW`, `VISUAL_SEMANTIC_REVIEW`), many-to-many relationships, measures that read `SELECTEDVALUE` of a data column, weaker security evidence, or an item an upstream stage flagged as blocking | `REVIEW_PENDING` |
| `CHECKLIST` | confirmations such as layout, parameter behaviour, colour encoding, or "no security evidence found - confirm with the business owner" | never gates |

The gate is `BLOCKED` if any blocker is open, `REVIEW_PENDING` if only must-review items are open, and `CLEAR_FOR_RUNTIME_VALIDATION` otherwise. `CLEAR_FOR_RUNTIME_VALIDATION` means *ready for the runtime check*, not *verified*.

### Sign-offs

A developer records a decision per `issue_id` in `<workbook>/review/review_signoff.json` with `review_signoff.py`. A sign-off needs a name and a note; without both it is ignored. A signed-off item stays visible in every report but stops gating. Sign-offs survive re-running stage 19.

## 6. Reports and command-line tools

All commands assume the project root as the working directory.

| Command | Purpose |
|---|---|
| `python src/main.py [--open-powerbi]` | run the pipeline |
| `python src/assess.py [--input DIR]` | triage a folder of workbooks without AI |
| `python src/migration_summary.py [--run DIR] [--workbook NAME]` | (re)generate summary.md, actions.csv and workbook_summary.xlsx |
| `python src/scoreboard.py [--run DIR] [--compare OLD.json] [--effort FILE.csv]` | (re)generate the scoreboard; `--compare` exits 1 on regression |
| `python src/review_signoff.py --list` / `--issue ... --by ... --note ...` | inspect and sign off review items |
| `python src/runtime_parity.py prepare / import` | compare real Power BI values with Tableau values |

### Migration summary

`documentation/migration_summary.md` answers four questions: *what did Tableau contain* (data sources, tables, calculations by kind, parameters, worksheets, dashboards, filters, actions, images), *what was migrated* (model and report contents, visual types), *how much converted* and *what needs review*. It then lists every calculation with its status, where it is used and whether it was verified, and every worksheet with its Power BI visual and any real differences from Tableau.

Conversion is reported as a ladder:

| Level | Meaning |
|---|---|
| Converted | DAX exists in the generated model |
| Trusted | converted and the pipeline found no open semantic doubt |
| Needs review | converted, but a developer must confirm it matches Tableau |
| Not converted | no DAX was produced |
| Verified | the value matched an independent value |

Object-level coverage counts every Tableau object once (tables, relationships, parameters, calculations, worksheets, dashboards). It is coverage, not effort. A worksheet counts as *converted cleanly* only if its visual exists, has no review flag and nothing visible was dropped from it. Calculations used only as filters are applied as visual filters and are not counted as differences; background dependencies removed from a visual that never displayed them are reported as "no visible change".

### Scoreboard

`scoreboard.md` reports per workbook: auto-DAX %, auto-visual %, dropped bindings, verified calculations, runtime-verified calculations, mismatches and the gate. *Auto visuals* counts visuals planned without a review flag; it does not check how they render. *Dropped bindings* counts fields or calculations removed from visuals because Power BI could not use them: each is a place the visual may differ from Tableau.

### Runtime parity

Static parity cannot execute the Power BI formula engine and cannot evaluate context-sensitive Tableau semantics (LOD, table calculations). The harness closes that gap:

1. `runtime_parity.py prepare` writes `validation/runtime_capture.dax` (one query covering every measure) and `validation/runtime_values_template.csv`.
2. Run the query in Power BI Desktop (DAX query view) on the generated project with data refreshed and default parameter values; save the one-row result.
3. Provide the Tableau value for each measure you can (a file of `measure,tableau_value`).
4. `runtime_parity.py import` converts both sides, re-runs stage 20 and updates the gate. A mismatch becomes a `BLOCKER`.

Both values are grand totals with no filters. A match proves that context only; it does not by itself clear a review-gated item.

## 7. Configuration

All variables are optional.

| Variable | Default | Purpose |
|---|---:|---|
| `TABLEAU_MIGRATION_AI_MODEL` | `auto` | Copilot model; pin a name for reproducible runs |
| `TABLEAU_MIGRATION_AI_TIMEOUT_SECONDS` | `300` | per-call timeout |
| `TABLEAU_MIGRATION_AI_RETRIES` | `2` | retries after a failed call |
| `TABLEAU_MIGRATION_AI_RETRY_BACKOFF_SECONDS` | `2.0` | exponential retry base |
| `TABLEAU_MIGRATION_AI_CACHE` | `true` | reuse responses by policy / model / prompt hash |
| `TABLEAU_MIGRATION_AI_CACHE_DIR` | `.cache/ai` | cache directory |
| `TABLEAU_MIGRATION_COPILOT_HOME` | `~/.copilot` | Copilot SDK storage and auth directory |
| `TABLEAU_MIGRATION_AI_PROVENANCE_PATH` | set by `main.py` | where AI call records are written |
| `TABLEAU_MIGRATION_FABRIC_METADATA` | off | `1` / `true` / `yes` / `on` keeps Fabric `.platform` metadata in the project |
| `TABLEAU_MIGRATION_MAX_TWBX_MEMBERS` | `10000` | archive entry limit |
| `TABLEAU_MIGRATION_MAX_TWBX_TOTAL_MIB` | `4096` | total uncompressed size limit |
| `TABLEAU_MIGRATION_MAX_TWBX_MEMBER_MIB` | `2048` | single member limit |
| `TABLEAU_MIGRATION_MAX_HYPER_MIB` | `2048` | Hyper extract limit |
| `TABLEAU_MIGRATION_MAX_COMPRESSION_RATIO` | `200` | compression-ratio limit |
| `TABLEAU_MIGRATION_PARITY_ABS_TOLERANCE` | `0.000001` | absolute tolerance for parity comparisons |
| `TABLEAU_MIGRATION_PARITY_REL_TOLERANCE` | `0.000001` | relative tolerance |
| `TABLEAU_MIGRATION_PARITY_ROUNDING_TOLERANCE` | `0.01` | tolerance for a `MATCH_WITH_ROUNDING` |
| `TABLEAU_MIGRATION_PARITY_MAX_DETAIL_ROWS` | `100` | detail rows kept per parity check |

PowerShell: `$env:NAME="value"`. macOS/Linux: `export NAME=value`. Disable the AI cache when you want fresh model responses (`TABLEAU_MIGRATION_AI_CACHE=false`).

## 8. Safety and reliability

* **AI adapter**: text-only; Copilot permission requests for shell, filesystem and tool execution are denied. Calls have a timeout and retries. Responses are cached by policy, model and prompt hash; the cache schema is versioned so governance changes invalidate stale responses.
* **Provenance**: `ai/ai_calls.jsonl` records agent label, model, policy version, prompt / request / response hashes, cache hit, attempts, timing and status, without raw prompt contents. `run_manifest.json` carries the aggregate summary, input file hashes and policy/model provenance.
* **Archive safeguards**: `.twbx` files are validated before extraction (path traversal, entry count, compression ratio, member size) and Hyper extracts are streamed to disk.
* **Expression evaluation**: the parity validator evaluates arithmetic from workbook text only after a character whitelist and an AST whitelist (numbers and `+ - * /` only) with empty builtins.
* **Source-facing names**: Tableau dashboard and worksheet names are preserved exactly (capitalization, spacing, punctuation, generic names like `Sheet 1`). AI may not improve them; only internal technical identifiers are normalized.
* **Local-first project**: the report references the semantic model by local path, packaged dashboard resources live inside the report, and Fabric `.platform` metadata is omitted (it is not needed to open a PBIP). Power BI Desktop may still ask for a Microsoft sign-in at startup depending on its environment; that is independent of the artifact.

## 9. Fidelity behaviour

How the generator turns Tableau constructs into Power BI. These behaviours are evidence-driven and were verified on real workbooks.

**Visuals and shelves**
* Explicit Rows/Columns shelf bindings win over support calculations; a Measure-Names view falls back to the single mark-driving measure from the Marks card.
* A text table built on Measure Names / Measure Values shows exactly the measures in its Measure Names filter, as a table or a multi-row card.
* When one measure is plotted and another is on Marks > Label, the plotted axis stays authoritative and the label calculation is kept as a tooltip.
* Scatter charts, filled maps, line + clustered-column combo charts, computed sort order and constant reference lines (for example a Pareto 80% line) are supported.
* A filled map with several geographic fields (for example Country and State) uses only the finest level; the columns' data categories (Country, State, City, ZIP) are set from the Tableau semantic role so names such as "Georgia" stay unambiguous.
* A calculation Tableau uses only as a filter is applied as a visual filter and not plotted. A 1/0 flag measure is filtered on `1`, a true boolean measure on `true`.
* A calculation that colours marks by a text value cannot be a Power BI series colour. The visual falls back to one colour and a checklist item names the visual and the steps to restore it.

**Dates and aggregation**
* Tableau `yr` and `tmn` date tokens become Year and Month-start helper columns, so monthly trends do not become daily plots and Year member filters do not hit raw dates. Source aggregation is preserved (`avg:Discount` stays an average).
* `COUNT` / `COUNTD` return 0 for an empty group in Tableau, but a conditional count in DAX returns blank and the category disappears. For measures whose Tableau formula counts rows, count-based `CALCULATE` calls get `+ 0`.
* `LOOKUP`, `RUNNING_SUM`, `TOTAL` and `WINDOW_AVG` are context-sensitive; DAX is materialized only when addressing evidence is sufficient and otherwise stays deferred.

**Formatting**
* Tableau default number formats (percent, number, currency) become `formatString`. Formats that cannot be mapped with confidence are listed in `generation/model_enrichment.json` instead of guessed. Currency formats without explicit decimals are mapped to two decimals (assumption).

**Dashboards**
* Explicit dashboard geometry is scaled from Tableau's 0-100000 space onto the Power BI canvas keeping the aspect ratio. Parameter-control zones become slicers bound to the generated parameter tables, with custom titles when Tableau provides them. Bitmap zones are registered as report resources, so image-only dashboards such as a home page are carried over.
* A transparent, title-hidden, very wide and shallow worksheet that would cover several charts (a KPI strip) is not drawn as an opaque table over them; it is moved to the page `Migration Review - Layout` and recorded as a review item.
* Worksheets that are on no dashboard go to the page `Standalone Planned Visuals`.

**Data model**
* Source relationships are migrated with the one-side proven from the data. When neither key column is unique (for example one key shared by two different members), the relationship is created as **many-to-many filtering in both directions**, like a Tableau relationship, and review-gated; a relationship that cannot be created at all is a blocker, never silently dropped. Tableau bin fields become categorical calculated columns, not measures. Standalone helper worksheets with no shelf or mark evidence are review-gated rather than guessed from datasource dependencies.

## 10. Known limits

* **Calculation equivalence.** LOD expressions, table calculations, ranking and window logic, parameter-driven behaviour and filter-order semantics are the main risk. Until a calculation is verified it can differ from Tableau.
* **A calculation marked GENERATED is not proven correct.** Deterministic checks catch known silent failures (for example `SELECTEDVALUE` of a data column) and demote them to review, but only the runtime check proves a number.
* **Runtime verification is semi-manual.** Comparing real Power BI values needs a person to run a DAX query in Power BI Desktop. Until then calculations show as "review".
* **Colour by a text calculation** and **matrix widths** are documented as manual steps, not generated: their Power BI formatting cannot be verified without Power BI Desktop, and a wrong guess could stop the report from opening. Power BI matrices often need more width than a Tableau crosstab, so wide matrices may show a horizontal scrollbar.
* **Security** (row-level security, user filters, Server permissions) cannot be assessed from a workbook file. Every workbook carries a checklist item to confirm it with the business owner.
* **Parameter-driven KPI families** (row-level period conditionals consumed by table-scoped LODs, % difference, min/max markers and window calculations) are the least reliable area. Aggregated period formulas are translated deterministically (`period_comparison.py`); the consumer-dependent forms are not: on one real workbook about half of such calculations were not converted, and the dependent KPI visuals were largely empty. They are reported as not converted or needing review; they are not guessed.
* **Dashboard actions** beyond filter-by-selection and page navigation are not recreated. Navigation images are carried over as images, not as buttons.
* **Complexity classes** are a heuristic and were not calibrated against effort.
* **No offline AI mode.** Stages 7-10, 18 and 19 call AI through the GitHub Copilot SDK.
* **Open and render testing in Power BI Desktop** is a separate final gate that this tool does not perform.

## 11. Glossary

| Term | Meaning |
|---|---|
| Canonical model | source-faithful, normalized representation of the Tableau workbook built in stage 3 |
| Review-gated | an artifact was produced but its meaning is not proven, so it is flagged for a developer |
| Trusted | converted with no open semantic doubt |
| Verified | numerically matched an independent value |
| Tier | `BLOCKER`, `MUST_REVIEW` or `CHECKLIST` |
| Gate | `BLOCKED`, `REVIEW_PENDING` or `CLEAR_FOR_RUNTIME_VALIDATION` |
| Sign-off | an accountable, noted decision that stops an item from gating |
| Parity | agreement between a Tableau value and the migrated value |
| PBIP / TMDL / PBIR | Power BI Project folder format / semantic model text format / report definition format |


---

## 12. Architecture explained through data contracts

### 12.1 Why a canonical intermediate model exists

A Tableau workbook is not a Power BI report definition. A worksheet may describe fields through Tableau-specific captions, internal IDs, pills, datasource references, calculated members, and XML encodings. Translating XML directly into a PBIR visual skips necessary questions: **which data object owns the field, at what grain is a value evaluated, which filters apply, and which chart role does it occupy?**

The pipeline therefore uses separate representations with explicit responsibility:

| Representation | Carries | Must not be assumed to prove |
|---|---|---|
| Source discovery | Input files, worksheet/dashboard inventory, packaged resources | Semantics of an expression |
| Metadata | Field names, formulas, data sources, relationships and parameters | Executable DAX |
| Canonical model | Normalized identities and source relationships | Successful Power BI data loading |
| Knowledge graph | Dependencies between fields, calculations and views | Runtime parity |
| AI plans | Candidate model, DAX and visual mappings, including uncertainties | Approval to emit unsafe bindings |
| Deterministic resolution | Supported/rejected cases, dependency checks and reasons | Desktop rendering |
| Power BI artifact | TMDL and PBIR files and model bindings | Matching Tableau values |
| Audits/reports | What was planned, emitted, checked and left unresolved | User acceptance |

A source field identifier must remain traceable across representations. For instance, two data sources can both contain a column captioned `Amount`; captions alone do not identify a unique semantic field. The source identity, owning table, calculation dependency and aggregation rule are part of its mapping contract.

### 12.2 AI assistance versus deterministic correctness

The AI agents suggest mappings for complex or ambiguous constructs. They are **not** allowed to make correctness true by confidence score. Deterministic components should verify referential integrity, supported visual roles, source bindings and deployability. When evidence is missing, the honest outcome is a review item or unsupported mapping, not a fabricated successful chart.

This also explains why a large AI-generated plan can produce relatively few native visuals: candidate planning, safe promotion, actual PBIR emission and functional verification are four distinct steps.

### 12.3 Field grain and aggregation

A value's meaning depends on the row grain. A row-level price, an order-level total and a customer-level total cannot be interchanged without changing measures. Tableau expressions such as `SUM`, `COUNTD`, `AVG`, `FIXED`, and table calculations require careful mapping of the *grouping keys* and *filter context*. In Power BI, calculated columns run at row context; measures evaluate in a filter context; iterators introduce row context and may require context transition.

Illustrative mapping only (not a promise of drop-in equivalence):

```text
Tableau: SUM([Sales])
Candidate DAX: Total Sales = SUM('Fact'[Sales])
```

The table and column must resolve to the actual generated semantic model. A `FIXED [Customer]` computation is not safely replaced with a global total; it may need a calculated table, iterator or an explicit `CALCULATE` filter-removal strategy depending on data grain and Tableau's filter order. The engine must retain uncertainty when it cannot prove the filter behavior.

### 12.4 Tableau filter order versus DAX context

Tableau data-source, extract, context, dimension, measure and table-calculation filters act at different phases. Power BI page, report, visual, slicer and DAX `CALCULATE` filters follow different rules. Moving a filter into a Power BI visual can change an LOD result even when the formula text appears similar. A translation therefore needs an inventory of each filter, its target and the calculation whose result it changes.

### 12.5 Table calculations are order-dependent

`RUNNING_SUM`, `WINDOW_*`, `RANK`, `INDEX` and related constructs depend on partitioning, addressing, order, and occasionally secondary sort. For example, a running sum by month, resetting per region, is not a grand cumulative total. If partition keys, ordering or dense/sparse rank behavior are unknown, the resolver should hold the translation for review. Merely generating a syntactically valid DAX window expression does not settle this.

### 12.6 Visual construction is more than selecting a chart type

A native visual needs: a supported PBIR visual type; at least one meaningful value or category binding appropriate to its roles; source-resolvable table/field identities; a compatible measure/column type; suitable aggregation and grain; and any necessary sort/filter behavior. Tableau can layer marks or use chart constructs not directly represented by one native Power BI visual. In such cases the output should distinguish **native translated**, **approximation requiring review**, **preview-only**, and **not emitted**. A preview is never counted as a native translated chart.

A binding failure can arise even when the visual agent proposed an appropriate chart: the DAX measure may have been deferred, the model table renamed, the field could be ambiguous, the visual role unsupported, or the final artifact sanitizer may remove an invalid field. Each rejection should carry the originating worksheet and a concrete reason.

### 12.7 Relationships and cardinality

Relationship metadata should include endpoint tables/columns, cardinality expectations, active direction and ambiguity risk. Reproducing a Tableau logical relationship as a physical Power BI relationship without checking the actual data grain may duplicate counts. Multiple join keys, null handling, many-to-many behavior and inactive date relationships require explicit review. A count of created relationships does not prove that the model filters correctly.

### 12.8 Date and parameter semantics

Date truncation, fiscal calendars, week starts, timezone conversion, continuous/discrete dates, relative windows and date filters can change visual results. Tableau parameters may be global typed values used in expressions; Power BI field parameters, what-if parameters, disconnected tables and measures have different behaviors. A generic migration cannot assume that every Tableau parameter becomes a slicer. Its role must be inferred from formula dependencies and interactions.

### 12.9 Artifacts and why both model and report matter

A PBIP is a Power BI Project entry point. Its semantic model defines imported data, columns, measures and relationships; its report defines pages, visual containers, roles and filters. Generating only a valid `.pbip` file without consistent model and report definitions is not a successful visual migration. The final model field names and report bindings must be checked together. Power BI Desktop is still required to establish real rendering and query execution.

### 12.10 Generic design checklist

A proposed feature is generic when it derives required tables, fields, workbook IDs, mapping rules and thresholds from the current input and documented configuration—not from a named benchmark workbook or a remembered output count. Keep examples out of runtime constants. Make unsupported cases visible. Ensure dashboards calculate metrics from the selected run's evidence, not sample values. Preserve the original source data and report rejected assumptions rather than silently substituting defaults.

## 13. Component responsibility and debugging map

Use this table to decide where to investigate a failure. These are conceptual responsibilities; helper modules may participate at more than one step.

| Symptom | First evidence to inspect | Likely component area |
|---|---|---|
| Workbook not discovered | `metadata/discovery.json` and run log | `discovery.py`, `metadata_extractor.py` |
| Field exists in Tableau but not canonical | canonical validation and field identities | `canonical_model_builder.py`, `canonical_validator.py` |
| DAX measure missing | `generation/dax_plan.json`, resolution output | `dax_agent.py`, `dax_review_resolver.py` |
| LOD or period result differs | formula, grain, context and review note | `guarded_lod_candidates.py`, `period_comparison.py`, DAX resolution |
| Visual planned but not generated | visual plan, visual resolution, artifact manifest | `visual_agent.py`, `visual_review_resolver.py`, artifact builder |
| Visual generated but blank | field binding, datatype, model data, filters | `semantic_binding_contract.py`, model/visual generation, Desktop |
| Relationship unexpectedly inflates totals | canonical relationships, model definitions and sampled keys | `data_model_agent.py`, artifact generation |
| PBIP fails to open | artifact validation details, PBIR/TMDL and template | `runtime_safe_artifact_builder.py`, `powerbi_artifact_generator.py` |
| Summary does not match outputs | selected run, workbook paths and artifact manifest | `migration_summary.py`, `scoreboard.py`, `summary_outputs.py` |
| Dashboard says blocked | review list and validation error IDs | `review_gate.py`, `documentation_agent.py`, `artifact_validator.py` |

**Diagnostic example:** If a workbook has 12 source worksheets, 8 visual candidates, 3 accepted mappings and 2 emitted native visuals, there are at least three separate losses to explain: 4 worksheets without candidates, 5 candidates not accepted, and 1 accepted visual not emitted. Do not report only the final total. These numbers are a hypothetical teaching example, not an expected result.

## 14. Maintainability and extension principles

New translators should declare their input evidence, output schema, supported semantics, refusal conditions and test fixture. Preserve one stable source identifier through every stage. Check for ambiguous field names before resolving by caption. Do not lower a review severity simply to increase native visual count. Prefer small deterministic transformations that can be independently validated over large prompt-only assumptions. Integrations should write structured evidence even when an AI call times out or is retried. Logs should report progress and request elapsed time without exposing secrets or raw customer data.

Do not add a test purely to increase test counts. Core tests should exercise semantic behavior and artifact contracts; wider tests should protect uncommon functions and regression boundaries. Functional acceptance still requires representative workbook regeneration and Desktop inspection.

## Consolidated migration CSV reporting

Each completed run writes `output/<run_id>/migration_complete_summary.csv` with one row per workbook plus a `TOTAL` row (summing counts; percentages recomputed from combined numerators and denominators). Each workbook also has `documentation/migration_complete_summary.csv`. For individual calculations and worksheets, see `migration_object_details.csv` at run level or in the workbook's `documentation` folder. These CSVs are UTF-8 with BOM for common spreadsheet applications and derive from the recorded run artifacts, not hardcoded examples.

The summary includes source inventories, native worksheet visual coverage, generated Power BI content, converted/review/not-converted DAX, parity and validation status, open review items, and run-recorded generation attribution. **AI-authored DAX promoted by deterministic Python is counted once as AI-authored and separately flagged as Python-promoted; promotion does not make its author Python.** Missing provenance remains `unrecorded`, so generation counts are not inferred from agent presence or success. Likewise, emitted visuals without author metadata are `visual_authorship_unrecorded`. The `visual_python_promoted_confirmed` and `visual_ai_authored_confirmed` columns remain zero until the pipeline persists explicit, reliable evidence of authorship. These zeros mean *not confirmed*, not *definitely none*.

A `TOTAL` row does not certify that all workbooks passed validation or runtime parity. Use individual workbook rows and `migration_object_details.csv` to resolve blockers. Static validation and parity do not replace Power BI Desktop/runtime verification.
