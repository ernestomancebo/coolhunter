import { ClerkProvider } from "@clerk/nextjs";
import type { Metadata } from "next";
import type { ReactNode } from "react";
import { MotionProvider } from "@/components/motion-provider";
import { clerkPublishableKey } from "@/lib/env";
import "./globals.css";

export const metadata: Metadata = {
  title: "Coolhunter shopper",
  description: "Your personal shopper: sizes, budget and your colours.",
  robots: { index: false, follow: false },
};

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body className="bg-white text-neutral-900 antialiased dark:bg-neutral-950 dark:text-neutral-100">
        <ClerkProvider
          publishableKey={clerkPublishableKey}
          signInUrl="/sign-in"
          signUpUrl="/sign-up"
          waitlistUrl="/waitlist"
          signInFallbackRedirectUrl="/chat"
          signUpFallbackRedirectUrl="/chat"
          telemetry={false}
        >
          <MotionProvider>{children}</MotionProvider>
        </ClerkProvider>
      </body>
    </html>
  );
}
