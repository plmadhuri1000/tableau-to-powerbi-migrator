"""Release gate: the artifact writer cannot run without the PBIP starter file."""
from pathlib import Path
import json


def test_starter_pbip_is_present_and_links_to_available_report_and_model():
    template = Path(__file__).resolve().parents[1] / "Templates"
    entrypoint = template / "StarterTemplate.pbip"
    assert entrypoint.is_file(), "StarterTemplate.pbip missing from distribution"
    spec = json.loads(entrypoint.read_text(encoding="utf-8"))
    report_path = next(
        (entry.get("report", {}).get("path") for entry in spec.get("artifacts", [])
         if isinstance(entry, dict) and entry.get("report")), None,
    )
    assert report_path, "Starter PBIP does not reference a report"
    report = template / report_path
    assert (report / "definition.pbir").is_file()
    report_spec = json.loads((report / "definition.pbir").read_text(encoding="utf-8"))
    semantic_path = report_spec["datasetReference"]["byPath"]["path"]
    semantic = (report / semantic_path).resolve()
    assert semantic.is_dir() and (semantic / "definition.pbism").is_file()


def test_artifact_generator_can_discover_starter_pbip():
    from powerbi_artifact_generator import discover_template
    template = Path(__file__).resolve().parents[1] / "Templates"
    report, semantic, schemas = discover_template(template)
    assert report.name == "StarterTemplate.Report"
    assert semantic.name == "StarterTemplate.SemanticModel"
    assert schemas["visual"].startswith("https://")
