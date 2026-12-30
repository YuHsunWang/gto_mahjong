"""The coach follows the verdict, and choosing the other coach changes no score.

Run: PYTHONPATH=. python tests/check_coach_browser.py
Every mode with a verdict is graded once, then replayed with identical API responses for
the other coach: outside her picture, the two rails must be equal. A third replay with
no coach at all must read the same, so a coach line added for both cannot slip through.
"""

import subprocess
import sys

from playwright.sync_api import sync_playwright

from scripts.check_phone_layout import ROOT, start_trainer, wait_for_server

SHOTS = ROOT / ".shots"
COACHES = ("yellow-tit", "long-tailed-tit")
VIEWPORTS = ((1280, 900), (844, 390), (667, 375))
# The set one player downloads: the layered lobby pose and six expressions.
SET_BUDGET = 900_000

COMPONENTS = """async () => {
  const {reviewRailEl} = await import('/js/feedback.js');
  const {COACHES, setCoach, withCoach} = await import('/js/coach.js');
  const session = {hands: 1, decisions: 1, counts: {best: 0, good: 1, inaccuracy: 0, mistake: 0},
    qualityScore: 100, unresolved: 0, legacy: 0, avgLossPerHand: 0};
  // [verdict, ranking state, chosen tile, expected face]; tiles 1 and 2 are the top pair.
  const cases = [
    ['best', 'clear', 1, 'best'], ['good', 'clear', 3, 'good'],
    ['inaccuracy', 'clear', 3, 'inaccuracy'], ['mistake', 'clear', 3, 'mistake'],
    [null, 'clear', 3, 'thinking'],
    ...['uncertain', 'marginal'].flatMap(state => [
      ['best', state, 1, 'thinking'], ['good', state, 2, 'thinking'], ['mistake', state, 3, 'mistake']]),
  ];
  let checked = 0;
  for (const coach of COACHES) {
    setCoach(coach.id);
    for (const [verdict, state, tile, face] of cases) {
      const grade = {verdict, marginal: false, ev_delta: .25, ranking_state: state,
        chosen: {discard: tile}, top1_vs_top2: {top_discard: 1, runner_up_discard: 2}};
      const rail = reviewRailEl({grade, session, chosenTile: tile, choiceText: '你打 二萬'});
      const portraits = rail.querySelectorAll('.coach-portrait');
      const what = JSON.stringify({coach: coach.id, verdict, state, tile});
      if (portraits.length !== 1) throw Error('expected one coach: ' + what);
      if (portraits[0].dataset.expression !== face) throw Error('wrong face: ' + what + portraits[0].dataset.expression);
      if (portraits[0].getAttribute('src') !== `assets/anime/${coach.id}/${face}.webp`) throw Error('wrong picture: ' + what);
      if (portraits[0].getAttribute('alt') !== '') throw Error('decorative portrait is announced');
      checked += 1;
    }
    for (const verdict of [undefined, '', 'unresolved']) {
      const el = withCoach(document.createElement('p'), verdict);
      if (el.querySelector('img').dataset.expression !== 'thinking') throw Error('missing-verdict fallback');
      checked += 1;
    }
  }
  return checked;
}"""

LAYOUT = """() => {
  const issues = [];
  const portraits = [...document.querySelectorAll('.coach-verdict > .coach-portrait')];
  if (portraits.length !== 1) return ['expected one coach, got ' + portraits.length];
  const [portrait] = portraits;
  const box = portrait.getBoundingClientRect();
  const verdict = portrait.parentElement.getBoundingClientRect();
  if (!portrait.complete || !portrait.naturalWidth) issues.push('picture did not load');
  if (!box.width || !portrait.checkVisibility()) issues.push('hidden coach');
  if (box.left < verdict.left - .5 || box.right > verdict.right + .5) issues.push('coach leaves her panel');
  for (const node of portrait.parentElement.querySelectorAll('.text, .delta, .badge')) {
    const r = node.getBoundingClientRect();
    if (!r.width) continue;
    if (r.left < box.right - .5) issues.push('coach covers ' + node.className);
    if (r.right > verdict.right + .5) issues.push('text leaves the panel: ' + node.className);
  }
  if (document.documentElement.scrollWidth > innerWidth) issues.push('horizontal overflow');
  return issues;
}"""

SCORES = """() => {
  const rail = document.querySelector('.review-rail').cloneNode(true);
  rail.querySelectorAll('.coach-portrait').forEach(node => node.remove());
  return rail.innerHTML + [...document.querySelectorAll('.tile-score')].map(node => node.outerHTML).join('');
}"""


def exercise(page, url, mode):
    if mode == "trainer":
        start_trainer(page, url)
    else:
        page.goto(f"{url}/#/{mode}")
    tiles = page.locator(".seat--bottom .handrow button.tile")
    tiles.first.wait_for(timeout=180000)
    # She stays out of the way until the tile is down.
    assert page.locator(".coach-portrait").count() == 0, f"{mode}: coach shown before the answer"
    tiles.first.dblclick()
    page.locator(".current-decision .verdict").wait_for(timeout=180000)


def expected_face(mode, responses):
    payload = next(body for url, body in responses.items() if url.endswith(("/grade", "/act")))
    grade = payload.get("grade", payload.get("feedback"))
    chosen = grade.get("chosen_tile", grade.get("chosen", {}).get("discard"))
    pair = grade.get("top1_vs_top2") or {}
    tied = grade.get("ranking_state", "clear") != "clear" and chosen in (
        pair.get("top_discard"), pair.get("runner_up_discard"))
    return "thinking" if tied else grade["verdict"]


def check_mode(browser, url, mode):
    responses, errors, rails = {}, [], {}

    def capture(response):
        if "/api/" in response.url:
            responses[response.url] = response.json()

    for coach in (*COACHES, None):
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        context.add_init_script(
            "Math.random = () => 0;"
            f"localStorage.setItem('mj-coach', '{coach or COACHES[0]}');")
        page = context.new_page()
        page.on("pageerror", lambda error: errors.append(str(error)))
        if coach == COACHES[0]:
            page.on("response", capture)
        else:
            page.route("**/api/**", lambda route: route.fulfill(json=responses[route.request.url]))
        if coach is None:
            # Isolate the decoration without mixing modules from different app versions.
            page.route("**/js/coach.js", lambda route: route.fulfill(
                content_type="text/javascript",
                body="export * from './coach.js?original'; export const withCoach = el => el;"))
        try:
            exercise(page, url, mode)
            portrait = page.locator(".coach-portrait")
            if coach is None:
                assert portrait.count() == 0, mode
                assert page.locator(".review-rail").text_content() == copy, f"{mode}: coach changed feedback copy"
                continue
            if coach == COACHES[0]:
                copy = page.locator(".review-rail").text_content()
            face = expected_face(mode, responses)
            assert portrait.get_attribute("src") == f"assets/anime/{coach}/{face}.webp", (mode, coach, face)
            rails[coach] = page.evaluate(SCORES)
            page.wait_for_load_state("networkidle")
            for theme in "ABCD":
                page.evaluate("theme => document.documentElement.dataset.tableTheme = theme", theme)
                for width, height in VIEWPORTS:
                    page.set_viewport_size({"width": width, "height": height})
                    problems = page.evaluate(LAYOUT)
                    assert not problems, (mode, coach, theme, width, problems)
            page.screenshot(path=str(SHOTS / f"coach-{coach}-{mode}.png"), full_page=True)
        finally:
            context.close()
    assert rails[COACHES[0]] == rails[COACHES[1]], f"{mode}: the choice of coach changed the feedback"
    assert not errors, errors
    print(f"{mode}: PASS ({face}; same feedback for both coaches; 24 theme/viewport views)", flush=True)


def check_pose(pose, coach):
    """Every layer has loaded; an unloaded one leaves a hole in her."""
    pose.wait_for()
    assert pose.count() == 1 and pose.get_attribute("data-coach") == coach
    assert pose.locator("img").evaluate_all("imgs => imgs.length > 8 && imgs.every(img => img.naturalWidth > 0)")


def check_motion(browser, url):
    """She moves by default, and stands still with open eyes when motion is reduced."""
    running = """el => el.getAnimations({subtree: true}).filter(a => a.playState === 'running').length"""
    for preference in ("no-preference", "reduce"):
        page = browser.new_page(viewport={"width": 1280, "height": 900}, reduced_motion=preference)
        try:
            page.goto(url)
            pose = page.locator(".teacher > .coach-pose.ready")
            check_pose(pose, "yellow-tit")
            page.wait_for_timeout(300)
            moving = pose.evaluate(running)
            assert (moving > 8) if preference == "no-preference" else (moving == 0), (preference, moving)
            if preference == "reduce":
                assert pose.locator('[data-layer="eyes-closed"]').evaluate("el => getComputedStyle(el).opacity") == "0"
        finally:
            page.close()
    print("Motion: PASS (layers sway; reduced motion stands still, eyes open)", flush=True)


def check_clear_view(browser, url):
    """Nothing in the lobby covers her, and she covers nothing a player taps."""
    overlaps = """() => {
      const her = [...document.querySelectorAll('.teacher .coach-pose img')].map(el => el.getBoundingClientRect());
      return [...document.querySelectorAll('.lobby-card, .lobby-dock > *')].filter(el => {
        const box = el.getBoundingClientRect();
        return her.some(r => r.left < box.right && r.right > box.left && r.top < box.bottom && r.bottom > box.top);
      }).map(el => el.textContent);
    }"""
    for width, height in ((740, 360), (844, 390), (932, 430), (1280, 720), (1920, 950)):
        for coach in COACHES:
            context = browser.new_context(viewport={"width": width, "height": height})
            context.add_init_script(f"localStorage.setItem('mj-coach', '{coach}');")
            page = context.new_page()
            try:
                page.goto(url)
                check_pose(page.locator(".teacher > .coach-pose.ready"), coach)
                assert page.evaluate(overlaps) == [], (width, height, coach)
                assert page.evaluate("document.documentElement.scrollHeight <= innerHeight"), (width, height)
                page.wait_for_timeout(300)  # past her fade-in
                page.screenshot(path=str(SHOTS / f"lobby-{coach}-{width}.png"))
            finally:
                context.close()
    # On an upright tablet she stands in the middle of the strip above the cards.
    for width, height in ((768, 1024),):
        for coach in COACHES:
            context = browser.new_context(viewport={"width": width, "height": height})
            context.add_init_script(f"localStorage.setItem('mj-coach', '{coach}');")
            page = context.new_page()
            try:
                page.goto(url)
                pose = page.locator(".teacher > .coach-pose.ready")
                check_pose(pose, coach)
                box, strip = pose.bounding_box(), page.locator(".teacher").bounding_box()
                assert abs(box["x"] + box["width"] / 2 - width / 2) < 1, (width, coach, box)
                assert box["x"] >= 0 and box["y"] >= strip["y"], (width, coach, box, strip)
                page.wait_for_timeout(300)  # past her fade-in
                page.screenshot(path=str(SHOTS / f"lobby-{coach}-upright-{width}.png"))
            finally:
                context.close()
    print("Clear view: PASS (both coaches, 5 landscape sizes and an upright tablet)", flush=True)


def check_picker(browser, url):
    """The lobby choice is a real radio group, survives a reload, and never needs storage."""
    context = browser.new_context(viewport={"width": 1280, "height": 900})
    page = context.new_page()
    try:
        page.goto(url)
        opener = page.get_by_role("button", name="換教練", exact=True)
        opener.click()
        group = page.get_by_role("group", name="選一位教練")
        first, second = (group.get_by_role("radio", name=name) for name in ("黃山雀", "長尾山雀"))
        pose = page.locator(".teacher > .coach-pose.ready")
        assert first.is_checked()
        first.focus()
        page.keyboard.press("ArrowRight")
        assert second.is_checked()
        check_pose(pose, "long-tailed-tit")
        assert second.evaluate(
            "el => parseFloat(getComputedStyle(el.closest('label')).outlineWidth) >= 2"), "no focus ring"
        page.keyboard.press("Escape")
        assert not group.is_visible()
        page.reload()
        opener.click()
        assert second.is_checked()
        check_pose(pose, "long-tailed-tit")
        page.evaluate("localStorage.setItem('mj-coach', 'nobody')")
        page.goto(url)
        page.reload()
        opener.click()
        assert first.is_checked()

        blocked = context.new_page()
        errors = []
        blocked.on("pageerror", lambda error: errors.append(str(error)))
        blocked.add_init_script("Storage.prototype.getItem = Storage.prototype.setItem = () => { throw Error('blocked'); };")
        blocked.goto(url)
        blocked.get_by_role("button", name="換教練", exact=True).click()
        assert blocked.get_by_role("radio", name="黃山雀").is_checked()
        blocked.locator(".coach-picker label").nth(1).click()
        check_pose(blocked.locator(".teacher > .coach-pose.ready"), "long-tailed-tit")
        assert not errors, errors
        print("Picker: PASS (keyboard, reload, unknown id, blocked storage)", flush=True)
    finally:
        context.close()


def check_assets():
    faces = {"greeting", "best", "good", "inaccuracy", "mistake", "thinking"}
    for coach in COACHES:
        files = list((ROOT / "server/static/assets/anime" / coach).rglob("*.webp"))
        assert {path.stem for path in files if path.parent.name == coach} == faces, (coach, files)
        size = sum(path.stat().st_size for path in files)
        assert size <= SET_BUDGET, (coach, size)
        print(f"Assets {coach}: PASS ({size:,} bytes)", flush=True)


def main():
    SHOTS.mkdir(exist_ok=True)
    check_assets()
    url = "http://127.0.0.1:8770"
    process = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "server.api:app", "--host", "127.0.0.1", "--port", "8770"],
        cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        wait_for_server(url, process)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            try:
                page = browser.new_page()
                page.goto(url)
                print(f"Components: PASS ({page.evaluate(COMPONENTS)} verdict/coach cases)", flush=True)
                page.close()
                check_picker(browser, url)
                check_motion(browser, url)
                check_clear_view(browser, url)
                for mode in ("quiz", "trainer", "endgame"):
                    check_mode(browser, url, mode)
            finally:
                browser.close()
        print("Coach: PASS", flush=True)
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


if __name__ == "__main__":
    main()
