"use client";

import { motion } from "motion/react";
import type { Gender } from "@/lib/profile";
import { transitions } from "@/lib/motion";

const CARDS: { gender: Gender; label: string; face: string }[] = [
  { gender: "female", label: "Female", face: "/onboarding/faces/female.svg" },
  { gender: "male", label: "Male", face: "/onboarding/faces/male.svg" },
  { gender: "non-binary", label: "Non-binary", face: "/onboarding/faces/non-binary.svg" },
];

/** Three neutral face cards; the picked one lifts and turns charcoal. Picking is immediate, the motion is cosmetic. */
export function GenderCards({
  value,
  onChange,
}: {
  value: Gender | null;
  onChange(gender: Gender): void;
}) {
  return (
    <div className="flex flex-wrap justify-center gap-4">
      {CARDS.map(({ gender, label, face }) => {
        const picked = value === gender;
        return (
          <motion.button
            key={gender}
            type="button"
            aria-pressed={picked}
            onClick={() => onChange(gender)}
            animate={{ y: picked ? -6 : 0, scale: picked ? 1.04 : 1 }}
            whileHover={{ y: picked ? -6 : -3 }}
            whileTap={{ scale: 0.97 }}
            transition={transitions.card}
            className={`flex h-44 w-32 flex-col items-center justify-center gap-2 rounded-2xl text-sm shadow-md focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-900 dark:focus-visible:outline-neutral-100 ${
              picked
                ? "bg-neutral-800 text-white shadow-lg dark:bg-neutral-100 dark:text-neutral-900"
                : "bg-neutral-200 text-neutral-600 dark:bg-neutral-800 dark:text-neutral-300"
            }`}
          >
            {/* eslint-disable-next-line @next/next/no-img-element -- a small static SVG, never resized by next/image */}
            <img
              src={face}
              alt=""
              width={88}
              height={88}
              className="size-22 rounded-full object-cover object-top"
            />
            {label}
          </motion.button>
        );
      })}
    </div>
  );
}
