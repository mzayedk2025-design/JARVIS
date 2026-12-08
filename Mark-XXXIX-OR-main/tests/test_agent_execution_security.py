import unittest
from unittest.mock import patch

from agent.executor import AgentExecutor, _call_tool
from agent.error_handler import ErrorDecision
from agent.planner import PlanValidationError, validate_plan


class PlanValidationTests(unittest.TestCase):
    def test_rejects_missing_tool(self):
        with self.assertRaisesRegex(PlanValidationError, "missing a tool name"):
            validate_plan({"steps": [{"step": 1, "parameters": {}}]})

    def test_rejects_unknown_tool(self):
        with self.assertRaisesRegex(PlanValidationError, "unknown tool"):
            validate_plan({"steps": [{"step": 1, "tool": "not_a_tool"}]})

    def test_rejects_generated_code_tool(self):
        with self.assertRaisesRegex(PlanValidationError, "generated_code"):
            validate_plan({"steps": [{"step": 1, "tool": "generated_code"}]})


class AgentExecutorSecurityTests(unittest.TestCase):
    def test_unknown_tool_fails_without_fallback(self):
        with self.assertRaisesRegex(ValueError, "Unknown tool"):
            _call_tool("unknown_tool", {}, None)

    def test_generated_code_tool_is_disabled(self):
        with self.assertRaisesRegex(ValueError, "generated_code tool is disabled"):
            _call_tool("generated_code", {}, None)

    def test_invalid_initial_plan_is_rejected_before_dispatch(self):
        plan = {"steps": [{"step": 1, "tool": "not_a_tool"}]}
        with (
            patch("agent.executor.create_plan", return_value=plan),
            patch("agent.executor._call_tool") as call_tool,
        ):
            result = AgentExecutor().execute("Do a task")

        self.assertIn("Task plan rejected", result)
        self.assertIn("unknown tool", result)
        call_tool.assert_not_called()

    def test_invalid_recovery_plan_is_rejected_before_dispatch(self):
        initial_plan = {
            "steps": [
                {
                    "step": 1,
                    "tool": "web_search",
                    "description": "Search for a topic",
                    "parameters": {"query": "topic"},
                }
            ]
        }
        invalid_recovery_plans = (
            {"steps": [{"step": 2, "tool": "unknown_tool"}]},
            {"steps": [{"step": 2, "tool": "generated_code"}]},
            {"steps": [{"step": 2, "parameters": {}}]},
        )

        for recovery_plan in invalid_recovery_plans:
            with self.subTest(recovery_plan=recovery_plan):
                with (
                    patch("agent.executor.create_plan", return_value=initial_plan),
                    patch("agent.executor._call_tool", side_effect=RuntimeError("failed")) as call_tool,
                    patch(
                        "agent.executor.analyze_error",
                        return_value={"decision": ErrorDecision.REPLAN, "user_message": ""},
                    ),
                    patch("agent.executor.replan", return_value=recovery_plan),
                ):
                    result = AgentExecutor().execute("Do a task")

                self.assertIn("Revised task plan rejected", result)
                self.assertEqual(call_tool.call_count, 1)


if __name__ == "__main__":
    unittest.main()
