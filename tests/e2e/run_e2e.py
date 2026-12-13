"""Browser test of the whole chain, in Chromium, against a freshly seeded server.

    pip install playwright && playwright install chromium
    python tests/e2e/run_e2e.py                 # E2E_SHOTS=dir also saves screenshots

Covers: farmer GPS point capture (simulated readings), harvest, sale ticket with QR, an offline write that is
queued and sent when signal returns, the farmer's data download and a correction request; agent intake by
ticket code and consent recorded on behalf of a household with a paper form number; exporter purchase lot
with all 7 groups, processing batch, export shipment, GeoJSON package recorded as a transfer abroad, DDS
reference, shipping, and answering the farmer's request.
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
SHOTS = os.environ.get("E2E_SHOTS")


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
        viewport={"width": 400, "height": 860},
        geolocation=geo,
        permissions=["geolocation"] if geo else [],
        accept_downloads=True,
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


async def tab(page, name: str) -> None:
    await page.click(f"[data-act=tab][data-v={name}]")


async def shot(page, name: str) -> None:
    if SHOTS:
        Path(SHOTS).mkdir(parents=True, exist_ok=True)
        await page.screenshot(path=str(Path(SHOTS) / f"{name}.png"), full_page=True)


async def no_sideways_scroll(page) -> None:
    wide = await page.evaluate("document.documentElement.scrollWidth > document.documentElement.clientWidth")
    assert not wide, "page scrolls sideways at 400 px"


async def toast_has(page, text: str) -> None:
    await page.wait_for_selector(f"#toast:has-text('{text}')", timeout=8000)


async def main() -> None:
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()

        # login page shows the privacy notice before anyone signs in
        ctx, p, errors = await page_for(browser)
        await p.goto(BASE + "/")
        await p.click("details.notice summary")
        await p.wait_for_selector("details.notice h3:has-text('Về vị trí')")
        await ctx.close()

        # farmer: GPS point, harvest, sale ticket, offline write, own data and a request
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

        await tab(p, "harv")
        await p.wait_for_selector("#h_plot")
        await p.select_option("#h_plot", "H1-T3")
        await p.fill("#h_kg", "2500")
        await p.click("[data-act=harv]")
        await p.wait_for_function("document.querySelectorAll('main .card').length === 2")

        await tab(p, "sell")
        await p.wait_for_selector("#s_kg")
        await p.uncheck(".s_pl >> nth=0")
        await p.check(".s_pl[value='H1-T3']")
        await p.fill("#s_kg", "1800")
        await p.click("[data-act=ticket]")
        await p.wait_for_selector(".qr svg")
        code = (await p.text_content(".code")).strip()
        assert code.startswith("SV-"), code

        await tab(p, "harv")
        await p.wait_for_selector("#h_kg")
        await ctx.set_offline(True)
        await p.fill("#h_kg", "700")
        await p.click("[data-act=harv]")
        await p.wait_for_function("document.querySelector('#net').textContent.includes('chờ gửi 1')")
        await ctx.set_offline(False)
        await p.wait_for_function("document.querySelectorAll('main .card').length === 3", timeout=10000)

        await tab(p, "me")
        await p.wait_for_selector("#cstate:has-text('Đang đồng ý')")
        async with p.expect_download() as dl:
            await p.click("[data-act=export]")
        data = json.loads(Path(await (await dl.value).path()).read_text())
        assert data["household"]["id"] == "H1" and len(data["plots"]) == 3, data["plots"]
        await p.wait_for_selector(".card:has-text('Xem, tải dữ liệu')")  # the download is logged as a request
        await p.select_option("#rq_kind", "correct")
        await p.fill("#rq_detail", "Diện tích Rẫy suối là 1,0 ha")
        await p.click("[data-act=request]")
        await toast_has(p, "Đã gửi yêu cầu")
        await p.wait_for_selector(".card:has-text('Sửa dữ liệu') .chip.warn")
        await no_sideways_scroll(p)
        await shot(p, "farmer-profile")
        await p.click("[data-act=logout]")
        await p.wait_for_selector("#l_phone")
        left = await p.evaluate("Object.keys(localStorage).filter((k) => k.startsWith('sv_cache:')).length")
        assert left == 0, "logout left cached personal data on the phone"
        assert not errors, errors
        await ctx.close()

        # agent: receive by code, then record consent for a household from its signed paper form
        ctx, p, errors = await page_for(browser)
        await login(p, "0905555201", "2222")
        await p.click(f"[data-id='{code}']")
        await p.wait_for_selector("#r_kg")
        await p.fill("#r_kg", "1790")
        await p.fill("#r_m", "12.9")
        await p.click("[data-act=receive]")
        await toast_has(p, "dòng EU")
        await tab(p, "assist")
        await p.click("[data-act=assist][data-id=H3]")
        await p.wait_for_selector(".assist")
        await tab(p, "me")
        await p.wait_for_selector("#c_ref")
        await p.click("[data-act=consent][data-v='1']")
        await toast_has(p, "số phiếu giấy")
        await p.fill("#c_ref", "PG-0042")
        await p.click("[data-act=consent][data-v='1']")
        await toast_has(p, "Đã ghi nhận đồng ý")
        assert not errors, errors
        await ctx.close()

        # exporter: purchase lot → processing batch → export shipment → package, DDS, shipped → requests
        ctx, p, errors = await page_for(browser)
        await login(p, "0905555301", "3333")
        await p.wait_for_selector(".lotpick")
        for el in await p.query_selector_all(".lotpick"):
            await el.check()
        await p.click("[data-act=mklot]")
        await p.wait_for_selector(".g7")
        assert await p.locator(".g7 div.bad").count() == 0
        await p.click("[data-act=toproc]")
        await p.wait_for_selector(".bl_lot:checked")
        assert await p.input_value("#b_in") == "10740"
        await p.fill("#b_by", "500")
        await p.fill(".o_kg >> nth=0", "6000")
        await p.click("[data-act=addout]")  # the typed values must survive the re-render
        assert await p.input_value(".o_kg >> nth=0") == "6000"
        await p.fill(".o_kg >> nth=1", "4100")
        await p.fill(".o_grade >> nth=2", "R1 S16")
        await p.fill(".o_kg >> nth=2", "50")
        await p.wait_for_selector("#psum:has-text('99,2%')")
        await no_sideways_scroll(p)
        await shot(p, "exporter-processing")
        await p.click("[data-act=mkbatch]")
        await toast_has(p, "Đã tạo CB-001")

        await tab(p, "ship")
        await p.wait_for_selector("#x_contract")
        await p.fill("#x_contract", "HD-2026-118")
        await p.fill("#x_name", "Kaffee Import GmbH (mẫu)")
        await p.fill("#x_addr", "Musterstraße 1, 20457 Hamburg")
        await p.fill("#x_email", "eudr@example.com")
        await p.select_option("#x_country", "DE")
        await p.fill("#x_cont", "TGHU 123456-7")
        await p.fill(".x_item >> nth=0", "6000")
        await p.click("[data-act=mkship]")
        await p.wait_for_selector(".g7")
        assert await p.locator(".g7 div.bad").count() == 0
        await p.click("[data-act=gj]")
        await p.wait_for_selector("#gjtext")
        fc = json.loads(await p.text_content("#gjtext"))
        assert fc["type"] == "FeatureCollection" and len(fc["features"]) == 2
        assert all(
            set(f["properties"]) <= {"ProducerCountry", "ProductionPlace", "Area"} for f in fc["features"]
        )
        await p.fill("#dds_ref", "26DEXXXXXX1234")
        await p.fill("#dds_ver", "AB12CD34")
        await p.click("[data-act=dds]")
        await toast_has(p, "Đã lưu mã DDS")
        async with p.expect_download() as dl:
            await p.click("[data-act=dossier]")
        dossier = json.loads(Path(await (await dl.value).path()).read_text())
        assert dossier["ready"] and dossier["dds"]["reference"] == "26DEXXXXXX1234"
        await p.click("[data-act=shipit]")
        await p.wait_for_selector(".chip.ok:has-text('Đã xuất')")
        await p.wait_for_selector(".card:has-text('PN-0001')")  # trace back to purchase receipts
        await no_sideways_scroll(p)
        await shot(p, "exporter-shipment")

        await tab(p, "data")
        await p.wait_for_selector(".req:has-text('Sửa dữ liệu')")
        await p.wait_for_selector(".card:has-text('Kaffee Import GmbH')")
        await p.fill(".req:has-text('Sửa dữ liệu') .rq_note", "Đã sửa diện tích Rẫy suối thành 1,0 ha")
        await p.click(".req:has-text('Sửa dữ liệu') [data-act=rqdone]")
        await toast_has(p, "Đã sửa diện tích")
        await no_sideways_scroll(p)
        await shot(p, "exporter-data")
        assert not errors, errors
        await ctx.close()
        await browser.close()
    print(
        "e2e: farmer (GPS, offline outbox, data download, request, logout clears cache), agent intake and "
        "paper consent, exporter lot → batch → shipment → GeoJSON transfer → DDS → shipped → request: all passed"
    )


if __name__ == "__main__":
    server = start_server()
    try:
        asyncio.run(main())
    finally:
        server.terminate()
