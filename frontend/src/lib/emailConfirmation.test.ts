import { describe, expect, it } from "vitest";
import { confirmationMessage, readConfirmToken } from "./emailConfirmation";

describe("email confirmation links", () => {
  it("reads the token from the address", () => {
    expect(readConfirmToken("?verify_token=abc.def")).toBe("abc.def");
    expect(readConfirmToken("?mock=live&verify_token=%20x%20")).toBe("x");
    expect(readConfirmToken("?reset_token=abc")).toBeNull();
    expect(readConfirmToken("?verify_token=")).toBeNull();
  });

  it("says what happened, signed in or out", () => {
    const ok = { status: "confirmed", email: "sam@uni.edu", at: 1 } as const;
    expect(confirmationMessage(ok, true)).toMatchObject({ title: "Your email is confirmed.", body: "CLR can reach you at sam@uni.edu.", tone: "positive" });
    expect(confirmationMessage(ok, false)?.body).toBe("Sign in to carry on.");
    expect(confirmationMessage({ status: "expired" }, false)).toMatchObject({ tone: "caution", body: "Sign in and send a new one from Settings, under Account." });
    expect(confirmationMessage({ status: "failed" }, true)?.tone).toBe("critical");
    expect(confirmationMessage({ status: "checking" }, true)).toBeNull();
  });
});
