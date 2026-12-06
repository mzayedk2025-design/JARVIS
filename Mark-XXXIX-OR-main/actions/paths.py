import os
import sys
from pathlib import Path


def get_desktop_path() -> Path:
    if os.name == "nt":
        import winreg

        shell_folder_keys = (
            r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
            r"Software\Microsoft\Windows\CurrentVersion\Explorer\Shell Folders",
        )
        for key_path in shell_folder_keys:
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
                    desktop, _ = winreg.QueryValueEx(key, "Desktop")
                if desktop:
                    return Path(os.path.expandvars(desktop)).expanduser()
            except OSError:
                continue
    elif sys.platform.startswith("linux"):
        xdg_desktop = os.environ.get("XDG_DESKTOP_DIR", "")
        if xdg_desktop and Path(xdg_desktop).exists():
            return Path(xdg_desktop)

    return Path.home() / "Desktop"
