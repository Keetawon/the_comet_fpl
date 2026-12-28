"""Exercise the offline Studio using a new browser context and disposable state."""

import json
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def smoke(out):
    out.mkdir(parents=True, exist_ok=True)
    token = secrets.token_urlsafe(40)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = str(sock.getsockname()[1])
    origin = "http://127.0.0.1:" + port
    with tempfile.TemporaryDirectory() as directory:
        env = dict(
            os.environ, CONTENT_STATE=directory, CONTENT_ADMIN_TOKEN=token, CONTENT_ORIGIN=origin
        )
        program = ROOT / (".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python")
        service = subprocess.Popen(
            [str(program), "-m", "comet_social", "serve", "--demo", "--port", port],
            env=env,
            cwd=ROOT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            for _ in range(120):
                if service.poll() is not None:
                    raise RuntimeError("Studio failed to start")
                try:
                    with urllib.request.urlopen(origin, timeout=1) as response:
                        if response.status == 200:
                            break
                except OSError:
                    time.sleep(0.5)
            with sync_playwright() as p:
                errors = []
                chrome = p.chromium.launch(channel="chrome", headless=True)
                page = chrome.new_page(viewport={"width": 1440, "height": 900})
                page.set_default_timeout(8000)
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.on("dialog", lambda d: d.accept())
                page.on(
                    "response",
                    lambda r: errors.append(str(r.status) + r.url) if r.status >= 400 else None,
                )
                page.goto(origin)
                page.fill("input[name=token]", token)
                page.locator("form button").click()
                page.wait_for_load_state("networkidle")
                print("Sign-in", page.url, errors)
                if not page.locator("#caption").count():
                    page.screenshot(path=out / "error.png")

                def capture(name):
                    page.wait_for_load_state("networkidle")
                    page.screenshot(path=out / (name + ".png"), full_page=True)
                    assert page.evaluate("document.body.scrollWidth <= innerWidth"), name

                page.wait_for_selector("#caption")
                assert page.locator('select[name="layout"]').input_value() == "poster"
                capture("studio")
                page.set_viewport_size({"width": 390, "height": 844})
                capture("mobile")
                page.set_viewport_size({"width": 1440, "height": 900})
                for name in ["Calendar", "History", "Assets", "Queue"]:
                    page.locator(f"[data-do=tab][data-id={name}]").click()
                    if name != "Queue":
                        capture(name.lower())
                    if name == "Assets":
                        # Exercise the fallback without touching the machine clipboard.
                        page.evaluate("Object.defineProperty(navigator, 'clipboard', {value:null})")
                        page.locator(".coverage summary").click()
                        for venue, direction in [("home", "right"), ("away", "left")]:
                            button = page.locator(".coverage button", has_text=venue).first
                            assert f"facing {direction}" in button.get_attribute("aria-label")
                            button.click()
                            field = page.locator(".coverage textarea:focus")
                            assert f"viewer's {direction}" in field.input_value()
                        page.locator(".coverage summary").click()
                page.locator("#caption").fill(
                    page.locator("#caption").input_value().replace("\n\n", "\n", 1)
                )
                page.locator("[data-do=edit]").click()
                page.locator("#save").wait_for(state="hidden")
                page.locator("#approve").click()
                page.locator("#toast", has_text="Version approved").wait_for()
                capture("approved")
                assert page.locator("#approve").is_disabled()
                page.locator("button.match", has_text="Album").click()
                assert "1 / 5" in page.locator(".pager").inner_text()
                page.locator("[data-do=next]").click()
                assert "2 / 5" in page.locator(".pager").inner_text()
                capture("album")
                if len(sys.argv) > 2:
                    index = Path(sys.argv[2]).resolve()
                    page.goto(index.as_uri())
                    if (index.parent / "report.json").is_file():
                        report = json.loads((index.parent / "report.json").read_bytes())
                        groups = [s for s in report["sessions"] if s["files"]]
                        assert page.locator("article").count() == len(groups)
                        assert page.locator("article img").count() == sum(
                            len(s["files"]) for s in groups
                        )
                        assert "PREVIEW ONLY" in page.locator("main b").first.inner_text()
                        assert not any(s["holds"] for s in groups)
                    else:
                        assert page.locator("article").count() == 7
                        assert page.locator("article img").count() == 11
                        assert page.locator("a[href='badge-fallback.png']").count() == 1
                        assert page.locator("a[href='album-study.png']").count() == 2
                    page.evaluate("Array.from(document.images).forEach(i=>i.loading='eager')")
                    page.wait_for_function(
                        "Array.from(document.images).every(i=>i.complete && i.naturalWidth===1080)"
                    )
                    assert page.evaluate("document.body.scrollWidth <= innerWidth")
                    page.screenshot(path=out / "gallery.png")
                    page.set_viewport_size({"width": 390, "height": 844})
                    assert page.evaluate("document.body.scrollWidth <= innerWidth")
                    page.screenshot(path=out / "gallery-mobile.png")
                assert not errors, errors
                chrome.close()
        finally:
            service.terminate()
            service.wait(timeout=15)


if __name__ == "__main__":
    smoke(Path(sys.argv[1]).resolve())
