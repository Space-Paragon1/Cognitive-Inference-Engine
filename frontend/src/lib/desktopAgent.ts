/* Connecting the desktop agent: a one-file Python script the web app serves
   (public/downloads, a copy of engine/telemetry/desktop_agent.py). */
export const AGENT_FILE = "clr-desktop-agent.py";

/** The agent's own default (DEFAULT_ENGINE_URL in engine/telemetry/desktop_agent.py;
    plugins/scripts/check-defaults.mjs keeps them the same). */
export const AGENT_DEFAULT_ENGINE = "https://cognitive-inference-engine-production.up.railway.app";
export const AGENT_PATH = `/downloads/${AGENT_FILE}`;

export type DesktopOs = "windows" | "mac" | "linux";

export function desktopOs(userAgent: string): DesktopOs {
  if (/Windows/i.test(userAgent)) return "windows";
  if (/Macintosh|Mac OS X/i.test(userAgent)) return "mac";
  return "linux";
}

/** The command that pairs it with this code and starts it now and at every login.
    The code belongs to the engine this app talks to, so name it when it isn't the agent's default. */
export function agentCommand(code: string, os: DesktopOs, engineUrl?: string): string {
  const python = os === "windows" ? "py" : "python3";
  const url = engineUrl && engineUrl.replace(/\/+$/, "") !== AGENT_DEFAULT_ENGINE ? ` --url ${engineUrl}` : "";
  return `${python} ${AGENT_FILE} --pair ${code}${url} --install`;
}
