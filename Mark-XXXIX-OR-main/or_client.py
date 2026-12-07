import json
import sys
import time
import base64
import logging
import math
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Optional

import requests

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("openrouter_client")

def _get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent


BASE_DIR     = _get_base_dir()
API_KEY_PATH = BASE_DIR / "config" / "api_keys.json"

def _load_api_key() -> str:
    try:
        with open(API_KEY_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        key = data.get("openrouter_api_key", "").strip()
        if not key:
            raise ValueError("openrouter_api_key is empty in api_keys.json")
        return key
    except FileNotFoundError:
        raise RuntimeError(f"api_keys.json not found at: {API_KEY_PATH}")
    except Exception as e:
        raise RuntimeError(f"Failed to load OpenRouter API key: {e}")


def _header(headers, name: str) -> str:
    target = name.casefold()
    for key, value in (headers or {}).items():
        if str(key).casefold() == target:
            return str(value).strip()
    return ""


def _parse_http_time(value: str, now: float, *, numeric_is_epoch: bool) -> float | None:
    value = (value or "").strip()
    if not value:
        return None
    try:
        numeric = float(value)
        if not math.isfinite(numeric):
            return None
        if numeric_is_epoch:
            timestamp = numeric if numeric > now - 60 else now + max(0, numeric)
        else:
            timestamp = now + max(0, numeric)
        return timestamp if timestamp <= now + 366 * 86400 else None
    except ValueError:
        pass
    try:
        parsed = parsedate_to_datetime(value)
    except (TypeError, ValueError, OverflowError):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    timestamp = parsed.timestamp()
    if timestamp > now + 366 * 86400:
        return None
    return timestamp


def _next_utc_day(timestamp: float) -> float:
    now = datetime.fromtimestamp(timestamp, timezone.utc)
    next_day = (now + timedelta(days=1)).replace(
        hour=0,
        minute=0,
        second=0,
        microsecond=0,
    )
    return next_day.timestamp()

FREE_ROUTER = "openrouter/free"
TEXT_MODELS: list[str] = [FREE_ROUTER]
VISION_MODELS: list[str] = [FREE_ROUTER]

API_URL               = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_MAX_TOKENS    = 4096
DEFAULT_TEMPERATURE   = 0.7
REQUEST_TIMEOUT       = 60   # seconds per request
MAX_RETRIES_PER_MODEL = 3    # total attempts for a rate-limited model
RETRY_BASE_DELAY      = 1    # seconds; doubles after each 429
MAX_RETRY_DELAY       = 8    # cap backoff and Retry-After waits
MAX_FALLBACK_ATTEMPTS = 1
RATE_LIMIT_COOLDOWN   = 60   # seconds before retrying a rate-limited model

_rate_limited: dict[str, float] = {}
_unavailable_models: set[str] = set()


class OpenRouterRequestError(RuntimeError):
    def __init__(
        self,
        category: str,
        message: str,
        status_code: int | None = None,
    ) -> None:
        super().__init__(message)
        self.category = category
        self.status_code = status_code


class OpenRouterClient:

    def __init__(self) -> None:
        self.api_key  = _load_api_key()
        self._headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type":  "application/json",
            "HTTP-Referer":  "https://github.com/mark-xxv",
            "X-Title":       "MARK XXV",
        }
        logger.info("[OpenRouter] API key loaded from configured api_keys.json.")

    @staticmethod
    def _response_detail(response: requests.Response) -> str:
        body = (getattr(response, "text", "") or "").strip()
        return body[:500]

    def _is_rate_limited(self, model: str) -> bool:
        reset_at = _rate_limited.get(model)
        if reset_at is None:
            return False
        if time.time() >= reset_at:
            del _rate_limited[model]
            return False
        return True

    def _mark_rate_limited(self, model: str, reset_at: float | None = None) -> None:
        now = time.time()
        reset_at = reset_at or now + RATE_LIMIT_COOLDOWN
        _rate_limited[model] = max(now, reset_at)
        reset_text = datetime.fromtimestamp(
            _rate_limited[model],
            timezone.utc,
        ).isoformat()
        logger.warning(
            f"[OpenRouter] Rate limited: {model} — "
            f"requests suppressed until {reset_text} UTC"
        )

    def _retry_delay(self, response: requests.Response, attempt: int) -> float:
        delay = min(
            RETRY_BASE_DELAY * (2 ** (attempt - 1)),
            MAX_RETRY_DELAY,
        )
        now = time.time()
        retry_at = _parse_http_time(
            _header(getattr(response, "headers", {}), "Retry-After"),
            now,
            numeric_is_epoch=False,
        )
        if retry_at is not None:
            delay = max(delay, retry_at - now)
        return max(0, delay)

    def _rate_limit_details(self, response) -> tuple[bool, float | None]:
        headers = getattr(response, "headers", {})
        body = self._response_detail(response).casefold()
        daily_quota = any(term in body for term in (
            "free-models-per-day",
            "per-day",
            "daily quota",
            "daily limit",
            "quota for today",
        ))
        now = time.time()
        retry_at = _parse_http_time(
            _header(headers, "Retry-After"),
            now,
            numeric_is_epoch=False,
        )
        reset_at = _parse_http_time(
            _header(headers, "X-RateLimit-Reset"),
            now,
            numeric_is_epoch=True,
        )
        future_resets = [value for value in (retry_at, reset_at) if value is not None]
        provider_reset = max(future_resets) if future_resets else None
        remaining = _header(headers, "X-RateLimit-Remaining")
        exhausted = daily_quota or remaining == "0"
        if daily_quota and provider_reset is None:
            provider_reset = _next_utc_day(now)
        return exhausted, provider_reset

    def _call(
        self,
        model: str,
        messages: list[dict],
        max_tokens: int = DEFAULT_MAX_TOKENS,
        temperature: float = DEFAULT_TEMPERATURE,
        response_format: Optional[dict] = None,
        timeout: int = REQUEST_TIMEOUT,
        max_retries: int = MAX_RETRIES_PER_MODEL,
    ) -> Optional[str]:
        payload: dict = {
            "model":       model,
            "messages":    messages,
            "max_tokens":  max_tokens,
            "temperature": temperature,
        }
        if response_format:
            payload["response_format"] = response_format

        if model in _unavailable_models:
            raise OpenRouterRequestError(
                "model_unavailable",
                f"OpenRouter model {model!r} is cached as unavailable (HTTP 404).",
                404,
            )

        attempts = max(1, int(max_retries))
        for attempt in range(1, attempts + 1):
            try:
                resp = requests.post(
                    API_URL,
                    headers=self._headers,
                    json=payload,
                    timeout=timeout,
                )
            except requests.exceptions.RequestException as e:
                if attempt == attempts:
                    logger.error(
                        f"[OpenRouter] {model} → network failure after "
                        f"{attempts} attempt(s): {type(e).__name__}: {e}"
                    )
                    raise OpenRouterRequestError(
                        "network_failure",
                        f"OpenRouter network request failed after {attempts} attempt(s): "
                        f"{type(e).__name__}: {e}",
                    ) from e
                delay = min(RETRY_BASE_DELAY * (2 ** (attempt - 1)), MAX_RETRY_DELAY)
                logger.warning(
                    f"[OpenRouter] {model} → network failure "
                    f"(attempt {attempt}/{attempts}): {type(e).__name__}: {e}; "
                    f"retrying in {delay:g}s"
                )
                time.sleep(delay)
                continue

            status_code = resp.status_code
            response_detail = self._response_detail(resp)
            body_suffix = f"; response body: {response_detail}" if response_detail else ""

            if status_code in (401, 403):
                message = (
                    f"OpenRouter authentication failed (HTTP {status_code})"
                    f"{body_suffix}. Check the configured API key and account access."
                )
                logger.error(f"[OpenRouter] {model} → authentication_error: {message}")
                raise OpenRouterRequestError("authentication_error", message, status_code)

            if status_code == 404:
                _unavailable_models.add(model)
                message = (
                    f"OpenRouter model {model!r} is unavailable (HTTP 404)"
                    f"{body_suffix}."
                )
                logger.error(f"[OpenRouter] {model} → model_unavailable: {message}")
                raise OpenRouterRequestError("model_unavailable", message, status_code)

            if status_code == 429 or 500 <= status_code <= 599:
                category = "rate_limited" if status_code == 429 else "server_error"
                message = (
                    f"OpenRouter {category} for {model!r} (HTTP {status_code})"
                    f"{body_suffix}."
                )
                logger.warning(
                    f"[OpenRouter] {model} → {category}: {message}"
                )
                delay = self._retry_delay(resp, attempt)
                reset_at = None
                if status_code == 429:
                    quota_exhausted, reset_at = self._rate_limit_details(resp)
                    if quota_exhausted:
                        reset_at = reset_at or time.time() + RATE_LIMIT_COOLDOWN
                        self._mark_rate_limited(model, reset_at)
                        reset_text = datetime.fromtimestamp(
                            reset_at,
                            timezone.utc,
                        ).isoformat()
                        message += (
                            " Provider quota is exhausted; no retry will be attempted "
                            f"before {reset_text} UTC."
                        )
                        raise OpenRouterRequestError(category, message, status_code)

                    if reset_at is not None:
                        delay = max(delay, reset_at - time.time())
                    if delay > MAX_RETRY_DELAY:
                        reset_at = reset_at or time.time() + delay
                        self._mark_rate_limited(model, reset_at)
                        reset_text = datetime.fromtimestamp(
                            reset_at,
                            timezone.utc,
                        ).isoformat()
                        message += (
                            " Provider reset information exceeds the short retry window; "
                            f"requests are suppressed until {reset_text} UTC."
                        )
                        raise OpenRouterRequestError(category, message, status_code)

                if attempt == attempts:
                    if status_code == 429:
                        self._mark_rate_limited(model, reset_at)
                    raise OpenRouterRequestError(category, message, status_code)
                if status_code != 429:
                    delay = min(delay, MAX_RETRY_DELAY)
                logger.warning(
                    f"[OpenRouter] {model} → retrying HTTP {status_code} "
                    f"(attempt {attempt}/{attempts}) in {delay:g}s"
                )
                time.sleep(delay)
                continue

            if status_code == 200:
                try:
                    data = resp.json()
                    content = (
                        data.get("choices", [{}])[0]
                        .get("message", {})
                        .get("content", "")
                    )
                except (ValueError, IndexError, AttributeError, TypeError) as e:
                    message = f"OpenRouter returned invalid JSON for {model!r}: {e}"
                    logger.error(f"[OpenRouter] {model} → invalid_response: {message}")
                    raise OpenRouterRequestError("invalid_response", message) from e
                if content:
                    logger.info(f"[OpenRouter] Success: {model}")
                    return content.strip()
                message = f"OpenRouter returned empty response content for {model!r}."
                logger.error(f"[OpenRouter] {model} → invalid_response: {message}")
                raise OpenRouterRequestError("invalid_response", message, status_code)

            message = (
                f"OpenRouter request for {model!r} failed with HTTP {status_code}"
                f"{body_suffix}."
            )
            logger.error(f"[OpenRouter] {model} → http_error: {message}")
            raise OpenRouterRequestError("http_error", message, status_code)

    def _call_with_fallback(
        self,
        pool: list[str],
        messages: list[dict],
        model: Optional[str] = None,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        temperature: float = DEFAULT_TEMPERATURE,
        response_format: Optional[dict] = None,
        timeout: int = REQUEST_TIMEOUT,
        max_retries: int = MAX_RETRIES_PER_MODEL,
    ) -> str:
        candidates: list[str] = []
        if model:
            candidates.append(model)

        fallback_count = 0
        for fallback_model in pool:
            if fallback_model in candidates:
                continue
            if fallback_count >= MAX_FALLBACK_ATTEMPTS:
                break
            candidates.append(fallback_model)
            fallback_count += 1

        failures = []
        for candidate in candidates:
            if candidate in _unavailable_models:
                failure = OpenRouterRequestError(
                    "model_unavailable",
                    f"OpenRouter model {candidate!r} is cached as unavailable (HTTP 404).",
                    404,
                )
                failures.append(failure)
                logger.warning(f"[OpenRouter] {failure}")
                continue
            if self._is_rate_limited(candidate):
                reset_at = _rate_limited.get(candidate)
                reset_text = (
                    datetime.fromtimestamp(reset_at, timezone.utc).isoformat()
                    if reset_at is not None
                    else "unknown"
                )
                failure = OpenRouterRequestError(
                    "rate_limited",
                    f"OpenRouter model {candidate!r} is rate-limited until "
                    f"{reset_text} UTC.",
                    429,
                )
                failures.append(failure)
                logger.warning(f"[OpenRouter] {failure}")
                continue
            logger.info(f"[OpenRouter] Trying: {candidate}")
            try:
                result = self._call(
                    candidate,
                    messages,
                    max_tokens,
                    temperature,
                    response_format,
                    timeout,
                    max_retries,
                )
                if result:
                    return result
            except OpenRouterRequestError as e:
                failures.append(e)
                logger.warning(
                    f"[OpenRouter] {candidate} failed; considering another configured model: "
                    f"{e.category}: {e}"
                )

        if failures:
            categories = ", ".join(dict.fromkeys(failure.category for failure in failures))
            details = " | ".join(str(failure) for failure in failures)
            status_codes = [
                failure.status_code for failure in failures
                if failure.status_code is not None
            ]
            status_code = status_codes[-1] if status_codes else None
            raise OpenRouterRequestError(
                categories,
                f"[OpenRouter] All configured model attempts failed "
                f"(categories: {categories}): {details}",
                status_code,
            )

        raise OpenRouterRequestError(
            "no_model",
            "[OpenRouter] No configured models were available for this request.",
        )

    def chat(
        self,
        prompt: str,
        system: str = (
            "You are a component of MARK XXV, an AI assistant inspired by JARVIS. "
            "Be concise, helpful, and precise."
        ),
        model: Optional[str] = None,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        temperature: float = DEFAULT_TEMPERATURE,
    ) -> str:
        messages = [
            {"role": "system", "content": system},
            {"role": "user",   "content": prompt},
        ]
        return self._call_with_fallback(
            TEXT_MODELS, messages, model, max_tokens, temperature
        )

    def chat_json(
        self,
        prompt: str,
        system: str = (
            "Return ONLY valid JSON. "
            "No markdown fences, no extra text, no explanation."
        ),
        model: Optional[str] = None,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        timeout: int = REQUEST_TIMEOUT,
        max_retries: int = MAX_RETRIES_PER_MODEL,
    ) -> dict:
        messages = [
            {"role": "system", "content": system},
            {"role": "user",   "content": prompt},
        ]
        raw = self._call_with_fallback(
            TEXT_MODELS,
            messages,
            model,
            max_tokens,
            temperature=0.2,
            timeout=timeout,
            max_retries=max_retries,
        )

        clean = raw.strip()
        if clean.startswith("```"):
            parts = clean.split("```")
            clean = parts[1] if len(parts) > 1 else clean
            if clean.startswith("json"):
                clean = clean[4:]
        clean = clean.strip().rstrip("`").strip()

        try:
            return json.loads(clean)
        except json.JSONDecodeError as e:
            logger.error(
                f"[OpenRouter] JSON parse failed: {e}\n"
                f"Raw response (first 300 chars): {raw[:300]}"
            )
            raise ValueError(
                f"Model returned unparseable JSON: {e}\n"
                f"Raw output: {raw[:200]}"
            )

    def vision(
        self,
        prompt: str,
        image_b64: str,
        mime: str = "image/png",
        system: str = "Analyze the image and describe what you see clearly and concisely.",
        model: Optional[str] = None,
        max_tokens: int = 1024,
    ) -> str:
        messages = [
            {"role": "system", "content": system},
            {
                "role": "user",
                "content": [
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:{mime};base64,{image_b64}"
                        },
                    },
                    {"type": "text", "text": prompt},
                ],
            },
        ]
        return self._call_with_fallback(
            VISION_MODELS, messages, model, max_tokens, temperature=0.2
        )

    def vision_from_file(
        self,
        prompt: str,
        image_path: str,
        system: str = "Analyze the image and describe what you see clearly and concisely.",
        model: Optional[str] = None,
        max_tokens: int = 1024,
    ) -> str:
        path = Path(image_path)
        mime_map = {
            ".png":  "image/png",
            ".jpg":  "image/jpeg",
            ".jpeg": "image/jpeg",
            ".webp": "image/webp",
            ".gif":  "image/gif",
        }
        mime = mime_map.get(path.suffix.lower(), "image/png")

        with open(path, "rb") as f:
            image_b64 = base64.b64encode(f.read()).decode("utf-8")

        return self.vision(prompt, image_b64, mime, system, model, max_tokens)

    def multi_turn(
        self,
        messages: list[dict],
        model: Optional[str] = None,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        temperature: float = DEFAULT_TEMPERATURE,
    ) -> str:
    
        return self._call_with_fallback(
            TEXT_MODELS, messages, model, max_tokens, temperature
        )

    def available_models(self) -> dict:
        return {
            "text_models":   TEXT_MODELS,
            "vision_models": VISION_MODELS,
            "rate_limited":  list(_rate_limited.keys()),
            "unavailable":   sorted(_unavailable_models),
            "total_text":    len(TEXT_MODELS),
            "total_vision":  len(VISION_MODELS),
        }

client = OpenRouterClient()

if __name__ == "__main__":
    print("=" * 55)
    print("  MARK XXV — OpenRouter Client Self-Test")
    print("=" * 55)

    print("\n[TEST 1] Basic chat...")
    try:
        reply = client.chat("Introduce yourself in one sentence.")
        print(f"  Response : {reply}")
        print(f"  Status   : PASS ✓")
    except Exception as e:
        print(f"  Status   : FAIL ✗ — {e}")

    print("\n[TEST 2] JSON mode...")
    try:
        data = client.chat_json(
            'List 3 programming languages. Format: {"languages": ["a", "b", "c"]}',
            system="Return only valid JSON. No extra text."
        )
        print(f"  Response : {data}")
        print(f"  Status   : PASS ✓")
    except Exception as e:
        print(f"  Status   : FAIL ✗ — {e}")

    print("\n[TEST 3] Multi-turn conversation...")
    try:
        history = [
            {"role": "system",    "content": "You are a helpful assistant. Be brief."},
            {"role": "user",      "content": "My name is Tony."},
            {"role": "assistant", "content": "Hello Tony, how can I help you?"},
            {"role": "user",      "content": "What is my name?"},
        ]
        reply = client.multi_turn(history)
        print(f"  Response : {reply}")
        print(f"  Status   : PASS ✓")
    except Exception as e:
        print(f"  Status   : FAIL ✗ — {e}")

    print("\n[TEST 4] Model pool info...")
    info = client.available_models()
    print(f"  Text models   : {info['total_text']}")
    print(f"  Vision models : {info['total_vision']}")
    print(f"  Rate limited  : {info['rate_limited'] or 'none'}")
    print(f"  Status        : PASS ✓")

    print("\n" + "=" * 55)
    print("  All tests complete.")
    print("=" * 55)