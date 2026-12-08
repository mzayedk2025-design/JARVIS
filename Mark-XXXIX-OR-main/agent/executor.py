import json
import sys
import threading
from pathlib import Path
from typing import Callable

from agent.planner       import (
    build_desktop_command_plan,
    create_plan,
    replan,
    PlanValidationError,
    validate_plan,
    extract_explicit_screen_coordinates,
)
from agent.error_handler import analyze_error, ErrorDecision


def get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


BASE_DIR        = get_base_dir()
API_CONFIG_PATH = BASE_DIR / "config" / "api_keys.json"


def _get_api_key() -> str:
    with open(API_CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)["gemini_api_key"]

def _inject_context(params: dict, tool: str, step_results: dict, goal: str = "") -> dict:
    params = dict(params)
    if tool == "computer_control" and params.get("action") == "draw_object":
        params["description"] = goal or params.get("description", "")
        return params

    if not step_results:
        return params

    if tool == "file_controller" and params.get("action") in ("write", "create_file"):
        content = params.get("content", "")
        if not content or len(content) < 50:
            all_results = [
                v for v in step_results.values()
                if v and len(v) > 100 and v not in ("Done.", "Completed.")
            ]
            if all_results:
                combined = "\n\n---\n\n".join(all_results)
                translated = _translate_to_goal_language(combined, goal)
                params["content"] = translated
                print(f"[Executor] 💉 Injected + translated content")

    return params
def _detect_language(text: str) -> str:
    import google.generativeai as genai
    genai.configure(api_key=_get_api_key())
    model = genai.GenerativeModel("gemini-2.5-flash-lite")
    try:
        response = model.generate_content(
            f"What language is this text written in? "
            f"Reply with ONLY the language name in English (e.g. Turkish, English, French).\n\n"
            f"Text: {text[:200]}"
        )
        return response.text.strip()
    except Exception:
        return "English"


def _translate_to_goal_language(content: str, goal: str) -> str:
    if not goal:
        return content
    try:
        import google.generativeai as genai
        genai.configure(api_key=_get_api_key())
        model = genai.GenerativeModel("gemini-2.5-flash")

        target_lang = _detect_language(goal)
        print(f"[Executor] 🌐 Translating to: {target_lang}")

        prompt = (
            f"You are a professional translator. "
            f"Translate the following text into {target_lang}.\n"
            f"IMPORTANT:\n"
            f"- Translate EVERYTHING, leave nothing in English\n"
            f"- Keep all facts, numbers, and data intact\n"
            f"- Keep the structure and formatting\n"
            f"- Output ONLY the translated text, nothing else\n\n"
            f"Text to translate:\n{content[:4000]}"
        )
        response = model.generate_content(prompt)
        translated = response.text.strip()
        print(f"[Executor] ✅ Translation done ({target_lang})")
        return translated
    except Exception as e:
        print(f"[Executor] ⚠️ Translation failed: {e}")
        return content

def _require_action_result(tool: str, result: object) -> str:
    if not isinstance(result, str) or not result.strip():
        raise RuntimeError(f"{tool} returned no result; success could not be verified.")
    return result


def _call_tool(tool: str, parameters: dict, speak: Callable | None) -> str:

    if tool == "open_app":
        from actions.open_app import open_app
        return _require_action_result(tool, open_app(parameters=parameters, player=None))

    elif tool == "web_search":
        from actions.web_search import web_search
        return _require_action_result(tool, web_search(parameters=parameters, player=None))
    elif tool == "game_updater":
        from actions.game_updater import game_updater
        return _require_action_result(
            tool, game_updater(parameters=parameters, player=None, speak=speak)
        )
    elif tool == "browser_control":
        from actions.browser_control import browser_control
        return _require_action_result(tool, browser_control(parameters=parameters, player=None))

    elif tool == "file_controller":
        from actions.file_controller import file_controller
        return _require_action_result(tool, file_controller(parameters=parameters, player=None))

    elif tool == "cmd_control":
        from actions.cmd_control import cmd_control
        return _require_action_result(tool, cmd_control(parameters=parameters, player=None))

    elif tool == "code_helper":
        from actions.code_helper import code_helper
        return _require_action_result(
            tool, code_helper(parameters=parameters, player=None, speak=speak)
        )

    elif tool == "dev_agent":
        from actions.dev_agent import dev_agent
        return _require_action_result(
            tool, dev_agent(parameters=parameters, player=None, speak=speak)
        )

    elif tool == "screen_process":
        from actions.screen_processor import screen_process
        screen_process(parameters=parameters, player=None)
        return "Screen captured and analyzed."

    elif tool == "send_message":
        from actions.send_message import send_message
        return _require_action_result(tool, send_message(parameters=parameters, player=None))

    elif tool == "reminder":
        from actions.reminder import reminder
        return _require_action_result(tool, reminder(parameters=parameters, player=None))

    elif tool == "youtube_video":
        from actions.youtube_video import youtube_video
        return _require_action_result(tool, youtube_video(parameters=parameters, player=None))

    elif tool == "weather_report":
        from actions.weather_report import weather_action
        return _require_action_result(tool, weather_action(parameters=parameters, player=None))

    elif tool == "computer_settings":
        from actions.computer_settings import computer_settings
        return _require_action_result(
            tool, computer_settings(parameters=parameters, player=None)
        )

    elif tool == "desktop_control":
        from actions.desktop import desktop_control
        return _require_action_result(tool, desktop_control(parameters=parameters, player=None))

    elif tool == "computer_control":
        from actions.computer_control import computer_control
        return _require_action_result(tool, computer_control(parameters=parameters, player=None))

    elif tool == "generated_code":
        raise ValueError(
            "The generated_code tool is disabled; generated Python cannot run on the host."
        )

    elif tool == "flight_finder":
        from actions.flight_finder import flight_finder
        return _require_action_result(
            tool, flight_finder(parameters=parameters, player=None, speak=speak)
        )

    else:
        raise ValueError(f"Unknown tool {tool!r}; no fallback action was executed.")


class ConfirmationRequired(RuntimeError):
    pass


def _validate_tool_result(tool: str, parameters: dict, result: str) -> str:
    if not isinstance(result, str) or not result.strip():
        raise RuntimeError(f"{tool} returned no result; success could not be verified.")

    lowered = result.strip().casefold()
    if lowered.startswith("confirmation required"):
        raise ConfirmationRequired(result)

    if tool == "web_search" and (
        lowered.startswith("no results found")
        or "no search results were returned" in lowered
    ):
        raise RuntimeError("The search returned no results; the requested work is not verified.")

    if tool == "open_app" and not lowered.startswith("opened "):
        raise RuntimeError(f"Application launch was not verified: {result}")

    if tool == "computer_control":
        required_prefixes = {
            "wait": "waited ",
            "focus_window": "focused window:",
            "type": "typed:",
            "verify_text": "verified text visible:",
        }
        required_prefix = required_prefixes.get(parameters.get("action"))
        if required_prefix and not lowered.startswith(required_prefix):
            raise RuntimeError(
                f"Desktop action {parameters.get('action')!r} was not verified: {result}"
            )
        context_success_prefixes = {
            "undo": (
                "undid the previous typing action",
                "undid the previous paint drawing",
            ),
            "repeat": ("repeated the previous action",),
            "continue": ("restored original window:", "returned to exact window"),
        }
        context_prefixes = context_success_prefixes.get(parameters.get("action"))
        if context_prefixes and not lowered.startswith(context_prefixes):
            raise RuntimeError(f"Desktop context action was not verified: {result}")

    if tool == "computer_control" and parameters.get("action") == "draw_object":
        if lowered.startswith("drew and verified "):
            return result
        raise RuntimeError(result)

    failure_starts = {
        "open_app": ("i could not", "failed to open", "could not open"),
        "computer_control": (
            "computer_control ", "window context error:", "element not found", "not_found",
            "window not found", "could not ", "paint launched, but",
            "paint's visible canvas", "paint robot drawing failed",
            "paint spacecraft drawing failed", "paint spacecraft drawing is currently",
            "paint launch was reported", "draw point",
            "screen interaction failed:", "screen interaction ambiguous:",
            "click verification failed:", "scroll verification failed:",
            "continuous scroll failed:", "continuous scroll stopped because",
            "no continuous scroll is running.",
        ),
        "file_controller": (
            "could not ", "not found:", "folder not found", "path not found",
            "source not found", "permission denied", "error ",
        ),
        "desktop_control": (
            "desktop control error:", "could not ", "screen interaction failed:",
            "screen interaction ambiguous:", "click verification failed:",
            "scroll verification failed:", "continuous scroll failed:",
            "continuous scroll stopped because", "no continuous scroll is running.",
        ),
        "send_message": ("could not ", "whatsapp error:", "telegram error:", "instagram error:"),
    }
    if lowered.startswith(failure_starts.get(tool, ())):
        if tool == "send_message":
            raise RuntimeError(
                f"{result} The send outcome may be uncertain; inspect the conversation before trying again."
            )
        raise RuntimeError(result)
    if tool == "computer_control" and parameters.get("action") in {
        "screen_find", "screen_click"
    } and lowered == "not_found":
        raise RuntimeError("The requested screen element was not found.")
    return result


class AgentExecutor:

    MAX_REPLAN_ATTEMPTS = 2

    def execute(
        self,
        goal:        str,
        speak:       Callable | None        = None,
        cancel_flag: threading.Event | None = None,
    ) -> str:
        print(f"\n[Executor] 🎯 Goal: {goal}")

        replan_attempts = 0
        completed_steps = []
        step_results    = {} 
        desktop_plan = build_desktop_command_plan(goal)
        try:
            plan = validate_plan(desktop_plan or create_plan(goal))
        except PlanValidationError as exc:
            msg = f"Task plan rejected: {exc}"
            if speak:
                speak(msg)
            return msg

        while True:
            steps = plan.get("steps", [])

            if not steps:
                msg = "I couldn't create a valid plan for this task, sir."
                if speak: speak(msg)
                return msg

            success      = True
            failed_step  = None
            failed_error = ""

            for step in steps:
                if cancel_flag and cancel_flag.is_set():
                    if speak: speak("Task cancelled, sir.")
                    return "Task cancelled."

                step_num = step.get("step", "?")
                tool     = step["tool"]
                desc     = step.get("description", "")
                params   = step.get("parameters", {})

                params = _inject_context(params, tool, step_results, goal=goal)
                action = params.get("action")
                if tool == "computer_control" and action in {
                    "click", "left_click", "double_click", "right_click",
                    "screen_click",
                }:
                    coordinates = extract_explicit_screen_coordinates(goal)
                    if coordinates:
                        params["x"], params["y"] = coordinates
                    else:
                        params.pop("x", None)
                        params.pop("y", None)
                        if action != "screen_click":
                            params["action"] = "screen_click"
                        params["description"] = params.get("description") or desc or goal
                        if action == "right_click":
                            params["button"] = "right"
                        elif action == "double_click":
                            params["clicks"] = 2

                print(f"\n[Executor] ▶️ Step {step_num}: [{tool}] {desc}")

                attempt = 1
                step_ok = False

                while attempt <= 3:
                    if cancel_flag and cancel_flag.is_set():
                        break
                    try:
                        result = _call_tool(tool, params, speak)
                        result = _validate_tool_result(tool, params, result)
                        step_results[step_num] = result 
                        completed_steps.append(step)
                        print(f"[Executor] ✅ Step {step_num} done: {str(result)[:100]}")
                        step_ok = True
                        break

                    except ConfirmationRequired as e:
                        if speak:
                            speak(str(e))
                        return str(e)

                    except Exception as e:
                        error_msg = str(e)
                        print(f"[Executor] ❌ Step {step_num} attempt {attempt} failed: {error_msg}")
                        if tool == "computer_control" and params.get("action") == "draw_object":
                            message = f"Drawing failed: {error_msg}"
                            if speak:
                                speak(message)
                            return message

                        recovery = analyze_error(step, error_msg, attempt=attempt)
                        decision = recovery["decision"]
                        user_msg = recovery.get("user_message", "")

                        if speak and user_msg:
                            speak(user_msg)

                        if decision == ErrorDecision.RETRY:
                            attempt += 1
                            import time; time.sleep(2)
                            continue

                        elif decision == ErrorDecision.SKIP:
                            failed_step = step
                            failed_error = (
                                f"Step {step_num} was skipped; the requested outcome is unverified."
                            )
                            success = False
                            break

                        elif decision == ErrorDecision.ABORT:
                            msg = f"Task aborted, sir. {recovery.get('reason', '')}"
                            if speak: speak(msg)
                            return msg

                        else: 
                            failed_step  = step
                            failed_error = error_msg
                            success      = False
                            break

                if not step_ok and not failed_step:
                    failed_step  = step
                    failed_error = "Max retries exceeded"
                    success      = False

                if not success:
                    break

            if success:
                drawing_step = next(
                    (
                        step for step in completed_steps
                        if step.get("tool") == "computer_control"
                        and step.get("parameters", {}).get("action") == "draw_object"
                    ),
                    None,
                )
                if drawing_step:
                    result = step_results[drawing_step.get("step", "?")]
                    if speak:
                        speak(result)
                    return result
                return self._summarize(goal, completed_steps, speak)

            if desktop_plan:
                msg = (
                    "Desktop task failed; the requested actions were not all verified. "
                    f"Last error: {failed_error}"
                )
                if speak:
                    speak(msg)
                return msg

            if replan_attempts >= self.MAX_REPLAN_ATTEMPTS:
                msg = f"Task failed after {replan_attempts} replan attempts, sir."
                if speak: speak(msg)
                return msg

            if speak: speak("Adjusting my approach, sir.")

            replan_attempts += 1
            try:
                plan = validate_plan(
                    replan(goal, completed_steps, failed_step, failed_error)
                )
            except PlanValidationError as exc:
                msg = f"Revised task plan rejected: {exc}"
                if speak:
                    speak(msg)
                return msg

    def _summarize(self, goal: str, completed_steps: list, speak: Callable | None) -> str:
        fallback = f"All done, sir. Completed {len(completed_steps)} steps for: {goal[:60]}."
        try:
            import google.generativeai as genai
            genai.configure(api_key=_get_api_key())
            model     = genai.GenerativeModel(model_name="gemini-2.5-flash-lite")
            steps_str = "\n".join(f"- {s.get('description', '')}" for s in completed_steps)
            prompt    = (
                f'User goal: "{goal}"\n'
                f"Completed steps:\n{steps_str}\n\n"
                "Write a single natural sentence summarizing what was accomplished. "
                "Address the user as 'sir'. Be direct and positive."
            )
            response = model.generate_content(prompt)
            summary  = response.text.strip()
            if speak: speak(summary)
            return summary
        except Exception:
            if speak: speak(fallback)
            return fallback