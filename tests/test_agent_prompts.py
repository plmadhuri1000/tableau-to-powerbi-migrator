import importlib
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from ai_client import _combined_prompt

AGENTS = {
    "ai_assessment": "build_system_prompt",
    "data_model_agent": "build_strategy_system_prompt",
    "dax_agent": "build_dax_system_prompt",
    "visual_agent": "build_visual_system_prompt",
    "review_agent": "system_prompt",
    "documentation_agent": "system_prompt",
}


class PromptTests(unittest.TestCase):
    def test_governance_text_has_no_escaped_quotes(self):
        prompt = _combined_prompt("system", "user")
        self.assertNotIn('\\"', prompt)
        self.assertIn('names such as "Sheet 12". Do not improve', prompt)

    def test_every_agent_prompt_is_non_empty_and_names_no_sample_workbook(self):
        forbidden = ["superstore", "portifolio", "netflix", "tableau assignment", "customer group", "kpi field"]
        for module_name, function_name in AGENTS.items():
            text = getattr(importlib.import_module(module_name), function_name)()
            self.assertGreater(len(text), 500, module_name)
            for word in forbidden:
                self.assertNotIn(word, text.lower(), f"{module_name} mentions {word}")

    def test_visual_prompt_states_the_dimension_switch_rule(self):
        text = importlib.import_module("visual_agent").build_visual_system_prompt()
        self.assertIn("dimension switch", text)

    def test_global_ai_policy_prohibits_fabricated_visual_bindings(self):
        text = _combined_prompt('system', 'user')
        self.assertIn('Never choose an unrelated measure', text)
        self.assertIn('Do not claim numerical parity', text)

    def test_dax_prompt_keeps_its_safety_rules(self):
        text = importlib.import_module("dax_agent").build_dax_system_prompt()
        self.assertIn("Return JSON only.", text)
        self.assertIn("Do not invent tables, columns", text)


if __name__ == "__main__":
    unittest.main()
