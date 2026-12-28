"""Browser check: a discard flies to the river and the other seats play one at a time.

Run from the repo root: PYTHONPATH=. python tests/check_motion_browser.py
It starts its own server.
"""

import subprocess
import sys
import time
import urllib.request

from playwright.sync_api import sync_playwright

PORT = 8767
URL = f"http://127.0.0.1:{PORT}"
LONG = 120_000
# Log every flight: which river the tile lands in, and how far it travelled.
RECORD = """(() => {
  window.flights = [];
  const animate = Element.prototype.animate;
  Element.prototype.animate = function (frames, options) {
    const river = this.closest('.river');
    if (river) {
      const [x, y] = frames[0].transform.match(/-?[\\d.]+(?=px)/g).map(Number);
      window.flights.push({
        river: river.className.match(/river--(\\w+)/)[1], distance: Math.hypot(x, y),
        placed: document.querySelectorAll('.river > .tile').length,
        playable: document.querySelectorAll('.table-hand button').length,
        evidence: document.querySelectorAll('.public-evidence').length,
      });
    }
    return animate.call(this, frames, options);
  };
})()"""


def discard(page):
    page.wait_for_selector(".table-hand button, .callbar button", timeout=LONG)
    while page.locator(".callbar").count():
        page.locator(".callbar button").last.click()  # pass
        page.get_by_text("下一手").click(timeout=LONG)
        page.wait_for_selector(".table-hand button, .callbar button", timeout=LONG)
    tile = page.locator(".table-hand button.drawn, .table-hand button:last-of-type").last
    tile.click()
    tile.click()


def main():
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "server.api:app", "--port", str(PORT), "--log-level", "warning"])
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(URL, timeout=1)
                break
            except OSError:
                time.sleep(.2)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            for motion in ("no-preference", "reduce"):
                context = browser.new_context(viewport={"width": 844, "height": 390}, reduced_motion=motion)
                page = context.new_page()
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.add_init_script(RECORD)
                page.goto(URL)
                # Seed 1: your first discard is claimed, and so is one of theirs.
                page.evaluate("sessionStorage.setItem('mj-next-seed', '1')")
                page.goto(f"{URL}/#/trainer")
                with page.expect_response(lambda response: response.url.endswith("/act"), timeout=LONG) as reply:
                    discard(page)
                page.wait_for_selector(".verdict", timeout=LONG)
                played = reply.value.json()["decision"]["public_evidence"]["events"]
                own = page.evaluate("window.flights.splice(0)")
                page.get_by_text("下一手").click()
                page.wait_for_selector(".table-hand button, .callbar button", timeout=LONG)
                others = page.evaluate("window.flights.splice(0)")
                if motion == "reduce":
                    assert own == others == [], (own, others)
                else:
                    assert [flight["river"] for flight in own] == ["bottom"], own
                    assert own[0]["distance"] > 20, "the tile must start in the hand, not in the river"
                    turns = [event for event in played if event["event_id"] > 1]
                    sides = {1: "right", 2: "top", 3: "left"}
                    assert [flight["river"] for flight in others] == [sides[event["seat"]] for event in turns], others
                    # A claimed tile lies in the river for its own step only.
                    assert [flight["placed"] for flight in others] == [
                        sum(event["retained"] or event is turn for event in played[:turn["event_id"]])
                        for turn in turns], (others, played)
                    assert any(not event["retained"] for event in played), "the seed must cover a claim"
                    assert all(flight["playable"] == 0 for flight in others), "no discarding during the others' turns"
                    # The evidence list covers all these discards, so it would name tiles not thrown yet.
                    assert all(flight["evidence"] == 0 for flight in others), others
                    assert page.locator(".public-evidence").count() == 1, "it is back for the decision"
                    # 跳過 goes straight to the next decision.
                    discard(page)
                    page.wait_for_selector(".verdict", timeout=LONG)
                    page.evaluate("window.flights.splice(0)")
                    page.get_by_text("下一手").click()
                    page.get_by_text("跳過").click()
                    page.wait_for_selector(".table-hand button, .callbar button", timeout=LONG)
                    assert len(page.evaluate("window.flights")) == 1
                assert not errors, errors
                print(f"motion {motion}: PASS", flush=True)
                context.close()
            browser.close()
    finally:
        server.terminate()


if __name__ == "__main__":
    main()
