"use client";

import { useEffect, useState } from "react";
import { financeApi, type FinanceReference } from "@/lib/api/finance";

// Reference data never changes while the app is open: fetch once per page load.
let cached: Promise<FinanceReference> | null = null;

export function useFinanceReference(): FinanceReference | null {
  const [reference, setReference] = useState<FinanceReference | null>(null);
  useEffect(() => {
    cached ??= financeApi.reference().catch((err) => {
      cached = null; // allow a retry on the next mount
      throw err;
    });
    let live = true;
    cached.then((r) => live && setReference(r)).catch(() => undefined);
    return () => {
      live = false;
    };
  }, []);
  return reference;
}

export function minorUnitsOf(reference: FinanceReference | null, currency: string): number {
  return reference?.currencies.find((c) => c.code === currency)?.minor_units ?? 2;
}
