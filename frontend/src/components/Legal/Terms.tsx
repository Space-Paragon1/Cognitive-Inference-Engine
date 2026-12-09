/* The terms of use. Gaps only the person running CLR can fill come from facts.ts. */
import { FACTS } from "./facts";
import { Contact, Fill, Operator, Section } from "./parts";
import styles from "./Legal.module.css";

export function Terms() {
  return (
    <div className={styles.doc}>
      <p className={styles.lead}>
        These terms are the agreement between you and <Operator /> for using CLR (Cognitive Load Router). By creating an account, you agree to them and to the privacy policy, which says what CLR collects and why.
      </p>

      <Section id="what" title="What CLR is">
        <p>
          CLR is a study aid. It estimates your cognitive load from how you work, and adjusts your timers, your task order and your notifications. Its estimates can be wrong. CLR is not a medical or mental-health service, doesn't diagnose anything, and isn't a substitute for advice from a professional.
        </p>
      </Section>

      <Section id="account" title="Your account">
        <ul>
          <li>You need to be {FACTS.minimumAge} or older.</li>
          <li>Use an email address you control, and keep your password to yourself. An account is for one person.</li>
          <li>
            You're responsible for what happens with your account and the devices you pair with it. If you think someone else is using it, reset your password and email <Contact />.
          </li>
        </ul>
      </Section>

      <Section id="fair" title="Using CLR fairly">
        <p>Don't:</p>
        <ul>
          <li>use CLR to collect activity about someone else, or connect a source on a device that isn't yours without its owner's permission;</li>
          <li>try to get into other accounts or the systems behind CLR, or get around its limits;</li>
          <li>overload, probe or disrupt the service;</li>
          <li>send CLR data that is false on purpose, or that you aren't allowed to share.</li>
        </ul>
      </Section>

      <Section id="data" title="Your data">
        <p>
          What you add and what your sources send stays yours. You give <Operator /> permission to store and process it only to run CLR for you, as the privacy policy describes. You can export or delete it at any time.
        </p>
      </Section>

      <Section id="focus" title="Focus mode and blocking">
        <p>
          When you start focus mode, the browser extension blocks the sites on your list until focus mode ends or you take a pass. You choose the list, and you can stop focus mode at any time.
        </p>
      </Section>

      <Section id="code" title="The code">
        <p>CLR's code is open source under the MIT licence. These terms cover using the service; the licence covers the code.</p>
      </Section>

      <Section id="changes-service" title="Changes to CLR">
        <p>
          CLR may change, gain or lose features, or be unavailable at times. You'll be told in the app before changes that affect you, and before CLR shuts down, so you can export your data first.
        </p>
      </Section>

      <Section id="ending" title="Ending">
        <p>
          You can stop using CLR and delete your account at any time. <Operator /> may suspend or close an account that breaks these terms or puts CLR or other people at risk. Where possible, you'll be told first and given the chance to export your data.
        </p>
      </Section>

      <Section id="liability" title="Promises and liability">
        <p>
          CLR is provided as it is, without a promise that it will be free of mistakes or always available. As far as the law allows, <Operator /> isn't liable for indirect losses, or for decisions you make based on CLR's estimates. Nothing in these terms takes away rights you have under consumer law that can't be taken away.
        </p>
      </Section>

      <Section id="changes" title="Changes to these terms">
        <p>
          If these terms change in a way that matters, CLR will tell you in the app before the change takes effect. If you don't agree with the new terms, you can delete your account.
        </p>
      </Section>

      <Section id="law" title="Law">
        <p>
          These terms are governed by the law of <Fill value={FACTS.governingLaw} label="country or state" />. This doesn't take away the protection of the law where you live.
        </p>
      </Section>

      <Section id="contact" title="Contact">
        <p>
          Questions about these terms? Email <Contact />.
        </p>
      </Section>
    </div>
  );
}
