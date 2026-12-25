"use client";

import { motion } from "motion/react";
import { ProgressSegments } from "@/components/profile/profile-progress";
import { transitions } from "@/lib/motion";
import { type ProfileProgress, nextMove, partHref } from "@/lib/profile-progress";
import { ProfileCards } from "./profile-cards";
import { StarterPrompts } from "./starter-prompts";

/** What the empty chat shows: the shopper intro, and when the profile read worked, progress, a next move, cards and prompts. */
export function ChatEmptyState({
  progress,
  prompts,
}: {
  progress: ProfileProgress | null;
  prompts: string[];
}) {
  const move = progress ? nextMove(progress) : null;
  return (
    <div className="m-auto flex w-full max-w-md flex-col items-center gap-4 text-center text-muted">
      <motion.div
        initial={{ opacity: 0, y: 8 }}
        animate={{ opacity: 1, y: 0 }}
        transition={transitions.step}
      >
        <h2 className="mb-2 text-xl font-semibold text-fg">Your personal shopper</h2>
        <p>
          Tell me your sizes and budget, or ask for a colour study to find your season. Say
          &ldquo;forget me&rdquo; to delete everything.
        </p>
      </motion.div>
      {progress && (
        <section aria-label="Your profile" className="flex w-full flex-col gap-3">
          <p className="text-sm font-medium text-fg">
            {progress.complete
              ? "Your profile · complete"
              : `Your profile · ${progress.done} of ${progress.total}`}
          </p>
          {!progress.complete && <ProgressSegments progress={progress} className="w-full" />}
          {move && (
            <a
              href={partHref(move.key)}
              className="inline-flex min-h-11 items-center justify-center gap-2 self-center rounded-tile bg-fg px-4 py-2 text-sm text-bg focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-fg"
            >
              <span className="opacity-70">Today&apos;s move</span>
              <span className="font-medium">{move.label}</span>
            </a>
          )}
          {!progress.complete && <ProfileCards progress={progress} />}
        </section>
      )}
      {progress && <StarterPrompts prompts={prompts} />}
    </div>
  );
}
