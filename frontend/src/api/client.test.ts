import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { HttpError, getMe, onSignInEnded, renewSignIn, saveSignIn, sendFeedback, signOut, tokenExpiry, getAuthToken } from "./client";

/** A JWT-shaped token that runs out `inSeconds` from now (the signature isn't checked here). */
function jwt(inSeconds: number, tag = "x"): string {
  const body = btoa(JSON.stringify({ sub: "1", sid: 4, exp: Math.floor(Date.now() / 1000) + inSeconds, tag }));
  return `h.${body.replace(/=+$/, "").replace(/\+/g, "-").replace(/\//g, "_")}.s`;
}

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

const reply = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

let fetchMock: ReturnType<typeof vi.fn>;

beforeEach(() => {
  vi.stubGlobal("localStorage", memoryStorage());
  fetchMock = vi.fn();
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("the sign-in's tokens", () => {
  it("reads when an access token runs out", () => {
    const exp = tokenExpiry(jwt(900));
    expect(exp).not.toBeNull();
    expect(Math.round((exp! - Date.now()) / 1000)).toBeGreaterThan(890);
    expect(tokenExpiry("mock-token")).toBeNull();
  });

  it("renews once, even when asked twice at the same time", async () => {
    saveSignIn({ access_token: jwt(10), token_type: "bearer", refresh_token: "clr_rt_old" });
    const fresh = jwt(900, "new");
    fetchMock.mockResolvedValue(reply(200, { access_token: fresh, token_type: "bearer", expires_in: 900, refresh_token: "clr_rt_new" }));
    const [a, b] = await Promise.all([renewSignIn(), renewSignIn()]);
    expect([a, b]).toEqual(["ok", "ok"]);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({ refresh_token: "clr_rt_old" });
    expect(getAuthToken()).toBe(fresh);
    expect(localStorage.getItem("clr_refresh")).toBe("clr_rt_new");
  });

  it("signs out here when the engine says the sign-in has ended", async () => {
    saveSignIn({ access_token: jwt(10), token_type: "bearer", refresh_token: "clr_rt_old" });
    fetchMock.mockResolvedValue(reply(401, { detail: "This sign-in has ended. Sign in again." }));
    const ended = vi.fn();
    const stop = onSignInEnded(ended);
    expect(await renewSignIn()).toBe("ended");
    stop();
    expect(ended).toHaveBeenCalledTimes(1);
    expect(getAuthToken()).toBeNull();
    expect(localStorage.getItem("clr_refresh")).toBeNull();
  });

  it("keeps the sign-in when offline", async () => {
    const token = jwt(10);
    saveSignIn({ access_token: token, token_type: "bearer", refresh_token: "clr_rt_old" });
    fetchMock.mockRejectedValue(new TypeError("Failed to fetch"));
    expect(await renewSignIn()).toBe("offline");
    expect(getAuthToken()).toBe(token);
  });

  it("a sign-in from before refresh tokens has ended", async () => {
    localStorage.setItem("clr_token", "old-seven-day-token");
    expect(await renewSignIn()).toBe("ended");
    expect(fetchMock).not.toHaveBeenCalled();
    expect(getAuthToken()).toBeNull();
  });

  it("renews before a request when the token is about to run out", async () => {
    saveSignIn({ access_token: jwt(20), token_type: "bearer", refresh_token: "clr_rt_old" });
    const fresh = jwt(900, "new");
    fetchMock
      .mockResolvedValueOnce(reply(200, { access_token: fresh, token_type: "bearer", expires_in: 900, refresh_token: "clr_rt_new" }))
      .mockResolvedValueOnce(reply(200, { id: 1, email: "sam@uni.edu", created_at: 1 }));
    await getMe();
    expect(fetchMock.mock.calls[0][0]).toBe("/auth/refresh");
    expect(fetchMock.mock.calls[1][0]).toBe("/auth/me");
    expect(new Headers(fetchMock.mock.calls[1][1].headers).get("Authorization")).toBe(`Bearer ${fresh}`);
  });

  it("renews and tries once more after a 401", async () => {
    saveSignIn({ access_token: jwt(900, "revoked"), token_type: "bearer", refresh_token: "clr_rt_old" });
    const fresh = jwt(900, "new");
    fetchMock
      .mockResolvedValueOnce(reply(401, { detail: "Invalid" }))
      .mockResolvedValueOnce(reply(200, { access_token: fresh, token_type: "bearer", expires_in: 900, refresh_token: "clr_rt_new" }))
      .mockResolvedValueOnce(reply(200, { id: 1, email: "sam@uni.edu", created_at: 1 }));
    expect((await getMe()).email).toBe("sam@uni.edu");
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });

  it("signing out tells the engine and forgets the tokens", async () => {
    saveSignIn({ access_token: jwt(900), token_type: "bearer", refresh_token: "clr_rt_mine" });
    fetchMock.mockResolvedValue(reply(200, { signed_out: true }));
    await signOut();
    expect(fetchMock.mock.calls[0][0]).toBe("/auth/logout");
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({ refresh_token: "clr_rt_mine" });
    expect(getAuthToken()).toBeNull();
    expect(localStorage.getItem("clr_refresh")).toBeNull();
  });

  it("signing out stops push notifications to this phone first, while still signed in", async () => {
    saveSignIn({ access_token: jwt(900, "push"), token_type: "bearer", refresh_token: "clr_rt_mine" });
    localStorage.setItem("clr_push_token", "fcm-phone");
    fetchMock.mockResolvedValue(new Response(null, { status: 204 }));
    await signOut();
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/push/unregister");
    expect(JSON.parse(init.body)).toEqual({ token: "fcm-phone" });
    expect(new Headers(init.headers).get("Authorization")).toBe(`Bearer ${jwt(900, "push")}`);
    expect(fetchMock.mock.calls[1][0]).toBe("/auth/logout");
    expect(localStorage.getItem("clr_push_token")).toBeNull();
  });

  it("signs out even if the engine can't be told about the phone", async () => {
    saveSignIn({ access_token: jwt(900), token_type: "bearer", refresh_token: "clr_rt_mine" });
    localStorage.setItem("clr_push_token", "fcm-phone");
    fetchMock.mockRejectedValueOnce(new TypeError("offline")).mockResolvedValue(reply(200, { signed_out: true }));
    await signOut();
    expect(getAuthToken()).toBeNull();
    expect(fetchMock.mock.calls[fetchMock.mock.calls.length - 1][0]).toBe("/auth/logout");
  });
});

describe("feedback", () => {
  it("goes to the engine's /feedback through the same base path as the rest of the API", async () => {
    saveSignIn({ access_token: jwt(900), token_type: "bearer", refresh_token: "clr_rt_mine" });
    fetchMock.mockResolvedValue(reply(201, { received: true, id: 7 }));
    await sendFeedback("idea", "Weekly summary", true);
    expect(fetchMock.mock.calls[0][0]).toBe("/api/feedback");
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({ kind: "idea", message: "Weekly summary", may_contact: true, client: "web" });
  });

  it("says when the hourly limit is reached", async () => {
    saveSignIn({ access_token: jwt(900), token_type: "bearer", refresh_token: "clr_rt_mine" });
    fetchMock.mockResolvedValue(new Response("{}", { status: 429, headers: { "Retry-After": "1800" } }));
    const err = await sendFeedback("problem", "x", false).catch((e: unknown) => e);
    expect(err).toBeInstanceOf(HttpError);
    expect((err as HttpError).status).toBe(429);
    expect((err as HttpError).retryAfter).toBe(1800);
  });
});
