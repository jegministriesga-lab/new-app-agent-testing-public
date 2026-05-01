from pathlib import Path

import pytest

from new_app_agent.browser_tools import BrowserSession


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
