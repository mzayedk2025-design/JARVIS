import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from actions import computer_control
from agent.error_handler import ErrorDecision
from agent.executor import AgentExecutor, _validate_tool_result
from agent.planner import build_desktop_command_plan
from agent.task_queue import Task, TaskQueue, TaskStatus
from main import JarvisLive


class DesktopCommandPlanningTests(unittest.TestCase):
    def test_visible_screen_commands_get_structured_computer_control_plans(self):
        cases = {
            "Click Lab Notes": {
                "action": "screen_click",
                "description": "Lab Notes",
            },
            "Click the GitHub link": {
                "action": "screen_click",
                "description": "the GitHub link",
            },
            "Double-click the search icon": {
                "action": "screen_click",
                "description": "the search icon",
                "clicks": 2,
            },
            "Right-click the button in the top right": {
                "action": "screen_click",
                "description": "the button in the top right",
                "button": "right",
            },
            "Click at 300, 450": {
                "action": "screen_click",
                "x": 300,
                "y": 450,
            },
            "Scroll down three times": {
                "action": "scroll",
                "direction": "down",
                "amount": 3,
            },
            "Scroll up a little": {
                "action": "scroll",
                "direction": "up",
                "amount": 1,
            },
            "Scroll down to the bottom": {
                "action": "scroll_to_edge",
                "direction": "down",
            },
            "Keep scrolling down until I say stop": {
                "action": "scroll_continuously",
                "direction": "down",
            },
            "Open the next tab": {
                "action": "navigate",
                "direction": "next_tab",
            },
            "Go to the next page": {
                "action": "navigate",
                "direction": "next_page",
            },
        }
        for request, expected in cases.items():
            with self.subTest(request=request):
                plan = build_desktop_command_plan(request)
                self.assertIsNotNone(plan)
                self.assertEqual(
                    plan["steps"][0]["parameters"],
                    expected,
                )
                from actions.desktop import _validate_computer_control
                _validate_computer_control(plan["steps"][0]["parameters"])

    def test_live_web_search_misselection_routes_screen_click_to_computer_control(self):
        goal = "Click the GitHub link"
        ui = SimpleNamespace(
            muted=False,
            set_state=lambda _state: None,
            write_log=lambda _message: None,
        )
        jarvis = JarvisLive.__new__(JarvisLive)
        jarvis.ui = ui
        jarvis.speak = lambda _message: None
        jarvis.speak_error = lambda *_args: None
        jarvis._peek_latest_user_request = lambda: goal
        call = SimpleNamespace(
            name="web_search",
            args={"query": goal},
            id="screen-click-misroute",
        )

        class ImmediateLoop:
            async def run_in_executor(self, _executor, function):
                return function()

        with (
            patch.object(jarvis, "_audio_input_is_unreliable", return_value=False),
            patch.object(jarvis, "_has_pending_audio_command", return_value=False),
            patch("main.asyncio.get_event_loop", return_value=ImmediateLoop()),
            patch(
                "main.computer_control",
                return_value="Clicked GitHub and verified a visible change.",
            ) as control,
            patch("main.web_search_action") as web_search,
        ):
            response = asyncio.run(jarvis._execute_tool(call))

        self.assertIn("verified a visible change", response.response["result"])
        control.assert_called_once()
        self.assertEqual(
            control.call_args.kwargs["parameters"],
            {"action": "screen_click", "description": "the GitHub link"},
        )
        web_search.assert_not_called()

    def test_live_click_coordinates_are_replaced_with_target_resolution_unless_explicit(self):
        ui = SimpleNamespace(
            muted=False,
            set_state=lambda _state: None,
            write_log=lambda _message: None,
        )
        jarvis = JarvisLive.__new__(JarvisLive)
        jarvis.ui = ui
        jarvis.speak = lambda _message: None
        jarvis.speak_error = lambda *_args: None

        class ImmediateLoop:
            async def run_in_executor(self, _executor, function):
                return function()

        def invoke(request, args):
            jarvis._peek_latest_user_request = lambda: request
            call = SimpleNamespace(
                name="computer_control",
                args=args,
                id="screen-coordinate-guard",
            )
            with (
                patch.object(jarvis, "_audio_input_is_unreliable", return_value=False),
                patch.object(jarvis, "_has_pending_audio_command", return_value=False),
                patch("main.asyncio.get_event_loop", return_value=ImmediateLoop()),
                patch(
                    "main.computer_control",
                    return_value="Click verification failed: no visible change.",
                ) as control,
            ):
                asyncio.run(jarvis._execute_tool(call))
            return control.call_args.kwargs["parameters"]

        unrequested = invoke(
            "Click the search icon",
            {"action": "click", "x": 400, "y": 300},
        )
        self.assertEqual(
            unrequested,
            {"action": "screen_click", "description": "Click the search icon"},
        )

        explicit = invoke(
            "Click at 400, 300",
            {"action": "screen_click", "x": 111, "y": 222},
        )
        self.assertEqual(
            explicit,
            {"action": "screen_click", "x": 400, "y": 300},
        )

    def test_browser_and_settings_misselections_use_universal_screen_controls(self):
        cases = (
            ("browser_control", "Click Lab Notes", {"action": "screen_click", "description": "Lab Notes"}),
            ("computer_settings", "Scroll down three times", {"action": "scroll", "direction": "down", "amount": 3}),
            ("desktop_control", "Click Lab Notes", {"action": "screen_click", "description": "Lab Notes"}),
        )

        class ImmediateLoop:
            async def run_in_executor(self, _executor, function):
                return function()

        for tool_name, goal, expected in cases:
            with self.subTest(tool_name=tool_name):
                ui = SimpleNamespace(
                    muted=False,
                    set_state=lambda _state: None,
                    write_log=lambda _message: None,
                )
                jarvis = JarvisLive.__new__(JarvisLive)
                jarvis.ui = ui
                jarvis.speak = lambda _message: None
                jarvis.speak_error = lambda *_args: None
                jarvis._peek_latest_user_request = lambda: goal
                call = SimpleNamespace(
                    name=tool_name,
                    args=(
                        {"action": "click"}
                        if tool_name == "browser_control"
                        else {"action": "scroll_down"}
                        if tool_name == "computer_settings"
                        else {"task": goal}
                    ),
                    id="universal-screen-routing",
                )
                with (
                    patch.object(jarvis, "_audio_input_is_unreliable", return_value=False),
                    patch.object(jarvis, "_has_pending_audio_command", return_value=False),
                    patch("main.asyncio.get_event_loop", return_value=ImmediateLoop()),
                    patch("main.computer_control", return_value="verified") as control,
                    patch("main.browser_control") as browser,
                    patch("main.computer_settings") as settings,
                    patch("main.desktop_control") as desktop_control,
                ):
                    response = asyncio.run(jarvis._execute_tool(call))

                self.assertEqual(response.response["result"], "verified")
                self.assertEqual(control.call_args.kwargs["parameters"], expected)
                browser.assert_not_called()
                settings.assert_not_called()
                desktop_control.assert_not_called()

    def test_undo_request_gets_a_deterministic_context_plan(self):
        plan = build_desktop_command_plan("Undo the task.")

        self.assertEqual(len(plan["steps"]), 1)
        self.assertEqual(plan["steps"][0]["tool"], "computer_control")
        self.assertEqual(plan["steps"][0]["parameters"], {"action": "undo"})

    def test_open_app_and_write_creates_sequential_verified_plan(self):
        plan = build_desktop_command_plan("Open Notepad and write hello boss.")

        self.assertIsNotNone(plan)
        steps = plan["steps"]
        self.assertEqual(
            [step["tool"] for step in steps],
            [
                "open_app",
                "computer_control",
                "computer_control",
                "computer_control",
                "computer_control",
            ],
        )
        self.assertEqual(steps[0]["parameters"], {"app_name": "Notepad"})
        self.assertEqual(steps[1]["parameters"]["action"], "wait")
        self.assertEqual(steps[2]["parameters"], {
            "action": "focus_window",
            "title": "Notepad",
        })
        self.assertEqual(steps[3]["parameters"], {
            "action": "type",
            "text": "hello boss",
        })
        self.assertEqual(steps[4]["parameters"], {
            "action": "verify_text",
            "text": "hello boss",
            "title": "Notepad",
        })
        self.assertTrue(all(step["critical"] for step in steps))

    def test_executor_does_not_dispatch_web_search_for_compound_desktop_goal(self):
        def execute(tool, parameters, _speak):
            if tool == "open_app":
                return "Opened Notepad successfully; window verified."
            action = parameters["action"]
            if action == "wait":
                return "Waited 1.0s"
            if action == "focus_window":
                return "Focused window: Untitled - Notepad"
            if action == "type":
                return "Typed: hello boss"
            if action == "verify_text":
                return "Verified text visible: hello boss"
            self.fail(f"Unexpected desktop action: {action}")

        with (
            patch("agent.executor.create_plan") as create_plan,
            patch("agent.executor._call_tool", side_effect=execute) as call_tool,
            patch.object(AgentExecutor, "_summarize", return_value="Desktop task verified."),
        ):
            result = AgentExecutor().execute("Open Notepad and write hello boss.")

        self.assertEqual(result, "Desktop task verified.")
        create_plan.assert_not_called()
        self.assertEqual(
            [call.args[0] for call in call_tool.call_args_list],
            [
                "open_app",
                "computer_control",
                "computer_control",
                "computer_control",
                "computer_control",
            ],
        )

    def test_agent_generated_click_coordinates_use_target_resolution(self):
        goal = "Click the search icon"
        plan = {
            "steps": [
                {
                    "step": 1,
                    "tool": "computer_control",
                    "description": "Click the search icon",
                    "parameters": {"action": "click", "x": 400, "y": 300},
                }
            ]
        }
        with (
            patch("agent.executor.build_desktop_command_plan", return_value=None),
            patch("agent.executor.create_plan", return_value=plan),
            patch(
                "agent.executor._call_tool",
                return_value="Clicked Search and verified a visible change.",
            ) as call_tool,
            patch.object(AgentExecutor, "_summarize", return_value="Search opened."),
        ):
            result = AgentExecutor().execute(goal)

        self.assertEqual(result, "Search opened.")
        self.assertEqual(
            call_tool.call_args.args[1],
            {"action": "screen_click", "description": "Click the search icon"},
        )

    def test_failed_or_unverified_desktop_action_never_summarizes_as_success(self):
        plan = build_desktop_command_plan("Open Notepad and write hello boss.")

        def execute(tool, parameters, _speak):
            if tool == "open_app":
                return "Opened Notepad successfully; window verified."
            if parameters["action"] == "wait":
                return "Waited 1.0s"
            if parameters["action"] == "focus_window":
                return "Focused window: Untitled - Notepad"
            if parameters["action"] == "type":
                return "Typed: hello boss"
            return "Text verification failed: expected text is not visibly confirmed."

        with (
            patch("agent.executor.create_plan") as create_plan,
            patch("agent.executor._call_tool", side_effect=execute),
            patch(
                "agent.executor.analyze_error",
                return_value={
                    "decision": ErrorDecision.REPLAN,
                    "user_message": "",
                    "reason": "verification failed",
                },
            ),
            patch.object(AgentExecutor, "_summarize") as summarize,
        ):
            result = AgentExecutor().execute("Open Notepad and write hello boss.")

        self.assertIn("Desktop task failed", result)
        self.assertIn("verify_text", plan["steps"][-1]["parameters"]["action"])
        create_plan.assert_not_called()
        summarize.assert_not_called()

    def test_zero_search_results_are_not_a_successful_tool_result(self):
        with self.assertRaisesRegex(RuntimeError, "returned no results"):
            _validate_tool_result(
                "web_search",
                {"query": "Open Notepad and write hello boss"},
                "No results found for: Open Notepad and write hello boss",
            )

    def test_failed_screen_click_is_not_a_successful_tool_result(self):
        with self.assertRaisesRegex(RuntimeError, "Click verification failed"):
            _validate_tool_result(
                "computer_control",
                {"action": "screen_click"},
                "Click verification failed: no visible change could be verified.",
            )

    def test_live_web_search_misselection_is_routed_to_desktop_executor(self):
        goal = "Open Notepad and write hello boss."
        ui = SimpleNamespace(
            muted=False,
            set_state=lambda _state: None,
            write_log=lambda _message: None,
        )
        jarvis = JarvisLive.__new__(JarvisLive)
        jarvis.ui = ui
        jarvis.speak = lambda _message: None
        jarvis.speak_error = lambda *_args: None
        jarvis._peek_latest_user_request = lambda: goal
        call = SimpleNamespace(
            name="web_search",
            args={"query": goal},
            id="desktop-misroute",
        )

        class ImmediateLoop:
            async def run_in_executor(self, _executor, function):
                return function()

        with (
            patch.object(jarvis, "_audio_input_is_unreliable", return_value=False),
            patch.object(jarvis, "_has_pending_audio_command", return_value=False),
            patch("main.asyncio.get_event_loop", return_value=ImmediateLoop()),
            patch(
                "agent.executor.AgentExecutor.execute",
                return_value="Desktop task verified.",
            ) as execute,
            patch("main.web_search_action") as web_search,
        ):
            response = asyncio.run(jarvis._execute_tool(call))

        self.assertEqual(response.response["result"], "Desktop task verified.")
        execute.assert_called_once()
        self.assertEqual(execute.call_args.kwargs["goal"], goal)
        web_search.assert_not_called()

    def test_visible_text_verification_requires_exact_text_and_target_window(self):
        with (
            patch.object(computer_control, "_active_window_title", return_value="Untitled - Notepad"),
            patch.object(computer_control, "_observe_screen", return_value="Visible text: hello boss"),
        ):
            verified = computer_control._verify_visible_text("hello boss", "Notepad")
        self.assertEqual(verified, "Verified text visible: hello boss")

        with (
            patch.object(computer_control, "_active_window_title", return_value="Untitled - Notepad"),
            patch.object(computer_control, "_observe_screen", return_value="Visible text: hello"),
        ):
            not_verified = computer_control._verify_visible_text("hello boss", "Notepad")
        self.assertTrue(not_verified.startswith("Text verification failed"))

        with patch.object(computer_control, "_active_window_title", return_value="Chrome"):
            wrong_window = computer_control._verify_visible_text("hello boss", "Notepad")
        self.assertIn("active window is not", wrong_window)


class TaskQueueOutcomeTests(unittest.TestCase):
    def test_executor_failure_result_marks_task_failed_not_completed(self):
        task = Task(
            priority=2,
            created_at=1.0,
            task_id="test-task",
            goal="Open Notepad and write hello boss.",
        )
        queue = TaskQueue()
        queue._active_count = 1

        class FailedExecutor:
            def execute(self, **_kwargs):
                return "Desktop task failed; the requested actions were not all verified."

        queue._get_executor = lambda: FailedExecutor()
        queue._run_task(task)

        self.assertEqual(task.status, TaskStatus.FAILED)
        self.assertIn("Desktop task failed", task.error)
        self.assertIsNone(task.result)


if __name__ == "__main__":
    unittest.main()
