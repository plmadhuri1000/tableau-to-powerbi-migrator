"""Pipeline orchestrator.

Runs the 20 migration stages for every .twb / .twbx in ``input/``, writes the run folder
under ``output/<timestamp>/`` with the run manifest, and finishes with the scoreboard and a
migration summary per workbook.

Usage::

    python src/main.py [--open-powerbi]
"""

import argparse
import os

from collections import Counter



from datetime import datetime



from pathlib import Path



import json

import subprocess

import sys







from discovery import discover_file



from metadata_extractor import extract



from canonical_model_builder import build_canonical_model



from canonical_validator import validate_canonical_model



from knowledge_graph_builder import (
    build_knowledge_graph,
    quality_allows_downstream,
)



from complexity_assessment import assess_complexity



from ai_assessment import analyze_complexity_with_ai



from ai_client import (
    call_copilot,
    get_ai_provenance_summary,
    reset_ai_provenance,
)



from data_model_agent import plan_data_model_with_ai
from process_utils import no_window_kwargs



from dax_agent import generate_dax_with_ai



from visual_agent import plan_visuals_with_ai
from run_manifest import RunManifest
from migration_lifecycle import stop_requested, resume_manifest, unfinished_workbooks











PROJECT_ROOT = Path(__file__).resolve().parent.parent



INPUT_DIR = PROJECT_ROOT / "input"



OUTPUT_ROOT = PROJECT_ROOT / "output"

TOTAL_STAGES = 20

_ACTIVE_RUN_MANIFEST = None
_ACTIVE_WORKBOOK_NAME = None











def create_run_folder():



    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")







    run_folder = OUTPUT_ROOT / timestamp







    run_folder.mkdir(



        parents=True,



        exist_ok=True,



    )







    return run_folder











def create_stage_folder(



    workbook_folder,



    stage_name,



):



    stage_folder = (



        workbook_folder



        / stage_name



    )







    stage_folder.mkdir(



        parents=True,



        exist_ok=True,



    )







    return stage_folder











def get_input_files():



    if not INPUT_DIR.exists():



        raise FileNotFoundError(



            f"Input folder does not exist: "



            f"{INPUT_DIR}"



        )







    return sorted(



        path



        for path



        in INPUT_DIR.iterdir()



        if (



            path.is_file()



            and path.suffix.lower()



            in {



                ".twb",



                ".twbx",



            }



        )



    )











def save_json(



    data,



    output_path,



):



    output_path.write_text(



        json.dumps(



            data,



            indent=2,



            ensure_ascii=False,



        ),



        encoding="utf-8",



    )











def print_header(title):



    print(



        "\n"



        + "=" * 72



    )







    print(title)







    print(



        "=" * 72



    )











def print_stage(



    number,



    title,



):



    if _ACTIVE_RUN_MANIFEST is not None and _ACTIVE_WORKBOOK_NAME:
        _ACTIVE_RUN_MANIFEST.stage_started(
            _ACTIVE_WORKBOOK_NAME,
            number,
            title,
        )

    print(



        f"\n[{number}/{TOTAL_STAGES}] "



        f"{title}"



    )







    print(



        "-" * 72



    )











def print_saved(path):



    print(



        f"  Output           : "



        f"{path}"



    )











def load_json_file(path):



    if not path.exists():

        return {}



    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"Expected JSON object in {path}, got {type(payload).__name__}")
    return payload





def run_python_stage(

    script_name,

    *args,

):



    script_path = (

        PROJECT_ROOT

        / "src"

        / script_name

    )



    if not script_path.exists():

        raise FileNotFoundError(

            f"Required stage script not found: "

            f"{script_path}"

        )



    process = subprocess.run(

        [

            sys.executable,

            str(script_path),

            *[

                str(value)

                for value in args

            ],

        ],

        cwd=str(PROJECT_ROOT),

        capture_output=True,

        text=True,
        **no_window_kwargs(),
    )



    output = (

        (process.stdout or "")

        + (process.stderr or "")

    ).strip()



    if output:

        print(output)



    if process.returncode != 0:

        raise RuntimeError(

            f"Stage script failed: "

            f"{script_name}\n"

            f"{output}"

        )



    return output





def count_metadata_topology(



    metadata,



):



    counts = {



        "data_sources": 0,



        "physical_objects": 0,



        "relationships": 0,



        "fields": 0,



        "calculations": 0,



        "parameters": 0,



        "worksheets": 0,



        "dashboards": 0,



    }







    for workbook in metadata.get(



        "workbooks",



        [],



    ):



        counts[



            "parameters"



        ] += len(



            workbook.get(



                "parameters",



                [],



            )



        )







        counts[



            "worksheets"



        ] += len(



            workbook.get(



                "worksheets",



                [],



            )



        )







        counts[



            "dashboards"



        ] += len(



            workbook.get(



                "dashboards",



                [],



            )



        )







        for datasource in workbook.get(



            "data_sources",



            [],



        ):



            counts[



                "data_sources"



            ] += 1







            counts[



                "physical_objects"



            ] += len(



                datasource.get(



                    "physical_objects",



                    [],



                )



            )







            counts[



                "relationships"



            ] += len(



                datasource.get(



                    "relationships",



                    [],



                )



            )







            fields = datasource.get(



                "fields",



                [],



            )







            counts[



                "fields"



            ] += len(



                fields



            )







            counts[



                "calculations"



            ] += sum(



                1



                for field



                in fields



                if field.get(



                    "calculation"



                )



            )







    return counts











def count_canonical_topology(



    canonical,



):



    counts = {



        "data_sources": 0,



        "physical_objects": 0,



        "relationships": 0,



        "resolved_relationships": 0,



        "fields": 0,



        "bound_fields": 0,



        "calculations": 0,



        "parameters": 0,



    }







    for workbook in canonical.get(



        "workbooks",



        [],



    ):



        fields = workbook.get(



            "fields",



            [],



        )







        counts[



            "fields"



        ] += len(



            fields



        )







        counts[



            "bound_fields"



        ] += sum(



            1



            for field



            in fields



            if (



                field.get(



                    "physical_binding_status"



                )



                == "BOUND"



            )



        )







        counts[



            "calculations"



        ] += len(



            workbook.get(



                "calculations",



                [],



            )



        )







        counts[



            "parameters"



        ] += len(



            workbook.get(



                "parameters",



                [],



            )



        )







        for datasource in workbook.get(



            "data_sources",



            [],



        ):



            counts[



                "data_sources"



            ] += 1







            counts[



                "physical_objects"



            ] += len(



                datasource.get(



                    "physical_objects",



                    [],



                )



            )







            relationships = datasource.get(



                "relationships",



                [],



            )







            counts[



                "relationships"



            ] += len(



                relationships



            )







            counts[



                "resolved_relationships"



            ] += sum(



                1



                for relationship



                in relationships



                if (



                    relationship.get(



                        "physical_resolution_status"



                    )



                    == "RESOLVED"



                )



            )







    return counts











def count_validation_issues(



    validation,



):



    counts = {



        "mismatches": 0,



        "missing": 0,



        "extra": 0,



        "topology_issues": 0,



    }







    for workbook in validation.get(



        "workbooks",



        [],



    ):



        counts[



            "mismatches"



        ] += (



            workbook.get(



                "attribute_mismatch_count",



                0,



            )



            or 0



        )







        counts[



            "missing"



        ] += (



            workbook.get(



                "missing_object_count",



                0,



            )



            or 0



        )







        counts[



            "extra"



        ] += (



            workbook.get(



                "extra_object_count",



                0,



            )



            or 0



        )







        topology_issues = workbook.get(



            "topology_issues",



            [],



        )







        if isinstance(



            topology_issues,



            list,



        ):



            counts[



                "topology_issues"



            ] += len(



                topology_issues



            )







        else:



            counts[



                "topology_issues"



            ] += (



                workbook.get(



                    "topology_issue_count",



                    0,



                )



                or 0



            )







    return counts











def print_discovery_summary(



    discovery,



):



    workbook_count = len(



        discovery.get(



            "workbooks",



            [],



        )



    )







    packaged_file_count = len(



        discovery.get(



            "packaged_files",



            [],



        )



    )







    hyper_count = len(



        discovery.get(



            "hyper_files",



            [],



        )



    )







    worksheets = 0



    dashboards = 0



    data_sources = 0



    calculations = 0







    for workbook in discovery.get(



        "workbooks",



        [],



    ):



        worksheets += len(



            workbook.get(



                "worksheets",



                [],



            )



        )







        dashboards += len(



            workbook.get(



                "dashboards",



                [],



            )



        )







        data_sources += len(



            workbook.get(



                "data_sources",



                [],



            )



        )







        for datasource in workbook.get(



            "data_sources",



            [],



        ):



            calculations += len(



                datasource.get(



                    "calculated_fields",



                    [],



                )



            )







    print(



        "  Status           : PASS"



    )







    print(



        f"  Workbooks        : "



        f"{workbook_count}"



    )







    print(



        f"  Worksheets       : "



        f"{worksheets}"



    )







    print(



        f"  Dashboards       : "



        f"{dashboards}"



    )







    print(



        f"  Data sources     : "



        f"{data_sources}"



    )







    print(



        f"  Calculated fields: "



        f"{calculations}"



    )







    print(



        f"  Hyper extracts   : "



        f"{hyper_count}"



    )







    print(



        f"  Packaged files   : "



        f"{packaged_file_count}"



    )











def print_metadata_summary(



    metadata,



):



    counts = (



        count_metadata_topology(



            metadata



        )



    )







    print(



        "  Status           : PASS"



    )







    print(



        f"  Data sources     : "



        f"{counts['data_sources']}"



    )







    print(



        f"  Physical objects : "



        f"{counts['physical_objects']}"



    )







    print(



        f"  Relationships    : "



        f"{counts['relationships']}"



    )







    print(



        f"  Fields           : "



        f"{counts['fields']}"



    )







    print(



        f"  Calculations     : "



        f"{counts['calculations']}"



    )







    print(



        f"  Parameters       : "



        f"{counts['parameters']}"



    )







    print(



        f"  Worksheets       : "



        f"{counts['worksheets']}"



    )







    print(



        f"  Dashboards       : "



        f"{counts['dashboards']}"



    )











def print_canonical_summary(



    canonical,



):



    counts = (



        count_canonical_topology(



            canonical



        )



    )







    print(



        "  Status           : PASS"



    )







    print(



        f"  Data sources     : "



        f"{counts['data_sources']}"



    )







    print(



        f"  Physical objects : "



        f"{counts['physical_objects']}"



    )







    print(



        "  Relationships    : "



        f"{counts['relationships']} "



        f"("



        f"{counts['resolved_relationships']} "



        f"resolved)"



    )







    print(



        "  Physical binding : "



        f"{counts['bound_fields']} "



        f"bound fields"



    )







    print(



        f"  Fields           : "



        f"{counts['fields']}"



    )







    print(



        f"  Calculations     : "



        f"{counts['calculations']}"



    )







    print(



        f"  Parameters       : "



        f"{counts['parameters']}"



    )











def print_validation_summary(



    validation,



):



    issues = (



        count_validation_issues(



            validation



        )



    )







    print(



        f"  Status           : "



        f"{validation.get('overall_status')}"



    )







    print(



        f"  Missing objects  : "



        f"{issues['missing']}"



    )







    print(



        f"  Extra objects    : "



        f"{issues['extra']}"



    )







    print(



        f"  Mismatches       : "



        f"{issues['mismatches']}"



    )







    print(



        f"  Topology issues  : "



        f"{issues['topology_issues']}"



    )











def print_graph_summary(



    knowledge_graph,



):



    statistics = (



        knowledge_graph.get(



            "statistics",



            {},



        )



    )







    diagnostics = (



        knowledge_graph.get(



            "diagnostics",



            {},



        )



    )







    node_types = (



        statistics.get(



            "node_types",



            {},



        )



    )







    relationships = (



        statistics.get(



            "relationships",



            {},



        )



    )







    resolved_source_relationships = (



        diagnostics.get(



            "resolved_source_relationship_count"



        )



    )







    if resolved_source_relationships is None:



        resolved_source_relationships = sum(



            1



            for node



            in knowledge_graph.get(



                "nodes",



                [],



            )



            if (



                node.get(



                    "type"



                )



                == "source_relationship"



                and node.get(



                    "resolution_status"



                )



                == "RESOLVED"



            )



        )







    print(



        f"  Quality          : "



        f"{diagnostics.get('quality_status')}"



    )







    print(



        f"  Nodes            : "



        f"{statistics.get('node_count', 0)}"



    )







    print(



        f"  Edges            : "



        f"{statistics.get('edge_count', 0)}"



    )







    print(



        "  Physical objects : "



        f"{node_types.get('physical_object', 0)}"



    )







    print(



        "  Source relations : "



        f"{node_types.get('source_relationship', 0)}"



    )







    print(



        "  Resolved relations: "



        f"{resolved_source_relationships}"



    )







    print(



        "  Calc dependencies: "



        f"{relationships.get('DEPENDS_ON', 0)}"



    )







    print(



        "  Formula unresolved: "



        f"{diagnostics.get(



            'unresolved_formula_reference_count',



            0,



        )}"



    )











def print_complexity_summary(



    complexity,



):



    for workbook in complexity.get(



        "workbooks",



        [],



    ):



        scores = workbook.get(



            "scores",



            {},



        )







        print(



            f"  Workbook         : "



            f"{workbook.get('workbook_name')}"



        )







        print(



            "  Overall          : "



            f"{workbook.get('overall_score')}/5 "



            f"[{workbook.get('classification')}]"



        )







        print(



            "  Category scores  : "



            f"model="



            f"{scores.get('data_model', {}).get('score')}, "



            f"calculations="



            f"{scores.get('calculations', {}).get('score')}, "



            f"visuals="



            f"{scores.get('visuals', {}).get('score')}, "



            f"interactions="



            f"{scores.get('interactions', {}).get('score')}"



        )







        security = scores.get(



            "security",



            {},



        )







        security_value = (



            security.get(



                "status"



            )



            or security.get(



                "score"



            )



            or "NOT_ASSESSED"



        )







        print(



            f"  Security         : "



            f"{security_value}"



        )







        print(



            f"  Recommendation   : "



            f"{workbook.get('recommendation')}"



        )











def print_ai_summary(



    ai_assessment,



):



    print(



        "  Score modified   : "



        f"{ai_assessment.get(



            'rule_based_score_modified'



        )}"



    )







    for workbook in ai_assessment.get(



        "workbooks",



        [],



    ):



        migration_risks = workbook.get(



            "migration_risks",



            [],



        )







        data_model_risks = workbook.get(



            "data_model_risks",



            [],



        )







        calculation_risks = workbook.get(



            "calculation_risks",



            [],



        )







        print(



            f"  Workbook         : "



            f"{workbook.get('workbook_name')}"



        )







        print(



            f"  Confidence       : "



            f"{workbook.get('confidence')}"



        )







        print(



            "  Risks identified : "



            f"{len(migration_risks)} migration, "



            f"{len(data_model_risks)} data model, "



            f"{len(calculation_risks)} calculation"



        )







        print(



            "  Developer review : "



            f"{len(



                workbook.get(



                    'developer_review_items',



                    [],



                )



            )} items"



        )







        print(



            "  Redesign         : "



            f"{len(



                workbook.get(



                    'redesign_candidates',



                    [],



                )



            )} candidates"



        )











def print_data_model_summary(



    model_plan,



):



    for workbook in model_plan.get(



        "workbooks",



        [],



    ):



        tables = workbook.get(



            "tables",



            [],



        )







        relationships = workbook.get(



            "relationships",



            [],



        )







        calculations = workbook.get(



            "calculation_mappings",



            [],



        )







        parameters = workbook.get(



            "parameter_mappings",



            [],



        )







        table_statuses = Counter(



            table.get(



                "status"



            )



            for table



            in tables



        )







        relationship_topology = Counter(



            relationship.get(



                "topology_mapping_status"



            )



            for relationship



            in relationships



        )







        relationship_semantics = Counter(



            relationship.get(



                "target_semantics_status"



            )



            for relationship



            in relationships



        )







        calculation_groups = Counter(



            (



                calculation.get(



                    "target_object_type"



                ),



                calculation.get(



                    "status"



                ),



            )



            for calculation



            in calculations



        )







        print(



            f"  Workbook         : "



            f"{workbook.get('workbook_name')}"



        )







        print(



            "  Tables           : "



            f"{len(tables)} total, "



            f"{table_statuses.get('PLANNED', 0)} planned"



        )







        for table in tables:



            print(



                "    - "



                f"{table.get('source_object_name')} "



                f"-> "



                f"{table.get('target_table')} "



                f"[{table.get('status')}]"



            )







        print(



            "  Relationships    : "



            f"{len(relationships)} total, "



            f"{relationship_topology.get(



                'PLANNED',



                0,



            )} topology planned, "



            f"{relationship_semantics.get(



                'REVIEW_REQUIRED',



                0,



            )} semantic review"



        )







        print(



            f"  Calculations     : "



            f"{len(calculations)}"



        )







        for (



            target_type,



            status,



        ), count in sorted(



            calculation_groups.items(),



            key=lambda item: (



                str(



                    item[0][0]



                ),



                str(



                    item[0][1]



                ),



            ),



        ):



            print(



                "    - "



                f"{target_type}: "



                f"{count} "



                f"[{status}]"



            )







        print(



            f"  Parameters       : "



            f"{len(parameters)}"



        )







        for parameter in parameters:



            target_table = (



                parameter.get(



                    "target_table"



                )



            )







            target_column = (



                parameter.get(



                    "target_column"



                )



            )







            binding = ""







            if (



                target_table



                and target_column



            ):



                binding = (



                    f" -> "



                    f"{target_table}"



                    f"[{target_column}]"



                )







            print(



                "    - "



                f"{parameter.get(



                    'source_parameter_name'



                )}: "



                f"{parameter.get(



                    'target_strategy'



                )}"



                f"{binding} "



                f"[{parameter.get('status')}]"



            )







        relationship_assessment = (



            workbook.get(



                "relationship_assessment",



                {},



            )



        )







        print(



            "  Relationship review: "



            f"{relationship_assessment.get(



                'status'



            )}"



        )







        print(



            f"  Confidence       : "



            f"{workbook.get('confidence')}"



        )











def print_dax_summary(



    dax_plan,



):



    summary = dax_plan.get(



        "summary",



        {},



    )







    print(



        "  Status           : PASS"



    )







    print(



        f"  Calculations     : "



        f"{summary.get(



            'calculation_count',



            0,



        )}"



    )







    print(



        f"  DAX generated    : "



        f"{summary.get(



            'generated_count',



            0,



        )}"



    )







    print(



        f"  Review required  : "



        f"{summary.get(



            'review_required_count',



            0,



        )}"



    )







    print(



        f"  Unsupported      : "



        f"{summary.get(



            'unsupported_count',



            0,



        )}"



    )







    print(



        f"  Validation issues: "



        f"{summary.get(



            'validation_failure_count',



            0,



        )}"



    )







    for workbook in dax_plan.get(



        "workbooks",



        [],



    ):



        print(



            f"  Workbook         : "



            f"{workbook.get('workbook_name')}"



        )







        if workbook.get(



            "dependency_cycle_detected"



        ):



            print(



                "  Dependency graph : REVIEW REQUIRED"



            )







        else:



            print(



                "  Dependency graph : PASS"



            )











def print_visual_summary(



    visual_plan,



):



    summary = visual_plan.get(



        "summary",



        {},



    )







    print(



        "  Status           : PASS"



    )







    print(



        f"  Worksheets       : "



        f"{summary.get(



            'worksheet_count',



            0,



        )}"



    )







    print(



        f"  Visuals planned  : "



        f"{summary.get(



            'planned_visual_count',



            0,



        )}"



    )







    print(



        f"  Review required  : "



        f"{summary.get(



            'review_required_visual_count',



            0,



        )}"



    )







    print(



        f"  Unsupported      : "



        f"{summary.get(



            'unsupported_visual_count',



            0,



        )}"



    )







    print(



        f"  Dashboards       : "



        f"{summary.get(



            'dashboard_count',



            0,



        )}"



    )







    for workbook in visual_plan.get(



        "workbooks",



        [],



    ):



        print(



            f"  Workbook         : "



            f"{workbook.get('workbook_name')}"



        )







        for dashboard in workbook.get(



            "dashboards",



            [],



        ):



            print(



                "    - Dashboard "



                f"{dashboard.get(



                    'source_dashboard_name'



                )} "



                f"[{dashboard.get('status')}]"



            )











def get_complexity_workbook(



    complexity,



    workbook_name,



):



    for workbook in complexity.get(



        "workbooks",



        [],



    ):



        if (



            workbook.get(



                "workbook_name"



            )



            == workbook_name



        ):



            return workbook







    workbooks = complexity.get(



        "workbooks",



        [],



    )







    if workbooks:



        return workbooks[0]







    return {}











def model_plan_requires_review(



    model_plan,



):



    for workbook in model_plan.get(



        "workbooks",



        [],



    ):



        relationship_assessment = (



            workbook.get(



                "relationship_assessment",



                {},



            )



        )







        if (



            relationship_assessment.get(



                "status"



            )



            == "REVIEW_REQUIRED"



        ):



            return True







        if any(



            relationship.get(



                "target_semantics_status"



            )



            == "REVIEW_REQUIRED"



            for relationship



            in workbook.get(



                "relationships",



                [],



            )



        ):



            return True







        if any(



            calculation.get(



                "status"



            )



            == "REVIEW_REQUIRED"



            for calculation



            in workbook.get(



                "calculation_mappings",



                [],



            )



        ):



            return True







        if any(



            parameter.get(



                "status"



            )



            == "REVIEW_REQUIRED"



            for parameter



            in workbook.get(



                "parameter_mappings",



                [],



            )



        ):



            return True







    return False











def dax_plan_requires_review(



    dax_plan,



):



    summary = dax_plan.get(



        "summary",



        {},



    )







    if (



        summary.get(



            "review_required_count",



            0,



        )



        > 0



    ):



        return True







    if (



        summary.get(



            "unsupported_count",



            0,



        )



        > 0



    ):



        return True







    if (



        summary.get(



            "validation_failure_count",



            0,



        )



        > 0



    ):



        return True







    return any(



        workbook.get(



            "dependency_cycle_detected",



            False,



        )



        for workbook



        in dax_plan.get(



            "workbooks",



            [],



        )



    )











def visual_plan_requires_review(



    visual_plan,



):



    for workbook in visual_plan.get(



        "workbooks",



        [],



    ):



        if any(



            visual.get(



                "status"



            )



            != "PLANNED"



            for visual



            in workbook.get(



                "visuals",



                [],



            )



        ):



            return True







        if any(



            dashboard.get(



                "status"



            )



            != "PLANNED"



            for dashboard



            in workbook.get(



                "dashboards",



                [],



            )



        ):



            return True







    return False












def open_in_powerbi_desktop(pbip_path):
    """Open the generated PBIP artifact in Power BI Desktop."""

    pbip_path = Path(pbip_path).resolve()

    if not pbip_path.exists():
        print(f"PBIP artifact not found: {pbip_path}")
        return

    try:
        if os.name == "nt":
            # Preferred path: let Windows open .pbip with its registered app.
            try:
                os.startfile(str(pbip_path))
                print("Power BI Desktop launch requested successfully.")
                return
            except OSError:
                pass

        possible_paths = [
            r"C:\Program Files\Microsoft Power BI Desktop\bin\PBIDesktop.exe",
            r"C:\Program Files (x86)\Microsoft Power BI Desktop\bin\PBIDesktop.exe",
        ]

        powerbi_exe = next(
            (path for path in possible_paths if os.path.exists(path)),
            None,
        )

        if not powerbi_exe:
            print(
                "Power BI Desktop could not be located automatically. "
                f"Open this file manually: {pbip_path}"
            )
            return

        subprocess.Popen([powerbi_exe, str(pbip_path)])
        print("Power BI Desktop launch requested successfully.")

    except Exception as error:
        print(f"Unable to open Power BI Desktop: {error}")

def process_workbook(path, run_folder, *, open_powerbi=False):
    """Run all migration stages for one Tableau workbook.

    Returns True only when all 20 stages complete. Any quality-gate or stage
    error is recorded in the run manifest and returns False.
    """

    global _ACTIVE_WORKBOOK_NAME




    workbook_name = (



        path.stem



    )







    workbook_folder = (



        run_folder



        / workbook_name



    )







    workbook_folder.mkdir(



        parents=True,



        exist_ok=True,



    )







    _ACTIVE_WORKBOOK_NAME = workbook_name
    _ACTIVE_RUN_MANIFEST.start_workbook(
        workbook_name,
        path,
        workbook_folder,
    )

    print_header(



        f"WORKBOOK: "



        f"{path.name}"



    )







    try:



        print_stage(



            1,



            "Discovery",



        )







        discovery = (



            discover_file(



                path



            )



        )







        print_discovery_summary(



            discovery



        )







        metadata_folder = (



            create_stage_folder(



                workbook_folder,



                "metadata",



            )



        )







        discovery_path = (



            metadata_folder



            / "discovery.json"



        )







        save_json(



            discovery,



            discovery_path,



        )







        print_saved(



            discovery_path



        )







        print_stage(



            2,



            "Metadata Extraction",



        )







        metadata = (



            extract(



                path



            )



        )







        print_metadata_summary(



            metadata



        )







        metadata_path = (



            metadata_folder



            / "metadata.json"



        )







        save_json(



            metadata,



            metadata_path,



        )







        print_saved(



            metadata_path



        )







        print_stage(



            3,



            "Canonical Model",



        )







        canonical = (



            build_canonical_model(



                metadata



            )



        )







        print_canonical_summary(



            canonical



        )







        canonical_folder = (



            create_stage_folder(



                workbook_folder,



                "canonical",



            )



        )







        canonical_path = (



            canonical_folder



            / "canonical.json"



        )







        save_json(



            canonical,



            canonical_path,



        )







        print_saved(



            canonical_path



        )







        print_stage(



            4,



            "Canonical Validation",



        )







        canonical_validation = (



            validate_canonical_model(



                metadata,



                canonical,



            )



        )







        print_validation_summary(



            canonical_validation



        )







        validation_folder = (



            create_stage_folder(



                workbook_folder,



                "validation",



            )



        )







        validation_path = (



            validation_folder



            / "canonical_validation.json"



        )







        save_json(



            canonical_validation,



            validation_path,



        )







        print_saved(



            validation_path



        )







        if (



            canonical_validation.get(



                "overall_status"



            )



            != "PASS"



        ):



            print(



                "  Pipeline stopped : "



                "Canonical validation failed."



            )

            raise RuntimeError("Canonical validation failed.")







        print_stage(



            5,



            "Knowledge Graph",



        )







        knowledge_graph = (



            build_knowledge_graph(



                canonical



            )



        )







        print_graph_summary(



            knowledge_graph



        )







        graph_path = (



            canonical_folder



            / "knowledge_graph.json"



        )







        save_json(



            knowledge_graph,



            graph_path,



        )







        print_saved(



            graph_path



        )







        graph_quality = (



            knowledge_graph



            .get(



                "diagnostics",



                {},



            )



            .get(



                "quality_status"



            )



        )







        if not quality_allows_downstream(graph_quality):
            print(
                "  Pipeline stopped : "
                "Knowledge Graph quality gate failed."
            )
            raise RuntimeError("Knowledge Graph quality gate failed.")

        if graph_quality == "WARN":
            graph_warnings = (
                knowledge_graph
                .get("diagnostics", {})
                .get("warnings", [])
            )
            print(
                "  Quality gate     : WARN - continuing with developer review"
            )
            for warning in graph_warnings[:5]:
                print(f"    - {warning}")







        print_stage(



            6,



            "Complexity Assessment",



        )







        complexity = (



            assess_complexity(



                canonical,



                knowledge_graph,



            )



        )







        print_complexity_summary(



            complexity



        )







        assessment_folder = (



            create_stage_folder(



                workbook_folder,



                "assessment",



            )



        )







        complexity_path = (



            assessment_folder



            / "complexity.json"



        )







        save_json(



            complexity,



            complexity_path,



        )







        print_saved(



            complexity_path



        )







        print_stage(



            7,



            "AI Assessment Agent",



        )







        print(



            "  State            : "



            "reasoning in progress..."



        )







        try:



            ai_assessment = (



                analyze_complexity_with_ai(



                    canonical,



                    knowledge_graph,



                    complexity,



                    call_copilot,



                )



            )







        except Exception as ai_error:



            print(



                "  Status           : FAIL"



            )







            print(



                f"  Error            : "



                f"{ai_error}"



            )







            print(



                "  Preserved        : "



                "Stages 1-6 remain valid."



            )

            raise







        print(



            "  Status           : PASS"



        )







        print_ai_summary(



            ai_assessment



        )







        ai_path = (



            assessment_folder



            / "ai_assessment.json"



        )







        save_json(



            ai_assessment,



            ai_path,



        )







        print_saved(



            ai_path



        )







        print_stage(



            8,



            "Data Model Agent",



        )







        print(



            "  State            : "



            "planning in progress..."



        )







        try:



            model_plan = (



                plan_data_model_with_ai(



                    canonical,



                    knowledge_graph,



                    complexity,



                    ai_assessment,



                    call_copilot,



                )



            )







        except Exception as data_model_error:



            print(



                "  Status           : FAIL"



            )







            print(



                f"  Error            : "



                f"{data_model_error}"



            )







            print(



                "  Preserved        : "



                "Stages 1-7 remain valid."



            )

            raise







        print(



            "  Status           : PASS"



        )







        print_data_model_summary(



            model_plan



        )







        planning_folder = (



            create_stage_folder(



                workbook_folder,



                "planning",



            )



        )







        model_plan_path = (



            planning_folder



            / "model_plan.json"



        )







        save_json(



            model_plan,



            model_plan_path,



        )







        print_saved(



            model_plan_path



        )







        print_stage(



            9,



            "DAX Agent",



        )







        print(



            "  State            : "



            "translating in progress..."



        )







        try:



            dax_plan = (



                generate_dax_with_ai(



                    canonical,



                    model_plan,



                    call_copilot,



                )



            )







        except Exception as dax_error:



            print(



                "  Status           : FAIL"



            )







            print(



                f"  Error            : "



                f"{dax_error}"



            )







            print(



                "  Preserved        : "



                "Stages 1-8 remain valid."



            )

            raise







        generation_folder = (



            create_stage_folder(



                workbook_folder,



                "generation",



            )



        )







        dax_plan_path = (



            generation_folder



            / "dax_plan.json"



        )







        save_json(



            dax_plan,



            dax_plan_path,



        )







        print_dax_summary(



            dax_plan



        )







        print_saved(



            dax_plan_path



        )







        print_stage(



            10,



            "Visual Agent",



        )







        print(



            "  State            : "



            "planning in progress..."



        )







        try:



            visual_plan = (



                plan_visuals_with_ai(



                    canonical,



                    model_plan,



                    dax_plan,



                    call_copilot,



                )



            )







        except Exception as visual_error:



            print(



                "  Status           : FAIL"



            )







            print(



                f"  Error            : "



                f"{visual_error}"



            )







            print(



                "  Preserved        : "



                "Stages 1-9 remain valid."



            )

            raise







        visual_plan_path = (



            planning_folder



            / "visual_plan.json"



        )







        save_json(



            visual_plan,



            visual_plan_path,



        )







        print_visual_summary(



            visual_plan



        )







        print_saved(



            visual_plan_path



        )







        print_stage(

            11,

            "Source Materialization",

        )



        materialized_source_folder = (

            workbook_folder

            / "materialized_source"

        )



        materialized_source_folder.mkdir(

            parents=True,

            exist_ok=True,

        )



        run_python_stage(

            "source_materializer.py",

            path,

            materialized_source_folder,

        )



        source_manifest_path = (

            materialized_source_folder

            / "source_manifest.json"

        )



        source_manifest = load_json_file(

            source_manifest_path

        )



        if (

            source_manifest.get(

                "generation_status"

            )

            != "MATERIALIZED"

        ):

            raise RuntimeError(

                "Source materialization did not "

                "reach MATERIALIZED status. "

                "Artifact generation requires a "

                "materialized source or a future "

                "connector-specific source adapter."

            )



        print_stage(

            12,

            "DAX Review Resolution",

        )



        run_python_stage(

            "dax_review_resolver.py",

            workbook_folder,

        )



        print_stage(

            13,

            "Visual Review Resolution",

        )



        run_python_stage(

            "visual_review_resolver.py",

            workbook_folder,

        )



        print_stage(

            14,

            "Security Assessment",

        )



        run_python_stage(

            "security_assessment.py",

            workbook_folder,

        )



        print_stage(

            15,

            "Power BI Artifact Generation",

        )



        run_python_stage(

            "runtime_safe_artifact_builder.py",

            workbook_folder,

        )



        print_stage(

            16,

            "Optimization Analyzer",

        )



        run_python_stage(

            "optimization_analyzer.py",

            workbook_folder,

        )



        print_stage(

            17,

            "Artifact Validator",

        )



        run_python_stage(

            "artifact_validator.py",

            workbook_folder,

        )



        print_stage(

            18,

            "AI Review Agent",

        )



        run_python_stage(

            "review_agent.py",

            workbook_folder,

        )



        print_stage(

            19,

            "Documentation Agent",

        )



        run_python_stage(

            "documentation_agent.py",

            workbook_folder,

        )



        print_stage(

            20,

            "Numerical Parity Validation",

        )



        run_python_stage(

            "numerical_parity_validator.py",

            workbook_folder,

        )



        artifact_validation = load_json_file(

            workbook_folder

            / "validation"

            / "artifact_validation.json"

        )



        migration_review = load_json_file(

            workbook_folder

            / "review"

            / "migration_review.json"

        )



        documentation_manifest = load_json_file(

            workbook_folder

            / "documentation"

            / "documentation_manifest.json"

        )



        numerical_parity = load_json_file(

            workbook_folder

            / "validation"

            / "numerical_parity.json"

        )



        pbip_files = sorted(

            (

                workbook_folder

                / "powerbi_artifact"

            ).glob("*.pbip")

        )



        pbip_path = (

            pbip_files[0]

            if pbip_files

            else None

        )



        readiness = (

            migration_review.get(

                "readiness"

            )

            or migration_review.get(

                "ai_review",

                {},

            ).get(

                "readiness"

            )

            or "UNKNOWN"

        )



        validation_status = (

            artifact_validation.get(

                "validation_status"

            )

            or "UNKNOWN"

        )



        validation_summary = (

            artifact_validation.get(

                "summary",

                {},

            )

        )



        documents = (

            documentation_manifest.get(

                "documents",

                {},

            )

        )



        print_header(

            f"PIPELINE RESULT: "

            f"{workbook_name}"

        )



        print(

            "Stage execution    : "

            f"PASS through Stage {TOTAL_STAGES}"

        )



        print(

            "Current capability : "

            "END-TO-END POWER BI MIGRATION POC"

        )



        print(

            "Migration readiness: "

            f"{readiness}"

        )



        print(

            "Artifact validation: "

            f"{validation_status}"

        )



        print(

            "Validation errors  : "

            f"{validation_summary.get('error_count', 0)}"

        )



        print(

            "Validation warnings: "

            f"{validation_summary.get('warning_count', 0)}"

        )



        parity_summary = numerical_parity.get("summary", {})



        print(

            "Numerical parity   : "

            f"{parity_summary.get('status', 'UNKNOWN')}"

        )



        print(

            "Parity mismatches  : "

            f"{parity_summary.get('total_mismatch_count', 0)}"

        )



        print(

            "Runtime parity     : "

            + ("CHECKED" if parity_summary.get("runtime_checked") else "NOT_RUN (static parity only)")

        )



        print(

            "Deploy blockers    : "

            f"{documentation_manifest.get('deployment_blocker_count', validation_summary.get('deployment_blocker_count', 0))}"

        )



        print(
            "Deployment gate    : "
            f"{documentation_manifest.get('deployment_gate', {}).get('status', 'UNKNOWN')}"
            f" ({documentation_manifest.get('deployment_gate', {}).get('blocker_count', 0)} blocker, "
            f"{documentation_manifest.get('deployment_gate', {}).get('must_review_count', 0)} must-review, "
            f"{documentation_manifest.get('deployment_gate', {}).get('checklist_count', 0)} checklist, "
            f"{documentation_manifest.get('deployment_gate', {}).get('signed_off_count', 0)} signed off)"
        )



        print(

            "PBIP generated     : "

            + (

                "YES"

                if pbip_path

                else "NO"

            )

        )



        print(

            "PBIX generated     : NO "

            "(save PBIP as PBIX in Power BI Desktop)"

        )



        if pbip_path:

            print(

                f"PBIP path          : "

                f"{pbip_path}"

            )



        if pbip_path and open_powerbi:
            open_in_powerbi_desktop(pbip_path)

        if documents.get(

            "migration_documentation"

        ):

            print(

                "Migration document : "

                f"{documents.get('migration_documentation')}"

            )



        if documents.get(

            "powerbi_developer_review"

        ):

            print(

                "Developer review   : "

                f"{documents.get('powerbi_developer_review')}"

            )



        print(

            f"Artifacts          : "

            f"{workbook_folder}"

        )



        _ACTIVE_RUN_MANIFEST.complete_workbook(workbook_name)
        return True







    except Exception as error:



        _ACTIVE_RUN_MANIFEST.fail_workbook(workbook_name, error)

        return False







        print_header(



            f"PIPELINE RESULT: "



            f"{workbook_name}"



        )







        print(



            "Stage execution    : FAIL"



        )







        print(



            f"Error              : "



            f"{error}"



        )







        print(



            f"Partial artifacts  : "



            f"{workbook_folder}"



        )



def main(*, open_powerbi=False, resume_run=None, stop_file=None, selected_workbooks=None):

    global _ACTIVE_RUN_MANIFEST, _ACTIVE_WORKBOOK_NAME



    input_files = (



        get_input_files()



    )







    if selected_workbooks is not None:
        from pathlib import Path as _Path
        selected_names = set(selected_workbooks)
        if any(_Path(name).name != name or _Path(name).suffix.lower() not in {".twb", ".twbx"}
               for name in selected_names):
            raise ValueError("Invalid selected workbook filename")
        available_names = {item.name for item in input_files}
        if selected_names - available_names:
            raise ValueError("Selected workbooks are missing from input: " + ", ".join(sorted(selected_names - available_names)))
        input_files = [item for item in input_files if item.name in selected_names]

    if not input_files:



        print(



            "No Tableau TWB/TWBX files "



            "found in input/."



        )







        return







    if resume_run is not None:
        run_folder = Path(resume_run).resolve()
        if run_folder.parent != OUTPUT_ROOT.resolve():
            raise ValueError("Resume directory must be a direct child of output/")
        prior_manifest = resume_manifest(run_folder, input_files)
    else:
        run_folder = create_run_folder()
        prior_manifest = None







    reset_ai_provenance()
    ai_provenance_path = run_folder / "ai" / "ai_calls.jsonl"
    ai_provenance_path.parent.mkdir(parents=True, exist_ok=True)
    if prior_manifest is None:
        ai_provenance_path.unlink(missing_ok=True)
    os.environ["TABLEAU_MIGRATION_AI_PROVENANCE_PATH"] = str(ai_provenance_path)

    _ACTIVE_RUN_MANIFEST = (
        RunManifest.reopen(run_folder, prior_manifest)
        if prior_manifest is not None else
        RunManifest(run_folder, input_files, total_stages=TOTAL_STAGES)
    )

    print_header(



        "TABLEAU -> POWER BI MIGRATION ACCELERATOR"



    )







    print(



        f"Input files      : "



        f"{len(input_files)}"



    )







    print(



        f"Run folder       : "



        f"{run_folder}"



    )







    successful_workbooks = sum(1 for record in (prior_manifest or {}).get("workbooks", {}).values() if record.get("status") == "COMPLETED")



    failed_workbooks = 0







    pending_files = unfinished_workbooks(prior_manifest, input_files) if prior_manifest else input_files
    stopped = False
    for path in pending_files:
        if stop_requested(stop_file):
            stopped = True
            print("End Migration requested; no further workbooks will start.", flush=True)
            break
        # An incomplete workbook is reprocessed from stage one. Preserve its
        # abandoned partial directory separately rather than mixing artifacts.
        if prior_manifest and (run_folder / path.stem).exists():
            from datetime import timezone
            archive_dir = run_folder.parent / ".abandoned_workbooks" / run_folder.name
            archive_dir.mkdir(parents=True, exist_ok=True)
            abandoned = archive_dir / (path.stem + ".interrupted_" + datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f"))
            (run_folder / path.stem).rename(abandoned)
        completed = process_workbook(
            path,
            run_folder,
            open_powerbi=open_powerbi,
        )

        if completed:
            successful_workbooks += 1
        else:
            failed_workbooks += 1







    if stop_requested(stop_file):
        stopped = True
    _ACTIVE_RUN_MANIFEST.set_ai_summary(get_ai_provenance_summary())
    _ACTIVE_RUN_MANIFEST.finish_run()
    if stopped:
        _ACTIVE_RUN_MANIFEST.data["run_status"] = "STOPPED_BY_USER"
        _ACTIVE_RUN_MANIFEST._write()
    _ACTIVE_WORKBOOK_NAME = None

    # Scoreboard and migration summaries are read-only reports of artifacts already
    # written; a failure here must never fail the migration run itself.
    try:
        from scoreboard import generate as generate_scoreboard

        generate_scoreboard(run_folder)
        print(f"Scoreboard         : {Path(run_folder) / 'scoreboard.md'}")
    except Exception as exc:
        print(f"Scoreboard         : not generated ({exc})")

    try:
        from migration_summary import generate_for_run

        for summary_path in generate_for_run(run_folder):
            print(f"Migration summary  : {summary_path}")
    except Exception as exc:
        print(f"Migration summary  : not generated ({exc})")

    # Consolidated evidence-based workbook/AI/Python attribution CSV.
    # A reporting failure must not alter the migration outcome.
    try:
        from complete_migration_csv import generate_for_run as generate_complete_csv

        csv_path = generate_complete_csv(run_folder)
        print(f"Migration CSV      : {csv_path}")
    except Exception as exc:
        print(f"Migration CSV      : not generated ({type(exc).__name__}: {exc})")

    # Add a generic, read-only release evidence audit to every workbook's
    # documentation. It never converts suppressed worksheets into successes
    # and cannot certify Power BI Desktop runtime parity.
    try:
        from run_paths import workbook_dirs
        from release_audit import write_report

        for workbook_folder in workbook_dirs(run_folder):
            evidence = write_report(workbook_folder)
            print(
                f"Release evidence   : {workbook_folder.name} "
                f"[{evidence['visual_conservation']['status']}; "
                f"{evidence['status']}]"
            )
    except Exception as exc:
        print(f"Release evidence   : not generated ({type(exc).__name__}: {exc})")

    print_header(



        "RUN COMPLETE"



    )







    print(



        f"Input workbooks    : "



        f"{len(input_files)}"



    )







    print(



        f"Completed Stage {TOTAL_STAGES}: "



        f"{successful_workbooks}"



    )







    print(



        f"Stopped / failed   : "



        f"{failed_workbooks}"



    )







    print(



        f"Run folder         : "



        f"{run_folder}"



    )







    print(



        "Current scope      : "



        "Discovery through Documentation"



    )







    print(



        "Final deliverables : "



        "PBIP + migration documentation + developer review"



    )











    return 130 if stopped else 0


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Tableau to Power BI migration accelerator"
    )
    parser.add_argument(
        "--open-powerbi",
        action="store_true",
        help=(
            "Open the generated PBIP in Power BI Desktop after a successful "
            "migration. The default is fully non-interactive."
        ),
    )
    parser.add_argument("--selected-workbook", action="append", dest="selected_workbooks", help="Process only this staged workbook; repeat to select multiple")
    parser.add_argument("--resume-run", type=Path, help="Resume incomplete workbook(s) in this output run")
    parser.add_argument("--stop-file", type=Path, help="Cooperative stop request file checked between workbooks")
    return parser.parse_args(argv)


if __name__ == "__main__":
    args = parse_args()
    sys.exit(main(open_powerbi=args.open_powerbi, resume_run=args.resume_run, stop_file=args.stop_file, selected_workbooks=args.selected_workbooks))
