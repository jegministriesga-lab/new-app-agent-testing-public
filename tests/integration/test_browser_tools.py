import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from new_app_agent.browser_tools import BrowserSession
from new_app_agent.hmac_signing import H_TIMESTAMP


HTML = """
<!DOCTYPE html>
<html><body>
  <h1>Fixture page</h1>
  <a id="link" href="#go">Go</a>
  <input id="name" name="name" type="text" />
  <button id="submit">Submit</button>
  <script>
    document.getElementById("submit").addEventListener("click", () => {
      console.error("intentional error for test");
      document.body.appendChild(document.createTextNode(" SUBMITTED"));
    });
  </script>
</body></html>
"""


@pytest.fixture
def html_file(tmp_path):
    p = tmp_path / "page.html"
    p.write_text(HTML, encoding="utf-8")
    return p


def test_navigate_and_observe_returns_elements(html_file):
    with BrowserSession() as session:
        session.navigate(html_file.as_uri())
        snap = session.observe()
        kinds = {e["role"] for e in snap["interactive_elements"]}
        assert "button" in kinds
        assert "link" in kinds
        assert "textbox" in kinds


def test_click_by_id_then_text_appears(html_file):
    with BrowserSession() as session:
        session.navigate(html_file.as_uri())
        snap = session.observe()
        submit_id = next(
            e["id"] for e in snap["interactive_elements"]
            if e["role"] == "button" and e["text"] == "Submit"
        )
        session.click(submit_id)
        snap2 = session.observe()
        assert "SUBMITTED" in snap2["page_text"]


def test_observe_captures_console_errors(html_file):
    with BrowserSession() as session:
        session.navigate(html_file.as_uri())
        snap = session.observe()
        submit_id = next(
            e["id"] for e in snap["interactive_elements"]
            if e["role"] == "button"
        )
        session.click(submit_id)
        snap2 = session.observe()
        assert any("intentional error" in err for err in snap2["console_errors"])


def test_fill_and_observe_value(html_file):
    with BrowserSession() as session:
        session.navigate(html_file.as_uri())
        snap = session.observe()
        name_id = next(
            e["id"] for e in snap["interactive_elements"]
            if e["role"] == "textbox"
        )
        session.fill(name_id, "Alice")
        snap2 = session.observe()
        textbox = next(
            e for e in snap2["interactive_elements"] if e["id"] == name_id
        )
        assert textbox["value"] == "Alice"


def test_screenshot_returns_bytes(html_file):
    with BrowserSession() as session:
        session.navigate(html_file.as_uri())
        png = session.screenshot()
        assert png.startswith(b"\x89PNG")


# ---------------------------------------------------------------------------
# HMAC per-request signing: verify that each request gets a fresh timestamp
# ---------------------------------------------------------------------------

class _HeaderCapturingHandler(BaseHTTPRequestHandler):
    """Minimal HTTP server that records the HMAC timestamp header per request."""

    captured_timestamps: list[str] = []

    def do_GET(self):  # noqa: N802
        ts = self.headers.get(H_TIMESTAMP, "")
        _HeaderCapturingHandler.captured_timestamps.append(ts)
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, *args):  # silence default stderr logging
        pass


@pytest.fixture
def hmac_server():
    """Spin up a local HTTP server on an ephemeral port for the duration of the test."""
    _HeaderCapturingHandler.captured_timestamps = []
    server = HTTPServer(("127.0.0.1", 0), _HeaderCapturingHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{port}"
    server.shutdown()


def test_hmac_headers_are_resigned_per_request(hmac_server):
    """Route handler must re-sign on every request, not freeze the timestamp at session start."""
    with BrowserSession(
        secret="test-secret",
        user_id="pco-user-123",
        run_id="run-abc",
    ) as session:
        session.navigate(hmac_server)
        # Sleep >1 second so the Unix timestamp integer must change.
        time.sleep(1.1)
        session.navigate(hmac_server)

    timestamps = _HeaderCapturingHandler.captured_timestamps
    # Both requests must have carried the header.
    assert len(timestamps) >= 2, f"Expected ≥2 captured timestamps, got {timestamps}"
    assert all(ts for ts in timestamps), "One or more requests missing X-Test-Mode-Timestamp"
    # The timestamps must differ (they're Unix epoch integers, so a 1 s sleep guarantees it).
    assert timestamps[0] != timestamps[-1], (
        f"Timestamps did not change across requests: {timestamps[0]!r} == {timestamps[-1]!r}. "
        "Route handler may not be re-signing each request."
    )
