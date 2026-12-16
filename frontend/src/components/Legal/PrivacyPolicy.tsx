/* The privacy policy. Every claim here matches what the engine and the
   extensions do: update it with them (engine/telemetry/event_log.py decides
   what the event log keeps, engine/config.py how long). Gaps only the person
   running CLR can fill come from facts.ts. */
import { PrivacyPromise } from "../PrivacyPromise";
import { FACTS, publicUrl } from "./facts";
import { Contact, Fill, Operator, Section, SourceData } from "./parts";
import styles from "./Legal.module.css";

export function PrivacyPolicy() {
  return (
    <div className={styles.doc}>
      <p className={styles.lead}>
        CLR (Cognitive Load Router) estimates how mentally loaded you are from how you work, then adjusts your timers, your task order and your notifications. This policy says what it collects to do that, what it keeps, who else handles it, and how to get it back or delete it.
      </p>

      <Section id="short" title="In short">
        <PrivacyPromise flat level={3} />
        <ul>
          <li>CLR doesn't sell your data, show ads or use third-party trackers or analytics.</li>
          <li>Page addresses, titles, file names and commands are used while your load is worked out, then dropped. Only the site or app name is kept, for 30 days.</li>
          <li>You can export or delete everything at any time, in Settings under Privacy.</li>
        </ul>
      </Section>

      <Section id="who" title="Who runs CLR">
        <p>
          CLR is run by <Operator />, who is responsible for the data described here (the data controller). For anything about your data, email <Contact />.
        </p>
      </Section>

      <Section id="collects" title="What CLR collects">
        <h3>Your account</h3>
        <p>Your email address and password. The password is stored only as an Argon2 hash, which can't be turned back into the password. CLR also keeps when you created the account, confirmed your email and finished onboarding.</p>
        <p>For each phone, computer or browser you sign in on, CLR keeps a name like "Chrome on macOS", when you signed in there and when that sign-in was last used, so Settings can list them and you can sign out of any. Not your IP address or your browser's full details.</p>

        <h3>What you add</h3>
        <p>Your tasks (title, difficulty, time estimate, tags, due date and link if they have one, and when you added and finished them), your settings (timer lengths, load thresholds, notifications and blocked sites), your focus and Pomodoro sessions, the sites you blocked for days or months and until when, and the CLR actions you paused.</p>

        <h3>Activity from the sources you connect</h3>
        <p>CLR only gets activity from the extensions and apps you pair with your account. Each sends a little about what you're doing. CLR keeps less than it's sent.</p>
        <SourceData
          name="Browser extension"
          sends="The address of the tab you switch to or open, how fast you scroll, and when you go idle."
          keeps="The site's name (like docs.python.org), and when you switched or went idle."
        />
        <SourceData
          name="VS Code extension"
          sends="When you type (never what), the name and language of the file you're in, compile errors, saves, debugging and the tasks you run."
          keeps="The kind of event (like a compile error or a save), and when."
        />
        <SourceData
          name="Desktop agent"
          sends="The app in front and its window title, and how long since you last used the keyboard or mouse."
          keeps="The app's name, and when you switched or went idle."
        />
        <SourceData
          name="This phone (Android, if you turn it on)"
          sends="The name of each app you open, and when the screen turns on or off. It's read from Android's usage history, which you allow in Android's settings, and sent while CLR is open."
          keeps="The app's name, and when you switched or the screen went off or on."
        />
        <SourceData
          name="Learning platform (if you connect one)"
          sends="The course and page you open on Canvas, Moodle or Blackboard. If you leave deadlines on, what's due in the next 14 days: each assignment's title, course, due time and link."
          keeps="The platform's or site's name, and when. Deadlines become tasks in your list, with the course as a tag. The calendar address you paste stays in your browser and is never sent to CLR."
        />
        <p>Typing and scrolling are never stored. Page addresses, page and window titles, file names, course names and commands are used only while CLR works out your load, and are never written to its database, apart from the deadlines you import as tasks.</p>

        <h3>Your load</h3>
        <p>Every 2 seconds while you're using CLR, it works out a load score and a context (like deep focus) and stores them. These make your history, sessions and insights.</p>

        <h3>How loaded you feel</h3>
        <p>If you answer "How loaded do you feel?", CLR keeps your answer and when, with what it estimated at that moment: its load score, context and confidence, and the activity rates it worked from (like tab switches a minute and the share of time idle, never content). You can undo an answer right after giving it. The app only asks if you turn this on in Settings.</p>

        <h3>Paired devices</h3>
        <p>The name and kind of each extension or agent you pair, and when it was last used. Pairing codes and device keys are stored only as SHA-256 hashes.</p>

        <h3>Notifications on your phone</h3>
        <p>If you allow notifications in the Android app, CLR keeps the phone's push address (a code from Firebase Cloud Messaging that lets CLR reach the app there), which kind of phone it is, and whether you keep the "Load stayed high" alert on. It's removed when you sign out on that phone, and when Firebase says the app is no longer there.</p>

        <h3>Feedback you send</h3>
        <p>What you write in Help and feedback, whether it's a problem, an idea or something else, whether CLR may email you about it, which app you sent it from and when. It's read to fix problems and improve CLR, and your email is used to answer only if you said so.</p>
        <p>If you tap "Not helpful" on a week's reflection in Insights, CLR keeps that, the week, and which kinds of observation the reflection showed (like "best hours"), not their text. You can undo it.</p>

        <h3>To keep CLR safe</h3>
        <p>
          To limit repeated sign-in, reset, delete and feedback attempts, CLR holds your IP address or email in memory for up to an hour, never in its database. Our hosting provider's logs record requests to CLR (like the IP address, time and page asked for) to keep the service running and safe.
        </p>

        <h3>When the app fails</h3>
        <p>
          If the app crashes, it tells CLR which screen it was on, the error's name and message (with any email address or link blanked), which app and version it was, and when. It doesn't say who you are. CLR counts these in memory for an hour to notice problems, and our hosting provider's logs keep the report like any other request.
        </p>

        <h3>On your device</h3>
        <p>The app keeps your sign-in and a few preferences, like your theme and task order, in your browser's or phone's storage. CLR uses no cookies.</p>
      </Section>

      <Section id="never" title="What CLR never collects">
        <p>What you type, the text on any page, the contents of your files or code, your grades, your messages or passwords for other sites, your camera, your microphone or your location.</p>
      </Section>

      <Section id="use" title="How CLR uses it">
        <ul>
          <li>To estimate your load and act on it: your timers, task order and notifications, and blocking the sites on your list during focus mode.</li>
          <li>To show you your history, sessions and insights, and what load is usual for you, worked out from your own last 14 days.</li>
          <li>To sign you in, confirm your email, keep your devices paired and reset your password.</li>
          <li>To keep CLR safe and working, like limiting repeated attempts and fixing problems.</li>
          <li>To read your feedback and, if you asked, answer it.</li>
          <li>To check and improve how CLR estimates load. Your check-in answers and the activity rates next to them can train CLR's estimator for everyone, without your email or anything else that names you. Deleting your account deletes your answers, but an estimator already trained isn't retrained without them.</li>
        </ul>
        <p>
          CLR uses your data to give you the service you signed up for and, for security, because keeping CLR and its users safe is a legitimate interest. Your load is information for you, not a grade. No one else sees it, and CLR makes no decisions about you that have legal or similar effects.
        </p>
      </Section>

      <Section id="others" title="Who else handles it">
        <p>
          Railway hosts the app, the engine and the database, in <Fill value={FACTS.serverRegion} label="where the servers are" />. <Fill value={FACTS.emailProvider} label="email provider" /> sends CLR's emails (confirming your address and resetting your password), so it sees your email address and the links in them. Google's Firebase Cloud Messaging delivers notifications to the Android app, so it sees the phone's push address and each notification's title and text (like "Your load has been high for a while"), never your email. No one else gets your data unless the law requires it.
        </p>
      </Section>

      <Section id="keep" title="How long it's kept">
        <ul>
          <li>Site and app names from your sources: 30 days.</li>
          <li>Your load: one entry every 2 seconds for 7 days, then one a minute, for 1 year.</li>
          <li>A sign-in: until you sign out there, or 30 days after it was last used.</li>
          <li>Everything else: until you delete it or your account.</li>
          <li>Password-reset links work for 1 hour, email confirmation links for 24 hours, and pairing codes for 10 minutes.</li>
        </ul>
        <p>
          When you delete your account, everything is removed from the database straight away. Copies in database backups are gone within <Fill value={FACTS.backupDays} label="how many" /> days.
        </p>
      </Section>

      <Section id="choices" title="Your choices and rights">
        <ul>
          <li>
            <b>See and download it.</b> Settings → Privacy → Export my data gives you everything CLR stores, as JSON and CSV.
          </li>
          <li>
            <b>Correct it.</b> Edit your tasks and settings in the app. To change your email, write to <Contact />.
          </li>
          <li>
            <b>Delete it.</b> Settings → Privacy → Delete my data, or <a href={publicUrl("/delete-account")}>delete your account on the web</a> without the app.
          </li>
          <li>
            <b>Stop collecting it.</b> Remove a device in Settings → Connected sources, turn off telemetry in the VS Code extension, run the desktop agent with <code>--uninstall</code> so it stops and no longer starts at login, or turn off This phone (and CLR's usage access in Android's settings).
          </li>
        </ul>
        <p>
          Depending on where you live (like the EU, the UK or California), you have the right to access, correct, delete and move your data, and to object to how it's used. Email <Contact /> and you'll get an answer within a month. You can also complain to your data protection authority.
        </p>
      </Section>

      <Section id="children" title="Children">
        <p>
          CLR is for students aged {FACTS.minimumAge} and over. If you think a younger child has an account, email <Contact /> and it will be deleted.
        </p>
      </Section>

      <Section id="security" title="Security">
        <p>
          Connections to CLR use HTTPS. Passwords are stored as Argon2 hashes, and device keys, sign-in keys, pairing codes and reset links as SHA-256 hashes. Sign-in, reset and delete attempts are limited. No system is perfectly secure: if a breach affects your data, you'll be told as the law requires.
        </p>
      </Section>

      <Section id="changes" title="Changes to this policy">
        <p>If this policy changes in a way that matters, CLR will tell you in the app before the change takes effect. The date at the top shows which version this is.</p>
      </Section>
    </div>
  );
}
