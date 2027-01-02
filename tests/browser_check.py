"""Optional real Chromium acceptance tests. Run: python -m tests.browser_check

Requires Playwright and its Chromium browser; no runtime dependency.
"""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
from threading import Thread
import unittest

from playwright.sync_api import sync_playwright, expect
from feedcheck.gate import receipt

ROOT = Path(__file__).resolve().parents[1]


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


class BrowserCheck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        handler = partial(QuietHandler, directory=str(ROOT / "docs"))
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        cls.thread = Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}/v2/"
        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch()

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.playwright.stop()
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def setUp(self):
        self.page = self.browser.new_page(viewport={"width": 1440, "height": 900}, accept_downloads=True)
        self.errors = []
        self.page.on("pageerror", lambda error: self.errors.append(str(error)))
        self.page.goto(self.base)
        expect(self.page.locator("#checked")).to_have_text("Report blocked")

    def tearDown(self):
        self.page.close()
        self.assertEqual(self.errors, [], "Unexpected JavaScript errors")

    def click(self, element_id):
        self.page.locator("#" + element_id).click()

    def test_example_interaction(self):
        page = self.page
        expect(page.locator("#plain")).to_have_text("50%")
        expect(page.locator("#demo-rows .missing-row")).to_have_count(1)
        self.click("restore")
        expect(page.locator("#checked")).to_have_text("33.3%")
        expect(page.locator("#demo-rows .missing-row")).to_have_count(0)
        self.click("restore")
        for scenario, plain, complete in [
            ("payments", "$70.00", "$100.00"),
            ("inventory", "20", "25"),
            ("telemetry", "0%", "33.3%"),
        ]:
            page.locator(f'[data-key="{scenario}"]').click()
            expect(page.locator("#plain")).to_have_text(plain)
            expect(page.locator("#checked")).to_have_text("Report blocked")
            self.click("restore")
            expect(page.locator("#checked")).to_have_text(complete)

    def test_live_input_and_decision_inspector(self):
        page = self.page
        page.locator("#demo-proof summary").click()
        expect(page.locator("#demo-expected-csv")).to_contain_text("D03")
        expect(page.locator("#demo-received-csv")).not_to_contain_text("D03")
        blocked = json.loads(page.locator("#demo-json").inner_text())
        self.assertIsNone(blocked["checked_sum"])
        self.assertEqual(blocked["counts"]["missing"], 1)
        self.click("restore")
        expect(page.locator("#demo-received-csv")).to_contain_text("D03,0")
        complete = json.loads(page.locator("#demo-json").inner_text())
        self.assertEqual((complete["checked_sum"], complete["checked_count"]), (1, 3))
        page.locator('[data-key="payments"]').click()
        expect(page.locator("#demo-expected-csv")).to_contain_text("P03")
        self.assertIsNone(json.loads(page.locator("#demo-json").inner_text())["checked_sum"])

    def test_paste_edit_and_reject(self):
        page = self.page
        self.click("use-example")
        self.click("run-check")
        expect(page.locator("#custom-number")).to_have_text("Blocked")
        expect(page.locator("#issue-rows")).to_contain_text("D03")
        page.locator("#received-input").fill("id,value\nD01,1\nD02,0\nD03,0")
        expect(page.locator("#custom-output")).to_be_hidden()
        self.click("run-check")
        expect(page.locator("#custom-number")).to_have_text("33.3%")
        page.locator("#metric-kind").select_option("sum")
        expect(page.locator("#custom-output")).to_be_hidden()
        self.click("run-check")
        expect(page.locator("#custom-number")).to_have_text("1")
        page.locator("#expected-input").fill("wrong\nD01")
        self.click("run-check")
        expect(page.locator("#error")).to_contain_text("Required header")
        expect(page.locator("#custom-output")).to_be_hidden()

    def test_upload_receipt_and_invalid_replacement(self):
        page = self.page
        a = b"\xef\xbb\xbfid\r\na\r\nb\r\n"
        b = b"id,value\r\na,1\r\nb,0\r\n"
        for key, content in [("expected", a), ("received", b)]:
            page.locator("#" + key + "-file").set_input_files(
                {"name": key + ".csv", "mimeType": "text/csv", "buffer": content}
            )
            expect(page.locator("#" + key + "-status")).to_contain_text("loaded")
        self.click("run-check")
        expect(page.locator("#custom-number")).to_have_text("50%")
        with page.expect_download() as info:
            self.click("download-receipt")
        downloaded = json.loads(info.value.path().read_text())
        self.assertEqual(downloaded, receipt(a.decode(), b.decode(), "rate"))
        page.locator("#received-file").set_input_files(
            {"name": "invalid.csv", "mimeType": "text/csv", "buffer": b"\xff"}
        )
        expect(page.locator("#received-status")).to_contain_text("Could not load")
        expect(page.locator("#custom-output")).to_be_hidden()
        expect(page.locator("#run-check")).to_be_disabled()
        page.locator("#received-input").fill("id,value\na,1\nb,1")
        expect(page.locator("#run-check")).to_be_enabled()
        self.click("run-check")
        expect(page.locator("#custom-number")).to_have_text("100%")

    def test_superseded_file_read_cannot_overwrite_edit(self):
        page = self.page
        # Delay a read using a controlled promise. A manual edit supersedes it.
        page.evaluate("""() => {
          const original = File.prototype.arrayBuffer;
          File.prototype.arrayBuffer = function () {
            return new Promise(resolve => { window.finishRead = () => original.call(this).then(resolve); });
          };
        }""")
        page.locator("#expected-file").set_input_files(
            {"name": "old.csv", "mimeType": "text/csv", "buffer": b"id\nold"}
        )
        expect(page.locator("#run-check")).to_be_disabled()
        page.locator("#expected-input").fill("id\nnew")
        page.evaluate("window.finishRead()")
        page.locator("#received-input").fill("id,value\nnew,1")
        self.click("run-check")
        expect(page.locator("#expected-input")).to_have_value("id\nnew")
        expect(page.locator("#custom-number")).to_have_text("100%")

    def test_mobile_and_keyboard(self):
        page = self.page
        page.keyboard.press("Tab")
        expect(page.get_by_text("Skip to content")).to_be_focused()
        page.keyboard.press("Enter")
        page.locator("#restore").focus()
        page.keyboard.press("Enter")
        expect(page.locator("#checked")).to_have_text("33.3%")
        for width in (320, 375, 390, 768, 1440):
            page.set_viewport_size({"width": width, "height": 900})
            overflow = page.evaluate("""() => ({
                width: document.documentElement.scrollWidth,
                viewport: innerWidth,
                outside: [...document.querySelectorAll('body *')].map(e => ({
                    name: e.tagName + (e.id ? '#'+e.id : '') + (typeof e.className==='string'&&e.className ? '.'+e.className : ''),
                    right: Math.round(e.getBoundingClientRect().right),
                    left: Math.round(e.getBoundingClientRect().left)}))
                    .filter(e => e.right > innerWidth + 1 || e.left < -1).slice(0, 12)
            })""")
            self.assertLessEqual(overflow["width"], width, f"Overflow at {width}px: {overflow}")
        page.set_viewport_size({"width": 390, "height": 844})
        page.goto(self.base)
        expect(page.locator("#checked")).to_have_text("Report blocked")
        # The consequence of a missing row must appear on the first mobile screen.
        self.assertLessEqual(page.locator("#truth").bounding_box()["y"] + page.locator("#truth").bounding_box()["height"], 844)
        self.assertLessEqual(page.locator("#restore").bounding_box()["y"] + page.locator("#restore").bounding_box()["height"], 844)
        page.goto(self.base + "engineers.html")
        expect(page.get_by_role("heading", name="Contract and algorithm")).to_be_visible()
        page.set_viewport_size({"width": 375, "height": 900})
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))

    def test_capture_review_screens(self):
        folder = os.environ.get("WBO_SCREENSHOTS")
        if not folder:
            self.skipTest("Set WBO_SCREENSHOTS to capture review screenshots")
        path = Path(folder)
        path.mkdir(parents=True, exist_ok=True)
        page = self.page
        page.screenshot(path=path / "desktop.png", full_page=True)
        page.set_viewport_size({"width": 390, "height": 844})
        page.screenshot(path=path / "mobile.png", full_page=True)
        self.click("use-example")
        self.click("run-check")
        page.locator("#custom-results").scroll_into_view_if_needed()
        page.screenshot(path=path / "mobile-check.png", full_page=True)
        page.set_viewport_size({"width": 1440, "height": 900})
        page.goto(self.base + "engineers.html")
        page.screenshot(path=path / "engineering.png", full_page=True)


if __name__ == "__main__":
    unittest.main()
