import Link from "next/link";

export function SiteFooter() {
  return (
    <footer className="border-t border-neutral-200 px-6 py-8 text-sm text-neutral-600 dark:border-neutral-800 dark:text-neutral-400">
      <div className="mx-auto flex max-w-5xl flex-wrap items-center justify-between gap-4">
        <p>© {new Date().getFullYear()} Coolhunter</p>
        <nav aria-label="Footer" className="flex gap-6">
          <Link href="/privacy" className="hover:underline">
            Privacy
          </Link>
          <Link href="/sign-in" className="hover:underline">
            Sign in
          </Link>
        </nav>
      </div>
    </footer>
  );
}
