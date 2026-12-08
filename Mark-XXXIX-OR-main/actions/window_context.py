"""In-memory target-window identity and desktop-action history."""

import copy
import platform
import threading
import time
from dataclasses import dataclass


@dataclass(frozen=True)
class WindowIdentity:
    platform: str
    hwnd: int | None
    pid: int | None
    title: str
    class_name: str = ""

    @property
    def is_stable(self) -> bool:
        return (
            self.platform == "Windows"
            and isinstance(self.hwnd, int)
            and self.hwnd > 0
            and isinstance(self.pid, int)
            and self.pid > 0
        )


@dataclass
class DesktopActionRecord:
    sequence: int
    action: str
    parameters: dict
    window: WindowIdentity | None
    attempted: bool = False


_MAX_HISTORY = 100
_HISTORY_LOCK = threading.RLock()
_HISTORY: list[DesktopActionRecord] = []
_NEXT_SEQUENCE = 1
_CAPTURE_WINDOW = object()

_MUTATING_ACTIONS = {
    "open_app",
    "clear_canvas",
    "type",
    "smart_type",
    "paste",
    "click",
    "left_click",
    "double_click",
    "right_click",
    "hotkey",
    "press",
    "scroll",
    "move",
    "drag",
    "draw",
    "draw_path",
    "draw_robot",
    "draw_spacecraft",
    "draw_object",
    "clear_field",
    "screen_click",
    "navigate",
    "scroll_continuously",
    "scroll_to_edge",
    "computer_settings:type_text",
    "computer_settings:write_on_screen",
    "computer_settings:type",
    "computer_settings:write",
    "computer_settings:press_key",
    "computer_settings:paste",
    "computer_settings:cut",
    "computer_settings:close_app",
    "computer_settings:close_window",
    "computer_settings:full_screen",
    "computer_settings:fullscreen",
    "computer_settings:minimize",
    "computer_settings:maximize",
    "computer_settings:snap_left",
    "computer_settings:snap_right",
    "computer_settings:switch_window",
    "computer_settings:refresh_page",
    "computer_settings:reload",
    "computer_settings:close_tab",
    "computer_settings:new_tab",
    "computer_settings:next_tab",
    "computer_settings:prev_tab",
    "computer_settings:go_back",
    "computer_settings:go_forward",
    "computer_settings:zoom_in",
    "computer_settings:zoom_out",
    "computer_settings:zoom_reset",
    "computer_settings:scroll_up",
    "computer_settings:scroll_down",
    "computer_settings:scroll_top",
    "computer_settings:scroll_bottom",
    "computer_settings:page_up",
    "computer_settings:page_down",
    "computer_settings:undo",
    "computer_settings:redo",
    "computer_settings:select_all",
    "computer_settings:save",
    "computer_settings:enter",
    "computer_settings:escape",
}

_UNDOABLE_ACTIONS = {
    "type",
    "computer_settings:type_text",
    "computer_settings:write_on_screen",
    "computer_settings:type",
    "computer_settings:write",
}

_REPEATABLE_ACTIONS = {
    "type",
    "smart_type",
    "paste",
    "click",
    "left_click",
    "double_click",
    "right_click",
    "press",
    "scroll",
    "move",
    "drag",
    "screen_click",
    "navigate",
    "computer_settings:type_text",
    "computer_settings:write_on_screen",
    "computer_settings:type",
    "computer_settings:write",
    "computer_settings:press_key",
    "computer_settings:scroll_up",
    "computer_settings:scroll_down",
    "computer_settings:scroll_top",
    "computer_settings:scroll_bottom",
    "computer_settings:page_up",
    "computer_settings:page_down",
}


def _is_mutating_action(action: str) -> bool:
    return action in _MUTATING_ACTIONS or action.startswith("browser_control:")


def capture_window(hwnd: int) -> WindowIdentity | None:
    system = platform.system()
    if system == "Windows":
        try:
            import win32gui
            import win32process

            hwnd = int(hwnd or 0)
            if not hwnd or not win32gui.IsWindow(hwnd):
                return None
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            return WindowIdentity(
                platform=system,
                hwnd=hwnd,
                pid=int(pid or 0) or None,
                title=win32gui.GetWindowText(hwnd).strip(),
                class_name=win32gui.GetClassName(hwnd),
            )
        except Exception as exc:
            print(f"[WindowContext] Could not capture Windows identity: {exc}")
            return None

    try:
        import pygetwindow

        for window in pygetwindow.getAllWindows():
            candidate = getattr(window, "_hWnd", None)
            if candidate and int(candidate) == int(hwnd):
                return WindowIdentity(
                    platform=system,
                    hwnd=int(candidate),
                    pid=None,
                    title=(window.title or "").strip(),
                )
    except Exception as exc:
        print(f"[WindowContext] Could not capture active-window identity: {exc}")
    return None


def capture_foreground_window() -> WindowIdentity | None:
    if platform.system() == "Windows":
        try:
            import win32gui

            hwnd = int(win32gui.GetForegroundWindow() or 0)
            return capture_window(hwnd) if hwnd else None
        except Exception as exc:
            print(f"[WindowContext] Could not capture foreground HWND: {exc}")
            return None

    try:
        import pygetwindow

        window = pygetwindow.getActiveWindow()
        hwnd = getattr(window, "_hWnd", None) if window else None
        return capture_window(hwnd) if hwnd else None
    except Exception as exc:
        print(f"[WindowContext] Could not capture active-window identity: {exc}")
        return None


def find_matching_windows(title_hint: str) -> list[WindowIdentity]:
        """Return visible top-level windows whose titles contain the explicit hint."""
        if not isinstance(title_hint, str) or not title_hint.strip():
            return []
        if platform.system() != "Windows":
            return []

        try:
            import win32gui

            title_key = title_hint.strip().casefold()
            matches = []

            def collect(hwnd, _):
                try:
                    if not win32gui.IsWindowVisible(hwnd):
                        return True
                    title = win32gui.GetWindowText(hwnd).strip()
                    if title and title_key in title.casefold():
                        identity = capture_window(hwnd)
                        if identity and identity.is_stable:
                            matches.append(identity)
                except Exception as exc:
                    print(f"[WindowContext] Skipping inaccessible window: {exc}")
                return True

            win32gui.EnumWindows(collect, None)
            unique = {
                (identity.hwnd, identity.pid): identity
                for identity in matches
            }
            return list(unique.values())
        except Exception as exc:
            print(f"[WindowContext] Could not enumerate windows: {exc}")
            return []


def record_action(
    action: str,
    parameters: dict | None = None,
    window: WindowIdentity | None | object = _CAPTURE_WINDOW,
) -> DesktopActionRecord:
    global _NEXT_SEQUENCE

    if window is _CAPTURE_WINDOW:
        window = capture_foreground_window()
    with _HISTORY_LOCK:
        record = DesktopActionRecord(
            sequence=_NEXT_SEQUENCE,
            action=action,
            parameters=copy.deepcopy(parameters or {}),
            window=window,
        )
        _NEXT_SEQUENCE += 1
        _HISTORY.append(record)
        if len(_HISTORY) > _MAX_HISTORY:
            del _HISTORY[:-_MAX_HISTORY]
        return record


def latest_action(*, include_attempted: bool = True) -> DesktopActionRecord | None:
    with _HISTORY_LOCK:
        for record in reversed(_HISTORY):
            if not _is_mutating_action(record.action):
                continue
            if include_attempted or not record.attempted:
                return copy.deepcopy(record)
    return None


def select_latest_action(
    *,
    title_hint: str = "",
    include_attempted: bool = False,
) -> tuple[DesktopActionRecord | None, str | None]:
    with _HISTORY_LOCK:
        candidates = [
            record
            for record in reversed(_HISTORY)
            if _is_mutating_action(record.action)
            and (include_attempted or not record.attempted)
        ]

    if not candidates:
        return None, "No recent desktop action is available in this session."
    if not title_hint:
        return copy.deepcopy(candidates[0]), None

    title_key = title_hint.strip().casefold()
    matches = [
        record for record in candidates
        if record.window and title_key in record.window.title.casefold()
    ]
    if not matches:
        return None, f"No recorded desktop action matches window {title_hint!r}."

    identities = {
        (record.window.hwnd, record.window.pid)
        for record in matches
        if record.window and record.window.is_stable
    }
    if len(identities) > 1:
        return (
            None,
            f"Several windows match {title_hint!r}. Please identify the exact window.",
        )
    if not identities:
        return None, "The matching window identity is incomplete; please identify the exact window."
    return copy.deepcopy(matches[0]), None


def mark_action_attempted(sequence: int) -> bool:
    with _HISTORY_LOCK:
        for record in reversed(_HISTORY):
            if record.sequence == sequence:
                record.attempted = True
                return True
    return False


def action_is_undoable(action: str) -> bool:
    return action in _UNDOABLE_ACTIONS


def action_is_repeatable(action: str) -> bool:
    return action in _REPEATABLE_ACTIONS


def foreground_matches(identity: WindowIdentity) -> bool:
    if not identity.is_stable:
        return False
    try:
        import win32gui
        import win32process

        foreground = int(win32gui.GetForegroundWindow() or 0)
        if foreground != identity.hwnd:
            return False
        _, pid = win32process.GetWindowThreadProcessId(foreground)
        return int(pid or 0) == identity.pid
    except Exception:
        return False


def restore_window(identity: WindowIdentity | None, timeout: float = 1.5) -> tuple[bool, str]:
    if identity is None or not identity.is_stable:
        return (
            False,
            "The original window cannot be uniquely identified. Please specify which window to use.",
        )
    if identity.platform != platform.system():
        return False, "The original window belongs to a different operating system session."

    try:
        import win32con
        import win32gui
        import win32process

        hwnd = identity.hwnd
        if not win32gui.IsWindow(hwnd):
            return False, f"The original window {identity.title!r} is no longer open."

        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        if int(pid or 0) != identity.pid:
            return False, "The recorded window handle now belongs to a different process."
        if identity.class_name and win32gui.GetClassName(hwnd) != identity.class_name:
            return False, "The recorded window identity no longer matches the original window."

        if win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        win32gui.SetForegroundWindow(hwnd)

        deadline = time.monotonic() + max(0.0, timeout)
        while time.monotonic() <= deadline:
            if foreground_matches(identity):
                return True, f"Restored original window: {identity.title or identity.hwnd}"
            time.sleep(0.05)

        return False, (
            f"Could not verify the original window {identity.title!r} in the foreground; "
            "no keyboard action was sent."
        )
    except Exception as exc:
        return False, f"Could not restore the original window: {exc}"


def history_snapshot() -> list[DesktopActionRecord]:
    with _HISTORY_LOCK:
        return copy.deepcopy(_HISTORY)


def clear_history() -> None:
    global _NEXT_SEQUENCE
    with _HISTORY_LOCK:
        _HISTORY.clear()
        _NEXT_SEQUENCE = 1
