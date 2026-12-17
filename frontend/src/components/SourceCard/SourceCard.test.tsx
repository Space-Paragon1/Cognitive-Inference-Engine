import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { SourceCard } from "./SourceCard";

const noop = () => {};
const text = (html: string) => html.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();

describe("SourceCard when already connected", () => {
  it("offers a code for one more browser", () => {
    const html = renderToStaticMarkup(
      <SourceCard kind="browser" state="connected" count={1} onAddAnother={noop} onDisconnect={noop} />
    );
    expect(text(html)).toContain("Add another browser");
    expect(text(html)).toContain("Disconnect");
    expect(text(html)).not.toContain("Disconnect all");
  });

  it("says how many are paired, and that Disconnect removes them all", () => {
    const html = renderToStaticMarkup(
      <SourceCard kind="browser" state="connected" count={3} onAddAnother={noop} onDisconnect={noop} />
    );
    expect(text(html)).toContain("3 browsers");
    expect(text(html)).toContain("Disconnect all");
  });

  it("names a computer for the desktop agent", () => {
    const html = renderToStaticMarkup(<SourceCard kind="desktop" state="connected" count={2} onAddAnother={noop} />);
    expect(text(html)).toContain("Add another computer");
    expect(text(html)).toContain("2 computers");
  });

  it("shows no add button where there's nothing to call", () => {
    const html = renderToStaticMarkup(<SourceCard kind="browser" state="connected" count={1} />);
    expect(text(html)).not.toContain("Add another");
  });
});
