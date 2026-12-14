import { describe, expect, it } from "vitest";
import { agentCommand, desktopOs } from "./desktopAgent";

describe("desktop agent", () => {
  it("pairs and installs in one command, with the Windows launcher on Windows", () => {
    expect(agentCommand("K7QM-9TXR", "mac")).toBe("python3 clr-desktop-agent.py --pair K7QM-9TXR --install");
    expect(agentCommand("K7QM-9TXR", "windows")).toBe("py clr-desktop-agent.py --pair K7QM-9TXR --install");
  });
  it("names the engine only when it isn't the agent's default", () => {
    expect(agentCommand("K7QM-9TXR", "linux", "https://cognitive-inference-engine-production.up.railway.app/")).toBe(
      "python3 clr-desktop-agent.py --pair K7QM-9TXR --install"
    );
    expect(agentCommand("K7QM-9TXR", "linux", "http://127.0.0.1:8765")).toBe(
      "python3 clr-desktop-agent.py --pair K7QM-9TXR --url http://127.0.0.1:8765 --install"
    );
  });
  it("tells the computer apart", () => {
    expect(desktopOs("Mozilla/5.0 (Windows NT 10.0; Win64; x64)")).toBe("windows");
    expect(desktopOs("Mozilla/5.0 (Macintosh; Intel Mac OS X 14_5)")).toBe("mac");
    expect(desktopOs("Mozilla/5.0 (X11; Linux x86_64)")).toBe("linux");
  });
});
