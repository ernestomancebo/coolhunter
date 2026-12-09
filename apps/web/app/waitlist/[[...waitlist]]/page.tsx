import { Waitlist } from "@clerk/nextjs";

export default function WaitlistPage() {
  return (
    <main className="flex min-h-dvh items-center justify-center p-4">
      <Waitlist signInUrl="/sign-in" />
    </main>
  );
}
