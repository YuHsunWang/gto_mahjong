"""Optional browser regression: PYTHONPATH=. python tests/check_deal_setup_browser.py.

開桌 deals at once. Who deals first and which numbered deal come from the lobby
settings. The server takes `human_seat`: how many seats after the dealer the
player sits. A wrong number deals the player a different seat wind and dealer
bonus than was chosen, so for every dealer this check asserts the human_seat
sent and the winds the table shows. The number is good for one deal; the dealer
stays. A failed deal offers a retry instead of an endless wait, and a hand that
the server still has is resumed, never replaced. With browser storage blocked,
開桌 still deals.

Uses the existing phone checker and installed Playwright; no new dependency.
"""

import json
import subprocess
import sys

from playwright.sync_api import sync_playwright

from scripts.check_phone_layout import ROOT, wait_for_server

# Grid seats in play order from the player (counter-clockwise): 你, 下家, 對家, 上家.
# The dealer is 東 and the winds follow play order from the dealer.
WINDS = {0: "東南西北", 1: "北東南西", 2: "西北東南", 3: "南西北東"}
# The player sits this many seats after the dealer (the old select's values).
HUMAN_SEAT = {0: 0, 1: 3, 2: 2, 3: 1}
SEATS = ("bottom", "right", "top", "left")


def check_failures(page, url):
    """A dead connection keeps the hand and the settings, and says what to do."""
    session = page.evaluate("sessionStorage.getItem('mj-trainer-sid')")
    page.route("**/api/trainer/**", lambda route: route.abort())
    page.reload()
    retry = page.get_by_role("button", name="再試一次")
    retry.wait_for()
    assert page.evaluate("sessionStorage.getItem('mj-trainer-sid')") == session
    page.unroute("**/api/trainer/**")
    retry.click()
    page.locator(".seat--bottom .handrow .tile").first.wait_for(timeout=180000)
    assert page.evaluate("sessionStorage.getItem('mj-trainer-sid')") == session
    # Leaving while a new hand is being dealt must not cover the lobby.
    page.evaluate("sessionStorage.removeItem('mj-trainer-sid')")
    held = []
    page.route("**/api/trainer/new", lambda route: held.append(route))
    page.reload()
    page.get_by_text("載入中…").wait_for()
    page.get_by_role("link", name="‹ 大廳").click()
    page.locator(".lobby").wait_for()
    with page.expect_response("**/api/trainer/new", timeout=180000):
        held[0].continue_()
    page.wait_for_timeout(300)
    assert page.locator(".lobby").count() == 1 and page.locator(".felt").count() == 0
    print("failures: PASS (retry keeps the hand; a late deal stays off the lobby)", flush=True)


BLOCKED = """for (const store of ['localStorage', 'sessionStorage']) {
  Object.defineProperty(window, store, { get() { throw new DOMException('blocked', 'SecurityError'); } });
}"""


def check_blocked_storage(browser, url):
    context = browser.new_context(viewport={"width": 844, "height": 390})
    try:
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.add_init_script(BLOCKED)
        page.goto(url)
        page.locator('.lobby a[href="#/trainer"]').click()
        page.locator(".seat--bottom .handrow .tile").first.wait_for(timeout=60000)
        assert not errors, errors
        print("blocked storage: PASS (開桌 deals)", flush=True)
    finally:
        context.close()


def main():
    url = "http://127.0.0.1:8768"
    process = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "server.api:app", "--host", "127.0.0.1", "--port", "8768"],
        cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        wait_for_server(url, process)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            try:
                check_blocked_storage(browser, url)
                for dealer in range(4):
                    context = browser.new_context(viewport={"width": 844, "height": 390})
                    try:
                        page = context.new_page()
                        errors = []
                        page.on("pageerror", lambda error: errors.append(str(error)))
                        page.goto(url)
                        if dealer:  # 你 is the default, so the plain path stays covered
                            page.get_by_role("button", name="設定", exact=True).click()
                            page.get_by_label("起莊").select_option(str(dealer))
                            page.get_by_label("牌局編號").fill("1x")
                            page.get_by_role("button", name="完成").click()
                        with page.expect_response(lambda r: r.url.endswith("/api/trainer/new"), timeout=180000) as new:
                            page.locator('.lobby a[href="#/trainer"]').click()
                        sent = json.loads(new.value.request.post_data)
                        assert sent["human_seat"] == HUMAN_SEAT[dealer], sent
                        assert sent["seed"] == 1 if dealer else sent["seed"] >= 1, sent
                        assert sent["dealer_streak"] == 0, "a new table starts without a streak"
                        assert new.value.ok and new.value.json()["human_seat"] == HUMAN_SEAT[dealer]
                        page.locator(".seat--bottom .handrow .tile").first.wait_for(timeout=180000)
                        shown = [page.locator(f".seat-wind--{side}").get_attribute("aria-label") for side in SEATS]
                        winds = WINDS[dealer]
                        assert [label.split("，")[1] for label in shown] == [f"{wind}家" for wind in winds], (winds, shown)
                        assert [i for i, label in enumerate(shown) if label.endswith("莊家")] == [dealer], shown
                        assert page.evaluate("sessionStorage.getItem('mj-next-seed')") is None
                        if dealer == 3:
                            check_failures(page, url)
                        assert not errors, errors
                        print(f"dealer={dealer}: PASS winds={winds} human_seat={sent['human_seat']}", flush=True)
                    finally:
                        context.close()
            finally:
                browser.close()
        return 0
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


if __name__ == "__main__":
    raise SystemExit(main())
