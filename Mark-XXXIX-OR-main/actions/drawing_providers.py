"""Optional remote renderers for diagrams and complex artwork."""

import base64
import os
import time
from urllib.parse import quote

import requests


_MAX_IMAGE_BYTES = 20 * 1024 * 1024
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


class DrawingProviderError(RuntimeError):
    pass


_CLOUDFLARE_DEFAULT_MODEL = "@cf/black-forest-labs/flux-1-schnell"
_CLOUDFLARE_QUALITY_STEPS = {
    "draft": 2,
    "standard": 4,
    "high": 8,
}


def _validate_image(data: bytes, provider: str) -> bytes:
    if not data:
        raise DrawingProviderError(f"{provider} returned an empty image.")
    if len(data) > _MAX_IMAGE_BYTES:
        raise DrawingProviderError(f"{provider} image exceeds the 20 MB limit.")
    if not (
        data.startswith(_PNG_SIGNATURE)
        or data.startswith(b"\xff\xd8\xff")
        or (data.startswith(b"RIFF") and data[8:12] == b"WEBP")
    ):
        raise DrawingProviderError(f"{provider} returned an unsupported image format.")
    return data


def _cloudflare_settings(settings: dict) -> tuple[str, str, str, int, int, int]:
    account_id = str(
        os.environ.get("CLOUDFLARE_ACCOUNT_ID")
        or settings.get("account_id")
        or ""
    ).strip()
    api_token = str(
        os.environ.get("CLOUDFLARE_API_TOKEN")
        or settings.get("api_token")
        or ""
    ).strip()
    model = str(
        os.environ.get("CLOUDFLARE_IMAGE_MODEL")
        or settings.get("model")
        or _CLOUDFLARE_DEFAULT_MODEL
    ).strip()
    if not account_id or not api_token:
        raise DrawingProviderError(
            "Cloudflare Workers AI is not configured. Set CLOUDFLARE_ACCOUNT_ID "
            "and CLOUDFLARE_API_TOKEN in the environment, or add account_id and "
            "api_token under image_generation in config/api_keys.json. "
            "No image request was sent."
        )
    if not model or len(model) > 160 or not model.startswith("@cf/"):
        raise DrawingProviderError(
            "CLOUDFLARE_IMAGE_MODEL must be a Cloudflare model ID beginning with '@cf/'."
        )

    quality = str(settings.get("quality", "standard")).casefold().strip()
    if quality not in _CLOUDFLARE_QUALITY_STEPS:
        raise DrawingProviderError(
            "Cloudflare image quality must be draft, standard, or high."
        )
    steps = settings.get("steps", _CLOUDFLARE_QUALITY_STEPS[quality])
    if isinstance(steps, bool) or not isinstance(steps, int) or not 1 <= steps <= 8:
        raise DrawingProviderError("FLUX.1 schnell steps must be an integer from 1 to 8.")

    dimensions = []
    for key in ("width", "height"):
        value = settings.get(key, 1024)
        if isinstance(value, bool):
            raise DrawingProviderError(
                f"Cloudflare output {key} must be an integer from 256 to 2048."
            )
        try:
            dimension = int(value)
        except (TypeError, ValueError) as exc:
            raise DrawingProviderError(
                f"Cloudflare output {key} must be an integer from 256 to 2048."
            ) from exc
        if dimension < 256 or dimension > 2048 or str(value).strip() != str(dimension):
            raise DrawingProviderError(
                f"Cloudflare output {key} must be an integer from 256 to 2048."
            )
        dimensions.append(dimension)
    return account_id, api_token, model, steps, dimensions[0], dimensions[1]


def generate_cloudflare_image(
    prompt: str,
    settings: dict,
    timeout: float = 90,
) -> tuple[bytes, str]:
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 2048:
        raise DrawingProviderError("Image prompt must contain 1–2048 characters.")
    if not isinstance(settings, dict):
        raise DrawingProviderError("Cloudflare Workers AI settings are invalid.")

    account_id, api_token, model, steps, _, _ = _cloudflare_settings(settings)
    endpoint = (
        "https://api.cloudflare.com/client/v4/accounts/"
        f"{quote(account_id, safe='')}/ai/run/{quote(model, safe='@/-')}"
    )
    request_body = {"prompt": prompt.strip(), "steps": steps}

    print(f"[DrawingProvider] Cloudflare API request started with model {model}.")
    response = None
    for attempt in range(2):
        try:
            response = requests.post(
                endpoint,
                json=request_body,
                headers={"Authorization": f"Bearer {api_token}"},
                timeout=timeout,
            )
        except requests.Timeout as exc:
            raise DrawingProviderError(
                "Cloudflare image generation timed out. No automatic retry was made "
                "to avoid duplicate usage."
            ) from exc
        except requests.ConnectionError as exc:
            raise DrawingProviderError(
                "Cloudflare image generation could not connect. No automatic retry was made."
            ) from exc
        except requests.RequestException as exc:
            raise DrawingProviderError(
                f"Cloudflare image request failed ({type(exc).__name__}); "
                "credentials were not logged."
            ) from exc

        status = response.status_code
        if status == 401:
            raise DrawingProviderError(
                "Cloudflare rejected the API token (HTTP 401). Check that the token "
                "is valid and has Workers AI access. The token was not logged."
            )
        if status == 403:
            raise DrawingProviderError(
                "Cloudflare denied this request (HTTP 403). Check account access, "
                "token permissions, and model availability. The token was not logged."
            )
        if status == 429:
            retry_after = response.headers.get("Retry-After")
            reset_note = f" Retry-After: {retry_after}." if retry_after else ""
            raise DrawingProviderError(
                "Cloudflare rate limit or daily neuron quota reached (HTTP 429). "
                "The request was not retried; check the dashboard and wait for quota reset."
                + reset_note
            )
        if status in {500, 502, 503, 504} and attempt == 0:
            time.sleep(0.5)
            continue
        if status >= 500:
            raise DrawingProviderError(
                f"Cloudflare Workers AI is temporarily unavailable (HTTP {status}); "
                "the request was not retried further."
            )
        if not response.ok:
            raise DrawingProviderError(
                f"Cloudflare Workers AI rejected the image request (HTTP {status})."
            )
        break

    if response is None:
        raise DrawingProviderError("Cloudflare did not return an image response.")

    content_type = response.headers.get("Content-Type", "").casefold()
    if content_type.startswith("image/"):
        image_data = response.content
    else:
        try:
            payload = response.json()
            result = payload.get("result", payload)
            image_b64 = result["image"]
            image_data = base64.b64decode(image_b64, validate=True)
        except (ValueError, KeyError, TypeError) as exc:
            raise DrawingProviderError(
                f"Cloudflare returned an invalid image response ({type(exc).__name__})."
            ) from exc
    validated_image = _validate_image(image_data, "Cloudflare Workers AI")
    print("[DrawingProvider] Image received and validated.")
    return validated_image, "Cloudflare Workers AI"


def render_kroki_diagram(
    source: str,
    diagram_type: str = "mermaid",
    output_format: str = "png",
    endpoint: str | None = None,
    timeout: float = 30,
) -> bytes:
    diagram_type = (diagram_type or "mermaid").casefold()
    output_format = (output_format or "png").casefold()
    if diagram_type not in {"mermaid", "graphviz", "plantuml"}:
        raise DrawingProviderError(f"Unsupported Kroki diagram type: {diagram_type}.")
    if output_format != "png":
        raise DrawingProviderError("Paint diagram rendering currently requires PNG output.")
    if not isinstance(source, str) or not source.strip() or len(source) > 30_000:
        raise DrawingProviderError("Diagram source must contain 1–30000 characters.")

    url = (endpoint or os.environ.get("JARVIS_KROKI_URL") or "https://kroki.io").rstrip("/")
    last_error = None
    for attempt in range(2):
        try:
            response = requests.post(
                f"{url}/{diagram_type}/{output_format}",
                data=source.encode("utf-8"),
                headers={"Content-Type": "text/plain; charset=utf-8"},
                timeout=timeout,
            )
        except (requests.Timeout, requests.ConnectionError) as exc:
            last_error = exc
            if attempt == 0:
                time.sleep(0.4)
                continue
            raise DrawingProviderError(
                f"Kroki could not be reached: {type(exc).__name__}: {exc}"
            ) from exc

        if response.status_code >= 500 and attempt == 0:
            time.sleep(0.4)
            continue
        if not response.ok:
            detail = response.text[:300] if response.text else "no error details"
            raise DrawingProviderError(
                f"Kroki returned HTTP {response.status_code}: {detail}"
            )
        if len(response.content) > _MAX_IMAGE_BYTES:
            raise DrawingProviderError("Kroki image exceeds the 20 MB limit.")
        if not response.content.startswith(_PNG_SIGNATURE):
            raise DrawingProviderError("Kroki response was not a PNG image.")
        return response.content

    raise DrawingProviderError(f"Kroki rendering failed: {last_error}")


def generate_image(prompt: str, settings: dict) -> tuple[bytes, str]:
    if not isinstance(settings, dict):
        raise DrawingProviderError("Image generation is not configured.")
    provider = str(settings.get("provider", "")).casefold().strip()
    if provider not in {"pollinations", "cloudflare"}:
        raise DrawingProviderError(
            "Image generation is disabled. Configure an explicit provider first."
        )
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 2048:
        raise DrawingProviderError("Image prompt must contain 1–2048 characters.")

    if provider == "cloudflare":
        return generate_cloudflare_image(prompt, settings)

    if provider == "pollinations":
        api_key = settings.get("api_key") or os.environ.get("POLLINATIONS_API_KEY")
        if not api_key:
            raise DrawingProviderError(
                "Pollinations is not enabled: configure a user-authorized API key. "
                "Requests may use account balance; no request was sent."
            )
        model = str(
            settings.get("model", "black-forest-labs/flux.1-schnell")
        ).strip()
        endpoint = str(
            settings.get("endpoint", "https://gen.pollinations.ai")
        ).rstrip("/")
        try:
            response = requests.get(
                f"{endpoint}/image/{quote(prompt, safe='')}",
                params={
                    "model": model,
                    "width": int(settings.get("width", 1024)),
                    "height": int(settings.get("height", 1024)),
                },
                headers={"Authorization": f"Bearer {api_key}"},
                timeout=90,
            )
        except requests.RequestException as exc:
            raise DrawingProviderError(
                f"Pollinations request failed: {type(exc).__name__}: {exc}"
            ) from exc
        if not response.ok:
            raise DrawingProviderError(
                f"Pollinations returned HTTP {response.status_code}: "
                f"{response.text[:300]}"
            )
        return _validate_image(response.content, "Pollinations"), provider

    raise DrawingProviderError(f"Image provider {provider!r} is not implemented.")
