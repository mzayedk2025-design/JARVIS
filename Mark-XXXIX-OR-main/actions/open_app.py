# actions/open_app.py
# MARK XXV — Cross-Platform App Launcher

import time
import os
import re
import subprocess
import platform
import shutil

try:
    import psutil
    _PSUTIL = True
except ImportError:
    _PSUTIL = False

_APP_ALIASES = {
    "whatsapp":           {"Windows": "WhatsApp",               "Darwin": "WhatsApp",            "Linux": "whatsapp"},
    "chrome":             {"Windows": "chrome",                 "Darwin": "Google Chrome",       "Linux": "google-chrome"},
    "google chrome":      {"Windows": "chrome",                 "Darwin": "Google Chrome",       "Linux": "google-chrome"},
    "firefox":            {"Windows": "firefox",                "Darwin": "Firefox",             "Linux": "firefox"},
    "spotify":            {"Windows": "Spotify",                "Darwin": "Spotify",             "Linux": "spotify"},
    "vscode":             {"Windows": "code",                   "Darwin": "Visual Studio Code",  "Linux": "code"},
    "visual studio code": {"Windows": "code",                   "Darwin": "Visual Studio Code",  "Linux": "code"},
    "discord":            {"Windows": "Discord",                "Darwin": "Discord",             "Linux": "discord"},
    "telegram":           {"Windows": "Telegram",               "Darwin": "Telegram",            "Linux": "telegram"},
    "instagram":          {"Windows": "Instagram",              "Darwin": "Instagram",           "Linux": "instagram"},
    "tiktok":             {"Windows": "TikTok",                 "Darwin": "TikTok",              "Linux": "tiktok"},
    "notepad":            {"Windows": "notepad.exe",            "Darwin": "TextEdit",            "Linux": "gedit"},
    "calculator":         {"Windows": "calc.exe",               "Darwin": "Calculator",          "Linux": "gnome-calculator"},
    "terminal":           {"Windows": "cmd.exe",                "Darwin": "Terminal",            "Linux": "gnome-terminal"},
    "cmd":                {"Windows": "cmd.exe",                "Darwin": "Terminal",            "Linux": "bash"},
    "explorer":           {"Windows": "explorer.exe",           "Darwin": "Finder",              "Linux": "nautilus"},
    "file explorer":      {"Windows": "explorer.exe",           "Darwin": "Finder",              "Linux": "nautilus"},
    "paint":              {"Windows": "mspaint.exe",            "Darwin": "Preview",             "Linux": "gimp"},
    "word":               {"Windows": "winword",                "Darwin": "Microsoft Word",      "Linux": "libreoffice --writer"},
    "excel":              {"Windows": "excel",                  "Darwin": "Microsoft Excel",     "Linux": "libreoffice --calc"},
    "powerpoint":         {"Windows": "powerpnt",               "Darwin": "Microsoft PowerPoint","Linux": "libreoffice --impress"},
    "vlc":                {"Windows": "vlc",                    "Darwin": "VLC",                 "Linux": "vlc"},
    "zoom":               {"Windows": "Zoom",                   "Darwin": "zoom.us",             "Linux": "zoom"},
    "slack":              {"Windows": "Slack",                  "Darwin": "Slack",               "Linux": "slack"},
    "steam":              {"Windows": "steam",                  "Darwin": "Steam",               "Linux": "steam"},
    "task manager":       {"Windows": "taskmgr.exe",            "Darwin": "Activity Monitor",    "Linux": "gnome-system-monitor"},
    "settings":           {"Windows": "ms-settings:",           "Darwin": "System Preferences",  "Linux": "gnome-control-center"},
    "powershell":         {"Windows": "powershell.exe",         "Darwin": "Terminal",            "Linux": "bash"},
    "edge":               {"Windows": "msedge",                 "Darwin": "Microsoft Edge",      "Linux": "microsoft-edge"},
    "brave":              {"Windows": "brave",                  "Darwin": "Brave Browser",       "Linux": "brave-browser"},
    "obsidian":           {"Windows": "Obsidian",               "Darwin": "Obsidian",            "Linux": "obsidian"},
    "notion":             {"Windows": "Notion",                 "Darwin": "Notion",              "Linux": "notion"},
    "blender":            {"Windows": "blender",                "Darwin": "Blender",             "Linux": "blender"},
    "capcut":             {"Windows": "CapCut",                 "Darwin": "CapCut",              "Linux": "capcut"},
    "postman":            {"Windows": "Postman",                "Darwin": "Postman",             "Linux": "postman"},
    "figma":              {"Windows": "Figma",                  "Darwin": "Figma",               "Linux": "figma"},
}


def _normalize(raw: str) -> str:
    system = platform.system()
    key    = raw.lower().strip()
    if key in _APP_ALIASES:
        return _APP_ALIASES[key].get(system, raw)
    for alias_key, os_map in _APP_ALIASES.items():
        if alias_key in key or key in alias_key:
            return os_map.get(system, raw)
    return raw


def _is_running(app_name: str) -> bool:
    if not _PSUTIL:
        return True
    app_lower = app_name.lower().replace(" ", "").replace(".exe", "")
    try:
        for proc in psutil.process_iter(["name"]):
            try:
                proc_name = proc.info["name"].lower().replace(" ", "").replace(".exe", "")
                if app_lower in proc_name or proc_name in app_lower:
                    return True
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
    except Exception:
        pass
    return False


def _find_chrome_executable() -> str | None:
    if platform.system() != "Windows":
        return shutil.which("google-chrome") or shutil.which("chrome")

    candidates = []
    try:
        import winreg

        app_path = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe"
        registry_views = [winreg.KEY_READ]
        for view_name in ("KEY_WOW64_64KEY", "KEY_WOW64_32KEY"):
            view = getattr(winreg, view_name, 0)
            if view:
                registry_views.append(winreg.KEY_READ | view)

        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            for access in registry_views:
                try:
                    with winreg.OpenKey(hive, app_path, 0, access) as key:
                        value = winreg.QueryValue(key, None)
                    match = re.search(
                        r'"([^"]*chrome\.exe)"|([^\s"]*chrome\.exe)',
                        str(value),
                        flags=re.IGNORECASE,
                    )
                    if match:
                        candidates.append(match.group(1) or match.group(2))
                except OSError:
                    continue
    except ImportError:
        pass

    local_app_data = os.environ.get("LOCALAPPDATA")
    program_files = os.environ.get("PROGRAMFILES")
    program_files_x86 = os.environ.get("PROGRAMFILES(X86)")
    program_files_wow = os.environ.get("PROGRAMW6432")
    for base in (local_app_data, program_files, program_files_x86, program_files_wow):
        if base:
            candidates.append(
                os.path.join(base, "Google", "Chrome", "Application", "chrome.exe")
            )

    candidates.extend((shutil.which("chrome.exe"), shutil.which("chrome")))
    for candidate in candidates:
        if candidate:
            expanded = os.path.expandvars(os.path.expanduser(candidate.strip().strip('"')))
            if os.path.isfile(expanded):
                print(f"[open_app] Chrome executable found: {expanded}")
                return expanded
    return None


def _launch_windows(app_name: str) -> bool:
    try:
        if app_name.lower().startswith("ms-settings:"):
            os.startfile(app_name)
        elif app_name.casefold() in {"chrome", "chrome.exe", "google chrome"}:
            executable = _find_chrome_executable()
            if not executable:
                print("[open_app] Chrome executable was not found in registry, PATH, or standard install locations.")
                return False
            subprocess.Popen(
                [executable],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        else:
            subprocess.Popen(
                [app_name],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        return True
    except Exception as e:
        print(f"[open_app] Direct Windows launch unavailable: {e}")
        return False


def _search_windows_app(app_name: str) -> bool:
    """Find a registered Start-menu application and launch it by its AppUserModelID."""
    safe_name = app_name.replace("'", "''")
    script = f"""
$query = '{safe_name}'
$apps = Get-StartApps
$app = $apps | Where-Object {{ $_.Name -ieq $query }} | Select-Object -First 1
if (-not $app) {{
    $app = $apps | Where-Object {{ $_.Name -like "$query*" }} | Select-Object -First 1
}}
if (-not $app) {{
    $app = $apps | Where-Object {{ $_.Name -like "*$query*" }} | Select-Object -First 1
}}
if ($app) {{
    Start-Process -FilePath explorer.exe -ArgumentList ('shell:AppsFolder\\' + $app.AppID) -ErrorAction Stop
    exit 0
}}
exit 1
"""
    try:
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            text=True,
            timeout=15,
        )
        return result.returncode == 0
    except (OSError, subprocess.SubprocessError) as e:
        print(f"[open_app] Windows app search failed: {e}")
        return False


def _windows_app_window(app_name: str, normalized: str) -> tuple[str, object] | None:
    expected = {app_name, normalized}
    for alias, os_map in _APP_ALIASES.items():
        if os_map.get("Windows", "").casefold() == normalized.casefold():
            expected.add(alias)
    expected = {
        re.sub(r"[^a-z0-9]", "", candidate.casefold())
        for candidate in expected
        if candidate
    }

    try:
        import win32gui
        import win32process

        found = []

        def collect(hwnd, _):
            try:
                if not win32gui.IsWindowVisible(hwnd):
                    return True
                title = win32gui.GetWindowText(hwnd).strip()
                _, pid = win32process.GetWindowThreadProcessId(hwnd)
                process_name = ""
                if _PSUTIL:
                    try:
                        process_name = psutil.Process(pid).name().casefold()
                    except (psutil.NoSuchProcess, psutil.AccessDenied):
                        pass
                title_key = re.sub(r"[^a-z0-9]", "", title.casefold())
                process_key = re.sub(r"[^a-z0-9]", "", process_name.replace(".exe", ""))
                if any(
                    len(candidate) >= 3
                    and (candidate in title_key or candidate in process_key)
                    for candidate in expected
                ):
                    found.append((title or process_name or app_name, hwnd))
            except Exception:
                pass
            return True

        win32gui.EnumWindows(collect, None)
        if found:
            return found[0]
    except Exception as e:
        print(f"[open_app] Native window check unavailable: {e}")

    try:
        import pygetwindow
        for window in pygetwindow.getAllWindows():
            title = window.title.strip()
            title_key = re.sub(r"[^a-z0-9]", "", title.casefold())
            if title and any(
                len(candidate) >= 3 and candidate in title_key
                for candidate in expected
            ):
                return title, window
    except ImportError:
        pass

    return None


def _wait_for_windows_app(app_name: str, normalized: str, timeout: float = 15.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        window = _windows_app_window(app_name, normalized)
        if window:
            return window
        time.sleep(0.25)
    return None


def _activate_windows_app(window) -> None:
    _, handle = window
    try:
        import win32gui
        win32gui.SetForegroundWindow(handle)
    except (ImportError, Exception):
        try:
            handle.activate()
        except Exception:
            pass

def _launch_macos(app_name: str) -> bool:
    try:
        result = subprocess.run(["open", "-a", app_name], capture_output=True, timeout=8)
        if result.returncode == 0:
            time.sleep(1.0)
            return True
    except Exception:
        pass

    try:
        result = subprocess.run(["open", "-a", f"{app_name}.app"], capture_output=True, timeout=8)
        if result.returncode == 0:
            time.sleep(1.0)
            return True
    except Exception:
        pass

    try:
        import pyautogui
        pyautogui.hotkey("command", "space")
        time.sleep(0.6)
        pyautogui.write(app_name, interval=0.05)
        time.sleep(0.8)
        pyautogui.press("enter")
        time.sleep(1.5)
        return True
    except Exception as e:
        print(f"[open_app] ⚠️ macOS Spotlight failed: {e}")
        return False



def _launch_linux(app_name: str) -> bool:
    binary = (
        shutil.which(app_name) or
        shutil.which(app_name.lower()) or
        shutil.which(app_name.lower().replace(" ", "-"))
    )
    if binary:
        try:
            subprocess.Popen([binary], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(1.0)
            return True
        except Exception:
            pass

    try:
        subprocess.run(["xdg-open", app_name], capture_output=True, timeout=5)
        return True
    except Exception:
        pass

    try:
        desktop_name = app_name.lower().replace(" ", "-")
        subprocess.run(["gtk-launch", desktop_name], capture_output=True, timeout=5)
        return True
    except Exception:
        pass

    return False


_OS_LAUNCHERS = {
    "Windows": _launch_windows,
    "Darwin":  _launch_macos,
    "Linux":   _launch_linux,
}


def _open_app_dispatch(
    parameters=None,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    app_name = (parameters or {}).get("app_name", "").strip()

    if not app_name:
        return "Please specify which application to open, sir."

    system   = platform.system()
    launcher = _OS_LAUNCHERS.get(system)

    if launcher is None:
        return f"Unsupported OS: {system}"

    normalized = _normalize(app_name)
    print(f"[open_app] 🚀 Launching: {app_name} → {normalized} ({system})")

    if player:
        player.write_log(f"[open_app] {app_name}")

    try:
        if system == "Windows":
            existing = _windows_app_window(app_name, normalized)
            if existing:
                _activate_windows_app(existing)
                return f"Opened {app_name}; its window was already running."

        success = launcher(normalized)

        if system == "Windows":
            window = _wait_for_windows_app(app_name, normalized, timeout=8.0) if success else None
            if window:
                _activate_windows_app(window)
                return f"Opened {app_name} successfully; window verified."

            searched = _search_windows_app(app_name)
            if searched:
                window = _wait_for_windows_app(app_name, normalized, timeout=15.0)
                if window:
                    _activate_windows_app(window)
                    return f"Opened {app_name} through Windows app search; window verified."

            return (
                f"I could not verify a window for {app_name}. "
                "It may not be installed or may have failed to start."
            )

        if success:
            return f"Opened {app_name} successfully, sir."

        if normalized != app_name:
            success = launcher(app_name)
            if success:
                return f"Opened {app_name} successfully, sir."

        return f"I could not open {app_name}; it may not be installed."

    except Exception as e:
        print(f"[open_app] ❌ {e}")
        return f"Failed to open {app_name}, sir: {e}"


def open_app(
    parameters=None,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    result = _open_app_dispatch(
        parameters=parameters,
        response=response,
        player=player,
        session_memory=session_memory,
    )
    if isinstance(result, str) and result.casefold().startswith("opened "):
        from actions.window_context import capture_foreground_window, record_action
        record_action(
            "open_app",
            {"app_name": (parameters or {}).get("app_name", "")},
            capture_foreground_window(),
        )
    return result