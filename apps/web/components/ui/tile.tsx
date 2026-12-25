"use client";

import { motion } from "motion/react";
import type { ReactNode } from "react";
import { transitions } from "@/lib/motion";

/**
 * The one selectable tile: an icon or illustration, a label and an optional caption. Selected is
 * filled (bg-fg text-bg) everywhere; unselected is raised. Toggles use `aria-pressed`; pass
 * `role="radio"` for a single choice and it reports `aria-checked` instead. `elevated` lifts the
 * selected tile, so the parent needs room above it (a scroll row needs top padding, or it clips).
 */
export function Tile({
  label,
  icon,
  caption,
  description,
  selected,
  disabled,
  elevated,
  role,
  onClick,
  className = "",
  wrapperClassName = "",
  ...aria
}: {
  label: ReactNode;
  /** The icon or illustration, drawn above the label. */
  icon?: ReactNode;
  /** Small text under the tile, not inside it. */
  caption?: ReactNode;
  /** Small text inside the tile, after the label. */
  description?: ReactNode;
  selected: boolean;
  disabled?: boolean;
  /** Lift and grow slightly while selected. */
  elevated?: boolean;
  role?: "radio";
  onClick(): void;
  /** Sizing from the parent (width, height); the tile keeps a 44px minimum either way. */
  className?: string;
  /** Sizing of the box holding the tile and its caption. */
  wrapperClassName?: string;
  "aria-expanded"?: boolean;
  "aria-describedby"?: string;
}) {
  const lift = elevated && selected;
  const choice =
    role === "radio" ? { role, "aria-checked": selected } : { "aria-pressed": selected };
  const button = (
    <motion.button
      type="button"
      {...choice}
      {...aria}
      disabled={disabled}
      onClick={onClick}
      animate={{ y: lift ? -6 : 0, scale: lift ? 1.04 : 1 }}
      whileHover={elevated && !disabled ? { y: selected ? -6 : -3 } : undefined}
      whileTap={disabled ? undefined : { scale: 0.97 }}
      transition={transitions.card}
      className={`flex min-h-11 min-w-11 flex-col items-center justify-center gap-2 rounded-card p-2 text-sm transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-fg disabled:cursor-not-allowed disabled:opacity-40 ${
        selected ? "bg-fg text-bg" : "bg-raised text-fg"
      } ${className}`}
    >
      {icon}
      <span className="px-1 text-center leading-tight">{label}</span>
      {description}
    </motion.button>
  );
  if (caption === undefined) return button;
  return (
    <div className={`flex flex-col items-center gap-2 ${wrapperClassName}`}>
      {button}
      {caption}
    </div>
  );
}
