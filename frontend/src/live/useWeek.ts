/* One week of Insights data: daily stats, last week's focus for the comparison, the
   week's sessions and its focus by local hour (for the best-hours grid). Weeks run
   Monday to Sunday. Each week is kept in memory for the visit, so going back and
   forth is instant and the numbers stay up offline. */
import { useCallback, useEffect, useMemo, useState } from "react";
import { getDailyStats, getHourlyStats, getSessions } from "../api/client";
import type { DailyStats, HourlyStats, SessionSummary } from "../types";
import { addDays, localZone, weekStart } from "../lib/insights";
import { onAccountReset } from "../lib/accountReset";

export interface WeekData {
  stats: DailyStats[];
  /** The week before, for the comparison under total focus time. */
  lastWeek: DailyStats[];
  sessions: SessionSummary[];
  /** Focus by local hour, or null if it couldn't be read (the grid is then estimated from sessions). */
  hours: HourlyStats[] | null;
}

const cache = new Map<number, WeekData>();
onAccountReset(() => cache.clear());

export function useWeek(offset: number) {
  const key = weekStart(offset).getTime();
  // The same Date object until the week changes, so screens can depend on it.
  const start = useMemo(() => new Date(key), [key]);
  const [data, setData] = useState<WeekData | null>(cache.get(key) ?? null);
  const [loading, setLoading] = useState(!cache.has(key));
  const [error, setError] = useState(false);

  const load = useCallback(async () => {
    const since = key / 1000;
    const until = addDays(new Date(key), 7).getTime() / 1000 - 1;
    const prevSince = addDays(new Date(key), -7).getTime() / 1000;
    try {
      const [stats, prev, sessions, hours] = await Promise.all([
        getDailyStats({ since, until, tz: localZone() }),
        getDailyStats({ since: prevSince, until: since - 1, tz: localZone() }),
        getSessions({ since, until }),
        getHourlyStats({ since, until, tz: localZone() }).catch(() => null),
      ]);
      const next: WeekData = { stats, lastWeek: prev, sessions, hours };
      cache.set(key, next);
      setData(next);
      setError(false);
    } catch {
      setError(!cache.has(key));
    } finally {
      setLoading(false);
    }
  }, [key]);

  useEffect(() => {
    const hit = cache.get(key);
    setData(hit ?? null);
    setLoading(!hit);
    setError(false);
    load();
    // This week keeps changing; refresh it every few minutes.
    if (offset !== 0) return;
    const t = window.setInterval(load, 5 * 60000);
    return () => window.clearInterval(t);
  }, [key, offset, load]);

  const retry = useCallback(() => {
    setLoading(true);
    setError(false);
    load();
  }, [load]);

  return { start, data, loading, error, retry };
}
