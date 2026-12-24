"use client";

import type { Gender } from "@/lib/profile";
import { Tile } from "@/components/ui/tile";

const CARDS: { gender: Gender; label: string; face: string }[] = [
  { gender: "female", label: "Female", face: "/onboarding/faces/female.svg" },
  { gender: "male", label: "Male", face: "/onboarding/faces/male.svg" },
  { gender: "non-binary", label: "Non-binary", face: "/onboarding/faces/non-binary.svg" },
];

/** Three neutral face cards; the picked one lifts and fills. Picking is immediate, the motion is cosmetic. */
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
          <Tile
            key={gender}
            label={label}
            selected={picked}
            elevated
            onClick={() => onChange(gender)}
            className="h-44 w-32"
            icon={
              // eslint-disable-next-line @next/next/no-img-element -- a small static SVG, never resized by next/image
              <img
                src={face}
                alt=""
                width={88}
                height={88}
                className="size-22 rounded-full object-cover object-top"
              />
            }
          />
        );
      })}
    </div>
  );
}
