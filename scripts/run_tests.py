"""Focused migration safety tests by default; complete regression suite with --full.

Usage (from project root): python scripts/run_tests.py [--full] [--verbose]
"""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
CORE_MODULES = (
    "test_archive_safety",
    "test_ai_client",
    "test_ai_rate_limit",
    "test_artifact_builder_hardening",
    "test_artifact_visual_coverage",
    "test_binding_reconciler_hardening",
    "test_canonical_binding_precedence",
    "test_composite_relation_topology",
    "test_cross_stage_emission_audit",
    "test_dax_null_semantics",
    "test_dax_review_resolver",
    "test_dax_runtime_translation",
    "test_disconnected_visual_emission_gate",
    "test_exact_native_recovery",
    "test_fixture_regression",
    "test_functional_coverage_gate",
    "test_generic_visual_binding_regressions",
    "test_guarded_lod_suggestions",
    "test_index_ranking_safety",
    "test_migration_summary",
    "test_complete_migration_csv",
    "test_model_enrichment",
    "test_numerical_parity_validator",
    "test_parity_verdicts",
    "test_pbir_model_reference_integrity",
    "test_pbir_visual_role_contract",
    "test_pbir_worksheet_provenance",
    "test_period_comparison",
    "test_relationships",
    "test_report_binding_audit",
    "test_report_coverage_audit",
    "test_review_gate",
    "test_runtime_parity",
    "test_scoped_visual_binding",
    "test_semantic_binding_mixed_evidence",
    "test_shared_semantic_binding_contract",
    "test_source_is_generic",
    "test_source_materializer",
    "test_starter_pbip_template_integrity",
    "test_summary_outputs",
    "test_table_calc_context_integrity",
    "test_template_is_skeleton",
    "test_unsafe_dax_guard",
    "test_visual_agent_v2",
    "test_visual_fidelity",
    "test_visual_grain_recovery",
    "test_visual_plan_reconciler",
    "test_visual_resolver_hardening_v2",
    "test_window_cross_worksheet_safety",
    "test_visual_blocker_audit_detail",
    "test_generic_fixed_lod_native_recovery",
    "test_generic_tableau_group_recovery",
    "test_parameter_dependent_materialization",
    "test_source_topn_filter_compiler",
    "test_runtime_binding_loss_audit",
    "test_dashboard_support",
    "test_translation_dashboard_summary",
    "test_main_cli",
)

def main():
    opts = set(sys.argv[1:])
    unknown = opts - {"--full", "--verbose"}
    if unknown:
        raise SystemExit(f"Unknown options: {', '.join(sorted(unknown))}")
    args = [sys.executable, "-m", "pytest", "-v" if "--verbose" in opts else "-q"]
    if "--full" in opts:
        args += ["tests"]
    else:
        args += [str(Path("tests") / (name + ".py")) for name in CORE_MODULES]
    return subprocess.call(args, cwd=ROOT)

if __name__ == "__main__":
    raise SystemExit(main())
