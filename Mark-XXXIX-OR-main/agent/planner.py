import json
import re
import sys
from pathlib import Path


def get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


BASE_DIR        = get_base_dir()
API_CONFIG_PATH = BASE_DIR / "config" / "api_keys.json"

AVAILABLE_TOOLS = frozenset({
    "open_app",
    "web_search",
    "game_updater",
    "browser_control",
    "file_controller",
    "cmd_control",
    "code_helper",
    "dev_agent",
    "screen_process",
    "send_message",
    "reminder",
    "youtube_video",
    "weather_report",
    "computer_settings",
    "desktop_control",
    "computer_control",
    "flight_finder",
})

_OPEN_AND_TYPE_PATTERN = re.compile(
    r"^\s*(?:please\s+)?(?:open|launch|start)\s+"
    r"(?P<app>.+?)\s+(?:and(?:\s+then)?|then)\s+"
    r"(?:write|type|enter)\s+(?P<text>.+?)\s*[.!?]*\s*$",
    re.IGNORECASE | re.DOTALL,
)
_DESKTOP_CONTEXT_COMMAND_PATTERN = re.compile(
    r"^\s*(?:please\s+)?(?P<verb>undo|revert|repeat|redo|continue)\b(?P<rest>.*)$",
    re.IGNORECASE | re.DOTALL,
)
_SCREEN_CLICK_PATTERN = re.compile(
    r"^\s*(?:please\s+)?(?P<verb>double[\s-]?click|right[\s-]?click|click)\s+(?P<target>.+?)\s*[.!?]*\s*$",
    re.IGNORECASE | re.DOTALL,
)
_SCREEN_SCROLL_PATTERN = re.compile(
    r"^\s*(?:please\s+)?(?:keep\s+)?scroll(?:ing)?\s+(?P<direction>up|down)"
    r"(?P<rest>.*?)\s*[.!?]*\s*$",
    re.IGNORECASE,
)
_SCREEN_COORDINATE_PATTERNS = (
    re.compile(
        r"\b(?:at|coordinates?|position)\s*[:=]?\s*\(?\s*(\d{1,5})\s*[, ]\s*(\d{1,5})\s*\)?",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bclick\s+\(?\s*(\d{1,5})\s*[, ]\s*(\d{1,5})\s*\)?",
        re.IGNORECASE,
    ),
    re.compile(
        r"\bx\s*[:=]?\s*(\d{1,5})\s*[, ]+\s*y\s*[:=]?\s*(\d{1,5})\b",
        re.IGNORECASE,
    ),
)
_KNOWN_WINDOW_NAMES = (
    "File Explorer", "OneNote", "Notepad", "Chrome", "Paint", "Edge",
    "Settings", "Word", "Excel",
)


def extract_explicit_screen_coordinates(text: str) -> tuple[int, int] | None:
    if not isinstance(text, str):
        return None
    for pattern in _SCREEN_COORDINATE_PATTERNS:
        match = pattern.search(text)
        if match:
            return int(match.group(1)), int(match.group(2))
    return None


def _single_computer_control_step(goal: str, action: str, parameters: dict) -> dict:
    return {
        "goal": goal,
        "steps": [
            {
                "step": 1,
                "tool": "computer_control",
                "description": f"Perform the requested {action.replace('_', ' ')} interaction",
                "parameters": {"action": action, **parameters},
                "critical": True,
            }
        ],
    }


def _screen_interaction_plan(goal: str) -> dict | None:
    normalized = goal.strip()
    if re.fullmatch(
        r"(?:please\s+)?(?:stop|halt|cancel)\s+scroll(?:ing)?[.! ]*",
        normalized,
        re.IGNORECASE,
    ):
        return _single_computer_control_step(goal, "stop_scroll", {})

    match = _SCREEN_CLICK_PATTERN.match(normalized)
    if match:
        verb = re.sub(r"[\s-]+", " ", match.group("verb").casefold())
        target = match.group("target").strip().strip("\"'")
        title = ""
        for app_name in _KNOWN_WINDOW_NAMES:
            suffix = re.search(
                rf"\s+in\s+(?:the\s+)?{re.escape(app_name)}\s*$",
                target,
                re.IGNORECASE,
            )
            if suffix:
                target = target[:suffix.start()].strip()
                title = app_name
                break

        coordinates = extract_explicit_screen_coordinates(target)
        if coordinates:
            parameters = {
                "x": coordinates[0],
                "y": coordinates[1],
            }
            if title:
                parameters["title"] = title
            return _single_computer_control_step(
                goal,
                "screen_click",
                parameters,
            )

        parameters = {"description": target}
        if title:
            parameters["title"] = title
        if verb == "right click":
            parameters["button"] = "right"
        elif verb == "double click":
            parameters["clicks"] = 2
        return _single_computer_control_step(goal, "screen_click", parameters)

    if re.fullmatch(
        r"(?:please\s+)?(?:open\s+)?(?:the\s+)?next\s+tab[.! ]*",
        normalized,
        re.IGNORECASE,
    ):
        return _single_computer_control_step(
            goal, "navigate", {"direction": "next_tab"}
        )
    if re.fullmatch(
        r"(?:please\s+)?(?:open\s+)?(?:the\s+)?previous\s+tab[.! ]*",
        normalized,
        re.IGNORECASE,
    ):
        return _single_computer_control_step(
            goal, "navigate", {"direction": "previous_tab"}
        )
    if re.fullmatch(
        r"(?:please\s+)?(?:go\s+)?back[.! ]*",
        normalized,
        re.IGNORECASE,
    ):
        return _single_computer_control_step(
            goal, "navigate", {"direction": "back"}
        )
    if re.fullmatch(
        r"(?:please\s+)?(?:go\s+)?forward[.! ]*",
        normalized,
        re.IGNORECASE,
    ):
        return _single_computer_control_step(
            goal, "navigate", {"direction": "forward"}
        )
    if re.fullmatch(
        r"(?:please\s+)?(?:go\s+to\s+)?(?:the\s+)?next\s+page[.! ]*",
        normalized,
        re.IGNORECASE,
    ):
        return _single_computer_control_step(
            goal, "navigate", {"direction": "next_page"}
        )
    if re.fullmatch(
        r"(?:please\s+)?(?:go\s+to\s+)?(?:the\s+)?previous\s+page[.! ]*",
        normalized,
        re.IGNORECASE,
    ):
        return _single_computer_control_step(
            goal, "navigate", {"direction": "previous_page"}
        )

    continuous = re.fullmatch(
        r"(?:please\s+)?(?:keep|continue)\s+scrolling\s+(?P<direction>up|down)"
        r"(?:\s+until\s+i\s+say\s+stop)?[.! ]*",
        normalized,
        re.IGNORECASE,
    )
    if continuous:
        return _single_computer_control_step(
            goal,
            "scroll_continuously",
            {"direction": continuous.group("direction").casefold()},
        )

    match = _SCREEN_SCROLL_PATTERN.match(normalized)
    if match:
        direction = match.group("direction").casefold()
        rest = match.group("rest").casefold().strip()
        if re.search(r"\bto\s+the\s+bottom\b", rest):
            return _single_computer_control_step(
                goal, "scroll_to_edge", {"direction": "down"}
            )
        if re.search(r"\bto\s+the\s+top\b", rest):
            return _single_computer_control_step(
                goal, "scroll_to_edge", {"direction": "up"}
            )
        if rest:
            count_match = re.search(
                r"\b(\d+|one|two|three|four|five|six|seven|eight|nine|ten)"
                r"\s+times?\b",
                rest,
            )
            if count_match:
                number_words = {
                    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
                    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
                }
                raw_count = count_match.group(1)
                amount = number_words.get(raw_count, int(raw_count) if raw_count.isdigit() else 3)
            elif re.search(r"\b(a little|slightly|a bit)\b", rest):
                amount = 1
            else:
                return None
        else:
            amount = 3
        return _single_computer_control_step(
            goal,
            "scroll",
            {"direction": direction, "amount": amount},
        )
    return None


def build_desktop_command_plan(goal: str) -> dict | None:
    """Build deterministic plans for desktop context and app-and-typing requests."""
    if not isinstance(goal, str):
        return None
    screen_plan = _screen_interaction_plan(goal)
    if screen_plan:
        return screen_plan

    context_match = _DESKTOP_CONTEXT_COMMAND_PATTERN.match(goal)
    if context_match:
        rest = context_match.group("rest").strip()
        if not rest or re.search(
            r"\b(that|it|task|action|previous|last|where|left off|in|within)\b",
            rest,
            re.IGNORECASE,
        ):
            verb = context_match.group("verb").casefold()
            action = "undo" if verb in {"undo", "revert"} else (
                "repeat" if verb in {"repeat", "redo"} else "continue"
            )
            target_match = re.search(
                r"\b(?:in|within)\s+(?:the\s+)?(?P<title>[A-Za-z0-9][A-Za-z0-9 ._'-]{0,79})",
                rest,
                re.IGNORECASE,
            )
            parameters = {"action": action}
            if target_match:
                parameters["title"] = target_match.group("title").strip().rstrip(" .!?")
            return {
                "goal": goal,
                "steps": [
                    {
                        "step": 1,
                        "tool": "computer_control",
                        "description": f"{action.capitalize()} the most recent desktop action in its original window",
                        "parameters": parameters,
                        "critical": True,
                    }
                ],
            }

    match = _OPEN_AND_TYPE_PATTERN.match(goal)
    if not match:
        return None

    app_name = match.group("app").strip().strip("\"'")
    text = match.group("text").strip().strip("\"'")
    text = re.sub(r"[.!?]+\s*$", "", text).rstrip()
    if not app_name or not text:
        return None

    actions = [
        (
            "open_app",
            f"Open {app_name} and verify its window is available",
            {"app_name": app_name},
        ),
        (
            "computer_control",
            f"Wait for {app_name} to become ready",
            {"action": "wait", "seconds": 1.0},
        ),
        (
            "computer_control",
            f"Focus the {app_name} window",
            {"action": "focus_window", "title": app_name},
        ),
        (
            "computer_control",
            f"Type the requested text into {app_name}",
            {"action": "type", "text": text},
        ),
        (
            "computer_control",
            f"Verify the text is visible in {app_name}",
            {"action": "verify_text", "text": text, "title": app_name},
        ),
    ]
    return {
        "goal": goal,
        "steps": [
            {
                "step": index,
                "tool": tool,
                "description": description,
                "parameters": parameters,
                "critical": True,
            }
            for index, (tool, description, parameters) in enumerate(actions, start=1)
        ],
    }


class PlanValidationError(ValueError):
    pass


def validate_plan(plan: object) -> dict:
    if not isinstance(plan, dict):
        raise PlanValidationError("Plan must be a JSON object.")

    steps = plan.get("steps")
    if not isinstance(steps, list):
        raise PlanValidationError("Plan must contain a steps list.")

    for index, step in enumerate(steps, start=1):
        if not isinstance(step, dict):
            raise PlanValidationError(f"Plan step {index} must be an object.")

        tool = step.get("tool")
        if not isinstance(tool, str) or not tool.strip():
            raise PlanValidationError(f"Plan step {index} is missing a tool name.")
        if tool == "generated_code":
            raise PlanValidationError(
                f"Plan step {index} requests generated_code, which is disabled."
            )
        if tool not in AVAILABLE_TOOLS:
            raise PlanValidationError(
                f"Plan step {index} uses unknown tool {tool!r}."
            )

        parameters = step.get("parameters", {})
        if not isinstance(parameters, dict):
            raise PlanValidationError(
                f"Plan step {index} parameters must be an object."
            )

    return plan


PLANNER_PROMPT = """You are the planning module of MARK XXV, a personal AI assistant.
Your job: break any user goal into a sequence of steps using ONLY the tools listed below.

ABSOLUTE RULES:
- NEVER use generated_code or write Python scripts. It does not exist.
- NEVER reference previous step results in parameters. Every step is independent.
- Use web_search for ANY information retrieval, research, or current data.
- NEVER use web_search for opening applications or performing desktop actions. For a request to
  open an app and write/type text, use the sequential desktop workflow: open_app, wait, focus_window,
  type, then verify_text.
- For "undo", "revert", "repeat", or "continue" requests referring to a previous desktop action,
  use computer_control with the matching context action. Never send Ctrl+Z directly to the active
  window; the action history restores and verifies the recorded HWND/PID first.
- Use file_controller to save content to disk.
- Use cmd_control to open files or run system commands.
- Execute every step sequentially; do not combine UI actions into simultaneous calls.
- For important desktop actions, use computer_control observe or screen_click to check the live screen.
- Use open_app for launching applications, then computer_control for keyboard, mouse, and visual actions.
- For any natural-language Paint drawing request, use computer_control action draw_object and pass
  the exact subject from the latest user request in description. It plans reusable lines, shapes,
  curves, and colors, then verifies actual canvas changes. Do not use agent_task or stale examples
  for Paint drawings.
- If an active Paint drawing exists, route follow-up edits through draw_object with the exact latest
  modification request. Keep the existing drawing context and produce only the requested new strokes.
- Ask for user confirmation before sending messages, deleting files, or overwriting existing files.
- Ask for user confirmation before cleaning or organizing the desktop, using shell keyboard input,
  reading the clipboard, or closing/saving an application state that may contain unsaved changes.
- Never pass confirmation parameters until the user explicitly confirms in a separate turn.
- Max 8 steps. Use the minimum steps needed.

AVAILABLE TOOLS AND THEIR PARAMETERS:

open_app
  app_name: string (required) — application display name, e.g. Paint, Notepad, Chrome, Word

web_search
  query: string (required) — write a clear, focused search query
  mode: "search" or "compare" (optional, default: search)
  items: list of strings (optional, for compare mode)
  aspect: string (optional, for compare mode)

game_updater
  action: "update" | "install" | "list" | "download_status" | "schedule" (required)
  platform: "steam" | "epic" | "both" (optional, default: both)
  game_name: string (optional)
  app_id: string (optional)
  shutdown_when_done: boolean (optional)

browser_control
  action: "go_to" | "search" | "click" | "type" | "scroll" | "get_text" | "press" | "close" (required)
  url: string (for go_to)
  query: string (for search)
  text: string (for click/type)
  direction: "up" | "down" (for scroll)

file_controller
  action: "open_folder" | "write" | "create_file" | "read" | "list" | "delete" | "move" | "copy" | "find" | "disk_usage" (required)
  path: string — use "desktop" for Desktop folder
  name: string — folder name for open_folder (e.g. "ZK Fresh", "Downloads", "Documents"); filename for other relevant actions
  content: string — file content (for write/create_file)
  For "Open ZK Fresh from my desktop", use open_folder with name "ZK Fresh" and path "desktop".
  Use open_folder to launch a folder in Windows File Explorer. Do not use list to open a folder;
  list returns its contents, and find searches for files.

cmd_control
  task: string (required) — natural language description of what to do
  visible: boolean (optional)

computer_settings
  action: string (required)
  description: string — natural language description
  value: string (optional)
  confirmed: boolean — only after the user explicitly confirms the exact operation in a separate turn

computer_control
  action: "type" | "smart_type" | "click" | "double_click" | "right_click" | "hotkey" | "press" | "scroll" | "scroll_continuously" | "scroll_to_edge" | "stop_scroll" | "navigate" | "move" | "drag" | "draw_path" | "draw_object" | "paste" | "screenshot" | "observe" | "active_window" | "maximize_window" | "focus_window" | "screen_find" | "screen_click" | "wait" | "verify_text" | "undo" | "revert" | "repeat" | "continue" (required)
  text: string (for type/paste; Unicode and multiline text supported)
  x, y: int (for click)
  keys: string (for hotkey, e.g. "ctrl+c")
  key: string (for press)
  direction: "up" | "down" (for scroll; supported page/tab direction for navigate)
  description: string (for screen_find/screen_click; use a unique visible target)
  button: "left" | "right" and clicks: 1 | 2 (for screen_click)
  max_seconds: number from 0.1 to 30 (for scroll_continuously)
  title: string (optional window title for focus_window/maximize_window)
  seconds: number (for wait)
  points: list of {x, y} coordinates (for draw_path)
  confirmed: boolean — only after the user explicitly confirms the exact operation in a separate turn

Desktop UI task patterns:
- Paint drawing: computer_control(action="draw_object", description="<requested subject>"); the action
  opens or focuses Paint, creates an object-neutral plan, draws it, and verifies visible changes.
- Paint edit: computer_control(action="draw_object", description="<latest modification>"); preserve
  the current session and apply only the requested incremental change.
- Typing into an app: open_app(app) → wait → observe/active_window → computer_control(type, text).
- For "open [app] and write/type [text]", perform open_app → wait → focus_window → type → verify_text
  in order. Never route this request to web_search or count typing as successful until verify_text succeeds.
- For undo/repeat/continue, use computer_control with action undo/repeat/continue and optional
  title when the user explicitly names a window; do not construct Ctrl+Z or act on the current window.
- For interface-dependent steps, observe the screen and use screen_click instead of guessing coordinates.
- For visible controls in any Windows application, use screen_click with a unique target description.
  Accessibility is preferred, with a window-scoped screenshot fallback. Ask if the target is
  ambiguous. Use coordinates only when the user explicitly gives a location or coordinates.
- Use navigate to identify visible navigation controls or accessible adjacent tabs; do not assume
  the same keyboard shortcut works in every application. Continuous scrolling runs separately,
  stops on a user stop/halt command, and has a 30-second limit.
- For browser searches, prefer browser_control rather than typing blindly into a browser window.

screen_process
  text: string (required) — what to analyze or ask about the screen
  angle: "screen" | "camera" (optional)

send_message
  receiver: string (required)
  message_text: string (required)
  platform: string (required)

reminder
  date: string YYYY-MM-DD (required)
  time: string HH:MM (required)
  message: string (required)

desktop_control
  action: "wallpaper" | "wallpaper_url" | "current_wallpaper" | "organize" | "clean" | "list" | "stats" | "task" (required)
  path: string (optional)
  url: string (optional)
  mode: "by_type" | "by_date" (optional)
  task: string (optional)
  confirmed: boolean — only after the user explicitly confirms this exact operation in a separate turn

youtube_video
  action: "play" | "summarize" | "trending" (required)
  query: string (for play)

weather_report
  city: string (required)

flight_finder
  origin: string (required)
  destination: string (required)
  date: string (required)

code_helper
  action: "write" | "edit" | "run" | "explain" (required)
  description: string (required)
  language: string (optional)
  output_path: string (optional)
  file_path: string (optional)

dev_agent
  description: string (required)
  language: string (optional)
EXAMPLES:

Goal: "research mechanical engineering and save it to a notepad file"
Steps:

web_search | query: "mechanical engineering overview definition history"
web_search | query: "mechanical engineering applications and future trends"
file_controller | action: write, path: desktop, name: mechanical_engineering.txt, content: "MECHANICAL ENGINEERING RESEARCH\n\nThis file will be filled with web research results."
cmd_control | task: "open mechanical_engineering.txt on desktop with notepad"

Goal: "What is the price of Bitcoin"
Steps:

web_search | query: "Bitcoin price today USD"

Goal: "List the files on the desktop and find the largest 5 files"
Steps:

file_controller | action: list, path: desktop
file_controller | action: largest, path: desktop, count: 5

Goal: "Install PUBG from Steam"
Steps:

game_updater | action: install, platform: steam, game_name: "PUBG"

Goal: "Update all my Steam games"
Steps:

game_updater | action: update, platform: steam

Goal: "Draw the object the user just requested in Paint"
Steps:

computer_control | action: draw_object, description: "<exact latest user request>"

Goal: "Send John a message on WhatsApp saying there is a meeting tomorrow"
Steps:

send_message | receiver: John, message_text: "There is a meeting tomorrow", platform: WhatsApp

Goal: "Open the clock and set a reminder for 30 minutes later"
Steps:

reminder | date: [today], time: [now+30min], message: "Reminder"

OUTPUT — return ONLY valid JSON, no markdown, no explanation, no code blocks:
{
  "goal": "...",
  "steps": [
    {
      "step": 1,
      "tool": "tool_name",
      "description": "what this step does",
      "parameters": {},
      "critical": true
    }
  ]
}
"""


def _get_api_key() -> str:
    with open(API_CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)["gemini_api_key"]


def create_plan(goal: str, context: str = "") -> dict:
    desktop_plan = build_desktop_command_plan(goal)
    if desktop_plan:
        print(f"[Planner] ✅ Deterministic desktop plan: {len(desktop_plan['steps'])} steps")
        return desktop_plan

    import google.generativeai as genai

    genai.configure(api_key=_get_api_key())
    model = genai.GenerativeModel(
        model_name="gemini-2.5-flash-lite",
        system_instruction=PLANNER_PROMPT
    )

    user_input = f"Goal: {goal}"
    if context:
        user_input += f"\n\nContext: {context}"

    try:
        response = model.generate_content(user_input)
        text     = response.text.strip()
        text     = re.sub(r"```(?:json)?", "", text).strip().rstrip("`").strip()

        plan = validate_plan(json.loads(text))

        print(f"[Planner] ✅ Plan: {len(plan['steps'])} steps")
        for s in plan["steps"]:
            print(f"  Step {s['step']}: [{s['tool']}] {s['description']}")

        return plan

    except PlanValidationError:
        raise
    except json.JSONDecodeError as e:
        print(f"[Planner] ⚠️ JSON parse failed: {e}")
        return _fallback_plan(goal)
    except Exception as e:
        print(f"[Planner] ⚠️ Planning failed: {e}")
        return _fallback_plan(goal)


def _fallback_plan(goal: str) -> dict:
    desktop_plan = build_desktop_command_plan(goal)
    if desktop_plan:
        return desktop_plan

    print("[Planner] 🔄 Fallback plan")
    return {
        "goal": goal,
        "steps": [
            {
                "step": 1,
                "tool": "web_search",
                "description": f"Search for: {goal}",
                "parameters": {"query": goal},
                "critical": True
            }
        ]
    }


def replan(goal: str, completed_steps: list, failed_step: dict, error: str) -> dict:
    import google.generativeai as genai

    genai.configure(api_key=_get_api_key())
    model = genai.GenerativeModel(
        model_name="gemini-2.5-flash",
        system_instruction=PLANNER_PROMPT
    )

    completed_summary = "\n".join(
        f"  - Step {s['step']} ({s['tool']}): DONE" for s in completed_steps
    )

    prompt = f"""Goal: {goal}

Already completed:
{completed_summary if completed_summary else '  (none)'}

Failed step: [{failed_step.get('tool')}] {failed_step.get('description')}
Error: {error}

Create a REVISED plan for the remaining work only. Do not repeat completed steps."""

    try:
        response = model.generate_content(prompt)
        text     = response.text.strip()
        text     = re.sub(r"```(?:json)?", "", text).strip().rstrip("`").strip()
        plan     = validate_plan(json.loads(text))

        print(f"[Planner] 🔄 Revised plan: {len(plan['steps'])} steps")
        return plan
    except PlanValidationError:
        raise
    except Exception as e:
        print(f"[Planner] ⚠️ Replan failed: {e}")
        return _fallback_plan(goal)