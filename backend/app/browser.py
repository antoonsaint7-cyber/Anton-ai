"""Playwright browser sessions and page inspection."""
from __future__ import annotations

import asyncio
import ipaddress
import socket
import uuid
from dataclasses import dataclass
from urllib.parse import urlparse

from playwright.async_api import async_playwright, Browser, BrowserContext, Page


class BrowserInputError(ValueError):
    pass


def validate_http_url(url: str) -> str:
    parsed = urlparse((url or "").strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise BrowserInputError("Only complete HTTP or HTTPS URLs are accepted.")
    host = parsed.hostname.rstrip(".").lower()
    if host in {"localhost", "localhost.localdomain"} or host.endswith(".localhost"):
        raise BrowserInputError("Localhost and local-network targets are blocked.")
    try:
        ip = ipaddress.ip_address(host)
        if not ip.is_global:
            raise BrowserInputError("Private, loopback, and reserved IP addresses are blocked.")
    except ValueError:
        # Resolve hostnames as an additional SSRF guard. This is not a substitute
        # for network-level egress controls in a public deployment.
        try:
            addresses = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80))
            for item in addresses:
                ip = ipaddress.ip_address(item[4][0].split("%")[0])
                if not ip.is_global:
                    raise BrowserInputError("The host resolves to a private or reserved address.")
        except socket.gaierror:
            raise BrowserInputError("The hostname could not be resolved.")
    return url.strip()


@dataclass
class BrowserSession:
    session_id: str
    site_id: int
    browser: Browser
    context: BrowserContext
    page: Page
    lock: asyncio.Lock


class BrowserManager:
    def __init__(self) -> None:
        self._playwright = None
        self._sessions: dict[str, BrowserSession] = {}

    async def _browser_type(self):
        if self._playwright is None:
            self._playwright = await async_playwright().start()
        return self._playwright.chromium

    async def open(self, site_id: int, url: str) -> BrowserSession:
        safe_url = validate_http_url(url)
        chromium = await self._browser_type()
        browser = await chromium.launch(headless=True)
        try:
            context = await browser.new_context(
                viewport={"width": 1365, "height": 900},
                device_scale_factor=1,
                locale="en-US",
            )
            page = await context.new_page()
            page.set_default_timeout(12000)
            await page.goto(safe_url, wait_until="domcontentloaded", timeout=45000)
        except Exception:
            await browser.close()
            raise
        session_id = str(uuid.uuid4())
        session = BrowserSession(
            session_id=session_id,
            site_id=site_id,
            browser=browser,
            context=context,
            page=page,
            lock=asyncio.Lock(),
        )
        self._sessions[session_id] = session
        return session

    def get(self, session_id: str) -> BrowserSession:
        session = self._sessions.get(session_id)
        if not session:
            raise KeyError("Browser session not found or already closed.")
        return session

    async def snapshot(self, session_id: str) -> dict:
        session = self.get(session_id)
        async with session.lock:
            return await session.page.evaluate(
                """() => {
                  const normalize = s => (s || '').replace(/\\s+/g, ' ').trim();
                  const clean = s => normalize(s).slice(0, 500);
                  const links = [...document.querySelectorAll('a[href]')].slice(0, 80).map(a => ({
                    text: clean(a.innerText || a.textContent), href: a.href
                  }));
                  const controls = [...document.querySelectorAll('button,input,textarea,select,[role=button]')]
                    .slice(0, 100).map((e, i) => ({
                      index: i,
                      tag: e.tagName.toLowerCase(),
                      type: e.getAttribute('type') || '',
                      name: e.getAttribute('name') || '',
                      id: e.id || '',
                      placeholder: e.getAttribute('placeholder') || '',
                      aria: e.getAttribute('aria-label') || '',
                      text: clean(e.innerText || e.value || e.textContent),
                      disabled: !!e.disabled
                    }));
                  return {
                    title: document.title || '',
                    url: location.href,
                    text: normalize(document.body ? document.body.innerText : '').slice(0, 14000),
                    links, controls
                  };
                }"""
            )

    async def screenshot(self, session_id: str) -> bytes:
        session = self.get(session_id)
        async with session.lock:
            return await session.page.screenshot(type="jpeg", quality=72, full_page=False)

    async def element_description(self, session_id: str, selector: str) -> str:
        session = self.get(session_id)
        async with session.lock:
            locator = session.page.locator(selector).first
            if await locator.count() == 0:
                raise BrowserInputError("The requested element was not found.")
            parts = [
                await locator.get_attribute("aria-label"),
                await locator.get_attribute("type"),
                await locator.get_attribute("name"),
                await locator.get_attribute("placeholder"),
                await locator.inner_text() if await locator.evaluate("(e) => !['INPUT','TEXTAREA'].includes(e.tagName)") else "",
            ]
            return " ".join(x for x in parts if x)

    async def execute(
        self,
        session_id: str,
        action: str,
        selector: str = "",
        value: str = "",
        approved: bool = False,
    ) -> dict:
        session = self.get(session_id)
        async with session.lock:
            page = session.page
            if action == "screenshot":
                return {"ok": True, "message": "Screenshot captured."}
            if action == "read":
                return {"ok": True, "message": "Page read.", "text": (await page.locator("body").inner_text())[:12000]}
            if action == "navigate":
                safe_url = validate_http_url(value)
                current = urlparse(page.url)
                target = urlparse(safe_url)
                external = (current.scheme, current.hostname, current.port) != (
                    target.scheme, target.hostname, target.port
                )
                if external and not approved:
                    return {"ok": False, "needs_approval": True, "reason": "Navigation leaves the selected site."}
                await page.goto(safe_url, wait_until="domcontentloaded", timeout=45000)
                return {"ok": True, "message": "Page opened."}
            if action == "click":
                if not selector:
                    raise BrowserInputError("A CSS selector is required for click.")
                locator = page.locator(selector).first
                if await locator.count() == 0:
                    raise BrowserInputError("The requested element was not found.")
                await locator.click()
                return {"ok": True, "message": "Element clicked."}
            if action == "fill":
                if not selector:
                    raise BrowserInputError("A CSS selector is required for fill.")
                locator = page.locator(selector).first
                if await locator.count() == 0:
                    raise BrowserInputError("The requested field was not found.")
                await locator.fill(value)
                return {"ok": True, "message": "Field filled."}
            if action == "upload":
                if not selector:
                    raise BrowserInputError("A CSS selector is required for upload.")
                locator = page.locator(selector).first
                if await locator.count() == 0:
                    raise BrowserInputError("The requested upload field was not found.")
                input_type = await locator.get_attribute("type")
                if (await locator.evaluate("(e) => e.tagName")) != "INPUT" or input_type != "file":
                    raise BrowserInputError("Files can only be uploaded to an input[type=file] element.")
                await locator.set_input_files(value)
                return {"ok": True, "message": "Screenshot file attached to the page."}
            raise BrowserInputError("Unsupported browser action.")

    async def close(self, session_id: str) -> None:
        session = self._sessions.pop(session_id, None)
        if session:
            await session.browser.close()

    async def close_all(self) -> None:
        for session_id in list(self._sessions):
            await self.close(session_id)
        if self._playwright:
            await self._playwright.stop()
            self._playwright = None
