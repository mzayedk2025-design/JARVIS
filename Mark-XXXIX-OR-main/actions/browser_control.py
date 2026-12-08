import asyncio
import base64
import json
import os
import re
import threading
import concurrent.futures
import platform
import hashlib
import shutil
import subprocess
import time
import uuid
from io import BytesIO
from urllib.parse import parse_qs, quote_plus, urlsplit
from pathlib import Path
from playwright.async_api import (
    async_playwright,
    Error as PlaywrightError,
    TimeoutError as PlaywrightTimeout,
)


_WEBSITE_URLS = {
    "gmail": "https://mail.google.com/",
    "google": "https://www.google.com/",
    "youtube": "https://www.youtube.com/",
}
_WEBSITE_ALIASES = {
    "gmail": "gmail",
    "gmail inbox": "gmail",
    "google": "google",
    "google search": "google",
    "youtube": "youtube",
}
_ELEMENT_STOP_WORDS = {
    "a", "an", "and", "click", "current", "find", "in", "it", "link", "on",
    "open", "page", "please", "result", "search", "select", "the", "this",
    "to", "website", "with", "scroll", "until", "mentioning", "that",
}


def _clean_element_description(description: str) -> str:
    words = re.findall(r"[a-z0-9]+", (description or "").casefold())
    return " ".join(word for word in words if word not in _ELEMENT_STOP_WORDS)


def _form_field_pairs(fields) -> list[tuple[str, str]]:
    if isinstance(fields, dict):
        return [(str(label), str(value)) for label, value in fields.items()]
    if isinstance(fields, list):
        return [
            (str(item.get("label", "")), str(item.get("value", "")))
            for item in fields
            if isinstance(item, dict) and item.get("label")
        ]
    return []


def _resolve_website_url(value: str) -> str:
    """Resolve common website names to their actual application URLs."""
    target = (value or "").strip()
    if not target:
        raise ValueError("A website name or URL is required.")

    site = _WEBSITE_ALIASES.get(target.casefold())
    if site:
        return _WEBSITE_URLS[site]

    candidate = target if "://" in target else f"https://{target}"
    parsed = urlsplit(candidate)
    hostname = (parsed.hostname or "").casefold()
    path = parsed.path.casefold()
    if hostname == "accounts.google.com" or (
        hostname == "workspace.google.com" and "gmail" in path
    ):
        return _WEBSITE_URLS["gmail"]
    if hostname in {"google.com", "www.google.com"} and "gmail" in path:
        return _WEBSITE_URLS["gmail"]
    return candidate


def _website_for_url(url: str) -> str | None:
    hostname = (urlsplit(url or "").hostname or "").casefold()
    if hostname in {"mail.google.com", "accounts.google.com"}:
        return "gmail"
    if hostname in {"google.com", "www.google.com"}:
        return "google"
    if hostname == "youtube.com" or hostname.endswith(".youtube.com"):
        return "youtube"
    return None


def _format_navigation_result(target_url: str, actual_url: str, title: str) -> str:
    requested_site = _website_for_url(target_url)
    actual_site = _website_for_url(actual_url)
    title_text = f"; page title: {title}" if title else ""

    if requested_site == "gmail" and (urlsplit(actual_url).hostname or "").casefold() == "accounts.google.com":
        return (
            f"Gmail requires sign-in. The browser redirected to {actual_url}"
            f"{title_text}."
        )
    if requested_site and actual_site != requested_site:
        return (
            f"Navigation did not reach {target_url}. Current URL: "
            f"{actual_url or 'unavailable'}{title_text}."
        )
    expected_host = (urlsplit(target_url).hostname or "").casefold()
    actual_host = (urlsplit(actual_url).hostname or "").casefold()
    if not actual_url or not (
        actual_host == expected_host or actual_host.endswith("." + expected_host)
    ):
        return (
            f"Navigation did not reach {target_url}. Current URL: "
            f"{actual_url or 'unavailable'}{title_text}."
        )
    return f"Website loaded: {actual_url}{title_text}."


def _format_tab_switch_result(site: str, actual_url: str, title: str) -> str:
    navigation = _format_navigation_result(_WEBSITE_URLS[site], actual_url, title)
    if navigation.startswith("Website loaded:"):
        return f"Returned to the existing {site.title()} tab: {actual_url}."
    return navigation


def _search_url(query: str, engine: str = "google") -> str:
    search_url = {
        "google": "https://www.google.com/search",
        "bing": "https://www.bing.com/search",
        "duckduckgo": "https://duckduckgo.com/",
    }.get((engine or "google").casefold(), "https://www.google.com/search")
    separator = "&" if "?" in search_url else "?"
    return f"{search_url}{separator}q={quote_plus(query)}"


class _ChromeWindow:
    def __init__(self, handle):
        self._hWnd = handle

    @property
    def title(self):
        try:
            import win32gui
            return win32gui.GetWindowText(self._hWnd).strip()
        except Exception:
            return ""

    def activate(self):
        import win32con
        import win32gui
        win32gui.ShowWindow(self._hWnd, win32con.SW_RESTORE)
        win32gui.SetForegroundWindow(self._hWnd)


def _get_chrome_windows():
    handles = []
    try:
        import psutil
        import win32gui
        import win32process

        def collect(hwnd, _):
            if not win32gui.IsWindowVisible(hwnd):
                return True
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            try:
                process_name = psutil.Process(pid).name().casefold()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                return True
            if process_name == "chrome.exe" and win32gui.GetWindowText(hwnd).strip():
                handles.append(hwnd)
            return True

        win32gui.EnumWindows(collect, None)
    except Exception as exc:
        print(f"[Browser] Native Chrome window detection unavailable: {exc}")

    if handles:
        return [_ChromeWindow(handle) for handle in handles]

    try:
        import pygetwindow
        return [
            window for window in pygetwindow.getAllWindows()
            if window.title and "chrome" in window.title.casefold()
        ]
    except Exception as exc:
        print(f"[Browser] Chrome title-based window detection unavailable: {exc}")
        return []


def _activate_chrome_window(window) -> bool:
    try:
        window.activate()
        time.sleep(0.25)
        target_handle = getattr(window, "_hWnd", None)
        if target_handle:
            import win32gui
            return win32gui.GetForegroundWindow() == target_handle
        import pygetwindow
        active = pygetwindow.getActiveWindow()
        return bool(active and "chrome" in active.title.casefold())
    except Exception as exc:
        print(f"[Browser] Could not activate Chrome window: {exc}")
        return False


def _ensure_chrome_window():
    windows = _get_chrome_windows()
    if windows:
        return windows[0], "existing"

    from actions.open_app import open_app
    launch_result = open_app(parameters={"app_name": "Chrome"})
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        windows = _get_chrome_windows()
        if windows:
            lower_result = launch_result.casefold()
            if "already running" in lower_result:
                status = "existing"
            elif "could not" in lower_result or "failed" in lower_result:
                status = "window verified"
            else:
                status = "launched"
            return windows[0], status
        time.sleep(0.25)
    raise RuntimeError(f"Could not verify a Chrome window after launch: {launch_result}")


def _address_value_url(value: str) -> str | None:
    candidate = (value or "").strip()
    if candidate.startswith(("http://", "https://", "chrome://")):
        return candidate
    if " " not in candidate:
        normalized = "https://" + candidate
        hostname = (urlsplit(normalized).hostname or "").casefold()
        if hostname == "localhost" or "." in hostname:
            return normalized
    return None


def _read_chrome_url_from_uia(window) -> str | None:
    try:
        from pywinauto import Application
        app = Application(backend="uia").connect(handle=window._hWnd, timeout=2)
        chrome_window = app.window(handle=window._hWnd)
        controls = []
        for control_type in ("Edit", "ComboBox"):
            try:
                controls.extend(chrome_window.descendants(control_type=control_type))
            except Exception:
                continue

        values = []
        for control in controls:
            name = (
                getattr(control.element_info, "name", "") or control.window_text()
            ).casefold()
            try:
                value = control.get_value()
            except Exception:
                value = control.window_text()
            url = _address_value_url(value)
            if url:
                values.append(("address" in name or "search bar" in name or "omnibox" in name, url))
        for is_address_control, url in values:
            if is_address_control:
                return url
        return values[0][1] if values else None
    except Exception as exc:
        print(f"[Browser] Chrome URL UIA read failed: {exc}")
        return None


def _read_chrome_url(
    window,
    *,
    focus_address: bool = False,
    clipboard_fallback: bool = False,
) -> str | None:
    if not _activate_chrome_window(window):
        raise RuntimeError("Chrome did not receive foreground focus; navigation was not sent.")

    url = _read_chrome_url_from_uia(window)
    if url:
        return url
    if not focus_address and not clipboard_fallback:
        return None

    import pyautogui
    if focus_address:
        pyautogui.hotkey("ctrl", "l")
        time.sleep(0.2)
        url = _read_chrome_url_from_uia(window)
        if url:
            pyautogui.press("esc")
            return url

    if not clipboard_fallback:
        if focus_address:
            pyautogui.press("esc")
        return None

    try:
        import pyperclip
        clipboard_text = pyperclip.paste()
        sentinel = "JARVIS_ADDRESS_READ_PENDING"
        pyperclip.copy(sentinel)
    except Exception as exc:
        print(f"[Browser] Clipboard URL fallback unavailable: {exc}")
        if focus_address:
            pyautogui.press("esc")
        return None

    try:
        if not focus_address:
            pyautogui.hotkey("ctrl", "l")
        pyautogui.hotkey("ctrl", "c")
        deadline = time.monotonic() + 1
        while time.monotonic() < deadline:
            copied_text = pyperclip.paste()
            if copied_text != sentinel:
                address_url = _address_value_url(copied_text)
                if address_url:
                    return address_url
            time.sleep(0.05)
        return None
    except Exception as exc:
        print(f"[Browser] Clipboard URL read failed: {exc}")
        return None
    finally:
        try:
            pyperclip.copy(clipboard_text)
        except Exception as exc:
            print(f"[Browser] Could not restore text clipboard contents: {exc}")
        pyautogui.press("esc")


def _chrome_tab_count(window) -> int | None:
    try:
        from pywinauto import Application
        app = Application(backend="uia").connect(handle=window._hWnd, timeout=2)
        chrome_window = app.window(handle=window._hWnd)
        tabs = chrome_window.descendants(control_type="TabItem")
        return len(tabs) if tabs else None
    except Exception:
        return None


def _url_matches_target(target_url: str, actual_url: str) -> bool:
    if not actual_url:
        return False
    target_site = _website_for_url(target_url)
    if target_site:
        return _website_for_url(actual_url) == target_site
    expected_host = (urlsplit(target_url).hostname or "").casefold()
    actual_host = (urlsplit(actual_url).hostname or "").casefold()
    return bool(expected_host) and (
        actual_host == expected_host or actual_host.endswith("." + expected_host)
    )


def _title_matches_site(title: str, target_url: str) -> bool:
    title = title.casefold()
    site = _website_for_url(target_url)
    if site == "gmail":
        return "gmail" in title or "inbox" in title or "google accounts" in title
    if site == "youtube":
        return "youtube" in title
    if site == "google":
        return "google" in title
    return False


def _chrome_navigate(url: str, new_tab: bool = False) -> str:
    if platform.system() != "Windows":
        raise RuntimeError("Direct Chrome window control is currently supported on Windows only.")

    import pyautogui
    with _CHROME_CONTROL_LOCK:
        window, launch_status = _ensure_chrome_window()
        if not _activate_chrome_window(window):
            return "Chrome was found but could not be focused; navigation was not sent."

        initial_url = _read_chrome_url(window)
        initial_title = window.title.strip()
        tabs_before = _chrome_tab_count(window) if new_tab else None
        new_tab_created = False

        if new_tab:
            pyautogui.hotkey("ctrl", "t")
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                tabs_after = _chrome_tab_count(window)
                title_after = window.title.strip().casefold()
                if (
                    (tabs_before is not None and tabs_after is not None and tabs_after > tabs_before)
                    or title_after.startswith("new tab")
                ):
                    new_tab_created = True
                    initial_title = window.title.strip()
                    break
                time.sleep(0.2)
            if not new_tab_created:
                return (
                    "Chrome received Ctrl+T, but the new tab could not be verified; "
                    "navigation was not sent to avoid replacing the current page."
                )
        if not _activate_chrome_window(window):
            return "Chrome lost foreground focus; navigation was not sent."

        pyautogui.hotkey("ctrl", "l")
        time.sleep(0.15)
        pyautogui.write(url, interval=0.01)
        time.sleep(0.15)
        pyautogui.press("enter")

        started = time.monotonic()
        deadline = started + 15
        observed_url = None
        title = ""
        previous_title = None
        stable_title_samples = 0
        for poll in range(30):
            if time.monotonic() >= deadline:
                break
            title = window.title.strip()
            if title and title == previous_title:
                stable_title_samples += 1
            else:
                stable_title_samples = 0
            title_looks_loaded = (
                title.casefold() != "google chrome"
                and not title.casefold().startswith("new tab")
                and title.casefold() != initial_title.casefold()
            )

            if poll in {1, 4, 9}:
                address_url = _read_chrome_url(window)
                if address_url:
                    observed_url = address_url
            if poll == 4 and not _url_matches_target(url, observed_url or ""):
                address_url = _read_chrome_url(
                    window, focus_address=True, clipboard_fallback=True
                )
                if address_url:
                    observed_url = address_url
            if observed_url and _url_matches_target(url, observed_url):
                title_confirms_page = (
                    _title_matches_site(title, url)
                    or title.casefold() != initial_title.casefold()
                    or (not new_tab and _url_matches_target(url, initial_url or ""))
                )
                if (
                    stable_title_samples >= 2
                    and title_confirms_page
                    and time.monotonic() - started >= 1
                ):
                    result = _format_navigation_result(url, observed_url, title)
                    break
                if not title and time.monotonic() - started >= 2:
                    result = (
                        f"Chrome's address bar verified {observed_url}, but the page "
                        "title was unavailable, so page load could not be fully verified."
                    )
                    break
            if (
                not observed_url
                and title_looks_loaded
                and stable_title_samples >= 2
                and _title_matches_site(title, url)
            ):
                if _website_for_url(url) == "gmail" and (
                    "sign in" in title.casefold()
                    or "google accounts" in title.casefold()
                ):
                    result = (
                        f"Gmail may require sign-in based on Chrome's title {title!r}, "
                        "but the destination URL could not be verified."
                    )
                else:
                    result = (
                        f"Chrome's title suggests {title!r} loaded, but the destination URL "
                        "could not be verified."
                    )
                break
            previous_title = title
            time.sleep(0.5)
        else:
            result = ""

        if not result:
            if observed_url and _url_matches_target(url, observed_url):
                result = (
                    f"Chrome's address bar verified {observed_url}, but the page title "
                    f"did not confirm the requested site (current title: {title or 'unavailable'})."
                )
            elif observed_url and _title_matches_site(title, url):
                result = (
                    f"Navigation status is ambiguous: Chrome reports URL {observed_url}, "
                    f"while its title suggests {title!r}. The requested destination "
                    "could not be verified."
                )
            elif observed_url:
                result = (
                    f"Navigation did not reach {url}. Current URL: {observed_url}"
                    f"{'; page title: ' + title if title else ''}."
                )
            else:
                verification = "address bar and title" if not title else f"URL (title: {title})"
                result = (
                    f"Navigation was sent to {url}, but Chrome's {verification} "
                    "did not verify that the website loaded."
                )
        if new_tab:
            if new_tab_created:
                result = f"New tab created. {result}"
            else:
                result = f"New-tab creation could not be verified. {result}"
        if launch_status == "launched":
            result = f"Chrome opened. {result}"
        elif launch_status == "window verified":
            result = f"Chrome window verified. {result}"
        return result


def _chrome_switch_to_site(site: str) -> str:
    if platform.system() != "Windows":
        raise RuntimeError("Direct Chrome window control is currently supported on Windows only.")
    import pyautogui

    resolved_url = _resolve_website_url(site)
    target_site = _website_for_url(resolved_url)
    if not target_site:
        raise ValueError(f"Cannot identify a known website tab for {site!r}.")

    with _CHROME_CONTROL_LOCK:
        windows = _get_chrome_windows()
        if not windows:
            raise RuntimeError("No Chrome window is open; cannot return to an existing tab.")
        window = windows[0]
        if not _activate_chrome_window(window):
            raise RuntimeError("Could not verify Chrome in the foreground; tab switching was not sent.")

        try:
            from pywinauto import Application
            app = Application(backend="uia").connect(handle=window._hWnd, timeout=3)
            chrome_window = app.window(handle=window._hWnd)
            tabs = chrome_window.descendants(control_type="TabItem")
            tab_limit = min(len(tabs), 40) if tabs else 12
        except Exception as exc:
            print(f"[Browser] Chrome tab count unavailable; using bounded scan: {exc}")
            tab_limit = 12
        start_url = _read_chrome_url(window)
        if _website_for_url(start_url) == target_site:
            return _format_tab_switch_result(
                target_site, start_url, window.title.strip()
            )
        for _ in range(tab_limit):
            pyautogui.hotkey("ctrl", "tab")
            time.sleep(0.15)
            actual_url = _read_chrome_url(window)
            if _website_for_url(actual_url) == target_site:
                return _format_tab_switch_result(
                    target_site, actual_url, window.title.strip()
                )
        for _ in range(tab_limit):
            pyautogui.hotkey("ctrl", "shift", "tab")
        return f"No existing {target_site.title()} tab was found in Chrome."


def _chrome_accessible_elements(window):
    """Read Chrome's existing UI Automation tree without invoking a vision model."""
    try:
        from pywinauto import Application
        app = Application(backend="uia").connect(handle=window._hWnd, timeout=3)
        root = app.window(handle=window._hWnd)
        elements = []
        wanted_types = {
            "Button", "CheckBox", "ComboBox", "Document", "Edit", "Heading",
            "Hyperlink", "Link", "ListItem", "MenuItem", "RadioButton", "TabItem",
            "Text",
        }
        for control in root.descendants():
            try:
                info = control.element_info
                control_type = str(getattr(info, "control_type", "") or "")
                if control_type not in wanted_types or not control.is_visible():
                    continue
                name = (
                    getattr(info, "name", "")
                    or control.window_text()
                    or ""
                ).strip()
                if not name:
                    continue
                rect = control.rectangle()
                bounds = (rect.left, rect.top, rect.right, rect.bottom)
                if rect.right <= rect.left or rect.bottom <= rect.top:
                    continue
                elements.append({
                    "control": control,
                    "type": control_type,
                    "name": re.sub(r"\s+", " ", name),
                    "bounds": bounds,
                    "enabled": control.is_enabled(),
                })
                if len(elements) >= 300:
                    break
            except Exception as exc:
                print(f"[Browser] Skipping inaccessible Chrome UIA element: {exc}")
        return elements
    except Exception as exc:
        print(f"[Browser] Chrome UI Automation tree unavailable: {exc}")
        return []


def _find_chrome_accessible_element(window, description: str, role: str | None = None):
    query = _clean_element_description(description)
    if not query:
        return None
    role_types = {
        "link": {"Hyperlink", "Link"},
        "button": {"Button"},
        "textbox": {"Edit"},
        "searchbox": {"Edit", "ComboBox"},
        "combobox": {"ComboBox"},
        "checkbox": {"CheckBox"},
        "tab": {"TabItem"},
    }
    allowed_types = role_types.get(role, set()) if role else {
        "Hyperlink", "Link", "Button", "MenuItem",
    }
    tokens = [token for token in query.split() if len(token) > 1]
    matches = []
    for element in _chrome_accessible_elements(window):
        if element["type"] not in allowed_types:
            continue
        name = element["name"].casefold()
        coverage = sum(token in name for token in tokens) / len(tokens)
        score = coverage * 70
        if query in name:
            score += 30
        if not element["enabled"]:
            score -= 20
        if score >= 55:
            matches.append((score, element))
    matches.sort(key=lambda result: -result[0])
    return matches[0][1] if matches else None


def _uia_click(element, control_key: bool = False) -> None:
    if not control_key:
        element["control"].click_input()
        return
    import pyautogui
    left, top, right, bottom = element["bounds"]
    pyautogui.keyDown("ctrl")
    try:
        pyautogui.click((left + right) // 2, (top + bottom) // 2)
    finally:
        pyautogui.keyUp("ctrl")


def _native_chrome_action(action: str, parameters: dict) -> str:
    """Deterministic UIA/keyboard fallback for Chrome without an exposed CDP endpoint."""
    try:
        windows = _get_chrome_windows()
        if not windows:
            return "Chrome is not open; no browser action was performed."
        window = windows[0]
        if not _activate_chrome_window(window):
            return "Chrome could not be verified in the foreground; no action was performed."

        if action in {"inspect", "get_text", "read"}:
            elements = _chrome_accessible_elements(window)
            page_elements = [
                element for element in elements
                if element["type"] in {
                    "Button", "CheckBox", "ComboBox", "Document", "Edit",
                    "Heading", "Hyperlink", "Link", "ListItem", "RadioButton",
                    "Text",
                }
            ]
            description = parameters.get("description", "")
            if action == "read" and description:
                query = _clean_element_description(description)
                tokens = [token for token in query.split() if len(token) > 1]
                matched = [
                    element for element in page_elements
                    if any(token in element["name"].casefold() for token in tokens)
                ]
                if matched:
                    page_elements = matched
            current_url = _read_chrome_url(window)
            content = [
                {
                    "role": element["type"],
                    "name": element["name"],
                    "enabled": element["enabled"],
                }
                for element in page_elements
            ]
            if action == "inspect":
                return json.dumps({
                    "url": current_url,
                    "title": window.title,
                    "elements": content,
                    "inspection": "Chrome UI Automation; no AI request used.",
                }, ensure_ascii=False)
            if not content:
                return (
                    "Chrome's UI Automation tree exposed no readable page text. "
                    "No AI request was made; enable the Chrome CDP endpoint for DOM extraction."
                )
            text = "\n".join(
                f"[{item['role']}] {item['name']}"
                for item in content
            )
            return (
                f"Current URL: {current_url or 'unavailable'}\n"
                f"Page title: {window.title or 'unavailable'}\n"
                f"Accessible page content (no AI request):\n{text[:12000]}"
            )

        if action in {"click", "smart_click", "open_link", "click_new_tab"}:
            description = parameters.get("description") or parameters.get("text") or parameters.get("selector", "")
            result_index = parameters.get("result_index")
            if not description and result_index:
                description = f"the {result_index} organic search result"
            if not description:
                return "A visible link or control description is required; nothing was clicked."
            new_tab = (
                action in {"open_link", "click_new_tab"}
                or bool(parameters.get("new_tab"))
            )
            consequential = {
                "submit", "send", "purchase", "buy", "checkout", "place order",
            }
            if (
                not parameters.get("confirmed")
                and any(term in description.casefold() for term in consequential)
            ):
                return f"Clicking {description!r} may submit or send a form; explicit confirmation is required."
            element = _find_chrome_accessible_element(
                window,
                description,
                parameters.get("role"),
            )
            if not element or not element["enabled"]:
                before_url = _read_chrome_url(window)
                before_title = window.title
                try:
                    from actions.computer_control import computer_control

                    if new_tab:
                        coordinates = computer_control({
                            "action": "screen_find",
                            "description": (
                                f"the visible organic search result link named {description}"
                            ),
                        })
                        match = re.fullmatch(r"\s*(\d+)\s*,\s*(\d+)\s*", coordinates or "")
                        if not match:
                            return (
                                f"No enabled accessibility link matched {description!r}, "
                                "and screenshot fallback could not identify it."
                            )
                        import pyautogui
                        before_tabs = _chrome_tab_count(window)
                        pyautogui.keyDown("ctrl")
                        try:
                            pyautogui.click(int(match.group(1)), int(match.group(2)))
                        finally:
                            pyautogui.keyUp("ctrl")
                        deadline = time.monotonic() + 4
                        after_tabs = before_tabs
                        while time.monotonic() < deadline:
                            after_tabs = _chrome_tab_count(window)
                            if (
                                before_tabs is not None
                                and after_tabs is not None
                                and after_tabs > before_tabs
                            ):
                                return (
                                    f"Opened the visually identified link {description!r} "
                                    "in a new tab; tab creation verified."
                                )
                            time.sleep(0.2)
                        return (
                            f"Clicked the visual match for {description!r}, but a new tab "
                            "could not be verified."
                        )

                    visual_result = computer_control({
                        "action": "screen_click",
                        "description": (
                            f"the visible organic search result link named {description}"
                        ),
                    })
                    if not visual_result or "not found" in visual_result.casefold():
                        return (
                            f"No enabled accessibility link matched {description!r}; "
                            f"screenshot fallback failed: {visual_result or 'no result'}."
                        )
                    time.sleep(1.0)
                    after_url = _read_chrome_url(window)
                    after_title = window.title
                    if (
                        (after_url and after_url != before_url)
                        or (after_title and after_title != before_title)
                    ):
                        return (
                            f"Clicked the visually identified link {description!r}; "
                            f"Chrome is now at {after_url or 'URL unavailable'} "
                            f"({after_title or 'title unavailable'})."
                        )
                    return (
                        f"Screenshot fallback clicked a visual match for {description!r}, "
                        "but the destination URL or title did not change; navigation "
                        "was not verified."
                    )
                except Exception as exc:
                    return (
                        f"No enabled Chrome accessibility element matched {description!r}; "
                        f"screenshot fallback failed: {exc}"
                    )
            before_url = _read_chrome_url(window)
            before_title = window.title
            before_tabs = _chrome_tab_count(window) if new_tab else None
            _uia_click(element, control_key=new_tab)
            time.sleep(0.35)
            if new_tab:
                after_tabs = _chrome_tab_count(window)
                if (
                    before_tabs is not None
                    and after_tabs is not None
                    and after_tabs > before_tabs
                ):
                    return (
                        f"Opened the visible link {element['name']!r} in a new tab; "
                        "tab creation verified."
                    )
                return (
                    f"Clicked {element['name']!r}, but creation of a new tab "
                    "could not be verified."
                )
            after_url = _read_chrome_url(window)
            after_title = window.title
            if after_url != before_url or after_title != before_title:
                return (
                    f"Clicked {element['name']!r}; Chrome changed to "
                    f"{after_url or 'unavailable'} ({after_title or 'title unavailable'})."
                )
            return f"Clicked {element['name']!r}; URL/title did not change."

        if action == "find":
            description = parameters.get("description", "")
            steps = max(0, min(int(parameters.get("max_steps", 0)), 10))
            for step in range(steps + 1):
                found = _find_chrome_accessible_element(
                    window, description, parameters.get("role")
                )
                if found:
                    return (
                        f"Found accessible Chrome element {found['name']!r} "
                        f"after {step} scrolls; no AI request was made."
                    )
                if step == steps:
                    break
                import pyautogui
                pyautogui.scroll(-3)
            return f"Could not find {description!r} after {steps} bounded scrolls; no AI request was made."

        if action == "scroll":
            description = parameters.get("description", "")
            direction = parameters.get("direction", "down")
            if description:
                steps = max(1, min(int(parameters.get("max_steps", 8)), 10))
                for step in range(steps + 1):
                    found = _find_chrome_accessible_element(
                        window, description, parameters.get("role")
                    )
                    if found:
                        return (
                            f"Found {found['name']!r} after {step} bounded scrolls; "
                            "no AI request was made."
                        )
                    if step == steps:
                        break
                    import pyautogui
                    pyautogui.scroll(-3 if direction != "up" else 3)
                return f"Could not find {description!r} after {steps} bounded scrolls."
            import pyautogui
            amount = max(1, min(int(parameters.get("amount", 500)) // 120, 10))
            pyautogui.scroll(amount if direction == "up" else -amount)
            return f"Scrolled {direction} using native Chrome input; no AI request was made."

        if action in {"type", "smart_type"}:
            description = parameters.get("description") or parameters.get("selector", "")
            text = parameters.get("text", "")
            element = _find_chrome_accessible_element(
                window, description, parameters.get("role", "textbox")
            ) if description else None
            if not element:
                return f"Could not locate accessible input {description!r}; nothing was typed."
            element["control"].set_edit_text(text)
            return f"Filled {element['name']!r}; no AI request was made and the form was not submitted."

        if action == "fill_form":
            fields = parameters.get("fields") or {}
            results = []
            field_pairs = _form_field_pairs(fields)
            if not field_pairs:
                return "No form fields were supplied; nothing was filled."
            for description, text in field_pairs:
                element = _find_chrome_accessible_element(window, description, "textbox")
                if not element:
                    results.append(f"Could not locate field {description!r}")
                    continue
                element["control"].set_edit_text(str(text))
                results.append(f"Filled {element['name']!r}")
            return "Form fill completed without submission: " + "; ".join(results)

        if action == "press":
            if (
                parameters.get("key", "Enter").casefold() in {"enter", "return"}
                and not parameters.get("confirmed")
                and parameters.get("role") != "searchbox"
                and "search" not in (parameters.get("description") or "").casefold()
            ):
                return "Enter was not sent in native Chrome without explicit form-submission confirmation."
            import pyautogui
            pyautogui.press(parameters.get("key", "Enter"))
            return f"Pressed {parameters.get('key', 'Enter')} in Chrome; no AI request was made."

        if action in {"back", "forward"}:
            before = _read_chrome_url(window)
            import pyautogui
            pyautogui.hotkey("alt", "left" if action == "back" else "right")
            time.sleep(0.5)
            after = _read_chrome_url(window)
            return (
                f"Browser history {'back' if action == 'back' else 'forward'} "
                f"sent; URL changed from {before or 'unavailable'} to {after or 'unavailable'}."
            )

        if action == "switch_tab":
            index = parameters.get("tab_index")
            description = parameters.get("description", "")
            import pyautogui
            if index:
                index = max(1, min(int(index), 9))
                pyautogui.hotkey("ctrl", str(index))
            elif description.casefold() in {"previous", "previous tab"}:
                pyautogui.hotkey("ctrl", "shift", "tab")
            elif description.casefold() in {"next", "next tab"}:
                pyautogui.hotkey("ctrl", "tab")
            else:
                return "Without CDP, specify a tab_index or 'previous'/'next' tab."
            time.sleep(0.25)
            return f"Switched tab; active Chrome title is {window.title or 'unavailable'}."

        if action == "close":
            return "The existing Chrome session was left open."

        return (
            f"Action {action!r} requires Chrome's CDP endpoint for reliable DOM interaction. "
            "The existing Chrome window was preserved; no AI request was made."
        )
    except Exception as exc:
        return f"Chrome UI Automation failed during {action}: {exc}"


def _read_chrome_search_results() -> str:
    """Extract search-page text from CDP or UI Automation without a model call."""
    try:
        _ensure_started()
        if _bt.run(_bt._connect_chrome_cdp(), timeout=8):
            return _bt.run(_bt._read_page(), timeout=20)
    except Exception as exc:
        print(f"[Browser] CDP search-result extraction unavailable: {exc}")
    return _native_chrome_action("get_text", {})


_CHROME_CONTROL_LOCK = threading.Lock()
_ACTIVE_BROWSER = None


def _get_default_browser_id() -> str:
    """Returns raw default browser identifier string for current OS."""
    system = platform.system()
    try:
        if system == "Windows":
            import winreg
            key = winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\http\UserChoice"
            )
            prog_id = winreg.QueryValueEx(key, "ProgId")[0].lower()
            winreg.CloseKey(key)
            return prog_id

        elif system == "Darwin":
            result = subprocess.run(
                ["defaults", "read",
                 "com.apple.LaunchServices/com.apple.launchservices.secure",
                 "LSHandlers"],
                capture_output=True, text=True, timeout=5
            )
            return result.stdout.lower()

        elif system == "Linux":
            result = subprocess.run(
                ["xdg-settings", "get", "default-web-browser"],
                capture_output=True, text=True, timeout=5
            )
            return result.stdout.lower()

    except Exception:
        pass

    return ""


_BROWSER_BINARIES = {
    "Windows": {
        "opera":   ["opera.exe"],
        "brave":   ["brave.exe"],
        "vivaldi": ["vivaldi.exe"],
        "chrome":  ["chrome.exe"],
        "firefox": ["firefox.exe"],
    },
    "Darwin": {
        "opera":   ["opera"],
        "brave":   ["brave browser", "brave"],
        "vivaldi": ["vivaldi"],
        "chrome":  ["google chrome", "google-chrome"],
        "firefox": ["firefox"],
    },
    "Linux": {
        "opera":   ["opera", "opera-stable"],
        "brave":   ["brave-browser", "brave"],
        "vivaldi": ["vivaldi-stable", "vivaldi"],
        "chrome":  ["google-chrome", "google-chrome-stable", "chromium-browser", "chromium"],
        "firefox": ["firefox"],
    },
}


def _get_opera_executable() -> str | None:
    if platform.system() != "Windows":
        return None
    try:
        import winreg
        candidate_keys = [
            r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\opera.exe",
            r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\launcher.exe",
            r"SOFTWARE\Clients\StartMenuInternet\OperaStable\shell\open\command",
            r"SOFTWARE\Clients\StartMenuInternet\OperaGXStable\shell\open\command",
        ]
        for key_path in candidate_keys:
            for hive in [winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER]:
                try:
                    key = winreg.OpenKey(hive, key_path)
                    val = winreg.QueryValue(key, None)
                    winreg.CloseKey(key)
                    exe = val.strip().strip('"').split('"')[0].split(" --")[0].strip()
                    if exe and Path(exe).exists():
                        print(f"[Browser] 🔍 Opera found via registry: {exe}")
                        return exe
                except Exception:
                    continue
    except Exception:
        pass
    return None


def _find_browser_executable(prog_id: str) -> tuple:
    """
    Returns (engine_name, exe_path, channel, is_opera).
    is_opera=True → extra args needed to prevent private-mode launch.
    """
    system  = platform.system()
    os_bins = _BROWSER_BINARIES.get(system, {})

    if any(x in prog_id for x in ["firefox", "mozilla"]):
        return "firefox", None, None, False

    if "safari" in prog_id:
        return "webkit", None, None, False

    if "edge" in prog_id:
        return "chromium", None, "msedge", False

    if "opera" in prog_id:
        exe = _get_opera_executable()
        if exe:
            return "chromium", exe, None, True
        for binary in os_bins.get("opera", []):
            path = shutil.which(binary)
            if path:
                return "chromium", path, None, True

    browser_patterns = {
        "brave":   ["brave"],
        "vivaldi": ["vivaldi"],
        "chrome":  ["chrome"],
    }
    for browser_name, patterns in browser_patterns.items():
        if not any(p in prog_id for p in patterns):
            continue
        binaries = os_bins.get(browser_name, [])
        for binary in binaries:
            path = shutil.which(binary)
            if path:
                print(f"[Browser] 🔍 Found {browser_name} at: {path}")
                return "chromium", path, None, False

    if "chrome" in prog_id or not prog_id:
        return "chromium", None, "chrome", False

    return "chromium", None, None, False


class _BrowserThread:

    def __init__(self):
        self._loop       = None
        self._thread     = None
        self._ready      = threading.Event()
        self._playwright = None
        self._browser    = None
        self._context    = None
        self._page       = None
        self._engine_name = "chromium"
        self._exe_path   = None
        self._channel    = None
        self._is_opera   = False
        self._using_cdp  = False
        self._previous_page = None
        self._last_selected = None
        self._action_history = []
        self._visual_cache = {}
        self._content_cache = {}

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(
            target=self._run_loop, daemon=True, name="BrowserThread"
        )
        self._thread.start()
        self._ready.wait(timeout=15)

    def _run_loop(self):
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        self._loop.run_until_complete(self._init())
        self._ready.set()
        self._loop.run_forever()

    async def _init(self):
        self._playwright = await async_playwright().start()

    async def _connect_chrome_cdp(self) -> bool:
        if self._using_cdp and self._browser and self._browser.is_connected():
            return True
        if self._browser and self._browser.is_connected():
            return False
        if not self._playwright:
            await self._init()

        endpoint = os.environ.get(
            "JARVIS_CHROME_CDP_URL",
            "http://127.0.0.1:9222",
        )
        try:
            self._browser = await self._playwright.chromium.connect_over_cdp(
                endpoint,
                timeout=3000,
            )
            if not self._browser.contexts:
                raise RuntimeError("The Chrome debugging endpoint has no browser context.")
            self._context = self._browser.contexts[0]
            pages = self._context.pages
            self._page = pages[-1] if pages else await self._context.new_page()
            self._using_cdp = True
            print(f"[Browser] Connected to existing Chrome through CDP: {endpoint}")
            return True
        except Exception as exc:
            self._browser = None
            self._context = None
            self._page = None
            self._using_cdp = False
            print(f"[Browser] Chrome CDP unavailable at {endpoint}: {exc}")
            return False

    def run(self, coro, timeout: int = 30):
        if not self._loop:
            raise RuntimeError("BrowserThread not started.")
        future = asyncio.run_coroutine_threadsafe(coro, self._loop)
        return future.result(timeout=timeout)

    # ── Tarayıcı ve sayfa yönetimi ───────────────────────────────────────────

    async def _launch_browser_if_needed(self):
        """
        Tarayıcıyı başlatır. Zaten açıksa hiçbir şey yapmaz.
        Her zaman default tarayıcıyı kullanır, özel sekme açmaz.
        """
        if self._browser and self._browser.is_connected():
            return

        prog_id = _get_default_browser_id()
        self._engine_name, self._exe_path, self._channel, self._is_opera = _find_browser_executable(prog_id)
        engine = getattr(self._playwright, self._engine_name)

        # Temel chromium argümanları
        chromium_args = ["--start-maximized"]

        if self._is_opera:
            # Opera GX bazı sürümlerde varsayılan olarak private modda başlar.
            # Aşağıdaki flag'ler bunu engeller.
            chromium_args += [
                "--disable-features=OperaPrivacyMode",
                "--no-private",
            ]
            print("[Browser] 🎭 Opera detected — disabling private-mode flags")

        launch_kwargs = {"headless": False}
        if self._engine_name == "chromium":
            launch_kwargs["args"] = chromium_args
        if self._exe_path:
            launch_kwargs["executable_path"] = self._exe_path
        elif self._channel:
            launch_kwargs["channel"] = self._channel

        try:
            self._browser = await engine.launch(**launch_kwargs)
            print(
                f"[Browser] ✅ Launched ({self._engine_name}"
                f"{' / ' + self._channel if self._channel else ''}"
                f"{' / ' + self._exe_path if self._exe_path else ''})"
            )
        except Exception as e:
            print(f"[Browser] ⚠️ Launch failed ({e}), falling back to built-in Chromium")
            self._browser = await self._playwright.chromium.launch(
                headless=False,
                args=["--start-maximized"]
            )

    async def _get_page(self):
        """
        Mevcut sayfayı döndürür.
        - Tarayıcı kapalıysa açar.
        - Context yoksa oluşturur.
        - Sayfa kapalıysa yeni sekme açar (aynı pencerede).
        - Sayfa zaten açıksa aynı sayfayı döndürür (yeni pencere açmaz).
        """
        await self._launch_browser_if_needed()

        if self._context is None:
            self._context = await self._browser.new_context(
                viewport=None,
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/120.0.0.0 Safari/537.36"
                )
            )

        if self._page is None or self._page.is_closed():
            self._page = await self._context.new_page()

        return self._page

    async def _page_snapshot(self, page, include_text: bool = True) -> dict:
        return await page.evaluate(
            """({includeText, textLimit}) => {
                const visible = (el) => {
                    const rect = el.getBoundingClientRect();
                    const style = getComputedStyle(el);
                    return rect.width > 0 && rect.height > 0 &&
                        style.visibility !== 'hidden' && style.display !== 'none';
                };
                const nameOf = (el) => {
                    const labelledBy = (el.getAttribute('aria-labelledby') || '')
                        .split(/\\s+/).map(id => document.getElementById(id)?.innerText || '')
                        .join(' ').trim();
                    const labels = el.labels ? Array.from(el.labels)
                        .map(label => label.innerText || '').join(' ').trim() : '';
                    return (el.getAttribute('aria-label') || labelledBy || labels ||
                        el.innerText || el.value || el.getAttribute('alt') ||
                        el.getAttribute('title') || '').trim().replace(/\\s+/g, ' ');
                };
                const links = Array.from(document.querySelectorAll('a[href]'))
                    .filter(visible).slice(0, 60).map(el => ({
                        name: nameOf(el), href: el.href, title: el.title || ''
                    }));
                const buttons = Array.from(document.querySelectorAll(
                    'button, [role="button"], input[type="button"], input[type="submit"]'
                )).filter(visible).slice(0, 40).map(el => ({
                    name: nameOf(el), disabled: !!el.disabled
                }));
                const fields = Array.from(document.querySelectorAll(
                    'input:not([type="hidden"]), textarea, select, [role="textbox"], [role="searchbox"]'
                )).filter(visible).slice(0, 40).map(el => ({
                    name: nameOf(el), type: el.type || el.tagName.toLowerCase(),
                    placeholder: el.getAttribute('placeholder') || '',
                    value: el.value || '', disabled: !!el.disabled
                }));
                const headings = Array.from(document.querySelectorAll('h1,h2,h3,h4,[role="heading"]'))
                    .filter(visible).slice(0, 40).map(el => nameOf(el));
                const tables = Array.from(document.querySelectorAll('table'))
                    .filter(visible).slice(0, 3).map(table =>
                        Array.from(table.rows).slice(0, 8).map(row =>
                            Array.from(row.cells).slice(0, 8)
                                .map(cell => (cell.innerText || '').trim())
                        )
                    );
                const main = document.querySelector('article, main, [role="main"]') ||
                    document.body;
                const text = includeText ?
                    (main?.innerText || document.body?.innerText || '').slice(0, textLimit) : '';
                return {
                    url: location.href, title: document.title,
                    text, headings, links, buttons, fields, tables
                };
            }""",
            {"includeText": include_text, "textLimit": 6500},
        )

    async def _inspect(self) -> str:
        page = await self._get_page()
        snapshot = await self._page_snapshot(page)
        self._last_snapshot = snapshot
        self._remember_action("inspect", snapshot.get("url"), snapshot.get("title"))
        return json.dumps(snapshot, ensure_ascii=False)

    def _invalidate_content_cache(self, page=None):
        cache = getattr(self, "_content_cache", None)
        if not cache:
            return
        if page is None:
            cache.clear()
            return
        page_id = id(page)
        for key in list(cache):
            if key[0] == page_id:
                del cache[key]

    async def _read_page(self, description: str = "") -> str:
        page = await self._get_page()
        cache = getattr(self, "_content_cache", None)
        if cache is None:
            cache = self._content_cache = {}
        cache_key = (id(page), page.url, _clean_element_description(description))
        cached = cache.get(cache_key)
        if cached and time.monotonic() - cached[0] < 5:
            return cached[1]
        result = await self._read_page_uncached(page, description)
        cache[cache_key] = (time.monotonic(), result)
        while len(cache) > 32:
            cache.pop(next(iter(cache)))
        return result

    async def _read_page_uncached(self, page, description: str = "") -> str:
        await self._page_snapshot(page, include_text=False)
        if urlsplit(page.url).path.casefold().endswith(".pdf"):
            return await self._read_pdf_or_explain(page)
        normalized_description = _clean_element_description(description)
        if description and normalized_description not in {
            "", "article", "page", "website", "content", "current page",
        }:
            found = await self._find_element(page, description)
            if found:
                locator, info = found
                text = (await locator.inner_text()).strip()
                return (
                    f"Current page: {page.url}\nTitle: {await page.title()}\n"
                    f"Section: {info.get('name') or info.get('text')}\n{text[:9000]}"
                )

        text = await page.evaluate(
            """() => {
                const article = document.querySelector('article, main, [role="main"]');
                const content = article || document.body;
                return (content?.innerText || '').trim();
            }"""
        )
        if not text:
            return await self._read_pdf_or_explain(page)
        if description:
            tokens = [token for token in normalized_description.split() if len(token) > 1]
            matching_lines = [
                line.strip() for line in text.splitlines()
                if line.strip() and any(token in line.casefold() for token in tokens)
            ]
            if matching_lines:
                text = "\n".join(matching_lines[:50])
            else:
                text = (
                    f"No exact section matched {description!r}; visible page text follows:\n"
                    f"{text}"
                )
        self._remember_action("read", page.url, await page.title())
        return (
            f"Current page: {page.url}\nTitle: {await page.title()}\n"
            f"Page content:\n{text[:12000]}"
        )

    async def _read_pdf_or_explain(self, page) -> str:
        if not urlsplit(page.url).path.casefold().endswith(".pdf"):
            return f"No readable page text was exposed. Current page: {page.url}"
        try:
            response = await page.request.get(page.url, timeout=15000)
            if not response.ok:
                return f"PDF download failed with HTTP {response.status}: {page.url}"
            from pypdf import PdfReader
            reader = PdfReader(BytesIO(await response.body()))
            text = "\n".join(
                page_text or "" for page_text in
                (pdf_page.extract_text() for pdf_page in reader.pages[:40])
            ).strip()
            if not text:
                return f"PDF opened, but no extractable text was found: {page.url}"
            self._remember_action("read_pdf", page.url, await page.title())
            return f"PDF: {page.url}\nTitle: {await page.title()}\n{text[:12000]}"
        except ImportError:
            return (
                f"PDF is open at {page.url}, but text extraction is unavailable "
                "because the pypdf package is not installed."
            )
        except Exception as exc:
            return f"Could not extract PDF text from {page.url}: {exc}"

    def _remember_action(self, action: str, url: str | None, title: str | None):
        history = getattr(self, "_action_history", None)
        if history is None:
            history = self._action_history = []
        history.append({
            "action": action,
            "url": url or "",
            "title": title or "",
            "selected": getattr(self, "_last_selected", None),
        })
        del history[:-20]

    async def _find_element(
        self,
        page,
        description: str,
        role: str | None = None,
        result_index: int | None = None,
    ):
        query = _clean_element_description(description)
        if result_index:
            result = await self._find_result_link(page, result_index, query)
            if result:
                return result
        if not query and self._last_selected and self._last_selected.get("href"):
            href = self._last_selected["href"]
            links = page.locator("a[href]")
            for index in range(await links.count()):
                candidate = links.nth(index)
                if await candidate.get_attribute("href") == href:
                    return candidate, self._last_selected
            return None

        if not query:
            return None
        if self._is_search_results_page(page):
            result = await self._find_search_result_link(page, query)
            if result:
                return result
        pattern = re.compile(re.escape(query), re.IGNORECASE)
        roles = [role] if role else self._roles_for_description(description)
        for candidate_role in roles:
            try:
                candidates = page.get_by_role(candidate_role, name=pattern)
                count = await candidates.count()
                for index in range(count):
                    candidate = candidates.nth(index)
                    if await candidate.is_visible():
                        info = await candidate.evaluate(
                            """el => ({
                                tag: el.tagName.toLowerCase(),
                                role: el.getAttribute('role') ||
                                    ({A:'link',BUTTON:'button',INPUT:'textbox'}[el.tagName] || ''),
                                name: el.getAttribute('aria-label') || el.innerText ||
                                    el.value || el.title || '',
                                text: el.innerText || el.value || '',
                                href: el.href || '',
                                disabled: !!el.disabled
                            })"""
                        )
                        return candidate, info
            except Exception:
                continue

        try:
            text_candidates = page.get_by_text(pattern)
            count = await text_candidates.count()
            for index in range(count):
                candidate = text_candidates.nth(index)
                if await candidate.is_visible():
                    info = await candidate.evaluate(
                        """el => {
                            const target = el.closest('a[href],button,[role="link"],[role="button"]') || el;
                            return {
                                tag: target.tagName.toLowerCase(),
                                role: target.getAttribute('role') || '',
                                name: target.getAttribute('aria-label') || target.innerText || '',
                                text: target.innerText || '',
                                href: target.href || '',
                                disabled: !!target.disabled
                            };
                        }"""
                    )
                    return candidate, info
        except Exception:
            pass

        selector = (
            'a[href],button,[role="link"],[role="button"],input,textarea,select,'
            '[role="checkbox"],[role="menuitem"],[role="option"],[role="tab"],'
            '[role="treeitem"],summary,[onclick],[tabindex]:not([tabindex="-1"])'
        )
        nodes = await page.evaluate(
            """(selector) => {
                const visible = el => {
                    const r = el.getBoundingClientRect(), s = getComputedStyle(el);
                    return r.width > 0 && r.height > 0 &&
                        s.visibility !== 'hidden' && s.display !== 'none';
                };
                return Array.from(document.querySelectorAll(selector)).map((el, index) => {
                    const labels = el.labels ? Array.from(el.labels)
                        .map(label => label.innerText || '').join(' ') : '';
                    return {
                        index,
                        visible: visible(el),
                        tag: el.tagName.toLowerCase(),
                        role: el.getAttribute('role') ||
                            ({A:'link',BUTTON:'button'}[el.tagName] || ''),
                        name: el.getAttribute('aria-label') || labels ||
                            el.getAttribute('placeholder') || el.title ||
                            el.querySelector('img[alt]')?.alt || '',
                        text: (el.innerText || el.value || '').trim(),
                        href: el.href || '',
                        placeholder: el.getAttribute('placeholder') || '',
                        disabled: !!el.disabled
                    };
                }).filter(item => item.visible);
            }""",
            selector,
        )
        matches = []
        for node in nodes:
            if role and node.get("role") != role:
                continue
            score = self._element_match_score(query, node)
            if score >= 55:
                matches.append((score, node))
        if not matches:
            return None
        matches.sort(key=lambda item: (-item[0], item[1]["index"]))
        node = matches[0][1]
        locator = page.locator(selector).nth(node["index"])
        return locator, node

    @staticmethod
    def _is_search_results_page(page) -> bool:
        parsed = urlsplit(page.url)
        query_keys = {key.casefold() for key in parse_qs(parsed.query)}
        path_parts = {part.casefold() for part in parsed.path.split("/") if part}
        return bool(
            query_keys.intersection({"q", "query", "search", "s", "term"})
            or path_parts.intersection({"search", "results"})
        )

    async def _search_result_links(self, page) -> list[dict]:
        return await page.evaluate(
            """() => {
                const visible = el => {
                    const r = el.getBoundingClientRect(), s = getComputedStyle(el);
                    return r.width > 0 && r.height > 0 &&
                        s.visibility !== 'hidden' && s.display !== 'none';
                };
                const results = [];
                const seen = new Set();
                const headingSelector = 'h1,h2,h3,h4,h5,h6,[role="heading"]';
                for (const anchor of document.querySelectorAll('a[href]')) {
                    if (!visible(anchor)) continue;
                    const card = anchor.closest(
                        'article,[role="article"],[role="listitem"],li,' +
                        '[data-testid*="result" i],[class*="result" i]'
                    );
                    const heading = anchor.querySelector(headingSelector) ||
                        card?.querySelector(headingSelector);
                    const image = anchor.querySelector('img[alt]');
                    if (!heading && !card && !image) continue;
                    let container = card || anchor;
                    if (!card) {
                        let parent = anchor.parentElement;
                        for (let depth = 0; depth < 6 && parent; depth++) {
                            if (parent.matches('main,body,html,nav,header,footer')) break;
                            const headingCount = parent.querySelectorAll(headingSelector).length;
                            const anchorCount = parent.querySelectorAll('a[href]').length;
                            if (headingCount > 1 || anchorCount > 4) break;
                            container = parent;
                            parent = parent.parentElement;
                        }
                    }
                    const title = (heading?.innerText || image?.alt ||
                        anchor.getAttribute('aria-label') || anchor.innerText || '')
                        .replace(/\\s+/g, ' ').trim();
                    if (!title) continue;
                    const href = anchor.href;
                    let url;
                    try { url = new URL(href); } catch { continue; }
                    if (!/^https?:$/.test(url.protocol) || seen.has(url.href)) continue;
                    const text = (container?.innerText || heading?.innerText ||
                        image?.alt || '')
                        .replace(/\\s+/g, ' ').trim();
                    const label = [
                        anchor.getAttribute('aria-label') || '',
                        heading?.innerText || image?.alt || '',
                        container?.getAttribute('aria-label') || ''
                    ].join(' ').toLowerCase();
                    if (/\\b(sponsored|advertisement|promoted|ad)\\b/i.test(label) ||
                        /\\b(sponsored|advertisement|promoted|ad)\\b/i.test(text.slice(0, 120))) continue;
                    seen.add(url.href);
                    results.push({
                        title,
                        text,
                        href: url.href
                    });
                }
                return results;
            }"""
        )

    async def _remember_search_context(self, page) -> list[dict]:
        results = (
            await self._search_result_links(page)
            if self._is_search_results_page(page) else []
        )
        self._search_context = {
            "url": page.url,
            "query": parse_qs(urlsplit(page.url).query).get("q", [""])[0],
            "results": results,
        }
        return results

    async def _find_search_result_link(self, page, query: str):
        query_tokens = [
            token for token in _clean_element_description(query).split()
            if len(token) > 1
        ]
        if not query_tokens:
            return None
        results = await self._remember_search_context(page)
        ranked = []
        for result in results:
            title = _clean_element_description(result.get("title", ""))
            text = _clean_element_description(result.get("text", ""))
            title_matches = sum(token in title for token in query_tokens)
            all_matches = sum(token in text for token in query_tokens)
            score = title_matches * 3 + all_matches
            coverage = all_matches / len(query_tokens)
            if coverage >= 0.6 and (title_matches or len(query_tokens) == 1):
                ranked.append((score, result))
        if not ranked:
            return None
        ranked.sort(key=lambda item: (-item[0], item[1]["title"].casefold()))
        best_score = ranked[0][0]
        best = [result for score, result in ranked if score == best_score]
        if len(best) > 1:
            return None, {
                "ambiguous_results": [
                    {"title": result["title"], "href": result["href"]}
                    for result in best[:5]
                ]
            }
        selected = best[0]
        anchors = page.locator("a[href]")
        for index in range(await anchors.count()):
            candidate = anchors.nth(index)
            try:
                if await candidate.get_attribute("href") == selected["href"] or (
                    await candidate.evaluate("(el) => el.href") == selected["href"]
                ):
                    return candidate, {
                        "tag": "a",
                        "role": "link",
                        "name": selected["title"],
                        "text": selected["text"],
                        "href": selected["href"],
                    }
            except PlaywrightError:
                continue
        return None

    async def _find_result_link(self, page, result_index: int, query: str = ""):
        if result_index < 1:
            return None
        results = await self._remember_search_context(page)
        if len(results) < result_index:
            return None
        selected = results[result_index - 1]
        anchors = page.locator("a[href]")
        for index in range(await anchors.count()):
            candidate = anchors.nth(index)
            try:
                if await candidate.evaluate("(el) => el.href") == selected["href"]:
                    return candidate, {
                        "tag": "a", "role": "link",
                        "name": selected["title"], "text": selected["text"],
                        "href": selected["href"],
                    }
            except PlaywrightError:
                continue
        return None

    @staticmethod
    def _roles_for_description(description: str) -> list[str]:
        description = (description or "").casefold()
        if any(term in description for term in ("search box", "search field", "search input")):
            return ["searchbox", "textbox", "combobox"]
        if "checkbox" in description or "check box" in description:
            return ["checkbox"]
        if "dropdown" in description or "select menu" in description:
            return ["combobox"]
        if any(term in description for term in ("heading", "headline", "section", "title")):
            return ["heading"]
        if any(term in description for term in ("link", "result", "article")):
            return ["link"]
        if "button" in description:
            return ["button"]
        return ["link", "button"]

    @staticmethod
    def _element_match_score(query: str, candidate: dict) -> int:
        tokens = [token for token in query.split() if len(token) > 1]
        if not tokens:
            return 0
        name = (candidate.get("name") or "").casefold()
        text = (candidate.get("text") or "").casefold()
        attributes = " ".join(
            str(candidate.get(key) or "")
            for key in ("href", "placeholder", "title")
        ).casefold()
        sources = f"{name} {text} {attributes}"
        coverage = sum(token in sources for token in tokens) / len(tokens)
        score = int(coverage * 70)
        if query in name:
            score += 30
        elif query in text:
            score += 20
        elif query in attributes:
            score += 12
        if candidate.get("disabled"):
            score -= 20
        return score

    async def _visual_find(self, page, description: str):
        cache_key = None
        try:
            screenshot = await page.screenshot(type="png")
            cache = getattr(self, "_visual_cache", None)
            if cache is None:
                cache = self._visual_cache = {}
            cache_key = (
                page.url,
                hashlib.sha256(screenshot).hexdigest(),
                _clean_element_description(description),
            )
            cached = cache.get(cache_key)
            if cached and time.monotonic() - cached[0] < 30:
                return cached[1]
            image_b64 = base64.b64encode(screenshot).decode("ascii")
            from or_client import client
            prompt = (
                f"Locate the visible browser element described as {description!r} in this "
                "screenshot. Return only its center point as x,y in screenshot pixels, "
                "or NOT_FOUND if no clear match exists."
            )
            response = await asyncio.wait_for(
                asyncio.to_thread(
                    client.vision,
                    prompt,
                    image_b64=image_b64,
                    mime="image/png",
                ),
                timeout=10,
            )
            if "NOT_FOUND" in response.upper():
                cache[cache_key] = (time.monotonic(), None)
                return None
            match = re.search(r"(\d+)\s*,\s*(\d+)", response)
            if not match:
                cache[cache_key] = (time.monotonic(), None)
                return None
            point = int(match.group(1)), int(match.group(2))
            cache[cache_key] = (time.monotonic(), point)
            while len(cache) > 32:
                cache.pop(next(iter(cache)))
            return point
        except Exception as exc:
            cache = getattr(self, "_visual_cache", None)
            if cache is not None and cache_key is not None:
                cache[cache_key] = (time.monotonic(), None)
            print(f"[Browser] Screenshot element search failed: {exc}")
            return None

    # ── Eylemler ─────────────────────────────────────────────────────────────

    async def _go_to(self, url: str, new_tab: bool = False) -> str:
        url = _resolve_website_url(url)
        current_page = getattr(self, "_page", None)
        if current_page and not current_page.is_closed():
            await self._page_snapshot(current_page, include_text=False)
        if new_tab:
            await self._launch_browser_if_needed()
            if self._context is None:
                self._context = await self._browser.new_context(
                    viewport=None,
                    user_agent=(
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/120.0.0.0 Safari/537.36"
                    )
                )
            self._previous_page = self._page
            page = await self._context.new_page()
            self._page = page
        else:
            page = await self._get_page()
        try:
            self._invalidate_content_cache(page)
            await page.goto(url, wait_until="domcontentloaded", timeout=15000)
            if new_tab:
                await page.bring_to_front()
            result = _format_navigation_result(url, page.url, await page.title())
            self._remember_action("go_to", page.url, await page.title())
            return f"New tab opened. {result}" if new_tab else result
        except PlaywrightTimeout:
            try:
                actual_url = page.url
                title = await page.title()
            except Exception:
                actual_url, title = "", ""
            return (
                f"Navigation timed out for {url}. Current URL: "
                f"{actual_url or 'unavailable'}"
                f"{'; page title: ' + title if title else ''}."
            )
        except Exception as e:
            return f"Navigation error: {e}"

    async def _search(self, query: str, engine: str = "google", new_tab: bool = False) -> str:
        if not query.strip():
            return "Search needs a non-empty query."
        navigation = await self._go_to(_search_url(query, engine), new_tab=new_tab)
        if "Website loaded:" not in navigation:
            return navigation
        page = getattr(self, "_page", None)
        if page is not None and not page.is_closed():
            await self._remember_search_context(page)
        results = await self._read_page()
        return f"{navigation}\n{results}"

    async def _switch_to_site(self, site: str) -> str:
        return await self._switch_tab(site=site)

    async def _switch_tab(
        self,
        index: int | None = None,
        site: str = "",
        description: str = "",
    ) -> str:
        await self._launch_browser_if_needed()
        if self._context is None:
            return "No browser tabs are available."
        pages = [page for page in self._context.pages if not page.is_closed()]
        if index is not None:
            if index < 1 or index > len(pages):
                return f"Tab {index} does not exist; there are {len(pages)} open tabs."
            selected = pages[index - 1]
        elif site:
            resolved_url = _resolve_website_url(site)
            target_site = _website_for_url(resolved_url)
            selected = next(
                (page for page in reversed(pages)
                 if _website_for_url(page.url) == target_site),
                None,
            )
            if selected is None:
                return f"No existing {site.title()} tab was found."
        elif description:
            query = _clean_element_description(description)
            selected = None
            for candidate in reversed(pages):
                title = await candidate.title()
                if query in f"{candidate.url} {title}".casefold():
                    selected = candidate
                    break
            if selected is None:
                return f"No existing tab matched {description!r}."
        elif self._previous_page in pages:
            selected = self._previous_page
        else:
            return "Specify a tab number, site, or description to switch tabs."

        if self._page and self._page is not selected:
            self._previous_page = self._page
        self._page = selected
        await selected.bring_to_front()
        return f"Switched to tab: {await selected.title()} ({selected.url})."

    async def _find(
        self,
        description: str,
        role: str | None = None,
        result_index: int | None = None,
        max_steps: int = 0,
    ) -> str:
        page = await self._get_page()
        await self._page_snapshot(page, include_text=False)
        steps = max(0, min(int(max_steps or 0), 10))
        for step in range(steps + 1):
            found = await self._find_element(page, description, role, result_index)
            if found:
                locator, info = found
                if locator is None and info.get("ambiguous_results"):
                    choices = "; ".join(
                        item["title"] for item in info["ambiguous_results"]
                    )
                    return f"More than one search result matched {description!r}: {choices}."
                await locator.scroll_into_view_if_needed(timeout=4000)
                return (
                    f"Found {info.get('role') or info.get('tag') or 'element'} "
                    f"{info.get('name') or info.get('text') or description!r} "
                    f"on {page.url}."
                )
            if step >= steps:
                break
            previous_y = await page.evaluate("window.scrollY")
            await page.mouse.wheel(0, 650)
            await page.wait_for_timeout(250)
            if await page.evaluate("window.scrollY") == previous_y:
                break
        suffix = f" after {steps} bounded scrolls" if steps else ""
        return f"Could not find {description!r}{suffix} on the current page."

    async def _click(
        self,
        selector=None,
        text=None,
        description: str = "",
        role: str | None = None,
        new_tab: bool = False,
        result_index: int | None = None,
        confirmed: bool = False,
        max_steps: int = 0,
    ) -> str:
        page = await self._get_page()
        await self._page_snapshot(page, include_text=False)
        target = description or text or selector or ""
        clean_target = _clean_element_description(target)
        if clean_target in {"that", "it", "previous"} and self._last_selected:
            found = await self._find_element(page, "", role, result_index)
        else:
            found = await self._find_element(page, target, role, result_index)

        if found and found[0] is None and found[1].get("ambiguous_results"):
            choices = "; ".join(
                f"{item['title']} ({item['href']})"
                for item in found[1]["ambiguous_results"]
            )
            return f"Multiple search results matched {target!r}: {choices}. Nothing was clicked."

        if not found and self._is_search_results_page(page):
            scroll_limit = max(0, min(int(max_steps or 3), 10))
            for _ in range(scroll_limit):
                previous_y = await page.evaluate("window.scrollY")
                await page.mouse.wheel(0, 650)
                await page.wait_for_timeout(250)
                if await page.evaluate("window.scrollY") == previous_y:
                    break
                found = await self._find_element(page, target, role, result_index)
                if found:
                    break

        if found and found[0] is None and found[1].get("ambiguous_results"):
            choices = "; ".join(
                f"{item['title']} ({item['href']})"
                for item in found[1]["ambiguous_results"]
            )
            return f"Multiple search results matched {target!r}: {choices}. Nothing was clicked."

        if not found and selector:
            locator = page.locator(selector).first
            try:
                if await locator.is_visible():
                    found = (locator, {"name": selector, "text": selector, "tag": "selector"})
            except Exception:
                found = None

        if not found:
            point = await self._visual_find(page, target)
            if not point:
                return f"Could not locate a matching element for {target!r}; nothing was clicked."
            width, height = await page.evaluate(
                "() => [window.innerWidth, window.innerHeight]"
            )
            if not (0 <= point[0] < width and 0 <= point[1] < height):
                return "Visual match was outside the current page viewport; nothing was clicked."
            await page.mouse.click(point[0], point[1])
            self._remember_action("visual_click", page.url, await page.title())
            return f"Clicked the visual match for {target!r}; result: {page.url}."

        locator, info = found
        if info.get("disabled"):
            return f"The matching element {target!r} is disabled; nothing was clicked."
        try:
            is_submit_control = await locator.evaluate(
                """el => {
                    const control = el.closest('button,input[type="submit"],input[type="image"]');
                    return !!control && (
                        control.type === 'submit' || control.type === 'image' ||
                        (!!control.form && control.getAttribute('role') === 'button')
                    );
                }"""
            )
        except Exception:
            is_submit_control = False
        if is_submit_control and not confirmed:
            return (
                f"{target!r} is a form submission control. I did not submit it; "
                "ask for explicit confirmation before submitting."
            )
        if new_tab and info.get("tag") not in {"a", "link"} and info.get("role") != "link":
            return f"The matching element {target!r} is not a link; it was not opened in a new tab."

        self._last_selected = {
            "name": info.get("name") or info.get("text") or target,
            "text": info.get("text") or "",
            "href": info.get("href") or "",
            "role": info.get("role") or "",
        }
        old_pages = set(self._context.pages)
        old_url = page.url
        old_title = await page.title()
        try:
            self._invalidate_content_cache(page)
            await locator.click(
                timeout=8000,
                modifiers=["Control"] if new_tab else [],
            )
            if new_tab:
                await page.wait_for_timeout(500)
                opened_pages = [candidate for candidate in self._context.pages
                                if candidate not in old_pages and not candidate.is_closed()]
                if not opened_pages:
                    return (
                        f"Clicked {self._last_selected['name']!r}, but Chrome did not "
                        "confirm a new tab."
                    )
                self._previous_page = page
                self._page = opened_pages[-1]
                await self._page.wait_for_load_state(
                    "domcontentloaded",
                    timeout=8000,
                )
                self._remember_action("open_link_new_tab", self._page.url, await self._page.title())
                return (
                    f"Opened existing link {self._last_selected['name']!r} in a new tab: "
                    f"{self._page.url} ({await self._page.title()})."
                )
            try:
                await page.wait_for_load_state("domcontentloaded", timeout=3500)
            except PlaywrightTimeout:
                pass
            self._remember_action("click", page.url, await page.title())
            if (
                (info.get("tag") == "a" or info.get("role") == "link")
                and page.url == old_url
                and await page.title() == old_title
            ):
                return (
                    f"Clicked {self._last_selected['name']!r}, but the page URL and title "
                    "did not change; destination navigation was not verified."
                )
            return (
                f"Clicked {self._last_selected['name']!r}. "
                f"Current page: {page.url} ({await page.title()})."
            )
        except Exception as exc:
            return f"Click failed for {target!r}: {exc}"

    async def _open_link(
        self,
        description: str,
        result_index: int | None = None,
    ) -> str:
        return await self._click(
            description=description,
            role="link",
            new_tab=True,
            result_index=result_index,
        )

    async def _type(self, selector=None, text: str = "", clear_first: bool = True) -> str:
        page = await self._get_page()
        await self._page_snapshot(page, include_text=False)
        self._invalidate_content_cache(page)
        try:
            if selector:
                element = page.locator(selector).first
            else:
                element = page.locator(":focus")
            if clear_first:
                await element.clear()
            await element.fill(text)
            return "Text filled into the focused page element; form was not submitted."
        except Exception as e:
            return f"Type error: {e}"

    async def _scroll(
        self,
        direction: str = "down",
        amount: int = 500,
        description: str = "",
        max_steps: int = 8,
    ) -> str:
        page = await self._get_page()
        await self._page_snapshot(page, include_text=False)
        self._invalidate_content_cache(page)
        direction = (direction or "down").casefold()
        if description:
            steps = max(1, min(int(max_steps or 8), 10))
            for step in range(steps + 1):
                found = await self._find_element(page, description)
                if found:
                    locator, info = found
                    await locator.scroll_into_view_if_needed(timeout=4000)
                    return (
                        f"Found and scrolled to {info.get('name') or info.get('text') or description!r} "
                        f"on {page.url} after {step} scrolls."
                    )
                if step == steps:
                    break
                previous_y = await page.evaluate("window.scrollY")
                await page.mouse.wheel(0, 650 if direction not in {"up", "top"} else -650)
                await page.wait_for_timeout(250)
                if await page.evaluate("window.scrollY") == previous_y:
                    return f"Reached the page boundary; {description!r} was not found."
            return f"Could not find {description!r} after {steps} bounded scrolls."

        if direction in {"bottom", "to bottom"}:
            await page.evaluate("window.scrollTo(0, document.documentElement.scrollHeight)")
            await page.wait_for_timeout(250)
            at_bottom = await page.evaluate(
                "window.scrollY + window.innerHeight >= document.documentElement.scrollHeight - 2"
            )
            return "Scrolled to the bottom." if at_bottom else "Bottom scroll was sent but not verified."
        if direction in {"top", "to top"}:
            await page.evaluate("window.scrollTo(0, 0)")
            await page.wait_for_timeout(250)
            at_top = await page.evaluate("window.scrollY === 0")
            return "Scrolled to the top." if at_top else "Top scroll was sent but not verified."

        y = max(100, min(int(amount or 500), 2000))
        if direction == "up":
            y = -y
        before = await page.evaluate("window.scrollY")
        await page.mouse.wheel(0, y)
        await page.wait_for_timeout(200)
        after = await page.evaluate("window.scrollY")
        if after == before:
            return f"Page did not move when scrolling {direction}; it may be at a boundary."
        return f"Scrolled {direction} on {page.url}."

    async def _press(
        self,
        key: str,
        confirmed: bool = False,
        description: str = "",
        role: str | None = None,
    ) -> str:
        page = await self._get_page()
        await self._page_snapshot(page, include_text=False)
        self._invalidate_content_cache(page)
        try:
            if (
                key.casefold() in {"enter", "return"}
                and not confirmed
                and role != "searchbox"
                and "search" not in (description or "").casefold()
            ):
                focus_state = await page.evaluate(
                    """() => {
                        const element = document.activeElement;
                        return {
                            form: !!(element && element.form),
                            search: !!element && (
                                element.type === 'search' ||
                                element.getAttribute('role') === 'searchbox'
                            )
                        };
                    }"""
                )
                if focus_state["form"] and not focus_state["search"]:
                    return (
                        "Enter was not sent because a form field is focused. "
                        "Use an explicit search action or confirm form submission."
                    )
            await page.keyboard.press(key)
            return f"Pressed: {key}"
        except Exception as e:
            return f"Key error: {e}"

    async def _get_text(self) -> str:
        return await self._read_page()

    async def _fill_form(self, fields: dict | list | None) -> str:
        page = await self._get_page()
        await self._page_snapshot(page, include_text=False)
        self._invalidate_content_cache(page)
        results = []
        field_pairs = _form_field_pairs(fields)
        if not field_pairs:
            return "No form fields were supplied; nothing was filled."
        for selector, value in field_pairs:
            locator = None
            for locate in (
                lambda: page.get_by_label(selector, exact=False),
                lambda: page.get_by_placeholder(selector, exact=False),
                lambda: page.locator(selector),
            ):
                try:
                    candidate = locate().first
                    if await candidate.count() and await candidate.is_visible():
                        locator = candidate
                        break
                except Exception:
                    continue
            if locator is None:
                results.append(f"Could not locate field {selector!r}")
                continue
            try:
                await locator.fill(str(value))
                results.append(f"Filled {selector!r}")
            except Exception as exc:
                results.append(f"Could not fill {selector!r}: {exc}")
        return "Form fields processed without submission: " + "; ".join(results)

    async def _select_option(self, description: str, value: str) -> str:
        page = await self._get_page()
        await self._page_snapshot(page, include_text=False)
        self._invalidate_content_cache(page)
        found = await self._find_element(page, description, "combobox")
        if not found:
            return f"Could not find dropdown {description!r}."
        locator, _ = found
        try:
            await locator.select_option(value)
            return f"Selected {value!r} in {description!r}."
        except Exception as exc:
            return f"Could not select {value!r} in {description!r}: {exc}"

    async def _set_checked(self, description: str, checked: bool = True) -> str:
        page = await self._get_page()
        await self._page_snapshot(page, include_text=False)
        self._invalidate_content_cache(page)
        found = await self._find_element(page, description, "checkbox")
        if not found:
            return f"Could not find checkbox {description!r}."
        locator, _ = found
        try:
            if checked:
                await locator.check()
            else:
                await locator.uncheck()
            return f"Checkbox {description!r} is now {'checked' if checked else 'unchecked'}."
        except Exception as exc:
            return f"Could not update checkbox {description!r}: {exc}"

    async def _download(self, description: str, save_path: str = "") -> str:
        page = await self._get_page()
        await self._page_snapshot(page, include_text=False)
        self._invalidate_content_cache(page)
        found = await self._find_element(page, description, "link")
        if not found:
            return f"Could not find download link {description!r}."
        locator, _ = found
        try:
            async with page.expect_download(timeout=10000) as download_info:
                await locator.click(timeout=8000)
            download = await download_info.value
            destination = Path(save_path) if save_path else Path.home() / "Downloads" / download.suggested_filename
            if destination.exists():
                return f"Download started but not saved; destination already exists: {destination}"
            destination.parent.mkdir(parents=True, exist_ok=True)
            await download.save_as(str(destination))
            return f"Downloaded {download.suggested_filename} to {destination}."
        except Exception as exc:
            return f"Download failed for {description!r}: {exc}"

    async def _back(self) -> str:
        page = await self._get_page()
        await self._page_snapshot(page, include_text=False)
        self._invalidate_content_cache(page)
        try:
            response = await page.go_back(wait_until="domcontentloaded", timeout=10000)
            if response is None:
                return "There is no previous page in this tab."
            self._remember_action("back", page.url, await page.title())
            return f"Returned to {page.url} ({await page.title()})."
        except Exception as exc:
            return f"Could not go back in this tab: {exc}"

    async def _forward(self) -> str:
        page = await self._get_page()
        self._invalidate_content_cache(page)
        try:
            response = await page.go_forward(wait_until="domcontentloaded", timeout=10000)
            if response is None:
                return "There is no forward page in this tab."
            return f"Moved forward to {page.url} ({await page.title()})."
        except Exception as exc:
            return f"Could not go forward in this tab: {exc}"

    async def _smart_click(self, description: str) -> str:
        return await self._click(description=description)

    async def _smart_type(self, description: str, text: str) -> str:
        page = await self._get_page()
        await self._page_snapshot(page, include_text=False)
        for method, locator in [
            ("placeholder", page.get_by_placeholder(description, exact=False)),
            ("label",       page.get_by_label(description, exact=False)),
        ]:
            try:
                el = locator.first
                if await el.count() and await el.is_visible():
                    await el.fill(text)
                    return f"Filled {description!r} via {method}; form was not submitted."
            except Exception:
                continue
        found = await self._find_element(page, description, "textbox")
        if not found:
            found = await self._find_element(page, description, "searchbox")
        if not found:
            return f"Could not find input: {description!r}"
        try:
            await found[0].fill(text)
            return f"Filled {description!r}; form was not submitted."
        except Exception as exc:
            return f"Could not fill input {description!r}: {exc}"

    async def _close_browser(self) -> str:
        if self._using_cdp:
            return "The existing Chrome session is attached; it was left open."
        if self._browser:
            await self._browser.close()
            self._browser = None
            self._context = None
            self._page    = None
            self._previous_page = None

        if self._playwright:
            await self._playwright.stop()
            self._playwright = None

        return "Browser closed."


# ── Singleton browser thread ─────────────────────────────────────────────────

_bt         = _BrowserThread()
_bt_started = False
_bt_lock    = threading.Lock()


def _ensure_started():
    global _bt_started
    with _bt_lock:
        if not _bt_started:
            _bt.start()
            _bt_started = True


def _run_page_element_click(
    parameters: dict,
    player=None,
    chrome_session: bool = False,
    use_dom: bool = True,
) -> str:
    action = "click_new_tab" if parameters.get("new_tab") else "click"
    if chrome_session and not use_dom:
        result = _native_chrome_action(action, parameters)
    else:
        result = _bt.run(
            _bt._click(
                selector=parameters.get("selector"),
                text=parameters.get("text"),
                description=parameters.get("description", ""),
                role=parameters.get("role"),
                new_tab=bool(parameters.get("new_tab")),
                result_index=parameters.get("result_index"),
                confirmed=bool(parameters.get("confirmed", False)),
                max_steps=parameters.get("max_steps", 0),
            ),
            timeout=25,
        )
    return _finish_browser_action(result, player)


def find_and_click_page_element(
    description: str,
    *,
    selector: str | None = None,
    text: str | None = None,
    role: str | None = None,
    new_tab: bool = False,
    result_index: int | None = None,
    confirmed: bool = False,
    max_steps: int = 0,
    browser: str | None = None,
    player=None,
    _context: tuple[bool, bool] | None = None,
) -> str:
    """Find, validate, click, and verify a described element in the active page."""
    parameters = {
        "action": "click_new_tab" if new_tab else "click",
        "description": description,
        "selector": selector,
        "text": text,
        "role": role,
        "new_tab": new_tab,
        "result_index": result_index,
        "confirmed": confirmed,
        "max_steps": max_steps,
    }
    try:
        if _context is None:
            explicit_chrome = (browser or "").strip().casefold() in {
                "chrome", "google chrome",
            }
            chrome_session = (
                (explicit_chrome or (
                    not browser and _ACTIVE_BROWSER == "chrome"
                ))
                and platform.system() == "Windows"
            )
            _ensure_started()
            use_dom = True
            if chrome_session:
                try:
                    use_dom = bool(_bt.run(_bt._connect_chrome_cdp(), timeout=8))
                except Exception as exc:
                    print(f"[Browser] Could not attach to Chrome CDP: {exc}")
                    use_dom = False
        else:
            chrome_session, use_dom = _context
        return _run_page_element_click(parameters, player, chrome_session, use_dom)
    except Exception as exc:
        print(f"[Browser] Page-element click failed: {exc}")
        return f"Page-element click failed for {description!r}: {exc}"


# ── Public API ───────────────────────────────────────────────────────────────

def _browser_control_dispatch(
    parameters:     dict,
    response=None,
    player=None,
    session_memory=None
) -> str:
    """Run a deterministic browser action, preferring CDP for an existing Chrome."""
    parameters = parameters or {}
    action = parameters.get("action", "").lower().strip()
    browser = (parameters.get("browser") or "").strip().casefold()
    global _ACTIVE_BROWSER
    if browser in {"chrome", "google chrome"}:
        _ACTIVE_BROWSER = "chrome"
    elif browser:
        _ACTIVE_BROWSER = None
    chrome_session = (
        (browser in {"chrome", "google chrome"} or (
            not browser and _ACTIVE_BROWSER == "chrome"
        ))
        and platform.system() == "Windows"
    )
    result = "Unknown action."

    try:
        if chrome_session and action in {"go_to", "search"}:
            if action == "go_to":
                target = _resolve_website_url(
                    parameters.get("site") or parameters.get("url", "")
                )
            else:
                target = _search_url(
                    parameters.get("query", ""),
                    parameters.get("engine", "google"),
                )
            result = _chrome_navigate(target, bool(parameters.get("new_tab", False)))
            if action == "search" and "Website loaded:" in result:
                page_results = _read_chrome_search_results()
                result = f"{result}\n{page_results}"
            return _finish_browser_action(result, player)

        if chrome_session and action == "switch_tab" and parameters.get("site"):
            result = _chrome_switch_to_site(parameters.get("site", ""))
            return _finish_browser_action(result, player)

        _ensure_started()
        use_dom = True
        if chrome_session:
            try:
                use_dom = bool(_bt.run(_bt._connect_chrome_cdp(), timeout=8))
            except Exception as exc:
                print(f"[Browser] Could not attach to Chrome CDP: {exc}")
                use_dom = False

        if chrome_session and not use_dom:
            if action in {"click", "smart_click", "click_new_tab", "open_link"}:
                return find_and_click_page_element(
                    parameters.get("description") or parameters.get("text", ""),
                    selector=parameters.get("selector"),
                    text=parameters.get("text"),
                    role=parameters.get("role"),
                    new_tab=(
                        action in {"click_new_tab", "open_link"}
                        or bool(parameters.get("new_tab", False))
                    ),
                    result_index=parameters.get("result_index"),
                    confirmed=bool(parameters.get("confirmed", False)),
                    max_steps=parameters.get("max_steps", 0),
                    browser=browser,
                    player=player,
                    _context=(chrome_session, use_dom),
                )
            result = _native_chrome_action(action, parameters)
            return _finish_browser_action(result, player)

        if action == "go_to":
            target = parameters.get("site") or parameters.get("url", "")
            result = _bt.run(
                _bt._go_to(target, bool(parameters.get("new_tab", False))),
                timeout=25,
            )

        elif action == "search":
            result = _bt.run(
                _bt._search(
                    parameters.get("query", ""),
                    parameters.get("engine", "google"),
                    bool(parameters.get("new_tab", False)),
                ),
                timeout=25,
            )

        elif action == "switch_tab":
            result = _bt.run(
                _bt._switch_tab(
                    index=parameters.get("tab_index"),
                    site=parameters.get("site", ""),
                    description=parameters.get("description", ""),
                ),
                timeout=15,
            )

        elif action in {"inspect", "inspect_page"}:
            result = _bt.run(_bt._inspect(), timeout=20)

        elif action in {"read", "get_text"}:
            result = _bt.run(
                _bt._read_page(parameters.get("description", "")),
                timeout=25,
            )

        elif action == "find":
            result = _bt.run(
                _bt._find(
                    parameters.get("description", ""),
                    role=parameters.get("role"),
                    result_index=parameters.get("result_index"),
                    max_steps=parameters.get("max_steps", 0),
                ),
                timeout=25,
            )

        elif action in {"click", "smart_click", "click_new_tab", "open_link"}:
            return find_and_click_page_element(
                parameters.get("description") or parameters.get("text", ""),
                selector=parameters.get("selector"),
                text=parameters.get("text"),
                role=parameters.get("role"),
                new_tab=(
                    action in {"click_new_tab", "open_link"}
                    or bool(parameters.get("new_tab", False))
                ),
                result_index=parameters.get("result_index"),
                confirmed=bool(parameters.get("confirmed", False)),
                max_steps=parameters.get("max_steps", 0),
                browser=browser,
                player=player,
                _context=(chrome_session, use_dom),
            )

        elif action in {"type", "smart_type"}:
            if action == "smart_type" or parameters.get("description"):
                result = _bt.run(
                    _bt._smart_type(
                        parameters.get("description", ""),
                        parameters.get("text", ""),
                    ),
                    timeout=20,
                )
            else:
                result = _bt.run(
                    _bt._type(
                        selector=parameters.get("selector"),
                        text=parameters.get("text", ""),
                        clear_first=parameters.get("clear_first", True),
                    ),
                    timeout=20,
                )

        elif action == "scroll":
            result = _bt.run(
                _bt._scroll(
                    direction=parameters.get("direction", "down"),
                    amount=parameters.get("amount", 500),
                    description=parameters.get("description", ""),
                    max_steps=parameters.get("max_steps", 8),
                ),
                timeout=25,
            )

        elif action == "fill_form":
            result = _bt.run(
                _bt._fill_form(parameters.get("fields", {})),
                timeout=25,
            )

        elif action == "select":
            result = _bt.run(
                _bt._select_option(
                    parameters.get("description", ""),
                    parameters.get("value", ""),
                ),
                timeout=20,
            )

        elif action in {"check", "uncheck"}:
            result = _bt.run(
                _bt._set_checked(
                    parameters.get("description", ""),
                    checked=action == "check",
                ),
                timeout=20,
            )

        elif action == "download":
            result = _bt.run(
                _bt._download(
                    parameters.get("description", ""),
                    parameters.get("save_path", ""),
                ),
                timeout=25,
            )

        elif action == "back":
            result = _bt.run(_bt._back(), timeout=15)

        elif action == "forward":
            result = _bt.run(_bt._forward(), timeout=15)

        elif action == "press":
            result = _bt.run(
                _bt._press(
                    parameters.get("key", "Enter"),
                    confirmed=bool(parameters.get("confirmed", False)),
                    description=parameters.get("description", ""),
                    role=parameters.get("role"),
                ),
                timeout=15,
            )

        elif action == "close":
            result = _bt.run(_bt._close_browser(), timeout=15)

        else:
            result = f"Unknown action: {action}"

    except concurrent.futures.TimeoutError:
        result = f"Browser action {action!r} timed out."
    except Exception as e:
        result = f"Browser error during {action or 'request'}: {e}"

    return _finish_browser_action(result, player)


def _capture_browser_target():
    from actions.window_context import (
        capture_foreground_window,
        capture_window,
    )

    active = capture_foreground_window()
    chrome_windows = _get_chrome_windows() if platform.system() == "Windows" else []
    chrome_handles = {
        int(getattr(window, "_hWnd", 0) or 0)
        for window in chrome_windows
    }
    if active and active.hwnd in chrome_handles:
        return active
    if len(chrome_handles) == 1:
        return capture_window(next(iter(chrome_handles)))
    if active and (
        "chrome" in active.class_name.casefold()
        or "chrome" in active.title.casefold()
    ):
        return active
    return None


_BROWSER_CONTEXT_ACTIONS = {
    "go_to",
    "search",
    "switch_tab",
    "click",
    "smart_click",
    "click_new_tab",
    "open_link",
    "type",
    "smart_type",
    "scroll",
    "fill_form",
    "select",
    "check",
    "uncheck",
    "download",
    "back",
    "forward",
    "press",
    "close",
}


def browser_control(
    parameters: dict,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    parameters = parameters or {}
    action = str(parameters.get("action", "")).lower().strip()
    result = _browser_control_dispatch(
        parameters,
        response=response,
        player=player,
        session_memory=session_memory,
    )
    if action in _BROWSER_CONTEXT_ACTIONS:
        from actions.window_context import record_action

        record_action(
            f"browser_control:{action}",
            parameters,
            _capture_browser_target(),
        )
    return result


def _finish_browser_action(result: str, player=None) -> str:
    print(f"[Browser] {result[:160]}")
    if player:
        player.write_log(f"[browser] {result[:90]}")
    return result