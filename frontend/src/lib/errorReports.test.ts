import { beforeEach, describe as group, expect, it } from "vitest";
import { describe, reportError, resetErrorReports, screenOf, scrub, type ErrorReport } from "./errorReports";

group("crash reports", () => {
  beforeEach(() => resetErrorReports());

  it("names the screen without ids", () => {
    expect(screenOf("#/tasks/3f2a-91")).toBe("tasks");
    expect(screenOf("#/history?day=2026-12-01")).toBe("history");
    expect(screenOf("")).toBe("now");
  });

  it("blanks emails and links", () => {
    expect(scrub("No account for sam@uni.edu at https://x.example/a?b=1")).toBe("No account for [email] at [link]");
    expect(scrub("y".repeat(400))).toHaveLength(300);
  });

  it("describes errors and anything else thrown", () => {
    expect(describe(new TypeError("x is undefined"))).toEqual({ kind: "TypeError", message: "x is undefined" });
    expect(describe("plain string")).toEqual({ kind: "Error", message: "plain string" });
    expect(describe({ odd: true })).toEqual({ kind: "Error", message: "Unknown error" });
  });

  it("sends each error once, and at most five from a page", () => {
    const sent: ErrorReport[] = [];
    const send = (r: ErrorReport) => sent.push(r);
    expect(reportError(new Error("same"), send)).toBe(true);
    expect(reportError(new Error("same"), send)).toBe(false);
    for (let i = 0; i < 10; i++) reportError(new Error(`different ${i}`), send);
    expect(sent).toHaveLength(5);
    expect(sent[0]).toMatchObject({ source: "web", kind: "Error", message: "same", version: __APP_VERSION__ });
  });
});
