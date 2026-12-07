import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from main import (
    JarvisLive,
    PLAYBACK_BATCH_BYTES,
    STARTUP_GREETING,
    _PLAYBACK_INTERRUPTED,
    _PLAYBACK_TURN_END,
)


class LiveAudioQueueTests(unittest.TestCase):
    def test_input_overflow_discards_oldest_audio_and_keeps_queue_bounded(self):
        jarvis = JarvisLive(SimpleNamespace())
        jarvis.out_queue = asyncio.Queue(maxsize=2)

        jarvis._enqueue_input_audio(b"first")
        jarvis._enqueue_input_audio(b"second")
        jarvis._enqueue_input_audio(b"latest")

        self.assertEqual(jarvis.out_queue.qsize(), 2)
        self.assertEqual(jarvis.out_queue.get_nowait()["data"], b"second")
        self.assertEqual(jarvis.out_queue.get_nowait()["data"], b"latest")


class LiveAudioPlaybackTests(unittest.IsolatedAsyncioTestCase):
    async def test_playback_batches_chunks_and_finishes_after_turn_marker(self):
        class FakeOutputStream:
            def __init__(self, **kwargs):
                self.writes = []

            def start(self):
                pass

            def write(self, data):
                self.writes.append(data)

            def stop(self):
                pass

            def close(self):
                pass

        logs = []
        jarvis = JarvisLive(SimpleNamespace(write_log=logs.append))
        jarvis.audio_in_queue = asyncio.Queue()
        jarvis._audio_generation = 0
        jarvis._startup_greeting_in_progress = True
        jarvis._startup_greeting_log_pending = True
        jarvis._startup_greeting_audio_received = True
        states = []
        stream_holder = []

        def create_stream(**kwargs):
            stream = FakeOutputStream(**kwargs)
            stream_holder.append(stream)
            return stream

        jarvis.audio_in_queue.put_nowait((0, b"a" * (PLAYBACK_BATCH_BYTES // 2)))
        jarvis.audio_in_queue.put_nowait((0, b"b" * (PLAYBACK_BATCH_BYTES // 2)))
        jarvis.audio_in_queue.put_nowait((0, _PLAYBACK_TURN_END))

        with (
            patch("main.sd.RawOutputStream", side_effect=create_stream),
            patch.object(jarvis, "set_speaking", side_effect=states.append),
        ):
            task = asyncio.create_task(jarvis._play_audio())
            await asyncio.wait_for(
                self._wait_for_turn_end(jarvis, states),
                timeout=1,
            )
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task

        self.assertEqual(stream_holder[0].writes, [b"a" * (PLAYBACK_BATCH_BYTES // 2) + b"b" * (PLAYBACK_BATCH_BYTES // 2)])
        self.assertIn(False, states)
        self.assertFalse(jarvis._startup_greeting_in_progress)
        self.assertEqual(logs, [f"Jarvis: {STARTUP_GREETING}"])

    async def test_greeting_waits_for_both_audio_streams_and_is_sent_only_once(self):
        class FakeSession:
            def __init__(self):
                self.sent = []

            async def send_client_content(self, **kwargs):
                self.sent.append(kwargs)

        ui = SimpleNamespace(
            muted=False,
            set_state=lambda state: None,
            write_log=lambda text: None,
        )
        jarvis = JarvisLive(ui)
        jarvis.session = FakeSession()
        jarvis._microphone_ready = asyncio.Event()
        jarvis._playback_ready = asyncio.Event()

        ready = asyncio.create_task(jarvis._wait_for_audio_ready())
        await asyncio.sleep(0)
        self.assertFalse(ready.done())
        jarvis._microphone_ready.set()
        await asyncio.sleep(0)
        self.assertFalse(ready.done())
        jarvis._playback_ready.set()
        await ready

        self.assertTrue(await jarvis._send_startup_greeting())
        self.assertFalse(await jarvis._send_startup_greeting())
        self.assertEqual(len(jarvis.session.sent), 1)
        self.assertIn(STARTUP_GREETING, jarvis.session.sent[0]["turns"]["parts"][0]["text"])
        self.assertTrue(jarvis._startup_greeting_in_progress)

    async def _wait_for_turn_end(self, jarvis, states):
        while jarvis.audio_in_queue.qsize() or not states:
            await asyncio.sleep(0)
        while states[-1] is not False:
            await asyncio.sleep(0)

    async def test_missing_startup_audio_reports_failure_instead_of_greeting(self):
        class FakeOutputStream:
            def __init__(self, **kwargs):
                pass

            def start(self):
                pass

            def stop(self):
                pass

            def close(self):
                pass

        logs = []
        jarvis = JarvisLive(SimpleNamespace(
            muted=False,
            set_state=lambda state: None,
            write_log=logs.append,
        ))
        jarvis.audio_in_queue = asyncio.Queue()
        jarvis._audio_generation = 0
        jarvis._startup_greeting_in_progress = True
        jarvis._startup_greeting_log_pending = True
        jarvis.audio_in_queue.put_nowait((0, _PLAYBACK_TURN_END))

        with patch("main.sd.RawOutputStream", FakeOutputStream):
            task = asyncio.create_task(jarvis._play_audio())
            for _ in range(20):
                if logs:
                    break
                await asyncio.sleep(0)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task

        self.assertEqual(
            logs,
            ["ERR: Startup greeting completed without audio output."],
        )

    async def test_interruption_discards_queued_stale_output(self):
        class FakeSession:
            def receive(self):
                async def stream():
                    yield SimpleNamespace(
                        data=None,
                        server_content=SimpleNamespace(
                            interrupted=True,
                            output_transcription=None,
                            input_transcription=None,
                            turn_complete=False,
                        ),
                        tool_call=None,
                    )
                    await asyncio.Future()
                return stream()

        ui = SimpleNamespace(
            muted=False,
            set_state=lambda state: None,
            write_log=lambda text: None,
        )
        jarvis = JarvisLive(ui)
        jarvis.session = FakeSession()
        jarvis.audio_in_queue = asyncio.Queue(maxsize=4)
        jarvis.audio_in_queue.put_nowait((0, b"stale response"))

        with patch.object(jarvis, "set_speaking"):
            task = asyncio.create_task(jarvis._receive_audio())
            await asyncio.sleep(0.01)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task

        self.assertEqual(jarvis._audio_generation, 1)
        self.assertEqual(jarvis.audio_in_queue.qsize(), 1)
        generation, marker = jarvis.audio_in_queue.get_nowait()
        self.assertEqual(generation, 1)
        self.assertIs(marker, _PLAYBACK_INTERRUPTED)


if __name__ == "__main__":
    unittest.main()
