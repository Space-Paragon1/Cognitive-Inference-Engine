import { describe, expect, it } from "vitest";
import { FACTS, isDraft, missingFacts } from "./facts";
import type { LegalFacts } from "./facts";

const filled: LegalFacts = {
  operator: "Sam Doe",
  contact: "privacy@example.com",
  minimumAge: 13,
  governingLaw: "England and Wales",
  serverRegion: "the United States",
  emailProvider: "Postmark",
  backupDays: 7,
  effective: "2027-01-01",
  approved: true,
};

describe("legal facts", () => {
  it("is a draft until approved", () => {
    expect(isDraft({ ...filled, approved: false })).toBe(true);
    expect(isDraft(filled)).toBe(false);
  });

  it("is a draft while any fact is missing, even if approved", () => {
    expect(missingFacts({ ...filled, contact: null, backupDays: null })).toEqual(["contact", "backupDays"]);
    expect(isDraft({ ...filled, contact: null })).toBe(true);
  });

  it("0 backup days counts as filled in", () => {
    expect(missingFacts({ ...filled, backupDays: 0 })).toEqual([]);
  });

  it("an approved version has every fact filled in", () => {
    if (FACTS.approved) expect(missingFacts()).toEqual([]);
    else expect(isDraft()).toBe(true);
  });
});
