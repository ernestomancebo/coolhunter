import type { HTMLAttributes } from "react";

/** The one "something here is waiting for you" sign: a still amber dot. Any pulse belongs to a ring around the thing it points at. */
export function AttentionDot(props: HTMLAttributes<HTMLSpanElement>) {
  return (
    <span
      aria-hidden="true"
      className="inline-block size-2 shrink-0 rounded-full bg-signal"
      {...props}
    />
  );
}
