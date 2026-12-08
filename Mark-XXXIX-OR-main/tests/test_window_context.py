import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from actions import browser_control, computer_control, open_app, window_context
from actions.window_context import WindowIdentity


class WindowContextTests(unittest.TestCase):
    def setUp(self):
        window_context.clear_history()

    def tearDown(self):
        window_context.clear_history()

    def _fake_windows(self, windows, foreground, activate=True):
        state = {"foreground": foreground}

        def set_foreground(hwnd):
            if activate:
                state["foreground"] = hwnd

        win32gui = SimpleNamespace(
            GetForegroundWindow=lambda: state["foreground"],
            IsWindow=lambda hwnd: hwnd in windows,
            GetWindowThreadProcessId=lambda hwnd: (1, windows[hwnd]["pid"]),
            GetClassName=lambda hwnd: windows[hwnd]["class_name"],
            GetWindowText=lambda hwnd: windows[hwnd]["title"],
            IsIconic=lambda _hwnd: False,
            ShowWindow=Mock(),
            SetForegroundWindow=Mock(side_effect=set_foreground),
        )
        win32process = SimpleNamespace(
            GetWindowThreadProcessId=win32gui.GetWindowThreadProcessId
        )
        win32con = SimpleNamespace(SW_RESTORE=9)
        modules = {
            "win32gui": win32gui,
            "win32process": win32process,
            "win32con": win32con,
        }
        return state, modules

    @staticmethod
    def _window(title, pid, class_name="Notepad"):
        return {"title": title, "pid": pid, "class_name": class_name}

    @staticmethod
    def _identity(hwnd, pid, title, class_name="Notepad"):
        return WindowIdentity("Windows", hwnd, pid, title, class_name)

    def _run_undo(self, identity, modules, *, verify=True):
        fake_gui = SimpleNamespace(hotkey=Mock())
        with (
            patch.dict(sys.modules, modules),
            patch("actions.window_context.platform.system", return_value="Windows"),
            patch.object(computer_control, "_require_pyautogui"),
            patch.object(computer_control, "pyautogui", fake_gui),
            patch.object(computer_control, "_verify_undo_text_removed", return_value=verify),
            patch.object(computer_control.time, "sleep"),
        ):
            window_context.record_action(
                "type",
                {"action": "type", "text": "hello Zayed"},
                identity,
            )
            result = computer_control.computer_control({"action": "undo"})
        return result, fake_gui.hotkey

    def test_typing_in_notepad_then_switching_to_chrome_undoes_in_notepad(self):
        windows = {
            101: self._window("Untitled - Notepad", 1001),
            202: self._window("Google Chrome", 2002, "Chrome_WidgetWin_1"),
        }
        state, modules = self._fake_windows(windows, foreground=202)
        result, hotkey = self._run_undo(
            self._identity(101, 1001, "Untitled - Notepad"),
            modules,
        )

        self.assertEqual(state["foreground"], 101)
        modules["win32gui"].SetForegroundWindow.assert_called_once_with(101)
        hotkey.assert_called_once_with("ctrl", "z")
        self.assertIn("Notepad", result)

    def test_failed_foreground_restoration_never_sends_ctrl_z(self):
        windows = {
            101: self._window("Untitled - Notepad", 1001),
            202: self._window("Google Chrome", 2002, "Chrome_WidgetWin_1"),
        }
        _, modules = self._fake_windows(windows, foreground=202, activate=False)
        result, hotkey = self._run_undo(
            self._identity(101, 1001, "Untitled - Notepad"),
            modules,
        )

        self.assertIn("no keyboard action was sent", result)
        hotkey.assert_not_called()

    def test_closed_original_window_is_reported_without_sending_ctrl_z(self):
        windows = {202: self._window("Google Chrome", 2002, "Chrome_WidgetWin_1")}
        _, modules = self._fake_windows(windows, foreground=202)
        result, hotkey = self._run_undo(
            self._identity(101, 1001, "Untitled - Notepad"),
            modules,
        )

        self.assertIn("no longer open", result)
        hotkey.assert_not_called()

    def test_windows_with_similar_titles_use_exact_handle_and_pid(self):
        windows = {
            101: self._window("Untitled - Notepad", 1001),
            102: self._window("Untitled - Notepad", 1002),
        }
        state, modules = self._fake_windows(windows, foreground=101)
        result, hotkey = self._run_undo(
            self._identity(102, 1002, "Untitled - Notepad"),
            modules,
        )

        self.assertEqual(state["foreground"], 102)
        modules["win32gui"].SetForegroundWindow.assert_called_once_with(102)
        hotkey.assert_called_once_with("ctrl", "z")
        self.assertIn("PID 1002", result)

    def test_named_target_matching_multiple_similar_windows_is_ambiguous(self):
        window_context.record_action(
            "type",
            {"action": "type", "text": "first"},
            self._identity(101, 1001, "Untitled - Notepad"),
        )
        window_context.record_action(
            "type",
            {"action": "type", "text": "second"},
            self._identity(102, 1002, "Untitled - Notepad"),
        )
        fake_gui = SimpleNamespace(hotkey=Mock())

        with (
            patch.object(computer_control, "_require_pyautogui"),
            patch.object(computer_control, "pyautogui", fake_gui),
        ):
            result = computer_control.computer_control(
                {"action": "undo", "title": "Notepad"}
            )

        self.assertIn("Several windows match", result)
        fake_gui.hotkey.assert_not_called()

    def test_missing_identity_is_ambiguous_and_does_not_use_active_window(self):
        window_context.record_action(
            "type",
            {"action": "type", "text": "hello"},
            None,
        )
        fake_gui = SimpleNamespace(hotkey=Mock())

        with (
            patch.object(computer_control, "_require_pyautogui"),
            patch.object(computer_control, "pyautogui", fake_gui),
        ):
            result = computer_control.computer_control({"action": "undo"})

        self.assertIn("Please identify the exact target window", result)
        fake_gui.hotkey.assert_not_called()

    def test_undo_uses_latest_action_across_sequential_app_windows(self):
        notepad = self._identity(101, 1001, "Untitled - Notepad")
        chrome = self._identity(202, 2002, "Google Chrome", "Chrome_WidgetWin_1")
        windows = {
            101: self._window(notepad.title, notepad.pid),
            202: self._window(chrome.title, chrome.pid, chrome.class_name),
        }
        state, modules = self._fake_windows(windows, foreground=101)
        fake_gui = SimpleNamespace(hotkey=Mock())
        window_context.record_action("type", {"text": "Notepad text"}, notepad)
        window_context.record_action("type", {"text": "Chrome text"}, chrome)

        with (
            patch.dict(sys.modules, modules),
            patch("actions.window_context.platform.system", return_value="Windows"),
            patch.object(computer_control, "_require_pyautogui"),
            patch.object(computer_control, "pyautogui", fake_gui),
            patch.object(computer_control, "_verify_undo_text_removed", return_value=True),
            patch.object(computer_control.time, "sleep"),
        ):
            first = computer_control.computer_control({"action": "undo"})
            second = computer_control.computer_control({"action": "undo"})

        self.assertIn("Google Chrome", first)
        self.assertIn("Notepad", second)
        self.assertEqual(state["foreground"], 101)
        self.assertEqual(
            fake_gui.hotkey.call_args_list,
            [call("ctrl", "z"), call("ctrl", "z")],
        )

    def test_newer_action_in_another_application_blocks_older_typing_undo(self):
        notepad = self._identity(101, 1001, "Untitled - Notepad")
        chrome = self._identity(202, 2002, "Google Chrome", "Chrome_WidgetWin_1")
        window_context.record_action(
            "type",
            {"action": "type", "text": "old Notepad text"},
            notepad,
        )
        window_context.record_action(
            "click",
            {"action": "click", "x": 400, "y": 300},
            chrome,
        )
        fake_gui = SimpleNamespace(hotkey=Mock())

        with (
            patch.object(computer_control, "_require_pyautogui"),
            patch.object(computer_control, "pyautogui", fake_gui),
        ):
            result = computer_control.computer_control({"action": "undo"})

        self.assertIn("latest action (click) cannot be safely undone", result)
        fake_gui.hotkey.assert_not_called()

    def test_browser_action_is_recorded_and_blocks_unsafe_older_undo(self):
        chrome = self._identity(202, 2002, "Google Chrome", "Chrome_WidgetWin_1")
        window_context.record_action(
            "type",
            {"action": "type", "text": "old Notepad text"},
            self._identity(101, 1001, "Untitled - Notepad"),
        )
        fake_gui = SimpleNamespace(hotkey=Mock())

        with (
            patch.object(
                browser_control,
                "_browser_control_dispatch",
                return_value="Website loaded.",
            ),
            patch.object(browser_control, "_capture_browser_target", return_value=chrome),
            patch.object(computer_control, "_require_pyautogui"),
            patch.object(computer_control, "pyautogui", fake_gui),
        ):
            result = browser_control.browser_control(
                {"action": "go_to", "url": "example.com"}
            )
            undo_result = computer_control.computer_control({"action": "undo"})

        self.assertIn("Website loaded", result)
        self.assertIn(
            "latest action (browser_control:go_to) cannot be safely undone",
            undo_result,
        )
        fake_gui.hotkey.assert_not_called()

    def test_open_app_is_recorded_as_newer_non_undoable_action(self):
        chrome = self._identity(202, 2002, "Google Chrome", "Chrome_WidgetWin_1")
        window_context.record_action(
            "type",
            {"action": "type", "text": "old Notepad text"},
            self._identity(101, 1001, "Untitled - Notepad"),
        )

        with (
            patch.object(open_app, "_open_app_dispatch", return_value="Opened Chrome."),
            patch(
                "actions.window_context.capture_foreground_window",
                return_value=chrome,
            ),
        ):
            result = open_app.open_app({"app_name": "Chrome"})
            undo_result = computer_control.computer_control({"action": "undo"})

        self.assertIn("Opened Chrome", result)
        self.assertIn("latest action (open_app) cannot be safely undone", undo_result)

    def test_ctrl_z_hotkey_uses_context_and_does_not_fall_through(self):
        windows = {101: self._window("Untitled - Notepad", 1001)}
        state, modules = self._fake_windows(windows, foreground=101)
        fake_gui = SimpleNamespace(hotkey=Mock())
        window_context.record_action(
            "type",
            {"action": "type", "text": "hello"},
            self._identity(101, 1001, "Untitled - Notepad"),
        )

        with (
            patch.dict(sys.modules, modules),
            patch("actions.window_context.platform.system", return_value="Windows"),
            patch.object(computer_control, "_require_pyautogui"),
            patch.object(computer_control, "pyautogui", fake_gui),
            patch.object(computer_control, "_verify_undo_text_removed", return_value=True),
            patch.object(computer_control.time, "sleep"),
        ):
            result = computer_control.computer_control(
                {"action": "hotkey", "keys": "ctrl+z"}
            )

        self.assertIn("Undid the previous typing action", result)
        self.assertEqual(state["foreground"], 101)
        fake_gui.hotkey.assert_called_once_with("ctrl", "z")

    def test_continue_restores_the_original_window_without_sending_keys(self):
        windows = {
            101: self._window("Untitled - Notepad", 1001),
            202: self._window("Google Chrome", 2002, "Chrome_WidgetWin_1"),
        }
        state, modules = self._fake_windows(windows, foreground=202)
        window_context.record_action(
            "type",
            {"action": "type", "text": "hello"},
            self._identity(101, 1001, "Untitled - Notepad"),
        )
        fake_gui = SimpleNamespace(hotkey=Mock())

        with (
            patch.dict(sys.modules, modules),
            patch("actions.window_context.platform.system", return_value="Windows"),
            patch.object(computer_control, "pyautogui", fake_gui),
        ):
            result = computer_control.computer_control({"action": "continue"})

        self.assertIn("ready to continue", result)
        self.assertEqual(state["foreground"], 101)
        fake_gui.hotkey.assert_not_called()

    def test_repeat_restores_the_original_window_before_replaying_typing(self):
        identity = self._identity(101, 1001, "Untitled - Notepad")
        windows = {
            101: self._window(identity.title, identity.pid),
            202: self._window("Google Chrome", 2002, "Chrome_WidgetWin_1"),
        }
        state, modules = self._fake_windows(windows, foreground=202)
        window_context.record_action(
            "type",
            {"action": "type", "text": "hello again"},
            identity,
        )

        with (
            patch.dict(sys.modules, modules),
            patch("actions.window_context.platform.system", return_value="Windows"),
            patch.object(
                computer_control,
                "_computer_control_dispatch",
                return_value="Typed: hello again",
            ) as dispatch,
        ):
            result = computer_control.computer_control({"action": "repeat"})

        self.assertIn("Repeated the previous action", result)
        self.assertEqual(state["foreground"], 101)
        dispatch.assert_called_once()
        self.assertEqual(dispatch.call_args.kwargs["parameters"]["text"], "hello again")

    def test_settings_undo_delegates_to_target_aware_computer_control(self):
        from actions import computer_settings

        with (
            patch.object(computer_settings, "_PYAUTOGUI", True),
            patch(
                "actions.computer_control.computer_control",
                return_value="Undid the previous typing action in Notepad.",
            ) as control,
            patch(
                "actions.window_context.capture_foreground_window",
                return_value=None,
            ),
        ):
            result = computer_settings.computer_settings({"action": "undo"})

        self.assertIn("Undid the previous typing action", result)
        control.assert_called_once_with({"action": "undo"})

    def test_paint_drawing_undo_keeps_using_verified_drawing_history(self):
        identity = self._identity(303, 3003, "Untitled - Paint", "MSPaintApp")
        window_context.record_action(
            "draw_object",
            {"action": "draw_object", "description": "Draw a house."},
            identity,
        )

        with (
            patch(
                "actions.window_context.restore_window",
                return_value=(True, "Restored original Paint window"),
            ),
            patch("actions.window_context.foreground_matches", return_value=True),
            patch.object(
                computer_control,
                "_computer_control_dispatch",
                return_value="Drew and verified the requested undo in Paint.",
            ) as dispatch,
        ):
            result = computer_control.computer_control({"action": "undo"})

        self.assertIn("Undid the previous Paint drawing", result)
        dispatch.assert_called_once()
        self.assertEqual(
            dispatch.call_args.kwargs["parameters"]["action"],
            "draw_object",
        )

    def test_undo_restores_a_cleared_paint_canvas_in_its_original_window(self):
        import numpy as np

        identity = self._identity(303, 3003, "Untitled - Paint", "MSPaintApp")
        previous_session = {
            "application": "Paint",
            "subject": "car",
            "canvas_dimensions": {"width": 100, "height": 100},
            "operations": [{"type": "line"}],
            "modifications": [],
        }
        window_context.record_action(
            "clear_canvas",
            {"_previous_drawing_session": previous_session},
            identity,
        )
        window = SimpleNamespace(_hWnd=303)
        blank = np.full((100, 100, 3), 255, dtype=np.uint8)
        restored = blank.copy()
        restored[20:40, 20:40] = 0
        fake_gui = SimpleNamespace(hotkey=Mock())

        with (
            patch(
                "actions.window_context.restore_window",
                return_value=(True, "Restored original Paint window"),
            ),
            patch(
                "actions.window_context.foreground_matches",
                return_value=True,
            ),
            patch.object(computer_control, "_paint_windows", return_value=[window]),
            patch.object(
                computer_control,
                "_find_paint_canvas",
                return_value=(0, 0, 100, 100),
            ),
            patch.object(
                computer_control,
                "_capture_paint_canvas",
                side_effect=[blank, restored],
            ),
            patch.object(computer_control, "_require_pyautogui"),
            patch.object(computer_control, "pyautogui", fake_gui),
            patch.object(computer_control.time, "sleep"),
        ):
            result = computer_control.computer_control({"action": "undo"})

        self.assertIn("Undid the Paint canvas clear", result)
        fake_gui.hotkey.assert_called_once_with("ctrl", "z")
        self.assertEqual(computer_control._get_drawing_session(), previous_session)

    def test_computer_control_records_window_identity_with_completed_action(self):
        identity = self._identity(101, 1001, "Untitled - Notepad")
        with (
            patch.object(
                window_context,
                "capture_foreground_window",
                side_effect=[identity, identity],
            ),
            patch.object(
                computer_control,
                "_computer_control_dispatch",
                return_value="Typed: hello",
            ),
        ):
            result = computer_control.computer_control(
                {"action": "type", "text": "hello"}
            )

        self.assertEqual(result, "Typed: hello")
        history = window_context.history_snapshot()
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0].window, identity)


if __name__ == "__main__":
    unittest.main()
