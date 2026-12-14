import { useEffect, useState } from "react";
import { getBaseline } from "../api/client";
import type { Baseline } from "../types";

const REFRESH_MS = 15 * 60_000;

/** The student's usual load, read now and every 15 minutes. Null until it loads (or if it can't). */
export function useBaseline(): Baseline | null {
  const [baseline, setBaseline] = useState<Baseline | null>(null);
  useEffect(() => {
    let gone = false;
    const load = () =>
      getBaseline()
        .then((b) => !gone && setBaseline(b))
        .catch(() => {});
    load();
    const id = window.setInterval(load, REFRESH_MS);
    return () => {
      gone = true;
      window.clearInterval(id);
    };
  }, []);
  return baseline;
}
