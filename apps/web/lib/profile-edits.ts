/** Pieces of a profile save that the onboarding and My Profile share. */
import type { ProfileChange, SizeView } from "./profile";
import { toPatch, type UiSizes } from "./sizes";

export const SAVE_FAILED = "We couldn't save that. Check your connection and try again.";

/** The change that takes the saved sizes to `ui`, or null when there is nothing to send. */
export function sizesChange(ui: UiSizes, saved: readonly SizeView[]): ProfileChange | null {
  const patch = toPatch(ui, saved);
  return patch.sizes.length === 0 && patch.clear_sizes.length === 0 ? null : patch;
}
