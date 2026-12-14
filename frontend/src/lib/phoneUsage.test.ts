import { describe, expect, it } from "vitest";
import { MAX_BACK_MS, MAX_SEND, readFrom, toTelemetry, type PhoneUsageRow } from "./phoneUsage";

const app = (name: string, time: number): PhoneUsageRow => ({ type: "APP_FOREGROUND", app: name, time });

describe("phone usage as telemetry", () => {
  it("sends app switches by name, in seconds, and the screen turning on and off", () => {
    const { events, lastApp } = toTelemetry([
      { type: "SCREEN_ON", time: 1_000 },
      app("Instagram", 2_000),
      { type: "SCREEN_OFF", time: 3_500 },
    ]);
    expect(events).toEqual([
      { source: "phone", type: "SCREEN_ON", timestamp: 1, data: {} },
      { source: "phone", type: "APP_FOREGROUND", timestamp: 2, data: { app: "Instagram" } },
      { source: "phone", type: "SCREEN_OFF", timestamp: 3.5, data: {} },
    ]);
    expect(lastApp).toBe("Instagram");
  });

  it("counts an app coming back to the front straight after itself once, across syncs too", () => {
    const { events } = toTelemetry([app("Maps", 1_000), app("Maps", 2_000), app("Notes", 3_000), app("Notes", 4_000)], "Maps");
    expect(events.map((e) => e.data.app)).toEqual(["Notes"]);
  });

  it("sends only the newest events when there are many", () => {
    const rows = Array.from({ length: MAX_SEND + 20 }, (_, i) => app(`App ${i}`, i * 1_000));
    const { events } = toTelemetry(rows);
    expect(events).toHaveLength(MAX_SEND);
    expect(events[events.length - 1].data.app).toBe(`App ${MAX_SEND + 19}`);
  });

  it("reads on from the last time, but never more than a day back", () => {
    const now = 100 * 3_600_000;
    expect(readFrom({ on: true, since: now - 60_000 }, now)).toBe(now - 60_000);
    expect(readFrom({ on: true, since: 0 }, now)).toBe(now - MAX_BACK_MS);
  });
});
