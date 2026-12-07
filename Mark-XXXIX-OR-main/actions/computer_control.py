#computer_control.py
import io
import copy
import json
import math
import os
import re
import string
import subprocess
import sys
import threading
import time
import random
import traceback
from pathlib import Path
from actions.paths import get_desktop_path

try:
    import pyautogui
    pyautogui.FAILSAFE = True
    pyautogui.PAUSE    = 0.05
    _PYAUTOGUI = True
except ImportError:
    _PYAUTOGUI = False

try:
    import pyperclip
    _PYPERCLIP = True
except ImportError:
    _PYPERCLIP = False

def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


_BASE         = _base_dir()
_CONFIG_PATH  = _BASE / "config" / "api_keys.json"
_MEMORY_PATH  = _BASE / "memory" / "long_term.json"

def _load_config() -> dict:
    try:
        return json.loads(_CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}

def _get_os() -> str:
    return _load_config().get("os_system", "windows").lower()

_SAFE_SCREENSHOT_ROOTS = (
    Path.home(),
)

def _safe_screenshot_path(requested: str | None) -> Path:
    fallback = get_desktop_path() / "jarvis_screenshot.png"
    if not requested:
        return fallback
    try:
        p = Path(requested).expanduser().resolve()
        for root in _SAFE_SCREENSHOT_ROOTS:
            if p.is_relative_to(root.resolve()):
                p.parent.mkdir(parents=True, exist_ok=True)
                return p
    except Exception:
        pass
    return fallback

def _require_pyautogui():
    if not _PYAUTOGUI:
        raise RuntimeError("PyAutoGUI not installed. Run: pip install pyautogui")

_FIRST_NAMES = [
    "Alex", "Jordan", "Taylor", "Morgan", "Casey", "Riley", "Drew", "Quinn",
    "Avery", "Blake", "Cameron", "Dakota", "Emerson", "Finley", "Harper",
]
_LAST_NAMES = [
    "Smith", "Johnson", "Williams", "Brown", "Jones", "Garcia", "Miller",
    "Davis", "Wilson", "Moore", "Taylor", "Anderson", "Thomas", "Jackson",
]
_DOMAINS = ["gmail.com", "yahoo.com", "outlook.com", "proton.me", "mail.com"]


def _random_data(data_type: str) -> str:
    dt = data_type.lower().strip()

    if dt == "first_name":
        return random.choice(_FIRST_NAMES)

    if dt == "last_name":
        return random.choice(_LAST_NAMES)

    if dt == "name":
        return f"{random.choice(_FIRST_NAMES)} {random.choice(_LAST_NAMES)}"

    if dt == "email":
        first = random.choice(_FIRST_NAMES).lower()
        last  = random.choice(_LAST_NAMES).lower()
        num   = random.randint(10, 999)
        return f"{first}.{last}{num}@{random.choice(_DOMAINS)}"

    if dt == "username":
        return f"{random.choice(_FIRST_NAMES).lower()}{random.randint(100, 9999)}"

    if dt == "password":
        chars = string.ascii_letters + string.digits + "!@#$%"
        raw   = (
            random.choice(string.ascii_uppercase)
            + random.choice(string.digits)
            + random.choice("!@#$%")
            + "".join(random.choices(chars, k=9))
        )
        return "".join(random.sample(raw, len(raw)))

    if dt == "phone":
        return f"+1{random.randint(200,999)}{random.randint(1_000_000, 9_999_999)}"

    if dt == "birthday":
        y = random.randint(1980, 2000)
        m = random.randint(1, 12)
        d = random.randint(1, 28)
        return f"{m:02d}/{d:02d}/{y}"

    if dt == "address":
        num    = random.randint(100, 9999)
        street = random.choice(["Main St", "Oak Ave", "Park Blvd", "Elm St", "Cedar Ln"])
        return f"{num} {street}"

    if dt == "zip_code":
        return str(random.randint(10000, 99999))

    if dt == "city":
        return random.choice(["New York", "Los Angeles", "Chicago", "Houston", "Phoenix"])

    return f"random_{data_type}_{random.randint(1000, 9999)}"

def _user_profile() -> dict:
    """Read identity fields from long-term memory."""
    try:
        if _MEMORY_PATH.exists():
            data     = json.loads(_MEMORY_PATH.read_text(encoding="utf-8"))
            identity = data.get("identity", {})
            return {k: v.get("value", "") for k, v in identity.items()}
    except Exception:
        pass
    return {}

def _type(text: str, interval: float = 0.03) -> str:
    _require_pyautogui()
    time.sleep(0.3)
    if _PYPERCLIP and (not text.isascii() or "\n" in text or "\r" in text):
        pyperclip.copy(text)
        pyautogui.hotkey("ctrl", "v")
    elif not text.isascii():
        raise RuntimeError("Unicode typing requires Pyperclip. Install it with: pip install pyperclip")
    elif "\n" in text or "\r" in text:
        lines = text.splitlines()
        for index, line in enumerate(lines):
            if line:
                pyautogui.write(line, interval=interval)
            if index < len(lines) - 1:
                pyautogui.press("enter")
    else:
        pyautogui.write(text, interval=interval)
    return f"Typed: {text[:60]}{'…' if len(text) > 60 else ''}"


def _smart_type(text: str, clear_first: bool = True) -> str:
    _require_pyautogui()
    if clear_first:
        _clear_field()
        time.sleep(0.1)

    if _PYPERCLIP and (len(text) > 20 or not text.isascii() or "\n" in text or "\r" in text):
        pyperclip.copy(text)
        time.sleep(0.1)
        pyautogui.hotkey("ctrl", "v")
        return f"Smart-typed (clipboard): {text[:60]}{'…' if len(text) > 60 else ''}"

    return _type(text, interval=0.04).replace("Typed:", "Smart-typed:", 1)


def _click(x=None, y=None, button: str = "left", clicks: int = 1) -> str:
    _require_pyautogui()
    if (x is None) != (y is None):
        return "Click coordinates must include both x and y."
    if x is not None and y is not None:
        pyautogui.click(x, y, button=button, clicks=clicks)
        return f"{'Double-c' if clicks == 2 else 'C'}licked ({x}, {y}) [{button}]"
    pyautogui.click(button=button, clicks=clicks)
    return f"Clicked at current position [{button}]"


def _hotkey(*keys) -> str:
    _require_pyautogui()
    pyautogui.hotkey(*keys)
    return f"Hotkey: {'+'.join(keys)}"


def _press(key: str) -> str:
    _require_pyautogui()
    pyautogui.press(key)
    return f"Pressed: {key}"


def _scroll(direction: str = "down", amount: int = 3) -> str:
    _require_pyautogui()
    vertical   = direction in ("up", "down")
    clicks     = amount if direction in ("up", "right") else -amount
    pyautogui.scroll(clicks) if vertical else pyautogui.hscroll(clicks)
    return f"Scrolled {direction} ×{amount}"


def _move(x: int, y: int, duration: float = 0.3) -> str:
    _require_pyautogui()
    pyautogui.moveTo(x, y, duration=duration)
    return f"Mouse → ({x}, {y})"


def _drag(x1: int, y1: int, x2: int, y2: int, duration: float = 0.5) -> str:
    _require_pyautogui()
    pyautogui.moveTo(x1, y1, duration=0.2)
    pyautogui.dragTo(x2, y2, duration=duration, button="left")
    return f"Dragged ({x1},{y1}) → ({x2},{y2})"


def _draw_path(points: list[dict], duration: float = 1.0) -> str:
    _require_pyautogui()
    if not isinstance(points, list) or len(points) < 2:
        return "Draw requires at least two {x, y} points."

    screen_width, screen_height = pyautogui.size()
    coordinates = []
    for point in points:
        if not isinstance(point, dict) or "x" not in point or "y" not in point:
            return "Each draw point must contain integer x and y coordinates."
        x, y = int(point["x"]), int(point["y"])
        if not (0 <= x < screen_width and 0 <= y < screen_height):
            return f"Draw point ({x}, {y}) is outside the screen."
        coordinates.append((x, y))

    duration = max(0.0, min(float(duration), 10.0))
    per_segment = duration / max(1, len(coordinates) - 1)
    pyautogui.moveTo(*coordinates[0])
    for point in coordinates[1:]:
        pyautogui.dragTo(
            *point,
            duration=max(per_segment, 0.06),
            button="left",
        )
        time.sleep(0.02)
    return f"Drew a path with {len(coordinates)} points."


def _clipboard_get() -> str:
    if _PYPERCLIP:
        return pyperclip.paste()
    _hotkey("ctrl", "c")
    time.sleep(0.2)
    return "(copied — pyperclip unavailable for read)"


def _clipboard_paste(text: str) -> str:
    if _PYPERCLIP:
        pyperclip.copy(text)
        time.sleep(0.1)
        _require_pyautogui()
        pyautogui.hotkey("ctrl", "v")
        return f"Pasted: {text[:60]}{'…' if len(text) > 60 else ''}"
    return "pyperclip not available"


def _screenshot(save_path: str | None = None) -> str:
    _require_pyautogui()
    path = _safe_screenshot_path(save_path)
    img  = pyautogui.screenshot()
    img.save(str(path))
    if not path.is_file() or path.stat().st_size == 0:
        return f"Screenshot was not saved successfully: {path}"
    return f"Screenshot saved: {path}"


def _clear_field() -> str:
    _require_pyautogui()
    pyautogui.hotkey("ctrl", "a")
    time.sleep(0.1)
    pyautogui.press("delete")
    return "Field cleared"

def _focus_window(title: str) -> str:
    os_name = _get_os()

    if os_name == "windows":
        try:
            import win32gui
            matches = []

            def collect(hwnd, _):
                if win32gui.IsWindowVisible(hwnd):
                    window_title = win32gui.GetWindowText(hwnd)
                    if title.casefold() in window_title.casefold():
                        matches.append(hwnd)
                return True

            win32gui.EnumWindows(collect, None)
            if not matches:
                return f"Window not found: {title}"
            win32gui.SetForegroundWindow(matches[0])
            time.sleep(0.3)
            return f"Focused window: {win32gui.GetWindowText(matches[0])}"
        except Exception as e:
            return f"focus_window (Windows) failed: {e}"

    if os_name == "mac":
        script = (
            f'tell application "System Events" to '
            f'set frontmost of (first process whose name contains "{title}") to true'
        )
        try:
            subprocess.run(
                ["osascript", "-e", script],
                capture_output=True, timeout=5,
            )
            time.sleep(0.3)
            return f"Focused window: {title}"
        except Exception as e:
            return f"focus_window (macOS) failed: {e}"

    if os_name == "linux":
        try:
            result = subprocess.run(
                ["wmctrl", "-a", title],
                capture_output=True, timeout=5,
            )
            if result.returncode == 0:
                time.sleep(0.3)
                return f"Focused window: {title}"
        except FileNotFoundError:
            pass
        try:
            result = subprocess.run(
                ["xdotool", "search", "--name", title, "windowactivate"],
                capture_output=True, timeout=5,
            )
            time.sleep(0.3)
            return f"Focused window: {title}"
        except FileNotFoundError:
            return "focus_window (Linux) requires wmctrl or xdotool"
        except Exception as e:
            return f"focus_window (Linux) failed: {e}"

    return f"focus_window: unknown OS '{os_name}'"


def _active_window_title() -> str:
    if _get_os() == "windows":
        import win32gui
        hwnd = win32gui.GetForegroundWindow()
        title = win32gui.GetWindowText(hwnd).strip()
        if title:
            return title
    try:
        import pygetwindow
        window = pygetwindow.getActiveWindow()
        if window and window.title.strip():
            return window.title.strip()
    except Exception:
        pass
    return "Active window title unavailable."


def _maximize_window(title: str = "") -> str:
    _require_pyautogui()
    if _get_os() == "windows":
        import win32gui
        import win32con
        hwnd = win32gui.GetForegroundWindow()
        if title:
            matches = []

            def collect(candidate, _):
                if win32gui.IsWindowVisible(candidate):
                    current = win32gui.GetWindowText(candidate)
                    if title.casefold() in current.casefold():
                        matches.append(candidate)
                return True

            win32gui.EnumWindows(collect, None)
            if not matches:
                return f"Window not found: {title}"
            hwnd = matches[0]
        if not hwnd:
            return "No active window to maximize."
        win32gui.ShowWindow(hwnd, win32con.SW_MAXIMIZE)
        time.sleep(0.3)
        return f"Maximized window: {win32gui.GetWindowText(hwnd) or title}"

    try:
        import pygetwindow
        window = pygetwindow.getActiveWindow()
        if title:
            windows = pygetwindow.getWindowsWithTitle(title)
            window = windows[0] if windows else None
        if not window:
            return f"Window not found: {title}" if title else "No active window to maximize."
        window.maximize()
        return f"Maximized window: {window.title}"
    except Exception as e:
        return f"Could not maximize window: {e}"


def _observe_screen(question: str = "Describe the current desktop and active application.") -> str:
    import base64
    from or_client import client

    _require_pyautogui()
    width, height = pyautogui.size()
    image = pyautogui.screenshot()
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    image_b64 = base64.b64encode(buffer.getvalue()).decode("ascii")
    description = client.vision(
        f"Screen size: {width}x{height}. Active window: {_active_window_title()}. "
        f"Answer this question about the current desktop: {question}",
        image_b64=image_b64,
        mime="image/png",
    )
    return f"Active window: {_active_window_title()}\n{description}"


def _paint_windows():
    try:
        import pygetwindow
        import win32gui
        return [
            window for window in pygetwindow.getAllWindows()
            if window.title and "paint" in window.title.casefold()
            and getattr(window, "_hWnd", 0)
            and win32gui.IsWindow(window._hWnd)
            and win32gui.IsWindowVisible(window._hWnd)
        ]
    except (ImportError, OSError):
        return []


def _paint_window(title_hint: str | None = None):
    windows = _paint_windows()
    if title_hint:
        hint = Path(title_hint).stem.casefold()
        matching = [window for window in windows if hint in window.title.casefold()]
        return matching[0] if matching else None
    return windows[0] if windows else None


def _activate_paint_window(window) -> str | None:
    hwnd = getattr(window, "_hWnd", 0)
    if not hwnd:
        return "Paint window has no valid native HWND."

    try:
        import win32api
        import win32con
        import win32gui
        import win32process
    except ImportError as exc:
        return f"Windows foreground APIs are unavailable: {exc}"

    try:
        if not win32gui.IsWindow(hwnd) or not win32gui.IsWindowVisible(hwnd):
            return f"Paint HWND {hwnd} is invalid or not visible."
        title = win32gui.GetWindowText(hwnd).strip()
        if "paint" not in title.casefold():
            return f"HWND {hwnd} is not a Paint window (title: {title or 'empty'})."
        target_thread_id, process_id = win32process.GetWindowThreadProcessId(hwnd)
        if not process_id:
            return f"Paint HWND {hwnd} has no owning process."
        try:
            import psutil
        except ImportError:
            process_name = "unavailable"
        else:
            try:
                process_name = psutil.Process(process_id).name().casefold()
            except psutil.Error as exc:
                return f"Could not verify the Paint process for HWND {hwnd}: {exc}"
            normalized_name = re.sub(r"[^a-z0-9]", "", process_name)
            if normalized_name and not any(
                name in normalized_name
                for name in ("mspaint", "microsoftpaint")
            ):
                return (
                    f"Paint HWND {hwnd} belongs to unexpected process "
                    f"{process_name!r} (PID {process_id})."
                )

        if win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        win32gui.ShowWindow(hwnd, win32con.SW_MAXIMIZE)
        win32gui.BringWindowToTop(hwnd)

        foreground = win32gui.GetForegroundWindow()
        foreground_thread_id = (
            win32process.GetWindowThreadProcessId(foreground)[0]
            if foreground and win32gui.IsWindow(foreground)
            else 0
        )
        current_thread_id = win32api.GetCurrentThreadId()
        attached_threads = []
        try:
            for thread_id in {foreground_thread_id, target_thread_id}:
                if thread_id and thread_id != current_thread_id:
                    win32process.AttachThreadInput(
                        current_thread_id,
                        thread_id,
                        True,
                    )
                    attached_threads.append(thread_id)
            win32gui.SetForegroundWindow(hwnd)
            win32gui.BringWindowToTop(hwnd)
        except Exception as exc:
            focus_error = f"{type(exc).__name__}: {exc}"
        else:
            focus_error = ""
        finally:
            for thread_id in reversed(attached_threads):
                try:
                    win32process.AttachThreadInput(
                        current_thread_id,
                        thread_id,
                        False,
                    )
                except Exception:
                    pass

        def is_paint_foreground() -> bool:
            current = win32gui.GetForegroundWindow()
            if current == hwnd:
                return True
            if not current or not win32gui.IsWindow(current):
                return False
            try:
                return win32gui.GetAncestor(
                    current, win32con.GA_ROOT
                ) == hwnd
            except Exception:
                return False

        deadline = time.monotonic() + 2.5
        fallback_attempted = False
        while time.monotonic() < deadline:
            if is_paint_foreground():
                return None
            if not fallback_attempted:
                fallback_attempted = True
                try:
                    from pywinauto import Desktop
                    Desktop(backend="uia").window(handle=hwnd).set_focus()
                except Exception as exc:
                    focus_error = (
                        f"{focus_error}; pywinauto set_focus failed: {exc}"
                    ).strip("; ")
            time.sleep(0.1)

        active = win32gui.GetForegroundWindow()
        active_title = win32gui.GetWindowText(active).strip() if active else ""
        active_pid = 0
        if active and win32gui.IsWindow(active):
            active_pid = win32process.GetWindowThreadProcessId(active)[1]
        detail = f"SetForegroundWindow did not activate Paint HWND {hwnd}."
        detail += f" Paint PID: {process_id} ({process_name});"
        detail += f" foreground HWND: {active}, PID: {active_pid}, title: {active_title!r}."
        if focus_error:
            detail += f" Activation error: {focus_error}"
        return detail
    except Exception as exc:
        return (
            f"Paint foreground activation failed for HWND {hwnd}: "
            f"{type(exc).__name__}: {exc}"
        )


def _find_paint_canvas() -> tuple[int, int, int, int] | None:
    import cv2
    import numpy as np

    window = _paint_window()
    if not window:
        return None

    screenshot = np.asarray(pyautogui.screenshot())
    left = max(0, int(window.left))
    top = max(0, int(window.top))
    right = min(screenshot.shape[1], int(window.left + window.width))
    bottom = min(screenshot.shape[0], int(window.top + window.height))
    if right <= left or bottom <= top:
        return None

    roi = screenshot[top:bottom, left:right]
    hsv = cv2.cvtColor(roi, cv2.COLOR_RGB2HSV)
    mask = cv2.inRange(
        hsv,
        np.array([0, 0, 250], dtype=np.uint8),
        np.array([180, 20, 255], dtype=np.uint8),
    )
    count, _, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    min_area = int(roi.shape[0] * roi.shape[1] * 0.04)
    candidates = [
        stats[index]
        for index in range(1, count)
        if stats[index, cv2.CC_STAT_AREA] >= min_area
        and stats[index, cv2.CC_STAT_WIDTH] >= 100
        and stats[index, cv2.CC_STAT_HEIGHT] >= 100
    ]
    if not candidates:
        return None
    x, y, width, height, _ = max(
        candidates, key=lambda stat: stat[cv2.CC_STAT_AREA]
    )
    return left + int(x), top + int(y), int(width), int(height)


def _paint_canvas_is_blank(canvas: tuple[int, int, int, int]) -> bool:
    import numpy as np

    left, top, width, height = canvas
    screenshot = np.asarray(pyautogui.screenshot())
    region = screenshot[top + 2:top + height - 2, left + 2:left + width - 2]
    if region.size == 0:
        return False
    dark_pixels = np.all(region < 240, axis=2)
    return int(np.count_nonzero(dark_pixels)) < 50


def _select_paint_pencil() -> str | None:
    try:
        from pywinauto import Desktop
        paint = Desktop(backend="uia").window(title_re=".*Paint.*")
        pencil = paint.child_window(title="Pencil", control_type="Button")
        pencil.wait("exists enabled visible", timeout=3)
        pencil.click_input()
        return None
    except Exception as e:
        return f"Could not select Paint's Pencil tool: {e}"


_PAINT_COLORS = {
    "black", "blue", "brown", "gray", "green", "orange", "purple", "red", "white", "yellow",
}
DRAWING_PLAN_MODEL = "gemini-3.8-flash"
DRAWING_PLAN_TIMEOUT_MS = 45_000
DRAWING_PLAN_MAX_ATTEMPTS = 3
DRAWING_PLAN_RETRY_BASE_SECONDS = 1.0
DRAWING_PLAN_RETRY_MAX_SECONDS = 4.0
OPENROUTER_DRAWING_TIMEOUT_SECONDS = 20
OPENROUTER_DRAWING_MAX_ATTEMPTS = 2
_PAINT_DRAWING_LOCK = threading.Lock()
_DRAWING_SESSION_LOCK = threading.Lock()
_DRAWING_SESSION = None


def is_drawing_modification(text: str, has_session: bool = False) -> bool:
    if not isinstance(text, str) or not text.strip():
        return False
    if re.search(
        r"\b(?:create|make)\s+(?:me\s+)?(?:a|an)\s+"
        r"(?:drawing|picture|sketch|illustration)\b",
        text,
        re.IGNORECASE,
    ):
        return False
    has_incremental_qualifier = re.search(
        r"\b(?:more|additional|extra|further)\b",
        text,
        re.IGNORECASE,
    )
    if re.search(r"\b(?:draw|sketch|illustrate)\b", text, re.IGNORECASE):
        if has_incremental_qualifier:
            return True
        if not has_session:
            return False
        if re.search(
            r"\b(?:under|underneath|beside|next to|around|behind|above|below|"
            r"on|onto|inside|outside|near|between)\b",
            text,
            re.IGNORECASE,
        ):
            return True
        if not re.search(r"\b(?:a|an|the|another|new|different)\b", text, re.IGNORECASE):
            return True
        return False
    return bool(re.search(
        r"\b(?:add|include|insert|put|place|change|recolor|recolour|color|colour|"
        r"make|enlarge|shrink|resize|reposition|move|remove|delete|erase|undo|clear|"
        r"extend|adjust|modify)\b",
        text,
        re.IGNORECASE,
    ))


def has_active_drawing_session() -> bool:
    with _DRAWING_SESSION_LOCK:
        return _DRAWING_SESSION is not None


def _drawing_subject(description: str) -> str:
    subject = re.sub(
        r"^\s*(?:(?:can|could) you\s+)?(?:please\s+)?"
        r"(?:draw|sketch|illustrate)\s+(?:me\s+)?",
        "",
        description,
        flags=re.IGNORECASE,
    )
    subject = re.sub(r"\s+for me[?.!]*$", "", subject, flags=re.IGNORECASE)
    subject = re.sub(r"\s+(?:in|on)\s+paint[.!]*$", "", subject, flags=re.IGNORECASE)
    subject = re.sub(r"^(?:a|an|the)\s+", "", subject, flags=re.IGNORECASE)
    return subject.strip(" .!?") or description.strip()


def _get_drawing_session() -> dict | None:
    with _DRAWING_SESSION_LOCK:
        return copy.deepcopy(_DRAWING_SESSION)


def _store_drawing_session(session: dict | None) -> None:
    global _DRAWING_SESSION
    with _DRAWING_SESSION_LOCK:
        _DRAWING_SESSION = copy.deepcopy(session)


class DrawingPlannerError(RuntimeError):
    def __init__(self, stage: str, message: str):
        super().__init__(message)
        self.stage = stage


def _planner_http_status(error: Exception) -> int | None:
    response = getattr(error, "response", None)
    status = getattr(response, "status_code", None)
    if status is None:
        status = getattr(error, "status_code", None)
    if isinstance(status, int):
        return status
    match = re.search(r"\b(429|5\d\d)\b", str(error))
    return int(match.group(1)) if match else None


def _is_retryable_planner_error(error: Exception) -> bool:
    status = _planner_http_status(error)
    return status == 429 or (status is not None and 500 <= status <= 599)


def _parse_drawing_plan_response(response, model: str) -> dict:
    candidates = getattr(response, "candidates", None) or []
    finish_reasons = [
        getattr(candidate, "finish_reason", None)
        for candidate in candidates
    ]
    print(
        f"[PaintDrawing] {model} response received; "
        f"candidates={len(candidates)}, finish_reasons={finish_reasons!r}."
    )
    try:
        response_text = response.text
    except Exception as e:
        raise DrawingPlannerError(
            "response processing",
            f"{model} response text could not be read "
            f"(finish_reasons={finish_reasons!r}): {type(e).__name__}: {e}"
        ) from e
    if not response_text:
        raise DrawingPlannerError(
            "response processing",
            f"{model} returned no JSON text "
            f"(finish_reasons={finish_reasons!r}, response={str(response)[:500]!r})."
        )
    print(
        f"[PaintDrawing] Structured response text received ({len(response_text)} chars); "
        "JSON parsing started."
    )
    try:
        plan = json.loads(response_text)
    except json.JSONDecodeError as e:
        snippet = response_text[max(0, e.pos - 80):e.pos + 80]
        raise DrawingPlannerError(
            "JSON parsing",
            f"{model} returned invalid JSON at line {e.lineno}, "
            f"column {e.colno}: {e.msg}; around {snippet!r}"
        ) from e
    print(f"[PaintDrawing] {model} response JSON parsed successfully.")
    return plan


def _generate_openrouter_drawing_plan(prompt: str) -> dict:
    from or_client import FREE_ROUTER, client

    print(
        f"[PaintDrawing] Trying OpenRouter model {FREE_ROUTER} "
        f"(timeout={OPENROUTER_DRAWING_TIMEOUT_SECONDS}s, "
        f"attempts={OPENROUTER_DRAWING_MAX_ATTEMPTS})."
    )
    plan = client.chat_json(
        prompt,
        system=(
            "Return only a JSON object with an operations array. Each operation must have "
            "type, points and color fields. Types: line, polyline, polygon, rectangle, "
            "ellipse, curve. Coordinates are normalized from 0 to 1. Use supported Paint "
            "colors only. Do not include markdown or explanations."
        ),
        model=FREE_ROUTER,
        max_tokens=4096,
        timeout=OPENROUTER_DRAWING_TIMEOUT_SECONDS,
        max_retries=OPENROUTER_DRAWING_MAX_ATTEMPTS,
    )
    if not isinstance(plan, dict) or not isinstance(plan.get("operations"), list):
        raise ValueError("OpenRouter returned a plan without an operations array.")
    return plan


_PAINT_COLOR_SWATCHES = {
    "black": ("black",),
    "blue": ("indigo", "blue-grey"),
    "brown": ("brown",),
    "gray": ("grey", "light grey"),
    "green": ("green", "lime"),
    "orange": ("orange",),
    "purple": ("purple", "lavender"),
    "red": ("red", "dark red"),
    "white": ("white",),
    "yellow": ("yellow", "light yellow", "gold"),
}


def _prepare_paint_canvas() -> tuple[tuple[int, int, int, int] | None, str | None]:
    if _get_os() != "windows":
        return None, "Paint drawing is supported on Windows only."
    _require_pyautogui()

    window = _paint_window()
    if not window:
        from actions.open_app import open_app

        launch_result = open_app({"app_name": "Paint"})
        if "window verified" not in launch_result.casefold() and "already running" not in launch_result.casefold():
            return None, f"Could not launch Paint: {launch_result}"
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            window = _paint_window()
            if window:
                break
            time.sleep(0.25)
    if not window:
        return None, "Paint launched, but its window could not be located."

    focus_error = _activate_paint_window(window)
    if focus_error:
        return None, f"Could not bring Paint to the foreground: {focus_error}"

    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        canvas = _find_paint_canvas()
        if canvas:
            return canvas, None
        time.sleep(0.35)
    return None, "Could not identify Paint's visible drawing canvas after waiting for it to load."


def _select_paint_color(color: str) -> str | None:
    try:
        from pywinauto import Desktop

        paint = Desktop(backend="uia").window(title_re=".*Paint.*")
        swatches = _PAINT_COLOR_SWATCHES.get(color)
        if not swatches:
            return f"Paint color is not supported: {color}."
        palette = [
            item
            for item in paint.descendants()
            if item.element_info.control_type == "ListItem"
        ]
        for swatch in swatches:
            item = next(
                (
                    candidate for candidate in palette
                    if re.sub(
                        r"\s+",
                        " ",
                        (candidate.window_text() or candidate.element_info.name or "").casefold().strip(),
                    ) == swatch
                ),
                None,
            )
            if item is None:
                continue
            item.click_input()
            deadline = time.monotonic() + 1.5
            while time.monotonic() < deadline:
                for indicator in paint.descendants(control_type="RadioButton"):
                    label = (indicator.window_text() or indicator.element_info.name or "").strip()
                    match = re.match(r"colou?r 1:\s*(.+)", label, flags=re.IGNORECASE)
                    if match and match.group(1).casefold() == swatch:
                        return None
                time.sleep(0.05)
            return f"Paint did not confirm the requested {color} foreground color."
        return f"Paint's {color} color swatch could not be located."
    except Exception as e:
        return f"Could not select Paint's {color} color: {e}"


def _validate_drawing_plan(plan: object) -> list[dict]:
    if not isinstance(plan, dict) or not isinstance(plan.get("operations"), list):
        raise ValueError("The drawing plan must contain an operations array.")
    operations = plan["operations"]
    if not 1 <= len(operations) <= 40:
        raise ValueError("The drawing plan must contain between 1 and 40 operations.")

    valid_counts = {
        "line": (2, 2),
        "polyline": (2, 80),
        "polygon": (3, 80),
        "rectangle": (2, 2),
        "ellipse": (2, 2),
        "curve": (4, 4),
    }
    validated = []
    point_count = 0
    for index, operation in enumerate(operations):
        if not isinstance(operation, dict):
            raise ValueError(f"Drawing operation {index + 1} must be an object.")
        kind = operation.get("type")
        if not isinstance(kind, str) or kind not in valid_counts:
            raise ValueError(f"Drawing operation {index + 1} has unsupported type {kind!r}.")
        points = operation.get("points")
        minimum, maximum = valid_counts[kind]
        if not isinstance(points, list) or not minimum <= len(points) <= maximum:
            raise ValueError(f"Drawing operation {index + 1} has an invalid points array.")

        normalized_points = []
        for point in points:
            if not isinstance(point, (list, tuple)) or len(point) != 2:
                raise ValueError(f"Drawing operation {index + 1} points must be [x, y] pairs.")
            if any(isinstance(value, bool) for value in point):
                raise ValueError(f"Drawing operation {index + 1} coordinates must be numbers.")
            x, y = float(point[0]), float(point[1])
            if not math.isfinite(x) or not math.isfinite(y) or not (0 <= x <= 1 and 0 <= y <= 1):
                raise ValueError(f"Drawing operation {index + 1} has coordinates outside the canvas.")
            normalized_points.append((x, y))
        point_count += len(normalized_points)
        if point_count > 500:
            raise ValueError("The drawing plan contains too many points.")

        color = operation.get("color", "black")
        if not isinstance(color, str) or color.casefold() not in _PAINT_COLORS:
            raise ValueError(f"Drawing operation {index + 1} has an unsupported Paint color.")
        validated.append({
            "type": kind,
            "points": normalized_points,
            "color": color.casefold(),
        })
    return validated


def _generate_drawing_plan(description: str, drawing_session: dict | None = None) -> dict:
    config = _load_config()
    api_key = config.get("gemini_api_key")
    openrouter_api_key = config.get("openrouter_api_key")
    from google import genai
    from google.genai import types

    point_schema = types.Schema(
        type=types.Type.ARRAY,
        min_items=2,
        max_items=2,
        items=types.Schema(
            type=types.Type.NUMBER,
            minimum=0,
            maximum=1,
        ),
    )
    operation_schema = types.Schema(
        type=types.Type.OBJECT,
        required=["type", "points", "color"],
        properties={
            "type": types.Schema(
                type=types.Type.STRING,
                enum=["line", "polyline", "polygon", "rectangle", "ellipse", "curve"],
            ),
            "points": types.Schema(
                type=types.Type.ARRAY,
                min_items=2,
                max_items=80,
                items=point_schema,
            ),
            "color": types.Schema(
                type=types.Type.STRING,
                enum=sorted(_PAINT_COLORS),
            ),
        },
    )
    plan_schema = types.Schema(
        type=types.Type.OBJECT,
        required=["operations"],
        properties={
            "operations": types.Schema(
                type=types.Type.ARRAY,
                min_items=1,
                max_items=40,
                items=operation_schema,
            ),
        },
    )

    if drawing_session:
        context = {
            "application": drawing_session["application"],
            "drawing_subject": drawing_session["subject"],
            "canvas_dimensions": drawing_session["canvas_dimensions"],
            "previously_completed_operations": drawing_session["operations"][-80:],
            "previous_modifications": drawing_session.get("modifications", [])[-12:],
        }
        prompt = f"""Modify the existing Paint drawing according to this latest request:
{description}

This is an incremental edit, not a new drawing. Existing operations in the session context have
already been drawn on the canvas. Return ONLY the new strokes required for this modification;
do not redraw the complete object or repeat unchanged parts. For a requested color change, alter only the affected component, use recorded geometry, and erase
that component's previous stroke with white before drawing its replacement. For size changes or
removals, erase only the affected old strokes before drawing any replacement.

Existing drawing session context:
{json.dumps(context, ensure_ascii=False)}

Coordinates are normalized floats from 0 to 1 relative to the existing canvas. Keep new geometry
within 0.03 and 0.97 unless the requested edit requires an edge-aligned detail. Use lines,
polylines, polygons, rectangles, ellipses, or cubic Bézier curves. Use only supported colors.
Return no text, fills, explanations, or markdown."""
    else:
        prompt = f"""Create a polished, recognizable Paint line-art drawing for this request:
{description}

Coordinates are normalized floats from 0 to 1 relative to the canvas. Keep all geometry within
0.03 and 0.97, centered with balanced margins. Use 8 to 24 meaningful operations that together
show the main silhouette and recognizable details. Use rectangles and ellipses as two opposite
corners, curves as four cubic Bézier points (start, control, control, end), and polygons as three
or more vertices. Use only supported colors, prefer clear contrasting outlines, and do not include
text, fills, explanations, or markdown."""
    gemini_error = "not configured"
    if api_key:
        print(
            f"[PaintDrawing] Initializing Gemini provider for {DRAWING_PLAN_MODEL} "
            f"(up to {DRAWING_PLAN_MAX_ATTEMPTS} attempts)."
        )
        try:
            client = genai.Client(
                api_key=api_key,
                http_options=types.HttpOptions(
                    timeout=DRAWING_PLAN_TIMEOUT_MS,
                    retry_options=types.HttpRetryOptions(attempts=1),
                ),
            )
        except Exception as e:
            gemini_error = f"client initialization: {type(e).__name__}: {e}"
            print(f"[PaintDrawing] Gemini initialization failed: {gemini_error}")
        else:
            response = None
            for attempt in range(1, DRAWING_PLAN_MAX_ATTEMPTS + 1):
                print(
                    f"[PaintDrawing] Requesting Gemini {DRAWING_PLAN_MODEL} "
                    f"(attempt {attempt}/{DRAWING_PLAN_MAX_ATTEMPTS}, "
                    f"timeout={DRAWING_PLAN_TIMEOUT_MS}ms)."
                )
                try:
                    response = client.models.generate_content(
                        model=DRAWING_PLAN_MODEL,
                        contents=prompt,
                        config=types.GenerateContentConfig(
                            response_mime_type="application/json",
                            response_schema=plan_schema,
                            max_output_tokens=4096,
                        ),
                    )
                    break
                except Exception as e:
                    status_code = _planner_http_status(e)
                    api_response = getattr(e, "response", None)
                    response_text = getattr(api_response, "text", None)
                    response_detail = (
                        f" HTTP {status_code}." if status_code is not None else ""
                    )
                    if response_text:
                        response_detail += f" API response: {response_text[:500]}"
                    gemini_error = (
                        f"{type(e).__name__}: {e}{response_detail}"
                    )
                    retryable = _is_retryable_planner_error(e)
                    print(
                        f"[PaintDrawing] Gemini {DRAWING_PLAN_MODEL} attempt "
                        f"{attempt}/{DRAWING_PLAN_MAX_ATTEMPTS} failed: {gemini_error}"
                    )
                    if not retryable or attempt == DRAWING_PLAN_MAX_ATTEMPTS:
                        break
                    delay = min(
                        DRAWING_PLAN_RETRY_BASE_SECONDS * (2 ** (attempt - 1)),
                        DRAWING_PLAN_RETRY_MAX_SECONDS,
                    )
                    print(
                        f"[PaintDrawing] Temporary Gemini HTTP {status_code}; "
                        f"retrying in {delay:g}s."
                    )
                    time.sleep(delay)

            if response is not None:
                try:
                    plan = _parse_drawing_plan_response(response, DRAWING_PLAN_MODEL)
                    if not isinstance(plan, dict):
                        raise ValueError("Gemini returned a JSON value that is not an object.")
                    plan["_planner_provider"] = f"Gemini {DRAWING_PLAN_MODEL}"
                    return plan
                except Exception as e:
                    gemini_error = f"{type(e).__name__}: {e}"
                    print(f"[PaintDrawing] Gemini response processing failed: {gemini_error}")
    else:
        print("[PaintDrawing] Gemini skipped: no Gemini API key is configured.")

    openrouter_error = "not configured"
    if openrouter_api_key:
        try:
            plan = _generate_openrouter_drawing_plan(prompt)
            plan["_planner_provider"] = "OpenRouter openrouter/free"
            print("[PaintDrawing] OpenRouter drawing plan received.")
            return plan
        except Exception as e:
            openrouter_error = f"{type(e).__name__}: {e}"
            print(f"[PaintDrawing] OpenRouter drawing plan failed: {openrouter_error}")
            traceback.print_exc()
    else:
        print("[PaintDrawing] OpenRouter skipped: no OpenRouter API key is configured.")

    raise DrawingPlannerError(
        "AI drawing providers",
        f"Gemini {DRAWING_PLAN_MODEL} failed ({gemini_error}); "
        f"OpenRouter openrouter/free failed ({openrouter_error}).",
    )


_FALLBACK_COMPONENTS = {
    "headlight": ("headlight", "headlights"),
    "window": ("window", "windows"),
    "wheel": ("wheel", "wheels"),
    "road": ("road", "street"),
    "tree": ("tree", "trees", "oak", "pine"),
    "cloud": ("cloud", "clouds"),
    "door": ("door", "doors"),
    "detail": ("detail", "details", "accent", "accents"),
    "body": ("body",),
    "car": ("car", "automobile", "vehicle"),
    "house": ("house", "home", "cottage"),
    "building": ("building", "buildings", "tower", "skyscraper"),
    "robot": ("robot", "android"),
    "spaceship": ("spaceship", "spacecraft", "rocket"),
    "landscape": ("landscape", "mountain", "mountains"),
    "face": ("face", "portrait", "person", "human"),
}
_FALLBACK_MAIN_COMPONENTS = {
    "car", "house", "building", "robot", "spaceship", "landscape", "tree", "road", "face",
}


def _fallback_direct_component(text: str) -> str:
    lowered = text.casefold()
    target_match = re.search(
        r"\b(?:add|include|insert|put|place|remove|delete|erase|move|reposition|"
        r"resize|enlarge|shrink|change|recolor|recolour|make)\s+"
        r"(?:(?:a few|some|more|the|a|an|this|that|added)\s+)?(.+?)"
        r"(?:\s+(?:to|onto|on|under|underneath|beside|next to|around|behind|"
        r"above|below|near|between|left|right|up|down|bigger|larger|smaller|"
        r"color|colour)\b|[.!?]|$)",
        lowered,
    )
    target = target_match.group(1) if target_match else lowered
    for key, aliases in _FALLBACK_COMPONENTS.items():
        if any(re.search(rf"\b{re.escape(alias)}\b", target) for alias in aliases):
            return key
    return ""


def _fallback_component_key(text: str, drawing_session: dict) -> str:
    lowered = text.casefold()
    direct_component = _fallback_direct_component(lowered)
    if direct_component:
        return direct_component
    target = lowered
    for key, aliases in _FALLBACK_COMPONENTS.items():
        if any(re.search(rf"\b{re.escape(alias)}\b", target) for alias in aliases):
            return key
    subject = str(drawing_session.get("subject", "")).casefold()
    for key, aliases in _FALLBACK_COMPONENTS.items():
        if any(re.search(rf"\b{re.escape(alias)}\b", subject) for alias in aliases):
            return key
    return ""


def _fallback_modification_kind(request: str) -> str:
    lowered = request.casefold()
    if re.search(
        r"\b(?:change|recolor|recolour)\b|"
        r"\bmake\b.*\b(?:color|colour|black|blue|brown|gray|green|orange|purple|red|white|yellow)\b",
        lowered,
    ):
        return "color"
    if re.search(r"\b(?:remove|delete|erase)\b", lowered):
        return "remove"
    if re.search(
        r"\b(?:move|reposition|resize|enlarge|shrink)\b|"
        r"\bmake\b.*\b(?:bigger|larger|smaller)\b",
        lowered,
    ):
        return "transform"
    if re.search(r"\b(?:add|include|insert|put|place)\b", lowered):
        return "add"
    return "other"


def _fallback_component_operations(
    drawing_session: dict,
    component: str,
    purpose: str,
) -> list[dict]:
    all_operations = drawing_session.get("operations", [])
    modifications = drawing_session.get("modifications", [])
    modification_operation_count = sum(
        max(0, int(modification.get("operation_count", 0)))
        for modification in modifications
    )
    base_count = max(0, len(all_operations) - modification_operation_count)
    subject = str(drawing_session.get("subject", "")).casefold()
    aliases = _FALLBACK_COMPONENTS.get(component, (component,))

    offset = base_count
    matching_records = []
    for modification in modifications:
        count = max(0, int(modification.get("operation_count", 0)))
        request = str(modification.get("request", ""))
        request_component = _fallback_direct_component(request)
        if request_component == component:
            matching_records.append({
                "index": offset,
                "kind": _fallback_modification_kind(request),
                "operations": all_operations[offset:offset + count],
            })
        offset += count

    subject_matches = component in _FALLBACK_MAIN_COMPONENTS and any(
        re.search(rf"\b{re.escape(alias)}\b", subject)
        for alias in aliases
    )
    if component not in _FALLBACK_MAIN_COMPONENTS:
        if matching_records:
            return [
                copy.deepcopy(item)
                for item in matching_records[-1]["operations"]
                if item.get("color") != "white"
            ]
        return []

    baselines = [
        record for record in matching_records
        if record["kind"] in {"add", "transform"}
    ]
    baseline = baselines[-1] if baselines else None
    color_records = [
        record for record in matching_records
        if record["kind"] == "color"
        and (baseline is None or record["index"] > baseline["index"])
    ]

    if purpose == "color":
        if color_records:
            selected = color_records[-1]["operations"]
        elif baseline:
            selected = baseline["operations"]
        elif subject_matches:
            selected = all_operations[:base_count]
        else:
            selected = []
        return [
            copy.deepcopy(item)
            for item in selected
            if item.get("color") != "white"
        ]

    if baseline:
        selected = [
            copy.deepcopy(item)
            for item in baseline["operations"]
            if item.get("color") != "white"
        ]
    elif subject_matches:
        selected = [
            copy.deepcopy(item)
            for item in all_operations[:base_count]
            if item.get("color") != "white"
        ]
    else:
        selected = []
    for record in color_records:
        selected.extend(
            copy.deepcopy(item)
            for item in record["operations"]
            if item.get("color") != "white"
        )
    return selected


def _fallback_feature_operations(component: str) -> list[dict]:
    def operation(kind: str, points: list[list[float]], color: str = "black") -> dict:
        return {"type": kind, "points": points, "color": color}

    if component == "window":
        return [
            operation("rectangle", [[0.38, 0.43], [0.48, 0.54]], "blue"),
            operation("rectangle", [[0.52, 0.43], [0.62, 0.54]], "blue"),
            operation("line", [[0.43, 0.43], [0.43, 0.54]]),
            operation("line", [[0.57, 0.43], [0.57, 0.54]]),
        ]
    if component == "headlight":
        return [
            operation("ellipse", [[0.16, 0.57], [0.22, 0.63]], "yellow"),
            operation("ellipse", [[0.78, 0.57], [0.84, 0.63]], "yellow"),
        ]
    if component == "road":
        return [
            operation("polygon", [[0.08, 0.79], [0.92, 0.79], [0.83, 0.96], [0.17, 0.96]], "gray"),
            operation("line", [[0.47, 0.81], [0.45, 0.86]], "yellow"),
            operation("line", [[0.53, 0.89], [0.51, 0.94]], "yellow"),
        ]
    if component == "tree":
        operations = []
        for center_x in (0.18, 0.82):
            operations.extend([
                operation(
                    "rectangle",
                    [[center_x - 0.025, 0.60], [center_x + 0.025, 0.81]],
                    "brown",
                ),
                operation(
                    "ellipse",
                    [[center_x - 0.11, 0.42], [center_x + 0.11, 0.65]],
                    "green",
                ),
            ])
        return operations
    if component == "cloud":
        return [
            operation("ellipse", [[0.18, 0.16], [0.36, 0.26]], "blue"),
            operation("ellipse", [[0.27, 0.12], [0.45, 0.25]], "blue"),
            operation("ellipse", [[0.36, 0.16], [0.52, 0.26]], "blue"),
        ]
    if component == "wheel":
        return [
            operation("ellipse", [[0.22, 0.60], [0.38, 0.76]], "black"),
            operation("ellipse", [[0.62, 0.60], [0.78, 0.76]], "black"),
        ]
    if component == "sun":
        return [operation("ellipse", [[0.77, 0.12], [0.91, 0.26]], "yellow")]
    if component == "door":
        return [operation("rectangle", [[0.45, 0.58], [0.55, 0.78]], "brown")]
    if component == "detail":
        return [
            operation("line", [[0.42, 0.50], [0.58, 0.50]], "blue"),
            operation("line", [[0.46, 0.54], [0.54, 0.54]], "red"),
            operation("ellipse", [[0.48, 0.43], [0.52, 0.47]], "yellow"),
        ]
    return []


def _fallback_transform_operations(
    operations: list[dict],
    scale: float = 1.0,
    dx: float = 0.0,
    dy: float = 0.0,
) -> list[dict]:
    points = [
        point
        for operation in operations
        for point in operation.get("points", [])
    ]
    if not points:
        return []
    xs = [float(point[0]) for point in points]
    ys = [float(point[1]) for point in points]
    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    center_x = (min_x + max_x) / 2
    center_y = (min_y + max_y) / 2
    if scale > 1:
        limits = [scale]
        if max_x > center_x:
            limits.append((0.97 - center_x) / (max_x - center_x))
        if min_x < center_x:
            limits.append((center_x - 0.03) / (center_x - min_x))
        if max_y > center_y:
            limits.append((0.97 - center_y) / (max_y - center_y))
        if min_y < center_y:
            limits.append((center_y - 0.03) / (center_y - min_y))
        scale = max(0.1, min(limits))

    scaled_xs = [center_x + (value - center_x) * scale for value in xs]
    scaled_ys = [center_y + (value - center_y) * scale for value in ys]
    min_dx = 0.03 - min(scaled_xs)
    max_dx = 0.97 - max(scaled_xs)
    min_dy = 0.03 - min(scaled_ys)
    max_dy = 0.97 - max(scaled_ys)
    dx = min(max(dx, min_dx), max_dx)
    dy = min(max(dy, min_dy), max_dy)
    transformed = []
    for operation in operations:
        changed = copy.deepcopy(operation)
        changed["points"] = [
            [
                center_x + (float(x) - center_x) * scale + dx,
                center_y + (float(y) - center_y) * scale + dy,
            ]
            for x, y in operation["points"]
        ]
        transformed.append(changed)
    return transformed


def _fallback_modification_plan(
    description: str,
    drawing_session: dict,
) -> tuple[str, dict] | None:
    lowered = description.casefold()
    component = _fallback_component_key(lowered, drawing_session)
    color_match = re.search(
        r"\b(?:to|into)\s+(black|blue|brown|gray|green|orange|purple|red|white|yellow)\b",
        lowered,
    )
    if not color_match:
        color_match = re.search(
            r"\b(?:make|recolor|recolour)\s+(?:the\s+)?(?:.+?)\s+"
            r"(black|blue|brown|gray|green|orange|purple|red|white|yellow)\b",
            lowered,
        )
    if color_match and re.search(r"\b(?:change|recolor|recolour|make)\b", lowered):
        operations = _fallback_component_operations(
            drawing_session,
            component,
            purpose="color",
        )
        if not operations and component not in _FALLBACK_MAIN_COMPONENTS:
            operations = _fallback_feature_operations(component)
        operations = [item for item in operations if item.get("color") != "white"]
        if operations:
            recolored = []
            for item in operations[:8]:
                erase = copy.deepcopy(item)
                erase["color"] = "white"
                repaint = copy.deepcopy(item)
                repaint["color"] = color_match.group(1)
                recolored.extend((erase, repaint))
            return "color adjustment", {"operations": recolored}

    if re.search(r"\b(?:remove|delete|erase)\b", lowered):
        operations = _fallback_component_operations(
            drawing_session,
            component,
            purpose="remove",
        )
        if not operations:
            operations = _fallback_feature_operations(component)
        operations = [item for item in operations if item.get("color") != "white"]
        if operations:
            return "object removal", {
                "operations": [
                    {**copy.deepcopy(item), "color": "white"}
                    for item in operations[:40]
                ]
            }
        return None

    moving = re.search(r"\b(?:move|reposition)\b", lowered)
    resizing = re.search(
        r"\b(?:resize|enlarge|shrink|make)\b.*\b(?:bigger|larger|smaller|"
        r"enlarge|shrink)\b|\b(?:enlarge|shrink)\b",
        lowered,
    )
    if moving or resizing:
        operations = _fallback_component_operations(
            drawing_session,
            component,
            purpose="transform",
        )
        if not operations and component not in _FALLBACK_MAIN_COMPONENTS:
            operations = _fallback_feature_operations(component)
        operations = [item for item in operations if item.get("color") != "white"]
        if not operations or len(operations) > 20:
            return None
        dx = -0.08 if re.search(r"\b(?:left|leftward)\b", lowered) else (
            0.08 if re.search(r"\b(?:right|rightward)\b", lowered) else 0.0
        )
        dy = -0.08 if re.search(r"\b(?:up|upward|higher)\b", lowered) else (
            0.08 if re.search(r"\b(?:down|downward|lower)\b", lowered) else 0.0
        )
        scale = 1.0
        if resizing:
            if re.search(r"\b(?:smaller|shrink)\b", lowered):
                scale = 0.85
            elif re.search(r"\b(?:bigger|larger|enlarge)\b", lowered):
                scale = 1.15
            else:
                return None
        if moving and dx == 0.0 and dy == 0.0 and not resizing:
            return None
        transformed = _fallback_transform_operations(operations, scale, dx, dy)
        return "object transform", {
            "operations": [
                *[
                    {**copy.deepcopy(item), "color": "white"}
                    for item in operations
                ],
                *transformed,
            ]
        }

    addition_match = re.search(
        r"\b(?:add|include|insert|put|place)\s+"
        r"(?:(?:a few|some|more|the|a|an)\s+)?(.+?)"
        r"(?:\s+(?:to|onto|on|under|underneath|beside|next to|around|"
        r"behind|above|below|near|between)\b|[.!?]|$)",
        lowered,
    )
    addition_target = addition_match.group(1) if addition_match else ""
    operations = []
    for key, aliases in (
        ("window", _FALLBACK_COMPONENTS["window"]),
        ("headlight", _FALLBACK_COMPONENTS["headlight"]),
        ("road", _FALLBACK_COMPONENTS["road"]),
        ("tree", _FALLBACK_COMPONENTS["tree"]),
        ("cloud", _FALLBACK_COMPONENTS["cloud"]),
        ("wheel", _FALLBACK_COMPONENTS["wheel"]),
        ("detail", _FALLBACK_COMPONENTS["detail"]),
        ("sun", ("sun",)),
        ("door", _FALLBACK_COMPONENTS["door"]),
    ):
        if any(
            re.search(rf"\b{re.escape(alias)}\b", addition_target)
            for alias in aliases
        ):
            operations.extend(_fallback_feature_operations(key))

    if not operations and addition_target:
        component = _fallback_direct_component(f"add {addition_target}")
        if component in {
            "car", "house", "building", "robot", "spaceship", "landscape", "face",
        }:
            local_object = _fallback_drawing_plan(f"Draw a {component}.")
            if local_object:
                _, plan = local_object
                source_operations = plan["operations"]
                points = [
                    point
                    for item in source_operations
                    for point in item["points"]
                ]
                center_x = (min(point[0] for point in points) + max(point[0] for point in points)) / 2
                center_y = (min(point[1] for point in points) + max(point[1] for point in points)) / 2
                target_x = 0.25 if re.search(r"\bleft\b", lowered) else 0.75
                target_y = 0.26 if re.search(r"\b(?:above|up|top)\b", lowered) else 0.72
                operations = _fallback_transform_operations(
                    source_operations,
                    scale=0.32,
                    dx=target_x - center_x,
                    dy=target_y - center_y,
                )

    if not operations:
        return None
    return "geometric modification", {"operations": operations}


def _fallback_drawing_plan(
    description: str,
    drawing_session: dict | None = None,
) -> tuple[str, dict] | None:
    subject = description.casefold()

    def operation(kind: str, points: list[list[float]], color: str = "black") -> dict:
        return {"type": kind, "points": points, "color": color}

    if drawing_session and is_drawing_modification(description, has_session=True):
        return _fallback_modification_plan(description, drawing_session)

    if re.search(r"\b(?:house|home|cottage)\b", subject):
        name = "house"
        operations = [
            operation("rectangle", [[0.30, 0.43], [0.70, 0.78]]),
            operation("polyline", [[0.23, 0.45], [0.50, 0.20], [0.77, 0.45]], "brown"),
            operation("rectangle", [[0.45, 0.59], [0.55, 0.78]], "brown"),
            operation("rectangle", [[0.34, 0.50], [0.43, 0.60]], "blue"),
            operation("rectangle", [[0.57, 0.50], [0.66, 0.60]], "blue"),
            operation("line", [[0.385, 0.50], [0.385, 0.60]], "black"),
            operation("line", [[0.34, 0.55], [0.43, 0.55]], "black"),
            operation("line", [[0.615, 0.50], [0.615, 0.60]], "black"),
            operation("line", [[0.57, 0.55], [0.66, 0.55]], "black"),
            operation("line", [[0.17, 0.79], [0.83, 0.79]], "green"),
        ]
    elif re.search(r"\b(?:car|automobile)\b", subject):
        name = "car"
        operations = [
            operation(
                "polyline",
                [[0.15, 0.64], [0.20, 0.52], [0.38, 0.48], [0.48, 0.34],
                 [0.67, 0.34], [0.78, 0.51], [0.86, 0.55], [0.88, 0.65],
                 [0.15, 0.65], [0.15, 0.64]],
                "red",
            ),
            operation("polyline", [[0.39, 0.47], [0.49, 0.37], [0.54, 0.37], [0.54, 0.48]], "blue"),
            operation("polyline", [[0.57, 0.37], [0.66, 0.37], [0.75, 0.50], [0.57, 0.50]], "blue"),
            operation("ellipse", [[0.25, 0.57], [0.43, 0.75]]),
            operation("ellipse", [[0.63, 0.57], [0.81, 0.75]]),
            operation("ellipse", [[0.30, 0.62], [0.38, 0.70]], "gray"),
            operation("ellipse", [[0.68, 0.62], [0.76, 0.70]], "gray"),
            operation("ellipse", [[0.17, 0.56], [0.22, 0.60]], "yellow"),
            operation("ellipse", [[0.81, 0.56], [0.86, 0.60]], "yellow"),
            operation("line", [[0.20, 0.67], [0.85, 0.67]], "black"),
        ]
    elif re.search(r"\b(?:robot|android)\b", subject):
        name = "robot"
        operations = [
            operation("line", [[0.50, 0.14], [0.50, 0.22]], "blue"),
            operation("ellipse", [[0.47, 0.10], [0.53, 0.16]], "red"),
            operation("rectangle", [[0.35, 0.22], [0.65, 0.43]], "blue"),
            operation("ellipse", [[0.40, 0.29], [0.47, 0.36]], "green"),
            operation("ellipse", [[0.53, 0.29], [0.60, 0.36]], "green"),
            operation("line", [[0.43, 0.39], [0.57, 0.39]], "red"),
            operation("line", [[0.35, 0.29], [0.27, 0.25]], "black"),
            operation("line", [[0.65, 0.29], [0.73, 0.25]], "black"),
            operation("rectangle", [[0.32, 0.46], [0.68, 0.70]], "blue"),
            operation("ellipse", [[0.44, 0.52], [0.56, 0.64]], "yellow"),
            operation("polyline", [[0.32, 0.49], [0.22, 0.56], [0.22, 0.67], [0.17, 0.67]], "black"),
            operation("polyline", [[0.68, 0.49], [0.78, 0.56], [0.78, 0.67], [0.83, 0.67]], "black"),
            operation("line", [[0.42, 0.70], [0.40, 0.83]], "black"),
            operation("line", [[0.58, 0.70], [0.60, 0.83]], "black"),
            operation("line", [[0.34, 0.84], [0.45, 0.84]], "red"),
            operation("line", [[0.55, 0.84], [0.66, 0.84]], "red"),
        ]
    elif re.search(r"\b(?:building|tower|skyscraper)\b", subject):
        name = "building"
        operations = [
            operation("rectangle", [[0.31, 0.18], [0.69, 0.86]], "gray"),
            operation("polyline", [[0.27, 0.18], [0.50, 0.08], [0.73, 0.18]], "brown"),
            operation("rectangle", [[0.45, 0.68], [0.55, 0.86]], "brown"),
            operation("line", [[0.20, 0.87], [0.80, 0.87]], "green"),
        ]
        for row in (0.28, 0.42, 0.56):
            for center_x in (0.40, 0.60):
                operations.append(
                    operation(
                        "rectangle",
                        [[center_x - 0.045, row], [center_x + 0.045, row + 0.08]],
                        "blue",
                    )
                )
    elif re.search(r"\broad\b", subject):
        name = "road"
        operations = _fallback_feature_operations("road")
    elif re.search(r"\b(?:spaceship|spacecraft|rocket)\b", subject):
        name = "spaceship"
        operations = [
            operation("polygon", [[0.50, 0.12], [0.63, 0.52], [0.57, 0.68], [0.43, 0.68], [0.37, 0.52]], "gray"),
            operation("polygon", [[0.42, 0.52], [0.18, 0.72], [0.44, 0.68]], "red"),
            operation("polygon", [[0.58, 0.52], [0.82, 0.72], [0.56, 0.68]], "red"),
            operation("ellipse", [[0.45, 0.30], [0.55, 0.40]], "blue"),
            operation("ellipse", [[0.46, 0.46], [0.54, 0.54]], "blue"),
            operation("polyline", [[0.44, 0.68], [0.42, 0.78], [0.50, 0.72], [0.58, 0.78], [0.56, 0.68]], "orange"),
            operation("polyline", [[0.47, 0.72], [0.48, 0.84]], "yellow"),
            operation("polyline", [[0.53, 0.72], [0.52, 0.84]], "yellow"),
        ]
    elif re.search(r"\b(?:mountain|landscape|mountains)\b", subject):
        name = "landscape"
        operations = [
            operation("ellipse", [[0.74, 0.10], [0.88, 0.24]], "yellow"),
            operation("polygon", [[0.08, 0.72], [0.34, 0.31], [0.57, 0.72]], "blue"),
            operation("polygon", [[0.39, 0.72], [0.67, 0.24], [0.94, 0.72]], "purple"),
            operation("polyline", [[0.08, 0.73], [0.92, 0.73]], "green"),
            operation("polyline", [[0.08, 0.84], [0.92, 0.84]], "blue"),
            operation("polyline", [[0.08, 0.92], [0.92, 0.92]], "blue"),
            operation("line", [[0.23, 0.72], [0.23, 0.91]], "brown"),
            operation("ellipse", [[0.16, 0.60], [0.30, 0.74]], "green"),
            operation("line", [[0.80, 0.72], [0.80, 0.90]], "brown"),
            operation("ellipse", [[0.73, 0.60], [0.87, 0.74]], "green"),
        ]
    elif re.search(r"\b(?:tree|oak|pine)\b", subject):
        name = "tree"
        operations = [
            operation("rectangle", [[0.45, 0.49], [0.55, 0.88]], "brown"),
            operation("ellipse", [[0.25, 0.28], [0.75, 0.65]], "green"),
            operation("ellipse", [[0.32, 0.15], [0.68, 0.50]], "green"),
            operation("line", [[0.50, 0.61], [0.34, 0.45]], "brown"),
            operation("line", [[0.50, 0.59], [0.66, 0.42]], "brown"),
            operation("line", [[0.25, 0.88], [0.75, 0.88]], "green"),
        ]
    elif re.search(r"\b(?:face|portrait|person|human)\b", subject):
        name = "face"
        operations = [
            operation("ellipse", [[0.32, 0.15], [0.68, 0.62]], "brown"),
            operation("ellipse", [[0.40, 0.32], [0.46, 0.39]], "blue"),
            operation("ellipse", [[0.54, 0.32], [0.60, 0.39]], "blue"),
            operation("polyline", [[0.49, 0.38], [0.47, 0.47], [0.52, 0.47]], "brown"),
            operation("curve", [[0.42, 0.52], [0.46, 0.57], [0.54, 0.57], [0.58, 0.52]], "red"),
            operation("line", [[0.43, 0.62], [0.43, 0.70]], "brown"),
            operation("line", [[0.57, 0.62], [0.57, 0.70]], "brown"),
        ]
    elif re.search(r"\b(?:flower|rose|tulip)\b", subject):
        name = "flower"
        operations = [
            operation("line", [[0.50, 0.43], [0.50, 0.87]], "green"),
            operation("ellipse", [[0.39, 0.17], [0.50, 0.34]], "red"),
            operation("ellipse", [[0.50, 0.17], [0.61, 0.34]], "red"),
            operation("ellipse", [[0.43, 0.10], [0.57, 0.27]], "red"),
            operation("ellipse", [[0.45, 0.24], [0.55, 0.39]], "yellow"),
            operation("polyline", [[0.50, 0.62], [0.34, 0.54], [0.40, 0.68], [0.50, 0.70]], "green"),
            operation("polyline", [[0.50, 0.74], [0.67, 0.64], [0.61, 0.78], [0.50, 0.80]], "green"),
        ]
    elif re.search(r"\b(?:circle|ball|planet|sun)\b", subject):
        name = "circle"
        operations = [
            operation("ellipse", [[0.30, 0.24], [0.70, 0.64]], "blue"),
            operation("ellipse", [[0.38, 0.32], [0.62, 0.56]], "yellow"),
        ]
    elif re.search(r"\b(?:triangle|star|square|rectangle|polygon|shape)\b", subject):
        name = "geometric shape"
        if re.search(r"\bstar\b", subject):
            points = [[0.50, 0.12], [0.59, 0.39], [0.88, 0.39], [0.65, 0.56],
                      [0.73, 0.85], [0.50, 0.67], [0.27, 0.85], [0.35, 0.56],
                      [0.12, 0.39], [0.41, 0.39]]
            operations = [operation("polygon", points, "yellow")]
        elif re.search(r"\btriangle\b", subject):
            operations = [
                operation("polygon", [[0.50, 0.18], [0.82, 0.78], [0.18, 0.78]], "blue")
            ]
        else:
            operations = [
                operation("rectangle", [[0.28, 0.25], [0.72, 0.72]], "blue"),
                operation("line", [[0.28, 0.25], [0.72, 0.72]], "red"),
            ]
    else:
        return None

    return name, {"operations": operations}


def _operation_to_stroke(
    operation: dict,
    canvas: tuple[int, int, int, int],
) -> list[tuple[int, int]]:
    left, top, width, height = canvas

    def point(normalized: tuple[float, float]) -> tuple[int, int]:
        x, y = normalized
        return (
            left + round(x * (width - 1)),
            top + round(y * (height - 1)),
        )

    kind = operation["type"]
    points = operation["points"]
    if kind == "rectangle":
        (x1, y1), (x2, y2) = points
        x1, x2 = sorted((x1, x2))
        y1, y2 = sorted((y1, y2))
        points = [(x1, y1), (x2, y1), (x2, y2), (x1, y2), (x1, y1)]
    elif kind == "ellipse":
        (x1, y1), (x2, y2) = points
        x1, x2 = sorted((x1, x2))
        y1, y2 = sorted((y1, y2))
        center_x, center_y = (x1 + x2) / 2, (y1 + y2) / 2
        radius_x, radius_y = (x2 - x1) / 2, (y2 - y1) / 2
        points = [
            (
                center_x + radius_x * math.cos(index * math.tau / 20),
                center_y + radius_y * math.sin(index * math.tau / 20),
            )
            for index in range(21)
        ]
    elif kind == "curve":
        p0, p1, p2, p3 = points
        points = []
        for index in range(21):
            t = index / 20
            inverse = 1 - t
            points.append(tuple(
                inverse ** 3 * p0[axis]
                + 3 * inverse ** 2 * t * p1[axis]
                + 3 * inverse * t ** 2 * p2[axis]
                + t ** 3 * p3[axis]
                for axis in (0, 1)
            ))
    elif kind == "polygon" and points[0] != points[-1]:
        points = [*points, points[0]]

    return [point(tuple(coordinate)) for coordinate in points]


def _capture_paint_canvas(canvas: tuple[int, int, int, int]):
    import numpy as np

    left, top, width, height = canvas
    image = np.asarray(pyautogui.screenshot())
    return image[top:top + height, left:left + width].copy()


def _drawing_status(player, message: str) -> None:
    print(f"[PaintDrawing] {message}")
    if player:
        player.write_log(f"Drawing: {message}")


def _execute_drawing_operations(
    operations: list[dict],
    canvas: tuple[int, int, int, int],
    player=None,
) -> tuple[str | None, int]:
    selected_color = None
    completed = 0
    for index, operation in enumerate(operations, start=1):
        color = operation["color"]
        if color != selected_color:
            color_error = _select_paint_color(color)
            if color_error:
                error = f"operation {index}: {color_error}"
                _drawing_status(player, f"Execution failed: {error}")
                return error, completed
            selected_color = color

        stroke = _operation_to_stroke(operation, canvas)
        result = _draw_path(
            [{"x": x, "y": y} for x, y in stroke],
            duration=max(0.15, min(0.45, len(stroke) * 0.015)),
        )
        if not result.startswith("Drew a path"):
            error = f"operation {index}: {result}"
            _drawing_status(player, f"Execution failed: {error}")
            return error, completed
        completed += 1
    return None, completed


def _canvas_ink_pixel_count(image) -> int:
    import numpy as np

    return int(np.any(image < 245, axis=2).sum())


def _canvas_changed_pixel_count(before, after) -> int:
    return int(
        (abs(after.astype("int16") - before.astype("int16")).max(axis=2) > 30).sum()
    )


def _apply_canvas_command(description: str, player, session, canvas, before) -> str | None:
    lowered = description.casefold()
    if re.search(r"\bundo\b", lowered):
        modifications = session.get("modifications", [])
        undo_count = (
            modifications[-1]["operation_count"]
            if modifications
            else len(session.get("operations", []))
        )
        if undo_count < 1:
            return "Drawing modification failed: there are no recorded operations to undo."
        _drawing_status(player, f"Undo requested; reverting {undo_count} drawing operation(s).")
        for _ in range(undo_count):
            pyautogui.hotkey("ctrl", "z")
        time.sleep(0.4)
        after = _capture_paint_canvas(canvas)
        changed_pixels = _canvas_changed_pixel_count(before, after)
        if changed_pixels < 100:
            return "Drawing undo failed: the Paint canvas did not visibly change."

        session["operations"] = session.get("operations", [])[:-undo_count]
        if modifications:
            modifications.pop()
        session["latest_request"] = description
        if _canvas_ink_pixel_count(after) < 100:
            _store_drawing_session(None)
        else:
            _store_drawing_session(session)
        return (
            f"Drew and verified the requested undo in Paint "
            f"({undo_count} operation(s) reverted; {changed_pixels} changed pixels)."
        )

    if re.search(
        r"\b(?:clear|wipe|erase)\s+(?:(?:the|all|entire)\s+)?"
        r"(?:canvas|drawing|picture|everything|all)\b|"
        r"^\s*(?:clear|wipe|erase)(?:\s+it)?[.!?]*\s*$",
        lowered,
    ):
        _drawing_status(player, "Clear requested; clearing the existing Paint canvas.")
        pyautogui.hotkey("ctrl", "a")
        pyautogui.press("delete")
        pyautogui.press("esc")
        time.sleep(0.4)
        after = _capture_paint_canvas(canvas)
        if _canvas_ink_pixel_count(after) >= 100:
            return "Drawing clear failed: Paint's canvas still contains visible marks."
        _store_drawing_session(None)
        changed_pixels = _canvas_changed_pixel_count(before, after)
        return (
            f"Drew and verified the canvas clear in Paint "
            f"({changed_pixels} changed pixels)."
        )
    return None


def _modify_paint_drawing(
    description: str,
    player,
    session: dict,
    save_path: str | None = None,
) -> str:
    _drawing_status(
        player,
        f"Modification request received for existing {session['subject']}: {description}",
    )
    if session.get("application") != "Paint":
        return "Drawing modification failed: the active drawing session is not in Paint."

    try:
        canvas, error = _prepare_paint_canvas()
    except Exception as e:
        _drawing_status(player, f"Modification setup failed: {type(e).__name__}: {e}")
        traceback.print_exc()
        return f"Drawing modification setup failed ({type(e).__name__}): {e}"
    if error:
        _drawing_status(player, f"Modification setup failed: {error}")
        return f"Drawing modification setup failed: {error}"

    left, top, width, height = canvas
    expected_size = session["canvas_dimensions"]
    if (width, height) != (expected_size["width"], expected_size["height"]):
        error = (
            f"Paint canvas size changed from "
            f"{expected_size['width']}x{expected_size['height']} to {width}x{height}."
        )
        _drawing_status(player, f"Modification rejected: {error}")
        return f"Drawing modification rejected: {error}"

    try:
        before = _capture_paint_canvas(canvas)
        if _canvas_ink_pixel_count(before) < 100:
            error = "The Paint canvas no longer contains the drawing from this session."
            _drawing_status(player, f"Modification rejected: {error}")
            return f"Drawing modification rejected: {error}"

        command_result = _apply_canvas_command(description, player, session, canvas, before)
        if command_result:
            return command_result

        fallback_name = None
        fallback = _fallback_drawing_plan(description, drawing_session=session)
        if fallback:
            fallback_name, raw_plan = fallback
            _drawing_status(
                player,
                f"Using local {fallback_name} modification engine; no AI request needed.",
            )
            try:
                operations = _validate_drawing_plan(raw_plan)
            except Exception as error:
                _drawing_status(
                    player, f"Local modification plan validation failed: {error}",
                )
                return (
                    f"Drawing modification failed: local plan was invalid "
                    f"({type(error).__name__}: {error})."
                )
        else:
            stage = "AI modification-planning request"
            _drawing_status(
                player,
                f"No deterministic modification template matched; requesting one "
                f"plan from Gemini {DRAWING_PLAN_MODEL}, then OpenRouter if configured.",
            )
            try:
                raw_plan = _generate_drawing_plan(description, drawing_session=session)
                planner_provider = raw_plan.get(
                    "_planner_provider",
                    f"Gemini {DRAWING_PLAN_MODEL}",
                )
                stage = f"{planner_provider} modification-plan validation"
                operations = _validate_drawing_plan(raw_plan)
            except Exception as e:
                stage = getattr(e, "stage", stage)
                _drawing_status(
                    player,
                    f"{stage} failed: {type(e).__name__}: {e}; trying local geometric fallback.",
                )
                print(
                    f"[PaintDrawing] {stage} failed for modification {description!r}: "
                    f"{type(e).__name__}: {e}"
                )
                traceback.print_exc()
                fallback = _fallback_drawing_plan(description, drawing_session=session)
                if fallback is None:
                    error = f"{type(e).__name__}: {e}"
                    _drawing_status(
                        player,
                        f"No local geometric fallback supports this modification; "
                        f"existing drawing left unchanged ({error}).",
                    )
                    return (
                        f"Drawing modification failed during {stage} ({error}); "
                        "no local fallback is available."
                    )
                fallback_name, raw_plan = fallback
                _drawing_status(
                    player,
                    f"Using local {fallback_name} fallback after AI planner failure.",
                )
                try:
                    operations = _validate_drawing_plan(raw_plan)
                except Exception as fallback_error:
                    _drawing_status(
                        player,
                        f"Local modification fallback validation failed: "
                        f"{type(fallback_error).__name__}: {fallback_error}",
                    )
                    traceback.print_exc()
                    return (
                        f"Drawing modification failed ({type(e).__name__}: {e}); local "
                        f"fallback was invalid ({type(fallback_error).__name__}: {fallback_error})."
                    )

        tool_error = _select_paint_pencil()
        if tool_error:
            _drawing_status(player, f"Modification could not start: {tool_error}")
            return f"Drawing modification failed: {tool_error}"
        execution_error, completed_operations = _execute_drawing_operations(
            operations,
            canvas,
            player,
        )
        if completed_operations:
            session["operations"].extend(
                copy.deepcopy(operations[:completed_operations])
            )
            session.setdefault("modifications", []).append({
                "request": description,
                "operation_count": completed_operations,
                "verified": False,
            })
            session["latest_request"] = description
            _store_drawing_session(session)
        if execution_error:
            return f"Drawing modification failed: {execution_error}"

        _drawing_status(player, "Modification actions executed; verifying the Paint canvas.")
        time.sleep(0.4)
        after = _capture_paint_canvas(canvas)
        changed_pixels = _canvas_changed_pixel_count(before, after)
        if changed_pixels < 100:
            error = f"canvas changed by only {changed_pixels} pixels; modification was not verified."
            _drawing_status(player, f"Modification verification failed: {error}")
            return f"Drawing modification verification failed: {error}"

        saved_path = _save_verified_canvas(after, save_path)
        if saved_path and saved_path.startswith("PNG save failed"):
            _drawing_status(player, saved_path)
            return f"Drawing modification is visible in Paint, but {saved_path}."
        session["modifications"][-1]["verified"] = True
        _store_drawing_session(session)
        result = (
            f"Drew and verified modification '{description}' on the existing "
            f"{session['subject']} in Paint "
            f"({len(operations)} new operations; {changed_pixels} changed pixels"
            + (f"; local {fallback_name} fallback" if fallback_name else "")
            + (f"; PNG saved to {saved_path}" if saved_path else "")
            + ")."
        )
        _drawing_status(player, f"Verified modification: {description} ({changed_pixels} changed pixels).")
        return result
    except Exception as e:
        _drawing_status(player, f"Modification execution failed: {type(e).__name__}: {e}")
        traceback.print_exc()
        return f"Drawing modification execution failed ({type(e).__name__}): {e}"


def _diagram_type_for_request(description: str) -> str | None:
    lowered = description.casefold()
    if not re.search(
        r"\b(?:diagram|flowchart|uml|sequence diagram|mind\s*map|"
        r"network diagram|architecture diagram)\b",
        lowered,
    ):
        return None
    if re.search(r"\b(?:sequence|sequence diagram)\b", lowered):
        return "sequence"
    if re.search(r"\b(?:mind\s*map|mindmap)\b", lowered):
        return "mindmap"
    if re.search(r"\b(?:network diagram|network topology)\b", lowered):
        return "network"
    if re.search(r"\b(?:architecture diagram|software architecture)\b", lowered):
        return "architecture"
    if re.search(r"\b(?:uml|class diagram)\b", lowered):
        return "class"
    return "flowchart"


def _diagram_label(description: str) -> str:
    subject = re.sub(
        r"^\s*(?:(?:please|can you|could you)\s+)?"
        r"(?:create|make|draw|build|generate)\s+",
        "",
        description,
        flags=re.IGNORECASE,
    )
    subject = re.sub(
        r"^(?:a|an|the)\s+",
        "",
        subject,
        flags=re.IGNORECASE,
    )
    subject = re.sub(
        r"\b(?:flowchart|uml|sequence diagram|mind\s*map|network diagram|"
        r"architecture diagram|diagram)\b",
        "",
        subject,
        flags=re.IGNORECASE,
    )
    subject = re.sub(r"\b(?:in|on)\s+paint\b", "", subject, flags=re.IGNORECASE)
    subject = re.sub(r"[\[\]{}()<>\"`|]", " ", subject)
    subject = re.sub(r"\s+", " ", subject).strip(" .,:;!?-")
    return subject[:100] or "A simple process"


def _diagram_source(description: str, diagram_type: str) -> tuple[str, str]:
    label = _diagram_label(description)
    if diagram_type == "sequence":
        source = (
            "sequenceDiagram\n"
            "    actor User\n"
            "    participant System\n"
            f"    User->>System: Request {label}\n"
            "    System-->>User: Return result"
        )
    elif diagram_type == "mindmap":
        source = (
            "mindmap\n"
            f"  root(({label}))\n"
            "    Inputs\n"
            "    Process\n"
            "    Outputs"
        )
    elif diagram_type == "network":
        source = (
            "graph LR\n"
            "    Client[Client device] --> Router[Network router]\n"
            "    Router --> Firewall[Firewall]\n"
            "    Firewall --> Service[Requested service]"
        )
    elif diagram_type == "architecture":
        source = (
            "flowchart LR\n"
            "    User([User]) --> Client[Client application]\n"
            "    Client --> Service[Application service]\n"
            "    Service --> Data[(Data store)]\n"
            f"    Service --> Result[{label}]"
        )
    elif diagram_type == "class":
        source = (
            "classDiagram\n"
            "    class User {\n"
            "        +request()\n"
            "    }\n"
            f"    class {re.sub(r'[^A-Za-z0-9_]', '', label.title()) or 'System'} {{\n"
            "        +process()\n"
            "    }\n"
            "    User --> System"
        )
    else:
        source = (
            "flowchart TD\n"
            "    Start([Start]) --> Request[Receive request]\n"
            "    Request --> Validate{Input valid?}\n"
            "    Validate -->|Yes| Process["
            + label
            + "]\n"
            "    Validate -->|No| Retry[Request clarification]\n"
            "    Process --> Done([Complete])\n"
            "    Retry --> Done"
        )
    return "mermaid", source


def _drawing_output_path(
    description: str,
    requested: str | None = None,
    default_directory: Path | None = None,
) -> Path:
    if requested:
        path = Path(requested).expanduser()
        if path.suffix.casefold() != ".png":
            path = path.with_suffix(".png")
    else:
        safe_name = re.sub(r"[^A-Za-z0-9_-]+", "_", description).strip("_")
        safe_name = (safe_name[:48] or "drawing").casefold()
        filename = f"jarvis_{safe_name}_{time.strftime('%Y%m%d_%H%M%S')}.png"
        path = (default_directory or get_desktop_path() / "JARVIS_Drawings") / filename
    path = path.resolve()
    if path.exists():
        raise FileExistsError(f"Refusing to overwrite existing drawing: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _unique_sibling_path(path: Path) -> Path:
    if not path.exists():
        return path
    for index in range(1, 1000):
        candidate = path.with_name(f"{path.stem}_{index}{path.suffix}")
        if not candidate.exists():
            return candidate
    raise FileExistsError(f"Could not find an unused filename beside {path}.")


def _save_canvas_png(image, path: str | Path) -> Path:
    from PIL import Image

    target = _drawing_output_path("drawing", str(path))
    Image.fromarray(image).save(target, format="PNG")
    with Image.open(target) as saved:
        saved.verify()
    return target


def _fit_image_to_paint_canvas(
    source: Path,
    target: Path,
    canvas_size: tuple[int, int],
) -> None:
    from PIL import Image

    with Image.open(source) as image:
        image.load()
        fitted = image.convert("RGBA")
    fitted.thumbnail(canvas_size, Image.Resampling.LANCZOS)
    fitted.convert("RGB").save(target, format="PNG")


def _capture_paint_window(window):
    import numpy as np

    screenshot = np.asarray(pyautogui.screenshot())
    left = max(0, int(window.left))
    top = max(0, int(window.top))
    right = min(screenshot.shape[1], int(window.left + window.width))
    bottom = min(screenshot.shape[0], int(window.top + window.height))
    if right <= left or bottom <= top:
        return None
    return screenshot[top:bottom, left:right].copy(), (left, top)


def _match_paint_image(source: Path, screenshot):
    import cv2
    import numpy as np
    from PIL import Image

    if screenshot is None or screenshot.size == 0:
        return 0.0, None

    with Image.open(source) as image:
        image.load()
        source_rgb = np.asarray(image.convert("RGB"))

    height, width = screenshot.shape[:2]
    reduction = min(1.0, 480 / max(width, height))
    search_width = max(1, round(width * reduction))
    search_height = max(1, round(height * reduction))
    search_rgb = cv2.resize(
        screenshot,
        (search_width, search_height),
        interpolation=cv2.INTER_AREA,
    )
    source_width = max(1, round(source_rgb.shape[1] * reduction))
    source_height = max(1, round(source_rgb.shape[0] * reduction))
    source_small = cv2.resize(
        source_rgb,
        (source_width, source_height),
        interpolation=cv2.INTER_AREA,
    )
    search_gray = cv2.cvtColor(search_rgb, cv2.COLOR_RGB2GRAY)
    source_gray = cv2.cvtColor(source_small, cv2.COLOR_RGB2GRAY)

    best_score = -1.0
    best_bounds = None
    for scale in (0.55, 0.7, 0.85, 1.0, 1.15, 1.3):
        template_width = round(source_width * scale)
        template_height = round(source_height * scale)
        if (
            template_width < 32
            or template_height < 32
            or template_width > search_width
            or template_height > search_height
        ):
            continue
        template = cv2.resize(
            source_gray,
            (template_width, template_height),
            interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_CUBIC,
        )
        matches = cv2.matchTemplate(
            search_gray,
            template,
            cv2.TM_CCOEFF_NORMED,
        )
        _, score, _, location = cv2.minMaxLoc(matches)
        if score > best_score:
            best_score = float(score)
            left = round(location[0] / reduction)
            top = round(location[1] / reduction)
            matched_width = round(template_width / reduction)
            matched_height = round(template_height / reduction)
            best_bounds = (
                left,
                top,
                matched_width,
                matched_height,
            )
    return max(0.0, best_score), best_bounds


def _open_image_in_paint(image_path: Path, description: str, player=None) -> str:
    _drawing_status(player, f"Paint import started for {image_path.name}.")
    canvas, error = _prepare_paint_canvas()
    if error:
        return f"Image was saved to {image_path}, but Paint could not be prepared: {error}"
    if not _paint_canvas_is_blank(canvas):
        return (
            f"Image was saved to {image_path}, but Paint's canvas already contains artwork. "
            "No existing content was replaced; open a blank Paint canvas and retry."
        )

    _, _, width, height = canvas
    fitted_path = _unique_sibling_path(
        image_path.with_name(f"{image_path.stem}_paint.png")
    )
    screenshot_path = _unique_sibling_path(
        image_path.with_name(f"{image_path.stem}_paint_canvas.png")
    )
    try:
        _fit_image_to_paint_canvas(
            image_path,
            fitted_path,
            (width, height),
        )
    except Exception as exc:
        return (
            f"Image was saved to {image_path}, but Paint's import image could not be "
            f"prepared ({type(exc).__name__}: {exc})."
        )

    try:
        pyautogui.hotkey("ctrl", "o")
        time.sleep(0.7)
        opened_with_uia = False
        try:
            from pywinauto import Desktop
            dialog = Desktop(backend="uia").window(title_re="Open")
            dialog.wait("visible enabled", timeout=5)
            filename = dialog.child_window(
                auto_id="1148",
                control_type="Edit",
            )
            filename.set_edit_text(str(fitted_path))
            dialog.child_window(
                title="Open",
                control_type="Button",
            ).click_input()
            opened_with_uia = True
        except Exception as uia_error:
            print(f"[PaintDrawing] File dialog UIA route unavailable: {uia_error}")

        if not opened_with_uia:
            if _PYPERCLIP:
                pyperclip.copy(str(fitted_path))
                pyautogui.hotkey("ctrl", "v")
            else:
                pyautogui.write(str(fitted_path), interval=0.01)
            pyautogui.press("enter")
    except Exception as exc:
        return (
            f"Paint import failed while opening {fitted_path.name} "
            f"({type(exc).__name__}: {exc})."
        )

    deadline = time.monotonic() + 15
    best_score = 0.0
    best_title = ""
    verified = None
    last_focus_error = None
    while time.monotonic() < deadline:
        windows = _paint_windows()
        windows.sort(
            key=lambda window: image_path.stem.casefold()
            not in window.title.casefold()
        )
        for window in windows:
            title = str(getattr(window, "title", "")).strip()
            focus_error = _activate_paint_window(window)
            if focus_error:
                last_focus_error = focus_error
                continue
            capture = _capture_paint_window(window)
            if capture is None:
                continue
            screenshot, window_origin = capture
            score, bounds = _match_paint_image(fitted_path, screenshot)
            if score > best_score:
                best_score = score
                best_title = title
            if score >= 0.72 and bounds:
                window_left, window_top = window_origin
                image_left, image_top, image_width, image_height = bounds
                verified = (
                    screenshot[
                        image_top:image_top + image_height,
                        image_left:image_left + image_width,
                    ].copy(),
                    (window_left, window_top, image_left, image_top),
                    (image_width, image_height),
                    title,
                    score,
                )
                break
        if verified:
            break
        time.sleep(0.25)

    if not verified:
        titled_window = _paint_window(image_path.name)
        if titled_window:
            return (
                f"Paint opened {image_path.name}, but visual verification could not "
                f"match the image content (best match score {best_score:.2f}). "
                "The import may have succeeded; verification is inconclusive, so "
                "success is not reported."
            )
        detail = (
            f"Best image match score: {best_score:.2f}. "
            f"Last Paint window inspected: {best_title or 'none'}."
        )
        if last_focus_error:
            detail += f" Paint focus issue: {last_focus_error}"
        return (
            f"Paint did not visually display {image_path.name}; import could not be "
            f"verified. {detail}"
        )

    from PIL import Image
    matched_image, _, matched_size, matched_title, score = verified
    try:
        Image.fromarray(matched_image).save(screenshot_path, format="PNG")
    except Exception as exc:
        return (
            f"Paint visibly displays {image_path.name} (visual match {score:.2f}), "
            f"but its verification screenshot could not be saved "
            f"({type(exc).__name__}: {exc})."
        )
    _store_drawing_session(None)
    _drawing_status(
        player,
        f"Final verification completed: image content matched in Paint "
        f"(score {score:.2f}, {matched_size[0]}x{matched_size[1]}).",
    )
    return (
        f"Imported and visually verified {description} in Paint "
        f"(image match {score:.2f}, window {matched_title or 'Paint'}). "
        f"Image saved to {image_path}; fitted PNG: {fitted_path}; "
        f"Paint image screenshot: {screenshot_path} "
        f"({matched_size[0]}x{matched_size[1]} visible image)."
    )


def _render_diagram_in_paint(
    description: str,
    diagram_type: str,
    save_path: str | None = None,
    player=None,
) -> str:
    from actions.drawing_providers import render_kroki_diagram

    provider_type, source = _diagram_source(description, diagram_type)
    try:
        image_data = render_kroki_diagram(source, diagram_type=provider_type)
        output_path = _drawing_output_path(description, save_path)
        from PIL import Image
        image = Image.open(io.BytesIO(image_data))
        image.load()
        image.convert("RGB").save(output_path, format="PNG")
    except Exception as exc:
        _drawing_status(player, f"Kroki diagram rendering failed: {exc}")
        return f"Diagram rendering failed through Kroki: {type(exc).__name__}: {exc}"
    _drawing_status(player, f"Kroki rendered the diagram to {output_path}.")
    return _open_image_in_paint(output_path, description, player)


def _generate_and_import_artwork(
    description: str,
    settings: dict,
    save_path: str | None = None,
    player=None,
) -> str:
    from actions.drawing_providers import generate_image

    prompt = (
        "Create original artwork, not based on an existing character, franchise, "
        "logo, or copyrighted design. Subject: "
        + description.strip()
    )
    selected_provider = str(settings.get("provider", "cloudflare")).strip()
    provider_label = (
        "Cloudflare Workers AI"
        if selected_provider.casefold() == "cloudflare"
        else selected_provider
    )
    _drawing_status(player, f"Provider selected: {provider_label}.")
    image_data, provider = generate_image(prompt, settings)
    _drawing_status(player, f"Image received from {provider}; validating image data.")
    output_path = _drawing_output_path(
        description,
        save_path,
        default_directory=_BASE / "generated_drawings",
    )
    from PIL import Image
    image = Image.open(io.BytesIO(image_data))
    image.load()
    generated = image.convert("RGBA")
    output_width = int(settings.get("width", 1024))
    output_height = int(settings.get("height", 1024))
    generated.thumbnail(
        (output_width, output_height),
        Image.Resampling.LANCZOS,
    )
    output_canvas = Image.new("RGB", (output_width, output_height), "white")
    offset = (
        (output_width - generated.width) // 2,
        (output_height - generated.height) // 2,
    )
    output_canvas.paste(generated, offset, generated)
    output_canvas.save(output_path, format="PNG")
    with Image.open(output_path) as saved:
        saved.verify()
    _drawing_status(player, f"{provider} artwork saved to {output_path}.")
    return _open_image_in_paint(output_path, description, player)


def _save_verified_canvas(after, save_path: str | None) -> str | None:
    if not save_path:
        return None
    try:
        return str(_save_canvas_png(after, save_path))
    except Exception as exc:
        return f"PNG save failed ({type(exc).__name__}: {exc})"


def _is_restricted_armored_character_request(description: str) -> bool:
    lowered = description.casefold()
    if re.search(r"\b(?:iron\s*man|tony\s+stark|avengers|marvel)\b", lowered):
        return True
    red_and_gold = re.search(
        r"\bred(?:\s*-\s*and\s*-\s*|\s+and\s+|\s*-\s*)gold\b",
        lowered,
    )
    armor = re.search(r"\barmou?red\b", lowered)
    hero = re.search(r"\b(?:superhero|super\s+hero)\b", lowered)
    reactor = re.search(r"\b(?:chest\s+)?reactor\b", lowered)
    signature_details = re.search(r"\b(?:helmet|glowing\s+eyes|eye\s+slits)\b", lowered)
    return bool(red_and_gold and armor and hero and reactor and signature_details)


def _draw_paint_object(
    description: str,
    player=None,
    save_path: str | None = None,
) -> str:
    if not isinstance(description, str) or not description.strip():
        error = "Drawing request rejected: no drawing subject was provided."
        _drawing_status(player, error)
        return error
    description = description.strip()
    if _is_restricted_armored_character_request(description):
        return (
            "I can’t generate a design that closely reproduces a recognizable copyrighted "
            "armored character. Request a substantially distinct original design with a "
            "different armor palette, silhouette, and chest motif."
        )
    session = _get_drawing_session()
    if is_drawing_modification(description, has_session=bool(session)):
        if not session:
            error = "Drawing modification rejected: no active Paint drawing session. Draw an object first."
            _drawing_status(player, error)
            return error
        return _modify_paint_drawing(
            description,
            player,
            session,
            save_path=save_path,
        )

    _drawing_status(player, f"Request received: {description}")
    diagram_type = _diagram_type_for_request(description)
    if diagram_type:
        return _render_diagram_in_paint(
            description,
            diagram_type,
            save_path=save_path,
            player=player,
        )

    fallback = _fallback_drawing_plan(description)
    if fallback:
        fallback_name, raw_plan = fallback
        _drawing_status(
            player,
            f"Using local {fallback_name} drawing engine; no AI request needed.",
        )
        try:
            operations = _validate_drawing_plan(raw_plan)
        except Exception as exc:
            _drawing_status(
                player,
                f"Local {fallback_name} plan validation failed: {exc}",
            )
            return f"Local drawing plan validation failed: {type(exc).__name__}: {exc}"
        plan_source = f"Local {fallback_name} drawing engine"
    else:
        image_settings = _load_config().get("image_generation", {})
        if not isinstance(image_settings, dict):
            image_settings = {}
        image_settings = dict(image_settings)
        image_settings.setdefault("provider", "cloudflare")
        try:
            _drawing_status(player, "Complex artwork routed to configured image generation.")
            return _generate_and_import_artwork(
                description,
                image_settings,
                save_path=save_path,
                player=player,
            )
        except Exception as exc:
            _drawing_status(
                player,
                f"Image generation/import failed: {type(exc).__name__}: {exc}",
            )
            return f"Image generation/import failed ({type(exc).__name__}: {exc})."
    _drawing_status(
        player,
        f"{plan_source} validated: {len(operations)} operations.",
    )

    try:
        canvas, error = _prepare_paint_canvas()
    except Exception as e:
        _drawing_status(player, f"Execution could not start: {type(e).__name__}: {e}")
        print(f"[PaintDrawing] Could not prepare Paint for {description!r}")
        traceback.print_exc()
        return f"Drawing execution failed while preparing Paint ({type(e).__name__}): {e}"
    if error:
        _drawing_status(player, f"Execution could not start: {error}")
        return f"Could not draw in Paint: {error}"
    left, top, width, height = canvas
    if width < 300 or height < 200:
        error = f"Paint's canvas is too small ({width}x{height})."
        _drawing_status(player, f"Execution could not start: {error}")
        return f"Could not draw; {error}"
    try:
        tool_error = _select_paint_pencil()
    except Exception as e:
        _drawing_status(player, f"Execution could not start: {type(e).__name__}: {e}")
        print(f"[PaintDrawing] Could not select Paint drawing tool for {description!r}")
        traceback.print_exc()
        return f"Drawing execution failed while selecting Paint tool ({type(e).__name__}): {e}"
    if tool_error:
        _drawing_status(player, f"Execution could not start: {tool_error}")
        return f"Could not draw in Paint: {tool_error}"

    try:
        before = _capture_paint_canvas(canvas)
        selected_color = None
        for index, operation in enumerate(operations, start=1):
            color = operation["color"]
            if color != selected_color:
                color_error = _select_paint_color(color)
                if color_error:
                    error = f"operation {index}: {color_error}"
                    _drawing_status(player, f"Execution failed: {error}")
                    return f"Drawing execution failed at {error}"
                selected_color = color

            stroke = _operation_to_stroke(operation, canvas)
            result = _draw_path(
                [{"x": x, "y": y} for x, y in stroke],
                duration=max(0.15, min(0.45, len(stroke) * 0.015)),
            )
            if not result.startswith("Drew a path"):
                error = f"operation {index}: {result}"
                _drawing_status(player, f"Execution failed: {error}")
                return f"Drawing execution failed at {error}"

        _drawing_status(player, "Drawing actions executed; verifying the Paint canvas.")
        time.sleep(0.4)
        after = _capture_paint_canvas(canvas)
        changed_pixels = int(
            (abs(after.astype("int16") - before.astype("int16")).max(axis=2) > 30).sum()
        )
        if changed_pixels < 100:
            error = f"canvas changed by only {changed_pixels} pixels; drawing was not verified."
            _drawing_status(player, f"Verification failed: {error}")
            return f"Drawing verification failed: {error}"
        saved_path = _save_verified_canvas(after, save_path)
        if saved_path and saved_path.startswith("PNG save failed"):
            _drawing_status(player, saved_path)
            return f"Drawing is visible in Paint, but {saved_path}."
        result = (
            f"Drew and verified {description} in Paint "
            f"({len(operations)} operations; {changed_pixels} changed pixels; {plan_source}"
            + (f"; PNG saved to {saved_path}" if saved_path else "")
            + ")."
        )
        _store_drawing_session({
            "subject": _drawing_subject(description),
            "application": "Paint",
            "canvas_dimensions": {"width": width, "height": height},
            "operations": copy.deepcopy(operations),
            "modifications": [],
            "latest_request": description,
        })
        _drawing_status(player, f"Verified: {description} ({changed_pixels} changed pixels).")
        return result
    except Exception as e:
        _drawing_status(player, f"Execution/verification failed: {type(e).__name__}: {e}")
        print(f"[PaintDrawing] Execution/verification failed for {description!r}")
        traceback.print_exc()
        return f"Drawing execution/verification failed ({type(e).__name__}): {e}"


def _draw_paint_robot() -> str:
    import numpy as np

    canvas, error = _prepare_paint_canvas()
    if error:
        return f"Could not prepare Paint for the robot drawing: {error}"
    if not _paint_canvas_is_blank(canvas):
        return "Paint's canvas already contains artwork; no changes were made. Open a blank canvas and retry."
    tool_error = _select_paint_pencil()
    if tool_error:
        return f"{tool_error}; no drawing was made."
    color_error = _select_paint_color("black")
    if color_error:
        return f"{color_error}; no drawing was made."

    left, top, width, height = canvas
    unit = min(width * 0.12, height * 0.105)
    if unit < 12:
        return "Paint's visible canvas is too small to draw the robot reliably."

    center_x = left + width // 2
    robot_top = top + int(height * 0.12)
    head_w, head_h = unit * 3.2, unit * 2.2
    body_w, body_h = unit * 2.6, unit * 2.6
    head_left = int(center_x - head_w / 2)
    head_right = int(center_x + head_w / 2)
    head_top = robot_top
    head_bottom = int(head_top + head_h)
    body_left = int(center_x - body_w / 2)
    body_right = int(center_x + body_w / 2)
    body_top = int(head_bottom + unit * 0.35)
    body_bottom = int(body_top + body_h)
    foot_y = int(body_bottom + unit * 1.3)
    eye_y = int(head_top + head_h * 0.43)
    eye_radius = max(5, int(unit * 0.16))

    def circle(cx: int, cy: int, radius: int) -> list[tuple[int, int]]:
        return [
            (int(cx + radius * np.cos(angle)), int(cy + radius * np.sin(angle)))
            for angle in np.linspace(0, 2 * np.pi, 25)
        ]

    antenna_top = int(head_top - unit * 0.8)
    strokes = [
        [(head_left + 12, head_top), (head_right - 12, head_top),
         (head_right, head_top + 12), (head_right, head_bottom - 12),
         (head_right - 12, head_bottom), (head_left + 12, head_bottom),
         (head_left, head_bottom - 12), (head_left, head_top + 12),
         (head_left + 12, head_top)],
        [(center_x, head_top), (center_x, antenna_top)],
        circle(center_x, antenna_top, max(6, int(unit * 0.18))),
        circle(int(center_x - unit * 0.75), eye_y, eye_radius),
        circle(int(center_x + unit * 0.75), eye_y, eye_radius),
        [(int(center_x - unit * 0.55), int(head_top + head_h * 0.75)),
         (int(center_x - unit * 0.25), int(head_top + head_h * 0.88)),
         (center_x, int(head_top + head_h * 0.92)),
         (int(center_x + unit * 0.25), int(head_top + head_h * 0.88)),
         (int(center_x + unit * 0.55), int(head_top + head_h * 0.75))],
        [(body_left, body_top), (body_right, body_top),
         (body_right, body_bottom), (body_left, body_bottom), (body_left, body_top)],
        [(body_left, int(body_top + unit * 0.55)),
         (int(body_left - unit * 0.9), int(body_top + unit * 1.05)),
         (int(body_left - unit * 0.95), int(body_bottom - unit * 0.15))],
        [(body_right, int(body_top + unit * 0.55)),
         (int(body_right + unit * 0.9), int(body_top + unit * 1.05)),
         (int(body_right + unit * 0.95), int(body_bottom - unit * 0.15))],
        [(int(center_x - unit * 0.65), body_bottom),
         (int(center_x - unit * 0.7), foot_y),
         (int(center_x - unit * 0.1), foot_y)],
        [(int(center_x + unit * 0.65), body_bottom),
         (int(center_x + unit * 0.7), foot_y),
         (int(center_x + unit * 1.2), foot_y)],
    ]

    inset = 8
    for stroke in strokes:
        if any(
            x < left + inset or x > left + width - inset
            or y < top + inset or y > top + height - inset
            for x, y in stroke
        ):
            return "The detected Paint canvas is too small for the robot drawing."

    try:
        pyautogui.click(center_x, robot_top)
        for stroke in strokes:
            _draw_path(
                [{"x": x, "y": y} for x, y in stroke],
                duration=max(0.15, min(0.8, len(stroke) * 0.025)),
            )
            time.sleep(0.12)
        if _paint_canvas_is_blank(canvas):
            return "Paint did not register the robot strokes; the drawing could not be verified."
        return "Drew a robot in Paint's detected canvas and verified visible ink."
    except Exception as e:
        return f"Paint robot drawing failed: {e}"


def _draw_paint_spacecraft() -> str:
    import numpy as np

    canvas, error = _prepare_paint_canvas()
    if error:
        return f"Could not prepare Paint for the spacecraft drawing: {error}"

    left, top, width, height = canvas
    if width < 500 or height < 350:
        return f"Could not draw spacecraft; detected canvas is too small ({width}x{height})."

    tool_error = _select_paint_pencil()
    if tool_error:
        return f"Could not draw spacecraft: {tool_error}"
    color_error = _select_paint_color("black")
    if color_error:
        return f"Could not draw spacecraft: {color_error}"

    before_screen = pyautogui.screenshot()
    before = np.asarray(before_screen)[top:top + height, left:left + width].copy()

    def point(x_ratio: float, y_ratio: float) -> tuple[int, int]:
        return left + round(width * x_ratio), top + round(height * y_ratio)

    def ellipse(
        center_x: float,
        center_y: float,
        radius_x: float,
        radius_y: float,
    ) -> list[tuple[int, int]]:
        return [
            point(
                center_x + radius_x * math.cos(angle),
                center_y + radius_y * math.sin(angle),
            )
            for angle in [index * math.tau / 32 for index in range(33)]
        ]

    paths = [
        [(0.50, 0.10), (0.56, 0.24), (0.61, 0.62), (0.59, 0.73),
         (0.55, 0.77), (0.45, 0.77), (0.41, 0.73), (0.39, 0.62),
         (0.44, 0.24), (0.50, 0.10)],
        [(0.43, 0.40), (0.30, 0.44), (0.13, 0.67), (0.35, 0.63),
         (0.42, 0.72), (0.44, 0.60)],
        [(0.57, 0.40), (0.70, 0.44), (0.87, 0.67), (0.65, 0.63),
         (0.58, 0.72), (0.56, 0.60)],
        [(0.31, 0.46), (0.39, 0.49), (0.44, 0.61)],
        [(0.69, 0.46), (0.61, 0.49), (0.56, 0.61)],
        [(0.41, 0.68), (0.34, 0.72), (0.40, 0.75)],
        [(0.59, 0.68), (0.66, 0.72), (0.60, 0.75)],
        [(0.50, 0.15), (0.46, 0.25), (0.54, 0.25), (0.50, 0.15)],
        [(0.50, 0.31), (0.46, 0.35), (0.46, 0.39), (0.50, 0.42),
         (0.54, 0.39), (0.54, 0.35), (0.50, 0.31)],
        [(0.50, 0.45), (0.47, 0.48), (0.47, 0.52), (0.50, 0.55),
         (0.53, 0.52), (0.53, 0.48), (0.50, 0.45)],
        [(0.50, 0.58), (0.47, 0.61), (0.47, 0.65), (0.50, 0.68),
         (0.53, 0.65), (0.53, 0.61), (0.50, 0.58)],
        [(0.43, 0.70), (0.42, 0.77), (0.47, 0.77), (0.47, 0.70)],
        [(0.57, 0.70), (0.58, 0.77), (0.53, 0.77), (0.53, 0.70)],
        [(0.43, 0.79), (0.41, 0.84), (0.45, 0.82), (0.44, 0.90),
         (0.49, 0.83), (0.47, 0.79)],
        [(0.49, 0.79), (0.48, 0.86), (0.50, 0.84), (0.52, 0.92),
         (0.52, 0.84), (0.51, 0.79)],
        [(0.53, 0.79), (0.51, 0.83), (0.56, 0.90), (0.55, 0.82),
         (0.59, 0.84), (0.57, 0.79)],
        [(0.44, 0.28), (0.47, 0.30), (0.50, 0.29), (0.53, 0.30),
         (0.56, 0.28)],
        [(0.43, 0.57), (0.46, 0.59), (0.50, 0.60), (0.54, 0.59),
         (0.57, 0.57)],
    ]
    strokes = [[point(x, y) for x, y in path] for path in paths]
    strokes.extend(
        ellipse(*spec)
        for spec in (
            (0.50, 0.20, 0.025, 0.025),
            (0.50, 0.37, 0.022, 0.026),
            (0.50, 0.50, 0.022, 0.026),
            (0.50, 0.63, 0.022, 0.026),
        )
    )

    margin = 8
    for stroke in strokes:
        if any(
            x < left + margin or x >= left + width - margin
            or y < top + margin or y >= top + height - margin
            for x, y in stroke
        ):
            return "Could not draw spacecraft; its planned strokes exceed the detected canvas."

    try:
        for stroke in strokes:
            result = _draw_path(
                [{"x": x, "y": y} for x, y in stroke],
                duration=max(0.2, min(0.8, len(stroke) * 0.025)),
            )
            if not result.startswith("Drew a path"):
                return f"Could not complete spacecraft drawing: {result}"
            time.sleep(0.08)

        time.sleep(0.5)
        after = np.asarray(pyautogui.screenshot())[
            top:top + height, left:left + width
        ]
        diff = np.abs(after.astype("int16") - before.astype("int16"))
        changed_pixels = int(np.count_nonzero(np.max(diff, axis=2) > 30))
        if changed_pixels < 100:
            return (
                "Paint spacecraft drawing failed: the canvas did not show enough pixel "
                "changes to verify the strokes."
            )
        return (
            f"Drew and verified a spacecraft on Paint's canvas "
            f"({len(strokes)} strokes; {changed_pixels} changed pixels)."
        )
    except Exception as e:
        return f"Paint spacecraft drawing failed: {e}"


def _screen_find(description: str) -> tuple[int, int] | None:
    import base64
    from or_client import client

    _require_pyautogui()
    w, h = pyautogui.size()
    image = pyautogui.screenshot()
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    image_b64 = base64.b64encode(buffer.getvalue()).decode("ascii")
    text = client.vision(
        f"This is a screenshot of a {w}x{h} pixel screen. "
        f"Locate the UI element: '{description}'. "
        "Reply ONLY with center coordinates as: x,y — or NOT_FOUND",
        image_b64=image_b64,
        mime="image/png",
    )
    if "NOT_FOUND" in text.upper():
        return None
    match = re.search(r"(\d+)\s*,\s*(\d+)", text)
    return (int(match.group(1)), int(match.group(2))) if match else None

def computer_control(
    parameters: dict,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    """
    Dispatch table for all computer control actions.

    parameters keys (all optional unless noted):
      action        : (required) one of the actions listed below
      text          : text to type or paste
      x, y          : screen coordinates
      button        : 'left' | 'right' (default: left)
      keys          : hotkey string, e.g. 'ctrl+c'
      key           : single key name, e.g. 'enter'
      direction     : 'up' | 'down' | 'left' | 'right'
      amount        : scroll amount (default: 3)
      seconds       : wait duration
      title         : window title fragment for focus_window
      description   : natural-language element description for screen_find/click
      type          : data type for random_data
      field         : memory field name for user_data
      clear_first   : bool, clear field before typing (default: true)
      path          : save path for screenshot (must be inside home dir)

    Actions:
      type          — type text at cursor
      smart_type    — clear field + type (clipboard-backed)
      click         — left click
      double_click  — double left click
      right_click   — right click
      move          — move mouse
      drag          — click-drag between two points
      draw_path     — draw through a sequence of screen points
      hotkey        — key combination
      press         — single key
      scroll        — scroll the wheel
      copy          — read clipboard
      paste         — write + paste clipboard
      screenshot    — capture screen (safe path only)
      wait          — sleep N seconds
      clear_field   — select-all + delete
      focus_window  — bring window to foreground
      maximize_window — maximize the active or named window
      active_window — report the foreground window
      observe       — describe the desktop screenshot and active window
      screen_find   — AI element finder (returns x,y)
      screen_click  — AI element finder + click
      draw_robot    — maximize Paint, locate its canvas, and draw a robot
      draw_spacecraft — focus Paint, locate its canvas, draw a spacecraft, and verify ink
      draw_object   — plan and draw a natural-language subject, then verify visible canvas changes
      random_data   — generate fake form data
      user_data     — pull real data from memory
    """
    params = parameters or {}
    action = params.get("action", "").lower().strip()

    if not action:
        return "No action specified for computer_control."

    if player:
        player.write_log(f"[Computer] {action}")

    print(f"[ComputerControl] ▶ {action}  {params}")

    try:

        if action == "type":
            return _type(params.get("text", ""))

        if action == "smart_type":
            return _smart_type(
                params.get("text", ""),
                clear_first=params.get("clear_first", True),
            )

        if action in ("click", "left_click"):
            return _click(params.get("x"), params.get("y"), "left", 1)

        if action == "double_click":
            return _click(params.get("x"), params.get("y"), "left", 2)

        if action == "right_click":
            return _click(params.get("x"), params.get("y"), "right", 1)

        if action == "move":
            return _move(int(params.get("x", 0)), int(params.get("y", 0)))

        if action == "drag":
            return _drag(
                int(params.get("x1", 0)), int(params.get("y1", 0)),
                int(params.get("x2", 0)), int(params.get("y2", 0)),
            )

        if action in ("draw", "draw_path"):
            return _draw_path(
                params.get("points", []),
                duration=float(params.get("duration", 1.0)),
            )

        if action == "draw_robot":
            return _draw_paint_robot()

        if action == "draw_spacecraft":
            return _draw_paint_spacecraft()

        if action == "draw_object":
            if not _PAINT_DRAWING_LOCK.acquire(blocking=False):
                message = "Drawing request rejected: another Paint drawing is already in progress."
                print(f"[PaintDrawing] {message}")
                if player:
                    player.write_log(f"Drawing: {message}")
                return message
            try:
                return _draw_paint_object(
                    params.get("description", ""),
                    player=player,
                    save_path=params.get("save_path"),
                )
            finally:
                _PAINT_DRAWING_LOCK.release()

        if action == "hotkey":
            raw  = params.get("keys", "")
            keys = [k.strip() for k in raw.split("+")] if isinstance(raw, str) else raw
            return _hotkey(*keys)

        if action == "press":
            return _press(params.get("key", "enter"))

        if action == "scroll":
            return _scroll(
                direction=params.get("direction", "down"),
                amount=int(params.get("amount", 3)),
            )

        if action == "copy":
            return _clipboard_get()

        if action == "paste":
            return _clipboard_paste(params.get("text", ""))

        if action == "screenshot":
            return _screenshot(params.get("path"))

        if action == "screen_find":
            coords = _screen_find(params.get("description", ""))
            return f"{coords[0]},{coords[1]}" if coords else "NOT_FOUND"

        if action == "screen_click":
            desc   = params.get("description", "")
            coords = _screen_find(desc)
            if coords:
                time.sleep(0.2)
                _click(x=coords[0], y=coords[1])
                return f"Clicked '{desc}' at {coords}"
            return f"Element not found on screen: '{desc}'"

        if action == "wait":
            secs = float(params.get("seconds", 1.0))
            secs = min(secs, 30.0)
            time.sleep(secs)
            return f"Waited {secs}s"

        if action == "clear_field":
            return _clear_field()

        if action == "focus_window":
            return _focus_window(params.get("title", ""))

        if action == "maximize_window":
            return _maximize_window(params.get("title", ""))

        if action == "active_window":
            return _active_window_title()

        if action == "observe":
            return _observe_screen(
                params.get("description", "Describe the current desktop and active application.")
            )

        if action == "random_data":
            dt     = params.get("type", "name")
            result = _random_data(dt)
            print(f"[ComputerControl] 🎲 random {dt} → {result}")
            return result

        if action == "user_data":
            field   = params.get("field", "name")
            profile = _user_profile()
            value   = profile.get(field, "")
            if not value:
                return f"No saved information found for: {field}"
            return value

        return f"Unknown action: '{action}'"

    except Exception as e:
        print(f"[ComputerControl] ❌ {action}: {e}")
        if action == "draw_object":
            if player:
                player.write_log(f"Drawing: Dispatch failed: {type(e).__name__}: {e}")
            traceback.print_exc()
        return f"computer_control '{action}' failed: {e}"