import hashlib
import json
import re
import threading
import time


_lock = threading.Lock()
_user_turn = 0
_user_turn_text = ""
_pending: dict[str, tuple[int, float]] = {}
_CONFIRMATION_TTL_SECONDS = 300


def note_user_turn(text: str = "") -> None:
    global _user_turn, _user_turn_text
    with _lock:
        _user_turn += 1
        _user_turn_text = text


def update_user_turn_text(text: str) -> None:
    global _user_turn_text
    with _lock:
        _user_turn_text = text


def _is_explicit_confirmation(text: str) -> bool:
    normalized = re.sub(r"\s+", " ", text.strip().casefold())
    if not normalized:
        return False
    if re.search(r"\b(no|don't|do not|cancel|stop|never mind|not)\b", normalized):
        return False

    affirmations = (
        "yes", "yeah", "yep", "sure", "okay", "ok", "confirm", "confirmed",
        "go ahead", "proceed", "do it", "send it", "evet", "oui", "sí",
        "si", "ja", "അതെ", "ശരി",
    )
    return any(
        normalized == word or normalized.startswith(word + " ")
        or normalized.startswith(word + ",")
        or normalized.startswith(word + ".")
        for word in affirmations
    )


def require_confirmation(action: str, details: dict, confirmed=False) -> str | None:
    payload = json.dumps(details, sort_keys=True, ensure_ascii=False, default=str)
    signature = hashlib.sha256(f"{action}:{payload}".encode("utf-8")).hexdigest()

    with _lock:
        current_turn = _user_turn
        latest_user_text = _user_turn_text
        now = time.monotonic()
        for stale_key, (_, created_at) in list(_pending.items()):
            if now - created_at > _CONFIRMATION_TTL_SECONDS:
                del _pending[stale_key]
        pending = _pending.get(signature)

        is_confirmed = confirmed is True or str(confirmed).strip().casefold() in {
            "yes", "true", "1", "confirm"
        }
        if not is_confirmed:
            if _pending and signature not in _pending:
                return (
                    "Confirmation required; resolve the existing pending operation before "
                    "requesting confirmation for another one."
                )
            _pending[signature] = (current_turn, now)
            description = ", ".join(f"{key}={value!r}" for key, value in details.items())
            return (
                f"Confirmation required for {action} ({description}). "
                "Ask the user to confirm this exact operation in a separate turn."
            )

        if not pending:
            _pending[signature] = (current_turn, now)
            return (
                f"Confirmation required for {action}; no matching pending operation exists. "
                "Ask the user to confirm this exact operation in a separate turn."
            )
        if current_turn <= pending[0]:
            return (
                f"Confirmation required for {action}; the user must confirm in a separate turn."
            )
        if not _is_explicit_confirmation(latest_user_text):
            return (
                f"Confirmation required for {action}; the user's latest turn was not an explicit confirmation."
            )

        del _pending[signature]
        return None


def _reset_for_tests() -> None:
    global _user_turn, _user_turn_text
    with _lock:
        _user_turn = 0
        _user_turn_text = ""
        _pending.clear()
