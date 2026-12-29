"""胡／過 (#136): the trainer offers the human's ron, and both answers advance.

Run: PYTHONPATH=. python tests/check_win_choice_browser.py
Seed 42 reaches a ron on the dealer's 7th choice with the discards below. The
sessions are advanced in-process (grading every discard over HTTP takes
minutes), then the page resumes each one at the ron choice. Seed 46 reaches an
offered 大明槓 the same way: a taken one stops for a grade, with the widest rows
the review rail has to hold, only when it is settled; one not taken has no row.
"""

import threading
import time

import uvicorn
from playwright.sync_api import sync_playwright

from scripts.check_phone_layout import ROOT
from server import api
from taimahjong import quiz, trainer
from taimahjong.analysis import AnalysisContext
from taimahjong.trainer import TrainerCallDecision, TrainerDecision, TrainerWinDecision, play_trainer

SEED = 42
DISCARDS = (11, 14, 27, 29)  # calls are passed
KONG_SEED = 46  # discarding every drawn tile
VIEWPORTS = ((1280, 900), (844, 390))
PHONES = ((844, 390), (932, 430), (667, 375))
PORT = 8776
SHOTS = ROOT / ".shots"


def store_session(session_id):
    generator = play_trainer(SEED)
    item, discards = next(generator), list(DISCARDS)
    while not isinstance(item, TrainerWinDecision):
        item = generator.send(discards.pop(0) if isinstance(item, TrainerDecision) else None)
    api._store_session(session_id, api._TrainerSession(SEED, 0, 0, generator, item, AnalysisContext()))


def store_kong_session(session_id):
    generator = play_trainer(KONG_SEED)
    item = next(generator)
    while not (isinstance(item, TrainerCallDecision) and any(option.kind == "kong" for option in item.options)):
        item = generator.send(item.position.drawn_tile if isinstance(item, TrainerDecision) else None)
    api._store_session(session_id, api._TrainerSession(KONG_SEED, 0, 0, generator, item, AnalysisContext()))


# Rows whose own text or tiles reach past their inner edge, or past the rail.
ROW_PROBLEMS = """() => {
  const rail = document.querySelector('.review-rail').getBoundingClientRect();
  return [...document.querySelectorAll('.review-rail .option-row')].flatMap((row) => {
    const edge = Math.min(row.getBoundingClientRect().right - parseFloat(getComputedStyle(row).paddingRight), rail.right);
    return [...row.children].filter((part) => part.getBoundingClientRect().right > edge + .5)
      .map((part) => `${row.textContent}: ${part.className} +${(part.getBoundingClientRect().right - edge).toFixed(1)}px`);
  });
}"""


def check_kong(browser, url, answer, kong_ev=None):
    # Only the page's behaviour is checked: the budgets are cut and the kong's
    # value is given, far below every other answer or, at None, unsettled.
    quiz.EV_SIMS = quiz.REFINE_SIMS = quiz.ESCALATE_SIMS = trainer.OPEN_KONG_OTHER_SIMS = 2
    trainer._open_kong_estimate = lambda *_args: (0.0, 1e6) if kong_ev is None else (kong_ev, 0.0)
    session_id = f"kong-{answer}-{kong_ev}"
    store_kong_session(session_id)
    page = browser.new_page(viewport={"width": 844, "height": 390})
    try:
        page.goto(url + "/#/lobby")
        page.evaluate("sid => sessionStorage.setItem('mj-trainer-sid', sid)", session_id)
        page.goto(url + "/#/trainer")
        page.reload()
        page.locator(".callbar").wait_for(timeout=60000)
        page.locator(".callbar .call-btn", has_text=answer).click()
        if answer == "大明槓" and kong_ev is None:
            page.locator(".callbar").wait_for(state="detached", timeout=60000)
            page.locator(".hand-hint, .callbar, .outcome").first.wait_for(timeout=60000)
            assert page.get_by_role("button", name="下一手 ▶").count() == 0, "an unsettled 大明槓 stopped the game"
            assert page.locator(".ranking-banner").count() == 0
            print("大明槓 unsettled: PASS (goes straight on)", flush=True)
            return
        page.locator(".review-rail .option-row").first.wait_for(timeout=60000)
        rows = page.locator(".review-rail .option-list").inner_text()
        assert ("大明槓" in rows) == (answer == "大明槓"), rows
        for width, height in PHONES:
            page.set_viewport_size({"width": width, "height": height})
            problems = page.evaluate(ROW_PROBLEMS)
            page.screenshot(path=str(SHOTS / f"kong-rows-{'taken' if answer == '大明槓' else 'passed'}-{width}.png"))
            assert not problems, (width, height, problems)
        print(f"{answer} on a 大明槓 offer: PASS (graded, rows inside the rail on phones)", flush=True)
    finally:
        page.close()


def check(browser, url, take, width, height):
    session_id = f"win-{take}-{width}"
    store_session(session_id)
    page = browser.new_page(viewport={"width": width, "height": height})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    try:
        page.goto(url + "/#/lobby")
        page.evaluate("sid => sessionStorage.setItem('mj-trainer-sid', sid)", session_id)
        page.goto(url + "/#/trainer")
        page.reload()
        win = page.get_by_role("button", name="胡", exact=True)
        win.wait_for(timeout=60000)
        assert "打出" in page.locator(".callbar p").text_content()
        assert "不能胡這張" in page.locator(".callbar-note").text_content()
        # The tile on offer is lit in exactly one river: the discarder's.
        assert page.locator(".table-core .offered").count() == 1
        note = page.locator(".callbar-note").bounding_box()
        assert 0 <= note["x"] and note["x"] + note["width"] <= width, note
        assert note["y"] + note["height"] <= height, note
        for button in (win, page.get_by_role("button", name="過", exact=True)):
            box = button.bounding_box()
            assert box and 0 <= box["x"] and box["x"] + box["width"] <= width and box["y"] + box["height"] <= height, box
            assert box["width"] >= 44 and box["height"] >= 44, f"too small to tap: {box}"
        page.screenshot(path=str(SHOTS / f"win-choice-{width}.png"), full_page=True)
        if take:
            win.click()
            page.locator(".headline", has_text="胡牌").wait_for(timeout=60000)
        else:
            page.get_by_role("button", name="過", exact=True).click()
            win.wait_for(state="detached", timeout=60000)
            page.locator(".hand-hint, .callbar").first.wait_for(timeout=60000)
            assert page.get_by_role("button", name="下一手 ▶").count() == 0, "胡／過 is not graded"
        page.screenshot(path=str(SHOTS / f"win-choice-{'win' if take else 'pass'}-after-{width}.png"), full_page=True)
        assert not errors, errors
        print(f"{'胡' if take else '過'} {width}x{height}: PASS", flush=True)
    finally:
        page.close()


def check_leave(browser, url):
    """The next turns are shown without a feedback screen, so their reply must not
    draw the table over the lobby once the player has left."""
    session_id = "win-leave"
    store_session(session_id)
    page = browser.new_page(viewport={"width": 844, "height": 390})
    held = []
    try:
        page.goto(url + "/#/lobby")
        page.evaluate("sid => sessionStorage.setItem('mj-trainer-sid', sid)", session_id)
        page.goto(url + "/#/trainer")
        page.reload()
        page.route("**/act", lambda route: held.append(route))
        page.get_by_role("button", name="過", exact=True).click(timeout=60000)
        page.locator(".computing").wait_for(state="attached", timeout=60000)
        page.get_by_role("link", name="‹ 大廳").click()
        page.locator(".lobby-card").first.wait_for(timeout=60000)
        with page.expect_response("**/act", timeout=60000):
            held[0].continue_()
        page.wait_for_timeout(300)
        assert page.locator(".lobby-card").count() and page.locator(".felt").count() == 0, "drawn over the lobby"
        print("過, then leave: PASS", flush=True)
    finally:
        page.close()


def main():
    SHOTS.mkdir(exist_ok=True)
    server = uvicorn.Server(uvicorn.Config(api.app, host="127.0.0.1", port=PORT, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.05)
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            try:
                for take in (True, False):
                    for width, height in VIEWPORTS:
                        check(browser, f"http://127.0.0.1:{PORT}", take, width, height)
                check_leave(browser, f"http://127.0.0.1:{PORT}")
                check_kong(browser, f"http://127.0.0.1:{PORT}", "過")
                check_kong(browser, f"http://127.0.0.1:{PORT}", "大明槓", kong_ev=-50.0)
                check_kong(browser, f"http://127.0.0.1:{PORT}", "大明槓")
            finally:
                browser.close()
        print("Win choice: PASS (胡 and 過 at desktop and phone landscape)", flush=True)
    finally:
        server.should_exit = True
        thread.join(timeout=5)


if __name__ == "__main__":
    main()
