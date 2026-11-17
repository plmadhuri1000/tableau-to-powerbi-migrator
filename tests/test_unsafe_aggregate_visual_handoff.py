"""An unsafe row-level DAX object must not suppress a separately verified aggregate."""
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from runtime_safe_artifact_builder import unsafe_measures_used_without_verified_aggregate

class AggregateVisualHandoffTests(unittest.TestCase):
    def setUp(self):
        self.unsafe = {'Current Period Amount'}
        self.source = {'Current Period Amount': '[Current Period Amount]'}
        self.coverage = {('[Current Period Amount]', 'sum'): {'dax_expression': 'SUM(Fact[Amount])'}}

    def test_exact_aggregate_use_not_suppressed(self):
        evidence = {'rows': '[ds].[sum:Current Period Amount:qk]', 'columns': '[ds].[mn:Order Date:qk]'}
        self.assertEqual(unsafe_measures_used_without_verified_aggregate(evidence, self.unsafe, self.source, self.coverage), [])

    def test_bare_usage_remains_suppressed(self):
        evidence = {'rows': '[Current Period Amount]'}
        self.assertEqual(unsafe_measures_used_without_verified_aggregate(evidence, self.unsafe, self.source, self.coverage), ['Current Period Amount'])

    def test_different_aggregation_remains_suppressed(self):
        evidence = {'rows': '[ds].[avg:Current Period Amount:qk]'}
        self.assertEqual(unsafe_measures_used_without_verified_aggregate(evidence, self.unsafe, self.source, self.coverage), ['Current Period Amount'])

    def test_mixed_aggregate_and_bare_use_remains_suppressed(self):
        evidence = {'rows': '[ds].[sum:Current Period Amount:qk] + [Current Period Amount]'}
        self.assertEqual(unsafe_measures_used_without_verified_aggregate(evidence, self.unsafe, self.source, self.coverage), ['Current Period Amount'])

    def test_context_only_dependency_does_not_suppress(self):
        evidence = {'rows': '[ds].[sum:Amount:qk]'}
        self.assertEqual(unsafe_measures_used_without_verified_aggregate(evidence, self.unsafe, self.source, {}), [])

if __name__ == '__main__': unittest.main()
