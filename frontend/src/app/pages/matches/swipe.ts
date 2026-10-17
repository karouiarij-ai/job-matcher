/**
 * The swipe rule of the deck, kept pure so that it can be tested.
 *
 * A card is decided when it is dragged far enough (a share of the card's
 * width, capped for wide screens) or flicked fast enough in one direction,
 * as in the swipe apps reviewed in chapter 1. Anything shorter springs back:
 * a hesitant drag is not a decision.
 */

export type Swipe = 'like' | 'dismiss';

/** Share of the card's width a drag must cover to count. */
export const DISTANCE_SHARE = 0.3;
/** Never ask for more than this, on a wide card. */
export const MAX_DISTANCE = 140;
/** A flick: at least this speed (px/ms), over at least FLICK_MIN px. */
export const FLICK_SPEED = 0.6;
export const FLICK_MIN = 40;
/** Movement before the deck decides whether a gesture is a swipe or a scroll. */
export const SLOP = 8;

export function threshold(width: number): number {
  return Math.min(MAX_DISTANCE, width * DISTANCE_SHARE);
}

/** The decision for a drag of dx pixels ending at speed vx (px/ms, signed). */
export function decide(dx: number, vx: number, width: number): Swipe | null {
  const far = Math.abs(dx) >= threshold(width);
  const flick = Math.abs(vx) >= FLICK_SPEED && Math.abs(dx) >= FLICK_MIN && Math.sign(vx) === Math.sign(dx);
  if (!far && !flick) return null;
  return dx > 0 ? 'like' : 'dismiss';
}

/** How sure the drag looks, from 0 to 1: the opacity of the "Like" or "Pass" stamp. */
export function lean(dx: number, width: number): number {
  return Math.min(1, Math.abs(dx) / threshold(width));
}

/**
 * Whether a gesture that moved (dx, dy) is a horizontal swipe, a vertical
 * scroll, or still undecided. Vertical wins ties: the card's explanation
 * scrolls, and a slightly diagonal scroll must not move the card.
 */
export function axisOf(dx: number, dy: number): 'x' | 'y' | null {
  if (Math.abs(dx) < SLOP && Math.abs(dy) < SLOP) return null;
  return Math.abs(dx) > Math.abs(dy) ? 'x' : 'y';
}
