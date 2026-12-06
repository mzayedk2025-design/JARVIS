#computer_control.py
import io
import json
import re
import string
import subprocess
import sys
import time
import random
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


def _paint_window():
    try:
        import pygetwindow
        windows = [
            window for window in pygetwindow.getAllWindows()
            if window.title and "paint" in window.title.casefold()
        ]
        return windows[0] if windows else None
    except ImportError:
        return None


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


def _draw_paint_robot() -> str:
    import numpy as np

    if _get_os() != "windows":
        return "The Paint robot drawing is currently supported on Windows only."
    _require_pyautogui()

    window = _paint_window()
    if not window:
        from actions.open_app import open_app
        launch_result = open_app({"app_name": "Paint"})
        if "window verified" not in launch_result.casefold() and "already running" not in launch_result.casefold():
            return f"Could not start Paint: {launch_result}"
        time.sleep(0.5)
        window = _paint_window()
    if not window:
        return "Paint launched, but its window could not be located."

    try:
        window.activate()
        window.maximize()
    except Exception:
        _maximize_window("Paint")
    time.sleep(0.8)

    canvas = _find_paint_canvas()
    if not canvas:
        return "Could not identify Paint's visible drawing canvas; no drawing was made."
    if not _paint_canvas_is_blank(canvas):
        return "Paint's canvas already contains artwork; no changes were made. Open a blank canvas and retry."
    tool_error = _select_paint_pencil()
    if tool_error:
        return f"{tool_error}; no drawing was made."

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
        return f"computer_control '{action}' failed: {e}"