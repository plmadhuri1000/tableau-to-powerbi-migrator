"""Regressions for generic DAX parsing, batching and AI request handling."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import dax_agent


def test_preserve_string_literal_whitespace():
    assert dax_agent.normalize_expression_text('  IF (  [X] = "A  B",  1,  0 )  ') == 'IF ( [X] = "A  B", 1, 0 )'


def test_tableau_function_words_in_dax_string_do_not_trigger():
    assert not dax_agent.formula_matches_any('IF([X] = "LOOKUP( and { FIXED", 1, 0)', dax_agent.TABLEAU_ONLY_PATTERNS)
    assert dax_agent.formula_matches_any('IF([X] = "LOOKUP(", LOOKUP([X]), 0)', dax_agent.TABLEAU_ONLY_PATTERNS)


def test_fake_table_and_column_in_dax_string_are_ignored():
    source = 'IF([Text] = "\'Fake\'[Missing]", \'Actual\'[Revenue], 0)'
    assert dax_agent.extract_quoted_table_names(source) == ['Actual']
    assert dax_agent.extract_qualified_column_references(source) == [('Actual', 'Revenue')]


def test_batch_size_is_validated():
    for invalid in (0, -1, True, 1.2, None):
        try:
            list(dax_agent.chunks([1, 2], invalid))
        except ValueError:
            continue
        raise AssertionError(f"Unexpectedly accepted batch size {invalid!r}")
    assert list(dax_agent.chunks([1, 2, 3], 2)) == [[1, 2], [3]]
