/** Pictures for the style quiz options, keyed by option id. Real photos go in by editing the JSON manifest. */
import manifest from "./style-quiz-manifest.json";

type Entry = { alt: string; src: string | null };
const IMAGES: Record<string, Entry> = manifest;

export function styleQuizImage(
  optionId: string,
  label: string,
): { src: string | null; alt: string } {
  const entry = IMAGES[optionId];
  return entry
    ? { src: entry.src, alt: entry.alt }
    : { src: null, alt: `Placeholder for ${label}` };
}

const TEXTURES: Record<string, string> = {
  "materials.leather":
    "radial-gradient(circle,rgba(0,0,0,.18) 1px,transparent 2px) 0 0/6px 6px,#8a5a3a",
  "materials.denim": "repeating-linear-gradient(60deg,#35527a 0 3px,#4a6a99 3px 6px)",
  "materials.cotton":
    "linear-gradient(90deg,rgba(0,0,0,.08) 1px,transparent 1px) 0 0/6px 6px,linear-gradient(0deg,rgba(0,0,0,.08) 1px,transparent 1px) 0 0/6px 6px,#f4f1ea",
  "materials.linen":
    "repeating-linear-gradient(90deg,rgba(120,100,60,.2) 0 1px,transparent 1px 4px),repeating-linear-gradient(0deg,rgba(120,100,60,.2) 0 1px,transparent 1px 3px),#e6dcc6",
  "materials.wool":
    "radial-gradient(circle,rgba(0,0,0,.14) 2px,transparent 3px) 0 0/7px 7px,#b9b3a5",
  "materials.cashmere": "linear-gradient(160deg,#e7d9c9,#cdb9a2)",
  "materials.silk-satin": "linear-gradient(115deg,#e9d6ef,#ffffff 35%,#d8bde6 60%,#f6ecfa)",
  "materials.velvet": "radial-gradient(circle at 30% 30%,#6a1b3d,#2b0b19)",
  "materials.lace":
    "radial-gradient(circle,transparent 4px,#f0e6e6 5px,#f0e6e6 6px,transparent 7px) 0 0/14px 14px,#fff",
  "materials.technical": "repeating-linear-gradient(45deg,#2f3a44 0 2px,#47535e 2px 5px)",
};

/** The CSS `background` for a `materials.*` option, or null for any other id. */
export const materialTexture = (optionId: string): string | null => TEXTURES[optionId] ?? null;
