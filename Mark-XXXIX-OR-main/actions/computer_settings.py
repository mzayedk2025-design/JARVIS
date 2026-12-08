#computer_settings.py
import json
import re
import sys
import time
import subprocess
import platform
from pathlib import Path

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

_OS = platform.system()  # "Windows" | "Darwin" | "Linux"


def _get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent

def _get_macos_wifi_interface() -> str:
    try:
        result = subprocess.run(
            ["networksetup", "-listallhardwareports"],
            capture_output=True, text=True, timeout=5
        )
        lines = result.stdout.splitlines()
        for i, line in enumerate(lines):
            if "Wi-Fi" in line or "AirPort" in line:
                for j in range(i, min(i + 4, len(lines))):
                    if lines[j].startswith("Device:"):
                        return lines[j].split(":", 1)[1].strip()
    except Exception:
        pass
    return "en0" 

def volume_up():
    if _OS == "Windows":
        current = _windows_audio_control("get")["volume"]
        return _windows_audio_control("set", min(100, current + 10))
    elif _OS == "Darwin":
        subprocess.run(["osascript", "-e",
            "set volume output volume (output volume of (get volume settings) + 10)"],
            capture_output=True)
    else:
        subprocess.run(["pactl", "set-sink-volume", "@DEFAULT_SINK@", "+10%"],
            capture_output=True)

def volume_down():
    if _OS == "Windows":
        current = _windows_audio_control("get")["volume"]
        return _windows_audio_control("set", max(0, current - 10))
    elif _OS == "Darwin":
        subprocess.run(["osascript", "-e",
            "set volume output volume (output volume of (get volume settings) - 10)"],
            capture_output=True)
    else:
        subprocess.run(["pactl", "set-sink-volume", "@DEFAULT_SINK@", "-10%"],
            capture_output=True)

def volume_mute():
    if _OS == "Windows":
        return _windows_audio_control("mute", True)
    elif _OS == "Darwin":
        subprocess.run(["osascript", "-e", "set volume with output muted"],
            capture_output=True)
    else:
        subprocess.run(["pactl", "set-sink-mute", "@DEFAULT_SINK@", "toggle"],
            capture_output=True)

def volume_set(value: int):
    value = max(0, min(100, int(value)))
    if _OS == "Windows":
        return _windows_audio_control("set", value)
    elif _OS == "Darwin":
        subprocess.run(["osascript", "-e", f"set volume output volume {value}"],
            capture_output=True)
        return
    else:
        subprocess.run(["pactl", "set-sink-volume", "@DEFAULT_SINK@", f"{value}%"],
            capture_output=True)
        return


def _windows_audio_endpoint(capture: bool = False):
    from ctypes import POINTER, cast
    from comtypes import CLSCTX_ALL
    from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

    device = (
        AudioUtilities.GetMicrophone()
        if capture else AudioUtilities.GetSpeakers()
    )
    if device is None:
        kind = "microphone" if capture else "speaker"
        raise RuntimeError(f"No default Windows {kind} audio endpoint is available.")
    endpoint_volume = getattr(device, "EndpointVolume", None)
    if endpoint_volume is not None:
        return endpoint_volume
    interface = device.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
    return cast(interface, POINTER(IAudioEndpointVolume))


def _windows_audio_control(operation: str, value=None, capture: bool = False):
    """Control and verify the default Windows Core Audio endpoint."""
    import comtypes

    comtypes.CoInitialize()
    try:
        endpoint = _windows_audio_endpoint(capture)
        if operation == "get":
            return {
                "volume": round(endpoint.GetMasterVolumeLevelScalar() * 100),
                "muted": bool(endpoint.GetMute()),
            }
        if operation == "set":
            target = max(0, min(100, int(value)))
            endpoint.SetMasterVolumeLevelScalar(target / 100.0, None)
            actual = round(endpoint.GetMasterVolumeLevelScalar() * 100)
            if actual != target:
                raise RuntimeError(
                    f"Windows audio volume verification failed: requested {target}%, "
                    f"read back {actual}%."
                )
            return {"volume": actual, "muted": bool(endpoint.GetMute())}
        if operation == "mute":
            target = bool(value)
            endpoint.SetMute(1 if target else 0, None)
            actual = bool(endpoint.GetMute())
            if actual != target:
                raise RuntimeError(
                    f"Windows audio mute verification failed: requested "
                    f"{'muted' if target else 'unmuted'}, read back "
                    f"{'muted' if actual else 'unmuted'}."
                )
            return {"volume": round(endpoint.GetMasterVolumeLevelScalar() * 100),
                    "muted": actual}
        raise ValueError(f"Unknown Windows audio operation: {operation}")
    finally:
        comtypes.CoUninitialize()


def _windows_brightness(mode: str = "get", value: int = 0) -> dict:
    """Read or set brightness through the Windows monitor WMI interface."""
    script = r"""
$ErrorActionPreference = 'Stop'
try {
    $monitors = @(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness)
    if ($monitors.Count -eq 0) {
        @{ supported = $false; brightness = $null } | ConvertTo-Json -Compress
        exit 0
    }
    $monitor = $monitors[0]
    $current = [int]$monitor.CurrentBrightness
    $previous = $current
    if ($Mode -ne 'get') {
        if ($Mode -eq 'up') { $target = [Math]::Min(100, $current + $Value) }
        elseif ($Mode -eq 'down') { $target = [Math]::Max(0, $current - $Value) }
        else { $target = [Math]::Max(0, [Math]::Min(100, $Value)) }
        $method = Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods |
            Where-Object { $_.InstanceName -eq $monitor.InstanceName } |
            Select-Object -First 1
        if (-not $method) {
            @{ supported = $false; brightness = $current; previous = $previous } |
                ConvertTo-Json -Compress
            exit 0
        }
        $setResult = Invoke-CimMethod -InputObject $method -MethodName WmiSetBrightness `
            -Arguments @{ Timeout = [UInt32]1; Brightness = [Byte]$target }
        if ($setResult -and
            $setResult.PSObject.Properties['ReturnValue'] -and
            $setResult.ReturnValue -ne 0) {
            throw "Brightness interface returned status $($setResult.ReturnValue)."
        }
        for ($attempt = 0; $attempt -lt 5; $attempt++) {
            Start-Sleep -Milliseconds 200
            $updated = Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness |
                Where-Object { $_.InstanceName -eq $monitor.InstanceName } |
                Select-Object -First 1
            $current = [int]$updated.CurrentBrightness
            if ($current -eq $target) { break }
        }
        if ($current -ne $target) {
            throw "Brightness verification failed: requested $target%, read back $current%."
        }
    }
    @{ supported = $true; brightness = $current; previous = $previous } |
        ConvertTo-Json -Compress
} catch {
    @{ supported = $null; brightness = $null; error = $_.Exception.Message } |
        ConvertTo-Json -Compress
    exit 2
}
"""
    command = [
        "powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
        f"$Mode = '{mode}'; $Value = {int(value)}; {script}",
    ]
    result = subprocess.run(
        command, capture_output=True, text=True, timeout=12, check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    output = result.stdout.strip().splitlines()
    if not output:
        raise RuntimeError(
            result.stderr.strip() or "Windows returned no brightness status."
        )
    try:
        status = json.loads(output[-1])
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            f"Could not read Windows brightness status: {output[-1]}"
        ) from exc
    if status.get("supported") is False:
        return status
    if result.returncode or status.get("error"):
        raise RuntimeError(status.get("error") or result.stderr.strip())
    return status

def brightness_up():
    if _OS == "Darwin":
        subprocess.run(["osascript", "-e",
            'tell application "System Events" to key code 144'],
            capture_output=True)
    elif _OS == "Linux":
        if subprocess.run(["which", "brightnessctl"],
                capture_output=True).returncode == 0:
            subprocess.run(["brightnessctl", "set", "+10%"], capture_output=True)
        else:
            subprocess.run(
                'xrandr --output $(xrandr | grep " connected" | head -1 | cut -d " " -f1)'
                ' --brightness $(python3 -c "import subprocess; '
                'b=float(subprocess.check_output([\"xrandr\",\"--verbose\"]).decode()'
                '.split(\"Brightness:\")[1].split()[0]); print(min(1.0,b+0.1))")',
                shell=True, capture_output=True
            )
    else:
        return _windows_brightness("up", 10)

def brightness_down():
    if _OS == "Darwin":
        subprocess.run(["osascript", "-e",
            'tell application "System Events" to key code 145'],
            capture_output=True)
    elif _OS == "Linux":
        if subprocess.run(["which", "brightnessctl"],
                capture_output=True).returncode == 0:
            subprocess.run(["brightnessctl", "set", "10%-"], capture_output=True)
        else:
            subprocess.run(
                'xrandr --output $(xrandr | grep " connected" | head -1 | cut -d " " -f1)'
                ' --brightness $(python3 -c "import subprocess; '
                'b=float(subprocess.check_output([\"xrandr\",\"--verbose\"]).decode()'
                '.split(\"Brightness:\")[1].split()[0]); print(max(0.1,b-0.1))")',
                shell=True, capture_output=True
            )
    else:
        return _windows_brightness("down", 10)

def close_app():
    if _OS == "Darwin": pyautogui.hotkey("command", "q")
    else:               pyautogui.hotkey("alt", "f4")

def close_window():
    if _OS == "Darwin": pyautogui.hotkey("command", "w")
    else:               pyautogui.hotkey("ctrl", "w")

def full_screen():
    if _OS == "Darwin": pyautogui.hotkey("ctrl", "command", "f")
    else:               pyautogui.press("f11")

def minimize_window():
    if _OS == "Darwin": pyautogui.hotkey("command", "m")
    else:               pyautogui.hotkey("win", "down")

def maximize_window():
    if _OS == "Darwin":
        subprocess.run(["osascript", "-e",
            'tell application "System Events" to keystroke "f" '
            'using {control down, command down}'],
            capture_output=True)
    elif _OS == "Windows":
        pyautogui.hotkey("win", "up")
    else:
        try:
            subprocess.run(["wmctrl", "-r", ":ACTIVE:", "-b", "add,maximized_vert,maximized_horz"],
                capture_output=True)
        except Exception:
            pyautogui.hotkey("super", "up")

def snap_left():
    if _OS == "Windows":
        pyautogui.hotkey("win", "left")
    elif _OS == "Linux":
        try:
            subprocess.run(["wmctrl", "-r", ":ACTIVE:", "-e", "0,0,0,960,1080"],
                capture_output=True)
        except Exception:
            pass

def snap_right():
    if _OS == "Windows":
        pyautogui.hotkey("win", "right")
    elif _OS == "Linux":
        try:
            subprocess.run(["wmctrl", "-r", ":ACTIVE:", "-e", "0,960,0,960,1080"],
                capture_output=True)
        except Exception:
            pass

def switch_window():
    if _OS == "Darwin": pyautogui.hotkey("command", "tab")
    else:               pyautogui.hotkey("alt", "tab")

def show_desktop():
    if _OS == "Darwin":   pyautogui.hotkey("fn", "f11")
    elif _OS == "Windows": pyautogui.hotkey("win", "d")
    else:                  pyautogui.hotkey("super", "d")

def open_task_manager():
    if _OS == "Windows":
        pyautogui.hotkey("ctrl", "shift", "esc")
    elif _OS == "Darwin":
        subprocess.Popen(["open", "-a", "Activity Monitor"])
    else:
        for cmd in [["gnome-system-monitor"], ["xfce4-taskmanager"], ["htop"]]:
            if subprocess.run(["which", cmd[0]], capture_output=True).returncode == 0:
                subprocess.Popen(cmd)
                break


def focus_search():
    if _OS == "Darwin": pyautogui.hotkey("command", "l")
    else:               pyautogui.hotkey("ctrl", "l")

def pause_video():      pyautogui.press("space")

def refresh_page():
    if _OS == "Darwin": pyautogui.hotkey("command", "r")
    else:               pyautogui.press("f5")

def close_tab():
    if _OS == "Darwin": pyautogui.hotkey("command", "w")
    else:               pyautogui.hotkey("ctrl", "w")

def new_tab():
    if _OS == "Darwin": pyautogui.hotkey("command", "t")
    else:               pyautogui.hotkey("ctrl", "t")

def next_tab():
    if _OS == "Darwin": pyautogui.hotkey("command", "shift", "bracketright")
    else:               pyautogui.hotkey("ctrl", "tab")

def prev_tab():
    if _OS == "Darwin": pyautogui.hotkey("command", "shift", "bracketleft")
    else:               pyautogui.hotkey("ctrl", "shift", "tab")

def go_back():
    if _OS == "Darwin": pyautogui.hotkey("command", "left")
    else:               pyautogui.hotkey("alt", "left")

def go_forward():
    if _OS == "Darwin": pyautogui.hotkey("command", "right")
    else:               pyautogui.hotkey("alt", "right")

def zoom_in():
    if _OS == "Darwin": pyautogui.hotkey("command", "equal")
    else:               pyautogui.hotkey("ctrl", "equal")

def zoom_out():
    if _OS == "Darwin": pyautogui.hotkey("command", "minus")
    else:               pyautogui.hotkey("ctrl", "minus")

def zoom_reset():
    if _OS == "Darwin": pyautogui.hotkey("command", "0")
    else:               pyautogui.hotkey("ctrl", "0")

def find_on_page():
    if _OS == "Darwin": pyautogui.hotkey("command", "f")
    else:               pyautogui.hotkey("ctrl", "f")

def reload_page_n(n: int):
    for _ in range(max(1, n)):
        refresh_page()
        time.sleep(0.8)


def scroll_up(amount: int = 500):    pyautogui.scroll(amount)
def scroll_down(amount: int = 500):  pyautogui.scroll(-amount)

def scroll_top():
    if _OS == "Darwin": pyautogui.hotkey("command", "up")
    else:               pyautogui.hotkey("ctrl", "home")

def scroll_bottom():
    if _OS == "Darwin": pyautogui.hotkey("command", "down")
    else:               pyautogui.hotkey("ctrl", "end")

def page_up():   pyautogui.press("pageup")
def page_down(): pyautogui.press("pagedown")


def copy():
    if _OS == "Darwin": pyautogui.hotkey("command", "c")
    else:               pyautogui.hotkey("ctrl", "c")

def paste():
    if _OS == "Darwin": pyautogui.hotkey("command", "v")
    else:               pyautogui.hotkey("ctrl", "v")

def cut():
    if _OS == "Darwin": pyautogui.hotkey("command", "x")
    else:               pyautogui.hotkey("ctrl", "x")

def undo():
    from actions.computer_control import computer_control
    return computer_control({"action": "undo"})

def redo():
    if _OS == "Darwin": pyautogui.hotkey("command", "shift", "z")
    else:               pyautogui.hotkey("ctrl", "y")

def select_all():
    if _OS == "Darwin": pyautogui.hotkey("command", "a")
    else:               pyautogui.hotkey("ctrl", "a")

def save_file():
    if _OS == "Darwin": pyautogui.hotkey("command", "s")
    else:               pyautogui.hotkey("ctrl", "s")

def press_enter():   pyautogui.press("enter")
def press_escape():  pyautogui.press("escape")
def press_key(key: str): pyautogui.press(key)

def type_text(text: str, press_enter_after: bool = False):
    if not text:
        return
    if _PYPERCLIP:
        pyperclip.copy(str(text))
        time.sleep(0.15)
        paste()
    else:
        pyautogui.write(str(text), interval=0.03)
    if press_enter_after:
        time.sleep(0.1)
        pyautogui.press("enter")

def take_screenshot():
    if _OS == "Windows":
        pyautogui.hotkey("win", "shift", "s")
    elif _OS == "Darwin":
        pyautogui.hotkey("command", "shift", "3")
    else:
        for cmd in [["scrot"], ["gnome-screenshot"], ["import", "-window", "root", "screenshot.png"]]:
            if subprocess.run(["which", cmd[0]], capture_output=True).returncode == 0:
                subprocess.Popen(cmd)
                return
        pyautogui.hotkey("ctrl", "print_screen")

def lock_screen():
    if _OS == "Windows":
        pyautogui.hotkey("win", "l")
    elif _OS == "Darwin":
        subprocess.run(["pmset", "displaysleepnow"], capture_output=True)
    else:
        for cmd in [
            ["gnome-screensaver-command", "-l"],
            ["xdg-screensaver", "lock"],
            ["loginctl", "lock-session"],
        ]:
            if subprocess.run(["which", cmd[0]], capture_output=True).returncode == 0:
                subprocess.run(cmd, capture_output=True)
                return

def open_system_settings():
    if _OS == "Windows":
        pyautogui.hotkey("win", "i")
    elif _OS == "Darwin":
        subprocess.Popen(["open", "-a", "System Preferences"])
    else:
        for cmd in [["gnome-control-center"], ["xfce4-settings-manager"], ["kcmshell5"]]:
            if subprocess.run(["which", cmd[0]], capture_output=True).returncode == 0:
                subprocess.Popen(cmd)
                return

def open_file_explorer():
    if _OS == "Windows":
        pyautogui.hotkey("win", "e")
    elif _OS == "Darwin":
        subprocess.Popen(["open", str(Path.home())])
    else:
        for cmd in [["nautilus"], ["thunar"], ["dolphin"], ["nemo"]]:
            if subprocess.run(["which", cmd[0]], capture_output=True).returncode == 0:
                subprocess.Popen(cmd)
                return
        subprocess.Popen(["xdg-open", str(Path.home())])

def sleep_display():
    if _OS == "Windows":
        try:
            import ctypes
            ctypes.windll.user32.SendMessageW(0xFFFF, 0x0112, 0xF170, 2)
        except Exception as e:
            print(f"[Settings] sleep_display failed: {e}")
    elif _OS == "Darwin":
        subprocess.run(["pmset", "displaysleepnow"], capture_output=True)
    else:
        subprocess.run(["xset", "dpms", "force", "off"], capture_output=True)

def open_run():
    if _OS == "Windows":
        pyautogui.hotkey("win", "r")

def dark_mode():
    if _OS == "Darwin":
        subprocess.run(["osascript", "-e",
            'tell app "System Events" to tell appearance preferences '
            'to set dark mode to not dark mode'],
            capture_output=True)
    elif _OS == "Windows":
        try:
            import winreg
            key_path = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Themes\Personalize"
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_ALL_ACCESS)
            current, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            winreg.SetValueEx(key, "AppsUseLightTheme", 0, winreg.REG_DWORD, 1 - current)
            winreg.SetValueEx(key, "SystemUsesLightTheme", 0, winreg.REG_DWORD, 1 - current)
            winreg.CloseKey(key)
        except Exception as e:
            print(f"[Settings] dark_mode registry failed: {e}")
    else:
        try:
            result = subprocess.run(
                ["gsettings", "get", "org.gnome.desktop.interface", "color-scheme"],
                capture_output=True, text=True
            )
            current = result.stdout.strip()
            new_scheme = "'default'" if "dark" in current else "'prefer-dark'"
            subprocess.run(
                ["gsettings", "set", "org.gnome.desktop.interface", "color-scheme", new_scheme],
                capture_output=True
            )
        except Exception as e:
            print(f"[Settings] dark_mode Linux failed: {e}")

def toggle_wifi():
    if _OS == "Darwin":
        iface = _get_macos_wifi_interface()
        result = subprocess.run(
            ["networksetup", "-getairportpower", iface],
            capture_output=True, text=True
        )
        state = "off" if "On" in result.stdout else "on"
        subprocess.run(["networksetup", "-setairportpower", iface, state],
            capture_output=True)
    elif _OS == "Windows":
        try:
            subprocess.run(
                ["powershell", "-Command",
                 "$adapter = Get-NetAdapter | Where-Object {$_.PhysicalMediaType -eq 'Native 802.11'};"
                 "if ($adapter.Status -eq 'Up') { Disable-NetAdapter -Name $adapter.Name -Confirm:$false }"
                 "else { Enable-NetAdapter -Name $adapter.Name -Confirm:$false }"],
                capture_output=True, timeout=10
            )
        except Exception as e:
            print(f"[Settings] toggle_wifi Windows failed: {e}")
    else:
        try:
            result = subprocess.run(["nmcli", "radio", "wifi"], capture_output=True, text=True)
            state  = "off" if "enabled" in result.stdout else "on"
            subprocess.run(["nmcli", "radio", "wifi", state], capture_output=True)
        except Exception as e:
            print(f"[Settings] toggle_wifi Linux failed: {e}")

def restart_computer():
    if _OS == "Windows":
        subprocess.run(["shutdown", "/r", "/t", "10"], capture_output=True)
    elif _OS == "Darwin":
        subprocess.run(["osascript", "-e",
            'tell application "System Events" to restart'],
            capture_output=True)
    else:
        subprocess.run(["systemctl", "reboot"], capture_output=True)

def shutdown_computer():
    if _OS == "Windows":
        subprocess.run(["shutdown", "/s", "/t", "10"], capture_output=True)
    elif _OS == "Darwin":
        subprocess.run(["osascript", "-e",
            'tell application "System Events" to shut down'],
            capture_output=True)
    else:
        subprocess.run(["systemctl", "poweroff"], capture_output=True)

ACTION_MAP: dict[str, callable] = {
    "volume_up":           volume_up,
    "volume_down":         volume_down,
    "mute":                volume_mute,
    "unmute":              volume_mute,
    "toggle_mute":         volume_mute,
    "brightness_up":       brightness_up,
    "brightness_down":     brightness_down,
    "sleep_display":       sleep_display,
    "screen_off":          sleep_display,
    "pause_video":         pause_video,
    "play_pause":          pause_video,
    "close_app":           close_app,
    "close_window":        close_window,
    "full_screen":         full_screen,
    "fullscreen":          full_screen,
    "minimize":            minimize_window,
    "maximize":            maximize_window,
    "snap_left":           snap_left,
    "snap_right":          snap_right,
    "switch_window":       switch_window,
    "show_desktop":        show_desktop,
    "task_manager":        open_task_manager,
    "focus_search":        focus_search,
    "refresh_page":        refresh_page,
    "reload":              refresh_page,
    "close_tab":           close_tab,
    "new_tab":             new_tab,
    "next_tab":            next_tab,
    "prev_tab":            prev_tab,
    "go_back":             go_back,
    "go_forward":          go_forward,
    "zoom_in":             zoom_in,
    "zoom_out":            zoom_out,
    "zoom_reset":          zoom_reset,
    "find_on_page":        find_on_page,
    "scroll_up":           scroll_up,
    "scroll_down":         scroll_down,
    "scroll_top":          scroll_top,
    "scroll_bottom":       scroll_bottom,
    "page_up":             page_up,
    "page_down":           page_down,
    "copy":                copy,
    "paste":               paste,
    "cut":                 cut,
    "undo":                undo,
    "redo":                redo,
    "select_all":          select_all,
    "save":                save_file,
    "enter":               press_enter,
    "escape":              press_escape,
    "screenshot":          take_screenshot,
    "lock_screen":         lock_screen,
    "open_settings":       open_system_settings,
    "file_explorer":       open_file_explorer,
    "open_run":            open_run,
    "dark_mode":           dark_mode,
    "toggle_wifi":         toggle_wifi,
    "restart":             restart_computer,
    "shutdown":            shutdown_computer,
}

_DANGEROUS_ACTIONS = {
    "restart", "shutdown", "close_app", "close_window", "close_tab", "cut", "save",
}


def _parse_direct_control(description: str) -> dict | None:
    text = re.sub(r"\s+", " ", (description or "").strip().casefold())
    if not text:
        return None

    is_mic = bool(re.search(r"\bmic(?:rophone)?\b", text))
    setting = "microphone" if is_mic else (
        "brightness" if "brightness" in text else
        "volume" if re.search(r"\bvolume\b|\bsound\b", text) else None
    )
    if not setting:
        return None

    if setting == "microphone":
        if re.search(r"\b(unmute|enable|activate)\b", text):
            return {"action": "microphone_unmute", "value": None}
        if re.search(r"\b(mute|disable)\b", text):
            return {"action": "microphone_mute", "value": None}
        if re.search(r"\b(status|muted|mute state|check|current)\b", text):
            return {"action": "microphone_get", "value": None}
        return None

    if setting == "volume" and re.search(r"\b(unmute|sound on)\b", text):
        return {"action": "volume_unmute", "value": None}
    if setting == "volume" and re.search(r"\b(mute|silence|sound off)\b", text):
        return {"action": "volume_mute", "value": None}
    if re.search(r"\b(max(?:imum)?|full)\b", text):
        return {"action": f"{setting}_set", "value": 100}
    if re.search(r"\b(min(?:imum)?|zero)\b", text):
        return {"action": f"{setting}_set", "value": 0}
    if setting == "volume" and re.search(r"\b(current|what|check|status)\b", text):
        return {"action": "volume_get", "value": None}

    number = re.search(r"\b(?:to|at|by)?\s*(\d{1,3})\s*%?", text)
    if number:
        amount = max(0, min(100, int(number.group(1))))
        if re.search(r"\b(increase|raise|up|higher|louder)\b", text):
            return {"action": f"{setting}_up", "value": amount}
        if re.search(r"\b(decrease|lower|down|reduce|quieter)\b", text):
            return {"action": f"{setting}_down", "value": amount}
        return {"action": f"{setting}_set", "value": amount}
    if re.search(r"\b(increase|raise|up|higher|brighter|louder)\b", text):
        return {"action": f"{setting}_up", "value": 10}
    if re.search(r"\b(decrease|lower|down|reduce|dimmer|quieter)\b", text):
        return {"action": f"{setting}_down", "value": 10}
    return None


def _coerce_percent(value) -> int:
    if isinstance(value, str):
        normalized = value.strip().casefold().rstrip("%").strip()
        if normalized in {"max", "maximum", "full"}:
            return 100
        if normalized in {"min", "minimum", "zero"}:
            return 0
        match = re.fullmatch(r"(\d{1,3})(?:\s*percent)?", normalized)
        if not match:
            raise ValueError(f"Expected a percentage from 0 to 100, got {value!r}.")
        value = match.group(1)
    return max(0, min(100, int(value)))


def _run_direct_control(action: str, value=None) -> str:
    if action.startswith("brightness_"):
        if _OS != "Windows":
            raise RuntimeError("Direct verified brightness control is currently available only on Windows.")
        if action == "brightness_get":
            status = _windows_brightness("get")
        else:
            mode = {
                "brightness_up": "up",
                "brightness_down": "down",
                "brightness_set": "set",
            }[action]
            amount = (
                _coerce_percent(value)
                if action == "brightness_set"
                else (10 if value is None else _coerce_percent(value))
            )
            status = _windows_brightness(mode, amount)
        if status.get("supported") is False:
            return (
                "Brightness control is not exposed by this display through Windows. "
                "This is common with external monitors; use the monitor's physical controls."
            )
        current = status["brightness"]
        if action == "brightness_get":
            return f"Current display brightness is {current}% (verified)."
        requested = 10 if value is None else _coerce_percent(value)
        previous = status.get("previous")
        if action == "brightness_set" and previous == current:
            return f"Display brightness was already {current}%; no change was needed (verified)."
        if action == "brightness_up" and previous == current == 100:
            return "Display brightness is already at maximum (100%); no change was needed."
        if action == "brightness_down" and previous == current == 0:
            return "Display brightness is already at minimum (0%); no change was needed."
        if action in {"brightness_up", "brightness_down"} and previous is not None:
            actual_change = abs(current - previous)
            operation = (
                f"increased by {actual_change}%"
                if action == "brightness_up"
                else f"decreased by {actual_change}%"
            )
            if actual_change < requested:
                operation += f" (requested {requested}%; capped at the display limit)"
            return f"Display brightness {operation}; verified at {current}%."
        operation = {
            "brightness_up": f"increased by {requested}%",
            "brightness_down": f"decreased by {requested}%",
            "brightness_set": f"set to {requested}%",
        }[action]
        return f"Display brightness {operation}; verified at {current}%."

    if action.startswith("volume_"):
        if _OS != "Windows":
            raise RuntimeError("Direct verified master-volume control is currently available only on Windows.")
        if action == "volume_get":
            status = _windows_audio_control("get")
            return (
                f"Current master volume is {status['volume']}% "
                f"({'muted' if status['muted'] else 'unmuted'}; verified)."
            )
        if action == "volume_toggle_mute":
            current = _windows_audio_control("get")
            status = _windows_audio_control("mute", not current["muted"])
            return (
                f"Master volume is {'muted' if status['muted'] else 'unmuted'} "
                f"at {status['volume']}% (verified)."
            )
        if action in {"volume_mute", "volume_unmute"}:
            status = _windows_audio_control(
                "mute", action == "volume_mute"
            )
            return (
                f"Master volume is {'muted' if status['muted'] else 'unmuted'} "
                f"at {status['volume']}% (verified)."
            )
        if action in {"volume_up", "volume_down"}:
            current = _windows_audio_control("get")["volume"]
            amount = 10 if value is None else _coerce_percent(value)
            target = current + amount if action == "volume_up" else current - amount
            target = max(0, min(100, target))
            if target == current:
                limit = "maximum (100%)" if action == "volume_up" else "minimum (0%)"
                return f"Master volume is already at {limit}; no change was needed."
        else:
            if value is None:
                raise ValueError("A target percentage is required for volume_set.")
            target = _coerce_percent(value)
        status = _windows_audio_control("set", target)
        return (
            f"Master volume set to {status['volume']}% "
            f"({'muted' if status['muted'] else 'unmuted'}; verified)."
        )

    if action.startswith("microphone_"):
        if _OS != "Windows":
            raise RuntimeError("Windows microphone endpoint controls are available only on Windows.")
        if action == "microphone_get":
            status = _windows_audio_control("get", capture=True)
        else:
            status = _windows_audio_control(
                "mute", action == "microphone_mute", capture=True
            )
        state = "muted" if status["muted"] else "unmuted"
        return (
            f"Windows microphone endpoint is {state} (verified). "
            "JARVIS internal capture pause and Gemini Live streaming were not changed."
        )
    raise ValueError(f"Unknown direct system-control action: {action}")


def _detect_action(description: str) -> dict:
    direct = _parse_direct_control(description)
    if direct:
        return direct
    from or_client import client

    available = ", ".join(sorted(ACTION_MAP.keys())) + \
                ", volume_set, type_text, press_key, reload_n"

    prompt = f"""You are an intent detector for a computer control assistant.
The user issued a command (possibly in any language): "{description}"
Available actions: {available}
Return ONLY a valid JSON object: {{"action": "action_name", "value": null_or_value}}
Rules:
- For volume_set: value is an integer 0-100.
- For type_text: value is the exact text to type.
- For press_key: value is the key name (e.g. "f5", "tab", "enter").
- For reload_n: value is an integer.
- Return ONLY the JSON, no explanation, no markdown."""

    try:
        raw  = client.chat_json(prompt, system="Return only valid JSON. No extra text.")
        return raw
    except Exception as e:
        print(f"[Settings] Intent detection failed: {e}")
        return {"action": description.lower().replace(" ", "_"), "value": None}
    
def _computer_settings_dispatch(
    parameters: dict = None,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    params      = parameters or {}
    raw_action  = params.get("action", "").strip()
    description = params.get("description", "").strip()
    value       = params.get("value", None)

    if not raw_action and description:
        detected   = _detect_action(description)
        raw_action = detected.get("action", "")
        if value is None:
            value = detected.get("value")

    action = raw_action.lower().strip().replace(" ", "_").replace("-", "_")
    parsed = _parse_direct_control(description)
    if parsed and (
        action in {"", "brightness", "volume", "microphone", "mic"}
        or action not in {
            "brightness_up", "brightness_down", "brightness_set", "brightness_get",
            "volume_up", "volume_down", "volume_set", "volume_get", "volume_mute",
            "volume_unmute", "microphone_get", "microphone_mute", "microphone_unmute",
        }
    ):
        action = parsed["action"]
        if value is None:
            value = parsed["value"]

    aliases = {
        "mute": "volume_mute",
        "unmute": "volume_unmute",
        "toggle_mute": "volume_toggle_mute",
        "get_volume": "volume_get",
        "get_brightness": "brightness_get",
        "increase_brightness": "brightness_up",
        "decrease_brightness": "brightness_down",
        "set_brightness": "brightness_set",
        "brightness": "brightness_get",
        "volume": "volume_get",
        "increase_volume": "volume_up",
        "decrease_volume": "volume_down",
        "set_volume": "volume_set",
        "mute_microphone": "microphone_mute",
        "unmute_microphone": "microphone_unmute",
        "microphone_status": "microphone_get",
        "mic_status": "microphone_get",
    }
    action = aliases.get(action, action)

    if not action:
        return "No action could be determined."

    print(f"[Settings] Action: {action}  Value: {value}  OS: {_OS}")
    if player:
        player.write_log(f"[Settings] {action}")

    if action in _DANGEROUS_ACTIONS:
        from actions.confirmation import require_confirmation
        confirmation = require_confirmation(
            "computer_settings",
            {"action": action, "value": value},
            params.get("confirmed", False),
        )
        if confirmation:
            return confirmation

    from actions.computer_control import _require_shell_input_confirmation
    confirmation = _require_shell_input_confirmation(
        action,
        {**params, "action": action, "value": value},
        params.get("confirmed", False),
    )
    if confirmation:
        return confirmation

    if action.startswith(("brightness_", "volume_", "microphone_")) and _OS == "Windows":
        try:
            result = _run_direct_control(action, value)
            print(f"[Settings] Verified {action}: {result}")
            return result
        except Exception as e:
            print(f"[Settings] Direct control failed ({action}): {e}")
            return f"Could not complete {action.replace('_', ' ')}: {e}"

    if action.startswith(("brightness_", "volume_", "microphone_")):
        legacy_action = {
            "volume_unmute": "unmute",
            "volume_toggle_mute": "toggle_mute",
        }.get(action, action)
        if action == "volume_set":
            pass
        elif legacy_action in ACTION_MAP:
            try:
                ACTION_MAP[legacy_action]()
                return f"Done: {action} (verified endpoint status is unavailable on this platform)."
            except Exception as e:
                return f"Action failed ({action}): {e}"
        else:
            return f"{action.replace('_', ' ').capitalize()} is only supported through Windows endpoints."

    if not _PYAUTOGUI:
        return "pyautogui is not installed. Run: pip install pyautogui"

    if action == "volume_set":
        try:
            volume_set(int(value or 50))
            return f"Volume set to {value}%."
        except Exception as e:
            return f"Could not set volume: {e}"

    if action in ("type_text", "write_on_screen", "type", "write"):
        text = str(value or params.get("text", "")).strip()
        if not text:
            return "No text provided to type."
        enter_after = str(params.get("press_enter", "false")).lower() in ("true", "1", "yes")
        type_text(text, press_enter_after=enter_after)
        return f"Typed: {text[:80]}"

    if action == "press_key":
        key = str(value or params.get("key", "")).strip()
        if not key:
            return "No key specified."
        press_key(key)
        return f"Pressed: {key}"

    if action in ("reload_n", "refresh_n", "reload_page_n"):
        try:
            reload_page_n(int(value or 1))
            return f"Reloaded {value or 1} time(s)."
        except Exception as e:
            return f"Reload failed: {e}"

    if action == "scroll_up":
        scroll_up(int(value or 500))
        return "Scrolled up."

    if action == "scroll_down":
        scroll_down(int(value or 500))
        return "Scrolled down."

    func = ACTION_MAP.get(action)
    if not func:
        return f"Unknown action: '{raw_action}'."

    if action == "undo":
        return undo()

    try:
        func()
        return f"Done: {action}."
    except Exception as e:
        print(f"[Settings] Action failed ({action}): {e}")
        return f"Action failed ({action}): {e}"


def computer_settings(
    parameters: dict = None,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    from actions import window_context

    params = parameters or {}
    before = window_context.capture_foreground_window()
    result = _computer_settings_dispatch(
        parameters=parameters,
        response=response,
        player=player,
        session_memory=session_memory,
    )
    action = str(params.get("action", "")).casefold().strip().replace(" ", "_").replace("-", "_")
    if (
        isinstance(result, str)
        and result.strip()
        and not result.casefold().startswith(
            (
                "confirmation required",
                "action failed",
                "could not ",
                "unknown action:",
                "window context error:",
            )
        )
    ):
        after = window_context.capture_foreground_window()
        target = after if action in {
            "switch_window", "task_manager", "open_settings", "file_explorer", "open_run",
        } else before or after
        window_context.record_action(
            f"computer_settings:{action or 'unspecified'}",
            params,
            target,
        )
    return result