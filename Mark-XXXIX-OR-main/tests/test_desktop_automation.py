import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from actions import computer_control, computer_settings, confirmation, file_controller, open_app, send_message
from agent.executor import (
    AgentExecutor,
    ConfirmationRequired,
    _inject_context,
    _validate_tool_result,
)


class ComputerControlTests(unittest.TestCase):
    def tearDown(self):
        computer_control._store_drawing_session(None)

    def test_type_pastes_unicode_and_multiline_text(self):
        with (
            patch.object(computer_control, "_require_pyautogui"),
            patch.object(computer_control, "_PYPERCLIP", True),
            patch.object(computer_control.pyperclip, "copy") as copy,
            patch.object(computer_control.pyautogui, "hotkey") as hotkey,
            patch.object(computer_control.time, "sleep"),
        ):
            result = computer_control._type("നമസ്കാരം\nJARVIS")

        self.assertIn("Typed:", result)
        copy.assert_called_once_with("നമസ്കാരം\nJARVIS")
        hotkey.assert_called_once_with("ctrl", "v")

    def test_draw_path_drags_through_each_point(self):
        points = [{"x": 10, "y": 20}, {"x": 30, "y": 40}]
        with (
            patch.object(computer_control, "_require_pyautogui"),
            patch.object(computer_control.pyautogui, "size", return_value=(100, 100)),
            patch.object(computer_control.pyautogui, "moveTo") as move,
            patch.object(computer_control.pyautogui, "dragTo") as drag,
        ):
            result = computer_control._draw_path(points)

        self.assertIn("2 points", result)
        move.assert_called_once_with(10, 20)
        drag.assert_called_once_with(30, 40, duration=1.0, button="left")

    def test_paint_canvas_uses_largest_white_region_in_paint_window(self):
        import numpy as np
        from PIL import Image

        screenshot = np.full((220, 260, 3), 245, dtype=np.uint8)
        screenshot[40:180, 50:230] = 255
        window = SimpleNamespace(left=20, top=20, width=220, height=180)
        with (
            patch.object(computer_control, "_paint_window", return_value=window),
            patch.object(computer_control.pyautogui, "screenshot", return_value=Image.fromarray(screenshot)),
        ):
            canvas = computer_control._find_paint_canvas()

        self.assertIsNotNone(canvas)
        self.assertEqual(canvas, (50, 40, 180, 140))

    def test_paint_canvas_uses_uia_bounds_when_image_covers_white_regions(self):
        window = SimpleNamespace(_hWnd=123, left=20, top=30, width=900, height=700)
        expected = (120, 180, 760, 500)
        with (
            patch.object(computer_control, "_paint_window", return_value=window),
            patch.object(
                computer_control,
                "_find_paint_canvas_uia",
                return_value=expected,
            ) as find_uia,
        ):
            canvas = computer_control._find_paint_canvas()

        self.assertEqual(canvas, expected)
        find_uia.assert_called_once_with(window)

    def test_paint_robot_draws_only_after_finding_a_blank_canvas(self):
        window = SimpleNamespace(activate=lambda: None, maximize=lambda: None)
        with (
            patch.object(computer_control, "_get_os", return_value="windows"),
            patch.object(computer_control, "_paint_window", return_value=window),
            patch.object(computer_control, "_activate_paint_window", return_value=None),
            patch.object(computer_control, "_active_window_title", return_value="Untitled - Paint"),
            patch.object(computer_control, "_find_paint_canvas", return_value=(100, 100, 800, 600)),
            patch.object(computer_control, "_paint_canvas_is_blank", side_effect=[True, False]),
            patch.object(computer_control, "_select_paint_pencil", return_value=None),
            patch.object(computer_control, "_select_paint_color", return_value=None),
            patch.object(computer_control, "_draw_path") as draw_path,
            patch.object(computer_control.pyautogui, "click"),
            patch.object(computer_control.time, "sleep"),
        ):
            result = computer_control._draw_paint_robot()

        self.assertIn("Drew a robot", result)
        self.assertEqual(draw_path.call_count, 11)

    def test_paint_robot_does_not_change_nonblank_canvas(self):
        window = SimpleNamespace(activate=lambda: None, maximize=lambda: None)
        with (
            patch.object(computer_control, "_get_os", return_value="windows"),
            patch.object(computer_control, "_paint_window", return_value=window),
            patch.object(computer_control, "_activate_paint_window", return_value=None),
            patch.object(computer_control, "_active_window_title", return_value="Untitled - Paint"),
            patch.object(computer_control, "_find_paint_canvas", return_value=(100, 100, 800, 600)),
            patch.object(computer_control, "_paint_canvas_is_blank", return_value=False),
            patch.object(computer_control, "_select_paint_color", return_value=None),
            patch.object(computer_control, "_draw_path") as draw_path,
            patch.object(computer_control.time, "sleep"),
        ):
            result = computer_control._draw_paint_robot()

        self.assertIn("already contains artwork", result)
        draw_path.assert_not_called()

    def test_spacecraft_draw_uses_multiple_strokes_and_verifies_canvas_change(self):
        import numpy as np

        window = SimpleNamespace(
            activate=lambda: None,
            maximize=lambda: None,
            isMinimized=False,
        )
        before = np.full((1200, 1600, 3), 255, dtype=np.uint8)
        after = before.copy()
        after[300:450, 350:650] = 0
        with (
            patch.object(computer_control, "_get_os", return_value="windows"),
            patch.object(computer_control, "_paint_window", return_value=window),
            patch.object(computer_control, "_activate_paint_window", return_value=None),
            patch.object(computer_control, "_active_window_title", return_value="Untitled - Paint"),
            patch.object(computer_control, "_find_paint_canvas", return_value=(100, 100, 1000, 800)),
            patch.object(computer_control, "_select_paint_pencil", return_value=None),
            patch.object(computer_control, "_select_paint_color", return_value=None),
            patch.object(computer_control, "_draw_path", return_value="Drew a path with 10 points.") as draw_path,
            patch.object(computer_control.pyautogui, "screenshot", side_effect=[before, after]),
            patch.object(computer_control.time, "sleep"),
        ):
            result = computer_control._draw_paint_spacecraft()

        self.assertIn("Drew and verified a spacecraft", result)
        self.assertGreaterEqual(draw_path.call_count, 15)

    def test_spacecraft_drawing_does_not_report_success_without_canvas_changes(self):
        import numpy as np

        window = SimpleNamespace(
            activate=lambda: None,
            maximize=lambda: None,
            isMinimized=False,
        )
        unchanged = np.full((1200, 1600, 3), 255, dtype=np.uint8)
        with (
            patch.object(computer_control, "_get_os", return_value="windows"),
            patch.object(computer_control, "_paint_window", return_value=window),
            patch.object(computer_control, "_activate_paint_window", return_value=None),
            patch.object(computer_control, "_active_window_title", return_value="Untitled - Paint"),
            patch.object(computer_control, "_find_paint_canvas", return_value=(100, 100, 1000, 800)),
            patch.object(computer_control, "_select_paint_pencil", return_value=None),
            patch.object(computer_control, "_select_paint_color", return_value=None),
            patch.object(computer_control, "_draw_path", return_value="Drew a path with 10 points."),
            patch.object(computer_control.pyautogui, "screenshot", side_effect=[unchanged, unchanged.copy()]),
            patch.object(computer_control.time, "sleep"),
        ):
            result = computer_control._draw_paint_spacecraft()

        self.assertTrue(result.startswith("Paint spacecraft drawing failed:"))

    def test_draw_spacecraft_action_is_registered(self):
        with patch.object(
            computer_control,
            "_draw_paint_spacecraft",
            return_value="Drew and verified a spacecraft.",
        ) as draw:
            result = computer_control.computer_control({"action": "draw_spacecraft"})

        self.assertEqual(result, "Drew and verified a spacecraft.")
        draw.assert_called_once_with()

    def test_drawing_plan_accepts_supported_primitives_and_colors(self):
        plan = {
            "operations": [
                {"type": "line", "points": [[0.1, 0.2], [0.8, 0.2]], "color": "blue"},
                {"type": "rectangle", "points": [[0.2, 0.3], [0.8, 0.9]]},
                {"type": "ellipse", "points": [[0.4, 0.4], [0.6, 0.6]]},
                {"type": "polygon", "points": [[0.1, 0.1], [0.2, 0.2], [0.3, 0.1]]},
                {"type": "curve", "points": [[0.1, 0.5], [0.2, 0.3], [0.8, 0.7], [0.9, 0.5]]},
            ]
        }

        operations = computer_control._validate_drawing_plan(plan)

        self.assertEqual(len(operations), 5)
        self.assertEqual(operations[0]["color"], "blue")
        self.assertEqual(operations[1]["color"], "black")

    def test_drawing_plan_generation_requests_json_from_gemini(self):
        response_text = '{"operations":[{"type":"line","points":[[0.1,0.2],[0.8,0.2]]}]}'
        subjects = (
            "a car",
            "a house",
            "a robot",
            "a spaceship",
            "a mountain landscape",
        )
        with (
            patch.object(computer_control, "_load_config", return_value={"gemini_api_key": "test-key"}),
            patch("google.genai.Client") as client_class,
        ):
            client = client_class.return_value
            client.models.generate_content.return_value = SimpleNamespace(text=response_text)

            plans = [
                computer_control._generate_drawing_plan(subject)
                for subject in subjects
            ]

        self.assertTrue(all(plan["operations"][0]["type"] == "line" for plan in plans))
        calls = client.models.generate_content.call_args_list
        self.assertEqual(len(calls), len(subjects))
        for call, subject in zip(calls, subjects):
            self.assertEqual(call.kwargs["model"], computer_control.DRAWING_PLAN_MODEL)
            self.assertEqual(call.kwargs["config"].response_mime_type, "application/json")
            self.assertEqual(call.kwargs["config"].response_schema.type, "OBJECT")
            self.assertIn(subject, call.kwargs["contents"])
        http_options = client_class.call_args.kwargs["http_options"]
        self.assertEqual(http_options.timeout, computer_control.DRAWING_PLAN_TIMEOUT_MS)
        self.assertEqual(http_options.retry_options.attempts, 1)

    def test_gemini_503_retries_then_uses_configured_openrouter(self):
        response_text = '{"operations":[{"type":"line","points":[[0.1,0.2],[0.8,0.2]],"color":"black"}]}'
        with (
            patch.object(
                computer_control,
                "_load_config",
                return_value={
                    "gemini_api_key": "test-key",
                    "openrouter_api_key": "configured-key",
                },
            ),
            patch("google.genai.Client") as client_class,
            patch.object(computer_control, "_generate_openrouter_drawing_plan") as openrouter,
            patch.object(computer_control.time, "sleep"),
        ):
            client = client_class.return_value
            client.models.generate_content.side_effect = [
                RuntimeError("503 UNAVAILABLE: model is at capacity"),
                RuntimeError("503 UNAVAILABLE: model is at capacity"),
                RuntimeError("503 UNAVAILABLE: model is at capacity"),
            ]
            openrouter.return_value = {
                "operations": [
                    {
                        "type": "line",
                        "points": [[0.1, 0.2], [0.8, 0.2]],
                        "color": "black",
                    }
                ]
            }

            plan = computer_control._generate_drawing_plan("Draw a house.")

        self.assertEqual(client.models.generate_content.call_count, 3)
        openrouter.assert_called_once()
        self.assertEqual(plan["_planner_provider"], "OpenRouter openrouter/free")

    def test_local_house_drawing_does_not_call_ai_planner(self):
        import numpy as np

        before = np.full((300, 500, 3), 255, dtype=np.uint8)
        after = before.copy()
        after[30:270, 100:400] = 0
        with (
            patch.object(computer_control, "_generate_drawing_plan") as planner,
            patch.object(computer_control.time, "sleep"),
            patch.object(
                computer_control,
                "_prepare_paint_canvas",
                return_value=((100, 100, 500, 300), None),
            ),
            patch.object(computer_control, "_select_paint_pencil", return_value=None),
            patch.object(computer_control, "_select_paint_color", return_value=None),
            patch.object(
                computer_control,
                "_capture_paint_canvas",
                side_effect=[before, after],
            ),
            patch.object(
                computer_control,
                "_draw_path",
                return_value="Drew a path with 5 points.",
            ) as draw_path,
        ):
            result = computer_control._draw_paint_object("Draw a simple house in Paint.")

        self.assertIn("Drew and verified", result)
        self.assertIn("Local house drawing engine", result)
        planner.assert_not_called()
        self.assertGreater(draw_path.call_count, 1)

    def test_local_car_drawing_skips_gemini_and_openrouter(self):
        import numpy as np

        before = np.full((300, 500, 3), 255, dtype=np.uint8)
        after = before.copy()
        after[30:270, 100:400] = 0
        activity_log = []
        player = SimpleNamespace(write_log=activity_log.append)
        with (
            patch.object(
                computer_control,
                "_load_config",
                return_value={
                    "gemini_api_key": "test-key",
                    "openrouter_api_key": "configured-key",
                },
            ),
            patch("google.genai.Client") as client_class,
            patch.object(
                computer_control,
                "_generate_openrouter_drawing_plan",
                side_effect=RuntimeError(
                    "authentication_error HTTP 401; response body: invalid key"
                ),
            ) as openrouter,
            patch.object(computer_control.time, "sleep"),
            patch.object(
                computer_control,
                "_prepare_paint_canvas",
                return_value=((100, 100, 500, 300), None),
            ),
            patch.object(computer_control, "_select_paint_pencil", return_value=None),
            patch.object(computer_control, "_select_paint_color", return_value=None),
            patch.object(
                computer_control,
                "_capture_paint_canvas",
                side_effect=[before, after],
            ),
            patch.object(
                computer_control,
                "_draw_path",
                return_value="Drew a path with 5 points.",
            ) as draw_path,
            patch.object(computer_control.traceback, "print_exc"),
        ):
            client_class.return_value.models.generate_content.side_effect = (
                RuntimeError("504 DEADLINE_EXCEEDED: Gemini timed out")
            )
            result = computer_control._draw_paint_object(
                "Draw a car in Paint.",
                player=player,
            )

        self.assertIn("Drew and verified", result)
        self.assertIn("Local car drawing engine", result)
        self.assertEqual(client_class.return_value.models.generate_content.call_count, 0)
        openrouter.assert_not_called()
        self.assertGreater(draw_path.call_count, 1)
        self.assertFalse(any("504 DEADLINE_EXCEEDED" in message for message in activity_log))
        self.assertFalse(any("authentication_error HTTP 401" in message for message in activity_log))

    def test_modification_planner_receives_session_and_requests_only_new_strokes(self):
        response_text = '{"operations":[{"type":"ellipse","points":[[0.2,0.3],[0.3,0.4]],"color":"yellow"}]}'
        session = {
            "application": "Paint",
            "subject": "car",
            "canvas_dimensions": {"width": 500, "height": 300},
            "operations": [
                {"type": "line", "points": [(0.2, 0.6), (0.8, 0.6)], "color": "red"}
            ],
            "modifications": [],
        }
        with (
            patch.object(computer_control, "_load_config", return_value={"gemini_api_key": "test-key"}),
            patch("google.genai.Client") as client_class,
        ):
            client = client_class.return_value
            client.models.generate_content.return_value = SimpleNamespace(text=response_text)
            plan = computer_control._generate_drawing_plan(
                "Add headlights to the car.",
                drawing_session=session,
            )

        self.assertEqual(plan["operations"][0]["type"], "ellipse")
        prompt = client.models.generate_content.call_args.kwargs["contents"]
        self.assertIn("Add headlights to the car.", prompt)
        self.assertIn("drawing_subject", prompt)
        self.assertIn("only the new strokes", prompt.casefold())
        self.assertIn("previously_completed_operations", prompt)

    def test_incremental_edit_executes_only_new_operations_and_updates_context(self):
        import numpy as np

        session = {
            "subject": "car",
            "application": "Paint",
            "canvas_dimensions": {"width": 500, "height": 300},
            "operations": [
                {"type": "line", "points": [(0.2, 0.6), (0.8, 0.6)], "color": "red"}
            ],
            "modifications": [],
            "latest_request": "Draw a car.",
        }
        computer_control._store_drawing_session(session)
        before = np.full((300, 500, 3), 255, dtype=np.uint8)
        before[100:120, 100:300] = 0
        after = before.copy()
        after[145:170, 140:165] = [255, 255, 0]
        plan = {
            "operations": [
                {"type": "ellipse", "points": [[0.28, 0.48], [0.34, 0.54]], "color": "yellow"}
            ]
        }
        with (
            patch.object(
                computer_control,
                "_prepare_paint_canvas",
                return_value=((0, 0, 500, 300), None),
            ),
            patch.object(computer_control, "_capture_paint_canvas", side_effect=[before, after]),
            patch.object(computer_control, "_generate_drawing_plan", return_value=plan) as generate,
            patch.object(computer_control, "_select_paint_pencil", return_value=None),
            patch.object(computer_control, "_select_paint_color", return_value=None),
            patch.object(computer_control, "_draw_path", return_value="Drew a path with 21 points.") as draw_path,
            patch.object(computer_control.time, "sleep"),
        ):
            result = computer_control._draw_paint_object("Add headlights to the car.")

        self.assertIn("Drew and verified modification", result)
        self.assertGreater(draw_path.call_count, 0)
        generate.assert_not_called()
        updated_session = computer_control._get_drawing_session()
        self.assertEqual(len(updated_session["operations"]), 3)
        self.assertEqual(updated_session["modifications"][-1]["request"], "Add headlights to the car.")
        self.assertEqual(updated_session["latest_request"], "Add headlights to the car.")

    def test_modification_uses_local_geometric_fallback_when_ai_providers_fail(self):
        import numpy as np

        session = {
            "subject": "car",
            "application": "Paint",
            "canvas_dimensions": {"width": 500, "height": 300},
            "operations": [
                {"type": "polygon", "points": [[0.15, 0.6], [0.5, 0.3], [0.85, 0.6]], "color": "black"}
            ],
            "modifications": [],
            "latest_request": "Draw a car.",
        }
        computer_control._store_drawing_session(session)
        before = np.full((300, 500, 3), 255, dtype=np.uint8)
        before[100:120, 100:300] = 0
        after = before.copy()
        after[160:180, 90:130] = [255, 255, 0]
        with (
            patch.object(
                computer_control,
                "_prepare_paint_canvas",
                return_value=((0, 0, 500, 300), None),
            ),
            patch.object(computer_control, "_capture_paint_canvas", side_effect=[before, after]),
            patch.object(
                computer_control,
                "_generate_drawing_plan",
                side_effect=computer_control.DrawingPlannerError(
                    "AI drawing providers",
                    "Gemini 503 and OpenRouter unavailable",
                ),
            ) as planner,
            patch.object(computer_control, "_select_paint_pencil", return_value=None),
            patch.object(computer_control, "_select_paint_color", return_value=None),
            patch.object(
                computer_control,
                "_draw_path",
                return_value="Drew a path with 21 points.",
            ) as draw_path,
            patch.object(computer_control.time, "sleep"),
            patch.object(computer_control.traceback, "print_exc"),
        ):
            result = computer_control._draw_paint_object("Add headlights to the car.")

        self.assertIn("Drew and verified modification", result)
        self.assertIn("local geometric modification fallback", result)
        self.assertEqual(draw_path.call_count, 2)
        planner.assert_not_called()
        updated_session = computer_control._get_drawing_session()
        self.assertEqual(updated_session["modifications"][-1]["request"], "Add headlights to the car.")

    def test_partial_modification_execution_is_preserved_in_session_context(self):
        import numpy as np

        session = {
            "subject": "car",
            "application": "Paint",
            "canvas_dimensions": {"width": 500, "height": 300},
            "operations": [
                {"type": "line", "points": [(0.2, 0.6), (0.8, 0.6)], "color": "red"}
            ],
            "modifications": [],
            "latest_request": "Draw a car.",
        }
        computer_control._store_drawing_session(session)
        before = np.full((300, 500, 3), 255, dtype=np.uint8)
        before[100:120, 100:300] = 0
        plan = {
            "operations": [
                {"type": "ellipse", "points": [[0.28, 0.48], [0.34, 0.54]], "color": "yellow"},
                {"type": "line", "points": [[0.2, 0.7], [0.8, 0.7]], "color": "black"},
            ]
        }
        with (
            patch.object(
                computer_control,
                "_prepare_paint_canvas",
                return_value=((0, 0, 500, 300), None),
            ),
            patch.object(computer_control, "_capture_paint_canvas", return_value=before),
            patch.object(computer_control, "_generate_drawing_plan", return_value=plan),
            patch.object(computer_control, "_select_paint_pencil", return_value=None),
            patch.object(
                computer_control,
                "_execute_drawing_operations",
                return_value=("operation 2: simulated failure", 1),
            ),
        ):
            result = computer_control._draw_paint_object("Add headlights to the car.")

        self.assertIn("simulated failure", result)
        updated_session = computer_control._get_drawing_session()
        self.assertEqual(len(updated_session["operations"]), 2)
        self.assertEqual(updated_session["modifications"][-1]["operation_count"], 1)
        self.assertFalse(updated_session["modifications"][-1]["verified"])

    def test_six_step_car_drawing_and_edits_share_one_canvas_session(self):
        import numpy as np

        requests = (
            "Draw a car in Paint.",
            "Add headlights to the car.",
            "Add windows to the car.",
            "Add a road underneath the car.",
            "Add trees beside the road.",
            "Change the car colour to red.",
        )
        plans = [
            {"operations": [{"type": "line", "points": [[0.2, 0.6], [0.8, 0.6]], "color": "black"}]},
            {"operations": [{"type": "ellipse", "points": [[0.2, 0.5], [0.25, 0.55]], "color": "yellow"}]},
            {"operations": [{"type": "rectangle", "points": [[0.4, 0.3], [0.6, 0.45]], "color": "blue"}]},
            {"operations": [{"type": "line", "points": [[0.05, 0.85], [0.95, 0.85]], "color": "gray"}]},
            {"operations": [{"type": "polyline", "points": [[0.1, 0.7], [0.12, 0.45], [0.14, 0.7]], "color": "green"}]},
            {"operations": [
                {"type": "line", "points": [[0.2, 0.6], [0.8, 0.6]], "color": "white"},
                {"type": "line", "points": [[0.2, 0.6], [0.8, 0.6]], "color": "red"},
            ]},
        ]
        snapshots = [np.full((300, 500, 3), 255, dtype=np.uint8)]
        for index in range(len(requests)):
            image = snapshots[-1].copy()
            image[20 + index * 5:60 + index * 5, 40:100 + index * 10] = (
                [255, 0, 0] if index else [0, 0, 0]
            )
            snapshots.append(image)
        capture_results = [image for pair in zip(snapshots[:-1], snapshots[1:]) for image in pair]

        with (
            patch.object(
                computer_control,
                "_prepare_paint_canvas",
                return_value=((0, 0, 500, 300), None),
            ),
            patch.object(computer_control, "_capture_paint_canvas", side_effect=capture_results),
            patch.object(computer_control, "_generate_drawing_plan", side_effect=plans) as generate,
            patch.object(computer_control, "_select_paint_pencil", return_value=None),
            patch.object(computer_control, "_select_paint_color", return_value=None),
            patch.object(computer_control, "_draw_path", return_value="Drew a path with 5 points.") as draw_path,
            patch.object(computer_control.time, "sleep"),
        ):
            results = [
                computer_control._draw_paint_object(request)
                for request in requests
            ]

        self.assertTrue(all(result.startswith("Drew and verified") for result in results))
        generate.assert_not_called()
        self.assertGreater(draw_path.call_count, 0)
        session = computer_control._get_drawing_session()
        self.assertEqual(session["subject"], "car")
        self.assertGreater(len(session["operations"]), 7)
        self.assertEqual(len(session["modifications"]), 5)
        self.assertEqual(session["latest_request"], requests[-1])

    def test_undo_and_clear_are_separate_canvas_operations(self):
        import numpy as np

        before = np.full((100, 100, 3), 255, dtype=np.uint8)
        before[20:40, 20:40] = 0
        after = np.full((100, 100, 3), 255, dtype=np.uint8)
        canvas = (0, 0, 100, 100)
        session = {
            "subject": "car",
            "application": "Paint",
            "canvas_dimensions": {"width": 100, "height": 100},
            "operations": [{"type": "line", "points": [(0.2, 0.2), (0.4, 0.4)], "color": "red"}],
            "modifications": [{"request": "Add a wheel.", "operation_count": 1}],
        }

        with (
            patch.object(computer_control.pyautogui, "hotkey") as hotkey,
            patch.object(computer_control.pyautogui, "press") as press,
            patch.object(computer_control, "_capture_paint_canvas", return_value=after),
            patch.object(computer_control.time, "sleep"),
        ):
            result = computer_control._apply_canvas_command(
                "Undo the last change.",
                None,
                session,
                canvas,
                before,
            )

        self.assertIn("undo", result.casefold())
        hotkey.assert_called_once_with("ctrl", "z")
        press.assert_not_called()
        self.assertIsNone(computer_control._get_drawing_session())

        computer_control._store_drawing_session(session)
        with (
            patch.object(computer_control.pyautogui, "hotkey") as hotkey,
            patch.object(computer_control.pyautogui, "press") as press,
            patch.object(computer_control, "_capture_paint_canvas", return_value=after),
            patch.object(computer_control.time, "sleep"),
        ):
            result = computer_control._apply_canvas_command(
                "Clear the canvas.",
                None,
                session,
                canvas,
                before,
            )

        self.assertIn("canvas clear", result.casefold())
        hotkey.assert_called_once_with("ctrl", "a")
        self.assertEqual(press.call_args_list[0].args, ("delete",))
        self.assertIsNone(computer_control._get_drawing_session())

    def test_clear_canvas_clears_imported_image_without_drawing_session(self):
        import numpy as np

        before = np.full((120, 160, 3), 255, dtype=np.uint8)
        before[15:105, 25:135] = [30, 80, 180]
        after = np.full((120, 160, 3), 255, dtype=np.uint8)
        window = SimpleNamespace(
            _hWnd=123,
            title="generated_art - Paint",
            left=20,
            top=30,
            width=160,
            height=120,
        )
        computer_control._store_drawing_session(None)

        with (
            patch.object(computer_control, "_get_os", return_value="windows"),
            patch.object(computer_control, "_require_pyautogui"),
            patch.object(
                computer_control,
                "_select_paint_window_for_clear",
                return_value=(window, None),
            ),
            patch.object(computer_control, "_activate_paint_window", return_value=None),
            patch.object(computer_control, "_paint_window_is_foreground", return_value=True),
            patch.object(
                computer_control,
                "_prepare_paint_canvas",
                return_value=((20, 30, 160, 120), None),
            ) as prepare,
            patch.object(
                computer_control,
                "_capture_paint_canvas",
                side_effect=[before, after],
            ),
            patch.object(computer_control.pyautogui, "click") as click,
            patch.object(computer_control.pyautogui, "hotkey") as hotkey,
            patch.object(computer_control.pyautogui, "press") as press,
            patch.object(computer_control.time, "sleep"),
        ):
            result = computer_control._computer_control_dispatch(
                {"action": "clear_canvas"}
            )

        self.assertIn("Cleared and verified", result)
        self.assertIn("160x120 viewport preserved", result)
        prepare.assert_called_once_with(window=window)
        click.assert_called_once_with(100, 90)
        hotkey.assert_called_once_with("ctrl", "a")
        self.assertEqual(press.call_args_list[0].args, ("delete",))
        self.assertEqual(press.call_args_list[1].args, ("esc",))
        self.assertIsNone(computer_control._get_drawing_session())

    def test_clear_canvas_clears_existing_drawing_and_resets_session(self):
        import numpy as np

        before = np.full((120, 160, 3), 255, dtype=np.uint8)
        before[30:70, 40:90] = 0
        after = np.full((120, 160, 3), 255, dtype=np.uint8)
        computer_control._store_drawing_session({
            "application": "Paint",
            "subject": "car",
            "canvas_dimensions": {"width": 160, "height": 120},
            "operations": [],
            "modifications": [],
        })
        window = SimpleNamespace(
            _hWnd=123,
            title="Untitled - Paint",
            left=20,
            top=30,
            width=160,
            height=120,
        )

        with (
            patch.object(computer_control, "_get_os", return_value="windows"),
            patch.object(computer_control, "_require_pyautogui"),
            patch.object(
                computer_control,
                "_select_paint_window_for_clear",
                return_value=(window, None),
            ),
            patch.object(computer_control, "_activate_paint_window", return_value=None),
            patch.object(computer_control, "_paint_window_is_foreground", return_value=True),
            patch.object(
                computer_control,
                "_prepare_paint_canvas",
                return_value=((20, 30, 160, 120), None),
            ),
            patch.object(
                computer_control,
                "_capture_paint_canvas",
                side_effect=[before, after],
            ),
            patch.object(computer_control.pyautogui, "click"),
            patch.object(computer_control.pyautogui, "hotkey"),
            patch.object(computer_control.pyautogui, "press"),
            patch.object(computer_control.time, "sleep"),
        ):
            result = computer_control._clear_paint_canvas()

        self.assertIn("Cleared and verified", result)
        self.assertIsNone(computer_control._get_drawing_session())

    def test_clear_canvas_refuses_input_when_paint_focus_fails(self):
        window = SimpleNamespace(
            _hWnd=123,
            title="Untitled - Paint",
            left=20,
            top=30,
            width=160,
            height=120,
        )

        with (
            patch.object(computer_control, "_get_os", return_value="windows"),
            patch.object(computer_control, "_require_pyautogui"),
            patch.object(
                computer_control,
                "_select_paint_window_for_clear",
                return_value=(window, None),
            ),
            patch.object(
                computer_control,
                "_activate_paint_window",
                return_value="Paint foreground activation failed.",
            ),
            patch.object(computer_control.pyautogui, "click") as click,
            patch.object(computer_control.pyautogui, "hotkey") as hotkey,
            patch.object(computer_control.pyautogui, "press") as press,
        ):
            result = computer_control._clear_paint_canvas()

        self.assertIn("No canvas input was sent", result)
        click.assert_not_called()
        hotkey.assert_not_called()
        press.assert_not_called()

    def test_clear_canvas_reports_when_paint_is_not_open(self):
        with (
            patch.object(computer_control, "_get_os", return_value="windows"),
            patch.object(computer_control, "_require_pyautogui"),
            patch.object(
                computer_control,
                "_select_paint_window_for_clear",
                return_value=(None, "Paint is not open."),
            ),
            patch.object(computer_control.pyautogui, "hotkey") as hotkey,
            patch.object(computer_control.pyautogui, "press") as press,
        ):
            result = computer_control._clear_paint_canvas()

        self.assertIn("Paint is not open", result)
        hotkey.assert_not_called()
        press.assert_not_called()

    def test_clear_canvas_does_not_claim_success_when_content_remains(self):
        import numpy as np

        before = np.full((120, 160, 3), 255, dtype=np.uint8)
        before[20:100, 20:140] = [150, 25, 30]
        window = SimpleNamespace(
            _hWnd=123,
            title="Untitled - Paint",
            left=20,
            top=30,
            width=160,
            height=120,
        )
        session = {
            "application": "Paint",
            "subject": "house",
            "canvas_dimensions": {"width": 160, "height": 120},
            "operations": [],
            "modifications": [],
        }
        computer_control._store_drawing_session(session)

        with (
            patch.object(computer_control, "_get_os", return_value="windows"),
            patch.object(computer_control, "_require_pyautogui"),
            patch.object(
                computer_control,
                "_select_paint_window_for_clear",
                return_value=(window, None),
            ),
            patch.object(computer_control, "_activate_paint_window", return_value=None),
            patch.object(computer_control, "_paint_window_is_foreground", return_value=True),
            patch.object(
                computer_control,
                "_prepare_paint_canvas",
                return_value=((20, 30, 160, 120), None),
            ),
            patch.object(
                computer_control,
                "_capture_paint_canvas",
                side_effect=[before, before.copy()],
            ),
            patch.object(computer_control.pyautogui, "click"),
            patch.object(computer_control.pyautogui, "hotkey"),
            patch.object(computer_control.pyautogui, "press"),
            patch.object(computer_control.time, "sleep"),
        ):
            result = computer_control._clear_paint_canvas()

        self.assertIn("could not be verified", result)
        self.assertEqual(computer_control._get_drawing_session(), session)

    def test_draw_object_clear_request_uses_dedicated_operation(self):
        with patch.object(
            computer_control,
            "_clear_paint_canvas",
            return_value="Cleared and verified the Paint canvas.",
        ) as clear:
            result = computer_control._draw_paint_object("Clear the canvas.")

        self.assertIn("Cleared and verified", result)
        clear.assert_called_once_with(player=None)

    def test_local_fallback_plans_cover_house_car_and_robot(self):
        requests = (
            ("Draw a simple house in Paint.", "house"),
            ("Draw a car in Paint.", "car"),
            ("Draw a robot in Paint.", "robot"),
            ("Draw a tree in Paint.", "tree"),
        )
        for request, expected_name in requests:
            with self.subTest(request=request):
                fallback = computer_control._fallback_drawing_plan(request)
                self.assertIsNotNone(fallback)
                name, plan = fallback
                self.assertEqual(name, expected_name)
                self.assertGreaterEqual(
                    len(computer_control._validate_drawing_plan(plan)),
                    5,
                )

    def test_local_fallback_supports_more_geometric_subjects_and_edits(self):
        requests = (
            ("Draw a spaceship.", "spaceship"),
            ("Draw a mountain landscape.", "landscape"),
            ("Draw a tree.", "tree"),
            ("Draw a building.", "building"),
            ("Draw a road.", "road"),
            ("Draw a human face.", "face"),
            ("Draw a star.", "geometric shape"),
        )
        for request, expected_name in requests:
            with self.subTest(request=request):
                fallback = computer_control._fallback_drawing_plan(request)
                self.assertIsNotNone(fallback)
                name, plan = fallback
                self.assertEqual(name, expected_name)
                self.assertTrue(computer_control._validate_drawing_plan(plan))

        session = {
            "subject": "car",
            "application": "Paint",
            "canvas_dimensions": {"width": 500, "height": 300},
            "operations": [
                {"type": "polygon", "points": [[0.15, 0.6], [0.5, 0.3], [0.85, 0.6]], "color": "black"}
            ],
            "modifications": [],
        }
        edits = (
            "Add windows to the car.",
            "Add headlights to the car.",
            "Add a road underneath the car.",
            "Add trees beside the road.",
            "Add details to the car.",
        )
        for request in edits:
            with self.subTest(request=request):
                fallback = computer_control._fallback_drawing_plan(request, session)
                self.assertIsNotNone(fallback)
                name, plan = fallback
                self.assertEqual(name, "geometric modification")
                self.assertTrue(computer_control._validate_drawing_plan(plan))
                if "trees" in request:
                    self.assertEqual(len(plan["operations"]), 4)
                    self.assertNotIn(
                        "gray",
                        [operation["color"] for operation in plan["operations"]],
                    )

        recolor = computer_control._fallback_drawing_plan(
            "Change the car colour to red.",
            session,
        )
        self.assertIsNotNone(recolor)
        self.assertEqual(recolor[0], "color adjustment")
        self.assertEqual(
            [operation["color"] for operation in recolor[1]["operations"]],
            ["white", "red"],
        )

        tree_operations = computer_control._fallback_feature_operations("tree")
        edited_session = {
            **session,
            "operations": session["operations"] + tree_operations,
            "modifications": [{
                "request": "Add trees beside the road.",
                "operation_count": len(tree_operations),
            }],
        }
        removal = computer_control._fallback_drawing_plan(
            "Remove the trees beside the road.",
            edited_session,
        )
        self.assertIsNotNone(removal)
        self.assertEqual(removal[0], "object removal")
        self.assertEqual(len(removal[1]["operations"]), len(tree_operations))
        self.assertTrue(all(item["color"] == "white" for item in removal[1]["operations"]))

        added_car = computer_control._fallback_drawing_plan(
            "Add a car to the scene.",
            session,
        )
        self.assertIsNotNone(added_car)
        self.assertEqual(added_car[0], "geometric modification")
        self.assertTrue(computer_control._validate_drawing_plan(added_car[1]))
        added_car_session = {
            **session,
            "operations": session["operations"] + added_car[1]["operations"],
            "modifications": [{
                "request": "Add a car to the scene.",
                "operation_count": len(added_car[1]["operations"]),
            }],
        }
        remove_added_car = computer_control._fallback_drawing_plan(
            "Remove the added car.",
            added_car_session,
        )
        self.assertIsNotNone(remove_added_car)
        self.assertEqual(remove_added_car[0], "object removal")
        self.assertEqual(
            len(remove_added_car[1]["operations"]),
            len(added_car[1]["operations"]),
        )
        self.assertTrue(
            all(item["color"] == "white" for item in remove_added_car[1]["operations"])
        )

        reposition = computer_control._fallback_drawing_plan(
            "Move the car left.",
            edited_session,
        )
        self.assertIsNotNone(reposition)
        self.assertEqual(reposition[0], "object transform")
        self.assertTrue(computer_control._validate_drawing_plan(reposition[1]))
        resize = computer_control._fallback_drawing_plan(
            "Make the car bigger.",
            edited_session,
        )
        self.assertIsNotNone(resize)
        self.assertEqual(resize[0], "object transform")
        self.assertTrue(computer_control._validate_drawing_plan(resize[1]))

    def test_drawing_intent_distinguishes_new_draws_and_follow_up_edits(self):
        self.assertFalse(computer_control.is_drawing_modification("Draw a car in Paint."))
        self.assertTrue(computer_control.is_drawing_modification("Add headlights to the car."))
        self.assertTrue(computer_control.is_drawing_modification("Reposition the car to the left."))
        self.assertTrue(computer_control.is_drawing_modification("Undo the last change."))
        self.assertTrue(computer_control.is_drawing_modification("Clear the canvas."))
        self.assertTrue(
            computer_control.is_drawing_modification(
                "Draw a road underneath the car.",
                has_session=True,
            )
        )
        self.assertFalse(
            computer_control.is_drawing_modification(
                "Draw a new car.",
                has_session=True,
            )
        )

    def test_planner_timeout_falls_back_and_verifies_visible_canvas_change(self):
        import numpy as np

        requests = (
            ("Draw a simple house in Paint.", "house"),
            ("Draw a car in Paint.", "car"),
            ("Draw a robot in Paint.", "robot"),
        )
        for request, fallback_name in requests:
            with self.subTest(request=request):
                before = np.full((300, 500, 3), 255, dtype=np.uint8)
                after = before.copy()
                after[30:270, 100:400] = 0
                activity_log = []
                player = SimpleNamespace(write_log=activity_log.append)
                with (
                    patch.object(
                        computer_control,
                        "_generate_drawing_plan",
                        side_effect=TimeoutError("Gemini request timed out"),
                    ),
                    patch.object(
                        computer_control,
                        "_prepare_paint_canvas",
                        return_value=((100, 100, 500, 300), None),
                    ),
                    patch.object(computer_control, "_select_paint_pencil", return_value=None),
                    patch.object(computer_control, "_select_paint_color", return_value=None),
                    patch.object(
                        computer_control,
                        "_capture_paint_canvas",
                        side_effect=[before, after],
                    ),
                    patch.object(
                        computer_control,
                        "_draw_path",
                        return_value="Drew a path with 5 points.",
                    ) as draw_path,
                    patch.object(computer_control.time, "sleep"),
                    patch.object(computer_control.traceback, "print_exc"),
                ):
                    result = computer_control._draw_paint_object(request, player=player)

                self.assertIn("Drew and verified", result)
                self.assertIn(f"Local {fallback_name} drawing engine", result)
                self.assertNotIn("Gemini request timed out", result)
                self.assertGreater(draw_path.call_count, 1)
                self.assertFalse(any("planner failure" in item for item in activity_log))

    def test_duplicate_paint_draw_is_rejected_while_another_is_running(self):
        self.assertTrue(computer_control._PAINT_DRAWING_LOCK.acquire(blocking=False))
        try:
            with patch.object(computer_control, "_draw_paint_object") as draw:
                result = computer_control.computer_control({
                    "action": "draw_object",
                    "description": "Draw a car in Paint.",
                })
        finally:
            computer_control._PAINT_DRAWING_LOCK.release()

        self.assertIn("another Paint drawing is already in progress", result)
        draw.assert_not_called()

    def test_drawing_plan_rejects_out_of_canvas_points_and_unknown_colors(self):
        with self.assertRaisesRegex(ValueError, "outside the canvas"):
            computer_control._validate_drawing_plan({
                "operations": [
                    {"type": "line", "points": [[-0.1, 0.2], [0.8, 0.2]]}
                ]
            })
        with self.assertRaisesRegex(ValueError, "unsupported Paint color"):
            computer_control._validate_drawing_plan({
                "operations": [
                    {"type": "line", "points": [[0.1, 0.2], [0.8, 0.2]], "color": "cyan"}
                ]
            })
        with self.assertRaisesRegex(ValueError, "unsupported type"):
            computer_control._validate_drawing_plan({
                "operations": [
                    {"type": [], "points": [[0.1, 0.2], [0.8, 0.2]]}
                ]
            })

    def test_primitive_conversion_keeps_shapes_inside_canvas(self):
        canvas = (100, 200, 500, 300)
        operations = computer_control._validate_drawing_plan({
            "operations": [
                {"type": "rectangle", "points": [[0.1, 0.2], [0.9, 0.8]]},
                {"type": "ellipse", "points": [[0.2, 0.3], [0.7, 0.6]]},
                {"type": "curve", "points": [[0.1, 0.2], [0.3, 0.8], [0.7, 0.8], [0.9, 0.2]]},
            ]
        })

        for operation in operations:
            stroke = computer_control._operation_to_stroke(operation, canvas)
            self.assertGreaterEqual(len(stroke), 5)
            self.assertTrue(all(100 <= x < 600 and 200 <= y < 500 for x, y in stroke))

    def test_general_drawing_reports_success_only_after_visible_canvas_change(self):
        import numpy as np

        before = np.full((300, 500, 3), 255, dtype=np.uint8)
        after = before.copy()
        after[30:270, 100:400] = 0
        with (
            patch.object(computer_control, "_generate_drawing_plan") as planner,
            patch.object(computer_control, "_prepare_paint_canvas", return_value=((100, 100, 500, 300), None)),
            patch.object(computer_control, "_select_paint_pencil", return_value=None),
            patch.object(computer_control, "_select_paint_color", return_value=None) as select_color,
            patch.object(computer_control, "_capture_paint_canvas", side_effect=[before, after]),
            patch.object(computer_control, "_draw_path", return_value="Drew a path with 5 points.") as draw_path,
            patch.object(computer_control.time, "sleep"),
        ):
            result = computer_control._draw_paint_object("a colorful house")

        self.assertIn("Drew and verified a colorful house", result)
        self.assertGreater(draw_path.call_count, 2)
        planner.assert_not_called()
        self.assertIn("black", [call.args[0] for call in select_color.call_args_list])
        session = computer_control._get_drawing_session()
        self.assertEqual(session["application"], "Paint")
        self.assertEqual(session["canvas_dimensions"], {"width": 500, "height": 300})
        self.assertGreater(len(session["operations"]), 2)
        self.assertEqual(session["latest_request"], "a colorful house")

    def test_general_drawing_does_not_claim_success_without_canvas_changes(self):
        import numpy as np

        plan = {
            "operations": [
                {"type": "line", "points": [[0.1, 0.2], [0.8, 0.2]]}
            ]
        }
        unchanged = np.full((300, 500, 3), 255, dtype=np.uint8)
        with (
            patch.object(computer_control, "_generate_drawing_plan", return_value=plan),
            patch.object(computer_control, "_prepare_paint_canvas", return_value=((100, 100, 500, 300), None)),
            patch.object(computer_control, "_select_paint_pencil", return_value=None),
            patch.object(computer_control, "_select_paint_color", return_value=None),
            patch.object(computer_control, "_capture_paint_canvas", side_effect=[unchanged, unchanged.copy()]),
            patch.object(computer_control, "_draw_path", return_value="Drew a path with 2 points."),
            patch.object(computer_control.time, "sleep"),
        ):
            result = computer_control._draw_paint_object("a house")

        self.assertIn("canvas changed by only", result)

    def test_unmatched_artwork_requires_cloudflare_without_falling_back_to_planner(self):
        activity_log = []
        player = SimpleNamespace(write_log=activity_log.append)
        with (
            patch.object(computer_control, "_load_config", return_value={}),
            patch.object(computer_control, "_generate_drawing_plan") as planner,
            patch("actions.drawing_providers.requests.post") as post,
            patch.object(computer_control, "_fallback_drawing_plan", return_value=None),
        ):
            result = computer_control._draw_paint_object(
                "an original underwater fantasy creature",
                player=player,
            )

        self.assertIn("CLOUDFLARE_ACCOUNT_ID", result)
        self.assertIn("CLOUDFLARE_API_TOKEN", result)
        self.assertIn("No image request was sent", result)
        planner.assert_not_called()
        post.assert_not_called()
        self.assertTrue(any("Image generation/import failed" in item for item in activity_log))

    def test_draw_object_action_is_registered(self):
        with patch.object(
            computer_control,
            "_draw_paint_object",
            return_value="Drew and verified a house.",
        ) as draw:
            result = computer_control.computer_control(
                {"action": "draw_object", "description": "a house"}
            )

        self.assertEqual(result, "Drew and verified a house.")
        draw.assert_called_once_with("a house", player=None, save_path=None)

    def test_draw_object_action_passes_requested_png_path(self):
        destination = "C:\\Users\\tester\\Desktop\\robot.png"
        with patch.object(
            computer_control,
            "_draw_paint_object",
            return_value="Drew and verified a robot.",
        ) as draw:
            result = computer_control.computer_control(
                {
                    "action": "draw_object",
                    "description": "a robot",
                    "save_path": destination,
                }
            )

        self.assertIn("verified", result)
        draw.assert_called_once_with(
            "a robot",
            player=None,
            save_path=destination,
        )


class DrawingProviderTests(unittest.TestCase):
    def test_cloudflare_uses_configured_model_quality_and_base64_image(self):
        import base64
        from actions import drawing_providers

        png = b"\x89PNG\r\n\x1a\nimage"
        response = SimpleNamespace(
            status_code=200,
            ok=True,
            headers={"Content-Type": "application/json"},
            content=b"",
            json=lambda: {"result": {"image": base64.b64encode(png).decode("ascii")}},
        )
        with (
            patch.dict("os.environ", {}, clear=True),
            patch.object(drawing_providers.requests, "post", return_value=response) as post,
        ):
            result, provider = drawing_providers.generate_cloudflare_image(
                "A glass observatory beneath the sea.",
                {
                    "account_id": "test-account",
                    "api_token": "test-secret",
                    "model": "@cf/black-forest-labs/flux-1-schnell",
                    "quality": "high",
                    "width": 512,
                    "height": 768,
                },
            )

        self.assertEqual(result, png)
        self.assertEqual(provider, "Cloudflare Workers AI")
        post.assert_called_once()
        self.assertEqual(
            post.call_args.args[0],
            "https://api.cloudflare.com/client/v4/accounts/test-account/"
            "ai/run/@cf/black-forest-labs/flux-1-schnell",
        )
        self.assertEqual(
            post.call_args.kwargs["json"],
            {"prompt": "A glass observatory beneath the sea.", "steps": 8},
        )
        self.assertEqual(
            post.call_args.kwargs["headers"]["Authorization"],
            "Bearer test-secret",
        )

    def test_cloudflare_environment_configuration_overrides_file_values(self):
        from actions import drawing_providers

        png = b"\x89PNG\r\n\x1a\nimage"
        response = SimpleNamespace(
            status_code=200,
            ok=True,
            headers={"Content-Type": "image/png"},
            content=png,
        )
        with (
            patch.dict(
                "os.environ",
                {
                    "CLOUDFLARE_ACCOUNT_ID": "environment-account",
                    "CLOUDFLARE_API_TOKEN": "environment-secret",
                    "CLOUDFLARE_IMAGE_MODEL": "@cf/example/flux-model",
                },
                clear=True,
            ),
            patch.object(drawing_providers.requests, "post", return_value=response) as post,
        ):
            image, _provider = drawing_providers.generate_cloudflare_image(
                "An original landscape",
                {
                    "account_id": "file-account",
                    "api_token": "file-secret",
                    "model": "@cf/example/old-model",
                },
            )

        self.assertEqual(image, png)
        self.assertIn("environment-account", post.call_args.args[0])
        self.assertIn("@cf/example/flux-model", post.call_args.args[0])
        self.assertEqual(
            post.call_args.kwargs["headers"]["Authorization"],
            "Bearer environment-secret",
        )

    def test_cloudflare_auth_and_quota_errors_are_not_retried_or_exposed(self):
        from actions import drawing_providers

        settings = {"account_id": "test-account", "api_token": "test-secret"}
        for status, expected in (
            (401, "HTTP 401"),
            (403, "HTTP 403"),
            (429, "HTTP 429"),
        ):
            with self.subTest(status=status):
                response = SimpleNamespace(
                    status_code=status,
                    ok=False,
                    headers={},
                )
                with patch.object(
                    drawing_providers.requests,
                    "post",
                    return_value=response,
                ) as post:
                    with self.assertRaises(drawing_providers.DrawingProviderError) as caught:
                        drawing_providers.generate_cloudflare_image(
                            "An original landscape", settings
                        )

                post.assert_called_once()
                self.assertIn(expected, str(caught.exception))
                self.assertNotIn("test-secret", str(caught.exception))

    def test_cloudflare_retries_transient_server_error_once_only(self):
        from actions import drawing_providers

        response = SimpleNamespace(
            status_code=500,
            ok=False,
            headers={},
        )
        with (
            patch.object(
                drawing_providers.requests,
                "post",
                side_effect=[response, response],
            ) as post,
            patch.object(drawing_providers.time, "sleep"),
        ):
            with self.assertRaises(drawing_providers.DrawingProviderError) as caught:
                drawing_providers.generate_cloudflare_image(
                    "An original landscape",
                    {"account_id": "test-account", "api_token": "test-secret"},
                )

        self.assertEqual(post.call_count, 2)
        self.assertIn("HTTP 500", str(caught.exception))
        self.assertNotIn("test-secret", str(caught.exception))

    def test_cloudflare_timeout_does_not_retry(self):
        import requests
        from actions import drawing_providers

        with patch.object(
            drawing_providers.requests,
            "post",
            side_effect=requests.Timeout("simulated timeout"),
        ) as post:
            with self.assertRaises(drawing_providers.DrawingProviderError) as caught:
                drawing_providers.generate_cloudflare_image(
                    "An original landscape",
                    {"account_id": "test-account", "api_token": "test-secret"},
                )

        post.assert_called_once()
        self.assertIn("timed out", str(caught.exception))
        self.assertNotIn("test-secret", str(caught.exception))

    def test_cloudflare_art_is_saved_in_project_output_at_configured_dimensions(self):
        import io
        from PIL import Image

        image_buffer = io.BytesIO()
        Image.new("RGB", (80, 60), (30, 80, 120)).save(image_buffer, format="PNG")
        with tempfile.TemporaryDirectory() as directory:
            with (
                patch.object(computer_control, "_BASE", Path(directory)),
                patch(
                    "actions.drawing_providers.generate_image",
                    return_value=(image_buffer.getvalue(), "Cloudflare Workers AI"),
                ),
                patch.object(
                    computer_control,
                    "_open_image_in_paint",
                    return_value="Imported and verified in Paint.",
                ) as open_paint,
            ):
                result = computer_control._generate_and_import_artwork(
                    "An original landscape",
                    {"provider": "cloudflare", "width": 512, "height": 768},
                )

            generated_files = list((Path(directory) / "generated_drawings").glob("*.png"))
            self.assertEqual(len(generated_files), 1)
            with Image.open(generated_files[0]) as generated:
                self.assertEqual(generated.size, (512, 768))

        self.assertIn("Imported and verified", result)
        open_paint.assert_called_once()

    def test_complex_art_routes_to_cloudflare_without_planner_fallback(self):
        with (
            patch.object(
                computer_control,
                "_load_config",
                return_value={
                    "image_generation": {
                        "account_id": "test-account",
                        "api_token": "test-secret",
                    }
                },
            ),
            patch.object(
                computer_control,
                "_generate_and_import_artwork",
                return_value="Generated through Cloudflare.",
            ) as generate,
            patch.object(computer_control, "_generate_drawing_plan") as planner,
        ):
            result = computer_control._draw_paint_object(
                "An elaborate underwater palace"
            )

        self.assertEqual(result, "Generated through Cloudflare.")
        self.assertEqual(generate.call_args.args[1]["provider"], "cloudflare")
        planner.assert_not_called()

    def test_close_copyrighted_armor_prompt_is_not_sent_to_provider(self):
        request = (
            "Create a highly detailed, original futuristic red-and-gold armoured "
            "superhero standing upright. Include a sophisticated helmet, glowing eyes, "
            "intricate mechanical armour plating, a luminous circular chest reactor, "
            "detailed shoulders and metallic textures. Full-body composition, "
            "professional concept art."
        )
        with (
            patch.object(computer_control, "_load_config") as load_config,
            patch.object(computer_control, "_generate_and_import_artwork") as generate,
            patch("actions.drawing_providers.requests.post") as post,
        ):
            result = computer_control._draw_paint_object(request)

        self.assertIn("closely reproduces a recognizable copyrighted", result)
        load_config.assert_not_called()
        generate.assert_not_called()
        post.assert_not_called()

    def test_kroki_posts_mermaid_and_validates_png(self):
        from actions import drawing_providers

        png = b"\x89PNG\r\n\x1a\nimage"
        response = SimpleNamespace(
            status_code=200,
            ok=True,
            content=png,
            text="",
        )
        with patch.object(drawing_providers.requests, "post", return_value=response) as post:
            result = drawing_providers.render_kroki_diagram(
                "flowchart TD\n  A --> B",
                endpoint="https://kroki.example",
            )

        self.assertEqual(result, png)
        post.assert_called_once()
        self.assertEqual(post.call_args.args[0], "https://kroki.example/mermaid/png")
        self.assertEqual(post.call_args.kwargs["data"], b"flowchart TD\n  A --> B")

    def test_unconfigured_image_providers_make_no_network_request(self):
        from actions import drawing_providers

        with (
            patch.dict("os.environ", {}, clear=True),
            patch.object(drawing_providers.requests, "get") as get,
            patch.object(drawing_providers.requests, "post") as post,
        ):
            for settings in (
                {"provider": "pollinations"},
                {"provider": "cloudflare"},
            ):
                with self.subTest(provider=settings["provider"]):
                    with self.assertRaises(drawing_providers.DrawingProviderError):
                        drawing_providers.generate_image("original artwork", settings)

        get.assert_not_called()
        post.assert_not_called()

    def test_diagram_source_uses_mermaid_and_sanitizes_label(self):
        diagram_type, source = computer_control._diagram_source(
            "Create a flowchart for [review]\nthen publish",
            "flowchart",
        )

        self.assertEqual(diagram_type, "mermaid")
        self.assertIn("flowchart TD", source)
        self.assertNotIn("[review]", source)
        self.assertNotIn("\nthen publish", source)

    def test_generated_paint_assets_do_not_overwrite_existing_files(self):
        with tempfile.TemporaryDirectory() as directory:
            original = Path(directory) / "drawing_paint.png"
            original.write_bytes(b"existing")

            next_path = computer_control._unique_sibling_path(original)

            self.assertEqual(next_path.name, "drawing_paint_1.png")
            self.assertEqual(original.read_bytes(), b"existing")

    def test_paint_canvas_is_not_used_when_focus_activation_fails(self):
        window = SimpleNamespace(_hWnd=123)
        with (
            patch.object(computer_control, "_get_os", return_value="windows"),
            patch.object(computer_control, "_require_pyautogui"),
            patch.object(computer_control, "_paint_window", return_value=window),
            patch.object(
                computer_control,
                "_activate_paint_window",
                return_value="SetForegroundWindow did not activate Paint.",
            ),
            patch.object(computer_control, "_find_paint_canvas") as find_canvas,
        ):
            canvas, error = computer_control._prepare_paint_canvas()

        self.assertIsNone(canvas)
        self.assertIn("did not activate Paint", error)
        find_canvas.assert_not_called()

    def test_foreground_activation_verifies_actual_active_hwnd(self):
        import sys
        import types

        win32api = types.ModuleType("win32api")
        win32api.GetCurrentThreadId = Mock(return_value=10)
        win32con = types.ModuleType("win32con")
        win32con.SW_RESTORE = 9
        win32con.SW_MAXIMIZE = 3
        win32con.GA_ROOT = 2
        win32gui = types.ModuleType("win32gui")
        win32gui.IsWindow = Mock(return_value=True)
        win32gui.IsWindowVisible = Mock(return_value=True)
        win32gui.ShowWindow = Mock()
        win32gui.GetWindowText = Mock(side_effect=lambda hwnd: "Untitled - Paint" if hwnd == 100 else "Other")
        win32gui.IsIconic = Mock(return_value=False)
        win32gui.GetForegroundWindow = Mock(return_value=200)
        win32gui.BringWindowToTop = Mock()
        win32gui.SetForegroundWindow = Mock(return_value=0)
        win32gui.GetAncestor = Mock(side_effect=lambda hwnd, _flag: hwnd)
        win32process = types.ModuleType("win32process")
        win32process.GetWindowThreadProcessId = Mock(return_value=(20, 30))
        win32process.AttachThreadInput = Mock()
        psutil = types.ModuleType("psutil")
        psutil.Error = RuntimeError
        psutil.Process = Mock(return_value=SimpleNamespace(name=lambda: "mspaint.exe"))
        pywinauto = types.ModuleType("pywinauto")
        desktop = Mock()
        desktop.window.return_value.set_focus.side_effect = RuntimeError("focus denied")
        pywinauto.Desktop = Mock(return_value=desktop)
        ticks = iter(range(20))

        modules = {
            "win32api": win32api,
            "win32con": win32con,
            "win32gui": win32gui,
            "win32process": win32process,
            "psutil": psutil,
            "pywinauto": pywinauto,
        }
        with (
            patch.dict(sys.modules, modules),
            patch.object(computer_control.time, "monotonic", side_effect=lambda: next(ticks)),
            patch.object(computer_control.time, "sleep"),
        ):
            error = computer_control._activate_paint_window(
                SimpleNamespace(_hWnd=100)
            )

        self.assertIsNotNone(error)
        self.assertIn("did not activate Paint HWND 100", error)
        win32gui.SetForegroundWindow.assert_called_once_with(100)


class AppLauncherTests(unittest.TestCase):
    def test_windows_launcher_reports_only_verified_window(self):
        window = ("Untitled - Paint", object())
        with (
            patch.object(open_app.platform, "system", return_value="Windows"),
            patch.object(open_app, "_windows_app_window", return_value=None),
            patch.dict(open_app._OS_LAUNCHERS, {"Windows": lambda _: True}),
            patch.object(open_app, "_wait_for_windows_app", return_value=window),
            patch.object(open_app, "_activate_windows_app"),
            patch("builtins.print"),
        ):
            result = open_app.open_app({"app_name": "Paint"})

        self.assertIn("window verified", result)


class FolderOpeningTests(unittest.TestCase):
    def test_open_folder_matches_desktop_name_case_insensitively(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            target = root / "ZK Fresh"
            target.mkdir()
            with (
                patch.object(file_controller, "_resolve_path", return_value=root),
                patch.object(file_controller.os, "startfile", create=True) as startfile,
            ):
                result = file_controller.open_folder("zk fresh")

        self.assertIn("Opened folder", result)
        startfile.assert_called_once_with(str(target))

    def test_open_folder_returns_clear_error_when_missing(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            with patch.object(file_controller, "_resolve_path", return_value=root):
                result = file_controller.open_folder("Missing Folder")

        self.assertIn("Folder not found", result)
        self.assertIn("Missing Folder", result)


class OpenRouterRetryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import json

        config_path = Path(__file__).resolve().parents[1] / "config" / "api_keys.json"
        try:
            config = json.loads(config_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            raise unittest.SkipTest("OpenRouter configuration is unavailable.")
        if not config.get("openrouter_api_key"):
            raise unittest.SkipTest("OpenRouter is not configured.")

        import or_client

        cls.or_client = or_client

    def test_api_key_loader_reads_configured_key_without_exposing_it(self):
        self.assertTrue(self.or_client._load_api_key())

    def setUp(self):
        self.or_client._unavailable_models.discard(self.or_client.FREE_ROUTER)
        self.or_client._rate_limited.pop(self.or_client.FREE_ROUTER, None)
        self.client = self.or_client.OpenRouterClient.__new__(
            self.or_client.OpenRouterClient
        )
        self.client._headers = {}

    def tearDown(self):
        self.or_client._unavailable_models.discard(self.or_client.FREE_ROUTER)
        self.or_client._rate_limited.pop(self.or_client.FREE_ROUTER, None)

    def test_temporary_http_failures_retry_with_bounded_timeout(self):
        time_mock = SimpleNamespace(
            time=self.or_client.time.time,
            sleep=Mock(),
        )
        responses = [
            SimpleNamespace(status_code=503, text="temporary outage", headers={}),
            SimpleNamespace(
                status_code=429,
                text="rate limited",
                headers={"Retry-After": "3"},
            ),
            SimpleNamespace(
                status_code=200,
                text="",
                headers={},
                json=lambda: {
                    "choices": [{"message": {"content": '{"operations": []}'}}],
                },
            ),
        ]
        with (
            patch.object(self.or_client.requests, "post", side_effect=responses) as post,
            patch.object(self.or_client, "time", time_mock),
        ):
            result = self.client._call(
                self.or_client.FREE_ROUTER,
                [{"role": "user", "content": "test"}],
                timeout=7,
                max_retries=3,
            )

        self.assertEqual(result, '{"operations": []}')
        self.assertEqual(post.call_count, 3)
        self.assertEqual(
            [call.kwargs["timeout"] for call in post.call_args_list],
            [7, 7, 7],
        )
        self.assertEqual(
            [call.args[0] for call in time_mock.sleep.call_args_list],
            [1, 3],
        )

    def test_authentication_and_unavailable_model_fail_without_retries(self):
        permanent_failures = (
            (401, "authentication_error", "invalid API key"),
            (404, "model_unavailable", "model not found"),
        )
        for status_code, category, response_body in permanent_failures:
            with self.subTest(status=status_code):
                response = SimpleNamespace(
                    status_code=status_code,
                    text=response_body,
                    headers={},
                )
                with patch.object(
                    self.or_client.requests,
                    "post",
                    return_value=response,
                ) as post:
                    with self.assertRaises(
                        self.or_client.OpenRouterRequestError
                    ) as raised:
                        self.client._call(
                            self.or_client.FREE_ROUTER,
                            [{"role": "user", "content": "test"}],
                            max_retries=3,
                        )

                self.assertEqual(raised.exception.category, category)
                self.assertEqual(raised.exception.status_code, status_code)
                self.assertIn(response_body, str(raised.exception))
                post.assert_called_once()

    def test_network_failure_is_distinguished_and_bounded(self):
        with (
            patch.object(
                self.or_client.requests,
                "post",
                side_effect=self.or_client.requests.exceptions.ConnectionError("offline"),
            ) as post,
            patch.object(self.or_client.time, "sleep") as sleep,
        ):
            with self.assertRaises(self.or_client.OpenRouterRequestError) as raised:
                self.client._call(
                    self.or_client.FREE_ROUTER,
                    [{"role": "user", "content": "test"}],
                    max_retries=2,
                )

        self.assertEqual(raised.exception.category, "network_failure")
        self.assertIn("offline", str(raised.exception))
        self.assertEqual(post.call_count, 2)
        sleep.assert_called_once_with(1)

    def test_daily_free_quota_429_is_not_retried_and_obeys_reset_header(self):
        now = 1_800_000_000.0
        reset_at = now + 86_400
        response = SimpleNamespace(
            status_code=429,
            text="Rate limit exceeded: free-models-per-day",
            headers={
                "X-RateLimit-Limit": "50",
                "X-RateLimit-Remaining": "0",
                "X-RateLimit-Reset": str(reset_at),
            },
        )
        with (
            patch.object(self.or_client.time, "time", return_value=now),
            patch.object(self.or_client.requests, "post", return_value=response) as post,
            patch.object(self.or_client.time, "sleep") as sleep,
        ):
            with self.assertRaises(self.or_client.OpenRouterRequestError) as raised:
                self.client._call(
                    self.or_client.FREE_ROUTER,
                    [{"role": "user", "content": "test"}],
                    max_retries=3,
                )

            self.assertEqual(
                self.or_client._rate_limited[self.or_client.FREE_ROUTER],
                reset_at,
            )
            post.assert_called_once()
            sleep.assert_not_called()
            self.assertIn("no retry will be attempted", str(raised.exception))
            self.assertIn("UTC", str(raised.exception))

    def test_rate_limit_with_reset_in_future_is_suppressed_without_sleeping(self):
        now = 1_800_000_000.0
        reset_at = now + 120
        response = SimpleNamespace(
            status_code=429,
            text="Rate limit exceeded",
            headers={"X-RateLimit-Reset": str(reset_at)},
        )
        with (
            patch.object(self.or_client.time, "time", return_value=now),
            patch.object(self.or_client.requests, "post", return_value=response) as post,
            patch.object(self.or_client.time, "sleep") as sleep,
        ):
            with self.assertRaises(self.or_client.OpenRouterRequestError) as raised:
                self.client._call(
                    self.or_client.FREE_ROUTER,
                    [{"role": "user", "content": "test"}],
                    max_retries=3,
                )

        self.assertIn("requests are suppressed", str(raised.exception))
        post.assert_called_once()
        sleep.assert_not_called()

class ConfirmationTests(unittest.TestCase):
    def setUp(self):
        confirmation._reset_for_tests()

    def tearDown(self):
        confirmation._reset_for_tests()

    def test_existing_file_requires_confirmation_before_overwrite(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "existing.txt"
            path.write_text("original", encoding="utf-8")

            result = file_controller.write_file(str(path), "replacement")
            self.assertIn("Confirmation required", result)
            self.assertEqual(path.read_text(encoding="utf-8"), "original")

            same_turn = file_controller.write_file(
                str(path), "replacement", confirm_overwrite=True
            )
            self.assertIn("separate turn", same_turn)
            self.assertEqual(path.read_text(encoding="utf-8"), "original")

            confirmation.note_user_turn("yes")
            result = file_controller.write_file(
                str(path), "replacement", confirm_overwrite=True
            )
            self.assertIn("Written to", result)
            self.assertEqual(path.read_text(encoding="utf-8"), "replacement")

    def test_message_is_not_sent_without_explicit_confirmation(self):
        with patch.object(send_message, "_send_whatsapp") as send:
            result = send_message.send_message(
                {
                    "receiver": "Alex",
                    "message_text": "Running late",
                    "platform": "whatsapp",
                }
            )

        self.assertIn("Confirmation required", result)
        send.assert_not_called()

    def test_message_sends_only_after_separate_explicit_confirmation(self):
        parameters = {
            "receiver": "Alex",
            "message_text": "Running late",
            "platform": "whatsapp",
        }
        with patch.object(send_message, "_send_whatsapp", return_value="Message sent.") as send:
            prompt = send_message.send_message(parameters)
            self.assertIn("Confirmation required", prompt)
            send.assert_not_called()

            confirmation.note_user_turn("yes")
            result = send_message.send_message({**parameters, "confirmed": True})

        self.assertEqual(result, "Message sent.")
        send.assert_called_once_with("Alex", "Running late")

    def test_delete_waits_for_a_separate_confirmation_turn(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "important.txt"
            path.write_text("keep until confirmed", encoding="utf-8")
            with patch.object(file_controller.send2trash, "send2trash") as trash:
                prompt = file_controller.delete_file(str(path))
                self.assertIn("Confirmation required", prompt)
                trash.assert_not_called()
                self.assertTrue(path.exists())

                confirmation.note_user_turn("yes, delete it")
                result = file_controller.delete_file(str(path), confirm=True)

            self.assertIn("Moved to Recycle Bin", result)
            trash.assert_called_once_with(str(path))

    def test_executor_stops_for_confirmation_instead_of_reporting_success(self):
        with self.assertRaises(ConfirmationRequired):
            _validate_tool_result(
                "send_message",
                {},
                "Confirmation required to send this message.",
            )
        with self.assertRaisesRegex(RuntimeError, "canvas did not show enough pixel changes"):
            _validate_tool_result(
                "computer_control",
                {"action": "draw_spacecraft"},
                "Paint spacecraft drawing failed: the canvas did not show enough pixel changes.",
            )

    def test_draw_object_requires_verified_success_and_uses_current_goal(self):
        parameters = _inject_context(
            {"action": "draw_object", "description": "a spacecraft"},
            "computer_control",
            {},
            goal="Can you draw a car for me?",
        )
        self.assertEqual(parameters["description"], "Can you draw a car for me?")
        self.assertEqual(
            _validate_tool_result(
                "computer_control",
                parameters,
                "Drew and verified a car.",
            ),
            "Drew and verified a car.",
        )
        with self.assertRaisesRegex(RuntimeError, "planner unavailable"):
            _validate_tool_result(
                "computer_control",
                parameters,
                "Drawing plan generation failed (RuntimeError): planner unavailable",
            )

    def test_executor_does_not_retry_or_summarize_failed_drawing(self):
        plan = {
            "steps": [
                {
                    "step": 1,
                    "tool": "computer_control",
                    "description": "Draw the requested object",
                    "parameters": {
                        "action": "draw_object",
                        "description": "a spacecraft",
                    },
                }
            ]
        }
        with (
            patch("agent.executor.create_plan", return_value=plan),
            patch(
                "agent.executor._call_tool",
                return_value="Drawing plan generation failed: planner unavailable",
            ) as call_tool,
            patch("agent.executor.analyze_error") as analyze_error,
            patch.object(AgentExecutor, "_summarize") as summarize,
        ):
            result = AgentExecutor().execute("Draw a car.")

        self.assertIn("Drawing failed", result)
        self.assertIn("planner unavailable", result)
        self.assertEqual(call_tool.call_count, 1)
        self.assertEqual(
            call_tool.call_args.args[1]["description"],
            "Draw a car.",
        )
        analyze_error.assert_not_called()
        summarize.assert_not_called()

    def test_confirmation_requires_a_separate_affirmative_user_turn(self):
        details = {"recipient": "Alex"}
        self.assertIn(
            "Confirmation required",
            confirmation.require_confirmation("send_message", details),
        )
        self.assertIn(
            "separate turn",
            confirmation.require_confirmation("send_message", details, confirmed=True),
        )

        confirmation.note_user_turn("No, cancel that")
        self.assertIn(
            "not an explicit confirmation",
            confirmation.require_confirmation("send_message", details, confirmed=True),
        )

        confirmation.note_user_turn("Yes, go ahead")
        self.assertIsNone(
            confirmation.require_confirmation("send_message", details, confirmed=True)
        )

    def test_only_one_sensitive_operation_can_be_pending_at_a_time(self):
        first = {"recipient": "Alex"}
        second = {"recipient": "Jordan"}
        confirmation.require_confirmation("send_message", first)

        result = confirmation.require_confirmation("send_message", second)
        self.assertIn("existing pending operation", result)

        confirmation.note_user_turn("yes")
        self.assertIsNone(
            confirmation.require_confirmation("send_message", first, confirmed=True)
        )
        self.assertIn(
            "Confirmation required",
            confirmation.require_confirmation("send_message", second),
        )


class WindowsSystemControlTests(unittest.TestCase):
    def test_direct_language_mapping_does_not_need_ai(self):
        examples = {
            "Increase brightness": ("brightness_up", 10),
            "Decrease brightness": ("brightness_down", 10),
            "Set brightness to 50%": ("brightness_set", 50),
            "Set brightness to maximum": ("brightness_set", 100),
            "Increase brightness by 20%": ("brightness_up", 20),
            "Set volume to minimum": ("volume_set", 0),
            "Set volume to 30%": ("volume_set", 30),
            "Mute microphone": ("microphone_mute", None),
            "Check microphone status": ("microphone_get", None),
        }
        for request, expected in examples.items():
            with self.subTest(request=request):
                result = computer_settings._parse_direct_control(request)
                self.assertEqual((result["action"], result["value"]), expected)

    def test_windows_volume_helper_sets_and_reads_back_actual_scalar(self):
        import types

        class Endpoint:
            volume = 0.25
            muted = False

            def SetMasterVolumeLevelScalar(self, value, _event):
                self.volume = value

            def GetMasterVolumeLevelScalar(self):
                return self.volume

            def GetMute(self):
                return self.muted

            def SetMute(self, value, _event):
                self.muted = bool(value)

        endpoint = Endpoint()
        comtypes_mock = types.SimpleNamespace(
            CoInitialize=Mock(), CoUninitialize=Mock()
        )
        with (
            patch.dict("sys.modules", {"comtypes": comtypes_mock}),
            patch.object(computer_settings, "_windows_audio_endpoint", return_value=endpoint),
        ):
            result = computer_settings._windows_audio_control("set", 30)
            self.assertEqual(result["volume"], 30)
            mute_result = computer_settings._windows_audio_control("mute", True)

        self.assertTrue(mute_result["muted"])
        self.assertEqual(mute_result["volume"], 30)
        self.assertEqual(comtypes_mock.CoInitialize.call_count, 2)
        self.assertEqual(comtypes_mock.CoUninitialize.call_count, 2)

    def test_verified_direct_volume_action_does_not_require_pyautogui(self):
        with (
            patch.object(computer_settings, "_OS", "Windows"),
            patch.object(computer_settings, "_PYAUTOGUI", False),
            patch.object(
                computer_settings,
                "_windows_audio_control",
                return_value={"volume": 30, "muted": False},
            ) as audio_control,
        ):
            result = computer_settings.computer_settings({
                "action": "volume_set",
                "value": "30",
            })

        self.assertIn("30%", result)
        self.assertIn("verified", result)
        audio_control.assert_called_once_with("set", 30)

    def test_direct_brightness_action_reports_unsupported_hardware(self):
        with (
            patch.object(computer_settings, "_OS", "Windows"),
            patch.object(computer_settings, "_PYAUTOGUI", False),
            patch.dict("sys.modules", {"or_client": None}),
            patch.object(
                computer_settings,
                "_windows_brightness",
                return_value={"supported": False, "brightness": None},
            ),
        ):
            result = computer_settings.computer_settings({
                "description": "Set brightness to 50%",
            })

        self.assertIn("not exposed by this display", result)
        self.assertIn("external monitors", result)

    def test_brightness_at_device_limit_is_not_reported_as_changed(self):
        with (
            patch.object(computer_settings, "_OS", "Windows"),
            patch.object(
                computer_settings,
                "_windows_brightness",
                return_value={
                    "supported": True,
                    "brightness": 100,
                    "previous": 100,
                },
            ),
        ):
            result = computer_settings._run_direct_control("brightness_up")

        self.assertIn("already at maximum", result)
        self.assertIn("no change was needed", result)

    def test_microphone_control_is_separate_from_jarvis_internal_capture(self):
        player = SimpleNamespace(write_log=Mock(), muted=False)
        with (
            patch.object(computer_settings, "_OS", "Windows"),
            patch.object(computer_settings, "_PYAUTOGUI", False),
            patch.object(
                computer_settings,
                "_windows_audio_control",
                return_value={"volume": 100, "muted": True},
            ) as audio_control,
        ):
            result = computer_settings.computer_settings({
                "description": "Mute microphone",
            }, player=player)

        audio_control.assert_called_once_with("mute", True, capture=True)
        self.assertIn("Windows microphone endpoint is muted", result)
        self.assertIn("Gemini Live streaming were not changed", result)
        self.assertFalse(player.muted)


if __name__ == "__main__":
    unittest.main()
