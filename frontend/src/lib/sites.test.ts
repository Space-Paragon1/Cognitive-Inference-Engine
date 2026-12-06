import { describe, expect, it } from "vitest";
import { normalizeSite, siteCount } from "./sites";

describe("normalizeSite", () => {
  // The same cases as tests/test_blocked_sites.py, so the app and the engine agree.
  it.each([
    ["reddit.com", "reddit.com"],
    ["  Reddit.COM  ", "reddit.com"],
    ["www.youtube.com", "youtube.com"],
    ["https://www.youtube.com/watch?v=abc", "youtube.com"],
    ["http://news.ycombinator.com:8080/item?id=1", "news.ycombinator.com"],
    ["m.facebook.com", "m.facebook.com"],
    ["example.co.uk/", "example.co.uk"],
    ["xn--bcher-kva.example", "xn--bcher-kva.example"],
    ["bücher.example", "xn--bcher-kva.example"],
    ["reddit.com.", "reddit.com"],
  ])("cleans up %j", (raw, host) => {
    expect(normalizeSite(raw)).toBe(host);
  });

  it.each(["", "   ", "reddit", "not a site", "localhost", "http://", "-bad-.com", "a..com", "javascript:alert(1)", "x".repeat(300) + ".com"])(
    "refuses %j",
    (raw) => {
      expect(normalizeSite(raw)).toBeNull();
    }
  );
});

describe("siteCount", () => {
  it("counts", () => {
    expect(siteCount(0)).toBe("0 sites");
    expect(siteCount(1)).toBe("1 site");
    expect(siteCount(7)).toBe("7 sites");
  });
});
