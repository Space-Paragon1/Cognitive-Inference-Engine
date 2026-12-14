import { useState } from "react";
import { Check, Copy, Download } from "lucide-react";
import { engineUrlForPlugins } from "../../api/client";
import { publicUrl } from "../Legal/facts";
import { AGENT_FILE, AGENT_PATH, agentCommand, desktopOs } from "../../lib/desktopAgent";
import { Button } from "../Button";
import styles from "./SourceCard.module.css";

/** Under the pairing code: download the agent, then one command pairs it and
 *  starts it now and at every login. */
export function DesktopAgentSetup({ code }: { code: string }) {
  const os = desktopOs(navigator.userAgent);
  const command = agentCommand(code, os, engineUrlForPlugins());
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(command);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      /* the command is on screen to copy by hand */
    }
  };
  return (
    <ol className={styles.steps}>
      <li>
        <a className={styles.download} href={publicUrl(AGENT_PATH)} download={AGENT_FILE}>
          <Download size={16} aria-hidden="true" />
          Download the desktop agent
        </a>{" "}
        on the computer you want CLR to read. It needs Python 3.9 or newer{os === "windows" ? " from python.org" : os === "linux" ? ", plus xdotool and xprintidle" : ""}.
      </li>
      <li>
        In {os === "windows" ? "Command Prompt" : "Terminal"}, in the folder you saved it to, run:
        <div className={styles.command}>
          <code>{command}</code>
          <Button variant="ghost" size="sm" iconOnly icon={copied ? Check : Copy} aria-label={copied ? "Copied" : "Copy command"} onClick={copy} />
        </div>
        It starts now and at every login. <code className={styles.inline}>--uninstall</code> stops that.
      </li>
    </ol>
  );
}
