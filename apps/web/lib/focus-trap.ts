/** Where Tab should land to keep focus inside a dialog with `count` controls; null lets the browser move it. */
export function wrapFocus(index: number, count: number, backwards: boolean): number | null {
  if (count === 0) return null;
  if (index < 0) return backwards ? count - 1 : 0;
  if (backwards && index === 0) return count - 1;
  if (!backwards && index === count - 1) return 0;
  return null;
}
