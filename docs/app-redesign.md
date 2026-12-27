# App redesign: everything happens on the table

Status: approved direction (owner, 2026-11-15). Implemented in three rounds on
branch `feat/app-redesign`, stacked on #117 → #119 → #120.

Mockup (four screens, hard-coded data): https://claude.ai/artifact/LJneR8rCX9rdbyAdtwVG64

## Porcelain studio — palette refresh (2026-11-18)

This owner-approved direction supersedes the dark surface and display-font
specifications below. Geometry, tile artwork, tile pigments and verdict colours
stay unchanged. The table uses matte blue-grey fabric, a visually thin ceramic
rail and soft blue-grey shadows. Headings and body use sans; only seat/wind
marks use serif. Existing CSS token names remain for compatibility.

Palette: page `#F3F5F7`, workspace `#E7EDF1`, felt `#B8CAD5` / `#CCDCE5` /
`#DDE8EE`, rail `#A9BBC8` / `#D4DFE7` / `#A9BBC8`, coaching `#FFFFFF`,
panels `#F8FAFC`, ink/rail ink `#203344`, accent `#B77A08`.
The felt gradient uses the three felt tokens. Gold text uses the darker edge.

WCAG AA corrections for normal text on the darkest felt (`#B8CAD5`):
dim `#465B6B` → `#3E5261`, faint `#526777` → `#425664`,
gold edge `#805400` → `#724A00`, focus `#245D89` → `#205580`.
These are the only approved palette values adjusted for contrast.

## Table styles — round 4 (2026-11-18)

The lobby's `牌桌風格` select sits beside `底台`: 瓷白 (A, default), 茶室
(B), 夜藍 (C), 聯名風 (D). The native select supports keyboard navigation
and fits beside the scheme pills at 390px. `index.html` reads
`mj-table-theme` before loading CSS; invalid or unavailable storage uses A.
Writes are guarded too and restore A if they fail. Switching the root
`data-table-theme` updates existing tiles and all app surfaces immediately.

`style.css` overrides tokens only for B/C/D. Page, felt and rail colours match
the material studies in `TILE_THEMES`; tile faces and backs keep their existing
attribute-selected palettes. B adds the woven texture, D the approved pink
confetti colours. C uses dark panels and light text throughout.

Minimum contrast ratios across each text token's surfaces (gradient endpoints
included), recomputed by `tests/check_theme_switch_browser.py`:

| Theme | Body/accent | Header | Chips | Verdict/score badges | Actions | Result numbers |
|---|---:|---:|---:|---:|---:|---:|
| A | 4.53 | 10.24 | 9.58 | 5.77 | 10.87 | 5.09 |
| B | 4.57 | 10.24 | 7.63 | 5.77 | 10.87 | 4.90 |
| C | 6.44 | 10.24 | 6.96 | 5.77 | 10.87 | 8.44 |
| D | 5.52 | 10.24 | 6.54 | 5.77 | 10.87 | 4.99 |

All text meets 4.5:1 (figures from round 12). Decorative SVG pigments remain the
approved artwork. B uses darker secondary text `#60503e`; C uses `#d0ddf0` secondary
text and light accent/result text.
Verdict colours remain unchanged; their text and the EV leader/tag-chip
backgrounds keep dark pigments independently of C's light body ink.

## Lobby game cards — round 5 (2026-11-18, artwork replaced by round 12)

The owner selected direction 1 from the completed lobby study in `8d90cbb`.
Five sparrow cards and two smaller tool cards replace the tile plaques, with
three columns on desktop and one on phones. `js/lobby.js` owns the migrated
SVGs; the study files are removed. Routes, progress text, focus order and all
three header preferences retain their existing behavior. There was no
last-used state; the old fixed first-mode outline gives way to the selected
study's uniform cards.

## Why

The in-game table already reads as a mahjong table. Every other screen reads as
a web form or a report: the home page is a list of text cards, 開局 is a row of
form fields, the result page and the review rail are stat tiles and bars. The
owner's words: the app "feels far from a mahjong app's format".

The fix is one rule: **every screen is the same wood-framed felt table**. Menus
are tiles on the felt, settings sit on the wooden rail, analysis sits on a dark
panel beside the felt.

This document replaces the layout parts of `docs/frontend-redesign.md` §3 and
§5 where they differ. The honesty rules of that document stay in force:
`net_ev` is the only ranking, an unresolved ranking is never called "best",
colour always has a text partner, and model-scope disclosure stays reachable.

## Design system

Three surfaces, used the same way on every screen:

| Surface | Meaning | Look |
|---|---|---|
| Wood | The table rail. Navigation and settings. | `linear-gradient(#60412a, #3a2515)`, radius 30px, inner top highlight |
| Felt | The game. Tiles, seats, menus made of tiles. | `radial-gradient(ellipse at 50% 30%, #20705f, #124b41 60%, #0c3730)`, inset shadow, radius 18px |
| Lacquer | Analysis and coaching. | `#07231f`, 1px light inner ring, radius 18px |

Page background behind the table: `#0b1f1c`.

Keep the existing tile art (`tiles.js`, `tile-faces.js`), tile colours, verdict
colours (`--q-*`), gold accent `#e0a300`, and fonts (`--serif` for display,
`--sans` for text). Update `--wood` and add tokens for the surfaces above; do
not rename existing tokens that other rules use.

Shared parts:

- **Table shell.** Wood frame around the whole screen. A header on the wood:
  back pill (`‹ 大廳`, min 44px tall), serif screen title, and a right-aligned
  context line. Below 700px the frame thins (padding ≤ 6px, radius ≤ 16px) so
  it does not eat the screen.
- **Primary action.** Gold slab button, serif, with a darker gold bottom edge
  (`box-shadow: 0 5px 0 #8a6400`).
- **Seat plate.** Small dark pill: wind character in serif gold, seat name,
  tile count.
- **Verdict seal.** A 66px rounded square in the verdict colour, serif label,
  rotated −4°. Text is the existing `VERDICT_LABELS` value (or `≈` for an
  unresolved pick). It replaces the pill badge as the headline of a graded
  decision; the pill stays for dense lists.
- **Token.** A 40px round disc with one serif character, for a decision that
  has no tile: `過` (pass), `吃`, `碰`, `槓`.

Rules:

- No chains of middle dots (`A · B · C`) in new copy. Write a short sentence.
- Do not add emoji. Use the drawn tiles and inline SVG.
- Touch targets ≥ 44px. Visible keyboard focus on every control.
- `prefers-reduced-motion` turns off the tile lift.
- Every screen fits 1280, 390 and 320px wide with no sideways page scroll
  (the table itself may scroll inside its own box, as it does today).


### Round 15 (2026-12-27): fewer choices, honest wording

The owner approved this list after a review of every control on the way to the first
decision. It replaces the parts of sections 1 to 3 below that it names.

- **One way to discard.** A tap lifts a tile and a second tap on the same tile plays
  it, in all four modes. The one-tap setting (`mj-onetap`) is gone; a saved value is
  ignored. 攻守 used to answer on the first tap, so it now takes two more taps.
- **開桌 deals at once.** The 開局 screen (section 2) is gone. Who deals first and a
  numbered deal live in 設定 (`js/deal.js`). The dealer is remembered; the number is
  used for one deal and then cleared, so the next table is random again. An unfinished
  hand is resumed instead; a hand whose result has been seen is over, so leaving it
  for the lobby and pressing 開桌 deals a new one (2026-12-28).
- **A failed load says so** and offers 再試一次. A lost connection keeps the hand; only
  a hand the server no longer has is replaced by a new one.
- **殘局 no longer names itself** 進攻題 or 防守題 before the answer. The label comes
  with the review.
- **The lobby cards carry no practice counts.** The table's 近期練習統計 has them.
- **Wording states what the program does.** The evidence rail shows the tile and how
  it was discarded; event numbers moved to the tooltip.

Pictures: `docs/ui-baseline/after/lobby-round-15/`.

### Round 16 (2026-12-27): younger coaches in kimono, and they move

The owner found the round 13 faces and clothes too old. Both coaches are redrawn as
women of about 20 in kimono and hakama: 黃山雀 in cream with golden-shower sprays,
長尾山雀 in pink with plum branches. The owner chose the outfit, the face and the
medium strength of motion from previews. No existing character was copied.

- **The lobby figure is a stack of painted layers**, not a video. Hair, sleeves, sash
  and braid each sway about their own root, the head turns slightly, she breathes and
  blinks. `poseEl` in `js/coach.js` stacks them; `style.css` owns the motion.
- She appears once every layer has loaded, never in pieces. With reduced motion she
  stands still with her eyes open.
- `scripts/export_coach.py` turns the full-size paintings into the served files, crops
  each layer to its paint and writes `js/coach-layers.js`. The paintings themselves
  stay outside the repository.
- The figures share one eye level and one sash level in the lobby. The drop shadow
  is gone, because it would be recomputed on every frame.
- A coach's set, layers included, stays under the 900,000 bytes of round 12.

Pictures: `docs/ui-baseline/after/coach-round-16/`.

## Screens

### 1. 大廳 (home, `main.js`)

- Title `台灣麻將教室` with the 中 crest moves onto the wood header.
- The 底台 toggle (`schemeToggle`) and the `打牌免確認` checkbox move onto the
  wood header, right side. Same behaviour, same storage keys.
- On the felt: heading `今天練哪一種？`, then the five modes as **big tiles**
  (about 104×143px, bone face, two stacked serif characters like a 萬 tile:
  first character ink, second cinnabar): 整場, 單手, 殘局, 攻守, 教學.
  Each tile is a link. Hover and keyboard focus lift the tile 12px.
  整場 carries the gold outline the table uses for the drawn tile.
- Under each tile: one short line saying what the mode is, then the stats line
  from `summary()` (`已答 N，品質 X%`; 攻守 keeps its 正確率 wording) or
  `還沒練過`. The sparkline is dropped.
- Under the tiles: 算台 and 打牌分析 as two pill links, each with a round
  token (台 on cinnabar, 析 on tile blue).
- The long footnote moves into a closed `<details>` on the wood footer,
  summary `分數是怎麼算的`. **Keep the existing disclosure text verbatim**,
  including the legacy-stats sentence; `tests/test_claims.py` guards it.
- Tiles wrap on narrow screens (two or three per row at phone width).

### 2. 開局 (trainer setup, `trainer.js` `setupScreen`)

- Heading on the felt: `這一局誰做莊？`
- A 3×3 grid replaces the `你的座位` select. Four seat buttons sit at top
  (對家), left (上家), right (下家) and bottom (你). Pressing one makes that
  seat the dealer: gold ring, a gold `莊` chip, and the four wind characters
  rotate so the dealer is 東 (counter-clockwise: you → 下家 → 對家 → 上家).
  The buttons carry `aria-pressed`. They submit the same seat value the
  select submits today.
- Centre cell: the deal number. Keep an editable `input#tr-seed` (deterministic
  seeds are a product feature and the browser checks fill it), styled as a
  large number, labelled `這副牌的編號`, plus a `換一副` button that rolls a
  new random seed.
- There is no control for the dealer streak (round 11).
- The 底台 toggle stays reachable on this screen (wood header).
- Primary action keeps its accessible name `開始新局`.
- A row of 16 face-down tiles (`tileBackEl`) along the bottom of the felt,
  decorative (`aria-hidden`).

### 3. 對局與教練 (table + review rail, `feedback.js` `reviewRailEl`)

The table does not change. The rail stops being a dashboard.

Top to bottom on the lacquer panel:

1. Verdict seal + serif title (`第 N 手，你打二筒` when the move number is
   known, else the existing choice text) + one line with the gap to the model
   leader.
2. The ranking banner (`rankingBannerEl`), unchanged in meaning.
3. **Option list**: one row per candidate, best first: small tile, tile name,
   gap to the leader, verdict pill. The chosen row is tinted and says it is
   yours. Rows inside an unresolved top pair show `≈`, never a number that
   implies an order. Use the same thresholds the tile badges use
   (`tileScores` / `verdict_thresholds`).
4. `詳細數字` — a closed `<details>` holding what the rail shows today as
   metric tiles and the 選項格 table (`evTableEl`). Nothing is deleted; it is
   one click away. The 摘要 / 選項格 tabs go.
5. `這次練習的統計` — a closed `<details>` holding `qualitySummaryEl`
   unchanged (issue #118 still decides its formula).
6. `分數是怎麼算的` — a closed `<details>` holding `modelScopeEl`.

The rail is shared by 整場, 單手 and 殘局; all three get the new layout. 攻守
builds its own rail in `attack-defense.js` (its grade is right/wrong per tap,
with no net-EV options), so it gets the lacquer panel but keeps its content.

### 4. 結算與牌譜 (trainer result, `trainer.js` `outcomeScreen` + `handReviewEl`)

Felt:

- Serif headline for the result (`放槍`, `自摸`, `流局`, …) with the player's
  net points beside it, then one sentence saying who won on which tile.
- Winner's hand and melds as today (#120 wrapping stays).
- One sentence for 台數 and the dealer change. Then `再來一局` (primary) and
  `結束`.

Lacquer panel below, titled `這一局的牌譜`:

- One sentence instead of stat tiles, built from `handSummary()`:
  `你做了 15 個決定。13 個排名分得出來，其中 10 個是模型領先或正確，品質
  77%。整局一共少拿 4.30 分。` When nothing is separable the score reads `—`
  as today.
- A legend that is also the tally: one pill per verdict with its count
  (模型領先, 正確, 小失誤, 失誤, ≈ 無法區分).
- **The river**: every graded decision in play order, six per row like a
  discard river. A discard is drawn as its tile. A pass or a call is a token.
  Above each: the move number. Below each: the verdict pill (`≈` for an
  unresolved pick).
- Each move is a `<button>` with a full `aria-label`
  (`第 6 手，你打二筒，失誤`). Pressing it opens that move's full feedback,
  exactly as the #119 rows do, and `‹ 回結果` returns focus to the same move.
  Keep the `data-review` index attribute.
- The grading rule is the #119 one: a pick inside an unresolved top pair is
  left out; every other move counts by the pill the player sees.

## Not in this redesign

- A tile keypad for 算台 and 打牌分析 (they keep typed input; new behaviour,
  not approved). They get the table shell only.
- Any engine, API or grading change. This is front-end only.
- The review rail's quality formula (issue #118).

## Rounds

1. Table shell on every route, 大廳, 開局.
2. 教練 rail.
3. 結算與牌譜.

Each round ends green on:

```
PYTHONPATH=. python -m pytest -m "not slow" -q
PYTHONPATH=. python scripts/check_phone_layout.py
PYTHONPATH=. python tests/check_tile_score_browser.py
PYTHONPATH=. python tests/check_hand_review_browser.py
```

## Side seats — round 6 (2026-11-18)

Exposed sets and six-tile river rows follow each seat's table edge. Claimed
tiles turn sideways in source order; added kongs retain the original pon's
source and stack their fourth tile over its claimed tile. Concealed kongs
keep two covered ends. Phone side lanes use 18×25px meld tiles.

Round 7: larger six-tile rivers interlock around the centre; separate side-seat backs show a light standing-tile edge in every theme.

Round 9, widened 2026-12-27: every phone screen requires landscape; in portrait
the app is inert behind a full-screen rotate prompt. Supported browsers request
fullscreen and landscape lock from a tap and keep both on every screen. The coach follows the felt
below on phones. Only attack-defense retains colored discard-origin bars.
Opponents' concealed kongs show four backs; own kongs retain two visible faces.

## Drawn tiles — round 10 (2026-12-23)

The owner asked for faces in the manner of the familiar Taiwanese and Japanese
mahjong games: pleasant to look at first, and drawn rather than spelled out.
All artwork is original; no game asset is copied. This replaces §4 of
`docs/frontend-redesign.md`.

- **Faces.** Characters use brush outlines (Yuji Boku, SIL OFL 1.1). Dots are
  rosettes, bamboo are jointed canes, the one-bamboo keeps its original bird
  (theme D its sparrow) and the white dragon is a blue frame. Every character is
  equally wide, and so is every full pattern of a suit. Theme palettes are
  unchanged.
- **Body.** The tile never rotates, only its artwork does, so light and
  thickness agree around the table. Your own hand stands; rivers and melds lie
  flat.
- **Tiles are drawn, not spelled.** Running text, buttons, tables and the coach
  use `tileMark()`, which keeps the name for screen readers. This removes the
  tile name column from the rail's option list. `tests/test_tile_names.mjs`
  fails if a lesson spells a tile out.
- **Quiet markers.** Discard-origin bars sit on the pale side of the tile, clear
  of the artwork.
- **Cost.** `tile-faces.js` draws each face once in a hidden sprite; a tile on
  the page is a few `<use>` references. To change the characters, edit `GLYPHS`
  in `scripts/gen_tile_faces.py` and rerun it.

## Table layout and information — round 11 (2026-12-24)

The owner asked for better proportions and placement of the opponents' tiles,
exposed sets at the right hand, no drawn wall, and a screen that carries only
necessary information. This replaces the seat plates, the wall and the hint
texts of earlier rounds.

- **One size.** Every tile outside your own hand has the same width, `--tile-w`.
  `table.js` counts how many tiles the tallest columns need and `style.css`
  divides the available height by it, so a crowded table shrinks as a whole.
- **Exposed sets at each owner's right hand.** Yours lie bottom right, the right
  seat's top right, the facing seat's top left, the left seat's bottom left. A
  called tile still turns sideways to show who discarded it; the discard number
  is in the set's tooltip and accessible name.
- **Rivers surround one centre card.** The card is the table's only label: each
  seat's wind on its own side, 莊 with its streak, 聽 for a declared hand, the
  turn and the tiles left. Opponents are seated by seat number, not by the order
  the server lists them in.
- **Not drawn.** The wall (it never matched the real count), tile counts, seat
  scores, and the press-to-reveal details that held them.
- **One row under the table** says what to do next and holds the buttons. On
  phones it stands on the empty cloth beside the right river, so a decision never
  needs scrolling and no tile is covered.
- **The claimable tile** is ringed in its river; the question names who played it.
- **Coach rail.** Calls and kongs use the same option rows as discards. A tie is
  one sentence, and its measured gap stays in `詳細數字`. The deal number moved to
  `分數是怎麼算的`. Public evidence lists only proven tiles; every other tile stays
  `無法判定`.
- **底台 is chosen before play**, in the lobby or on the trainer's setup screen, and
  holds until you leave. The drills no longer switch it on the table; `分數是怎麼算的`
  names the one in use.
- **The dealer streak is not a setting.** A table starts at 0 and `再來一局` carries
  the streak on. Over 119 discard decisions (400 worlds each, streaks compared in the
  same worlds) the best discard differed from the streak-0 one in 2.5% at 連1 and 7.6%
  at 連3, and playing the streak-0 discard cost 0.01 units on average (95% CI -0.01 to
  0.04 at 連3), so choosing it by hand teaches nothing. It still changes every payment
  to and from the dealer, and the score uses it.

## Tea-garden classroom and two coaches — round 12 (2026-12-25)

The owner asked for an anime look throughout, with a coach based on Taiwan's yellow
tit (黃山雀, *Machlolophus holsti*) and a second based on the long-tailed tit. This
round replaces the lobby artwork of round 5, the sparrow coach, and the page
surfaces around the felt. The felt, the tiles, the verdict colours and every number
stay as they were.

- **One room.** The hillside veranda is the backdrop in all four table styles: open
  in the lobby, dimmed behind every other screen. The header is always night blue
  with a brass edge. The table style changes the felt, the tiles and the paper.
- **Two coaches, one choice.** The player picks a coach in the lobby (`mj-coach`,
  黃山雀 by default). The choice changes her pictures and her lines, never a score;
  `tests/check_coach_browser.py` grades every mode once, replays the same responses
  for the other coach and requires the rest of the rail to be identical. Names and
  lines live only in `js/coach.js`.
- **She stays off the table.** She appears in the lobby, on the lesson index, beside
  a verdict and on the result screen, never while a tile is being chosen. An
  unresolved pick gets the thinking face, so she never praises or scolds a tie.
- **The commentary stands to the right of the table**, and on phones from 800px wide
  too once an answer is graded, so the table and its explanation are read together.
  A long review scrolls inside its own panel. Narrower phones keep it under the table.
- **The result screen** puts the coach, the winning hand and the next step in one
  band; the replay below keeps its controls in one row and numbers its timeline.
- **Motion** is short and never delays input: a card lifts 3px (160ms), her picture
  and new river marks fade in (140ms, 150ms), the result underline draws (200ms).
  Reduced-motion settings turn each of them off.
- **Artwork.** `server/static/assets/anime/` holds original paintings made for this
  project with an image model: `veranda.webp`, `cassia.webp`, and per coach a lobby
  pose (layered since round 16) and six expressions. No game's artwork was copied. One coach's set must stay
  under 900,000 bytes.

### Round 13 (2026-12-26): livelier coaches

The owner asked for the same two women with the clarity and acting of VTuber
illustration in general. No existing performer or character was a reference.
Expressions now act with the whole face and a hand, so they differ at 96px, and each
coach has one signature piece: a brass three-feather clasp, a black feather clip.
The owner found the long-tailed tit's double-roll collar strange; it is now a fitted
turtleneck. The lobby column crops the sides of the 1:2 pose, so above the waist
everything stays between 14% and 86% of its width. Before and after:
`docs/ui-baseline/after/coach-round-13/`.

### Round 14 (2026-12-26): the table hall

The owner chose this layout from three sketches; it replaces the card grid of round 12.

- The coach stands in the middle with her line. 整場 and its 開桌 button are on her
  left, the three short drills on her right, and 教學, 算台, 打牌分析 and 換教練 in a
  dock below. Upright phones stack the same parts in the same order.
- The header keeps one button, 設定. Its dialog holds the stake, the table style, the
  one-tap discard and the note on how scores are computed. 換教練 opens the picker.
- Both are native modal dialogs: Esc, the back gesture, a tap outside or the button
  closes them and focus returns to the opener. Changing the stake refreshes the
  practice counts in place, so the dialog stays open.
- Routes, statistics and stored settings are unchanged.

Pictures: `docs/ui-baseline/after/lobby-round-14/`.
