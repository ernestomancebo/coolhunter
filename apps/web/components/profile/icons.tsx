import {
  Barbell as PhosphorBarbell,
  CaretDown as PhosphorCaretDown,
  CheckCircle as PhosphorCheckCircle,
  CircleNotch as PhosphorCircleNotch,
  CoatHanger as PhosphorCoatHanger,
  Diamond as PhosphorDiamond,
  Fire as PhosphorFire,
  GlobeHemisphereWest as PhosphorGlobe,
  ImageSquare as PhosphorImageSquare,
  Medal as PhosphorMedal,
  Moon as PhosphorMoon,
  Palette as PhosphorPalette,
  Pants as PhosphorPants,
  Question as PhosphorQuestion,
  Sneaker as PhosphorSneaker,
  Sun as PhosphorSun,
  SunHorizon as PhosphorSunHorizon,
  TShirt as PhosphorTShirt,
  UploadSimple as PhosphorUploadSimple,
  UserCircle as PhosphorUserCircle,
  UserFocus as PhosphorUserFocus,
  Warning as PhosphorWarning,
  X as PhosphorX,
  Watch as PhosphorWatch,
  FlowerTulip as PhosphorFlowerTulip,
  Lightning as PhosphorLightning,
  Magnet as PhosphorMagnet,
  Dress as PhosphorDress,
  Flower as PhosphorFlower,
  Scissors as PhosphorScissors,
  Skull as PhosphorSkull,
  Handbag as PhosphorHandbag,
} from "@phosphor-icons/react";
import type { IconProps } from "@phosphor-icons/react";
import type { SVGProps } from "react";

// The Phosphor garment icons (MIT, see ./LICENSE-phosphor-icons.md), always in the duotone weight.
export const TShirt = (props: IconProps) => <PhosphorTShirt weight="duotone" {...props} />;
export const Pants = (props: IconProps) => <PhosphorPants weight="duotone" {...props} />;
export const Sneaker = (props: IconProps) => <PhosphorSneaker weight="duotone" {...props} />;

// The colour study's icons, same weight: the dropzone and status icons, then the quiz cards.
export const UploadSimple = (props: IconProps) => (
  <PhosphorUploadSimple weight="duotone" {...props} />
);
export const CircleNotch = (props: IconProps) => (
  <PhosphorCircleNotch weight="duotone" {...props} />
);
export const CoatHanger = (props: IconProps) => <PhosphorCoatHanger weight="duotone" {...props} />;
export const Moon = (props: IconProps) => <PhosphorMoon weight="duotone" {...props} />;
export const UserFocus = (props: IconProps) => <PhosphorUserFocus weight="duotone" {...props} />;
export const Warning = (props: IconProps) => <PhosphorWarning weight="duotone" {...props} />;
export const CheckCircle = (props: IconProps) => (
  <PhosphorCheckCircle weight="duotone" {...props} />
);
export const ImageSquare = (props: IconProps) => (
  <PhosphorImageSquare weight="duotone" {...props} />
);
export const Medal = (props: IconProps) => <PhosphorMedal weight="duotone" {...props} />;
export const Diamond = (props: IconProps) => <PhosphorDiamond weight="duotone" {...props} />;
export const Sun = (props: IconProps) => <PhosphorSun weight="duotone" {...props} />;
export const Fire = (props: IconProps) => <PhosphorFire weight="duotone" {...props} />;
export const SunHorizon = (props: IconProps) => <PhosphorSunHorizon weight="duotone" {...props} />;
// My Profile's row icons, its chevron and the dialogs' close mark.
export const UserCircle = (props: IconProps) => <PhosphorUserCircle weight="duotone" {...props} />;
export const Palette = (props: IconProps) => <PhosphorPalette weight="duotone" {...props} />;
export const Globe = (props: IconProps) => <PhosphorGlobe weight="duotone" {...props} />;
export const CaretDown = (props: IconProps) => <PhosphorCaretDown weight="bold" {...props} />;
export const Close = (props: IconProps) => <PhosphorX weight="bold" {...props} />;
export const Question = (props: IconProps) => <PhosphorQuestion weight="duotone" {...props} />;

// The style quiz's tile icons, same weight (Diamond, Palette, Sneaker and TShirt are above).
export const Barbell = (props: IconProps) => <PhosphorBarbell weight="duotone" {...props} />;
export const Watch = (props: IconProps) => <PhosphorWatch weight="duotone" {...props} />;
export const FlowerTulip = (props: IconProps) => (
  <PhosphorFlowerTulip weight="duotone" {...props} />
);
export const Lightning = (props: IconProps) => <PhosphorLightning weight="duotone" {...props} />;
export const Magnet = (props: IconProps) => <PhosphorMagnet weight="duotone" {...props} />;
export const Dress = (props: IconProps) => <PhosphorDress weight="duotone" {...props} />;
export const Flower = (props: IconProps) => <PhosphorFlower weight="duotone" {...props} />;
export const Scissors = (props: IconProps) => <PhosphorScissors weight="duotone" {...props} />;
export const Skull = (props: IconProps) => <PhosphorSkull weight="duotone" {...props} />;
export const Handbag = (props: IconProps) => <PhosphorHandbag weight="duotone" {...props} />;

/**
 * The `jacket-duotone` icon from Lucide Extended (https://github.com/applifted/lucide-extended,
 * ISC licence, copyright (c) 2026 Applifted and Lucide Icons and Contributors; full notice in ./LICENSE-lucide-extended.md), inlined because
 * Phosphor has no outerwear icon.
 */
export function OuterIcon(props: SVGProps<SVGSVGElement>) {
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      viewBox="0 0 24 24"
      width="1em"
      height="1em"
      aria-hidden="true"
      {...props}
    >
      <g fill="none">
        <path
          fill="currentColor"
          opacity=".15"
          d="M15.683 2.033A7 7 0 0 1 22 9v10a1 1 0 0 1-1 1h-3a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2H3a1 1 0 0 1-1-1V9a7 7 0 0 1 6.316-6.967q-.073.068-.144.139A4 4 0 0 0 7 5c0 .916.354 1.707.787 2.371c.427.655.985 1.265 1.473 1.802c.512.563.954 1.053 1.277 1.549c.317.485.463.894.463 1.278a1 1 0 1 0 2 0c0-.384.146-.793.463-1.278c.323-.496.765-.986 1.277-1.55c.488-.536 1.046-1.146 1.473-1.8C16.646 6.706 17 5.915 17 5a4 4 0 0 0-1.317-2.967"
        />
        <g stroke="currentColor" strokeLinecap="round" strokeLinejoin="round" strokeWidth="2">
          <path d="M11 2a3 3 0 0 0-3 3c0 2.6 4 4.4 4 7c0-2.6 4-4.4 4-7a3 3 0 0 0-3-3m-1 10v10m6-5h-2M6 17h2" />
          <path d="M18 10v10a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2V10" />
          <path d="M18 20h3a1 1 0 0 0 1-1V9a7 7 0 0 0-7-7H9a7 7 0 0 0-7 7v10a1 1 0 0 0 1 1h3" />
        </g>
      </g>
    </svg>
  );
}
