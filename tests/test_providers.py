import json
import unittest
from threading import Event

import httpx

from core import ai_analyzer
from core.exceptions import PipelineCancelledError
from core.options import ProcessingOptions
from core.providers import (
    APIHTTPError,
    DeepSeekProvider,
    GeminiProvider,
    GroqProvider,
    OllamaProvider,
    OpenAIProvider,
    OpenRouterProvider,
    check_api_key,
    extract_json,
    get_provider,
    resolve_targets,
)
from core.transcriber import Segment


class TestProvidersAndAnalyzer(unittest.TestCase):
    def test_factory_returns_expected_provider_classes(self):
        self.assertIsInstance(get_provider("google"), GeminiProvider)
        self.assertIsInstance(get_provider("gemini"), GeminiProvider)
        self.assertIsInstance(get_provider("openrouter"), OpenRouterProvider)
        self.assertIsInstance(get_provider("groq"), GroqProvider)
        self.assertIsInstance(get_provider("openai"), OpenAIProvider)
        self.assertIsInstance(get_provider("ollama"), OllamaProvider)

    def test_resolve_targets_identifies_multiple_providers(self):
        mock_client = httpx.Client(
            transport=httpx.MockTransport(
                lambda req: httpx.Response(200, json={"data": []})
            )
        )
        targets = resolve_targets(
            [
                "sk-or-v1-abc12345",
                "gsk_groqkey98765",
                "AIzaSyGoogleKey123",
                "openai:sk-proj-test",
                "ollama:local",
            ],
            models_override=[],
            base_url_override="",
            client=mock_client,
        )
        providers = [t.provider for t in targets]
        self.assertEqual(
            providers, ["openrouter", "groq", "google", "openai", "ollama"]
        )

    def test_extract_json_handles_think_tags_and_fences(self):
        raw = (
            "<think>Analisando os segmentos...</think>\n"
            "```json\n"
            '{"clips": [{"start": "00:00:00", "end": "00:00:35", "viral_score": 9}]}\n'
            "```"
        )
        parsed = extract_json(raw)
        self.assertEqual(len(parsed["clips"]), 1)
        self.assertEqual(parsed["clips"][0]["viral_score"], 9)

    def test_provider_schema_fallback_on_400(self):
        calls = []

        def handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content.decode("utf-8"))
            calls.append(body.get("response_format"))
            if len(calls) == 1:
                return httpx.Response(
                    400,
                    json={
                        "error": {
                            "message": "response_format json_schema is not supported"
                        }
                    },
                )
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "clips": [
                                            {
                                                "start": "00:00:05",
                                                "end": "00:00:40",
                                                "viral_score": 10,
                                                "title": "Corte Top",
                                            }
                                        ]
                                    }
                                )
                            }
                        }
                    ]
                },
            )

        client = httpx.Client(transport=httpx.MockTransport(handler))
        provider = get_provider("groq")
        result = provider.analyze_transcript(
            "gsk_test",
            "llama-3.3-70b-versatile",
            "Regras",
            "[00:00:00 - 00:00:45] Texto",
            schema=ai_analyzer.SCHEMA,
            fallback_instruction=ai_analyzer.SCHEMA_FALLBACK_INSTRUCTION,
            client=client,
        )
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0]["type"], "json_schema")
        self.assertEqual(calls[1]["type"], "json_object")
        self.assertEqual(result["clips"][0]["title"], "Corte Top")

    def test_analyze_respects_cancel_event(self):
        cancel_event = Event()
        cancel_event.set()
        segments = [Segment(start=0.0, end=40.0, text="Teste")]
        with self.assertRaises(PipelineCancelledError):
            ai_analyzer.analyze(
                segments,
                api_keys=["gsk_test123"],
                cancel_event=cancel_event,
            )

    def test_options_from_env_or_config_normalization(self):
        opts = ProcessingOptions.from_env_or_config(
            min_clip_duration=50,
            max_clip_duration=30,
            whisper_model="  ",
        )
        self.assertEqual(opts.min_clip_duration, 50)
        self.assertEqual(opts.max_clip_duration, 50)
        self.assertTrue(len(opts.whisper_model) > 0)

    def test_filter_by_score_sanitizes_timestamps_and_hook(self):
        clips = [
            {
                "start": "00:01:00",
                "end": "00:00:50",
                "hook": "00:00:55",
                "viral_score": 10,
            },
            {
                "start": "00:00:30",
                "end": "00:00:30",
                "hook": "00:00:30",
                "viral_score": 9,
            },
            {
                "start": "invalido",
                "end": "00:00:45",
                "viral_score": 9,
            },
            {
                "start": "00:00:05.250",
                "end": "00:00:40.750",
                "hook": "00:02:00",
                "viral_score": 8,
            },
            {
                "start": "00:01:00",
                "end": "00:01:45",
                "hook": "lixo",
                "viral_score": 9,
            },
        ]
        kept = ai_analyzer._filter_by_score(clips, min_score=8, max_clips=10)
        self.assertEqual(len(kept), 2)
        self.assertEqual(kept[0]["viral_score"], 9)
        self.assertEqual(kept[0]["hook"], "00:01:00")
        self.assertEqual(kept[1]["start"], "00:00:05.250")
        self.assertEqual(kept[1]["end"], "00:00:40.750")
        self.assertEqual(kept[1]["hook"], "00:00:05.250")


def _ok_response():
    return httpx.Response(
        200,
        json={"choices": [{"message": {"content": json.dumps({"clips": []})}}]},
    )


class TestReasoningEffortPayload(unittest.TestCase):
    def _post(self, provider_id, effort, handler=None, info=None, mode="json_object"):
        bodies = []

        def default_handler(request: httpx.Request) -> httpx.Response:
            bodies.append(json.loads(request.content.decode("utf-8")))
            return _ok_response()

        def recording(request: httpx.Request) -> httpx.Response:
            bodies.append(json.loads(request.content.decode("utf-8")))
            return handler(request, len(bodies))

        client = httpx.Client(
            transport=httpx.MockTransport(recording if handler else default_handler)
        )
        result = get_provider(provider_id).post_completion(
            "key",
            "modelo-x",
            "Regras",
            "[00:00:00 - 00:00:45] Texto",
            mode=mode,
            client=client,
            reasoning_effort=effort,
            info=info,
        )
        return bodies, result

    def test_openrouter_uses_reasoning_object(self):
        bodies, _ = self._post("openrouter", "high")
        self.assertEqual(bodies[0]["reasoning"], {"effort": "high"})
        self.assertNotIn("reasoning_effort", bodies[0])
        bodies, _ = self._post("openrouter", "off")
        self.assertEqual(bodies[0]["reasoning"], {"enabled": False})

    def test_gemini_uses_reasoning_effort_and_off_is_none(self):
        bodies, _ = self._post("google", "medium")
        self.assertEqual(bodies[0]["reasoning_effort"], "medium")
        bodies, _ = self._post("google", "off")
        self.assertEqual(bodies[0]["reasoning_effort"], "none")

    def test_other_compatible_providers_use_reasoning_effort(self):
        for provider_id in ("groq", "openai", "cerebras", "mistral", "ollama"):
            bodies, _ = self._post(provider_id, "low")
            self.assertEqual(bodies[0]["reasoning_effort"], "low", provider_id)
            self.assertNotIn("reasoning", bodies[0], provider_id)

    def test_nothing_is_sent_when_effort_is_empty(self):
        for provider_id in ("openrouter", "google", "groq", "openai"):
            info = {}
            bodies, _ = self._post(provider_id, "", info=info)
            self.assertNotIn("reasoning", bodies[0], provider_id)
            self.assertNotIn("reasoning_effort", bodies[0], provider_id)
            self.assertEqual(info["reasoning_applied"], "")

    def test_applied_effort_is_reported_on_success(self):
        info = {}
        self._post("groq", "high", info=info)
        self.assertEqual(info["reasoning_applied"], "high")

    def test_retries_once_without_field_on_400_that_mentions_it(self):
        def handler(request, n):
            if n == 1:
                return httpx.Response(
                    400, json={"error": {"message": "Unknown parameter: reasoning_effort"}}
                )
            return _ok_response()

        info = {}
        bodies, result = self._post("groq", "low", handler=handler, info=info)
        self.assertEqual(len(bodies), 2)
        self.assertIn("reasoning_effort", bodies[0])
        self.assertNotIn("reasoning_effort", bodies[1])
        self.assertEqual(info["reasoning_applied"], "ignorado")
        self.assertEqual(result, {"clips": []})

    def test_unrelated_400_is_not_retried_without_field(self):
        def handler(request, n):
            return httpx.Response(400, json={"error": {"message": "prompt muito longo"}})

        calls = []
        client = httpx.Client(
            transport=httpx.MockTransport(
                lambda req: (calls.append(1), handler(req, len(calls)))[1]
            )
        )
        with self.assertRaises(APIHTTPError):
            get_provider("groq").post_completion(
                "k", "m", "r", "t", mode="json_object", client=client,
                reasoning_effort="low",
            )
        self.assertEqual(len(calls), 1)

    def test_analyze_transcript_passes_effort_through_schema_fallback(self):
        seen = []

        def handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content.decode("utf-8"))
            seen.append(body)
            if len(seen) == 1:
                return httpx.Response(
                    400, json={"error": {"message": "response_format json_schema not supported"}}
                )
            return _ok_response()

        client = httpx.Client(transport=httpx.MockTransport(handler))
        info = {}
        get_provider("groq").analyze_transcript(
            "k", "m", "r", "t",
            schema=ai_analyzer.SCHEMA,
            fallback_instruction=ai_analyzer.SCHEMA_FALLBACK_INSTRUCTION,
            client=client, reasoning_effort="medium", info=info,
        )
        self.assertEqual([b["reasoning_effort"] for b in seen], ["medium", "medium"])
        self.assertEqual(info["reasoning_applied"], "medium")




class TestCheckApiKey(unittest.TestCase):
    def _client(self, handler):
        return httpx.Client(transport=httpx.MockTransport(handler))

    def test_valid_key_lists_models(self):
        seen = {}

        def handler(req):
            seen["url"] = str(req.url)
            seen["auth"] = req.headers.get("Authorization")
            return httpx.Response(200, json={"data": [{"id": "llama-3.3-70b"}, {"id": "qwen"}]})

        name, models = check_api_key("gsk_groqkey98765", client=self._client(handler))
        self.assertEqual(name, "Groq")
        self.assertEqual(models, ("llama-3.3-70b", "qwen"))
        self.assertTrue(seen["url"].endswith("/models"))
        self.assertEqual(seen["auth"], "Bearer gsk_groqkey98765")

    def test_rejected_key_raises_with_status(self):
        client = self._client(lambda req: httpx.Response(401, json={"error": "invalid"}))
        with self.assertRaisesRegex(ValueError, "recusou a chave.*401"):
            check_api_key("gsk_badkey", client=client)

    def test_network_error_raises(self):
        def handler(req):
            raise httpx.ConnectError("offline", request=req)

        with self.assertRaisesRegex(ValueError, "sem resposta"):
            check_api_key("gsk_groqkey98765", client=self._client(handler))

    def test_openrouter_checks_authenticated_endpoint(self):
        urls = []

        def handler(req):
            urls.append(str(req.url))
            return httpx.Response(200, json={"data": {"label": "x"}})

        name, models = check_api_key("sk-or-v1-abc12345", client=self._client(handler))
        self.assertTrue(urls[0].endswith("/key"))
        self.assertTrue(models)

    def test_empty_key_raises(self):
        with self.assertRaises(ValueError):
            check_api_key("   ")


class TestDeepSeek(unittest.TestCase):
    KEY = "sk-" + "0123456789abcdef" * 2

    def test_key_detection(self):
        from core.config import detect_provider

        self.assertEqual(detect_provider(self.KEY), ("deepseek", self.KEY))
        self.assertEqual(detect_provider("deepseek:abc"), ("deepseek", "abc"))
        # chaves de outros provedores com sk- continuam onde estavam
        self.assertEqual(detect_provider("sk-or-v1-abc")[0], "openrouter")

    def test_factory_and_target(self):
        self.assertIsInstance(get_provider("deepseek"), DeepSeekProvider)
        client = httpx.Client(
            transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"data": []}))
        )
        (target,) = resolve_targets(
            [self.KEY], models_override=[], base_url_override="", client=client
        )
        self.assertEqual(target.provider, "deepseek")
        self.assertEqual(target.base_url, "https://api.deepseek.com")
        self.assertIn("deepseek-flash", target.models)

    def test_analysis_starts_with_json_object(self):
        payloads = []

        def handler(req):
            payloads.append(json.loads(req.content))
            content = json.dumps({"clips": []})
            return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

        client = httpx.Client(transport=httpx.MockTransport(handler))
        result = DeepSeekProvider().analyze_transcript(
            self.KEY,
            "deepseek-flash",
            "system",
            "transcript",
            base_url="https://api.deepseek.com",
            schema={"type": "object"},
            fallback_instruction="Responda em JSON.",
            client=client,
        )
        self.assertEqual(result, {"clips": []})
        self.assertEqual(len(payloads), 1)
        self.assertEqual(payloads[0]["response_format"], {"type": "json_object"})
        # json_object exige a palavra "json" no prompt
        self.assertIn("json", payloads[0]["messages"][0]["content"].lower())


if __name__ == "__main__":
    unittest.main()
