// Tiles moving on the table: a discard flies to its river, and the other
// players' turns are shown one at a time instead of jumping to the next decision.

export const TURN_MS = 480;
const FLIGHT = { duration: 300, easing: 'cubic-bezier(.2, .8, .2, 1)' };

export function reducedMotion() {
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches;
}

// The table right after the viewer discards `tile`, before anyone else acts.
export function afterDiscard(position, tile) {
  return {
    ...position,
    hand: position.hand.map((count, index) => count - (index === tile ? 1 : 0)),
    drawn_tile: null,
    own_river: [...position.own_river, { tile, origin: tile === position.drawn_tile ? 'tsumogiri' : 'tedashi' }],
  };
}

// The table after each opponent's discard since public event `since`, oldest
// first: [{ seat, position }]. The server records every discard in order, with
// the claimed ones, so nothing here is guessed; without a complete record there
// are no steps and the next decision simply appears.
export function turnFrames(decision, since) {
  const { position, public_evidence: record } = decision;
  if (!position || !record?.complete) return [];
  const { events } = record;
  const claimedBy = (detail) => events.find((event) => (
    event.seat === detail?.called_from_seat && event.discard_number === detail.called_from_discard_number));
  const hand = [...position.hand];
  const drew = Number.isInteger(position.drawn_tile) && (decision.type === 'discard' || decision.type === 'kong');
  if (drew) hand[position.drawn_tile] -= 1;

  return events.filter((event) => event.event_id > since && event.seat !== position.seat).map((now) => {
    const river = (seat) => events
      .filter((event) => event.seat === seat && event.event_id <= now.event_id && (event.retained || event === now))
      .map(({ tile, origin }) => ({ tile, origin }));
    // A player draws unless the discard before them was claimed.
    const later = events.filter((event) => event.event_id > now.event_id);
    const draws = later.filter((event) => events[event.event_id - 2].retained).length
      + (drew && events.at(-1).retained ? 1 : 0);
    return {
      seat: now.seat,
      position: {
        ...position,
        hand,
        drawn_tile: null,
        own_river: river(position.seat),
        wall_remaining: position.wall_remaining + draws,
        opponents: position.opponents.map((opponent) => {
          const shown = opponent.meld_details.map((detail) => !(claimedBy(detail)?.event_id >= now.event_id));
          return {
            ...opponent,
            river: river(opponent.seat),
            declared: events.some((event) => (
              event.seat === opponent.seat && event.declared && event.event_id <= now.event_id)),
            melds: opponent.melds.filter((_, index) => shown[index]),
            meld_details: opponent.meld_details.filter((_, index) => shown[index]),
            hand_count: opponent.hand_count + 3 * shown.filter((visible) => !visible).length,
          };
        }),
      },
    };
  });
}

// Move an element already in its final place there from `from`, a DOMRect.
function flyFrom(element, from, scale = 1) {
  if (!element || !from) return;
  const to = element.getBoundingClientRect();
  const x = from.left + from.width / 2 - (to.left + to.width / 2);
  const y = from.top + from.height / 2 - (to.top + to.height / 2);
  element.classList.add('flying');
  element.animate([{ transform: `translate(${x}px, ${y}px) scale(${scale})` }, { transform: 'none' }], FLIGHT)
    .finished.catch(() => {}).then(() => element.classList.remove('flying'));
}

// The viewer's own discard: `from` is where the tile was in the hand.
export function flyOwnDiscard(table, from) {
  if (reducedMotion()) return;
  const tile = table.querySelector('.river--bottom > .tile:last-child');
  if (tile && from) flyFrom(tile, from, from.width / tile.getBoundingClientRect().width);
}

export function flyOpponentDiscard(table, seat) {
  if (reducedMotion()) return;
  const band = table.querySelector(`.seat-band[data-seat="${seat}"]`);
  const side = band?.className.match(/seat--(\w+)/)?.[1];
  flyFrom(table.querySelector(`.river--${side} > .tile:last-child`),
    band?.querySelector('.concealed-hand')?.getBoundingClientRect());
}

export function dropDrawnTile(table) {
  if (reducedMotion()) return;
  table.querySelector('.table-hand > .tile.drawn')?.animate(
    [{ transform: 'translateY(-16px)', opacity: 0 }, { transform: 'none', opacity: 1 }],
    { duration: 180, easing: FLIGHT.easing },
  );
}
