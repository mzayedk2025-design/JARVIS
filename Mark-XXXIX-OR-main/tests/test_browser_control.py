import unittest
from io import BytesIO
from pathlib import Path
import tempfile
from types import SimpleNamespace
import sys
from unittest.mock import AsyncMock, Mock, call, patch

from actions import browser_control
from playwright.async_api import async_playwright
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject


class WebsiteResolutionTests(unittest.TestCase):
    def test_known_sites_resolve_to_application_urls(self):
        self.assertEqual(
            browser_control._resolve_website_url("Gmail"),
            "https://mail.google.com/",
        )
        self.assertEqual(
            browser_control._resolve_website_url("Google"),
            "https://www.google.com/",
        )
        self.assertEqual(
            browser_control._resolve_website_url("YouTube"),
            "https://www.youtube.com/",
        )

    def test_gmail_marketing_and_sign_in_urls_resolve_to_inbox(self):
        self.assertEqual(
            browser_control._resolve_website_url(
                "https://workspace.google.com/intl/en-US/gmail/"
            ),
            "https://mail.google.com/",
        )
        self.assertEqual(
            browser_control._resolve_website_url("https://accounts.google.com/"),
            "https://mail.google.com/",
        )

    def test_gmail_sign_in_redirect_is_not_reported_as_loaded(self):
        result = browser_control._format_navigation_result(
            "https://mail.google.com/",
            "https://accounts.google.com/signin",
            "Sign in - Google Accounts",
        )
        self.assertIn("requires sign-in", result)
        self.assertIn("accounts.google.com", result)
        self.assertNotIn("Website loaded", result)

    def test_returning_to_gmail_sign_in_tab_reports_sign_in_required(self):
        result = browser_control._format_tab_switch_result(
            "gmail",
            "https://accounts.google.com/signin",
            "Sign in - Google Accounts - Google Chrome",
        )
        self.assertIn("requires sign-in", result)

    def test_unexpected_navigation_destination_is_not_reported_as_loaded(self):
        result = browser_control._format_navigation_result(
            "https://mail.google.com/",
            "https://example.com/",
            "Example",
        )
        self.assertIn("did not reach", result)
        self.assertNotIn("Website loaded", result)

    def test_search_query_is_url_encoded(self):
        self.assertEqual(
            browser_control._search_url("Python tutorials & tips"),
            "https://www.google.com/search?q=Python+tutorials+%26+tips",
        )


class BrowserNavigationTests(unittest.IsolatedAsyncioTestCase):
    def tearDown(self):
        browser_control._ACTIVE_BROWSER = None

    async def test_playwright_navigation_reports_observed_url_and_title(self):
        controller = object.__new__(browser_control._BrowserThread)
        page = AsyncMock()
        page.url = "https://mail.google.com/mail/u/0/"
        page.title.return_value = "Gmail"
        controller._get_page = AsyncMock(return_value=page)

        result = await controller._go_to("Gmail")

        page.goto.assert_awaited_once_with(
            "https://mail.google.com/",
            wait_until="domcontentloaded",
            timeout=15000,
        )
        self.assertIn("Website loaded", result)
        self.assertIn("Gmail", result)

    async def test_browser_search_returns_extracted_results_not_just_navigation(self):
        controller = object.__new__(browser_control._BrowserThread)
        controller._go_to = AsyncMock(return_value="Website loaded: Google Search")
        controller._read_page = AsyncMock(
            return_value="Search results: Times of India — Chennai news"
        )

        result = await controller._search("Chennai latest news")

        controller._go_to.assert_awaited_once_with(
            "https://www.google.com/search?q=Chennai+latest+news",
            new_tab=False,
        )
        self.assertIn("Search results: Times of India", result)

    def test_explicit_chrome_navigation_uses_real_window_path(self):
        with (
            patch.object(browser_control.platform, "system", return_value="Windows"),
            patch.object(browser_control, "_ensure_started") as ensure_started,
            patch.object(
                browser_control,
                "_chrome_navigate",
                return_value="Website loaded: https://mail.google.com/",
            ) as navigate,
        ):
            result = browser_control.browser_control({
                "action": "go_to",
                "site": "Gmail",
                "browser": "Chrome",
                "new_tab": True,
            })

        navigate.assert_called_once_with("https://mail.google.com/", True)
        ensure_started.assert_not_called()
        self.assertIn("Website loaded", result)

    def test_explicit_chrome_search_uses_encoded_search_url(self):
        with (
            patch.object(browser_control.platform, "system", return_value="Windows"),
            patch.object(browser_control, "_ensure_started"),
            patch.object(browser_control, "_chrome_navigate", return_value="loaded") as navigate,
        ):
            result = browser_control.browser_control({
                "action": "search",
                "query": "Python tutorials",
                "browser": "Chrome",
                "new_tab": True,
            })

        navigate.assert_called_once_with(
            "https://www.google.com/search?q=Python+tutorials",
            True,
        )
        self.assertEqual(result, "loaded")

    def test_follow_up_without_browser_name_reuses_chrome(self):
        browser_control._ACTIVE_BROWSER = "chrome"
        with (
            patch.object(browser_control.platform, "system", return_value="Windows"),
            patch.object(browser_control, "_ensure_started") as ensure_started,
            patch.object(browser_control, "_chrome_navigate", return_value="loaded") as navigate,
        ):
            result = browser_control.browser_control({
                "action": "go_to",
                "site": "YouTube",
                "new_tab": True,
            })

        navigate.assert_called_once_with("https://www.youtube.com/", True)
        ensure_started.assert_not_called()
        self.assertEqual(result, "loaded")

    def test_requested_chrome_tab_sequence_reuses_browser_context(self):
        requests = [
            {"action": "go_to", "site": "Gmail", "browser": "Chrome"},
            {"action": "go_to", "site": "Gmail", "new_tab": True},
            {"action": "go_to", "site": "YouTube", "new_tab": True},
            {"action": "switch_tab", "site": "Gmail"},
            {"action": "go_to", "site": "Google"},
        ]
        with (
            patch.object(browser_control.platform, "system", return_value="Windows"),
            patch.object(browser_control, "_ensure_started"),
            patch.object(browser_control, "_chrome_navigate", return_value="loaded") as navigate,
            patch.object(browser_control, "_chrome_switch_to_site", return_value="returned") as switch,
        ):
            results = [browser_control.browser_control(request) for request in requests]

        self.assertEqual(results, ["loaded", "loaded", "loaded", "returned", "loaded"])
        self.assertEqual(
            navigate.call_args_list,
            [
                call("https://mail.google.com/", False),
                call("https://mail.google.com/", True),
                call("https://www.youtube.com/", True),
                call("https://www.google.com/", False),
            ],
        )
        switch.assert_called_once_with("Gmail")


class BrowserPageInteractionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.playwright = await async_playwright().start()
        self.browser = await self.playwright.chromium.launch(headless=True)
        self.context = await self.browser.new_context()
        self.page = await self.context.new_page()
        self.controller = browser_control._BrowserThread()
        self.controller._playwright = self.playwright
        self.controller._browser = self.browser
        self.controller._context = self.context
        self.controller._page = self.page
        await self.page.set_content(
            """
            <main>
              <h1>Chennai latest news</h1>
              <a href="#article" aria-label="Times of India Chennai news">
                Times of India: Chennai updates
              </a>
              <a href="about:blank#new-tab" target="_blank">Open article in a new tab</a>
              <a href="#second">Second news result about local weather</a>
              <article id="article">
                <h2>City transport update</h2>
                <p>The city announced a new public transport schedule.</p>
                <p>Ticket price: $29 per person.</p>
              </article>
              <form id="form" onsubmit="window.submitted = true; return false">
                <label for="email">Email address</label>
                <input id="email" name="email">
                <input type="search" aria-label="Site search">
                <label for="country">Country</label>
                <select id="country">
                  <option value="us">United States</option>
                  <option value="ca">Canada</option>
                </select>
                <label><input id="updates" type="checkbox"> Updates</label>
                <button type="submit">Send</button>
              </form>
              <div style="height: 2000px"></div>
              <h2>Latest section</h2>
            </main>
            """
        )

    async def asyncTearDown(self):
        await self.browser.close()
        await self.playwright.stop()

    async def test_inspection_and_read_extract_current_article_content(self):
        snapshot = await self.controller._inspect()
        self.assertIn("Chennai latest news", snapshot)
        self.assertIn("Times of India: Chennai updates", snapshot)

        content = await self.controller._read_page()
        self.assertIn("City transport update", content)
        self.assertIn("public transport schedule", content)
        price = await self.controller._read_page("price")
        self.assertIn("Ticket price: $29", price)

    async def test_click_selects_existing_result_without_navigating_to_search(self):
        with patch.object(
            self.controller,
            "_visual_find",
            new=AsyncMock(side_effect=AssertionError("AI vision must not be used")),
        ) as visual_find:
            result = await self.controller._click(
                description="Times of India",
                role="link",
            )
        visual_find.assert_not_awaited()
        self.assertIn("Clicked", result)
        self.assertTrue(self.page.url.endswith("#article"))
        self.assertNotIn("/search", self.page.url)

    async def test_shared_click_engine_handles_news_video_shopping_and_menu_elements(self):
        async def route_request(route):
            await route.fulfill(
                status=200,
                content_type="text/html",
                body="<title>Mock page</title><main></main>",
            )

        await self.page.route("**/*", route_request)

        await self.page.goto("https://news.example.test/")
        await self.page.set_content("""
            <main>
              <a href="#article"><h2>Latest UAE transport news</h2></a>
              <article id="article">Regional transport update.</article>
            </main>
        """)
        news_result = await self.controller._click(
            description="Latest UAE transport news"
        )
        self.assertIn("Clicked", news_result)
        self.assertEqual(self.page.url, "https://news.example.test/#article")

        await self.page.goto("https://www.youtube.com/")
        await self.page.set_content("""
            <button type="button" aria-label="Play video" onclick="window.videoPlayed = true">
              Play
            </button>
            <button aria-label="Open account menu">Account</button>
            <div role="menuitem" onclick="window.menuChoice = 'settings'">
              Settings
            </div>
        """)
        video_result = await self.controller._click(description="Play video")
        self.assertIn("Clicked", video_result)
        self.assertTrue(await self.page.evaluate("window.videoPlayed"))
        menu_result = await self.controller._click(description="Settings")
        self.assertIn("Clicked", menu_result)
        self.assertEqual(
            await self.page.evaluate("window.menuChoice"),
            "settings",
        )

        await self.page.goto("https://shop.example.test/")
        await self.page.set_content("""
            <a href="#product">
              <img alt="Pixel 9 Pro smartphone" style="display:block;width:120px;height:60px">
            </a>
            <section id="product" style="margin-top:20px">Product details and price.</section>
        """)
        product_result = await self.controller._click(
            description="Pixel 9 Pro smartphone"
        )
        self.assertIn("Clicked", product_result)
        self.assertEqual(self.page.url, "https://shop.example.test/#product")

    async def test_search_click_read_tabs_work_when_openrouter_is_rate_limited(self):
        from or_client import client

        async def route_page(route):
            url = route.request.url
            if "google.com/search" in url:
                body = """
                  <main>
                    <h1>Chennai latest news</h1>
                    <a href="https://timesofindia.indiatimes.com/chennai/story">
                      Times of India: Chennai latest headlines
                    </a>
                    <div style="height: 2000px"></div>
                  </main>
                """
            elif "timesofindia.indiatimes.com" in url:
                body = """
                  <main><article>
                    <h1>Chennai transport update</h1>
                    <p>The city announced a new public transport schedule.</p>
                  </article></main>
                """
            elif "youtube.com" in url:
                body = "<title>YouTube</title><main>YouTube home</main>"
            else:
                body = "<title>Google</title><main>Google home</main>"
            await route.fulfill(status=200, content_type="text/html", body=body)

        await self.page.route("**/*", route_page)
        with patch.object(
            client,
            "vision",
            side_effect=RuntimeError("HTTP 429 daily quota exhausted"),
        ) as vision:
            search = await self.controller._search("Chennai latest news")
            self.assertIn("Times of India", search)
            self.assertIn("Chennai latest news", search)

            scroll = await self.controller._scroll(direction="down", amount=400)
            self.assertIn("Scrolled down", scroll)
            found = await self.controller._find(
                "Times of India",
                role="link",
            )
            self.assertIn("Found", found)
            clicked = await self.controller._click(
                description="Times of India",
                role="link",
            )
            self.assertIn("timesofindia.indiatimes.com", clicked)
            article = await self.controller._read_page()
            self.assertIn("public transport schedule", article)

            youtube = await self.controller._go_to(
                "YouTube",
                new_tab=True,
            )
            self.assertIn("Website loaded", youtube)
            self.assertEqual(len(self.context.pages), 2)

        vision.assert_not_called()

    async def test_repeated_visual_fallback_uses_cache(self):
        from or_client import client

        with patch.object(client, "vision", return_value="25,40") as vision:
            first = await self.controller._visual_find(self.page, "ambiguous badge")
            second = await self.controller._visual_find(self.page, "ambiguous badge")

        self.assertEqual(first, (25, 40))
        self.assertEqual(second, first)
        vision.assert_called_once()

    async def test_open_existing_link_in_new_tab_preserves_previous_tab(self):
        result = await self.controller._click(
            description="Open article",
            role="link",
            new_tab=True,
        )
        self.assertIn("new tab", result.casefold())
        self.assertEqual(len(self.context.pages), 2)
        self.assertIs(self.controller._previous_page, self.page)
        self.assertTrue(self.controller._page.url.endswith("#new-tab"))

    async def test_form_fill_does_not_submit(self):
        result = await self.controller._fill_form({"Email address": "user@example.test"})
        self.assertIn("Filled", result)
        self.assertEqual(
            await self.page.locator("#email").input_value(),
            "user@example.test",
        )
        self.assertIsNone(await self.page.evaluate("window.submitted"))

    async def test_submit_controls_and_enter_are_blocked_without_confirmation(self):
        result = await self.controller._click(
            description="Send",
            role="button",
        )
        self.assertIn("explicit confirmation", result)
        await self.page.get_by_label("Email address").fill("user@example.test")
        key_result = await self.controller._press("Enter")
        self.assertIn("not sent", key_result)
        self.assertIsNone(await self.page.evaluate("window.submitted"))

    async def test_enter_is_allowed_for_an_explicit_search_field(self):
        await self.page.get_by_role("searchbox", name="Site search").fill("news")
        result = await self.controller._press("Enter", role="searchbox")
        self.assertIn("Pressed: Enter", result)

    async def test_find_scrolls_to_an_existing_section(self):
        result = await self.controller._scroll(
            direction="down",
            description="Latest section",
            max_steps=2,
        )
        self.assertIn("Found and scrolled", result)
        self.assertGreater(await self.page.evaluate("window.scrollY"), 0)

    async def test_scroll_to_missing_content_is_bounded(self):
        result = await self.controller._scroll(
            direction="down",
            description="missing section",
            max_steps=2,
        )
        self.assertIn("2 bounded scrolls", result)
        self.assertLessEqual(await self.page.evaluate("window.scrollY"), 1300)

    async def test_select_checkbox_and_switch_tabs(self):
        selected = await self.controller._select_option("Country", "ca")
        checked = await self.controller._set_checked("Updates", True)
        self.assertIn("Selected", selected)
        self.assertIn("checked", checked)
        self.assertEqual(await self.page.locator("#country").input_value(), "ca")
        self.assertTrue(await self.page.locator("#updates").is_checked())

        second_page = await self.context.new_page()
        await second_page.set_content("<title>Second tab</title>")
        self.controller._previous_page = self.page
        self.controller._page = second_page
        switched = await self.controller._switch_tab(index=1)
        self.assertIn("Switched to tab", switched)
        self.assertIs(self.controller._page, self.page)
        self.assertIs(self.controller._previous_page, second_page)

    async def test_pdf_read_extracts_actual_document_text(self):
        writer = PdfWriter()
        pdf_page = writer.add_blank_page(width=200, height=100)
        font = writer._add_object(DictionaryObject({
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }))
        pdf_page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): font}),
        })
        stream = DecodedStreamObject()
        stream.set_data(b"BT /F1 12 Tf 10 70 Td (Hello PDF content) Tj ET")
        pdf_page[NameObject("/Contents")] = writer._add_object(stream)
        content = BytesIO()
        writer.write(content)

        response = AsyncMock()
        response.ok = True
        response.body.return_value = content.getvalue()
        response.status = 200
        page = SimpleNamespace(
            url="https://example.test/article.pdf",
            request=SimpleNamespace(get=AsyncMock(return_value=response)),
            title=AsyncMock(return_value="Test PDF"),
        )

        result = await self.controller._read_pdf_or_explain(page)

        self.assertIn("Hello PDF content", result)

    async def test_download_saves_requested_file_without_overwriting(self):
        async def serve_download(route):
            await route.fulfill(
                status=200,
                headers={
                    "content-type": "text/plain",
                    "content-disposition": 'attachment; filename="report.txt"',
                },
                body="downloaded report",
            )

        await self.page.route("https://example.test/report", serve_download)
        await self.page.set_content(
            '<a href="https://example.test/report">Download report</a>'
        )
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "report.txt"
            result = await self.controller._download("Download report", str(target))
            self.assertIn("Downloaded", result)
            self.assertEqual(target.read_text(encoding="utf-8"), "downloaded report")

    async def _load_google_results(self, duplicate=False):
        duplicate_result = """
          <div class="MjjYud"><div class="g">
            <a href="https://news-khaleej.example/uae"><h3>Khaleej Times</h3></a>
            <div>Khaleej Times coverage from the UAE.</div>
          </div></div>
        """ if duplicate else ""
        html = f"""
        <main id="search"><div id="rso">
          <div class="MjjYud"><span>Sponsored</span><div class="g">
            <a href="https://ad.example/"><h3>Khaleej Times promotion</h3></a>
            <div>Sponsored advertisement</div>
          </div></div>
          <div class="MjjYud"><div class="g">
            <a href="https://www.khaleejtimes.com/uae"><h3>Khaleej Times - UAE News</h3></a>
            <div>Latest UAE news and regional headlines.</div>
          </div></div>
          <div class="MjjYud"><div class="g">
            <a href="https://gulfnews.com/uae"><h3>Gulf News - UAE</h3></a>
            <div>Latest news from Gulf News.</div>
          </div></div>
          {duplicate_result}
          <div class="MjjYud"><div class="g">
            <a href="https://example.org/third"><h3>Third news outlet</h3></a>
            <div>More regional headlines.</div>
          </div></div>
        </div></main>
        <a href="https://unrelated.example/">Unrelated external link</a>
        """

        async def route_request(route):
            url = route.request.url
            if "google.com/search" in url:
                await route.fulfill(
                    status=200, content_type="text/html",
                    body=f"<title>UAE news - Google Search</title>{html}",
                )
            else:
                hostname = url.split("/")[2] if "://" in url else "example.test"
                await route.fulfill(
                    status=200, content_type="text/html",
                    body=f"<title>{hostname} article</title><article>Loaded {hostname}</article>",
                )

        await self.page.route("**/*", route_request)
        await self.page.goto("https://www.google.com/search?q=UAE+news")

    async def test_named_search_result_click_uses_actual_result_anchor(self):
        await self._load_google_results()
        results = await self.controller._search_result_links(self.page)
        self.assertEqual(
            [result["title"] for result in results],
            ["Khaleej Times - UAE News", "Gulf News - UAE", "Third news outlet"],
        )

        result = await self.controller._click(
            description="Open Khaleej Times in this search result"
        )

        self.assertIn("Clicked 'Khaleej Times - UAE News'", result)
        self.assertEqual(self.page.url, "https://www.khaleejtimes.com/uae")
        self.assertIn("khaleejtimes.com article", await self.page.title())

    async def test_numbered_result_ignores_ads_and_unrelated_external_links(self):
        await self._load_google_results()
        await self.page.evaluate("window.scrollTo(0, document.body.scrollHeight)")

        result = await self.controller._click(result_index=2)

        self.assertIn("Clicked 'Gulf News - UAE'", result)
        self.assertEqual(self.page.url, "https://gulfnews.com/uae")

    async def test_search_result_can_open_in_new_tab(self):
        await self._load_google_results()
        original_page = self.page

        result = await self.controller._click(result_index=2, new_tab=True)

        self.assertIn("Opened existing link 'Gulf News - UAE' in a new tab", result)
        self.assertEqual(original_page.url, "https://www.google.com/search?q=UAE+news")
        self.assertEqual(self.controller._page.url, "https://gulfnews.com/uae")

    async def test_result_after_scroll_is_opened_by_actual_anchor(self):
        await self._load_google_results()
        await self.page.evaluate("window.scrollTo(0, document.body.scrollHeight)")

        result = await self.controller._click(result_index=3)

        self.assertIn("Clicked 'Third news outlet'", result)
        self.assertEqual(self.page.url, "https://example.org/third")

    async def test_uae_search_result_followup_sequence_uses_existing_page_context(self):
        await self._load_google_results()

        khaleej = await self.controller._click(description="Open Khaleej Times")
        self.assertIn("khaleejtimes.com", khaleej)
        self.assertEqual(self.page.url, "https://www.khaleejtimes.com/uae")

        back_to_search = await self.controller._back()
        self.assertIn("google.com/search?q=UAE+news", back_to_search)
        gulf = await self.controller._click(description="Open Gulf News")
        self.assertIn("gulfnews.com/uae", gulf)

        back_to_search = await self.controller._back()
        self.assertIn("google.com/search?q=UAE+news", back_to_search)
        second_result = await self.controller._click(result_index=2, new_tab=True)
        self.assertIn("Gulf News - UAE", second_result)
        self.assertEqual(self.page.url, "https://www.google.com/search?q=UAE+news")
        self.assertEqual(self.controller._page.url, "https://gulfnews.com/uae")

        await self.controller._switch_tab(index=1)
        await self.page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        third_result = await self.controller._click(result_index=3)
        self.assertIn("Third news outlet", third_result)
        self.assertEqual(self.page.url, "https://example.org/third")

    async def test_ambiguous_search_result_is_reported_without_clicking(self):
        await self._load_google_results(duplicate=True)
        old_url = self.page.url

        result = await self.controller._click(description="Open Khaleej Times")

        self.assertIn("Multiple search results matched", result)
        self.assertIn("Nothing was clicked", result)
        self.assertEqual(self.page.url, old_url)


class NativeChromeNoAIActionTests(unittest.TestCase):
    def test_browser_click_routes_through_shared_page_element_engine(self):
        with (
            patch.object(browser_control, "_ensure_started"),
            patch.object(
                browser_control,
                "find_and_click_page_element",
                return_value="verified click",
            ) as click,
        ):
            result = browser_control.browser_control({
                "action": "click",
                "description": "Open article",
                "browser": "Firefox",
            })

        self.assertEqual(result, "verified click")
        click.assert_called_once()
        self.assertEqual(click.call_args.args[0], "Open article")
        self.assertEqual(click.call_args.kwargs["_context"], (False, True))

    def test_public_page_element_engine_uses_dom_click_and_verification(self):
        with patch.object(
            browser_control,
            "_run_page_element_click",
            return_value="clicked and verified",
        ) as run:
            result = browser_control.find_and_click_page_element(
                "Open the first result",
                role="link",
                result_index=1,
                _context=(False, True),
            )

        self.assertEqual(result, "clicked and verified")
        parameters = run.call_args.args[0]
        self.assertEqual(parameters["description"], "Open the first result")
        self.assertEqual(parameters["role"], "link")
        self.assertEqual(parameters["result_index"], 1)

    def test_native_click_uses_visual_fallback_only_after_accessibility_misses(self):
        window = SimpleNamespace(title="Google Search - Google Chrome")
        with (
            patch.object(browser_control, "_get_chrome_windows", return_value=[window]),
            patch.object(browser_control, "_activate_chrome_window", return_value=True),
            patch.object(browser_control, "_find_chrome_accessible_element", return_value=None),
            patch.object(
                browser_control,
                "_read_chrome_url",
                side_effect=[
                    "https://www.google.com/search?q=UAE",
                    "https://www.khaleejtimes.com/uae",
                ],
            ),
            patch.object(browser_control.time, "sleep"),
            patch(
                "actions.computer_control.computer_control",
                return_value="Clicked the requested visual target",
            ) as visual_click,
        ):
            result = browser_control._native_chrome_action(
                "click",
                {"description": "Khaleej Times"},
            )

        visual_click.assert_called_once_with({
            "action": "screen_click",
            "description": "the visible organic search result link named Khaleej Times",
        })
        self.assertIn("visually identified link", result)
        self.assertIn("khaleejtimes.com/uae", result)

    def test_accessible_click_does_not_use_vision_or_computer_control(self):
        window = SimpleNamespace(title="Google Search - Google Chrome")
        control = Mock()
        element = {
            "control": control,
            "type": "Hyperlink",
            "name": "Times of India: Chennai updates",
            "bounds": (10, 10, 100, 40),
            "enabled": True,
        }
        fake_openrouter = SimpleNamespace(
            client=SimpleNamespace(vision=Mock(side_effect=AssertionError("AI was called")))
        )
        with (
            patch.object(browser_control, "_get_chrome_windows", return_value=[window]),
            patch.object(browser_control, "_activate_chrome_window", return_value=True),
            patch.object(browser_control, "_find_chrome_accessible_element", return_value=element),
            patch.object(
                browser_control,
                "_read_chrome_url",
                side_effect=[
                    "https://www.google.com/search?q=Chennai",
                    "https://timesofindia.indiatimes.com/",
                ],
            ),
            patch.object(browser_control.time, "sleep"),
            patch.dict(sys.modules, {"or_client": fake_openrouter}),
        ):
            result = browser_control._native_chrome_action(
                "click",
                {"description": "Times of India", "role": "link"},
            )

        control.click_input.assert_called_once()
        fake_openrouter.client.vision.assert_not_called()
        self.assertIn("https://timesofindia.indiatimes.com/", result)

    def test_native_page_text_comes_from_accessibility_without_vision(self):
        window = SimpleNamespace(title="Article - Google Chrome")
        accessible_elements = [
            {"type": "Heading", "name": "Chennai transport update", "enabled": True},
            {"type": "Text", "name": "New public transport schedule announced.", "enabled": True},
        ]
        fake_openrouter = SimpleNamespace(
            client=SimpleNamespace(vision=Mock(side_effect=AssertionError("AI was called")))
        )
        with (
            patch.object(browser_control, "_get_chrome_windows", return_value=[window]),
            patch.object(browser_control, "_activate_chrome_window", return_value=True),
            patch.object(
                browser_control,
                "_chrome_accessible_elements",
                return_value=accessible_elements,
            ),
            patch.object(
                browser_control,
                "_read_chrome_url",
                return_value="https://news.example.test/article",
            ),
            patch.dict(sys.modules, {"or_client": fake_openrouter}),
        ):
            result = browser_control._native_chrome_action("read", {})

        fake_openrouter.client.vision.assert_not_called()
        self.assertIn("New public transport schedule announced", result)


if __name__ == "__main__":
    unittest.main()
