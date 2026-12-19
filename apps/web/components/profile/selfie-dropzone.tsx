"use client";

import { AnimatePresence, motion } from "motion/react";
import { useRef, useState, type ComponentType, type ReactElement, type ReactNode } from "react";
import { SELFIE_CONTENT_TYPES } from "@/lib/selfie";
import { transitions } from "@/lib/motion";
import { ERROR_COPY, GENERIC_ERROR, isErrorSlug, type StudyUi } from "@/lib/study-flow";
import { CircleNotch, ImageSquare, Moon, UploadSimple, UserFocus, Warning } from "./icons";

type IconType = ComponentType<{ className?: string }>;
type Tone = "neutral" | "error" | "warning";

const BOX: Record<Tone, string> = {
  neutral:
    "border-dashed border-neutral-400 bg-neutral-100 dark:border-neutral-600 dark:bg-neutral-900",
  error: "border-dashed border-red-800 bg-red-50 dark:border-red-400 dark:bg-red-950",
  warning: "border-dashed border-amber-700 bg-amber-50 dark:border-amber-400 dark:bg-amber-950",
};
const ICON_TONE: Record<Tone, string> = {
  neutral: "text-neutral-800 dark:text-neutral-100",
  error: "text-red-800 dark:text-red-300",
  warning: "text-amber-800 dark:text-amber-300",
};
const ERROR_ICON: Record<string, IconType> = {
  "too-dark": Moon,
  "no-face-found": UserFocus,
  "invalid-photo": ImageSquare,
  "photo-too-large": ImageSquare,
};

const button =
  "rounded-xl px-4 py-1.5 text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-neutral-900 dark:focus-visible:outline-neutral-100";
const primary = `${button} bg-neutral-900 text-white dark:bg-neutral-100 dark:text-neutral-900`;
const secondary = `${button} border border-neutral-700 text-neutral-900 dark:border-neutral-300 dark:text-neutral-100`;

type ScreenProps = {
  tone: Tone;
  Icon: IconType;
  spin?: boolean;
  title: string;
  hint: string;
  children?: ReactNode;
};

function Screen({ tone, Icon, spin, title, hint, children }: ScreenProps) {
  return (
    <>
      <Icon
        className={`size-14 ${ICON_TONE[tone]} ${spin ? "animate-spin motion-reduce:animate-none" : ""}`}
      />
      <h3 className="text-base font-semibold text-neutral-900 dark:text-neutral-100">{title}</h3>
      <p className="max-w-xs text-sm text-neutral-700 dark:text-neutral-300">{hint}</p>
      {children}
    </>
  );
}

function Progress() {
  return (
    <div
      role="progressbar"
      aria-label="Measuring"
      className="h-2 w-2/3 overflow-hidden rounded bg-neutral-300 dark:bg-neutral-700"
    >
      <motion.i
        className="block h-full w-1/3 bg-neutral-900 dark:bg-neutral-100"
        animate={{ x: ["-100%", "300%"] }}
        transition={{ duration: 1.2, ease: "linear", repeat: Infinity }}
      />
    </div>
  );
}

/**
 * One box that changes with the study's state: a drop target with a picker button and a camera
 * button, a progress state, and an error or warning that says what to do. Changing state crossfades.
 */
export function SelfieDropzone({
  state,
  onFile,
  onRetake,
  onUseThisRead,
}: {
  state: StudyUi;
  onFile(file: File): void;
  onRetake(): void;
  onUseThisRead(): void;
}) {
  const pick = useRef<HTMLInputElement>(null);
  const camera = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  // Only an empty box or an error takes a new photo; while one is in flight the box ignores drops and clicks.
  const open = state.kind === "idle" || state.kind === "error";
  const take = (list: FileList | null) => {
    const file = list?.[0];
    if (file && open) onFile(file);
  };

  let tone: Tone = "neutral";
  let screen: ReactElement<ScreenProps>;
  switch (state.kind) {
    case "uploading":
    case "measuring":
      screen = (
        <Screen
          tone={tone}
          Icon={CircleNotch}
          spin
          title="Measuring your colours..."
          hint={
            state.kind === "uploading"
              ? "Uploading your photo, then reading it. A few seconds."
              : "Reading your colours. A few seconds."
          }
        >
          <Progress />
        </Screen>
      );
      break;
    case "error": {
      tone = "error";
      const copy = isErrorSlug(state.slug) ? ERROR_COPY[state.slug] : GENERIC_ERROR;
      screen = (
        <Screen
          tone={tone}
          Icon={ERROR_ICON[state.slug] ?? Warning}
          title={copy.title}
          hint={copy.hint}
        >
          <button type="button" className={primary} onClick={onRetake}>
            Try another photo
          </button>
          <span className="text-xs text-neutral-600 dark:text-neutral-400">
            The photo was deleted.
          </span>
        </Screen>
      );
      break;
    }
    case "no_reference":
      tone = "warning";
      screen = (
        <Screen
          tone={tone}
          Icon={Warning}
          title="I couldn't see a white reference"
          hint="No sheet of paper or plain white wall. I can still read your colours, but it will be rougher."
        >
          <span className="flex gap-2">
            <button type="button" className={primary} onClick={onRetake}>
              Retake
            </button>
            <button type="button" className={secondary} onClick={onUseThisRead}>
              Use this read
            </button>
          </span>
        </Screen>
      );
      break;
    case "timed_out":
      tone = "warning";
      screen = (
        <Screen
          tone={tone}
          Icon={Warning}
          title="This study timed out"
          hint="It took too long, so nothing was changed. Take a new photo to start again."
        >
          <button type="button" className={primary} onClick={onRetake}>
            Take a new photo
          </button>
        </Screen>
      );
      break;
    default:
      screen = (
        <Screen
          tone={tone}
          Icon={UploadSimple}
          title="Drop a selfie here"
          hint="In daylight, no filter, in front of a white reference: a sheet of paper next to your face or a plain white wall behind you."
        >
          <span className="flex gap-2">
            <button type="button" className={primary} onClick={() => pick.current?.click()}>
              Choose a photo
            </button>
            <button type="button" className={secondary} onClick={() => camera.current?.click()}>
              Use the camera
            </button>
          </span>
          <span className="text-xs text-neutral-600 dark:text-neutral-400">
            JPEG, PNG, WebP or HEIC, up to 10 MB
          </span>
          <span className="text-xs text-neutral-600 dark:text-neutral-400">
            Measured, then deleted right away. Never sent to an AI model.
          </span>
        </Screen>
      );
  }

  const status = `${screen.props.title}. ${screen.props.hint}`;

  return (
    <div
      onDragOver={(e) => {
        e.preventDefault();
        if (open) setOver(true);
      }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => {
        e.preventDefault();
        setOver(false);
        take(e.dataTransfer.files);
      }}
      className={`flex min-h-60 flex-col items-center justify-center rounded-2xl border-2 p-5 text-center ${BOX[tone]} ${over ? "ring-2 ring-neutral-900 dark:ring-neutral-100" : ""}`}
    >
      <input
        ref={pick}
        type="file"
        hidden
        aria-label="Choose a photo"
        disabled={!open}
        accept={SELFIE_CONTENT_TYPES.join(",")}
        onChange={(e) => {
          take(e.target.files);
          e.target.value = "";
        }}
      />
      <input
        ref={camera}
        type="file"
        hidden
        aria-label="Take a photo"
        disabled={!open}
        accept="image/*"
        capture="user"
        onChange={(e) => {
          take(e.target.files);
          e.target.value = "";
        }}
      />
      <p aria-live="polite" className="sr-only">
        {status}
      </p>
      <div className="flex w-full flex-col items-center gap-2">
        <AnimatePresence mode="wait" initial={false}>
          <motion.div
            key={
              state.kind === "error"
                ? `error-${state.slug}`
                : state.kind === "uploading"
                  ? "measuring"
                  : state.kind
            }
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={transitions.card}
            className="flex w-full flex-col items-center gap-2"
          >
            {screen}
          </motion.div>
        </AnimatePresence>
      </div>
    </div>
  );
}
