import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from actions import web_search


class WebSearchProviderTests(unittest.TestCase):
    def test_search_returns_provider_results_without_calling_openrouter(self):
        results = [{
            "title": "Chennai news",
            "snippet": "Latest local headlines.",
            "url": "https://news.example.test/chennai",
        }]
        fake_openrouter = SimpleNamespace(
            client=SimpleNamespace(chat=Mock(side_effect=AssertionError("must not call AI")))
        )
        with (
            patch.object(web_search, "_ddg_search", return_value=results) as search,
            patch.dict(sys.modules, {"or_client": fake_openrouter}),
        ):
            output = web_search.web_search({"query": "Chennai latest news"})

        search.assert_called_once_with("Chennai latest news")
        fake_openrouter.client.chat.assert_not_called()
        self.assertIn("Chennai news", output)
        self.assertIn("https://news.example.test/chennai", output)

    def test_search_provider_errors_are_reported_without_ai_fallback(self):
        with patch.object(web_search, "_ddg_search", side_effect=RuntimeError("offline")):
            output = web_search.web_search({"query": "latest news"})

        self.assertIn("search provider was unavailable", output)
        self.assertIn("offline", output)

    def test_compare_fetches_sources_per_item_without_ai_search(self):
        with patch.object(
            web_search,
            "_ddg_search",
            side_effect=[
                [{"title": "Product A", "snippet": "A specs", "url": "https://a.test"}],
                [{"title": "Product B", "snippet": "B specs", "url": "https://b.test"}],
            ],
        ) as search:
            output = web_search.web_search({
                "query": "compare products",
                "mode": "compare",
                "items": ["Product A", "Product B"],
                "aspect": "specs",
            })

        self.assertEqual(search.call_count, 2)
        self.assertIn("https://a.test", output)
        self.assertIn("https://b.test", output)


if __name__ == "__main__":
    unittest.main()
