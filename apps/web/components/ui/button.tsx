import type { ButtonHTMLAttributes, Ref } from "react";

export type ButtonVariant =
  | "primary"
  | "secondary"
  | "quiet"
  | "warning"
  | "danger"
  | "danger-quiet";
export type ButtonSize = "md" | "sm";

const base =
  "inline-flex items-center justify-center gap-2 rounded-full font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-fg disabled:pointer-events-none disabled:opacity-40";

const variants: Record<ButtonVariant, string> = {
  primary: "bg-fg text-bg hover:opacity-90",
  secondary: "border border-line-strong text-fg hover:bg-raised",
  quiet: "text-fg underline underline-offset-4 hover:bg-raised",
  warning: "bg-warning text-bg hover:opacity-90",
  danger: "bg-danger text-bg hover:opacity-90",
  "danger-quiet": "border border-danger text-danger hover:bg-danger-soft",
};

const sizes: Record<ButtonSize, string> = {
  md: "min-h-11 px-5 text-sm",
  sm: "min-h-9 px-4 text-sm",
};

/** The one button look. Also used on links (`<a className={buttonClass(...)}>`). */
export function buttonClass(variant: ButtonVariant = "secondary", size: ButtonSize = "md"): string {
  return `${base} ${variants[variant]} ${sizes[size]}`;
}

export function Button({
  variant = "secondary",
  size = "md",
  className,
  type = "button",
  ref,
  ...props
}: ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: ButtonVariant;
  size?: ButtonSize;
  ref?: Ref<HTMLButtonElement>;
}) {
  const own = buttonClass(variant, size);
  return (
    <button ref={ref} type={type} className={className ? `${own} ${className}` : own} {...props} />
  );
}
