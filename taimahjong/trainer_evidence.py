"""Read-only trainer public discard prefix, captured at real transitions only.

Not a replay store or a pass/call-rule interpretation. No diagnostic true state.
"""
from dataclasses import asdict, dataclass, replace
from uuid import uuid4


@dataclass(frozen=True)
class PublicDiscard:
    event_id: int
    seat: int
    tile: int
    origin: str
    discard_number: int
    declared: bool
    retained: bool = True


@dataclass(frozen=True)
class TrainerPublicEvidence:
    scope: str
    cutoff: int
    events: tuple[PublicDiscard, ...]
    complete: bool = True
    source_order_missing_seats: tuple[int, ...] = ()


class TrainerPublicCapture:
    """One hand's private builder; snapshots never share mutable state."""

    def __init__(self):
        self.scope = uuid4().hex
        self.events = []

    def discard(self, seat, tile, origin, discard_number, declared):
        self.events.append(PublicDiscard(
            len(self.events) + 1, seat, tile, origin, discard_number, declared,
        ))

    def claimed(self):
        # Claims resolve only the immediately preceding actual discard.
        self.events[-1] = replace(self.events[-1], retained=False)

    def snapshot(self):
        return TrainerPublicEvidence(self.scope, len(self.events), tuple(self.events))


def _complete_source(source, position):
    if not isinstance(source, TrainerPublicEvidence) or source.complete is not True or not source.scope:
        return False
    if type(source.cutoff) is not int or source.cutoff != len(source.events):
        return False
    per_seat = [[] for _ in range(4)]
    for number, event in enumerate(source.events, 1):
        if not isinstance(event, PublicDiscard) or event.event_id != number:
            return False
        if type(event.seat) is not int or event.seat not in range(4):
            return False
        if type(event.tile) is not int or event.tile not in range(34):
            return False
        if event.origin not in ('tedashi', 'tsumogiri') or type(event.retained) is not bool or type(event.declared) is not bool:
            return False
        seat_events = per_seat[event.seat]
        if event.discard_number != len(seat_events) + 1:
            return False
        # Migi locks the hand and bars calls on the declarer's discards.
        if event.declared and not event.retained:
            return False
        if seat_events and seat_events[-1].declared and (
            not event.declared or event.origin != 'tsumogiri'
        ):
            return False
        seat_events.append(event)
    for seat, river, declared_at in [(o.seat, o.river, o.declared_at) for o in position.opponents]:
        events = per_seat[seat]
        retained = [e for e in events if e.retained]
        if [(e.tile, e.origin) for e in retained] != [(e.tile, e.origin) for e in river]:
            return False
        declaration = next((e for e in events if e.declared), None)
        if declaration is None:
            if declared_at is not None:
                return False
        elif not declaration.retained or declared_at != retained.index(declaration):
            return False
    own_retained = [e for e in per_seat[position.seat] if e.retained]
    return [(e.tile, e.origin) for e in own_retained] == [(e.tile, e.origin) for e in position.own_river]


def evidence_payload(source, position):
    """Only typed engine snapshots are accepted; old/manual data abstains.

    This helper is not an ingestion API. Trust is the server-owned generator;
    consistency checks fail closed if its captured prefix is incomplete.
    """
    complete = _complete_source(source, position)
    # An observation mask limits a validated capture. It cannot repair a broken prefix.
    missing = source.source_order_missing_seats if complete else ()
    visible = [e for e in source.events if e.seat not in missing] if complete else []
    payload = {
        'source': 'trainer_public_v1',
        'scope': source.scope if complete else None,
        'cutoff': source.cutoff if complete else None,
        'complete': complete and not missing,
        'events': [asdict(event) for event in visible],
        'opponents': [],
    }
    if missing:
        payload['complete_seats'] = [o.seat for o in position.opponents if o.seat not in missing]
    for opponent in position.opponents:
        events = [e for e in visible if e.seat == opponent.seat]
        declaration = next((e.event_id for e in events if e.declared), None)
        candidates = []
        for tile, count in enumerate(position.hand):
            if not count:
                continue
            matching = next((e for e in events if declaration is not None
                             and declaration < e.event_id <= source.cutoff
                             and e.retained and e.tile == tile), None)
            candidates.append({
                'tile': tile,
                'status': 'retained_post_declaration' if matching else 'indeterminate',
                'evidence': None if matching is None else {
                    'scope': source.scope, 'seat': opponent.seat,
                    'declaration_event_id': declaration,
                    'discard_event_id': matching.event_id, 'cutoff': source.cutoff,
                    'tile': tile, 'origin': matching.origin,
                    'discard_number': matching.discard_number,
                },
            })
        payload['opponents'].append({
            'seat': opponent.seat, 'declaration_event_id': declaration,
            'candidates': candidates,
        })
    return payload
