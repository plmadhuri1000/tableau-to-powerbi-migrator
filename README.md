# Tableau to Power BI Migration Accelerator

A **generic, AI-assisted migration accelerator** that analyzes Tableau `.twb` / `.twbx` workbooks and produces inspectable **Power BI Project (`.pbip`)** artifacts, a text-based semantic model, native report definitions where supportable, and explicit migration/verification evidence. It is a **developer-assisted migration baseline**, not a claim of automatic Tableau/Power BI equivalence.

## What it does

1. Extracts Tableau workbook metadata, fields, calculations, relationships, dashboards, sheets, and packaged data when available.
2. Builds a source-faithful canonical representation and dependency graph; validates the evidence.
3. Uses a selected AI provider (Gemini or GitHub Copilot) to propose data-model, DAX, and visual mappings.
4. Applies deterministic review and binding rules that may accept, defer, or reject proposals.
5. Materializes available source data and writes a Power BI semantic model and report project.
6. Produces a workbook-by-workbook **Translation Summary**, explicit limitations, review actions, static checks, and optional runtime parity instructions.

**Not guaranteed:** 100% native visual conversion, mathematical equivalence of all Tableau expressions, availability of live/external sources, identical interactivity, automatic PBIX creation, Power BI Desktop runtime validation, or publication to the Power BI service.

## Run locally — Windows / VS Code

Requirements: a compatible Python environment, access to the selected AI provider, and **Power BI Desktop** for final runtime verification. Use a dedicated environment.

For a local Windows launch without creating a virtual environment:

1. Double-click `SETUP_WINDOWS.bat` **once** to install dependencies into your existing Python installation.
2. Double-click `START_ACCELERATOR.bat` to open the local Streamlit dashboard.
3. Keep the console window open. Press Ctrl+C to stop Streamlit.

The setup requires Python and internet access for package downloads. Installing packages
into the existing Python environment may affect other projects. The project ZIP excludes
installed packages, `.venv`, previous input workbooks and generated outputs.

Equivalent manual commands:

```powershell
python -m pip install -r requirements.txt streamlit pandas openpyxl
python -m streamlit run app/results_app.py
```

Choose **one** provider and configure credentials in the same shell that starts the application:

```powershell
# Gemini example (substitute your own secret; never commit secrets)
$env:TABLEAU_MIGRATION_AI_PROVIDER = 'gemini'
$env:GEMINI_API_KEY = '<your-key>'
# Optional: pin a compatible model approved for your account
$env:TABLEAU_MIGRATION_AI_MODEL = '<model-id>'
```

The default provider is GitHub Copilot. It requires a supported and authenticated Copilot SDK environment; `TABLEAU_MIGRATION_COPILOT_HOME` can specify its auth/home directory. Authentication and model availability depend on your environment.

1. Place only the workbooks you want processed in `input/` (`.twb` or `.twbx`), or upload through Streamlit.
2. Start the dashboard: `python -m streamlit run app/results_app.py`.
3. Choose **Start migration** in the sidebar. To run without the dashboard: `python -m src.main`.
4. Inspect the newly created `output/<timestamp>/` and its workbook-level documentation.
5. Open the generated `.pbip` in Power BI Desktop; refresh the model if required, then review visuals, data, DAX, relationships, and parity.

A successful Python process or a structurally valid PBIP does **not** establish that the report matches Tableau. Do not treat `BLOCKED`, `REVIEW_PENDING`, or absent parity evidence as a production approval.

## Documentation map

| Read | Audience / question answered |
|---|---|
| [`START_HERE.txt`](START_HERE.txt) | First-time operator: exact sequence, common errors |
| [`docs/PROJECT_DOCUMENTATION.md`](docs/PROJECT_DOCUMENTATION.md) | Developer/architect: concepts, components, 20 pipeline stages, semantic rules, examples and contracts |
| [`docs/ACCELERATOR_WORKFLOW.md`](docs/ACCELERATOR_WORKFLOW.md) | Operator/reviewer: from intake to release decision; evidence and handoff |
| [`docs/DASHBOARD_GUIDE.md`](docs/DASHBOARD_GUIDE.md) | Dashboard user: controls, dynamic metrics and interpretation |
| [`docs/VALIDATION_SCOPE.md`](docs/VALIDATION_SCOPE.md) | Reviewer/QA: coverage definitions, validation levels, parity, acceptance gates and limitations |

Documentation is deliberately **generic**: no workbook names, field names, client-specific results, assumed coverage targets, or historical release claims are embedded as migration facts. Actual outcomes are derived from each generated run's files.

## Project directories

| Path | Role |
|---|---|
| `src/` | Source discovery, canonical mapping, AI adapters and agents, resolvers, materialization, PBIP generation, audits and reports |
| `app/` | Streamlit **Translation Summary** dashboard |
| `Templates/` | Starter PBIP skeleton used by the generator |
| `input/` | Local staging; empty in the distribution |
| `output/` | Timestamped run artifacts; may contain confidential source data; empty in the distribution |
| `tests/` | Test fixtures and regression checks |
| `scripts/run_tests.py` | Focused or full regression runner |
| `docs/` | Stable project and operator documentation |

## Tests and verification

```powershell
python -m pip install -r requirements-dev.txt
python scripts/run_tests.py           # focused migration-critical regression suite
python scripts/run_tests.py --full    # wider regression suite
```

Automated test counts may vary by Python version, installed dependencies, or collection configuration. A passing suite is **not** proof of real workbook conversion, runtime DAX parity, or Power BI Desktop rendering. Validate real output with [`docs/VALIDATION_SCOPE.md`](docs/VALIDATION_SCOPE.md).

## Data handling

Treat `.twbx` archives, extracted data, AI requests, logs, `input/`, and `output/` as potentially confidential. Do not commit keys or customer files. Ensure the configured AI provider and source-data handling meet your organization's policies. Inspect and restrict access to generated artifacts before sharing.


## Reading path for detailed concepts

Start with `START_HERE.txt` for an operating walkthrough, then `docs/PROJECT_DOCUMENTATION.md` for the canonical model, AI-versus-deterministic responsibilities, Tableau/DAX calculation context and visual field bindings. Follow `docs/ACCELERATOR_WORKFLOW.md` to understand decision points, failure recovery and release handoff. Use `docs/DASHBOARD_GUIDE.md` for dynamic metric definitions and `docs/VALIDATION_SCOPE.md` to separate generated, statically validated and Desktop-verified outcomes.

**Guiding principle:** a migration is an evidence chain, not a single pass/fail number. Every count and review action must be computed from the current workbook/run; tutorial examples must not become runtime values.

### Comprehensive CSV reports

After processing a run, open `output/<run_id>/migration_complete_summary.csv` for the workbook-by-workbook status and combined totals. Open `output/<run_id>/migration_object_details.csv` for per-calculation and per-worksheet statuses. Equivalent reports are also written to each workbook's `documentation` folder. AI-authored DAX and deterministic Python promotion are reported separately without double-counting; unrecorded authorship is not guessed. Run results, not workbook-specific constants, determine every count.

### Migration lifecycle controls

The Streamlit sidebar supports **Start migration**, **End Migration** and **Resume Migration**. End Migration safely requests a stop **between workbooks**, preserving the current workbook execution until it finishes. Resume validates the original input filenames and SHA-256 content checksums, skips completed workbooks and reruns only unfinished workbook(s) from stage one. It does not resume an AI request or individual stage. See `docs/DASHBOARD_GUIDE.md` for details and limitations.

## Optional pre-migration analysis in Streamlit

The dashboard does not automatically enroll files already staged in `input/`.
Upload the workbooks needed for this session, press **Add selected workbooks**,
select a workbook under **Pre-Migration Analysis**, and press **Analyze chosen
workbook** (or **Analyze all selected workbooks**). On the main page, review
the workbook overview and the detailed tabs. The **Excel-style report viewer**
lets you select and read every Excel worksheet directly in Streamlit. Download
**one Excel report for each workbook** using its own download button.
For local browser viewing without desktop Excel, click **Open Excel Report in Browser**
after pre-migration analysis. The new tab displays each sheet from the generated
XLSX file directly; no upload, online account, or deployment setup is required.
Download Excel remains available as an optional action.

## Deployment

Deployment packaging and Windows one-click installation are deferred. Use the direct Streamlit command shown above for local development and demos. The migration engine and Power BI project generation are independent of deployment.
