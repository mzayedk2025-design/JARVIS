import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from actions import computer_control, confirmation, file_controller, open_app, send_message
from agent.executor import ConfirmationRequired, _validate_tool_result


class ComputerControlTests(unittest.TestCase):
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

    def test_paint_robot_draws_only_after_finding_a_blank_canvas(self):
        window = SimpleNamespace(activate=lambda: None, maximize=lambda: None)
        with (
            patch.object(computer_control, "_get_os", return_value="windows"),
            patch.object(computer_control, "_paint_window", return_value=window),
            patch.object(computer_control, "_find_paint_canvas", return_value=(100, 100, 800, 600)),
            patch.object(computer_control, "_paint_canvas_is_blank", side_effect=[True, False]),
            patch.object(computer_control, "_select_paint_pencil", return_value=None),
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
            patch.object(computer_control, "_find_paint_canvas", return_value=(100, 100, 800, 600)),
            patch.object(computer_control, "_paint_canvas_is_blank", return_value=False),
            patch.object(computer_control, "_draw_path") as draw_path,
            patch.object(computer_control.time, "sleep"),
        ):
            result = computer_control._draw_paint_robot()

        self.assertIn("already contains artwork", result)
        draw_path.assert_not_called()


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


if __name__ == "__main__":
    unittest.main()
