import {
  Cloud,
  Diamond,
  Fire,
  Flower,
  Handbag,
  Heart,
  Lamp,
  Leaf,
  Lightning,
  Moon,
  Mountains,
  Question,
  SealQuestion,
  Sparkle,
  Star,
  Sun,
  Tree,
  Waves,
  Wind,
} from "@phosphor-icons/react";
import type { SVGProps } from "react";

/** Original duotone symbols from the fragrance wireframe. */
export function CherryIcon(props: SVGProps<SVGSVGElement>) {
  return (
    <svg data-scent-icon="cherry" viewBox="0 0 256 256" fill="none" aria-hidden="true" {...props}>
      <path
        d="M76 126a40 40 0 1 0 0 80 40 40 0 0 0 0-80ZM182 142a36 36 0 1 0 0 72 36 36 0 0 0 0-72ZM130 35c22-17 47-17 70-5-13 23-38 33-70 22Z"
        fill="currentColor"
        opacity=".2"
      />
      <g stroke="currentColor" strokeWidth="16" strokeLinecap="round" strokeLinejoin="round">
        <circle cx="76" cy="166" r="40" />
        <circle cx="182" cy="178" r="36" />
        <path d="M76 126c5-42 23-65 54-91m52 107c-19-24-37-58-52-107m0 0c22-17 47-17 70-5-13 23-38 33-70 22" />
      </g>
    </svg>
  );
}
export function PerfumeIcon(props: SVGProps<SVGSVGElement>) {
  return (
    <svg data-scent-icon="perfume" viewBox="0 0 256 256" fill="none" aria-hidden="true" {...props}>
      <path
        d="M100 22h56v40h-56zM52 124h152v78a24 24 0 0 1-24 24H76a24 24 0 0 1-24-24z"
        fill="currentColor"
        opacity=".2"
      />
      <g stroke="currentColor" strokeWidth="16" strokeLinecap="round" strokeLinejoin="round">
        <rect x="100" y="22" width="56" height="40" rx="7" />
        <path d="M108 62v24m40-24v24M88 86h80c20 0 36 16 36 36v80c0 13-11 24-24 24H76c-13 0-24-11-24-24v-80c0-20 16-36 36-36Z" />
        <rect x="92" y="125" width="72" height="58" rx="7" />
      </g>
      <path d="M114 154h28" stroke="currentColor" strokeWidth="12" strokeLinecap="round" />
    </svg>
  );
}
const icons: Record<string, typeof Sun> = {
  citrus: Sun,
  green: Leaf,
  water: Waves,
  floral: Flower,
  woods: Tree,
  moss: Mountains,
  sweet: Heart,
  spice: Fire,
  smoke: Fire,
  musk: Cloud,
  fresh: Wind,
  calm: Cloud,
  comfort: Heart,
  confident: Star,
  sensual: Fire,
  curious: SealQuestion,
  nostalgic: Moon,
  approachable: Heart,
  refined: Diamond,
  understated: Cloud,
  bold: Lightning,
  mysterious: Moon,
  glamorous: Sparkle,
  everyday: Sun,
  work: Handbag,
  evening: Moon,
  date: Heart,
  special: Sparkle,
  home: Lamp,
  unsure: Question,
};
export function ScentIcon({ id, className }: { id: string; className?: string }) {
  if (id === "fruit") return <CherryIcon className={className} />;
  if (id === "no-fragrance") return <PerfumeIcon className={className} />;
  const Icon = icons[id] ?? Question;
  return <Icon aria-hidden="true" weight="duotone" className={className} />;
}
