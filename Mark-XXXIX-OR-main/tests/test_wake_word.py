import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from actions.wake_word import classify_voice_lifecycle_command, wait_for_wake_word
from main import JarvisLive, _PLAYBACK_TURN_END


def _turn_complete_response(input_transcription=None, tool_call=None, data=None):
    return SimpleNamespace(
        server_content=SimpleNamespace(
            interrupted=False,
            output_transcription=None,
            input_transcription=input_transcription,
            turn_complete=True,
        ),
        data=data,
        tool_call=tool_call,
    )


class _FakeLifecycleSession:
    def __init__(self, responses):
        self.responses = responses
        self.ack_requested = asyncio.Event()
        self.acknowledgement = None
        self.tool_responses = None

    def receive(self):
        async def stream():
            for response in self.responses:
                yield response
            await self.ack_requested.wait()
            yield _turn_complete_response(data=b"ack audio")
            await asyncio.Future()

        return stream()

    async def send_client_content(self, **kwargs):
        self.acknowledgement = kwargs
        self.ack_requested.set()

    async def send_tool_response(self, function_responses):
        self.tool_responses = function_responses


class VoiceLifecycleCommandTests(unittest.TestCase):
    def test_explicit_sleep_and_exit_phrases_are_classified(self):
        self.assertEqual(classify_voice_lifecycle_command("Go to sleep."), "sleep")
        self.assertEqual(
            classify_voice_lifecycle_command("Jarvis, please go to sleep!"),
            "sleep",
        )
        self.assertEqual(
            classify_voice_lifecycle_command("Go to sleep now."),
            "sleep",
        )
        self.assertEqual(
            classify_voice_lifecycle_command("Can you go to sleep?"),
            "sleep",
        )
        self.assertEqual(
            classify_voice_lifecycle_command("JARVIS, can you go to sleep?"),
            "sleep",
        )
        self.assertEqual(
            classify_voice_lifecycle_command("Could you go to sleep?"),
            "sleep",
        )
        self.assertEqual(
            classify_voice_lifecycle_command("Please take a rest."),
            "sleep",
        )
        self.assertEqual(
            classify_voice_lifecycle_command("Please go to sleep."),
            "sleep",
        )
        self.assertEqual(
            classify_voice_lifecycle_command("Please sleep."),
            "sleep",
        )
        self.assertEqual(classify_voice_lifecycle_command("Sleep."), "sleep")
        self.assertEqual(
            classify_voice_lifecycle_command("JARVIS, sleep."),
            "sleep",
        )
        self.assertEqual(
            classify_voice_lifecycle_command("Enter sleep mode."),
            "sleep",
        )
        self.assertEqual(
            classify_voice_lifecycle_command("Take a rest."),
            "sleep",
        )
        self.assertEqual(
            classify_voice_lifecycle_command("I want you to go to sleep."),
            "sleep",
        )
        self.assertEqual(
            classify_voice_lifecycle_command("Jarvis, go to sleep."),
            "sleep",
        )
        self.assertEqual(classify_voice_lifecycle_command("Exit JARVIS."), "exit")
        self.assertEqual(classify_voice_lifecycle_command("Exit."), "exit")
        self.assertEqual(
            classify_voice_lifecycle_command("You may exit."),
            "exit",
        )
        self.assertEqual(
            classify_voice_lifecycle_command("Terminate JARVIS."),
            "exit",
        )
        self.assertEqual(
            classify_voice_lifecycle_command("Jarvis, shut down."),
            "exit",
        )
        self.assertEqual(
            classify_voice_lifecycle_command("Jarvis shut down."),
            "exit",
        )
        self.assertEqual(
            classify_voice_lifecycle_command("Close JARVIS."),
            "exit",
        )
        self.assertEqual(
            classify_voice_lifecycle_command("Quit JARVIS."),
            "exit",
        )
        self.assertEqual(
            classify_voice_lifecycle_command("Shut down JARVIS."),
            "exit",
        )
        self.assertEqual(
            classify_voice_lifecycle_command("Please quit JARVIS."),
            "exit",
        )

    def test_lifecycle_phrases_in_ordinary_text_do_not_match(self):
        for text in (
            "Tell me how to put a computer to sleep.",
            "Sleep mode.",
            "Write a script called exit jarvis.",
            "I want to sleep after this task.",
            "Put Windows to sleep.",
            "Put my computer to sleep.",
            "Please exit the browser.",
            "Exit Chrome.",
            "Put Windows to sleep.",
            "Put my computer to sleep.",
        ):
            with self.subTest(text=text):
                self.assertIsNone(classify_voice_lifecycle_command(text))


class _FakeOutputReader:
    def __init__(self, lines=()):
        self.messages = asyncio.Queue()
        for line in lines:
            self.messages.put_nowait(line)
        self.active_reads = 0
        self.max_active_reads = 0
        self.read_calls = 0
        self.read_started = asyncio.Event()

    async def readline(self):
        self.active_reads += 1
        self.max_active_reads = max(self.max_active_reads, self.active_reads)
        self.read_calls += 1
        self.read_started.set()
        try:
            return await self.messages.get()
        finally:
            self.active_reads -= 1

    def finish(self):
        self.messages.put_nowait(b"")

    async def read(self):
        return b""


class _FakeInputWriter:
    def __init__(self):
        self.data = []

    def write(self, data):
        self.data.append(data)

    async def drain(self):
        pass

    def close(self):
        pass

    async def wait_closed(self):
        pass


class _FakeWakeProcess:
    def __init__(self, lines=(), on_exit=None):
        self.stdin = _FakeInputWriter()
        self.stdout = _FakeOutputReader(lines)
        self.stderr = _FakeOutputReader()
        self.returncode = None
        self.waited = False
        self.on_exit = on_exit

    async def wait(self):
        if self.returncode is None:
            self.returncode = 0
            self.waited = True
            self.stdout.finish()
            if self.on_exit:
                self.on_exit()
        return self.returncode

    def kill(self):
        self.returncode = -1
        self.stdout.finish()


class LocalWakeWordTests(unittest.IsolatedAsyncioTestCase):
    async def _wait_until_reading(self, reader, count):
        for _ in range(100):
            if reader.read_calls >= count:
                return
            await asyncio.sleep(0.01)
        self.fail(f"Reader did not reach read call {count}.")

    async def test_wake_listener_stops_and_releases_process_after_wake(self):
        process = _FakeWakeProcess((b"READY\n", b"WAKE\n"))
        with (
            patch("actions.wake_word.shutil.which", return_value="powershell.exe"),
            patch(
                "actions.wake_word.asyncio.create_subprocess_exec",
                return_value=process,
            ),
        ):
            self.assertTrue(await wait_for_wake_word(lambda: True))

        self.assertEqual(process.stdin.data, [b"STOP\n"])
        self.assertTrue(process.waited)
        self.assertEqual(process.stdout.active_reads, 0)

    async def test_repeated_polling_uses_exactly_one_output_reader(self):
        process = _FakeWakeProcess((b"READY\n",))
        checks = 0

        def should_listen():
            nonlocal checks
            checks += 1
            return checks < 5

        with (
            patch("actions.wake_word.shutil.which", return_value="powershell.exe"),
            patch(
                "actions.wake_word.asyncio.create_subprocess_exec",
                return_value=process,
            ),
        ):
            self.assertFalse(await wait_for_wake_word(should_listen))

        self.assertEqual(process.stdout.max_active_reads, 1)
        self.assertEqual(process.stdout.active_reads, 0)
        self.assertTrue(process.waited)

    async def test_cancellation_stops_process_and_joins_the_output_reader(self):
        process = _FakeWakeProcess((b"READY\n",))
        with (
            patch("actions.wake_word.shutil.which", return_value="powershell.exe"),
            patch(
                "actions.wake_word.asyncio.create_subprocess_exec",
                return_value=process,
            ),
        ):
            listener = asyncio.create_task(wait_for_wake_word(lambda: True))
            await self._wait_until_reading(process.stdout, 2)
            listener.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await listener

        self.assertEqual(process.stdin.data, [b"STOP\n"])
        self.assertTrue(process.waited)
        self.assertEqual(process.stdout.active_reads, 0)

    async def test_unexpected_output_eof_is_reported_after_cleanup(self):
        process = _FakeWakeProcess((b"READY\n", b""))
        with (
            patch("actions.wake_word.shutil.which", return_value="powershell.exe"),
            patch(
                "actions.wake_word.asyncio.create_subprocess_exec",
                return_value=process,
            ),
        ):
            with self.assertRaisesRegex(
                RuntimeError,
                "stopped unexpectedly",
            ):
                await wait_for_wake_word(lambda: True)

        self.assertEqual(process.stdin.data, [b"STOP\n"])
        self.assertTrue(process.waited)
        self.assertEqual(process.stdout.active_reads, 0)

    async def test_restart_waits_for_previous_listener_to_fully_exit(self):
        active_processes = 0
        maximum_active_processes = 0
        processes = []

        async def create_process(*args, **kwargs):
            nonlocal active_processes, maximum_active_processes
            active_processes += 1
            maximum_active_processes = max(
                maximum_active_processes,
                active_processes,
            )

            def on_exit():
                nonlocal active_processes
                active_processes -= 1

            process = _FakeWakeProcess(
                (b"READY\n", b"WAKE\n"),
                on_exit=on_exit,
            )
            processes.append(process)
            return process

        with (
            patch("actions.wake_word.shutil.which", return_value="powershell.exe"),
            patch(
                "actions.wake_word.asyncio.create_subprocess_exec",
                side_effect=create_process,
            ),
        ):
            self.assertTrue(await wait_for_wake_word(lambda: True))
            self.assertTrue(await wait_for_wake_word(lambda: True))

        self.assertEqual(maximum_active_processes, 1)
        self.assertEqual(active_processes, 0)
        self.assertEqual(len(processes), 2)
        self.assertTrue(all(process.waited for process in processes))
        self.assertTrue(
            all(process.stdout.active_reads == 0 for process in processes)
        )


class LifecycleIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def _finish_playback_turns(self, jarvis, turn_count):
        for turn in range(turn_count):
            if turn:
                _, audio = await jarvis.audio_in_queue.get()
                self.assertEqual(audio, b"ack audio")
            _, marker = await jarvis.audio_in_queue.get()
            self.assertIs(marker, _PLAYBACK_TURN_END)
            jarvis._lifecycle_playback_done.set()

    async def test_finalized_voice_lifecycle_command_is_captured(self):
        ui = SimpleNamespace(
            muted=False,
            set_state=lambda state: None,
            write_log=lambda message: None,
        )
        jarvis = JarvisLive(ui)
        jarvis._lifecycle_event = asyncio.Event()

        jarvis._accept_finalized_voice_command("Go to sleep.", "en-US")

        self.assertEqual(jarvis._pending_lifecycle_action, "sleep")
        self.assertFalse(jarvis._lifecycle_event.is_set())

    async def test_short_sleep_voice_command_requests_sleep_transition(self):
        ui = SimpleNamespace(
            muted=False,
            set_state=lambda state: None,
            write_log=lambda message: None,
        )
        jarvis = JarvisLive(ui)
        jarvis.session = _FakeLifecycleSession([
            _turn_complete_response(SimpleNamespace(
                text="Can you go to sleep?",
                language_code="en-US",
                confidence=0.98,
                finished=True,
            ), data=b"ordinary refusal audio")
        ])
        jarvis.audio_in_queue = asyncio.Queue()
        jarvis._lifecycle_event = asyncio.Event()
        jarvis._lifecycle_playback_done = asyncio.Event()

        playback = asyncio.create_task(self._finish_playback_turns(jarvis, 2))
        with patch("main._update_memory_async"):
            await jarvis._receive_audio()
        await playback

        self.assertEqual(jarvis.audio_in_queue.qsize(), 0)
        self.assertIn(
            "Going to sleep now, Sir.",
            jarvis.session.acknowledgement["turns"]["parts"][0]["text"],
        )
        self.assertEqual(jarvis._pending_lifecycle_action, None)
        self.assertEqual(jarvis._lifecycle_action, "sleep")
        self.assertTrue(jarvis._lifecycle_event.is_set())

    async def test_exit_voice_command_requests_exit_transition(self):
        ui = SimpleNamespace(
            muted=False,
            set_state=lambda state: None,
            write_log=lambda message: None,
        )
        jarvis = JarvisLive(ui)
        jarvis.session = _FakeLifecycleSession([
            _turn_complete_response(SimpleNamespace(
                text="You may exit.",
                language_code="en-US",
                confidence=0.98,
                finished=True,
            ), data=b"ordinary exit response")
        ])
        jarvis.audio_in_queue = asyncio.Queue()
        jarvis._lifecycle_event = asyncio.Event()
        jarvis._lifecycle_playback_done = asyncio.Event()

        playback = asyncio.create_task(self._finish_playback_turns(jarvis, 2))
        with patch("main._update_memory_async"):
            await jarvis._receive_audio()
        await playback

        self.assertIn(
            "Goodbye, Sir. JARVIS is shutting down now.",
            jarvis.session.acknowledgement["turns"]["parts"][0]["text"],
        )
        self.assertEqual(jarvis._pending_lifecycle_action, None)
        self.assertEqual(jarvis._lifecycle_action, "exit")
        self.assertTrue(jarvis._lifecycle_event.is_set())

    async def test_run_waits_for_local_wake_and_supports_repeated_transitions(self):
        order = []
        ui = SimpleNamespace(
            muted=False,
            set_state=lambda state: order.append(("state", state)),
            write_log=lambda message: order.append(("log", message)),
        )
        jarvis = JarvisLive(ui)
        greetings_enabled = []

        async def local_wake(_should_listen):
            order.append(("wake", None))
            return True

        async def run_awake(_client):
            order.append(("awake", None))
            greetings_enabled.append(jarvis._startup_greeting_sent)
            jarvis._startup_greeting_sent = True
            next_action = (
                "sleep"
                if order.count(("awake", None)) <= 2
                else "exit"
            )
            jarvis._request_lifecycle_transition(next_action)

        with (
            patch("main._get_api_key", return_value="not-used"),
            patch("main.genai.Client", return_value=object()),
            patch("main.wait_for_wake_word", side_effect=local_wake),
            patch.object(jarvis, "_run_awake", side_effect=run_awake),
        ):
            await jarvis.run()

        self.assertEqual(
            [entry[0] for entry in order if entry[0] in {"wake", "awake"}],
            ["wake", "awake", "wake", "awake", "wake", "awake"],
        )
        self.assertEqual(
            [entry[1] for entry in order if entry[0] == "state"],
            ["SLEEPING", "SLEEPING", "SLEEPING", "OFFLINE"],
        )
        self.assertEqual(greetings_enabled, [False, False, False])

    async def test_listener_failure_is_logged_and_retried(self):
        logs = []
        ui = SimpleNamespace(
            muted=False,
            set_state=lambda state: None,
            write_log=logs.append,
        )
        jarvis = JarvisLive(ui)
        attempts = 0

        async def local_wake(_should_listen):
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise RuntimeError("temporary listener failure")
            return True

        async def run_awake(_client):
            jarvis._request_lifecycle_transition("exit")

        with (
            patch("main._get_api_key", return_value="not-used"),
            patch("main.genai.Client", return_value=object()),
            patch("main.wait_for_wake_word", side_effect=local_wake),
            patch.object(jarvis, "_run_awake", side_effect=run_awake),
        ):
            await jarvis.run()

        self.assertEqual(attempts, 2)
        self.assertTrue(any("temporary listener failure" in log for log in logs))
        self.assertTrue(any("Retrying local wake-word detection" in log for log in logs))

    async def test_exit_transition_waits_for_farewell_playback_marker(self):
        ui = SimpleNamespace(
            muted=False,
            set_state=lambda state: None,
            write_log=lambda message: None,
        )
        jarvis = JarvisLive(ui)
        jarvis.session = _FakeLifecycleSession([_turn_complete_response()])
        jarvis.audio_in_queue = asyncio.Queue()
        jarvis._lifecycle_event = asyncio.Event()
        jarvis._lifecycle_playback_done = asyncio.Event()
        jarvis._pending_lifecycle_action = "exit"

        playback = asyncio.create_task(self._finish_playback_turns(jarvis, 2))
        await jarvis._receive_audio()
        await playback

        self.assertIn(
            "Goodbye, Sir. JARVIS is shutting down now.",
            jarvis.session.acknowledgement["turns"]["parts"][0]["text"],
        )
        self.assertEqual(jarvis._lifecycle_action, "exit")
        self.assertTrue(jarvis._lifecycle_event.is_set())
        self.assertTrue(jarvis._lifecycle_playback_done.is_set())

    async def test_exit_is_not_requested_if_farewell_playback_is_unconfirmed(self):
        ui = SimpleNamespace(
            muted=False,
            set_state=lambda state: None,
            write_log=lambda message: None,
        )
        jarvis = JarvisLive(ui)
        jarvis.session = _FakeLifecycleSession([_turn_complete_response()])
        jarvis.audio_in_queue = asyncio.Queue()
        jarvis._lifecycle_event = asyncio.Event()
        jarvis._lifecycle_playback_done = asyncio.Event()
        jarvis._pending_lifecycle_action = "exit"
        playback_started = asyncio.Event()

        async def play_only_first_marker():
            _, marker = await jarvis.audio_in_queue.get()
            self.assertIs(marker, _PLAYBACK_TURN_END)
            jarvis._lifecycle_playback_done.set()
            playback_started.set()

        playback = asyncio.create_task(play_only_first_marker())
        actual_wait_for = asyncio.wait_for
        timeout_seen = asyncio.Event()
        wait_calls = 0

        async def playback_timeout(coroutine, timeout):
            nonlocal wait_calls
            wait_calls += 1
            if wait_calls == 1:
                return await actual_wait_for(coroutine, timeout)
            coroutine.close()
            timeout_seen.set()
            raise asyncio.TimeoutError

        with patch("main.asyncio.wait_for", side_effect=playback_timeout):
            task = asyncio.create_task(jarvis._receive_audio())
            await timeout_seen.wait()
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        await playback

        self.assertFalse(jarvis._lifecycle_event.is_set())
        self.assertIsNone(jarvis._lifecycle_action)
        self.assertIsNone(jarvis._pending_lifecycle_action)

    async def test_sleep_command_does_not_dispatch_other_tools(self):
        blocked_call = SimpleNamespace(
            function_calls=[
                SimpleNamespace(
                    id="blocked-tool",
                    name="open_app",
                    args={"app_name": "Paint"},
                ),
                SimpleNamespace(
                    id="blocked-power",
                    name="computer_settings",
                    args={"action": "sleep"},
                ),
                SimpleNamespace(
                    id="blocked-shutdown",
                    name="shutdown_jarvis",
                    args={},
                ),
            ]
        )
        ui = SimpleNamespace(
            muted=False,
            set_state=lambda state: None,
            write_log=lambda message: None,
        )
        jarvis = JarvisLive(ui)
        jarvis.session = _FakeLifecycleSession([
            SimpleNamespace(
                server_content=SimpleNamespace(
                    interrupted=False,
                    output_transcription=None,
                    input_transcription=None,
                    turn_complete=False,
                ),
                data=None,
                tool_call=blocked_call,
            ),
            _turn_complete_response(),
        ])
        jarvis.audio_in_queue = asyncio.Queue()
        jarvis._lifecycle_event = asyncio.Event()
        jarvis._lifecycle_playback_done = asyncio.Event()
        jarvis._pending_lifecycle_action = "sleep"

        playback = asyncio.create_task(self._finish_playback_turns(jarvis, 2))
        with (
            patch("main.open_app") as open_app,
            patch("main.computer_settings") as computer_settings,
            patch.object(jarvis, "speak") as speak,
        ):
            await jarvis._receive_audio()
        await playback

        open_app.assert_not_called()
        computer_settings.assert_not_called()
        speak.assert_not_called()
        self.assertIn(
            "No other action was executed",
            jarvis.session.tool_responses[0].response["result"],
        )
        self.assertEqual(jarvis._lifecycle_action, "sleep")

    async def test_shutdown_tool_requests_graceful_exit_instead_of_forced_process_exit(self):
        ui = SimpleNamespace(
            muted=False,
            set_state=lambda state: None,
            write_log=lambda message: None,
        )
        jarvis = JarvisLive(ui)
        jarvis._lifecycle_event = asyncio.Event()
        jarvis._record_latest_user_request("Exit JARVIS.", source="typed")
        call = SimpleNamespace(
            name="shutdown_jarvis",
            args={},
            id="graceful-exit",
        )

        with patch.object(jarvis, "speak") as speak:
            response = await jarvis._execute_tool(call)

        speak.assert_called_once_with("Goodbye, sir.")
        self.assertEqual(jarvis._pending_lifecycle_action, "exit")
        self.assertFalse(jarvis._lifecycle_event.is_set())
        self.assertIn("Graceful shutdown", response.response["result"])

    async def test_shutdown_tool_call_without_explicit_exit_does_not_exit(self):
        ui = SimpleNamespace(
            muted=False,
            set_state=lambda state: None,
            write_log=lambda message: None,
        )
        jarvis = JarvisLive(ui)
        jarvis._lifecycle_event = asyncio.Event()
        jarvis._record_latest_user_request(
            "Can you go to sleep?",
            source="voice",
        )
        jarvis._set_pending_lifecycle_action("sleep")
        call = SimpleNamespace(
            name="shutdown_jarvis",
            args={},
            id="misrouted-shutdown",
        )

        with patch.object(jarvis, "speak") as speak:
            response = await jarvis._execute_tool(call)

        speak.assert_not_called()
        self.assertEqual(jarvis._pending_lifecycle_action, "sleep")
        self.assertFalse(jarvis._lifecycle_event.is_set())
        self.assertIn("only exit", response.response["result"])

    async def test_shutdown_tool_call_from_ordinary_conversation_is_rejected(self):
        ui = SimpleNamespace(
            muted=False,
            set_state=lambda state: None,
            write_log=lambda message: None,
        )
        jarvis = JarvisLive(ui)
        jarvis._lifecycle_event = asyncio.Event()
        jarvis._record_latest_user_request(
            "Tell me about sleep mode.",
            source="voice",
        )
        call = SimpleNamespace(
            name="shutdown_jarvis",
            args={},
            id="ordinary-response-shutdown",
        )

        with patch.object(jarvis, "speak") as speak:
            response = await jarvis._execute_tool(call)

        speak.assert_not_called()
        self.assertIsNone(jarvis._pending_lifecycle_action)
        self.assertFalse(jarvis._lifecycle_event.is_set())
        self.assertIn("only exit", response.response["result"])


if __name__ == "__main__":
    unittest.main()
