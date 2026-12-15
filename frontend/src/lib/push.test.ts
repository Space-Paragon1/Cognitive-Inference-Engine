import { describe, expect, it } from "vitest";
import { pushAvailable, pushDelivers, startPush } from "./push";

describe("push notifications", () => {
  it("are Android only: the web app never asks Firebase", async () => {
    expect(await pushAvailable()).toBe(false);
    await startPush({ overload: () => true, onOpen: () => undefined });
    expect(pushDelivers()).toBe(false);
  });
});
