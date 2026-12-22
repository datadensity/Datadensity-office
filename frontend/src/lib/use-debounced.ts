"use client";

import { useEffect, useState } from "react";

/** `value`, but only after it has stopped changing for `ms`. Use for search boxes:
 * every request reads a whole sheet tab, so typing must not fire one per key. */
export function useDebounced<T>(value: T, ms = 300): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), ms);
    return () => clearTimeout(timer);
  }, [value, ms]);
  return debounced;
}
