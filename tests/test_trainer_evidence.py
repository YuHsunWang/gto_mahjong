"""Trainer-only public source; never infer chronology from final river slots."""
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from server import api
from taimahjong.trainer import TrainerDecision, TrainerOutcome, play_trainer


@pytest.fixture(autouse=True)
def no_precompute(monkeypatch):
    # These sessions run at real budgets; a background grade would keep
    # computing after the test ends. tests/test_trainer_precompute.py covers it.
    monkeypatch.setattr(api, "_PRECOMPUTER", None)


def test_real_trainer_api_owns_scoped_complete_prefix_and_ignores_spoof():
    client = TestClient(api.app)
    spoof = client.post('/api/trainer/new', json={'seed': 1, 'human_seat': 1,
        'public_evidence': {'complete': True, 'cutoff': 999}})
    assert spoof.status_code == 422
    response = client.post('/api/trainer/new', json={'seed': 1, 'human_seat': 1})
    assert response.status_code == 200, response.text
    body = response.json()
    evidence = body['decision']['public_evidence']
    assert evidence['source'] == 'trainer_public_v1'
    assert evidence['complete'] is True
    assert evidence['cutoff'] == 1  # dealer actually discarded; not human step 0
    assert body['step'] == 0
    assert evidence['events'][0]['seat'] == 0
    assert evidence['events'][0]['event_id'] == 1
    assert set(evidence['events'][0]) == {'event_id', 'seat', 'tile', 'origin',
        'discard_number', 'declared', 'retained'}
    assert client.get('/api/trainer/' + body['session_id']).json()['decision'] == body['decision']
    other = client.post('/api/trainer/new', json={'seed': 1, 'human_seat': 1}).json()
    assert other['decision']['public_evidence']['scope'] != evidence['scope']
    assert all(row['status'] == 'indeterminate' for opp in evidence['opponents']
               for row in opp['candidates'])


def test_legacy_decision_abstains_without_engine_prefix():
    item = next(play_trainer(1))
    legacy = TrainerDecision(item.position)
    evidence = api._decision_payload(legacy)['public_evidence']
    assert evidence['complete'] is False
    assert all(row['status'] == 'indeterminate' for opp in evidence['opponents']
               for row in opp['candidates'])


def test_engine_prefix_is_immutable_cutoff_and_tracks_called_away_discards():
    generator = play_trainer(1)
    item = next(generator)
    old = item.public_evidence
    assert old.cutoff == 0
    observed_call = False
    previous = 0
    while not isinstance(item, TrainerOutcome):
        source = item.public_evidence
        assert source.cutoff >= previous
        assert [e.event_id for e in source.events] == list(range(1, source.cutoff + 1))
        for opponent in item.position.opponents:
            retained = [e for e in source.events if e.seat == opponent.seat and e.retained]
            assert [(e.tile, e.origin) for e in retained] == [(e.tile, e.origin) for e in opponent.river]
        observed_call |= any(not e.retained for e in source.events)
        melds = [*item.position.own_melds, *item.position.own_kongs]
        for opponent in item.position.opponents:
            melds.extend([*opponent.melds, *opponent.kongs])
        for event in source.events:
            if not event.retained:
                assert any(getattr(m, 'called_from_seat', None) == event.seat
                           and getattr(m, 'called_from_discard_number', None) == event.discard_number
                           and (getattr(m, 'called_tile', None) == event.tile
                                or getattr(m, 'tile', None) == event.tile) for m in melds)
        previous = source.cutoff
        choice = next(t for t, count in enumerate(item.position.hand) if count) if isinstance(item, TrainerDecision) else None
        item = generator.send(choice)
    assert old.cutoff == 0 and old.events == ()
    assert observed_call


def declared_decisions():
    generator = play_trainer(2419, human_seat=1)
    item = next(generator)
    decisions = []
    while not isinstance(item, TrainerOutcome):
        decisions.append(item)
        if item.public_evidence.cutoff >= 11:
            return decisions
        p = item.position
        choice = (p.drawn_tile if p.drawn_tile is not None and p.hand[p.drawn_tile]
                  else next(t for t, n in enumerate(p.hand) if n)) if isinstance(item, TrainerDecision) else None
        item = generator.send(choice)
    raise AssertionError('real seeded hand ended before evidence cutoff')


def candidate(payload, seat, tile):
    opponent = next(o for o in payload['opponents'] if o['seat'] == seat)
    return next(c for c in opponent['candidates'] if c['tile'] == tile)


def test_real_declared_opponent_exact_event_seat_cutoff_and_negative_matrix():
    from taimahjong.trainer_evidence import evidence_payload
    decisions = declared_decisions()
    at = next(i for i in decisions if i.public_evidence.cutoff == 7)
    p = api._decision_payload(at)['public_evidence']
    assert candidate(p, 0, 3) == {'tile': 3, 'status': 'retained_post_declaration',
        'evidence': {'scope': at.public_evidence.scope, 'seat': 0,
                     'declaration_event_id': 1, 'discard_event_id': 7, 'cutoff': 7,
                     'tile': 3, 'origin': 'tsumogiri', 'discard_number': 2}}
    # Same-event declaration tile 7 is in hand but not post-declaration proof.
    assert candidate(p, 0, 7)['status'] == 'indeterminate'
    assert candidate(p, 2, 3)['status'] == 'indeterminate'  # not proof against another seat
    early = decisions[0]
    assert candidate(api._decision_payload(early)['public_evidence'], 0, 3)['status'] == 'indeterminate'
    assert api._decision_payload(at)['public_evidence'] == p  # longer replay cannot rewrite old prefix
    source = at.public_evidence
    # A projector boundary case: move the declaration to the second actual
    # discard in a copied public prefix. The earlier 7 tile must not count,
    # nor may the declaration's own 3 tile. This is not a legal-game fixture.
    late_events = tuple(replace(e, declared=False) if e.event_id == 1 else e
                        for e in source.events)
    late_position = replace(at.position, opponents=tuple(
        replace(o, declared_at=1) if o.seat == 0 else o for o in at.position.opponents))
    late = evidence_payload(replace(source, events=late_events), late_position)
    assert late['complete'] is True
    assert candidate(late, 0, 7)['status'] == 'indeterminate'  # before declaration
    assert candidate(late, 0, 3)['status'] == 'indeterminate'  # at declaration
    bad_sources = [
        None, {'complete': True, 'events': source.events},
        replace(source, complete=False), replace(source, scope=''),
        replace(source, cutoff=6),  # future evidence outside cutoff
        replace(source, events=source.events[1:]),  # incomplete prefix
        replace(source, events=tuple(replace(e, seat=2) if e.event_id == 7 else e for e in source.events)),
        replace(source, events=tuple(replace(e, retained=False) if e.event_id == 7 else e for e in source.events)),
        replace(source, events=tuple(replace(e, declared=False) if e.event_id == 1 else e for e in source.events)),
    ]
    for bad in bad_sources:
        payload = evidence_payload(bad, at.position)
        assert payload['complete'] is False
        assert candidate(payload, 0, 3)['status'] == 'indeterminate'


def test_real_api_act_and_resume_carry_authoritative_positive(monkeypatch):
    # Real route/engine/grade; small Monte Carlo budgets only, as test_api.py.
    for name, value in [('EV_SIMS', 2), ('REFINE_SIMS', 3), ('ESCALATE_SIMS', 4)]:
        monkeypatch.setattr('taimahjong.quiz.' + name, value)
    client = TestClient(api.app)
    body = client.post('/api/trainer/new', json={'seed': 2419, 'human_seat': 1}).json()
    assert body['decision']['public_evidence']['cutoff'] == 1
    while body['decision']['public_evidence']['cutoff'] < 7:
        d = body['decision']
        move = {'action': d['type']}
        if d['type'] == 'discard':
            move['tile'] = d['position']['drawn_tile']
        response = client.post('/api/trainer/' + body['session_id'] + '/act',
                               json={'step': body['step'], **move})
        assert response.status_code == 200, response.text
        body = response.json()
    proof = candidate(body['decision']['public_evidence'], 0, 3)
    assert proof['evidence']['discard_event_id'] == 7
    assert proof['evidence']['declaration_event_id'] == 1
    assert body['step'] != proof['evidence']['cutoff']
    assert client.get('/api/trainer/' + body['session_id']).json() == body