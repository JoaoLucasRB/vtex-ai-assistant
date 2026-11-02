"""Isolated Chromium inspection; all network requests pass through pinned allowlisted reads."""

import asyncio
import mimetypes
import os
from urllib.parse import urlsplit

from playwright.async_api import async_playwright


async def inspect_page(url: str, hosts: set[str]):
    return await asyncio.wait_for(_inspect(url, hosts), timeout=30)


async def _inspect(url: str, hosts: set[str]):
    from catalog_ai.analysis_sources import public_get

    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(
            headless=True,
            chromium_sandbox=True,
            env={
                key: value
                for key, value in os.environ.items()
                if key
                in {"PATH", "HOME", "TMPDIR", "TEMP", "TMP", "SYSTEMROOT", "WINDIR", "LANG", "TZ"}
            },
            args=[
                "--disable-background-networking",
                "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
            ],
        )
        try:
            context = await browser.new_context(
                viewport={"width": 375, "height": 812},
                accept_downloads=False,
                service_workers="block",
            )
            requests = 0

            async def route_request(route):
                nonlocal requests
                requests += 1
                request = route.request
                if (
                    requests > 50
                    or request.method not in ("GET", "HEAD")
                    or request.resource_type
                    not in {"document", "stylesheet", "script", "image", "font"}
                    or (
                        request.resource_type == "document"
                        and request.url.split("#")[0] != url.split("#")[0]
                    )
                ):
                    await route.abort()
                    return
                try:
                    status, body = await public_get(request.url, hosts)
                    mime = mimetypes.guess_type(urlsplit(request.url).path)[0]
                    if request.resource_type == "document":
                        mime = "text/html"
                    await route.fulfill(
                        status=status, body=body, content_type=mime or "application/octet-stream"
                    )
                except Exception:
                    await route.abort()

            await context.route("**/*", route_request)
            await context.route_web_socket("**/*", lambda ws: ws.close())
            page = await context.new_page()
            await page.goto(url, wait_until="domcontentloaded", timeout=15000)
            # No clicks, submissions, cart mutations, cookies or Admin sessions.
            html = await page.content()
            overflow = await page.evaluate("document.documentElement.scrollWidth > innerWidth + 1")
            controls = await page.locator(
                'select, [role="radiogroup"], [data-testid*="sku"]'
            ).count()
            urls = await page.locator("a[href]").evaluate_all(
                "nodes => [...new Set(nodes.map(n => n.href))].slice(0, 10)"
            )
            checked, broken = 0, 0
            for target in urls:
                if urlsplit(target).hostname not in hosts:
                    continue
                try:
                    status, _ = await public_get(target, hosts)
                    checked += 1
                    broken += status >= 400
                except Exception:
                    continue
            return {
                "html": html[:4_000_000],
                "rendered": True,
                "mobileHorizontalOverflow": bool(overflow),
                "variationControls": controls,
                "linksChecked": checked,
                "brokenLinks": broken,
            }
        finally:
            await browser.close()
