"""Playwright-backed BrowserSession used by executor sub-agents."""

from __future__ import annotations

from contextlib import suppress
from typing import Any, Optional

from playwright.sync_api import (
    BrowserContext,
    ConsoleMessage,
    Page,
    Playwright,
    Response,
    sync_playwright,
)


class BrowserSession:
    """One Playwright context with a single page; structured observation."""

    def __init__(
        self,
        *,
        headless: bool = True,
        extra_headers: Optional[dict[str, str]] = None,
        storage_state: Optional[str] = None,
        secret: Optional[str] = None,
        user_id: Optional[str] = None,
        run_id: Optional[str] = None,
    ) -> None:
        self._headless = headless
        self._extra_headers = dict(extra_headers or {})
        self._storage_state = storage_state
        self._secret = secret
        self._user_id = user_id
        self._run_id = run_id
        self._pw: Optional[Playwright] = None
        self._ctx: Optional[BrowserContext] = None
        self._page: Optional[Page] = None
        self._console_errors: list[str] = []
        self._network_errors: list[str] = []

    def __enter__(self) -> "BrowserSession":
        self._pw = sync_playwright().start()
        browser = self._pw.chromium.launch(headless=self._headless)
        # Only set static extra_http_headers if we're not using the route-based signing.
        static_headers = self._extra_headers if not (self._secret and self._user_id and self._run_id) else {}
        self._ctx = browser.new_context(
            extra_http_headers=static_headers,
            storage_state=self._storage_state,
        )
        self._page = self._ctx.new_page()
        self._page.on("console", self._on_console)
        self._page.on("response", self._on_response)

        if self._secret and self._user_id and self._run_id:
            from .hmac_signing import build_test_mode_headers

            def _sign(route, request):
                headers = dict(request.headers)
                headers.update(build_test_mode_headers(
                    secret=self._secret, user_id=self._user_id, run_id=self._run_id
                ))
                if self._extra_headers:
                    headers.update(self._extra_headers)
                route.continue_(headers=headers)

            self._ctx.route("**/*", _sign)

        return self

    def __exit__(self, *_: Any) -> None:
        with suppress(Exception):
            if self._ctx is not None:
                self._ctx.close()
        with suppress(Exception):
            if self._pw is not None:
                self._pw.stop()

    def _on_console(self, msg: ConsoleMessage) -> None:
        if msg.type == "error":
            self._console_errors.append(msg.text)

    def _on_response(self, resp: Response) -> None:
        if resp.status >= 400:
            self._network_errors.append(f"{resp.status} {resp.request.method} {resp.url}")

    @property
    def page(self) -> Page:
        assert self._page is not None, "BrowserSession not entered"
        return self._page

    def navigate(self, url: str, *, timeout_ms: int = 15000) -> None:
        self.page.goto(url, timeout=timeout_ms)

    def click(self, element_id: int) -> None:
        loc = self._locator_for(element_id)
        loc.click()

    def fill(self, element_id: int, value: str) -> None:
        loc = self._locator_for(element_id)
        loc.fill(value)

    def screenshot(self) -> bytes:
        return self.page.screenshot()

    def wait_for(self, text: str, *, timeout_ms: int = 5000) -> None:
        self.page.get_by_text(text, exact=False).first.wait_for(timeout=timeout_ms)

    def observe(self) -> dict[str, Any]:
        """Snapshot current page state.

        Returns dict with: url, title, page_text (truncated),
        interactive_elements (id-numbered list), console_errors, network_errors.
        """
        elements = self._collect_interactive_elements()
        snap = {
            "url": self.page.url,
            "title": self.page.title(),
            "page_text": self.page.locator("body").inner_text()[:5000],
            "interactive_elements": elements,
            "console_errors": list(self._console_errors[-20:]),
            "network_errors": list(self._network_errors[-20:]),
        }
        return snap

    def _locator_for(self, element_id: int):
        # Re-collect to ensure id is still valid, then click via accessibility chain.
        elements = self._collect_interactive_elements()
        for e in elements:
            if e["id"] == element_id:
                return self.page.locator(e["selector"])
        raise ValueError(f"element_id {element_id} not found in current snapshot")

    def _collect_interactive_elements(self) -> list[dict[str, Any]]:
        # Fast, deterministic enumeration via JS.
        items = self.page.evaluate(
            r"""
            () => {
              const out = [];
              const els = document.querySelectorAll(
                "a, button, input, select, textarea, [role=button], [role=link]"
              );
              els.forEach((el, idx) => {
                const tag = el.tagName.toLowerCase();
                const role = (() => {
                  if (tag === "a") return "link";
                  if (tag === "button" || el.getAttribute("role") === "button") return "button";
                  if (tag === "select") return "select";
                  if (tag === "textarea") return "textbox";
                  if (tag === "input") {
                    const t = (el.getAttribute("type") || "text").toLowerCase();
                    if (t === "checkbox") return "checkbox";
                    if (t === "radio") return "radio";
                    if (t === "submit" || t === "button") return "button";
                    return "textbox";
                  }
                  return tag;
                })();
                let selector = "";
                if (el.id) selector = "#" + CSS.escape(el.id);
                else if (el.getAttribute("name"))
                  selector = `${tag}[name="${el.getAttribute("name")}"]`;
                else selector = tag + ":nth-of-type(" + (idx + 1) + ")";
                out.push({
                  id: idx + 1,
                  role,
                  text: (el.innerText || el.value || el.placeholder || "").trim().slice(0, 120),
                  value: el.value || "",
                  href: el.href || null,
                  selector,
                });
              });
              return out;
            }
            """
        )
        return items
