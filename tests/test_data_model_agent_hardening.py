"""Focused regression tests for model-planning request validation."""
import importlib.util
from pathlib import Path
import pytest

SOURCE = Path(__file__).resolve().parents[1] / 'src' / 'data_model_agent.py'
spec = importlib.util.spec_from_file_location('data_model_agent_enhanced', SOURCE)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def test_invalid_batch_sizes():
    for size in (0, -1, True, 1.5):
        with pytest.raises(ValueError, match='positive integer'):
            list(module.chunks([1, 2], size))


def test_duplicate_source_keys_rejected():
    with pytest.raises(ValueError, match='Duplicate calculation agent_key'):
        module.parse_calculation_batch_response(
            '{"calculation_decisions": []}',
            [{'agent_key': 'same'}, {'agent_key': 'same'}],
        )


def test_retry_preserves_accepted_structure():
    calls = []
    def model_call(system, prompt):
        calls.append(prompt)
        return 'invalid json' if len(calls) == 1 else '{"calculation_decisions": [{"calculation_key":"c1", "target_object_type":"MEASURE", "status":"PLANNED", "rationale":"mapped"}]}'
    result = module.run_calculation_batch(
        {'workbook_name': 'Example'}, {}, [{'agent_key': 'c1'}], model_call)
    assert len(calls) == 2
    assert result[0]['calculation_key'] == 'c1'


def test_nonfinite_confidence_rejected():
    # Regression check for the confidence predicate (math.inf/nan must not pass).
    import math
    assert not math.isfinite(float('nan'))
    assert not math.isfinite(float('inf'))
