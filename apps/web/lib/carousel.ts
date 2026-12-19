/** The carousel's rules, kept apart from React so they can be tested. */

export const SLIDE_MS = 6000;

export type MotionState = {
  paused: boolean;
  reducedMotion: boolean;
  pageVisible: boolean;
  count: number;
};

/** The carousel advances only when nothing asks it to rest and there is more than one slide. */
export function isMoving({ paused, reducedMotion, pageVisible, count }: MotionState): boolean {
  return !paused && !reducedMotion && pageVisible && count > 1;
}

/** The slide after `current`, wrapping to the first. */
export function nextSlide(current: number, count: number): number {
  return count > 0 ? (current + 1) % count : 0;
}

/** Whether to offer the pause button: only when the carousel could move at all. */
export function showsPauseButton(reducedMotion: boolean, count: number): boolean {
  return !reducedMotion && count > 1;
}
