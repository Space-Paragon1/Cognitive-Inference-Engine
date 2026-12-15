import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

function memoryStorage(): Storage {
  const data = new Map<string, string>();
  return {
    get length() {
      return data.size;
    },
    clear: () => data.clear(),
    getItem: (k) => data.get(k) ?? null,
    key: (i) => [...data.keys()][i] ?? null,
    removeItem: (k) => void data.delete(k),
    setItem: (k, v) => void data.set(k, String(v)),
  };
}

const reply = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });

let fetchMock: ReturnType<typeof vi.fn>;

beforeEach(() => {
  vi.resetModules();
  vi.stubGlobal("localStorage", memoryStorage());
  vi.stubGlobal("sessionStorage", memoryStorage());
  fetchMock = vi.fn(async () => reply({ tasks: [], recommended_duration_minutes: 25 }));
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("sample mode", () => {
  it("is off unless it was turned on", async () => {
    const m = await import("./sampleMode");
    expect(m.isSampleMode()).toBe(false);
  });

  it("answers load and history on the device, never asking the engine", async () => {
    localStorage.setItem("clr_sample", "auto");
    const client = await import("../api/client");
    const s = await client.getState();
    expect(s.active).toBe(true);
    await client.getSessions();
    await client.getLoadHistory(300);
    await client.getDirectives();
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("still asks the engine for the student's own tasks", async () => {
    localStorage.setItem("clr_sample", "manual");
    const client = await import("../api/client");
    await client.getTasks();
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(String(fetchMock.mock.calls[0][0])).toContain("/actions/tasks");
  });

  it("never sends a check-in, so sample readings can't become training labels", async () => {
    localStorage.setItem("clr_sample", "auto");
    const client = await import("../api/client");
    await expect(client.postCheckIn(3, true)).rejects.toThrow(/sample/i);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("ends on its own only when the empty Now screen started it", async () => {
    localStorage.setItem("clr_sample", "auto");
    expect((await import("./sampleMode")).sampleEndsOnRealData()).toBe(true);
    vi.resetModules();
    localStorage.setItem("clr_sample", "manual");
    expect((await import("./sampleMode")).sampleEndsOnRealData()).toBe(false);
  });

  it("ends when the student signs out", async () => {
    localStorage.setItem("clr_sample", "manual");
    const { resetAccount } = await import("../lib/accountReset");
    const m = await import("./sampleMode");
    resetAccount();
    expect(m.isSampleMode()).toBe(false);
    expect(localStorage.getItem("clr_sample")).toBeNull();
  });
});
