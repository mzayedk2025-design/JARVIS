import sys
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image

from actions import computer_control, confirmation, window_context
from actions.window_context import WindowIdentity
from main import JarvisLive


class ScreenInteractionTests(unittest.TestCase):
    def setUp(self):
        confirmation._reset_for_tests()
        self.identity = WindowIdentity(
            "Windows", 101, 1001, "Notes - OneNote", "ApplicationFrameWindow"
        )
        with computer_control._SCROLL_STATE_LOCK:
            computer_control._SCROLL_ACTIVE = False
            computer_control._SCROLL_STOP_EVENT.clear()

    def tearDown(self):
        confirmation._reset_for_tests()
        with computer_control._SCROLL_STATE_LOCK:
            computer_control._SCROLL_ACTIVE = False
            computer_control._SCROLL_STOP_EVENT.clear()

    @staticmethod
    def _element(control_type, name, bounds=(100, 100, 200, 150), control=None):
        return {
            "type": control_type,
            "name": name,
            "bounds": bounds,
            "control": control or SimpleNamespace(),
        }

    def _click(self, description, elements, *, button="left", clicks=1, **kwargs):
        with (
            patch.object(
                computer_control, "_resolve_screen_window",
                return_value=(self.identity, None),
            ),
            patch.object(
                computer_control, "_window_screen_bounds",
                return_value=(0, 0, 1000, 800),
            ),
            patch.object(
                computer_control, "_capture_target_window",
                side_effect=[object(), object()],
            ),
            patch.object(
                computer_control, "_screen_accessible_elements",
                return_value=elements,
            ),
            patch.object(
                computer_control, "_screen_images_changed", return_value=True
            ),
            patch.object(window_context, "foreground_matches", return_value=True),
            patch.object(computer_control, "_require_pyautogui"),
            patch.object(computer_control.pyautogui, "click") as click,
            patch.object(computer_control.time, "sleep"),
        ):
            result = computer_control._screen_click(
                description,
                button=button,
                clicks=clicks,
                **kwargs,
            )
        return result, click

    def test_clicks_named_button_hyperlink_and_tab_via_accessibility(self):
        cases = (
            ("click Save button", self._element("Button", "Save"), (150, 125)),
            ("click GitHub link", self._element("Hyperlink", "GitHub"), (150, 125)),
            ("click Work tab", self._element("TabItem", "Work"), (150, 125)),
        )
        for description, element, point in cases:
            with self.subTest(description=description):
                result, click = self._click(description, [element])
                self.assertIn("verified a visible change", result)
                click.assert_called_once_with(*point, button="left", clicks=1)

    def test_right_and_double_click_are_preserved(self):
        element = self._element("Button", "Open")
        result, click = self._click(
            "Open button", [element], button="right", clicks=2
        )

        self.assertIn("Double-clicked", result)
        click.assert_called_once_with(150, 125, button="right", clicks=2)

    def test_explicit_coordinates_are_limited_to_the_target_window(self):
        result, click = self._click("", [], x=500, y=400)
        self.assertIn("verified a visible change", result)
        click.assert_called_once_with(500, 400, button="left", clicks=1)

        result, click = self._click("", [], x=1200, y=400)
        self.assertIn("outside the target window", result)
        click.assert_not_called()

    def test_top_right_query_selects_unique_accessible_control(self):
        button = self._element("Button", "Search", (800, 20, 850, 70))
        match, error = computer_control._match_screen_accessible_element(
            "click the button in the top right", [button], (0, 0, 1000, 800)
        )

        self.assertIsNone(error)
        self.assertEqual(match["name"], "Search")

    def test_ambiguous_targets_are_rejected_without_clicking(self):
        elements = [
            self._element("Button", "Search", (800, 20, 850, 70)),
            self._element("Button", "Search", (850, 20, 900, 70)),
        ]
        result, click = self._click("search button", elements)

        self.assertIn("Screen interaction ambiguous", result)
        click.assert_not_called()

    def test_sensitive_control_requires_exact_confirmation_in_a_separate_turn(self):
        target = self._element("Button", "Buy now")
        requested, first_click = self._click("Buy now button", [target])
        self.assertTrue(requested.startswith("Confirmation required"))
        first_click.assert_not_called()

        confirmation.note_user_turn("yes")
        confirmed, second_click = self._click(
            "Buy now button",
            [target],
            confirmed=True,
        )
        self.assertIn("verified a visible change", confirmed)
        second_click.assert_called_once_with(150, 125, button="left", clicks=1)

    def test_explicit_coordinates_do_not_bypass_sensitive_control_confirmation(self):
        target = self._element("Button", "Delete", bounds=(120, 110, 180, 140))
        result, click = self._click("", [target], x=150, y=125)

        self.assertTrue(result.startswith("Confirmation required"))
        click.assert_not_called()

    def test_screenshot_fallback_is_used_when_accessibility_cannot_find_target(self):
        with (
            patch.object(
                computer_control, "_resolve_screen_window",
                return_value=(self.identity, None),
            ),
            patch.object(
                computer_control, "_window_screen_bounds",
                return_value=(0, 0, 1000, 800),
            ),
            patch.object(
                computer_control, "_capture_target_window",
                side_effect=[object(), object()],
            ),
            patch.object(computer_control, "_screen_accessible_elements", return_value=[]),
            patch.object(
                computer_control, "_screen_find_details",
                return_value=(300, 240, "Lab Notes"),
            ) as find,
            patch.object(computer_control, "_screen_images_changed", return_value=True),
            patch.object(window_context, "foreground_matches", return_value=True),
            patch.object(computer_control, "_require_pyautogui"),
            patch.object(computer_control.pyautogui, "click") as click,
            patch.object(computer_control.time, "sleep"),
        ):
            result = computer_control._screen_click("Lab Notes")

        self.assertIn("verified a visible change", result)
        find.assert_called_once_with(
            "Lab Notes", self.identity, require_label=True
        )
        click.assert_called_once_with(300, 240, button="left", clicks=1)

    def test_visual_finder_is_scoped_to_target_window_and_rejects_outside_coordinates(self):
        vision = Mock(
            return_value="FOUND 400,300 | LABEL: Lab Notes | CONFIDENCE: HIGH"
        )
        fake_client = SimpleNamespace(vision=vision)
        screenshot = Image.new("RGB", (800, 600), "white")
        with (
            patch.dict(sys.modules, {"or_client": SimpleNamespace(client=fake_client)}),
            patch.object(computer_control, "_require_pyautogui"),
            patch.object(
                computer_control, "_window_screen_bounds",
                return_value=(100, 100, 900, 700),
            ),
            patch.object(
                computer_control.pyautogui, "screenshot", return_value=screenshot
            ) as capture,
        ):
            coordinates = computer_control._screen_find("Lab Notes", self.identity)
        self.assertEqual(coordinates, (400, 300))
        capture.assert_called_once_with(region=(100, 100, 800, 600))
        self.assertIn("CONFIDENCE: HIGH", vision.call_args.args[0])

        vision.return_value = (
            "FOUND 950,300 | LABEL: Lab Notes | CONFIDENCE: HIGH"
        )
        with (
            patch.dict(sys.modules, {"or_client": SimpleNamespace(client=fake_client)}),
            patch.object(computer_control, "_require_pyautogui"),
            patch.object(
                computer_control, "_window_screen_bounds",
                return_value=(100, 100, 900, 700),
            ),
            patch.object(
                computer_control.pyautogui, "screenshot", return_value=screenshot
            ),
        ):
            coordinates = computer_control._screen_find("Lab Notes", self.identity)
        self.assertIsNone(coordinates)

        for response in (
            "FOUND 400,300 | LABEL: Lab Notes | CONFIDENCE: LOW",
            "FOUND 400,300 | CONFIDENCE: HIGH",
        ):
            vision.return_value = response
            with (
                self.subTest(response=response),
                patch.dict(
                    sys.modules,
                    {"or_client": SimpleNamespace(client=fake_client)},
                ),
                patch.object(computer_control, "_require_pyautogui"),
                patch.object(
                    computer_control, "_window_screen_bounds",
                    return_value=(100, 100, 900, 700),
                ),
                patch.object(
                    computer_control.pyautogui,
                    "screenshot",
                    return_value=screenshot,
                ),
            ):
                target = computer_control._screen_find_details(
                    "Lab Notes",
                    self.identity,
                    require_label=True,
                )
            self.assertIsNone(target)

    def test_focus_change_and_failed_visual_verification_do_not_report_success(self):
        with (
            patch.object(
                computer_control, "_resolve_screen_window",
                return_value=(self.identity, None),
            ),
            patch.object(
                computer_control, "_window_screen_bounds",
                return_value=(0, 0, 1000, 800),
            ),
            patch.object(computer_control, "_capture_target_window", return_value=object()),
            patch.object(
                computer_control, "_screen_accessible_elements",
                return_value=[self._element("Button", "Save")],
            ),
            patch.object(window_context, "foreground_matches", return_value=False),
            patch.object(computer_control, "_require_pyautogui"),
            patch.object(computer_control.pyautogui, "click") as click,
        ):
            result = computer_control._screen_click("Save button")
        self.assertIn("lost foreground focus", result)
        click.assert_not_called()

        with (
            patch.object(
                computer_control, "_resolve_screen_window",
                return_value=(self.identity, None),
            ),
            patch.object(
                computer_control, "_window_screen_bounds",
                return_value=(0, 0, 1000, 800),
            ),
            patch.object(
                computer_control, "_capture_target_window",
                side_effect=[object(), object()],
            ),
            patch.object(
                computer_control, "_screen_accessible_elements",
                return_value=[self._element("Button", "Save")],
            ),
            patch.object(
                computer_control, "_screen_images_changed", return_value=False
            ),
            patch.object(window_context, "foreground_matches", return_value=True),
            patch.object(computer_control, "_require_pyautogui"),
            patch.object(computer_control.pyautogui, "click") as unverified_click,
            patch.object(computer_control.time, "sleep"),
        ):
            result = computer_control._screen_click("Save button")

        self.assertTrue(result.startswith("Click verification failed"))
        unverified_click.assert_called_once()

    def test_explicit_window_title_restores_only_a_unique_matching_window(self):
        with (
            patch.object(
                window_context, "find_matching_windows",
                return_value=[self.identity],
            ),
            patch.object(
                window_context, "foreground_matches",
                side_effect=[False, True],
            ),
            patch.object(
                window_context, "restore_window",
                return_value=(True, "Restored"),
            ) as restore,
        ):
            identity, error = computer_control._resolve_screen_window("OneNote")

        self.assertIsNone(error)
        self.assertEqual(identity, self.identity)
        restore.assert_called_once_with(self.identity)

        with (
            patch.object(
                window_context, "find_matching_windows",
                return_value=[self.identity, self.identity],
            ),
            patch.object(window_context, "restore_window") as restore,
        ):
            identity, error = computer_control._resolve_screen_window("OneNote")
        self.assertIsNone(identity)
        self.assertIn("Several windows match", error)
        restore.assert_not_called()

    def test_window_title_lookup_uses_visible_hwnd_pid_identities(self):
        windows = {
            101: ("Notes - OneNote", 1001, "ApplicationFrameWindow"),
            202: ("Google Chrome", 2002, "Chrome_WidgetWin_1"),
        }
        gui = SimpleNamespace(
            IsWindowVisible=lambda hwnd: True,
            GetWindowText=lambda hwnd: windows[hwnd][0],
            IsWindow=lambda hwnd: hwnd in windows,
            GetClassName=lambda hwnd: windows[hwnd][2],
            EnumWindows=lambda callback, context: [
                callback(hwnd, context) for hwnd in windows
            ],
        )
        process = SimpleNamespace(
            GetWindowThreadProcessId=lambda hwnd: (1, windows[hwnd][1])
        )
        with (
            patch.object(window_context.platform, "system", return_value="Windows"),
            patch.dict(sys.modules, {
                "win32gui": gui,
                "win32process": process,
            }),
        ):
            matches = window_context.find_matching_windows("OneNote")

        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0].hwnd, 101)
        self.assertEqual(matches[0].pid, 1001)

    def test_bounded_scroll_uses_direction_and_verifies_visible_movement(self):
        for direction in ("up", "down"):
            with self.subTest(direction=direction):
                with (
                    patch.object(
                        computer_control, "_resolve_screen_window",
                        return_value=(self.identity, None),
                    ),
                    patch.object(
                        computer_control, "_position_pointer_in_window",
                        return_value=True,
                    ),
                    patch.object(
                        computer_control, "_capture_target_window",
                        side_effect=[object(), object()],
                    ),
                    patch.object(
                        computer_control, "_screen_images_changed", return_value=True
                    ),
                    patch.object(window_context, "foreground_matches", return_value=True),
                    patch.object(computer_control, "_scroll") as scroll,
                    patch.object(computer_control.time, "sleep"),
                ):
                    result = computer_control._verified_scroll(direction, 3)
                self.assertIn("verified visible movement", result)
                scroll.assert_called_once_with(direction=direction, amount=3)

    def test_scroll_without_movement_is_not_reported_as_success(self):
        with (
            patch.object(
                computer_control, "_resolve_screen_window",
                return_value=(self.identity, None),
            ),
            patch.object(
                computer_control, "_position_pointer_in_window", return_value=True
            ),
            patch.object(
                computer_control, "_capture_target_window",
                side_effect=[object(), object()],
            ),
            patch.object(
                computer_control, "_screen_images_changed", return_value=False
            ),
            patch.object(window_context, "foreground_matches", return_value=True),
            patch.object(computer_control, "_scroll"),
            patch.object(computer_control.time, "sleep"),
        ):
            result = computer_control._verified_scroll("down", 3)
        self.assertTrue(result.startswith("Scroll verification failed"))

    def test_navigation_uses_visible_controls_not_assumed_shortcuts(self):
        with (
            patch.object(
                computer_control, "_resolve_screen_window",
                return_value=(self.identity, None),
            ),
            patch.object(
                computer_control, "_screen_click", return_value="Clicked Back"
            ) as click,
        ):
            result = computer_control._navigate("back")

        self.assertEqual(result, "Clicked Back")
        click.assert_called_once_with("Back button", title="")

        with (
            patch.object(
                computer_control, "_resolve_screen_window",
                return_value=(self.identity, None),
            ),
            patch.object(
                computer_control, "_screen_click", return_value="Clicked Next"
            ) as click,
        ):
            result = computer_control._navigate("next_page")
        self.assertEqual(result, "Clicked Next")
        click.assert_called_once_with("Next page button", title="")

    def test_next_tab_uses_adjacent_accessible_tab(self):
        selected = SimpleNamespace(is_selected=lambda: True)
        unselected = SimpleNamespace(is_selected=lambda: False)
        tabs = [
            self._element("TabItem", "Current", (10, 10, 100, 40), selected),
            self._element("TabItem", "Next", (110, 10, 200, 40), unselected),
        ]
        with (
            patch.object(
                computer_control, "_resolve_screen_window",
                return_value=(self.identity, None),
            ),
            patch.object(
                computer_control, "_screen_accessible_elements", return_value=tabs
            ),
            patch.object(
                computer_control, "_screen_click", return_value="Clicked Next"
            ) as click,
        ):
            result = computer_control._navigate("next_tab")

        self.assertEqual(result, "Clicked Next")
        click.assert_called_once_with("Next", x=155, y=25, title="")

    def test_continuous_scroll_runs_in_background_and_voice_stop_interrupts_it(self):
        started = threading.Event()
        completed = threading.Event()
        outcome = []
        ui = SimpleNamespace(write_log=lambda _message: None)
        jarvis = JarvisLive(ui)

        def verify_scroll(_before, _after):
            jarvis._record_latest_user_request("stop", source="voice")
            return True

        with (
            patch.object(
                computer_control, "_resolve_screen_window",
                return_value=(self.identity, None),
            ),
            patch.object(
                computer_control, "_position_pointer_in_window", return_value=True
            ),
            patch.object(
                computer_control, "_capture_target_window",
                side_effect=[object(), object()],
            ),
            patch.object(window_context, "foreground_matches", return_value=True),
            patch.object(computer_control, "_screen_images_changed", side_effect=verify_scroll),
            patch.object(computer_control, "_scroll") as scroll,
        ):
            result = computer_control._continuous_scroll(
                "down",
                completion_callback=lambda message: (
                    outcome.append(message),
                    completed.set(),
                ),
            )
            started.set()
            self.assertIn("Continuous scrolling started", result)
            self.assertTrue(started.is_set())
            self.assertTrue(completed.wait(2))

        self.assertEqual(scroll.call_count, 1)
        self.assertIn("stopped by user", outcome[0])
        self.assertFalse(computer_control._SCROLL_ACTIVE)

    def test_continuous_scroll_stops_when_target_loses_foreground(self):
        completed = threading.Event()
        outcome = []
        with (
            patch.object(
                computer_control, "_resolve_screen_window",
                return_value=(self.identity, None),
            ),
            patch.object(
                computer_control, "_position_pointer_in_window", return_value=True
            ),
            patch.object(
                computer_control, "_capture_target_window", return_value=object()
            ),
            patch.object(
                window_context, "foreground_matches", side_effect=[True, False]
            ),
            patch.object(computer_control, "_scroll") as scroll,
        ):
            result = computer_control._continuous_scroll(
                "down",
                completion_callback=lambda message: (
                    outcome.append(message),
                    completed.set(),
                ),
            )
            self.assertIn("Continuous scrolling started", result)
            self.assertTrue(completed.wait(2))

        scroll.assert_called_once_with(direction="down", amount=1)
        self.assertIn("lost foreground focus", outcome[0])


if __name__ == "__main__":
    unittest.main()
