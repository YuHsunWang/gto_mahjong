"""An independent Taiwanese 16-tile scorer, settlement and small-wall game.

Written from the house table only; it imports nothing from taimahjong, so an
agreement with the engine is evidence and not a tautology.
Tiles: 0-8 man, 9-17 dots, 18-26 bamboo, 27-30 winds ESWN, 31-33 dragons.
"""
from functools import lru_cache
from itertools import permutations

WINDS, DRAGONS = (27, 28, 29, 30), (31, 32, 33)


@lru_cache(maxsize=400_000)
def splits(counts, need):
    """Every way to split `counts` into one pair and `need` sets, as frozen
    (pair, ((kind, first), ...)) with sets sorted."""
    found = set()
    for pair in range(34):
        if counts[pair] >= 2:
            left = list(counts)
            left[pair] -= 2
            for sets in _sets(tuple(left), need):
                found.add((pair, sets))
    return tuple(found)


@lru_cache(maxsize=400_000)
def _sets(counts, need):
    if need == 0:
        return ((),) if not any(counts) else ()
    # Use the highest tile: it is the top of a run or part of a triplet.
    top = max((t for t in range(34) if counts[t]), default=None)
    if top is None:
        return ()
    out = set()
    if counts[top] >= 3:
        left = list(counts)
        left[top] -= 3
        out.update(tuple(sorted(rest + (("T", top),))) for rest in _sets(tuple(left), need - 1))
    if top < 27 and top % 9 >= 2 and counts[top - 1] and counts[top - 2]:
        left = list(counts)
        for t in (top, top - 1, top - 2):
            left[t] -= 1
        out.update(tuple(sorted(rest + (("R", top - 2),))) for rest in _sets(tuple(left), need - 1))
    return tuple(out)


def wins(counts, need):
    return sum(counts) == 3 * need + 2 and bool(splits(tuple(counts), need))


def owned(concealed, melds, kongs):
    have = list(concealed)
    for meld in melds:
        for t in meld:
            have[t] += 1
    for t, _ in kongs:
        have[t] += 4
    return have


def waits(before, melds, kongs):
    need, have = 5 - len(melds) - len(kongs), owned(before, melds, kongs)
    out = []
    for t in range(34):
        if have[t] < 4:
            after = list(before)
            after[t] += 1
            if wins(after, need):
                out.append(t)
    return out


def tai(concealed, melds, kongs, win, *, tsumo, dealer, streak=0, declared=False, seat_wind=None,
        round_wind=None, bloom=False, robbed=False, last=False, heavenly=False, earthly=False):
    """Total tai. `concealed` includes the winning tile."""
    concealed = tuple(concealed)
    need = 5 - len(melds) - len(kongs)
    before = list(concealed)
    before[win] -= 1
    single = len(waits(before, melds, kongs)) == 1
    hidden_kongs = [t for t, hidden in kongs if hidden]
    open_kongs = [t for t, hidden in kongs if not hidden]
    menqing = not melds and not open_kongs

    flat = (16 if heavenly else 0) + (8 if earthly else 0) + (8 if declared else 0)
    flat += (1 + 2 * streak if dealer else 0) + (1 if menqing else 0) + (1 if tsumo else 0)
    flat += (1 if last else 0) + (1 if bloom else 0) + (1 if robbed else 0) + (1 if single else 0)
    if menqing and tsumo:
        flat += 1  # 門清自摸 is 3 in all
    if len(melds) + len(open_kongs) == 5 and not tsumo:
        flat += 1  # 全求人 is 2 in all: its wait is always single

    everything = owned(concealed, melds, kongs)
    suits = {t // 9 for t in range(27) if everything[t]}
    honours = any(everything[27:])
    if not suits:
        flat += 16
    elif len(suits) == 1:
        flat += 4 if honours else 8

    open_sets = [("T", m[0]) if m[0] == m[1] else ("R", min(m)) for m in melds]
    best = None
    for pair, sets in splits(concealed, need):
        # Say explicitly which part of the hand the winning tile completed.
        homes = [None] if pair == win else []
        homes += [s for s in set(sets) if (s[0] == "T" and s[1] == win) or (s[0] == "R" and s[1] <= win <= s[1] + 2)]
        for home in homes:
            score = flat
            hidden = sum(1 for s in sets if s[0] == "T") + len(hidden_kongs)
            if home is not None and home[0] == "T" and not tsumo:
                hidden -= 1
            score += {3: 2, 4: 5, 5: 8}.get(hidden, 0)
            every = list(sets) + open_sets + [("T", t) for t in hidden_kongs + open_kongs]
            triplets = {t for kind, t in every if kind == "T"}
            if not triplets and pair < 27 and not single and not tsumo:
                score += 2
            if len(triplets) == 5:
                score += 4
            dragons = len(triplets & set(DRAGONS))
            score += 8 if dragons == 3 else 4 if dragons == 2 and pair in DRAGONS else dragons
            winds = len(triplets & set(WINDS))
            if winds == 4:
                score += 16
            elif winds == 3 and pair in WINDS:
                score += 8
            else:
                score += (round_wind in triplets) + (seat_wind in triplets)
            best = score if best is None else max(best, score)
    assert best is not None, "not a winning hand"
    return best


def settle(kind, winner, payer, hand_tai, streak, base, unit):
    """Four seat payments. `hand_tai` already holds a winning dealer's own tai;
    otherwise the dealer (seat 0) pays 1 + 2*streak tai more than the others."""
    pay = [0, 0, 0, 0]
    for seat in range(4):
        if seat == winner or (kind == "ron" and seat != payer):
            continue
        extra = 1 + 2 * streak if seat == 0 and winner != 0 else 0
        amount = base + unit * (hand_tai + extra)
        pay[seat] -= amount
        pay[winner] += amount
    return pay


class Seat:
    def __init__(self, hand, melds=(), kongs=(), declared=False):
        self.hand, self.melds, self.kongs, self.declared = tuple(hand), tuple(melds), tuple(kongs), declared

    @property
    def need(self):
        return 5 - len(self.melds) - len(self.kongs)


def payoff(seats, seat, hand, win, kind, payer, streak, base, unit, last, **more):
    s = seats[seat]
    value = tai(hand, s.melds, s.kongs, win, tsumo=kind == "tsumo", dealer=seat == 0, streak=streak if seat == 0 else 0,
                declared=s.declared, seat_wind=27 + seat, round_wind=27, last=last, **more)
    return settle(kind, seat, payer, value, streak, base, unit)


def play(seats, order, actor, first, discard, policy, streak, base, unit, opening_last=False):
    """One fixed draw order, no calls: nearest ron first, then the next draw."""
    hands = [list(s.hand) for s in seats]

    def ron(thrower, tile, last):
        for step in (1, 2, 3):
            seat = (thrower + step) % 4
            after = list(hands[seat])
            after[tile] += 1
            if after[tile] <= 4 and wins(after, seats[seat].need):
                return payoff(seats, seat, after, tile, "ron", thrower, streak, base, unit, last)
        return None

    if discard is not None:
        hands[actor][discard] -= 1
        result = ron(actor, discard, opening_last)
        if result:
            return result
    turn, left = first, list(order)
    while left:
        tile = left.pop(0)
        hands[turn][tile] += 1
        if wins(hands[turn], seats[turn].need):
            return payoff(seats, turn, hands[turn], tile, "tsumo", None, streak, base, unit, not left)
        rest = [0] * 34
        for t in left:
            rest[t] += 1
        throw = tile if seats[turn].declared else policy(tuple(hands[turn]), tuple(rest), 5 - seats[turn].need)
        hands[turn][throw] -= 1
        result = ron(turn, throw, not left)
        if result:
            return result
        turn = (turn + 1) % 4
    return [0, 0, 0, 0]


def expected(seats, wall, actor, first, discard, policy, streak, base, unit):
    """Exact mean payments over every order of a small wall."""
    orders = list(permutations(wall))
    total = [0.0] * 4
    for order in orders:
        for seat, amount in enumerate(play(seats, order, actor, first, discard, policy, streak, base, unit)):
            total[seat] += amount
    return [x / len(orders) for x in total]
