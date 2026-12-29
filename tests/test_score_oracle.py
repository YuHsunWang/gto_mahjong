"""The score is the core of the app: check it against a second implementation.

`score_oracle` was written from the house table alone and imports nothing from
`taimahjong`. Each test draws random cases and demands exact agreement, so a
change to the tai table, the payments or the turn order fails here unless the
oracle is changed on purpose as well.
"""

import random
from collections import Counter
from dataclasses import replace

import pytest
import score_oracle as oracle

from taimahjong import ev, trainer
from taimahjong.analysis import AnalysisContext
from taimahjong.config import GameConfig
from taimahjong.danger import OpponentView, kong_tiles, meld_tiles
from taimahjong.ev import WinValueContext, ev_rank
from taimahjong.scoring import SCHEME_3_1, SCHEME_5_2, WinContext, score_hand
from taimahjong.selfplay import Player, _settle_ron_winners, _settlement
from taimahjong.trainer import (
    TrainerCallDecision,
    TrainerDecision,
    TrainerKongDecision,
    TrainerOutcome,
    TrainerWinDecision,
    play_trainer,
)
from taimahjong.ukeire import discard_analysis

SCHEMES = (SCHEME_3_1, SCHEME_5_2)
RUNS = [suit * 9 + rank for suit in range(3) for rank in range(7)]


def sizes(fast, nightly):
    """(cases, seed): a quick sample on every push, a larger one every night."""
    return pytest.mark.parametrize("cases, seed", [(fast, 1), pytest.param(nightly, 2, marks=pytest.mark.slow)])


def random_win(rng):
    """A legal complete hand, biased so that every scoring pattern turns up."""
    style = rng.choice(["any", "any", "suit", "suit+honours", "triplets", "honours", "winds", "dragons", "runs", "packed"])
    suit = rng.randrange(3)
    honours = list(oracle.WINDS + oracle.DRAGONS)
    triplets, runs = list(range(34)), RUNS
    if style in ("suit", "suit+honours", "packed"):
        triplets = list(range(suit * 9, suit * 9 + 9)) + (honours if style == "suit+honours" else [])
        runs = [run for run in RUNS if run // 9 == suit]
    if style == "honours":
        triplets = honours
    run_share = {"triplets": 0, "honours": 0, "runs": 1}.get(style, 0.5)
    while True:
        sets = []
        if style == "winds":
            sets = [("T", wind) for wind in rng.sample(oracle.WINDS, rng.choice((3, 3, 4)))]
        if style == "dragons":
            sets = [("T", dragon) for dragon in rng.sample(oracle.DRAGONS, rng.choice((2, 3)))]
        while len(sets) < 5:
            sets.append(("R", rng.choice(runs)) if rng.random() < run_share else ("T", rng.choice(triplets)))
        pair = rng.choice(honours if style in ("winds", "dragons") and rng.random() < 0.6 else triplets)
        rng.shuffle(sets)
        opened = rng.choice((0, 0, 0, 1, 2, 3, 4, 5))
        concealed, melds, kongs = [0] * 34, [], []
        concealed[pair] = 2
        for slot, (kind, first) in enumerate(sets):
            tiles = (first,) * 3 if kind == "T" else (first, first + 1, first + 2)
            if kind == "T" and rng.random() < 0.15:
                kongs.append((first, slot >= opened))
            elif slot < opened:
                melds.append(tiles)
            else:
                for tile in tiles:
                    concealed[tile] += 1
        if max(oracle.owned(concealed, melds, kongs)) <= 4:
            return concealed, melds, kongs


@sizes(3000, 20000)
def test_tai_of_random_winning_hands(cases, seed):
    rng, seen = random.Random(seed), Counter()
    for _ in range(cases):
        concealed, melds, kongs = random_win(rng)
        win = rng.choice([tile for tile in range(34) if concealed[tile]])
        tsumo, dealer = rng.random() < 0.5, rng.random() < 0.4
        streak = rng.randrange(9) if dealer else 0
        exposed = len(melds) + sum(not hidden for _, hidden in kongs)
        first_turn = tsumo and not exposed and rng.random() < 0.05
        flags = dict(
            declared=rng.random() < 0.1,
            seat_wind=rng.choice(oracle.WINDS),
            round_wind=rng.choice(oracle.WINDS),
            last=rng.random() < 0.1,
            bloom=tsumo and rng.random() < 0.1,
            robbed=not tsumo and rng.random() < 0.1,
            heavenly=first_turn and dealer,
            earthly=first_turn and not dealer,
        )
        context = WinContext(
            winning_tile=win, self_draw=tsumo, dealer=dealer, dealer_streak=streak, exposed_melds=exposed,
            migi_declared=flags["declared"], seat_wind=flags["seat_wind"], round_wind=flags["round_wind"],
            last_tile=flags["last"], kong_bloom=flags["bloom"], robbed_kong=flags["robbed"],
            heavenly=flags["heavenly"], earthly=flags["earthly"],
        )
        result = score_hand(concealed, melds, context, kongs)
        expected = oracle.tai(concealed, melds, kongs, win, tsumo=tsumo, dealer=dealer, streak=streak, **flags)
        assert result.total_tai == expected, (concealed, melds, kongs, context, result.items)
        seen.update(name for name, _ in result.items)
    names = " ".join(seen)
    for pattern in ("平胡", "碰碰胡", "清一色", "混一色", "字一色", "小三元", "大三元", "小四喜", "大四喜", "三暗刻",
                    "四暗刻", "五暗刻", "獨聽", "門清", "自摸", "全求人", "海底", "河底", "槓上開花", "搶槓", "天胡", "地胡"):
        assert pattern in names, f"the sample never produced {pattern}"


@sizes(1200, 10000)
def test_four_seat_payments(cases, seed):
    rng, seen = random.Random(seed), Counter()
    for _ in range(cases):
        concealed, melds, kongs = random_win(rng)
        win = rng.choice([tile for tile in range(34) if concealed[tile]])
        winner, streak, scheme = rng.randrange(4), rng.randrange(9), rng.choice(SCHEMES)
        kind = rng.choice(("ron", "tsumo"))
        payer = rng.choice([seat for seat in range(4) if seat != winner]) if kind == "ron" else None
        declared = not melds and not kongs and rng.random() < 0.3
        left = rng.choice((0, 0, 5, None))
        bloom, robbed = kind == "tsumo" and rng.random() < 0.2, kind == "ron" and rng.random() < 0.2
        players = [Player("attack") for _ in range(4)]
        players[winner] = Player("attack", melds=list(melds), kongs=list(kongs), declared_at=0 if declared else None)
        if kind == "ron":
            paid, _ = _settle_ron_winners((winner,), payer, players, {winner: tuple(concealed)}, win, streak, scheme,
                                          robbed_kong=robbed, wall_remaining=left)
        else:
            paid, _ = _settlement(kind, winner, payer, players, tuple(concealed), win, streak, scheme,
                                  kong_bloom=bloom, robbed_kong=robbed, wall_remaining=left)
        seats = [oracle.Seat((), players[seat].melds, players[seat].kongs, seat == winner and declared) for seat in range(4)]
        expected = oracle.payoff(seats, winner, concealed, win, kind, payer, streak, scheme.base_units, scheme.tai_units,
                                 left == 0 and not robbed, bloom=bloom, robbed=robbed)
        assert list(paid) == expected, (kind, winner, payer, streak, scheme)
        assert sum(paid) == 0
        seen[kind, "dealer" if winner == 0 else "from dealer" if payer in (0, None) else "others"] += 1
    assert len(seen) == 5, seen


def near_hand(rng, stock, ready):
    """Take a hand one tile short of winning from `stock`, or one tile further away."""
    while True:
        concealed, melds, kongs = random_win(rng)
        if kongs:
            continue
        concealed[rng.choice([tile for tile in range(34) if concealed[tile]])] -= 1
        used = oracle.owned(concealed, melds, ())
        if any(used[tile] > stock[tile] for tile in range(34)):
            continue
        for tile in range(34):
            stock[tile] -= used[tile]
        if not ready:
            away = rng.choice([tile for tile in range(34) if concealed[tile]])
            new = rng.choice([tile for tile in range(34) if stock[tile]])
            for tile, step in ((away, -1), (new, 1)):
                concealed[tile] += step
                stock[tile] -= step
        return concealed, melds


def lonely_first(hand, remaining, declared_melds):
    """A fixed discard rule for both sides. Its quality is not under test."""
    def alone(tile):
        if hand[tile] != 1:
            return False
        return tile >= 27 or not (tile % 9 and hand[tile - 1] or tile % 9 < 8 and hand[tile + 1])
    held = [tile for tile in range(34) if hand[tile]]
    return ([tile for tile in held if alone(tile)] or held)[-1]


@sizes(60, 600)
def test_discard_ev_is_the_mean_over_every_draw_order(cases, seed):
    """With all hands known and 1-4 tiles left, the EV has an exact answer."""
    rng, signs, done = random.Random(seed), Counter(), 0
    while done < cases:
        stock, seats = [4] * 34, []
        for _ in range(4):
            hand, melds = near_hand(rng, stock, ready=rng.random() < 0.67)
            seats.append(oracle.Seat(hand, melds, declared=not melds and rng.random() < 0.25))
        actor = rng.randrange(4)
        left = [tile for tile in range(34) for _ in range(stock[tile])]
        rng.shuffle(left)
        useful = {tile for seat in seats for tile in oracle.waits(list(seat.hand), seat.melds, seat.kongs)}
        left.sort(key=lambda tile: tile not in useful or rng.random() < 0.5)
        drawn, wall = left.pop(rng.randrange(len(left))), left[:rng.choice((1, 2, 3, 4))]
        hand = list(seats[actor].hand)
        hand[drawn] += 1
        if seats[actor].declared or oracle.wins(hand, seats[actor].need):
            continue
        seats[actor] = oracle.Seat(hand, seats[actor].melds)
        streak, scheme = rng.choice((0, 1, 3, 8)), rng.choice(SCHEMES)
        visible = [0] * 34
        for seat in seats:
            for meld in seat.melds:
                for tile in meld:
                    visible[tile] += 1
        rows = ev_rank(
            tuple(hand), [OpponentView([], list(seats[(actor + step) % 4].melds), None) for step in (1, 2, 3)],
            tuple(visible), len(seats[actor].melds), turns=1, sims=24, seed=1,
            context_template=WinValueContext(
                WinContext(winning_tile=0, seat_wind=27 + actor, dealer=actor == 0, dealer_streak=streak if actor == 0 else 0),
                seats[actor].melds, wall_remaining=len(wall), opening_live_draw=False),
            scheme=scheme, exhaustive=True, discard_policy=lonely_first, rollout_wall=wall,
            rollout_players=[Player("attack", list(seat.hand), melds=list(seat.melds), declared_at=0 if seat.declared else None)
                             for seat in seats],
            acting_seat=actor, next_seat=(actor + 1) % 4, dealer_streak=streak)
        for row in rows:
            if not row.is_fold:
                exact = oracle.expected(seats, wall, actor, (actor + 1) % 4, row.discard, lonely_first, streak,
                                        scheme.base_units, scheme.tai_units)[actor]
                assert row.net_ev == pytest.approx(exact, abs=1e-9), (seats[actor].hand, wall, row.discard, streak, scheme)
                signs[(exact > 0) - (exact < 0)] += 1
        done += 1
    assert min(signs[1], signs[0], signs[-1]) > 0, signs


def next_hand(game, item, rng, call_rate, kong_rate):
    """Play one trainer decision: the production discard, or a random answer to an offer."""
    if isinstance(item, TrainerDecision):
        spot = item.position
        remaining = tuple(4 - count for count in spot.visible_counts)
        return game.send(ev._production_discard_policy(spot.hand, remaining, len(spot.own_melds) + len(spot.own_kongs)))
    if isinstance(item, TrainerWinDecision):
        return game.send(True)  # finish the hand, so its score is checked
    rate = kong_rate if isinstance(item, TrainerKongDecision) else call_rate
    return game.send(rng.randrange(len(item.options)) if rng.random() < rate else None)


@sizes(25, 150)
def test_finished_trainer_hands(cases, seed):
    """Every hand that ends in the trainer is a legal win, scored and paid correctly."""
    rng, ends = random.Random(seed), Counter()
    for number in range(cases):
        human, streak = rng.randrange(4), rng.choice((0, 0, 1, 2, 5))
        config = GameConfig.from_id(rng.choice(("3-1", "5-2")))
        game = play_trainer(seed * 1_000_003 + number, human_seat=human, dealer_streak=streak, analysis=AnalysisContext(config))
        item = next(game)
        while not isinstance(item, TrainerOutcome):
            item = next_hand(game, item, rng, call_rate=0.35, kong_rate=0.8)
        ends[item.outcome] += 1
        if item.outcome == "draw":
            assert item.point_delta == 0
            continue
        names = " ".join(name for name, _ in item.score.items)
        melds = tuple(tuple(meld_tiles(meld)) for meld in item.winner_melds)
        kongs = tuple(tuple(kong_tiles(kong)) for kong in item.winner_kongs)
        assert oracle.wins(item.winner_hand, 5 - len(melds) - len(kongs))
        assert max(oracle.owned(item.winner_hand, melds, kongs)) <= 4
        expected = oracle.tai(
            item.winner_hand, melds, kongs, item.winning_tile, tsumo=item.outcome == "tsumo", dealer=item.winner == 0,
            streak=streak if item.winner == 0 else 0, declared="宣告聽牌" in names, seat_wind=27 + item.winner, round_wind=27,
            last="海底" in names or "河底" in names, bloom="槓上開花" in names, robbed="搶槓" in names,
            heavenly="天胡" in names, earthly="地胡" in names)
        scheme = config.scheme
        assert item.score.total_tai == expected, (number, names)
        assert item.winner_value == scheme.value(expected)
        paid = oracle.settle(item.outcome, item.winner, item.discarder, expected, streak, scheme.base_units, scheme.tai_units)
        assert item.point_delta == paid[human], (number, item.outcome, item.winner, item.discarder, streak)
    assert ends["ron"] and ends["tsumo"], ends


class KnownWorld:
    """One fully known deal: the real hands of a trainer game and one draw order."""

    def __init__(self, seats, actor, wall, seed, streak, scheme):
        self.seats, self.actor, self.wall, self.seed, self.streak = seats, actor, wall, seed, streak
        self.unit = (scheme.base_units, scheme.tai_units)

    def engine_worlds(self, hand, seen, views, turns, template, seed, sims, calibration, **_):
        """Stand in for `ev._production_worlds`: a single world with nothing hidden."""
        players = [Player("attack", list(seat.hand), melds=list(seat.melds), kongs=list(seat.kongs),
                          declared_at=0 if seat.declared else None) for seat in self.seats]
        own = template if isinstance(template, WinValueContext) else None
        players[self.actor] = Player("attack", list(hand), melds=list(own.melds) if own else [], kongs=list(own.kongs) if own else [])
        wall = tuple(self.wall[:template.wall_remaining])
        world = ev._TrialWorld(tuple(players), wall, terminal_seed=self.seed, wall_remaining=len(wall))
        return [world] * sims, self.actor, (self.actor + 1) % 4, self.streak, (None,) * 4

    def play(self, seats, wall, first, discard, last=False):
        """The oracle's result when the wall is drawn in the order the engine's seed gives."""
        draw, left = random.Random(self.seed), sorted(wall)
        order = [left.pop(draw.randrange(len(left))) for _ in wall]
        return oracle.play(seats, order, self.actor, first, discard, ev._production_discard_policy, self.streak, *self.unit, last)[self.actor]

    def with_own(self, hand, melds, kongs):
        seats = list(self.seats)
        seats[self.actor] = oracle.Seat(hand, melds, kongs)
        return seats

    def best_discard(self, seats, wall, last=False):
        hand = seats[self.actor].hand
        return max(self.play(seats, wall, (self.actor + 1) % 4, tile, last) for tile in range(34) if hand[tile])

    def after_kong(self, hand, melds, kongs, public, bloom):
        """Mean over every unseen replacement tile. The kong also uses up one live tile.

        After a 大明槓 (no bloom) the trainer plays the discard that leaves the
        lowest shanten and most improving copies; after its own kongs, the best."""
        if not self.wall:
            return 0.0
        wall, total = self.wall[:-1], 0.0
        unseen = [max(0, 4 - hand[tile] - public[tile]) for tile in range(34)]
        for tile in range(34):
            if unseen[tile]:
                drawn = list(hand)
                drawn[tile] += 1
                seats = self.with_own(drawn, melds, kongs)
                if oracle.wins(drawn, seats[self.actor].need):
                    value = oracle.payoff(seats, self.actor, drawn, tile, "tsumo", None, self.streak, *self.unit,
                                          bloom and not wall, bloom=bloom)[self.actor]
                elif bloom:
                    value = self.best_discard(seats, wall)
                else:
                    pick = discard_analysis(drawn, len(melds) + len(kongs), public)[0].discard
                    value = self.play(seats, wall, (self.actor + 1) % 4, pick)
                total += unseen[tile] * value
        return total / sum(unseen)

    def robbed(self, tile):
        """What the human pays if somebody wins on the tile added to a pon, else None."""
        for step in (1, 2, 3):
            thief = (self.actor + step) % 4
            hand = list(self.seats[thief].hand)
            hand[tile] += 1
            if hand[tile] <= 4 and oracle.wins(hand, self.seats[thief].need):
                return oracle.payoff(self.seats, thief, hand, tile, "ron", self.actor, self.streak, *self.unit, False, robbed=True)[self.actor]
        return None


def priced_actions(decision, world, wanted):
    """Yield (name, engine EV, exact value) for each wanted action of one decision."""
    spot, actor = decision.position, world.actor
    own = world.seats[actor]
    args = (1, 1, SCHEME_3_1 if world.unit == (3, 1) else SCHEME_5_2, None, None)
    hand, public = list(spot.hand), list(spot.public_counts)
    if isinstance(decision, TrainerCallDecision):
        if wanted("pass"):
            yield "pass", trainer._pass_ev(decision, *args), world.play(world.seats, world.wall, (decision.discarder + 1) % 4, None)
        for option in decision.options:
            left = list(hand)
            if option.kind == "kong" and wanted("open kong"):
                tile = option.meld[0]
                left[tile] -= 3
                public[tile] += 3
                exact = world.after_kong(left, own.melds, own.kongs + ((tile, False),), public, bloom=False)
                yield "open kong", trainer._refine_option(decision, option, None, *args), exact
            elif option.kind != "kong" and wanted("pon or chi"):
                for tile in option.consumed:
                    left[tile] -= 1
                _, pick = trainer._option_rank(decision, option, *args)
                seats = world.with_own(left, own.melds + (tuple(option.meld),), own.kongs)
                yield "pon or chi", trainer._refine_option(decision, option, pick, *args), world.best_discard(seats, world.wall)
        return
    if wanted("no kong"):
        last = spot.opening_live_draw and not world.wall
        yield "no kong", trainer._kong_pass_ev(decision, *args), world.best_discard(world.seats, world.wall, last)
    for option in decision.options:
        name, tile, used = f"{option.kind} kong", option.tile, 4 if option.kind == "concealed" else 1
        if not wanted(name):
            continue
        left, shown = list(hand), list(public)
        left[tile] -= used
        shown[tile] += used
        hidden = option.kind == "concealed"
        melds = own.melds if hidden else tuple(meld for meld in own.melds if meld != (tile,) * 3)
        exact = None if hidden else world.robbed(tile)
        if exact is None:
            exact = world.after_kong(left, melds, own.kongs + ((tile, hidden),), shown, bloom=True)
        yield name, trainer._kong_option_ev(decision, option, *args), exact


@sizes(12, 48)
def test_action_ev_in_a_known_world(cases, seed, monkeypatch):
    """Passing, calling and every kong are worth what playing the deal out pays."""
    rng, done, number = random.Random(seed), Counter(), 0
    quota = {"pass": cases, "pon or chi": cases, "no kong": cases // 4,
             "open kong": cases // 4, "concealed kong": cases // 4, "added kong": cases // 4}
    monkeypatch.setattr(trainer, "ev_rank", lambda *args, **kwargs: ev_rank(*args, **{**kwargs, "exhaustive": True}))
    # The separate fold entry is not compared, and it rejects a fifth copy of a replacement tile.
    monkeypatch.setattr(ev, "_fold_choice", lambda hand, *_, **__: next(tile for tile in range(34) if hand[tile]))
    while any(done[name] < count for name, count in quota.items()):
        number += 1
        assert number < 60 * cases, f"not enough offers: {done}"
        human, streak, scheme = rng.randrange(4), rng.choice((0, 0, 1, 3)), rng.choice(SCHEMES)
        game = play_trainer(seed * 1_000_003 + number, human_seat=human, dealer_streak=streak)
        item = next(game)
        while not isinstance(item, TrainerOutcome):
            # A ron offer has no estimated value to compare; next_hand takes it.
            if not isinstance(item, (TrainerDecision, TrainerWinDecision)):
                table = game.gi_frame.f_locals  # the real hidden hands and the real wall
                seats = [oracle.Seat(player.hand, [tuple(meld_tiles(meld)) for meld in player.melds],
                                     [tuple(kong_tiles(kong)) for kong in player.kongs], player.declared) for player in table["players"]]
                wall = list(table["wall"])
                rng.shuffle(wall)
                on_kong = isinstance(item, TrainerKongDecision)
                if on_kong or any(option.kind == "kong" for option in item.options):
                    # The replacement may be any unseen tile, so leave a copy of each outside this fixed wall.
                    own = oracle.owned(seats[human].hand, seats[human].melds, seats[human].kongs)
                    wall = [tile for tile in wall if own[tile] + wall.count(tile) < 4]
                    # Short walls keep the kong sums affordable and make draws and last tiles common.
                    wall = wall[:rng.choice((0, 1, 2, 5, 9) if on_kong else (5, 9, 12))]
                world = KnownWorld(seats, human, wall, rng.randrange(2**60), streak, scheme)
                monkeypatch.setattr(ev, "_production_worlds", world.engine_worlds)
                spot = replace(item.position, wall_remaining=len(wall), draws_remaining=max(1, len(wall) // 4))
                for name, engine, exact in priced_actions(replace(item, position=spot), world, lambda name: done[name] < quota[name]):
                    assert engine == pytest.approx(exact, abs=1e-9), (name, number, human, streak, scheme, len(wall))
                    done[name] += 1
            item = next_hand(game, item, rng, call_rate=0.3, kong_rate=0.5)
