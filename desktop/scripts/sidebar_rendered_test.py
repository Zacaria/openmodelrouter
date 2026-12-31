"""Exercise selected sidebar geometry on the built app with synthetic IPC.

npm run build --prefix desktop
uv run --no-project --with playwright python desktop/scripts/sidebar_rendered_test.py
"""

import asyncio
import sys
import tempfile
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from playwright.async_api import async_playwright, expect

from desktop_engine import Runtime


async def main():
    with tempfile.TemporaryDirectory(prefix="omr-sidebar-") as home:
        runtime = Runtime(home, "synthetic-sidebar-gateway-" * 4)

        async def native(_source, name, args=None):
            if name == "engine":
                command = args["request"]["command"]
                if command == "snapshot":
                    return runtime.snapshot()
                if command == "benchmark_refresh":
                    return {
                        "version": None,
                        "configured": False,
                        "models": [],
                        "error": "benchmark_key_required",
                        "fetched_at": None,
                        "retry_at": 0,
                    }
            if name == "plugin:autostart|is_enabled":
                return False
            if name == "plugin:event|listen":
                return 1
            if name == "plugin:event|unlisten":
                return None
            raise RuntimeError(f"Unexpected native call: {name}")

        class Assets(SimpleHTTPRequestHandler):
            def log_message(self, format, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Assets, directory=str(ROOT / "desktop/dist")))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        origin = f"http://127.0.0.1:{server.server_port}"
        try:
            async with async_playwright() as p:
                browser = await p.chromium.launch(
                    executable_path="/usr/bin/brave-browser", headless=True, chromium_sandbox=True
                )
                try:
                    context = await browser.new_context(viewport={"width": 1280, "height": 900})

                    async def network(route):
                        if route.request.url.startswith(origin + "/"):
                            await route.continue_()
                        else:
                            await route.abort()

                    await context.route("**/*", network)
                    page = await context.new_page()
                    await page.expose_binding("nativeReplay", native)
                    await page.add_init_script("""window.__TAURI_INTERNALS__ = {
                        invoke: (name,args) => window.nativeReplay(name,args),
                        transformCallback: () => 1, unregisterCallback: () => {}
                    }; window.__TAURI_EVENT_PLUGIN_INTERNALS__ = {unregisterListener: () => {}};""")
                    await page.goto(origin)
                    skip = page.get_by_role("button", name="Passer la visite")
                    if await skip.is_visible():
                        await skip.click()
                    # A modestly wider font also exercises systems with different native font metrics.
                    for theme in ["light", "dark", "wide-font"]:
                        await page.emulate_media(color_scheme="dark" if theme == "dark" else "light")
                        if theme == "wide-font":
                            await page.add_style_tag(content=".nav { letter-spacing: 1px; }")
                        await page.get_by_role("button", name="État", exact=True).click()
                        reference = await page.locator(".nav.active").bounding_box()
                        assert reference is not None
                        details = page.locator(".nav-advanced")
                        if not await details.evaluate("(e) => e.open"):
                            await details.locator("summary").click()
                        names = await details.locator("button.nav").all_text_contents()
                        assert set(map(str.strip, names)) == {"Profils & règles", "Stratégies natives", "Inspecteur"}, (
                            names
                        )
                        for name in names:
                            selected = details.get_by_role("button", name=name.strip(), exact=True)
                            await selected.click()
                            await expect(selected).to_have_attribute("aria-current", "page")
                            box = await selected.bounding_box()
                            assert box is not None
                            print(theme, name.strip(), "reference", reference, "selected", box, flush=True)
                            assert (
                                abs(box["width"] - reference["width"]) < 0.1
                                and abs(box["height"] - reference["height"]) < 0.1
                            ), (theme, name, reference, box)
                            assert await selected.evaluate("(e) => e.scrollWidth <= e.clientWidth"), (
                                theme,
                                name,
                                "clipped",
                            )
                    print("sidebar rendered geometry PASS")
                finally:
                    await browser.close()
        finally:
            server.shutdown()


if __name__ == "__main__":
    asyncio.run(main())
