import type { Metadata } from "next";
import { Suspense } from "react";
import { Loading } from "@/components/ui/loading";
import { NewEntry } from "../../_components/new-entry";

export const metadata: Metadata = { title: "New entry" };

export default function NewEntryPage() {
  return (
    <Suspense fallback={<Loading />}>
      <NewEntry />
    </Suspense>
  );
}
