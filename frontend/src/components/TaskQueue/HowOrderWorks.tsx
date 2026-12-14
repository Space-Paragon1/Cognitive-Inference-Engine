import { CalendarClock } from "lucide-react";
import type { CognitiveContext } from "../../types";
import { CTX } from "../../lib/domain";
import type { OrderRule } from "../../lib/order";
import { RULE_COPY } from "../../lib/order";
import { Card } from "../Card";
import styles from "./HowOrderWorks.module.css";

const ROWS: { rule: OrderRule; ctx: CognitiveContext; title: string }[] = [
  { rule: "high", ctx: "fatigue", title: "High load or fatigue" },
  { rule: "normal", ctx: "deep_focus", title: "Normal load" },
  { rule: "low", ctx: "recovering", title: "Low load" },
];

/** The three ordering rules, with the one in force marked, and the deadline
 * rule that outranks them. ``kept``: load is
 * high but the student undid "Hard tasks deferred", so the normal rule holds. */
export function HowOrderWorks({ current, kept = false, bare = false }: { current: OrderRule | null; kept?: boolean; bare?: boolean }) {
  const list = (
    <ul className={styles.list}>
      {ROWS.map((r) => {
        const Icon = CTX[r.ctx].icon;
        const on = r.rule === current;
        return (
          <li key={r.rule} data-ctx={r.ctx} className={on ? styles.on : undefined} aria-current={on || undefined}>
            <span className={styles.icon} aria-hidden="true">
              <Icon size={16} />
            </span>
            <span>
              <b>{r.title}</b>
              {on && <span className={styles.now}> · {kept && r.rule === "normal" ? "now, deferral undone" : "now"}</span>}
              <br />
              <span className={styles.muted}>{RULE_COPY[r.rule]}</span>
            </span>
          </li>
        );
      })}
      <li className={styles.due}>
        <span className={styles.icon} aria-hidden="true">
          <CalendarClock size={16} />
        </span>
        <span>
          <b>Due within a day</b>
          <br />
          <span className={styles.muted}>First, whatever your load</span>
        </span>
      </li>
    </ul>
  );
  if (bare) return list;
  return (
    <Card title="How the order works" titleId="how-order-title">
      {list}
    </Card>
  );
}
