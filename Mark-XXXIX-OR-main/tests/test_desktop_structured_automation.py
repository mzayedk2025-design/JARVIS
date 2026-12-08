import json
import unittest
from pathlib import Path
from unittest.mock import patch

from actions import confirmation, desktop
from actions import computer_control, computer_settings


class StructuredDesktopAutomationTests(unittest.TestCase):
    def setUp(self):
        confirmation._reset_for_tests()

    def tearDown(self):
        confirmation._reset_for_tests()

    def test_structured_plan_preserves_app_mouse_keyboard_window_paint_and_settings(self):
        operations = [
            {"tool": "open_app", "parameters": {"app_name": "Paint"}},
            {
                "tool": "computer_control",
                "parameters": {"action": "click", "x": 100, "y": 120},
            },
            {
                "tool": "computer_control",
                "parameters": {"action": "hotkey", "keys": "ctrl+s"},
            },
            {
                "tool": "computer_control",
                "parameters": {"action": "focus_window", "title": "Paint"},
            },
            {
                "tool": "computer_control",
                "parameters": {"action": "screenshot"},
            },
            {
                "tool": "computer_control",
                "parameters": {
                    "action": "draw_object",
                    "description": "Draw a blue house",
                },
            },
            {
                "tool": "computer_settings",
                "parameters": {"action": "volume_set", "value": 40},
            },
            {
                "tool": "computer_settings",
                "parameters": {"action": "brightness_set", "value": 60},
            },
        ]
        with (
            patch(
                "actions.desktop._ask_gemini_for_desktop_action",
                return_value=json.dumps({"operations": operations}),
            ),
            patch("actions.open_app.open_app", return_value="Opened Paint") as open_app,
            patch(
                "actions.computer_control.computer_control",
                return_value="Desktop action complete",
            ) as computer_control,
            patch(
                "actions.computer_control._active_window_title",
                return_value="Paint",
            ),
            patch(
                "actions.computer_settings.computer_settings",
                return_value="Setting verified",
            ) as computer_settings,
        ):
            result = desktop.desktop_control({
                "action": "task",
                "task": "Open Paint, click at 100, 120, draw a house, and adjust settings.",
            })

        self.assertIn("Desktop action complete", result)
        self.assertEqual(open_app.call_count, 1)
        self.assertEqual(computer_control.call_count, 5)
        self.assertEqual(computer_settings.call_count, 2)
        self.assertEqual(
            computer_control.call_args_list[-1].kwargs["parameters"]["action"],
            "draw_object",
        )

    def test_generated_screen_coordinates_are_resolved_by_target_or_user_location(self):
        raw_plan = json.dumps({
            "operations": [
                {
                    "tool": "computer_control",
                    "parameters": {
                        "action": "screen_click",
                        "x": 400,
                        "y": 300,
                    },
                }
            ]
        })
        target_resolved = desktop._validate_desktop_operation_plan(
            raw_plan,
            task="Click the search icon",
        )
        self.assertEqual(
            target_resolved[0]["parameters"],
            {
                "action": "screen_click",
                "description": "Click the search icon",
            },
        )

        accepted = desktop._validate_desktop_operation_plan(
            raw_plan,
            task="Click at 700, 500",
        )
        self.assertEqual(
            accepted[0]["parameters"],
            {"action": "screen_click", "x": 700, "y": 500},
        )

    def test_generated_python_response_is_rejected_without_execution(self):
        with (
            patch(
                "actions.desktop._ask_gemini_for_desktop_action",
                return_value="print('not executed')",
            ),
            patch("actions.desktop._execute_generated_code", create=True) as execute,
        ):
            result = desktop.desktop_control({
                "action": "task",
                "task": "Do something on the desktop.",
            })

        self.assertIn("Desktop task rejected", result)
        execute.assert_not_called()

    def test_planner_prompt_requests_structured_operations_not_code(self):
        response = '{"operations":[{"tool":"computer_control","parameters":{"action":"active_window"}}]}'
        with patch("or_client.client.chat", return_value=response) as chat:
            result = desktop._ask_gemini_for_desktop_action("Inspect the active window")

        self.assertEqual(result, response)
        prompt = chat.call_args.args[0]
        self.assertIn('"operations" array', prompt)
        self.assertIn("Never return Python", prompt)

    def test_unknown_tools_and_unsafe_parameters_are_rejected(self):
        invalid_plans = [
            {"operations": [{"tool": "cmd_control", "parameters": {"task": "whoami"}}]},
            {
                "operations": [
                    {
                        "tool": "computer_control",
                        "parameters": {"action": "exec", "code": "print(1)"},
                    }
                ]
            },
            {
                "operations": [
                    {
                        "tool": "computer_control",
                        "parameters": {"action": "click", "x": -1, "y": 0},
                    }
                ]
            },
        ]
        for plan in invalid_plans:
            with self.subTest(plan=plan):
                with self.assertRaises(ValueError):
                    desktop._validate_desktop_operation_plan(json.dumps(plan))

    def test_wallpaper_url_rejects_non_http_schemes(self):
        with patch("urllib.request.urlretrieve") as urlretrieve:
            result = desktop.set_wallpaper_from_url("file:///C:/Users/Public/image.png")
        self.assertIn("HTTP or HTTPS", result)
        urlretrieve.assert_not_called()

        with self.assertRaisesRegex(ValueError, "HTTP or HTTPS"):
            desktop._validate_desktop_operation_plan(
                json.dumps({
                    "operations": [
                        {
                            "tool": "desktop_control",
                            "parameters": {
                                "action": "wallpaper_url",
                                "url": "file:///C:/Users/Public/image.png",
                            },
                        }
                    ]
                })
            )

    def test_focus_window_escapes_apple_script_title(self):
        malicious_title = 'Paint" to tell application "Terminal" to do shell script "open"'
        escaped = computer_control._escape_applescript_string(malicious_title)
        self.assertIn('Paint\\" to tell application \\"Terminal\\"', escaped)

    def test_file_operations_are_confined_to_standard_user_folders(self):
        allowed = desktop._validate_desktop_operation_plan(
            json.dumps({
                "operations": [
                    {
                        "tool": "file_controller",
                        "parameters": {
                            "action": "write",
                            "path": "desktop",
                            "name": "notes.txt",
                            "content": "hello",
                        },
                    }
                ]
            })
        )
        self.assertEqual(allowed[0]["tool"], "file_controller")

        outside_path = Path.home().parent / "outside-desktop-task.txt"
        with self.assertRaisesRegex(ValueError, "standard user folders"):
            desktop._validate_desktop_operation_plan(
                json.dumps({
                    "operations": [
                        {
                            "tool": "file_controller",
                            "parameters": {
                                "action": "read",
                                "path": str(outside_path),
                            },
                        }
                    ]
                })
            )

    def test_shell_keyboard_input_requires_separate_confirmation(self):
        parameters = {"action": "type", "text": "Remove-Item file.txt"}
        with (
            patch(
                "actions.computer_control._active_window_title",
                return_value="Administrator: Windows PowerShell",
            ),
            patch("actions.computer_control._type", return_value="Typed") as type_text,
        ):
            first_result = computer_control.computer_control(parameters)

        self.assertIn("Confirmation required", first_result)
        type_text.assert_not_called()

        confirmation.note_user_turn("yes")
        with (
            patch(
                "actions.computer_control._active_window_title",
                return_value="Administrator: Windows PowerShell",
            ),
            patch(
                "actions.computer_control._type",
                return_value="Typed",
            ) as type_text,
        ):
            confirmed_result = computer_control.computer_control(
                {**parameters, "confirmed": True}
            )

        self.assertEqual(confirmed_result, "Typed")
        type_text.assert_called_once_with("Remove-Item file.txt")

    def test_ordinary_application_typing_does_not_require_confirmation(self):
        with (
            patch(
                "actions.computer_control._active_window_title",
                return_value="Untitled - Notepad",
            ),
            patch(
                "actions.computer_control._type",
                return_value="Typed: hello",
            ) as type_text,
        ):
            result = computer_control.computer_control({
                "action": "type",
                "text": "hello",
            })

        self.assertEqual(result, "Typed: hello")
        type_text.assert_called_once_with("hello")

    def test_clean_desktop_requires_confirmation(self):
        with patch("actions.desktop.clean_desktop", return_value="Archived") as clean:
            first_result = desktop.desktop_control({"action": "clean"})
        self.assertIn("Confirmation required", first_result)
        clean.assert_not_called()

        confirmation.note_user_turn("yes")
        with patch("actions.desktop.clean_desktop", return_value="Archived") as clean:
            result = desktop.desktop_control({
                "action": "clean",
                "confirmed": True,
            })

        self.assertEqual(result, "Archived")
        clean.assert_called_once()

    def test_computer_restart_uses_existing_separate_turn_confirmation(self):
        operations = desktop._validate_desktop_operation_plan(
            json.dumps({
                "operations": [
                    {
                        "tool": "computer_settings",
                        "parameters": {"action": "restart"},
                    }
                ]
            })
        )
        with (
            patch.object(computer_settings, "_OS", "Windows"),
            patch.object(computer_settings.subprocess, "run") as run,
        ):
            first_result = desktop._execute_desktop_operations(operations)

            self.assertIn("Confirmation required", first_result)
            run.assert_not_called()

            confirmation.note_user_turn("yes")
            result = desktop._execute_desktop_operations(operations, confirmed=True)

        self.assertIn("restart", result)
        run.assert_called_once_with(
            ["shutdown", "/r", "/t", "10"], capture_output=True
        )

    def test_computer_settings_shell_typing_requires_confirmation(self):
        parameters = {
            "action": "type_text",
            "value": "Remove-Item file.txt",
        }
        with (
            patch.object(computer_settings, "_PYAUTOGUI", True),
            patch.object(computer_settings, "type_text") as type_text,
            patch(
                "actions.computer_control._active_window_title",
                return_value="PowerShell",
            ),
        ):
            first_result = computer_settings.computer_settings(parameters)
        self.assertIn("Confirmation required", first_result)
        type_text.assert_not_called()

        confirmation.note_user_turn("yes")
        with (
            patch.object(computer_settings, "_PYAUTOGUI", True),
            patch.object(computer_settings, "type_text") as type_text,
            patch(
                "actions.computer_control._active_window_title",
                return_value="PowerShell",
            ),
        ):
            result = computer_settings.computer_settings({
                **parameters,
                "confirmed": True,
            })

        self.assertIn("Typed:", result)
        type_text.assert_called_once_with(
            "Remove-Item file.txt", press_enter_after=False
        )


if __name__ == "__main__":
    unittest.main()
