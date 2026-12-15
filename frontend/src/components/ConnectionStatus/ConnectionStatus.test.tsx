import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ConnectionStatus } from "./ConnectionStatus";

const kinds = ["browser", "vscode", "lms"] as const;

function chips(html: string) {
  return [...html.matchAll(/<li[^>]*title="([^"]*)"[^>]*>.*?<\/b>([^<]*)<span class="sr-only">([^<]*)<\/span><\/li>/g)].map(
    ([, title, label, sr]) => ({ title, label, sr })
  );
}

describe("ConnectionStatus source chips", () => {
  it("says a paired source with nothing lately is quiet, not disconnected", () => {
    const html = renderToStaticMarkup(
      <ConnectionStatus status="live" sources={{ browser: true }} paired={{ browser: true, vscode: true }} kinds={[...kinds]} />
    );
    expect(html).not.toContain("line-through");
    expect(html).not.toContain("not connected");
    expect(chips(html)).toEqual([
      { title: "Sending now", label: "Browser", sr: ", sending" },
      { title: "Connected, but nothing in the last 2 minutes", label: "VS Code", sr: ", quiet" },
    ]);
  });

  it("leaves out sources that were never set up, once it knows", () => {
    const html = renderToStaticMarkup(
      <ConnectionStatus status="live" sources={{}} paired={{ vscode: true }} kinds={[...kinds]} />
    );
    expect(chips(html).map((c) => c.label)).toEqual(["VS Code"]);
  });

  it("shows a source that is sending even before the paired list arrives", () => {
    const html = renderToStaticMarkup(<ConnectionStatus status="live" sources={{ lms: true }} kinds={[...kinds]} />);
    expect(chips(html).map((c) => `${c.label}${c.sr}`)).toEqual(["Browser, quiet", "VS Code, quiet", "LMS, sending"]);
  });

  it("shows no list when nothing is set up", () => {
    const html = renderToStaticMarkup(<ConnectionStatus status="live" sources={{}} paired={{}} kinds={[...kinds]} />);
    expect(html).not.toContain('aria-label="Sources"');
  });
});
