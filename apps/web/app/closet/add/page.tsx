import { auth } from "@clerk/nextjs/server";
import { notFound, redirect } from "next/navigation";
import { AddClothesFlow } from "@/components/closet/add-clothes-flow";
import { ClosetLoadError } from "@/components/closet/closet-load-error";
import { currentCloset, returnPath } from "@/lib/closet-server";

export const dynamic = "force-dynamic";

export default async function AddClothesPage({
  searchParams,
}: {
  searchParams: Promise<{ from?: string | string[]; again?: string | string[] }>;
}) {
  const { userId } = await auth();
  if (!userId) redirect("/sign-in");
  const closet = await currentCloset();
  if (closet === "off") notFound();
  const { from, again } = await searchParams;
  const returnTo = returnPath(from);
  if (closet === null) return <ClosetLoadError returnTo={returnTo} />;
  return <AddClothesFlow initial={closet} returnTo={returnTo} again={again === "1"} />;
}
