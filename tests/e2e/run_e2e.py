"""Browser test of the whole chain, in Chromium, against a freshly seeded server.

    pip install playwright && playwright install chromium
    python tests/e2e/run_e2e.py

Covers: farmer GPS point capture (simulated readings), harvest, sale ticket with QR, an offline write that is
queued and sent when signal returns, agent intake by ticket code, agent acting for another household,
exporter lot with all 7 groups passing, and the GeoJSON package.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.async_api import async_playwright

PORT = int(os.environ.get("E2E_PORT", "8799"))
BASE = f"http://127.0.0.1:{PORT}"
LAT, LON = 12.7083, 108.0412
SERVER_PY = os.environ.get("E2E_SERVER_PYTHON", sys.executable)  # the Python that has sovuon installed


def start_server() -> subprocess.Popen:
    db = Path(tempfile.mkdtemp()) / "e2e.db"
    env = os.environ | {"SOVUON_DB": str(db)}
    subprocess.run([SERVER_PY, "-W", "ignore", "-m", "sovuon.seed"], env=env, check=True, capture_output=True)
    proc = subprocess.Popen(
        [SERVER_PY, "-m", "sovuon", "--port", str(PORT)],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    for _ in range(50):
        try:
            urllib.request.urlopen(BASE + "/api/health", timeout=1)
            return proc
        except OSError:
            time.sleep(0.2)
    proc.kill()
    raise RuntimeError("server did not start")


async def page_for(browser, geo=None):
    ctx = await browser.new_context(
        viewport={"width": 400, "height": 860}, geolocation=geo, permissions=["geolocation"] if geo else []
    )
    page = await ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on(
        "console",
        lambda m: (
            errors.append(m.text) if m.type == "error" and "INTERNET_DISCONNECTED" not in m.text else None
        ),
    )
    return ctx, page, errors


async def login(page, phone: str, pin: str) -> None:
    await page.goto(BASE + "/")
    await page.fill("#l_phone", phone)
    await page.fill("#l_pin", pin)
    await page.click("form#login button")
    await page.wait_for_selector("nav.tabs")


async def main() -> None:
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()

        # farmer: GPS point, harvest, sale ticket, offline write
        ctx, p, errors = await page_for(browser, {"latitude": LAT, "longitude": LON, "accuracy": 6})
        await login(p, "0905555101", "1111")
        await p.wait_for_selector("button.card")
        await p.click("[data-act=add]")
        await p.click("[data-act=gps]")
        for i in range(6):
            await ctx.set_geolocation(
                {"latitude": LAT + i * 1e-6, "longitude": LON + i * 1e-6, "accuracy": 5}
            )
            await p.wait_for_timeout(150)
        await p.wait_for_selector("[data-act=save]:not([disabled])", timeout=8000)
        await p.fill("#d_name", "Vườn thử GPS")
        await p.fill("#d_decl", "0.9")
        await p.select_option("#d_doct", "Giấy chứng nhận QSDĐ")
        await p.fill("#d_docn", "CS 999")
        await p.click("[data-act=save]")
        await p.wait_for_selector("button.card:has-text('Vườn thử GPS') .chip.ok")

        await p.click("[data-act=tab][data-v=harv]")
        await p.wait_for_selector("#h_plot")
        await p.select_option("#h_plot", "H1-T3")
        await p.fill("#h_kg", "2500")
        await p.click("[data-act=harv]")
        await p.wait_for_function("document.querySelectorAll('main .card').length === 2")

        await p.click("[data-act=tab][data-v=sell]")
        await p.wait_for_selector("#s_kg")
        await p.uncheck(".s_pl >> nth=0")
        await p.check(".s_pl[value='H1-T3']")
        await p.fill("#s_kg", "1800")
        await p.click("[data-act=ticket]")
        await p.wait_for_selector(".qr svg")
        code = (await p.text_content(".code")).strip()
        assert code.startswith("SV-"), code

        await p.click("[data-act=tab][data-v=harv]")
        await p.wait_for_selector("#h_kg")
        await ctx.set_offline(True)
        await p.fill("#h_kg", "700")
        await p.click("[data-act=harv]")
        await p.wait_for_function("document.querySelector('#net').textContent.includes('chờ gửi 1')")
        await ctx.set_offline(False)
        await p.wait_for_function("document.querySelectorAll('main .card').length === 3", timeout=10000)
        assert not errors, errors
        await ctx.close()

        # agent: receive by code, then act for another household
        ctx, p, errors = await page_for(browser)
        await login(p, "0905555201", "2222")
        await p.click(f"[data-id='{code}']")
        await p.wait_for_selector("#r_kg")
        await p.fill("#r_kg", "1790")
        await p.fill("#r_m", "12.9")
        await p.click("[data-act=receive]")
        await p.wait_for_selector("#toast:has-text('dòng EU')")
        await p.click("[data-act=tab][data-v=assist]")
        await p.click("[data-act=assist][data-id=H3]")
        await p.wait_for_selector(".assist")
        assert not errors, errors
        await ctx.close()

        # exporter: lot passes all 7 groups and exports a valid package
        ctx, p, errors = await page_for(browser)
        await login(p, "0905555301", "3333")
        await p.wait_for_selector(".lotpick")
        for el in await p.query_selector_all(".lotpick"):
            await el.check()
        await p.click("[data-act=mklot]")
        await p.wait_for_selector(".g7")
        assert await p.locator(".g7 div.bad").count() == 0
        await p.click("[data-act=gj]")
        await p.wait_for_selector("#gjtext")
        fc = json.loads(await p.text_content("#gjtext"))
        assert fc["type"] == "FeatureCollection" and len(fc["features"]) == 2
        assert all("ProducerName" not in f["properties"] for f in fc["features"])
        assert not errors, errors
        await ctx.close()
        await browser.close()
    print("e2e: farmer, offline outbox, agent intake, exporter lot and GeoJSON all passed")


if __name__ == "__main__":
    server = start_server()
    try:
        asyncio.run(main())
    finally:
        server.terminate()
