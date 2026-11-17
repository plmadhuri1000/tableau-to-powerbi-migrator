"""Migration results viewer (Streamlit).

Run from the project folder:
    python -m pip install streamlit pandas openpyxl
    python -m streamlit run app\\results_app.py

Everything shown is read from the run folders in output\\, so the page always matches
the documentation files. Starting a migration from the sidebar runs it in the background.
"""
from __future__ import annotations

import sys
from html import escape
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import report_builder as rb  # noqa: E402
import results_viewer_data as rv  # noqa: E402
import run_control as rc  # noqa: E402
import dashboard_support as ds  # noqa: E402
import dashboard_migration_csv as mc  # noqa: E402
import browser_excel_viewer as be  # noqa: E402
from summary_outputs import GLOSSARY  # noqa: E402

st.set_page_config(
    page_title="Migration Intelligence | Tableau to Power BI", page_icon=":bar_chart:",
    layout="wide", initial_sidebar_state="expanded",
)

# Light presentation styling complements .streamlit/config.toml.
# Report calculations, status classification, and all interactive behavior remain unchanged.
st.markdown("""<style>
:root { --mi-border: #DCE4EB; --mi-accent: #176B83; --mi-fg: #172B3A; }
.block-container { padding-top: 1.5rem; padding-bottom: 3rem; max-width: 1480px; }
h1, h2, h3 { letter-spacing: -.02em; color: var(--mi-fg); }
h1 { font-size: clamp(1.9rem, 2.8vw, 2.55rem) !important; font-weight: 740 !important; }
h2 { font-weight: 670 !important; }
h3 { font-weight: 620 !important; }
[data-testid="stMetric"] {
    padding: 1.05rem 1.15rem;
    background: #FFFFFF;
    border: 1px solid var(--mi-border);
    border-radius: 12px;
    min-height: 118px;
    box-shadow: 0 1px 3px rgba(17, 45, 65, .035);
}
[data-testid="stMetricLabel"] { color: #4C6071; font-size: .88rem; font-weight: 600; }
[data-testid="stMetricValue"] { color: var(--mi-fg); letter-spacing: -.035em; line-height: 1.2; }
[data-testid="stMetricDelta"] { font-size: .83rem; }
[data-testid="stTabs"] { margin-top: .75rem; }
[data-testid="stTabs"] [role="tablist"] { gap: .25rem; border-bottom: 1px solid var(--mi-border); }
[data-testid="stTabs"] [role="tab"] {
    color: #526779; border-radius: 8px 8px 0 0;
    padding: .58rem .85rem; font-weight: 550;
}
[data-testid="stTabs"] [role="tab"][aria-selected="true"] {
    color: #125B75; background: #EAF3F7;
}
[data-testid="stExpander"] { border: 1px solid var(--mi-border); border-radius: 10px; }
[data-testid="stDataFrame"] { border-radius: 10px; }
[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] h2,
[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] h3 { color: #22394A; }
[data-testid="stCaptionContainer"] { color: #597082; }
@media (max-width: 900px) {
    .block-container { padding-top: .9rem; }
    [data-testid="stMetric"] { padding: .85rem; min-height: 100px; }
    [data-testid="stTabs"] [role="tab"] { padding: .5rem .55rem; }
}
</style>""", unsafe_allow_html=True)

BANNER = {
    "BLOCKED": st.error,
    "REVIEW_PENDING": st.warning,
    "READY": st.success,
}


def show_table(frame, column_config=None) -> None:
    """Full-width table that works on any Streamlit version."""
    kwargs = {"hide_index": True}
    if column_config:
        kwargs["column_config"] = column_config
    try:
        st.dataframe(frame, width="stretch", **kwargs)
    except TypeError:
        try:
            st.dataframe(frame, use_container_width=True, **kwargs)
        except TypeError:
            st.dataframe(frame, **kwargs)


def card():
    """A bordered container where the Streamlit version supports it, a plain container otherwise."""
    try:
        return st.container(border=True)
    except TypeError:
        return st.container()


def pct_column(label: str):
    try:
        return st.column_config.ProgressColumn(label, min_value=0, max_value=100, format="%.1f%%")
    except AttributeError:
        return None


@st.cache_data(ttl=30, show_spinner=False)
def cached_portfolio(run_dir: str):
    return rv.portfolio(run_dir)


@st.cache_data(ttl=30, show_spinner=False)
def cached_overview(run_dir: str, workbook: str):
    return rv.workbook_overview(run_dir, workbook)


# A report link opens this application in a NEW tab. Its workbook is read from the
# exact XLSX generated for pre-migration analysis, not from tab-local session state.
_report_token = st.query_params.get("pre_report")
if _report_token is not None:
    st.title("Pre-Migration Excel Report")
    st.caption("Read-only browser viewer · Local report · No Excel installation or cloud upload")
    try:
        _report_name, _xlsx_bytes, _report_sheets = be.load_report(ROOT, _report_token)
    except (ValueError, FileNotFoundError, OSError, KeyError) as _error:
        st.error(str(_error))
        st.stop()
    st.subheader(_report_name)
    st.download_button(
        "Download original Excel (.xlsx)", data=_xlsx_bytes,
        file_name=f"{Path(_report_name).stem}_Pre_Migration_Analysis.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        key="browser_report_download",
    )
    _sheet_tabs = st.tabs(list(_report_sheets))
    for _tab, (_sheet_title, (_headers, _rows)) in zip(_sheet_tabs, _report_sheets.items()):
        with _tab:
            st.caption(f"{_sheet_title} · {len(_rows):,} record(s)")
            if _rows:
                show_table(pd.DataFrame(_rows, columns=_headers))
            else:
                st.info("This report sheet has no data rows.")
    st.stop()

# ---------------------------------------------------------------- sidebar: explicit workbook selection
st.sidebar.header("Select Tableau workbooks")
current = rc.status(ROOT)
is_running = current["state"] == "RUNNING"
if "selected_workbooks" not in st.session_state:
    st.session_state["selected_workbooks"] = []
uploaded_files = st.sidebar.file_uploader(
    "Choose Tableau workbooks", type=["twb", "twbx"], accept_multiple_files=True,
    disabled=is_running, key=f"upload_{st.session_state.get('uploader_generation', 0)}",
    help="Choose workbooks, then click Add selected workbooks. Previous input files are not selected automatically.",
)
if st.sidebar.button("Add selected workbooks", disabled=is_running or not uploaded_files):
    selected = list(st.session_state["selected_workbooks"])
    for uploaded in uploaded_files or []:
        try:
            name = ds.safe_upload_name(uploaded.name)
            result = ds.stage_upload(ROOT / "input", name, uploaded.getvalue())
            if result == "conflict":
                st.sidebar.warning(f"{name} has different content in input/. Remove or rename the old file first.")
                continue
            if name not in selected:
                selected.append(name)
        except (OSError, ValueError) as error:
            st.sidebar.error(f"Cannot add {uploaded.name}: {error}")
    st.session_state["selected_workbooks"] = selected
    st.session_state["uploader_generation"] = st.session_state.get("uploader_generation", 0) + 1
    st.rerun()

inputs = [name for name in st.session_state["selected_workbooks"]
          if (ROOT / "input" / name).is_file() and Path(name).suffix.lower() in {".twb", ".twbx"}]
st.session_state["selected_workbooks"] = inputs
st.sidebar.caption(f"Selected for this session: {len(inputs)} workbook(s)")
if inputs:
    for name in inputs:
        st.sidebar.write(f"• {name}")
    if st.sidebar.button("Clear selection", disabled=is_running,
                         help="Deselect workbooks without deleting the source files"):
        st.session_state["selected_workbooks"] = []
        st.session_state["pre_analysis_results"] = {}
        st.session_state["pre_analysis_failures"] = {}
        st.rerun()

st.sidebar.header("Pre-Migration Analysis")
if inputs and not is_running:
    pre_target = st.sidebar.selectbox(
        "Workbook to analyze", inputs, key="pre_analysis_target",
        help="Choose one of the workbooks you explicitly uploaded and added.",
    )
    pre_single = st.sidebar.button("Analyze chosen workbook", key="pre_single")
    pre_all = st.sidebar.button("Analyze all selected workbooks", key="pre_all")
    if pre_single or pre_all:
        import pre_analysis_report as pre
        chosen = inputs if pre_all else [pre_target]
        results = dict(st.session_state.get("pre_analysis_results", {}))
        failures = dict(st.session_state.get("pre_analysis_failures", {}))
        with st.spinner(f"Analyzing {len(chosen)} selected workbook(s); migration is not running..."):
            for filename in chosen:
                try:
                    source = ROOT / "input" / filename
                    sheets = pre.analyze(source)
                    excel_bytes = pre.to_excel(sheets)
                    report_token = be.publish_report(ROOT, filename, excel_bytes)
                    results[filename] = {"sheets": sheets, "excel": excel_bytes,
                                         "report_token": report_token,
                                         "source_size": source.stat().st_size,
                                         "source_mtime_ns": source.stat().st_mtime_ns}
                    failures.pop(filename, None)
                except Exception as error:
                    failures[filename] = str(error)
                    results.pop(filename, None)
        st.session_state["pre_analysis_results"] = results
        st.session_state["pre_analysis_failures"] = failures
        st.session_state["show_pre_analysis"] = True
else:
    st.sidebar.caption("Select workbooks first." if not inputs else "Unavailable while migration runs.")

# Never show an earlier report if its staged source file has since been replaced.
for _filename, _data in list(st.session_state.get("pre_analysis_results", {}).items()):
    _source = ROOT / "input" / _filename
    if (not _source.is_file() or _data.get("source_size") != _source.stat().st_size
            or _data.get("source_mtime_ns") != _source.stat().st_mtime_ns):
        st.session_state["pre_analysis_results"].pop(_filename, None)

pre_results = {name: data for name, data in st.session_state.get("pre_analysis_results", {}).items() if name in inputs}
pre_failures = {name: msg for name, msg in st.session_state.get("pre_analysis_failures", {}).items() if name in inputs}

st.sidebar.header("Run migration")
st.sidebar.caption(f"Selected workbooks: {len(inputs)}. Only selected files will be processed.")
st.sidebar.write(f"**Process status:** {current['state']}")
if current["state"] == "RUNNING":
    st.sidebar.info(f"Running since {current.get('started_at')}. Results appear here when it finishes.")
    with st.sidebar.expander("Live log", expanded=True):
        st.code(rc.read_log_tail(current.get("log", ""), 60) or "(waiting for output)")
    if current.get("stop_file") and Path(current["stop_file"]).exists():
        st.sidebar.warning("End requested. The current workbook will finish before stopping.")
    elif current.get("stop_file"):
        if st.sidebar.button("End Migration", type="secondary", help="Stop before starting another workbook; do not interrupt the current workbook or its AI request."):
            try:
                rc.request_end(ROOT)
                st.rerun()
            except (RuntimeError, OSError) as error:
                st.sidebar.error(str(error))
    if st.sidebar.button("Refresh status"):
        st.rerun()
else:
    if current["state"] in {"SUCCEEDED", "FAILED", "INTERRUPTED", "CANCELLED", "FINISHED"}:
        if current["state"] == "SUCCEEDED":
            st.sidebar.success("Migration pipeline completed. Review each workbook’s translation outcomes below.")
        elif current["state"] == "FINISHED":
            st.sidebar.warning("Legacy run finished; the process exit code was not recorded.")
        elif current["state"] == "CANCELLED":
            st.sidebar.warning("Migration ended at a workbook boundary. Completed workbooks remain available; resume unfinished workbooks below.")
        else:
            st.sidebar.error(f"Last run: {current['state']}. Check the run log.")
        if current.get("exit_code") is not None:
            st.sidebar.caption(f"Process exit code: {current['exit_code']}")
        with st.sidebar.expander("Last run log"):
            st.code(rc.read_log_tail(current.get("log", ""), 60))
    if current["state"] in {"CANCELLED", "INTERRUPTED", "FAILED"} and current.get("result_path"):
        previous = rc.active_run_manifest(ROOT, current)
        if previous:
            from migration_lifecycle import unfinished_workbooks, resume_manifest
            previous_dir = Path(current["resume_run"]) if current.get("resume_run") else None
            for item in ((ROOT / "output").glob("*/run_manifest.json") if previous_dir is None else []):
                if item.is_file():
                    try:
                        import json
                        if json.loads(item.read_text(encoding="utf-8")).get("started_at") == previous.get("started_at"):
                            previous_dir = item.parent
                            break
                    except (OSError, ValueError):
                        pass
            if previous_dir and st.sidebar.button("Resume Migration", help="Skip completed workbooks and restart unfinished workbooks from stage one"):
                try:
                    rc.start(ROOT, resume_run=previous_dir)
                    st.rerun()
                except (RuntimeError, OSError) as error:
                    st.sidebar.error(str(error))
    if not inputs:
        st.sidebar.warning("Choose and add Tableau workbooks first.")
    elif st.sidebar.button("Start migration", type="primary"):
        try:
            rc.start(ROOT, selected_workbooks=inputs)
            st.rerun()
        except RuntimeError as error:
            st.sidebar.error(str(error))
        except OSError as error:
            st.sidebar.error(f"Could not start the run: {error}")

if is_running:
    log_text = rc.read_log_tail(current.get("log", ""), 400)
    manifest = rc.active_run_manifest(ROOT, current)
    expected_workbooks = len(inputs)
    if manifest:
        expected_workbooks = max(expected_workbooks, len(manifest.get("inputs") or []))
    progress = rb.multi_workbook_progress(log_text, expected_workbooks, manifest)
    st.subheader("Migration in progress")
    st.write(f"**Workbook {progress['workbook_number']} of {progress['workbook_total']}**"
             + (f" — {progress['workbook_name']}" if progress['workbook_name'] else ""))
    st.progress(progress["completed"] / progress["total"],
                text=f"Overall progress: {progress['completed']} of {progress['total']} stage units completed")
    if progress["current"]:
        st.write(f"Current workbook — Stage {progress['current']} of 20: {progress['current_name']}")
    else:
        st.write(progress["current_name"])
    st.caption("A workbook reaching its last stage does not finish the complete run. "
               "Completion is confirmed only after all workbooks finish and the process exits.")
    recent = rb.parse_progress(log_text)
    st.write(recent["latest_activity"] or "Working. Refresh to see the latest completed step.")
    if manifest:
        with st.expander("Workbook progress"):
            rows = []
            for name, record in (manifest.get("workbooks") or {}).items():
                active_stage = record.get("current_stage") or {}
                rows.append({"workbook": name, "status": record.get("status", "UNKNOWN"),
                             "stage": active_stage.get("name") or "—",
                             "completed stages": len(record.get("completed_stages") or [])})
            show_table(pd.DataFrame(rows))
    with st.expander("Live log (last lines)"):
        st.code(rc.read_log_tail(current.get("log", ""), 60) or "(waiting for output)")
    if st.button("Refresh progress"):
        st.rerun()
    st.stop()

# ---------------------------------------------------------------- choose a run
output_dir = ROOT / "output"
runs = rv.list_runs(output_dir)
st.title("Migration Intelligence")
st.caption("Tableau → Power BI  /  Workbook translation • Native visuals • Attribution • Verification  |  Metrics come from recorded run outputs.")
if pre_results or pre_failures:
    st.subheader("Pre-Migration Analysis")
    st.caption("Read-only Tableau analysis. No DAX, PBIP or Power BI runtime validation has been performed.")
    if pre_failures:
        for filename, reason in pre_failures.items():
            st.error(f"{filename}: {reason}")
    if pre_results:
        pre_name = st.selectbox("Analyzed workbook", list(pre_results), key="pre_dashboard_workbook")
        pre_data = pre_results[pre_name]
        overview = pre_data["sheets"].get("Workbook Overview", [])
        count_rows = pre_data["sheets"].get("Count Summary", [])
        metrics = {row.get("Metric"): row.get("Count") for row in count_rows}
        metric_names = ["Worksheets", "Dashboards", "Data Sources", "Calculations", "Parameters", "Relationships"]
        cols = st.columns(3)
        for index, metric in enumerate(metric_names):
            cols[index % 3].metric(metric, metrics.get(metric, "Not reported"))
        # Show useful workbook content here; leave numeric counts to the cards
        # and raw metadata to the report sheets, avoiding repeated commentary.
        if overview:
            st.markdown("**Workbook contents**")
            for area in ("Worksheets", "Dashboards", "Data sources", "Parameters"):
                item = next((r for r in overview if r.get("Area") == area), None)
                if item:
                    st.write(f"**{area}:** {item.get('Description', '')}")
        with st.expander("Additional inventory counts"):
            show_table(pd.DataFrame(count_rows))
        tabs = st.tabs(["Sheets & Dashboards", "Data & Calculations", "Dependencies & Validation", "Complexity & Notes"])
        sections = [
            ["Worksheet Details", "Dashboard Details", "Dashboard Visuals"],
            ["Data Sources", "Metadata Analysis", "Calculation Analysis", "Parameters Filters"],
            ["Relationship Analysis", "Dependency Graph", "Validation Results"],
            ["Complexity Risks", "Important Notes", "Parser Inventory"],
        ]
        for tab, names in zip(tabs, sections):
            with tab:
                for sheet_name in names:
                    with st.expander(sheet_name, expanded=(sheet_name in {"Worksheet Details", "Dashboard Details", "Important Notes"})):
                        rows = pre_data["sheets"].get(sheet_name, [])
                        if rows:
                            show_table(pd.DataFrame(rows))
                        else:
                            st.caption("No records reported by the source parser for this category.")
        st.markdown("### Full Excel report")
        st.caption("View the complete report in a new browser tab. Download the Excel file only if needed.")
        # Relative URL works for a local Streamlit instance, including custom ports.
        # Token references a locally generated report, not an arbitrary file path.
        _report_url = f"?pre_report={pre_data['report_token']}"
        st.markdown(
            f'<a href="{escape(_report_url, quote=True)}" target="_blank" rel="noopener noreferrer" '
            'style="display:inline-block;background:#176B83;color:white;padding:0.68rem 1.1rem;'
            'border-radius:0.5rem;font-weight:650;text-decoration:none">'
            'Open Excel Report in Browser ↗</a>',
            unsafe_allow_html=True,
        )
        st.download_button(
            "Download this workbook's Excel report (.xlsx) (optional)",
            data=pre_data["excel"],
            file_name=f"{Path(pre_name).stem}_Pre_Migration_Analysis.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            key=f"download_pre_dashboard_{pre_name}",
        )
    st.divider()
if not runs:
    st.info("No migration has been run yet.")
    st.write("**How to use this page**")
    st.write("1. Upload the required .twb/.twbx files, then click **Add selected workbooks**.")
    st.write("2. Choose a workbook and click **Analyze chosen workbook**, or analyze all selected workbooks.")
    st.write("3. Click **Open Excel Report in Browser** for a new tab with all report sheets. Downloading is optional.")
    st.write("4. When ready, press **Start migration**. The steps appear here while it runs.")
    st.write("5. When it finishes, open Overview and Translation Summary to inspect the results.")
    st.stop()

run = st.sidebar.selectbox("Run", runs)
run_dir = output_dir / run
workbooks = rv.list_workbooks(run_dir)
st.caption(f"Selected run: {run}  ·  {len(workbooks)} workbook(s) with recorded summaries")
if not workbooks:
    st.warning("This run has no workbook summaries yet.")
    st.stop()

# ---------------------------------------------------------------- results: concise translation-first dashboard
st.subheader("Translation overview")
portfolio_rows = cached_portfolio(str(run_dir))
selected = st.selectbox("Workbook", workbooks, index=0)
st.caption("All results below refer only to the selected workbook. Choose another workbook to view its own details.")

book = cached_overview(str(run_dir), selected)
artifact = ds.visual_artifact_health(run_dir / selected)
rows = ds.translation_worksheet_rows(book, artifact)
counts = ds.translation_totals(rows)
calc = ds.calculation_coverage(book)
parity = ds.parity_evidence(run_dir / selected)
validation = ds.deployment_evidence(run_dir / selected)

pages = st.tabs(["Overview", "Translation Summary", "Migration Details", "Verification", "Downloads"])

with pages[0]:
    st.subheader(f"Workbook translation — {selected}")
    overview_table = pd.DataFrame([
        {"Metric": "Source worksheets", "Recorded value": counts["total"]},
        {"Metric": "Native worksheet visuals translated", "Recorded value": counts["translated"]},
        {"Metric": "Review-only worksheet outcomes", "Recorded value": counts["review"]},
        {"Metric": "Not translated", "Recorded value": counts["not_translated"]},
        {"Metric": "Not verified", "Recorded value": counts["not_verified"]},
        {"Metric": "Calculated fields identified", "Recorded value": calc["total"]},
        {"Metric": "Calculated fields generated", "Recorded value": calc["created"]},
        {"Metric": "Calculated fields not generated", "Recorded value": calc["not_created"]},
        {"Metric": "Calculated fields unclassified", "Recorded value": calc["unclassified"]},
    ])
    show_table(overview_table)
    if counts["total"] and not counts["not_verified"]:
        st.progress(counts["translated"] / counts["total"],
                    text=f"Native worksheet coverage: {counts['translated']} / {counts['total']} ({counts['translated'] / counts['total']:.1%})")
    elif counts["not_verified"]:
        st.info("Some worksheet outcomes lack verified PBIR evidence; coverage is not presented as complete.")
    st.caption("Native visual creation is different from numerical or Power BI Desktop runtime verification.")

with pages[1]:
    st.subheader(f"Translation Summary — {selected}")
    st.caption("Individual worksheet outcomes for this workbook only; preview and suppressed outputs are not counted as native visuals.")
    details = pd.DataFrame(rows, columns=["Worksheet", "Translation status", "Power BI visual", "Reason"])
    selected_status = st.selectbox("Translation status", ["All", "Translated", "Review required",
                                                          "Not translated", "Not verified"], key="translation_filter")
    if selected_status != "All":
        details = details[details["Translation status"] == selected_status]
    if details.empty:
        st.info("No worksheet results in this category.")
    else:
        show_table(details)
    st.download_button("Download this workbook's translation summary (CSV)",
                       data=pd.DataFrame(rows).to_csv(index=False).encode("utf-8-sig"),
                       file_name=f"{selected}_translation_summary.csv", mime="text/csv")

with pages[2]:
    st.subheader(f"Complete migration details — {selected}")
    st.caption("All tables describe this workbook only. Unrecorded metrics remain unavailable instead of being estimated. "
               "AI-authored DAX promoted by Python remains AI-authored.")
    complete_path, detail_path = mc.run_csv_paths(run_dir)
    records = mc.read_records(complete_path)
    workbook_records = mc.workbook_records(records)
    recorded = next((r for r in workbook_records if r.get("workbook") == selected), None)

    if recorded is None:
        st.info("No matching comprehensive CSV record was found for this workbook in the selected run. "
                "A new migration creates its workbook-specific summary automatically.")
    else:
        groups = [
            ("Source Tableau inventory", [
                ("Source file", "source_file"), ("Worksheets", "tableau_worksheets"),
                ("Dashboards", "tableau_dashboards"), ("Data sources", "tableau_data_sources"),
                ("Physical tables", "tableau_physical_tables"), ("Relationships", "tableau_relationships"),
                ("Calculated fields", "tableau_calculations"), ("Parameters", "tableau_parameters")]),
            ("Power BI translation outcomes", [
                ("Translation status", "migration_status"), ("Native worksheet visuals", "powerbi_native_worksheet_visuals"),
                ("Native worksheet coverage (%)", "native_worksheet_coverage_pct"),
                ("Review-only previews", "powerbi_review_only_previews"),
                ("Suppressed worksheets", "powerbi_suppressed_worksheets"),
                ("Unaccounted worksheets", "powerbi_unaccounted_worksheets"),
                ("Pages generated", "powerbi_pages"), ("All generated visuals", "powerbi_total_visuals"),
                ("Measures", "powerbi_measures"), ("Calculated columns", "powerbi_calculated_columns")]),
            ("DAX conversion and generation origin", [
                ("DAX converted", "dax_converted"), ("DAX requires review", "dax_requires_review"),
                ("DAX not converted", "dax_not_converted"),
                ("AI-authored DAX confirmed", "dax_ai_authored_confirmed"),
                ("AI-authored DAX promoted by Python", "dax_ai_authored_python_promoted"),
                ("Python-authored DAX confirmed", "dax_python_authored_confirmed"),
                ("DAX authorship unrecorded", "dax_authorship_unrecorded")]),
            ("Visual generation origin", [
                ("AI-authored visuals confirmed", "visual_ai_authored_confirmed"),
                ("Python visual promotions confirmed", "visual_python_promoted_confirmed"),
                ("Visual authorship unrecorded", "visual_authorship_unrecorded")]),
            ("Technical verification and review", [
                ("Artifact validation", "artifact_validation_status"),
                ("Artifact errors", "artifact_errors"), ("Artifact warnings", "artifact_warnings"),
                ("Static calculation mismatches", "static_calculation_mismatches"),
                ("Static data mismatches", "static_data_mismatches"),
                ("Runtime parity checked", "runtime_parity_checked"),
                ("Runtime calculations matched", "runtime_calculations_matched"),
                ("Open review items", "open_review_items"), ("Review reasons", "review_reasons"),
                ("Source evidence status", "source_evidence_status")]),
        ]
        for heading, fields in groups:
            st.markdown(f"**{heading}**")
            show_table(pd.DataFrame([{
                "Metric": label,
                "Recorded value": recorded.get(key) if str(recorded.get(key, "")).strip() else "Not recorded",
            } for label, key in fields]))
        consistent, message = mc.provenance_consistency(recorded)
        if consistent is False:
            st.error(message)
        else:
            st.caption(message)
        st.caption("Python promotion means an AI-authored item was subsequently validated/promoted, "
                   "not that Python independently authored it. A visual promotion does not prove original authorship.")
        st.download_button("Download this workbook's migration summary (CSV)",
                           data=mc.records_as_csv([recorded]), file_name=f"{selected}_migration_summary.csv",
                           mime="text/csv", key="workbook_migration_csv")
    st.markdown("**Object-level migration details**")
    raw_details = mc.read_records(detail_path)
    objects = pd.DataFrame(raw_details)
    objects = objects[objects["workbook"] == selected].copy() if "workbook" in objects else objects.iloc[0:0]
    if objects.empty:
        st.info("Object-level evidence is not available for this workbook in the selected run.")
    else:
        types = sorted(objects["object_type"].dropna().unique().tolist()) if "object_type" in objects else []
        chosen_type = st.selectbox("Object type", ["All", *types], key="object_filter")
        visible = objects if chosen_type == "All" else objects[objects["object_type"] == chosen_type]
        if visible.empty:
            st.info("No objects match the selected filter.")
        else:
            show_table(visible)
        st.download_button("Download this workbook's object details (CSV)",
                           data=objects.to_csv(index=False).encode("utf-8-sig"),
                           file_name=f"{selected}_migration_objects.csv", mime="text/csv", key="object_details_csv")

with pages[3]:
    st.subheader("Verification")
    if parity["available"]:
        cols = st.columns(4)
        cols[0].metric("Calculation checks", parity["calculation_checks"])
        cols[1].metric("Confirmed", parity["confirmed"])
        cols[2].metric("Review required", parity["review_required"])
        cols[3].metric("Mismatches", parity["mismatches"])
        st.write("**Power BI Desktop runtime comparison:** " +
                 ("Recorded" if parity["runtime_checked"] else "Not performed"))
        st.caption("Static checks do not prove that Power BI values match Tableau in every filter context.")
    else:
        st.warning("Numerical parity evidence is unavailable; correctness cannot be confirmed.")
    if validation["available"]:
        st.write(f"**PBIP validation:** {validation['status']} — "
                 f"{validation['errors']} errors, {validation['warnings']} warnings.")
        if validation["critical_issues"]:
            with st.expander("Critical validation details"):
                show_table(pd.DataFrame(validation["critical_issues"]))
    else:
        st.warning("Artifact validation evidence is unavailable.")

with pages[4]:
    st.subheader("Downloads")
    st.download_button("Download selected workbook translation outcomes (CSV)",
                       data=pd.DataFrame(rows).to_csv(index=False).encode("utf-8-sig"),
                       file_name=f"{selected}_translation_outcomes.csv", mime="text/csv")
    folder = Path(book["documentation_dir"])
    for filename, label, mimetype in [
        ("workbook_summary.xlsx", "Download workbook summary (Excel)",
         "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
        ("summary.md", "Download migration summary (Markdown)", "text/markdown"),
    ]:
        path = folder / filename
        if path.is_file():
            st.download_button(label, data=path.read_bytes(), file_name=f"{selected}_{filename}", type="secondary",
                               mime=mimetype)
    st.caption("Downloads are generated from the selected run; older unavailable files are omitted.")
