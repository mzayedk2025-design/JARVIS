import asyncio
import base64
import re
import shutil
from pathlib import Path
from typing import Callable


_WAKE_SCRIPT = Path(__file__).with_name("local_wake_word.ps1")
_OUTPUT_CLOSED = object()


def classify_voice_lifecycle_command(text: str) -> str | None:
    normalized = re.sub(r"[^a-z0-9]+", " ", text.casefold()).strip()
    normalized = re.sub(r"\s+", " ", normalized)

    sleep_commands = {
        "go to sleep",
        "jarvis go to sleep",
        "go to sleep now",
        "jarvis go to sleep now",
        "please go to sleep",
        "jarvis please go to sleep",
        "jarvis enter sleep mode",
        "put yourself to sleep",
        "jarvis put yourself to sleep",
        "put jarvis to sleep",
        "jarvis sleep mode",
    }
    exit_commands = {
        "exit jarvis",
        "jarvis exit",
        "quit jarvis",
        "jarvis quit",
        "close jarvis",
        "jarvis close",
        "shutdown jarvis",
        "shut down jarvis",
        "jarvis shutdown",
        "jarvis shut down",
    }

    if normalized in sleep_commands:
        return "sleep"
    if normalized in exit_commands:
        return "exit"
    return None


async def wait_for_wake_word(should_listen: Callable[[], bool]) -> bool:
    powershell = shutil.which("powershell.exe") or shutil.which("powershell")
    if not powershell:
        raise RuntimeError("Windows PowerShell is required for local wake-word detection.")

    script = _WAKE_SCRIPT.read_text(encoding="utf-8")
    encoded_script = base64.b64encode(script.encode("utf-16le")).decode("ascii")
    process = await asyncio.create_subprocess_exec(
        powershell,
        "-NoLogo",
        "-NoProfile",
        "-NonInteractive",
        "-EncodedCommand",
        encoded_script,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    if process.stdin is None or process.stdout is None or process.stderr is None:
        raise RuntimeError("Could not establish local wake-word listener pipes.")

    messages = asyncio.Queue()
    reader_task = asyncio.create_task(_read_listener_output(process.stdout, messages))
    try:
        ready = await asyncio.wait_for(messages.get(), timeout=20)
        if ready is _OUTPUT_CLOSED:
            raise RuntimeError("Local wake-word recognizer stopped before becoming ready.")
        if isinstance(ready, Exception):
            raise RuntimeError(f"Could not read local wake-word listener output: {ready}")
        if ready.strip() != b"READY":
            raise RuntimeError("Local wake-word recognizer returned an unexpected startup message.")

        while True:
            try:
                message = await asyncio.wait_for(messages.get(), timeout=0.1)
            except asyncio.TimeoutError:
                message = None
            if not should_listen():
                return False
            if message is None:
                continue
            if message is _OUTPUT_CLOSED:
                raise RuntimeError("Local wake-word recognizer stopped unexpectedly.")
            if isinstance(message, Exception):
                raise RuntimeError(f"Could not read local wake-word listener output: {message}")
            if message.strip() == b"WAKE":
                return True
            raise RuntimeError("Local wake-word recognizer returned an unexpected response.")
    finally:
        if process.returncode is None:
            try:
                process.stdin.write(b"STOP\n")
                await process.stdin.drain()
            except (BrokenPipeError, ConnectionResetError):
                pass
            try:
                await asyncio.wait_for(process.wait(), timeout=5)
            except asyncio.TimeoutError:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
                await process.wait()
        reader_done, _ = await asyncio.wait({reader_task}, timeout=2)
        if not reader_done:
            reader_task.cancel()
            await asyncio.gather(reader_task, return_exceptions=True)
        else:
            await reader_task
        process.stdin.close()
        try:
            await process.stdin.wait_closed()
        except (BrokenPipeError, ConnectionResetError):
            pass
        error = (await process.stderr.read()).decode("utf-8", errors="replace").strip()
        if process.returncode not in (0, None):
            detail = f": {error}" if error else ""
            raise RuntimeError(
                f"Local wake-word recognizer exited with code {process.returncode}{detail}"
            )


async def _read_listener_output(reader, messages: asyncio.Queue) -> None:
    try:
        while True:
            message = await reader.readline()
            if not message:
                break
            await messages.put(message)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        await messages.put(exc)
    finally:
        await messages.put(_OUTPUT_CLOSED)
