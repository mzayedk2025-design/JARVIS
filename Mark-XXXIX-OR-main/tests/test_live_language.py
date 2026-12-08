import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from main import (
    JarvisLive,
    _is_drawing_request,
    _is_english_transcription,
    _merge_transcription,
)


class LiveLanguageTests(unittest.TestCase):
    def test_live_config_pins_input_transcription_and_speech_to_english(self):
        with (
            patch("main.load_memory", return_value={}),
            patch("main.format_memory_for_prompt", return_value=""),
            patch("main._load_system_prompt", return_value="Test system prompt"),
        ):
            config = JarvisLive(SimpleNamespace())._build_config()

        self.assertEqual(config.input_audio_transcription.language_codes, ["en-US"])
        self.assertEqual(config.speech_config.language_code, "en-US")
        self.assertIn("English is JARVIS's default", config.system_instruction)
        self.assertIn("Never translate English speech", config.system_instruction)
        self.assertIn("Treat requests to draw, sketch, illustrate", config.system_instruction)
        self.assertIn("A status follow-up such as", config.system_instruction)

    def test_english_transcripts_are_accepted_but_hindi_is_rejected(self):
        for phrase in (
            "Hello JARVIS.",
            "Open Paint.",
            "What is the weather today?",
            "Draw a spaceship.",
            "How are you?",
        ):
            with self.subTest(phrase=phrase):
                self.assertTrue(_is_english_transcription(phrase, "en-US"))

        self.assertFalse(_is_english_transcription("नमस्ते", "hi-IN"))
        self.assertFalse(_is_english_transcription("नमस्ते", None))
        self.assertTrue(_is_english_transcription("Can you draw a car for me?", "hi-IN"))

    def test_transcription_updates_merge_without_repeating_prefixes(self):
        merged = _merge_transcription("Open", "Open Paint.")
        self.assertEqual(merged, "Open Paint.")
        self.assertEqual(_merge_transcription(merged, "Paint."), merged)
        self.assertEqual(_merge_transcription(merged, "please"), "Open Paint. please")

    def test_generate_visual_requests_are_drawing_intents_not_followups(self):
        for request in (
            "Generate a detailed futuristic armoured character and open it in Paint.",
            "Generate a detailed futuristic city at night.",
            "Create a flowchart.",
        ):
            with self.subTest(request=request):
                self.assertTrue(_is_drawing_request(request))
        self.assertFalse(_is_drawing_request("Tell me when it's done."))


class LiveTranscriptionLogTests(unittest.IsolatedAsyncioTestCase):
    async def test_clear_canvas_routes_around_drawing_session_gate(self):
        ui = SimpleNamespace(
            muted=False,
            set_state=lambda state: None,
            write_log=lambda text: None,
        )
        jarvis = JarvisLive(ui)
        jarvis._record_latest_user_request("Clear the canvas.")
        draw_call = SimpleNamespace(
            name="computer_control",
            args={"action": "draw_object", "description": "Clear the canvas."},
            id="clear-canvas",
        )
        task_call = SimpleNamespace(
            name="agent_task",
            args={"goal": "Clear the canvas."},
            id="clear-canvas-task",
        )

        with (
            patch("main.has_active_drawing_session", return_value=False),
            patch(
                "main.computer_control",
                return_value="Cleared and verified the Paint canvas.",
            ) as clear,
        ):
            direct_result = await jarvis._execute_tool(draw_call)
            task_result = await jarvis._execute_tool(task_call)

        self.assertIn("Cleared and verified", direct_result.response["result"])
        self.assertIn("Cleared and verified", task_result.response["result"])
        self.assertEqual(clear.call_count, 2)
        for call_args in clear.call_args_list:
            parameters = call_args.kwargs.get(
                "parameters",
                call_args.args[0] if call_args.args else None,
            )
            self.assertEqual(parameters, {"action": "clear_canvas"})

    async def test_typed_generate_request_is_finalized_and_handed_off_unchanged(self):
        request = "Generate a detailed futuristic armoured character and open it in Paint."
        ui = SimpleNamespace(
            muted=False,
            set_state=lambda state: None,
            write_log=lambda text: None,
        )
        jarvis = JarvisLive(ui)
        jarvis._loop = object()

        async def send_client_content(**kwargs):
            return None

        jarvis.session = SimpleNamespace(send_client_content=send_client_content)
        call = SimpleNamespace(
            name="computer_control",
            args={"action": "draw_object", "description": "an armoured character"},
            id="typed-generate",
        )

        def consume_coroutine(coroutine, _loop):
            coroutine.close()

        with (
            patch("asyncio.run_coroutine_threadsafe", side_effect=consume_coroutine),
            patch("actions.confirmation.note_user_turn"),
            patch("actions.confirmation.update_user_turn_text"),
            patch(
                "main.computer_control",
                return_value="Generated and verified.",
            ) as draw,
        ):
            jarvis._on_text_command(request)
            result = await jarvis._execute_tool(call)

        self.assertIn("Generated and verified", result.response["result"])
        self.assertEqual(
            draw.call_args.kwargs["parameters"]["description"],
            request,
        )

    async def test_tool_description_is_used_if_user_text_state_is_missing(self):
        ui = SimpleNamespace(
            muted=False,
            set_state=lambda state: None,
            write_log=lambda text: None,
        )
        jarvis = JarvisLive(ui)
        call = SimpleNamespace(
            name="computer_control",
            args={"action": "draw_object", "description": "a detailed futuristic robot"},
            id="missing-request-state",
        )

        with patch(
            "main.computer_control",
            return_value="Generated and verified.",
        ) as draw:
            result = await jarvis._execute_tool(call)

        self.assertIn("Generated and verified", result.response["result"])
        self.assertEqual(
            draw.call_args.kwargs["parameters"]["description"],
            "a detailed futuristic robot",
        )

    async def test_followup_does_not_launch_a_stale_drawing_tool_call(self):
        ui = SimpleNamespace(
            muted=False,
            set_state=lambda state: None,
            write_log=lambda text: None,
        )
        jarvis = JarvisLive(ui)
        jarvis._record_latest_user_request("Tell me when it's done.", source="typed")
        call = SimpleNamespace(
            name="computer_control",
            args={"action": "draw_object", "description": "a futuristic city"},
            id="followup-not-drawing",
        )

        with patch("main.computer_control") as draw:
            result = await jarvis._execute_tool(call)

        self.assertIn("no fresh finalized English drawing request", result.response["result"])
        draw.assert_not_called()

    async def test_incremental_drawing_sequence_is_accepted_in_one_session(self):
        requests = (
            "Draw a car.",
            "Add headlights.",
            "Add windows.",
            "Add a road underneath the car.",
            "Add trees beside the road.",
            "Change the car colour to red.",
        )
        ui = SimpleNamespace(
            muted=False,
            set_state=lambda state: None,
            write_log=lambda text: None,
        )
        jarvis = JarvisLive(ui)
        call = SimpleNamespace(
            name="computer_control",
            args={"action": "draw_object", "description": "stale tool subject"},
            id="incremental-draw",
        )

        with (
            patch("main.has_active_drawing_session", return_value=True),
            patch(
                "main.computer_control",
                return_value="Drew and verified modification in Paint.",
            ) as draw,
        ):
            results = []
            for request in requests:
                jarvis._record_latest_user_request(request)
                response = await jarvis._execute_tool(call)
                results.append(response.response["result"])

        self.assertEqual(len(draw.call_args_list), len(requests))
        self.assertTrue(all(result.startswith("Drew and verified") for result in results))
        self.assertEqual(
            [
                call_args.kwargs["parameters"]["description"]
                for call_args in draw.call_args_list
            ],
            list(requests),
        )

    async def test_modification_without_an_active_session_gets_specific_error(self):
        ui = SimpleNamespace(
            muted=False,
            set_state=lambda state: None,
            write_log=lambda text: None,
        )
        jarvis = JarvisLive(ui)
        jarvis._record_latest_user_request("Add headlights to the car.")
        call = SimpleNamespace(
            name="computer_control",
            args={"action": "draw_object", "description": "headlights"},
            id="no-session",
        )

        with (
            patch("main.has_active_drawing_session", return_value=False),
            patch("main.computer_control") as draw,
        ):
            result = await jarvis._execute_tool(call)

        self.assertIn("no active Paint drawing session", result.response["result"])
        draw.assert_not_called()

    async def test_drawing_tool_failure_always_returns_ui_to_listening(self):
        states = []
        ui = SimpleNamespace(
            muted=False,
            set_state=states.append,
            write_log=lambda text: None,
        )
        jarvis = JarvisLive(ui)
        jarvis._record_latest_user_request("Draw a house in Paint.")
        call = SimpleNamespace(
            name="computer_control",
            args={"action": "draw_object", "description": "a spacecraft"},
            id="draw-fails",
        )

        with patch("main.computer_control", side_effect=TimeoutError("planner timed out")):
            result = await jarvis._execute_tool(call)

        self.assertIn("planner timed out", result.response["result"])
        self.assertEqual(states[0], "THINKING")
        self.assertEqual(states[-1], "LISTENING")

    async def test_valid_english_text_overrides_wrong_language_metadata_and_stale_subject(self):
        drawing_call = SimpleNamespace(
            name="computer_control",
            args={"action": "draw_object", "description": "a spacecraft"},
            id="draw-call",
        )
        english_response = SimpleNamespace(
            data=None,
            server_content=SimpleNamespace(
                output_transcription=None,
                input_transcription=SimpleNamespace(
                    text="Draw a detailed futuristic robot.",
                    language_code="hi-IN",
                    finished=True,
                ),
                turn_complete=False,
            ),
            tool_call=None,
        )
        rejected_fragment_response = SimpleNamespace(
            data=None,
            server_content=SimpleNamespace(
                output_transcription=None,
                input_transcription=SimpleNamespace(
                    text="नमस्ते",
                    language_code="hi-IN",
                    finished=True,
                ),
                turn_complete=True,
            ),
            tool_call=SimpleNamespace(function_calls=[drawing_call]),
        )

        class FakeSession:
            def __init__(self):
                self.tool_responses = None
                self.tool_response_event = asyncio.Event()

            def receive(self):
                async def stream():
                    yield english_response
                    yield rejected_fragment_response
                    await asyncio.Future()
                return stream()

            async def send_tool_response(self, function_responses):
                self.tool_responses = function_responses
                self.tool_response_event.set()

        logged = []
        ui = SimpleNamespace(
            muted=False,
            set_state=lambda state: None,
            write_log=logged.append,
        )
        jarvis = JarvisLive(ui)
        jarvis.session = FakeSession()
        jarvis.audio_in_queue = asyncio.Queue()

        with (
            patch.object(jarvis, "set_speaking"),
            patch("main._update_memory_async"),
            patch(
                "main.computer_control",
                return_value="Drew and verified a futuristic robot in Paint.",
            ) as draw,
        ):
            task = asyncio.create_task(jarvis._receive_audio())
            await asyncio.wait_for(jarvis.session.tool_response_event.wait(), timeout=1)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task

        self.assertFalse(jarvis._unreliable_audio_input)
        draw.assert_called_once()
        parameters = draw.call_args.kwargs["parameters"]
        self.assertEqual(parameters["description"], "Draw a detailed futuristic robot.")
        self.assertTrue(
            any("You: Draw a detailed futuristic robot." in line for line in logged)
        )
        self.assertFalse(any("Command paused" in line for line in logged))

    async def test_stale_drawing_call_is_refused_when_latest_request_is_not_a_drawing(self):
        ui = SimpleNamespace(
            muted=False,
            set_state=lambda state: None,
            write_log=lambda text: None,
        )
        jarvis = JarvisLive(ui)
        jarvis._record_latest_user_request("I want you to open Paint.")
        call = SimpleNamespace(
            name="computer_control",
            args={"action": "draw_object", "description": "a spacecraft"},
            id="stale-draw",
        )

        with patch("main.computer_control") as draw:
            result = await jarvis._execute_tool(call)

        self.assertIn("no fresh finalized English drawing request", result.response["result"])
        draw.assert_not_called()

    async def test_consecutive_draw_calls_use_each_latest_request_once(self):
        ui = SimpleNamespace(
            muted=False,
            set_state=lambda state: None,
            write_log=lambda text: None,
        )
        jarvis = JarvisLive(ui)
        first_call = SimpleNamespace(
            name="computer_control",
            args={"action": "draw_object", "description": "a spacecraft"},
            id="first-draw",
        )
        second_call = SimpleNamespace(
            name="computer_control",
            args={"action": "draw_object", "description": "a spaceship"},
            id="second-draw",
        )
        jarvis._record_latest_user_request("Can you draw a car for me?")
        with patch("main.computer_control", return_value="Drew and verified a car.") as draw:
            first_result = await jarvis._execute_tool(first_call)
            jarvis._record_latest_user_request("Please draw a house.")
            second_result = await jarvis._execute_tool(second_call)

        self.assertIn("Drew and verified", first_result.response["result"])
        self.assertIn("Drew and verified", second_result.response["result"])
        self.assertEqual(
            [call.kwargs["parameters"]["description"] for call in draw.call_args_list],
            ["Can you draw a car for me?", "Please draw a house."],
        )

    async def test_unreliable_speech_blocks_tool_execution(self):
        ui = SimpleNamespace(
            muted=False,
            set_state=lambda state: None,
            write_log=lambda text: None,
        )
        jarvis = JarvisLive(ui)
        jarvis._unreliable_audio_input = True
        call = SimpleNamespace(
            name="open_app",
            args={"app_name": "Paint"},
            id="call-1",
        )

        result = await jarvis._execute_tool(call)

        self.assertIn("Do not execute", result.response["result"])

    async def test_non_english_input_and_output_transcripts_are_not_logged(self):
        tool_call = SimpleNamespace(
            name="open_app",
            args={"app_name": "Paint"},
            id="call-1",
        )
        response = SimpleNamespace(
            data=None,
            server_content=SimpleNamespace(
                output_transcription=SimpleNamespace(
                    text="नमस्ते", language_code="hi-IN", finished=True
                ),
                input_transcription=SimpleNamespace(
                    text="नमस्ते", language_code="hi-IN", finished=True
                ),
                turn_complete=True,
            ),
            tool_call=SimpleNamespace(function_calls=[tool_call]),
        )

        class FakeSession:
            def __init__(self):
                self.tool_responses = None

            def receive(self):
                async def stream():
                    yield response
                    await asyncio.Future()
                return stream()

            async def send_tool_response(self, function_responses):
                self.tool_responses = function_responses

        logged = []
        logged_event = asyncio.Event()
        def write_log(text):
            logged.append(text)
            if text.startswith("You:"):
                logged_event.set()

        ui = SimpleNamespace(
            muted=False,
            set_state=lambda state: None,
            write_log=write_log,
        )
        jarvis = JarvisLive(ui)
        jarvis.session = FakeSession()
        jarvis.audio_in_queue = asyncio.Queue()

        with patch.object(jarvis, "set_speaking"):
            task = asyncio.create_task(jarvis._receive_audio())
            await asyncio.wait_for(logged_event.wait(), timeout=1)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task

        self.assertTrue(logged)
        self.assertTrue(all("नमस्ते" not in entry for entry in logged))
        self.assertTrue(any("not recognized as English" in entry for entry in logged))
        self.assertIn(
            "Do not execute",
            jarvis.session.tool_responses[0].response["result"],
        )


if __name__ == "__main__":
    unittest.main()
