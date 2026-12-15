# Accessibility

CLR aims for [WCAG 2.1](https://www.w3.org/TR/WCAG21/) level AA in the web app and the Android and iOS apps (they are the same app).

## Checked in CI

`npm run a11y` in `frontend/` (`scripts/a11y.mjs`, tested in `scripts/a11y.test.mjs`) fails the build if:

- **Contrast** (1.4.3, 1.4.11). Any of the 118 colour pairs the tokens promise falls below AA in light or dark: text at 4.5:1 (ink, muted and subtle ink on every surface, links, button labels, context and status colours on their tints, the break screen) and control edges and chart marks at 3:1 (control borders, the focus ring, chart series, threshold lines). `node scripts/contrast.mjs --table` lists them with their ratios.
- **Text that can't grow** (1.4.4). A font size or line height is in px instead of rem. Text in rem follows Settings → Text size and the browser's own font size.
- **Missing names** (1.1.1, 4.1.2). An icon-only `<Button>` has no `aria-label`, an `<img>` has no `alt`, or an element with `role="meter"`, `"slider"` or `"progressbar"` has no label. Every `<button>` must also give its `type`.

## Checked by hand

Last done on 15 December 2026 in the mock app (Vite with `VITE_MOCK=1`), on Now, Focus, Tasks, Insights, History, More and Settings, at 375 × 812 and 1280 × 800:

| What | How | Result |
|---|---|---|
| Screen-reader names, landmarks, headings | A script in the browser: every control has a name, one `h1`, no skipped heading levels, no duplicate ids, `aria-labelledby` targets exist, one `main` | Fixed: pages had no `main`; the load breakdown bars and the onboarding steps had no names |
| Keyboard | Tab through Now on desktop | A sensible order (top bar, the reading, check-in, quick actions, what CLR is doing, up next, then the sidebar after the skip link); every stop shows the 2px focus ring |
| Dialogs and sheets | Code review of `BottomSheet` (every dialog uses it) | Focus moves in, is kept inside, Escape closes, focus returns to the button that opened it |
| Larger text | Settings → Text size → Largest (150%) | No clipped text and no sideways scrolling on any screen at either width. Segmented controls wrap; the phone tab bar's labels stop at 14px so five fit |
| Touch targets | Every button, link, switch and tab is at least 24 × 24 px; small text links have a larger invisible hit area | Pass |
| Motion | `prefers-reduced-motion` turns off loops and slides (each CSS module) | Pass |

Do it again after a big change to a screen. In the Android and iOS apps, pinch zoom is off (as in a native app), so Text size is how students make text bigger there. Android's own font size also scales the app's text.
