import os
import sys
import types
import unittest
from unittest.mock import Mock, call, patch

from actions import browser_control, open_app


class ChromeExecutableTests(unittest.TestCase):
    def test_find_chrome_executable_checks_per_user_install(self):
        executable = (
            r"C:\Users\Tester\AppData\Local\Google\Chrome\Application\chrome.exe"
        )
        fake_winreg = types.SimpleNamespace(
            KEY_READ=1,
            HKEY_CURRENT_USER=object(),
            HKEY_LOCAL_MACHINE=object(),
            OpenKey=Mock(side_effect=OSError("missing registry key")),
        )
        environment = {
            "LOCALAPPDATA": r"C:\Users\Tester\AppData\Local",
            "PROGRAMFILES": "",
            "PROGRAMFILES(X86)": "",
            "PROGRAMW6432": "",
        }
        with (
            patch.object(open_app.platform, "system", return_value="Windows"),
            patch.dict(os.environ, environment),
            patch.dict(sys.modules, {"winreg": fake_winreg}),
            patch.object(open_app.shutil, "which", return_value=None),
            patch.object(
                open_app.os.path,
                "isfile",
                side_effect=lambda candidate: candidate == executable,
            ),
        ):
            result = open_app._find_chrome_executable()

        self.assertEqual(result, executable)

    def test_windows_chrome_launch_uses_resolved_executable(self):
        executable = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
        with (
            patch.object(open_app, "_find_chrome_executable", return_value=executable),
            patch.object(open_app.subprocess, "Popen") as popen,
        ):
            self.assertTrue(open_app._launch_windows("chrome"))

        popen.assert_called_once_with(
            [executable],
            stdout=open_app.subprocess.DEVNULL,
            stderr=open_app.subprocess.DEVNULL,
        )

    def test_open_app_reuses_running_chrome_without_launch_failure(self):
        existing_window = ("Gmail - Google Chrome", 123)
        with (
            patch.object(open_app.platform, "system", return_value="Windows"),
            patch.object(open_app, "_normalize", return_value="chrome"),
            patch.object(open_app, "_windows_app_window", return_value=existing_window),
            patch.object(open_app, "_activate_windows_app") as activate,
            patch.object(open_app, "_launch_windows") as launch,
        ):
            result = open_app.open_app({"app_name": "Chrome"})

        activate.assert_called_once_with(existing_window)
        launch.assert_not_called()
        self.assertIn("already running", result)


class ChromeNavigationTests(unittest.TestCase):
    def setUp(self):
        browser_control._ACTIVE_BROWSER = None

    def tearDown(self):
        browser_control._ACTIVE_BROWSER = None

    def test_ensure_chrome_uses_existing_window_without_relaunching(self):
        window = types.SimpleNamespace(title="Google Chrome", _hWnd=100)
        with (
            patch.object(browser_control, "_get_chrome_windows", return_value=[window]),
            patch("actions.open_app.open_app") as launch,
        ):
            result_window, status = browser_control._ensure_chrome_window()

        self.assertIs(result_window, window)
        self.assertEqual(status, "existing")
        launch.assert_not_called()

    def test_late_window_detection_overrides_open_app_failure(self):
        window = types.SimpleNamespace(title="Google Chrome", _hWnd=100)
        with (
            patch.object(
                browser_control,
                "_get_chrome_windows",
                side_effect=[[], [window]],
            ),
            patch("actions.open_app.open_app", return_value="Could not verify Chrome"),
        ):
            result_window, status = browser_control._ensure_chrome_window()

        self.assertIs(result_window, window)
        self.assertEqual(status, "window verified")

    def test_address_bar_clipboard_fallback_restores_previous_text(self):
        clipboard = {"text": "user clipboard"}

        def copy_text(text):
            clipboard["text"] = text

        def hotkey(*keys):
            if keys == ("ctrl", "c"):
                clipboard["text"] = "https://mail.google.com/"

        pyautogui = types.SimpleNamespace(
            hotkey=Mock(side_effect=hotkey),
            press=Mock(),
        )
        pyperclip = types.SimpleNamespace(
            paste=lambda: clipboard["text"],
            copy=copy_text,
        )
        window = types.SimpleNamespace(_hWnd=100)

        with (
            patch.object(browser_control, "_activate_chrome_window", return_value=True),
            patch.object(browser_control, "_read_chrome_url_from_uia", return_value=None),
            patch.dict(sys.modules, {"pyautogui": pyautogui, "pyperclip": pyperclip}),
            patch.object(browser_control.time, "sleep"),
        ):
            result = browser_control._read_chrome_url(
                window,
                focus_address=True,
                clipboard_fallback=True,
            )

        self.assertEqual(result, "https://mail.google.com/")
        self.assertEqual(clipboard["text"], "user clipboard")
        self.assertIn(call("ctrl", "c"), pyautogui.hotkey.call_args_list)

    def test_address_bar_uia_reads_url_without_clipboard(self):
        control = types.SimpleNamespace(
            element_info=types.SimpleNamespace(name="Address and search bar"),
            get_value=lambda: "https://mail.google.com/",
            window_text=lambda: "",
        )
        chrome_window = types.SimpleNamespace(
            descendants=lambda control_type: [control] if control_type == "Edit" else []
        )
        app = types.SimpleNamespace(window=lambda handle: chrome_window)
        fake_pywinauto = types.SimpleNamespace(
            Application=Mock(return_value=types.SimpleNamespace(
                connect=Mock(return_value=app)
            ))
        )
        with patch.dict(sys.modules, {"pywinauto": fake_pywinauto}):
            result = browser_control._read_chrome_url_from_uia(
                types.SimpleNamespace(_hWnd=100)
            )

        self.assertEqual(result, "https://mail.google.com/")

    def test_navigation_continues_when_url_accessibility_is_unavailable(self):
        window = types.SimpleNamespace(title="Previous page - Google Chrome", _hWnd=100)

        def hotkey(*keys):
            if keys == ("ctrl", "t"):
                window.title = "New Tab - Google Chrome"

        def press(key):
            if key == "enter":
                window.title = "Gmail - Google Chrome"

        pyautogui = types.SimpleNamespace(
            hotkey=Mock(side_effect=hotkey),
            write=Mock(),
            press=Mock(side_effect=press),
        )
        with (
            patch.object(browser_control.platform, "system", return_value="Windows"),
            patch.object(browser_control, "_ensure_chrome_window", return_value=(window, "existing")),
            patch.object(browser_control, "_activate_chrome_window", return_value=True),
            patch.object(browser_control, "_read_chrome_url", return_value=None),
            patch.object(browser_control, "_chrome_tab_count", side_effect=[1, 2]),
            patch.dict(sys.modules, {"pyautogui": pyautogui}),
            patch.object(browser_control.time, "sleep"),
        ):
            result = browser_control._chrome_navigate(
                "https://mail.google.com/",
                new_tab=True,
            )

        self.assertIn("New tab created", result)
        self.assertIn("destination URL could not be verified", result)
        self.assertNotIn("Website loaded", result)
        self.assertIn(call("ctrl", "t"), pyautogui.hotkey.call_args_list)
        self.assertIn(call("ctrl", "l"), pyautogui.hotkey.call_args_list)
        pyautogui.write.assert_called_once_with(
            "https://mail.google.com/",
            interval=0.01,
        )

    def test_unverified_new_tab_does_not_navigate_current_page(self):
        window = types.SimpleNamespace(title="Existing page - Google Chrome", _hWnd=100)
        clock = [0.0]
        pyautogui = types.SimpleNamespace(
            hotkey=Mock(),
            write=Mock(),
            press=Mock(),
        )
        with (
            patch.object(browser_control.platform, "system", return_value="Windows"),
            patch.object(browser_control, "_ensure_chrome_window", return_value=(window, "existing")),
            patch.object(browser_control, "_activate_chrome_window", return_value=True),
            patch.object(browser_control, "_read_chrome_url", return_value=None),
            patch.object(browser_control, "_chrome_tab_count", return_value=None),
            patch.dict(sys.modules, {"pyautogui": pyautogui}),
            patch.object(browser_control.time, "monotonic", side_effect=lambda: clock[0]),
            patch.object(
                browser_control.time,
                "sleep",
                side_effect=lambda seconds: clock.__setitem__(0, clock[0] + seconds),
            ),
        ):
            result = browser_control._chrome_navigate(
                "https://mail.google.com/",
                new_tab=True,
            )

        self.assertIn("new tab could not be verified", result)
        self.assertIn("navigation was not sent", result)
        self.assertEqual(pyautogui.hotkey.call_args_list, [call("ctrl", "t")])
        pyautogui.write.assert_not_called()

    def test_navigation_succeeds_when_url_is_verified_and_title_stabilizes(self):
        window = types.SimpleNamespace(title="Previous page - Google Chrome", _hWnd=100)
        clock = [0.0]

        def sleep(seconds):
            clock[0] += seconds

        def press(key):
            if key == "enter":
                window.title = "Gmail - Google Chrome"

        pyautogui = types.SimpleNamespace(
            hotkey=Mock(),
            write=Mock(),
            press=Mock(side_effect=press),
        )
        with (
            patch.object(browser_control.platform, "system", return_value="Windows"),
            patch.object(browser_control, "_ensure_chrome_window", return_value=(window, "existing")),
            patch.object(browser_control, "_activate_chrome_window", return_value=True),
            patch.object(
                browser_control,
                "_read_chrome_url",
                side_effect=[None, "https://mail.google.com/"],
            ),
            patch.dict(sys.modules, {"pyautogui": pyautogui}),
            patch.object(browser_control.time, "monotonic", side_effect=lambda: clock[0]),
            patch.object(browser_control.time, "sleep", side_effect=sleep),
        ):
            result = browser_control._chrome_navigate("https://mail.google.com/")

        self.assertIn("Website loaded", result)
        self.assertIn("https://mail.google.com/", result)
        self.assertIn("Gmail - Google Chrome", result)

    def test_matching_url_with_unrelated_stale_title_is_not_success(self):
        window = types.SimpleNamespace(title="Previous page - Google Chrome", _hWnd=100)
        clock = [0.0]
        pyautogui = types.SimpleNamespace(
            hotkey=Mock(),
            write=Mock(),
            press=Mock(),
        )
        with (
            patch.object(browser_control.platform, "system", return_value="Windows"),
            patch.object(browser_control, "_ensure_chrome_window", return_value=(window, "existing")),
            patch.object(browser_control, "_activate_chrome_window", return_value=True),
            patch.object(
                browser_control,
                "_read_chrome_url",
                side_effect=[None, "https://mail.google.com/"] * 4,
            ),
            patch.dict(sys.modules, {"pyautogui": pyautogui}),
            patch.object(browser_control.time, "monotonic", side_effect=lambda: clock[0]),
            patch.object(
                browser_control.time,
                "sleep",
                side_effect=lambda seconds: clock.__setitem__(0, clock[0] + seconds),
            ),
        ):
            result = browser_control._chrome_navigate("https://mail.google.com/")

        self.assertIn("did not confirm the requested site", result)
        self.assertNotIn("Website loaded", result)


if __name__ == "__main__":
    unittest.main()
