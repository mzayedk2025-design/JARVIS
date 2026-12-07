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

    account_id = str(settings.get("account_id") or os.environ.get(
        "CLOUDFLARE_ACCOUNT_ID", ""
    )).strip()
    api_token = str(settings.get("api_token") or os.environ.get(
        "CLOUDFLARE_API_TOKEN", ""
    )).strip()
    if not account_id or not api_token:
        raise DrawingProviderError(
            "Cloudflare Workers AI is not enabled: configure an account ID and API "
            "token. Cloudflare usage may be billable; no request was sent."
        )
    model = str(
        settings.get("model", "@cf/black-forest-labs/flux-1-schnell")
    ).strip()
    endpoint = (
        "https://api.cloudflare.com/client/v4/accounts/"
        f"{quote(account_id, safe='')}/ai/run/{quote(model, safe='@/-')}"
    )
    try:
        response = requests.post(
            endpoint,
            json={"prompt": prompt},
            headers={"Authorization": f"Bearer {api_token}"},
            timeout=90,
        )
    except requests.RequestException as exc:
        raise DrawingProviderError(
            f"Cloudflare Workers AI request failed: {type(exc).__name__}: {exc}"
        ) from exc
    if not response.ok:
        raise DrawingProviderError(
            f"Cloudflare Workers AI returned HTTP {response.status_code}: "
            f"{response.text[:300]}"
        )
    try:
        image_b64 = response.json()["result"]["image"]
        image_data = base64.b64decode(image_b64, validate=True)
    except (ValueError, KeyError, TypeError) as exc:
        raise DrawingProviderError(
            f"Cloudflare Workers AI returned an invalid image response: {exc}"
        ) from exc
    return _validate_image(image_data, "Cloudflare Workers AI"), provider
