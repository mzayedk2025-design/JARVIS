#desktop.py
import os
import sys
import json
import math
import re
import shutil
import subprocess
import tempfile
import platform
from pathlib import Path
from datetime import datetime
from urllib.parse import urlsplit
from actions.paths import get_desktop_path

_OS = platform.system()  # "Windows" | "Darwin" | "Linux"


def _get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent

def _get_desktop() -> Path:
    return get_desktop_path()

def _ask_gemini_for_desktop_action(task: str) -> str:
    from or_client import client

    prompt = f"""You are a desktop automation assistant.
Current OS: {_OS}
Return a JSON object with an "operations" array. Each operation must contain exactly
"tool" and "parameters". Use only these structured tools:
- open_app: app_name
- computer_control: type, smart_type, click, double_click, right_click, hotkey, press,
  scroll, scroll_continuously, scroll_to_edge, stop_scroll, navigate, move, drag, draw_path, draw_object,
  copy, paste, screenshot, observe, active_window, maximize_window, wait, clear_field,
  focus_window, screen_find, screen_click, verify_text, undo, repeat, continue
- computer_settings: {" | ".join(sorted(_COMPUTER_SETTINGS_ACTIONS))} with optional value
- desktop_control: wallpaper, wallpaper_url, current_wallpaper, organize, clean, list, stats
- file_controller: list, open_folder, create_file, create_folder, delete, move, copy,
  rename, read, write, find, largest, disk_usage, organize_desktop, info

Rules:
- Never return Python, shell commands, code, or invented tool/action names.
- Do not use computer_control to type or execute a command in a terminal.
- Ask for confirmation through the normal tool flow for deletion, overwriting, or other
  sensitive operations. Do not mark an operation confirmed yourself.
- Use computer_control draw_object for Paint drawings and edits.
- Use computer_control screen_click for visible controls in any application, screen coordinates
  only when explicitly requested, and navigate for visible page/tab controls. Reject ambiguous
  targets instead of guessing. Use bounded scroll operations; continuous scrolling has a stop
  action and a hard time limit. Do not click send/submit, purchase, delete, clear, overwrite, or
  other consequential controls until a matching confirmation was given in a separate turn.
- Keep each action atomic and use the minimum operations needed.
- If the task cannot be represented safely with these operations, return exactly UNSAFE.
Output only the JSON object or UNSAFE, without markdown.
Task: {task}"""

    try:
        return client.chat(
            prompt,
            system="Plan desktop actions as validated structured operations. Never generate code.",
        )
    except Exception as e:
        raise RuntimeError(f"Could not plan structured desktop actions: {e}") from e


_COMPUTER_ACTION_FIELDS = {
    "type": {"text"},
    "smart_type": {"text", "clear_first"},
    "click": {"x", "y", "title"},
    "double_click": {"x", "y", "title"},
    "right_click": {"x", "y", "title"},
    "hotkey": {"keys"},
    "press": {"key"},
    "scroll": {"direction", "amount", "title"},
    "scroll_continuously": {"direction", "amount", "title", "max_seconds"},
    "scroll_to_edge": {"direction", "title"},
    "stop_scroll": set(),
    "navigate": {"direction", "title"},
    "move": {"x", "y"},
    "drag": {"x1", "y1", "x2", "y2"},
    "draw_path": {"points", "duration"},
    "draw_object": {"description", "save_path"},
    "copy": set(),
    "paste": {"text"},
    "screenshot": {"path"},
    "observe": {"description"},
    "active_window": set(),
    "maximize_window": {"title"},
    "wait": {"seconds"},
    "clear_field": set(),
    "focus_window": {"title"},
    "screen_find": {"description", "title"},
    "screen_click": {
        "description", "x", "y", "title", "button", "clicks", "confirmed",
    },
    "verify_text": {"text", "title"},
    "undo": {"title", "confirmed"},
    "revert": {"title", "confirmed"},
    "repeat": {"title", "confirmed"},
    "continue": {"title", "confirmed"},
}

_COMPUTER_SETTINGS_ACTIONS = {
    "brightness_get", "brightness_up", "brightness_down", "brightness_set",
    "volume_get", "volume_up", "volume_down", "volume_set", "volume_mute",
    "volume_unmute", "volume_toggle_mute", "microphone_get", "microphone_mute",
    "microphone_unmute", "sleep_display", "screen_off", "pause_video",
    "play_pause", "close_app", "close_window", "full_screen", "fullscreen",
    "minimize", "maximize", "snap_left", "snap_right", "switch_window",
    "show_desktop", "task_manager", "focus_search", "refresh_page", "reload",
    "close_tab", "new_tab", "next_tab", "prev_tab", "go_back", "go_forward",
    "zoom_in", "zoom_out", "zoom_reset", "find_on_page", "scroll_up",
    "scroll_down", "scroll_top", "scroll_bottom", "page_up", "page_down",
    "copy", "paste", "cut", "undo", "redo", "select_all", "save", "enter",
    "escape", "screenshot", "lock_screen", "open_settings", "file_explorer",
    "dark_mode", "toggle_wifi", "restart", "shutdown",
}

_DESKTOP_ACTION_FIELDS = {
    "wallpaper": {"path"},
    "wallpaper_url": {"url"},
    "current_wallpaper": set(),
    "organize": {"mode"},
    "clean": set(),
    "list": set(),
    "stats": set(),
}

_FILE_ACTION_FIELDS = {
    "list": {"path"},
    "open_folder": {"path", "name"},
    "create_file": {"path", "name", "content", "confirm_overwrite"},
    "create_folder": {"path", "name"},
    "delete": {"path", "name", "confirm"},
    "move": {"path", "name", "destination", "confirm_overwrite"},
    "copy": {"path", "name", "destination", "confirm_overwrite"},
    "rename": {"path", "name", "new_name"},
    "read": {"path", "name"},
    "write": {"path", "name", "content", "append", "confirm_overwrite"},
    "find": {"path", "name", "extension", "max_results"},
    "largest": {"path", "count"},
    "disk_usage": {"path"},
    "organize_desktop": {"confirm"},
    "info": {"path", "name"},
}

_DESKTOP_FILE_ROOTS = (
    "desktop", "downloads", "documents", "pictures", "music", "videos",
)


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _validate_computer_control(parameters: dict) -> dict:
    action = parameters.get("action")
    if not isinstance(action, str) or action not in _COMPUTER_ACTION_FIELDS:
        raise ValueError(f"Unsupported computer_control action: {action!r}.")
    if set(parameters) - ({"action"} | _COMPUTER_ACTION_FIELDS[action]):
        raise ValueError(f"Unexpected parameters for computer_control {action!r}.")

    text_fields = {
        "text": 20000, "description": 2000, "title": 200,
        "path": 4096, "save_path": 4096, "keys": 80, "key": 32,
    }
    for field, limit in text_fields.items():
        if field in parameters:
            value = parameters[field]
            if not isinstance(value, str) or len(value) > limit:
                raise ValueError(f"{field} must be a string of at most {limit} characters.")

    for field in ("x", "y", "x1", "y1", "x2", "y2"):
        if field in parameters and (
            not _is_int(parameters[field]) or not 0 <= parameters[field] <= 32768
        ):
            raise ValueError(f"{field} must be an integer between 0 and 32768.")
    if ("x" in parameters) != ("y" in parameters):
        raise ValueError("Both x and y coordinates are required.")
    if action == "move" and not {"x", "y"} <= set(parameters):
        raise ValueError("move requires x and y coordinates.")
    if action in {"click", "double_click", "right_click"} and not {
        "x", "y"
    } <= set(parameters):
        raise ValueError(
            f"{action} requires explicit coordinates; use screen_click for a visible target."
        )
    if action == "drag" and not {"x1", "y1", "x2", "y2"} <= set(parameters):
        raise ValueError("drag requires x1, y1, x2, and y2 coordinates.")
    if action in {"type", "smart_type", "paste"} and "text" not in parameters:
        raise ValueError(f"{action} requires text.")
    if action == "verify_text" and not parameters.get("text"):
        raise ValueError("verify_text requires the expected text.")
    if "confirmed" in parameters and not isinstance(parameters["confirmed"], bool):
        raise ValueError("confirmed must be a boolean.")
    if action == "draw_object" and not parameters.get("description"):
        raise ValueError("draw_object requires a description.")
    if action in {"focus_window", "maximize_window"} and not parameters.get("title"):
        raise ValueError(f"{action} requires a window title.")
    if action in {"screen_find", "observe"} and not parameters.get("description"):
        raise ValueError(f"{action} requires a description.")
    if action == "screen_click" and not (
        parameters.get("description")
        or {"x", "y"} <= set(parameters)
    ):
        raise ValueError("screen_click requires a target description or explicit coordinates.")
    if action in {"screen_click", "click", "double_click", "right_click"}:
        if "button" in parameters and parameters["button"] not in {"left", "right"}:
            raise ValueError("button must be left or right.")
        if "clicks" in parameters and (
            not _is_int(parameters["clicks"]) or parameters["clicks"] not in {1, 2}
        ):
            raise ValueError("clicks must be 1 or 2.")
    if action == "press":
        key = parameters.get("key")
        if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9_]+", key):
            raise ValueError("press requires a valid key name.")
    if action == "hotkey":
        keys = parameters.get("keys")
        if (
            not isinstance(keys, str)
            or not keys
            or len(keys) > 80
            or not re.fullmatch(r"[A-Za-z0-9_+]+", keys)
        ):
            raise ValueError("hotkey requires a valid key combination.")
    if action == "scroll":
        if parameters.get("direction", "down") not in {"up", "down", "left", "right"}:
            raise ValueError("scroll direction must be up, down, left, or right.")
        amount = parameters.get("amount", 3)
        if not _is_int(amount) or not 1 <= amount <= 100:
            raise ValueError("scroll amount must be an integer from 1 to 100.")
    if action == "scroll_continuously":
        if parameters.get("direction", "down") not in {"up", "down"}:
            raise ValueError("continuous scroll direction must be up or down.")
        amount = parameters.get("amount", 1)
        if not _is_int(amount) or not 1 <= amount <= 5:
            raise ValueError("continuous scroll amount must be an integer from 1 to 5.")
        max_seconds = parameters.get("max_seconds", 30.0)
        if (
            isinstance(max_seconds, bool)
            or not isinstance(max_seconds, (int, float))
            or not math.isfinite(max_seconds)
            or not 0.1 <= max_seconds <= 30
        ):
            raise ValueError("max_seconds must be a finite number from 0.1 to 30.")
    if action == "scroll_to_edge" and parameters.get("direction") not in {"up", "down"}:
        raise ValueError("scroll_to_edge direction must be up or down.")
    if action == "navigate" and parameters.get("direction") not in {
        "back", "forward", "next_page", "previous_page",
        "next_tab", "previous_tab", "next",
    }:
        raise ValueError("navigate direction must identify a supported page or tab action.")
    if action == "wait":
        seconds = parameters.get("seconds", 1.0)
        if (
            isinstance(seconds, bool)
            or not isinstance(seconds, (int, float))
            or not math.isfinite(seconds)
            or not 0 <= seconds <= 30
        ):
            raise ValueError("wait seconds must be a finite number from 0 to 30.")
    if action == "smart_type" and "clear_first" in parameters and not isinstance(
        parameters["clear_first"], bool
    ):
        raise ValueError("clear_first must be a boolean.")
    if action == "draw_path":
        points = parameters.get("points")
        if not isinstance(points, list) or not 2 <= len(points) <= 200:
            raise ValueError("draw_path requires between 2 and 200 points.")
        for point in points:
            if (
                not isinstance(point, dict)
                or set(point) != {"x", "y"}
                or not _is_int(point["x"])
                or not _is_int(point["y"])
                or not 0 <= point["x"] <= 32768
                or not 0 <= point["y"] <= 32768
            ):
                raise ValueError("draw_path points must have bounded integer x and y values.")
        duration = parameters.get("duration", 1.0)
        if (
            isinstance(duration, bool)
            or not isinstance(duration, (int, float))
            or not math.isfinite(duration)
            or not 0 <= duration <= 30
        ):
            raise ValueError("draw_path duration must be a finite number from 0 to 30.")

    return parameters


def _is_allowed_file_path(raw_path: str, allow_home_root: bool = False) -> bool:
    from actions.file_controller import _resolve_path

    path = _resolve_path(raw_path).resolve()
    home = Path.home().resolve()
    if allow_home_root and path == home:
        return True

    roots = [_get_desktop().resolve()]
    roots.extend((home / name).resolve() for name in _DESKTOP_FILE_ROOTS[1:])
    for root in roots:
        try:
            path.relative_to(root)
            return True
        except ValueError:
            continue
    return False


def _validate_file_controller(parameters: dict) -> dict:
    from actions.file_controller import _resolve_path

    action = parameters.get("action")
    if not isinstance(action, str) or action not in _FILE_ACTION_FIELDS:
        raise ValueError(f"Unsupported file_controller action: {action!r}.")
    if set(parameters) - ({"action"} | _FILE_ACTION_FIELDS[action]):
        raise ValueError(f"Unexpected parameters for file_controller {action!r}.")

    field_limits = {
        "path": 4096,
        "name": 255,
        "destination": 4096,
        "new_name": 255,
        "content": 1_000_000,
        "extension": 32,
    }
    for field, limit in field_limits.items():
        if field in parameters and (
            not isinstance(parameters[field], str) or len(parameters[field]) > limit
        ):
            raise ValueError(f"{field} must be a string of at most {limit} characters.")
    for field in ("confirm", "confirm_overwrite", "append"):
        if field in parameters and not isinstance(parameters[field], bool):
            raise ValueError(f"{field} must be a boolean.")
    for field in ("count", "max_results"):
        if field in parameters and (
            not _is_int(parameters[field]) or not 1 <= parameters[field] <= 100
        ):
            raise ValueError(f"{field} must be an integer from 1 to 100.")

    base = parameters.get("path", "desktop")
    metadata_only = action in {"list", "find", "largest", "disk_usage", "open_folder"}
    if not _is_allowed_file_path(base, allow_home_root=metadata_only):
        raise ValueError("Generated desktop file operations are limited to standard user folders.")

    name = parameters.get("name", "")
    if name:
        if action in {
            "open_folder", "create_file", "create_folder", "delete", "move",
            "copy", "rename", "read", "write", "info",
        } and (
            name in {".", ".."} or "/" in name or "\\" in name
        ):
            raise ValueError("name must be a single file or folder name.")
        if action in {
            "open_folder", "create_file", "create_folder", "delete", "move",
            "copy", "rename", "read", "write", "info",
        }:
            target = _resolve_path(base) / name
            if not _is_allowed_file_path(str(target), allow_home_root=metadata_only):
                raise ValueError("The requested file path is outside the allowed user folders.")
    if action in {"move", "copy"}:
        destination = parameters.get("destination", "")
        if not destination or not _is_allowed_file_path(destination):
            raise ValueError("The destination must be inside a standard user folder.")
    if action == "rename":
        new_name = parameters.get("new_name", "")
        if (
            not new_name
            or new_name in {".", ".."}
            or "/" in new_name
            or "\\" in new_name
        ):
            raise ValueError("new_name must be a single file or folder name.")
    if action in {"create_file", "write"} and not name:
        raise ValueError(f"{action} requires a file name.")
    if action in {"delete", "move", "copy", "rename", "read", "info"} and not name:
        if not Path(base).expanduser().is_absolute():
            raise ValueError(f"{action} requires a file name or explicit absolute path.")
    if action == "create_folder" and not name:
        raise ValueError("create_folder requires a folder name.")
    if action == "open_folder" and not name:
        raise ValueError("open_folder requires a folder name.")

    return parameters


def _validate_desktop_operation_plan(
    raw_plan: str,
    task: str | None = None,
) -> list[dict]:
    if not isinstance(raw_plan, str):
        raise ValueError("Structured desktop plan must be JSON text.")
    text = raw_plan.strip()
    if len(text) > 200_000:
        raise ValueError("Structured desktop plan exceeds the 200000-character limit.")
    if text.upper() == "UNSAFE":
        raise ValueError("This desktop task cannot be performed safely.")
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE).strip()

    try:
        plan = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Planner did not return valid structured JSON: {exc.msg}.") from exc
    if not isinstance(plan, dict) or set(plan) != {"operations"}:
        raise ValueError("Structured desktop plan must contain only an operations array.")
    operations = plan["operations"]
    if not isinstance(operations, list) or not 1 <= len(operations) <= 12:
        raise ValueError("Structured desktop plan must contain 1 to 12 operations.")

    validated = []
    for index, operation in enumerate(operations, start=1):
        if (
            not isinstance(operation, dict)
            or set(operation) != {"tool", "parameters"}
            or not isinstance(operation["tool"], str)
            or not isinstance(operation["parameters"], dict)
        ):
            raise ValueError(f"Operation {index} must contain a tool and parameters object.")

        tool = operation["tool"]
        params = operation["parameters"]
        if tool == "open_app":
            if set(params) != {"app_name"}:
                raise ValueError(f"Operation {index} open_app requires only app_name.")
            app_name = params["app_name"]
            if (
                not isinstance(app_name, str)
                or not app_name.strip()
                or len(app_name) > 120
                or any(ord(char) < 32 for char in app_name)
            ):
                raise ValueError(f"Operation {index} has an invalid app_name.")
        elif tool == "computer_control":
            click_action = params.get("action") in {
                "click", "double_click", "right_click", "screen_click",
            }
            if task is not None and click_action:
                from agent.planner import extract_explicit_screen_coordinates

                coordinates = extract_explicit_screen_coordinates(task)
                if coordinates:
                    params = dict(params)
                    params["x"], params["y"] = coordinates
                elif params.get("action") in {
                    "click", "double_click", "right_click",
                } or params.get("x") is not None:
                    original_action = params.get("action")
                    params = dict(params)
                    params.pop("x", None)
                    params.pop("y", None)
                    params["action"] = "screen_click"
                    params["description"] = params.get("description") or task
                    if original_action == "right_click":
                        params["button"] = "right"
                    elif original_action == "double_click":
                        params["clicks"] = 2
            _validate_computer_control(params)
        elif tool == "computer_settings":
            if set(params) - {"action", "value"}:
                raise ValueError(f"Operation {index} has unsupported computer_settings parameters.")
            action = params.get("action")
            if not isinstance(action, str) or action not in _COMPUTER_SETTINGS_ACTIONS:
                raise ValueError(f"Operation {index} uses an unsupported computer_settings action.")
            value = params.get("value")
            if value is not None and (
                isinstance(value, bool) or not isinstance(value, (str, int, float))
            ):
                raise ValueError(f"Operation {index} has an invalid settings value.")
            if action in {"volume_set", "brightness_set"}:
                try:
                    numeric = float(value)
                except (TypeError, ValueError):
                    raise ValueError(f"{action} requires a percentage from 0 to 100.")
                if not math.isfinite(numeric) or not 0 <= numeric <= 100:
                    raise ValueError(f"{action} requires a percentage from 0 to 100.")
        elif tool == "desktop_control":
            action = params.get("action")
            if not isinstance(action, str) or action not in _DESKTOP_ACTION_FIELDS:
                raise ValueError(f"Operation {index} uses an unsupported desktop_control action.")
            if set(params) - ({"action"} | _DESKTOP_ACTION_FIELDS[action]):
                raise ValueError(f"Operation {index} has unexpected desktop_control parameters.")
            if action == "wallpaper":
                path = params.get("path")
                if not isinstance(path, str) or not path.strip() or len(path) > 4096:
                    raise ValueError("wallpaper requires a valid image path.")
            if action == "wallpaper_url":
                url = params.get("url")
                parsed_url = urlsplit(url) if isinstance(url, str) else None
                if (
                    not parsed_url
                    or parsed_url.scheme not in {"http", "https"}
                    or not parsed_url.netloc
                ):
                    raise ValueError("wallpaper_url requires an HTTP or HTTPS URL.")
            if action == "organize" and params.get("mode", "by_type") not in {"by_type", "by_date"}:
                raise ValueError("Desktop organize mode must be by_type or by_date.")
        elif tool == "file_controller":
            _validate_file_controller(params)
        else:
            raise ValueError(f"Operation {index} uses unsupported tool {tool!r}.")

        validated.append({"tool": tool, "parameters": dict(params)})
    return validated


def _execute_desktop_operations(
    operations: list[dict], player=None, confirmed: bool = False
) -> str:
    results = []
    for index, operation in enumerate(operations, start=1):
        tool = operation["tool"]
        params = dict(operation["parameters"])

        if tool == "open_app":
            from actions.open_app import open_app
            result = open_app(parameters=params, player=player)
        elif tool == "computer_control":
            from actions.computer_control import computer_control
            result = computer_control(
                parameters={**params, "confirmed": confirmed},
                player=player,
            )
        elif tool == "computer_settings":
            from actions.computer_settings import computer_settings
            result = computer_settings(
                parameters={**params, "confirmed": confirmed},
                player=player,
            )
        elif tool == "desktop_control":
            result = desktop_control(
                parameters={**params, "confirmed": confirmed},
                player=player,
            )
        else:
            from actions.file_controller import file_controller, _resolve_path
            if params.get("action") == "rename":
                from actions.confirmation import require_confirmation
                source = _resolve_path(params.get("path", "desktop")) / params.get("name", "")
                confirmation = require_confirmation(
                    "desktop_file_rename",
                    {"path": str(source), "new_name": params.get("new_name", "")},
                    confirmed,
                )
                if confirmation:
                    return confirmation
            file_params = dict(params)
            if confirmed:
                file_params["confirm"] = True
                file_params["confirm_overwrite"] = True
            result = file_controller(parameters=file_params, player=player)

        result = str(result)
        results.append(result)
        lowered = result.strip().casefold()
        if lowered.startswith((
            "confirmation required", "could not ", "failed", "error",
            "unknown action", "unknown tool", "not found", "unsupported",
            "i could not", "element not found", "not_found", "computer_control '",
            "screen interaction failed:", "screen interaction ambiguous:",
            "click verification failed:", "scroll verification failed:",
            "continuous scroll failed:", "continuous scroll stopped because",
            "no continuous scroll is running.",
        )):
            return result

    if len(results) == 1:
        return results[0]
    return "\n".join(f"{index}. {result}" for index, result in enumerate(results, start=1))


def set_wallpaper(image_path: str) -> str:
    path = Path(image_path).expanduser().resolve()
    if not path.exists():
        return f"Image not found: {image_path}"
    if path.suffix.lower() not in {".jpg", ".jpeg", ".png", ".bmp", ".webp"}:
        return f"Unsupported format: {path.suffix}. Use jpg, png, bmp or webp."

    try:
        if _OS == "Windows":
            import ctypes
            if path.suffix.lower() in {".webp", ".png"}:
                try:
                    from PIL import Image
                    bmp_path = Path(tempfile.mktemp(suffix=".bmp"))
                    Image.open(path).convert("RGB").save(bmp_path, "BMP")
                    path = bmp_path
                except ImportError:
                    pass 
            ctypes.windll.user32.SystemParametersInfoW(20, 0, str(path), 3)
            return f"Wallpaper set: {path.name}"

        elif _OS == "Darwin":
            escaped_path = str(path).replace("\\", "\\\\").replace('"', '\\"')
            script = (
                f'tell application "System Events" to tell every desktop to '
                f'set picture to POSIX file "{escaped_path}"'
            )
            subprocess.run(["osascript", "-e", script], capture_output=True)
            return f"Wallpaper set: {path.name}"

        else:
            desktop_env = os.environ.get("XDG_CURRENT_DESKTOP", "").lower()
            uri = f"file://{path}"

            if "gnome" in desktop_env or "unity" in desktop_env:
                subprocess.run([
                    "gsettings", "set", "org.gnome.desktop.background",
                    "picture-uri", uri
                ], capture_output=True)
                subprocess.run([
                    "gsettings", "set", "org.gnome.desktop.background",
                    "picture-uri-dark", uri
                ], capture_output=True)

            elif "kde" in desktop_env:
                image_url = json.dumps(f"file://{path.as_posix()}")
                script = f"""
var allDesktops = desktops();
for (var i = 0; i < allDesktops.length; i++) {{
    d = allDesktops[i];
    d.wallpaperPlugin = "org.kde.image";
    d.currentConfigGroup = ["Wallpaper", "org.kde.image", "General"];
    d.writeConfig("Image", {image_url});
}}
"""
                subprocess.run(
                    ["qdbus", "org.kde.plasmashell", "/PlasmaShell",
                     "org.kde.PlasmaShell.evaluateScript", script],
                    capture_output=True
                )

            elif "xfce" in desktop_env:
                subprocess.run([
                    "xfconf-query", "-c", "xfce4-desktop",
                    "-p", "/backdrop/screen0/monitor0/workspace0/last-image",
                    "-s", str(path)
                ], capture_output=True)

            else:
                result = subprocess.run(
                    ["feh", "--bg-scale", str(path)],
                    capture_output=True
                )
                if result.returncode != 0:
                    return (
                        f"Could not set wallpaper automatically on {desktop_env}. "
                        f"Try manually or install 'feh'."
                    )

            return f"Wallpaper set: {path.name}"

    except Exception as e:
        return f"Could not set wallpaper: {e}"


def set_wallpaper_from_url(url: str) -> str:
    try:
        import urllib.request
        parsed_url = urlsplit(url)
        if parsed_url.scheme not in {"http", "https"} or not parsed_url.netloc:
            return "Wallpaper URL must use HTTP or HTTPS."
        suffix = Path(url.split("?")[0]).suffix or ".jpg"
        tmp    = Path(tempfile.mktemp(suffix=suffix))
        urllib.request.urlretrieve(url, str(tmp))
        result = set_wallpaper(str(tmp))
        try:
            tmp.unlink()
        except Exception:
            pass
        return result
    except Exception as e:
        return f"Could not download wallpaper: {e}"


def get_current_wallpaper() -> str:
    try:
        if _OS == "Windows":
            import winreg
            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, r"Control Panel\Desktop"
            )
            val, _ = winreg.QueryValueEx(key, "Wallpaper")
            winreg.CloseKey(key)
            return f"Current wallpaper: {val}"

        elif _OS == "Darwin":
            script = (
                'tell application "System Events" to get picture of desktop 1'
            )
            result = subprocess.run(
                ["osascript", "-e", script],
                capture_output=True, text=True
            )
            return f"Current wallpaper: {result.stdout.strip()}"

        else:
            desktop_env = os.environ.get("XDG_CURRENT_DESKTOP", "").lower()
            if "gnome" in desktop_env or "unity" in desktop_env:
                result = subprocess.run(
                    ["gsettings", "get", "org.gnome.desktop.background", "picture-uri"],
                    capture_output=True, text=True
                )
                return f"Current wallpaper: {result.stdout.strip()}"
            return "Wallpaper path retrieval not supported for this desktop environment."

    except Exception as e:
        return f"Could not get wallpaper: {e}"

FILE_TYPE_MAP = {
    "Images":      {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp", ".svg", ".ico", ".heic"},
    "Documents":   {".pdf", ".doc", ".docx", ".txt", ".xls", ".xlsx",
                    ".ppt", ".pptx", ".csv", ".odt", ".ods", ".odp"},
    "Videos":      {".mp4", ".avi", ".mkv", ".mov", ".wmv", ".flv", ".webm", ".m4v"},
    "Music":       {".mp3", ".wav", ".flac", ".aac", ".ogg", ".wma", ".m4a"},
    "Archives":    {".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz"},
    "Code":        {".py", ".js", ".ts", ".html", ".css", ".json", ".xml",
                    ".cpp", ".java", ".cs", ".go", ".rs", ".sh", ".php"},
    "Executables": {".exe", ".msi", ".bat", ".cmd", ".sh", ".appimage", ".deb", ".rpm"},
}

_SKIP_EXTENSIONS = {
    "Windows": {".lnk", ".url"},
    "Darwin":  {".webloc"},
    "Linux":   {".desktop"},
}


def organize_desktop(mode: str = "by_type") -> str:
    desktop       = _get_desktop()
    skip_exts     = _SKIP_EXTENSIONS.get(_OS, set())
    moved, skipped = [], []

    for item in desktop.iterdir():
        if item.is_dir() or item.name.startswith("."):
            continue
        if item.suffix.lower() in skip_exts:
            continue

        if mode == "by_date":
            mtime       = datetime.fromtimestamp(item.stat().st_mtime)
            folder_name = mtime.strftime("%Y-%m")
        else:
            ext         = item.suffix.lower()
            folder_name = "Others"
            for folder, exts in FILE_TYPE_MAP.items():
                if ext in exts:
                    folder_name = folder
                    break

        target_dir = desktop / folder_name
        target_dir.mkdir(exist_ok=True)
        new_path = target_dir / item.name

        if new_path.exists():
            skipped.append(item.name)
            continue

        shutil.move(str(item), str(new_path))
        moved.append(f"{item.name} → {folder_name}/")

    result = f"Desktop organized ({mode}): {len(moved)} files moved."
    if moved:
        result += "\n" + "\n".join(moved[:8])
        if len(moved) > 8:
            result += f"\n... and {len(moved) - 8} more."
    if skipped:
        result += f"\n{len(skipped)} file(s) skipped (name conflict)."
    return result


def list_desktop() -> str:
    desktop = _get_desktop()
    items   = []
    for item in sorted(desktop.iterdir()):
        if item.name.startswith("."):
            continue
        if item.is_dir():
            try:
                count = len(list(item.iterdir()))
            except PermissionError:
                count = "?"
            items.append(f"📁 {item.name}/ ({count} items)")
        else:
            size     = item.stat().st_size
            size_str = (
                f"{size / 1024:.1f} KB" if size < 1024 * 1024
                else f"{size / 1024 / 1024:.1f} MB"
            )
            items.append(f"📄 {item.name} ({size_str})")

    if not items:
        return "Desktop is empty."
    return f"Desktop ({len(items)} items):\n" + "\n".join(items)


def clean_desktop() -> str:
    desktop     = _get_desktop()
    skip_exts   = _SKIP_EXTENSIONS.get(_OS, set())
    today       = datetime.now().strftime("%Y-%m-%d")
    archive_dir = desktop / f"Desktop Archive {today}"
    archive_dir.mkdir(exist_ok=True)

    moved = 0
    for item in desktop.iterdir():
        if item.is_dir() or item.name.startswith("."):
            continue
        if item.suffix.lower() in skip_exts:
            continue
        new_path = archive_dir / item.name
        if not new_path.exists():
            shutil.move(str(item), str(new_path))
            moved += 1

    return f"Desktop cleaned: {moved} files archived to '{archive_dir.name}'."


def get_desktop_stats() -> str:
    desktop    = _get_desktop()
    files      = [i for i in desktop.iterdir() if i.is_file()]
    folders    = [i for i in desktop.iterdir() if i.is_dir()]
    total_size = sum(f.stat().st_size for f in files if f.exists())
    size_str   = (
        f"{total_size / 1024:.1f} KB" if total_size < 1024 * 1024
        else f"{total_size / 1024 / 1024:.1f} MB"
    )
    return (
        f"Desktop stats ({_OS}):\n"
        f"  Files   : {len(files)}\n"
        f"  Folders : {len(folders)}\n"
        f"  Size    : {size_str}\n"
        f"  Path    : {desktop}"
    )

def desktop_control(
    parameters: dict = None,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    """
    parameters:
        action : wallpaper | wallpaper_url | current_wallpaper |
                 organize  | clean | list | stats |
                 task (AI-powered)
        path   : image path for 'wallpaper'
        url    : image URL for 'wallpaper_url'
        mode   : 'by_type' or 'by_date' for 'organize'
        task   : natural language description for AI-powered actions
    """
    params = parameters or {}
    action = params.get("action", "").lower().strip()
    task   = params.get("task", "").strip()
    confirmed = params.get("confirmed", False)

    if player:
        player.write_log(f"[desktop] {action or task[:40]}")

    try:
        if action == "wallpaper":
            path = params.get("path", "")
            return set_wallpaper(path) if path else "No image path provided."

        elif action == "wallpaper_url":
            url = params.get("url", "")
            return set_wallpaper_from_url(url) if url else "No URL provided."

        elif action == "current_wallpaper":
            return get_current_wallpaper()

        elif action == "organize":
            from actions.confirmation import require_confirmation
            mode = params.get("mode", "by_type")
            if mode not in {"by_type", "by_date"}:
                return "Unsupported desktop organization mode."
            confirmation = require_confirmation(
                "desktop_control",
                {"action": "organize", "mode": mode},
                confirmed,
            )
            if confirmation:
                return confirmation
            return organize_desktop(mode)

        elif action == "clean":
            from actions.confirmation import require_confirmation
            confirmation = require_confirmation(
                "desktop_control", {"action": "clean"}, confirmed
            )
            if confirmation:
                return confirmation
            return clean_desktop()

        elif action == "list":
            return list_desktop()

        elif action == "stats":
            return get_desktop_stats()

        elif action == "task" or task or action:
            actual_task = task or params.get("description", "")
            if not actual_task and action != "task":
                actual_task = action
            if not actual_task:
                return "Please describe what you want to do on the desktop."

            print(f"[Desktop] Planning structured actions: {actual_task}")
            if player:
                player.write_log("[Desktop] Planning structured actions...")

            try:
                operations = _validate_desktop_operation_plan(
                    _ask_gemini_for_desktop_action(actual_task),
                    task=actual_task,
                )
            except ValueError as e:
                return f"Desktop task rejected: {e}"
            return _execute_desktop_operations(
                operations, player=player, confirmed=confirmed
            )

        return "No action or task specified."

    except Exception as e:
        print(f"[Desktop] Error: {e}")
        return f"Desktop control error: {e}"