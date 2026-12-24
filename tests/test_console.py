import os
import re
import tempfile
import unittest

from fastapi.testclient import TestClient

from bari_pi.api import create_app


class OperatorConsoleSecurityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp.name, "console.db")
        self.app = create_app(f"sqlite:///{self.db_path}", "console-test-key")
        self.client = TestClient(self.app)
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.tmp.cleanup()

    def test_console_shell_uses_local_assets_and_strict_security_headers(self):
        response = self.client.get("/console")
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/html", response.headers["content-type"])
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(response.headers["referrer-policy"], "no-referrer")
        self.assertEqual(response.headers["x-content-type-options"], "nosniff")
        csp = response.headers["content-security-policy"]
        self.assertIn("default-src 'none'", csp)
        self.assertIn("script-src 'self'", csp)
        self.assertIn("connect-src 'self'", csp)
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertIn('/console/assets/console.js', response.text)
        self.assertIn('/console/assets/console.css', response.text)
        self.assertNotIn("BARI_PI_API_KEY", response.text)

    def test_console_assets_are_local_and_do_not_persist_credentials(self):
        javascript = self.client.get("/console/assets/console.js")
        stylesheet = self.client.get("/console/assets/console.css")
        self.assertEqual(javascript.status_code, 200)
        self.assertEqual(stylesheet.status_code, 200)
        source = javascript.text.lower()
        self.assertNotIn("localstorage", source)
        self.assertNotIn("sessionstorage", source)
        self.assertNotIn("document.cookie", source)
        self.assertNotIn("innerhtml", source)
        self.assertNotIn("http://", source)
        self.assertNotIn("https://", source)
        self.assertIn('"x-api-key": apikey', source)

    def test_console_javascript_selectors_exist_in_html(self):
        from pathlib import Path

        console_dir = Path(__file__).resolve().parents[1] / "src" / "bari_pi" / "console"
        html = (console_dir / "index.html").read_text(encoding="utf-8")
        javascript = (console_dir / "console.js").read_text(encoding="utf-8")
        stylesheet = (console_dir / "console.css").read_text(encoding="utf-8")
        html_ids = set(re.findall(r'\bid="([^"]+)"', html))
        js_ids = set(re.findall(r'el\("([^"]+)"\)', javascript))
        self.assertTrue(js_ids)
        self.assertEqual(js_ids - html_ids, set(), f"Missing console element IDs: {sorted(js_ids - html_ids)}")
        self.assertIn("child-assets", html_ids)
        self.assertIn("asset-history", html_ids)
        self.assertIn("recent-observations", html_ids)
        self.assertIn("observations-count", html_ids)
        self.assertIn("platform-flow-heading", html_ids)
        self.assertIn("platform-flow", html_ids)
        self.assertIn("platform-flow-title", html)
        self.assertIn("prefers-reduced-motion", stylesheet)
        self.assertIn("@keyframes flow-dash", stylesheet.text)
        self.assertIn("signal-to-evidence", html.lower())
        self.assertIn("spatial-canvas", html_ids)
        self.assertIn("spatial-site", html_ids)
        self.assertIn("spatial-frame", html_ids)
        self.assertIn("spatial-refresh-button", html_ids)
        self.assertIn("spatial-inspector", html_ids)
        self.assertIn("/pose-quality", javascript)
        self.assertIn("/pose-history", javascript)
        self.assertIn("Inspect pose stream", javascript)
        self.assertIn("Recent trajectory", javascript)
        self.assertIn("spatial-trail-canvas", javascript)
        self.assertIn("frame_id", javascript)
        self.assertIn("/v1/sites/", javascript)
        self.assertIn("different_frame", javascript)
        self.assertIn("getContext(\"2d\")", javascript)

    def test_console_is_only_a_shell_and_data_api_remains_authenticated(self):
        page = self.client.get("/console")
        self.assertEqual(page.status_code, 200)
        unauthenticated = self.client.get("/v1/assets?limit=10")
        self.assertEqual(unauthenticated.status_code, 401)
        health = self.client.get("/health")
        self.assertEqual(health.status_code, 200)


if __name__ == "__main__":
    unittest.main()
