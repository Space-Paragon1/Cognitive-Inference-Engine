# Store images

Screenshots and promo art for the browser extension and the LMS connector, for
the Chrome Web Store, Firefox Add-ons (addons.mozilla.org) and Edge Add-ons.

They are made from the extensions' own pages with sample data (the sample
student, Sam), not drawn by hand. After changing the popup, the blocked page,
the connector's options or the app's task list, make them again from the repo
root (needs Chrome and `npm ci` in `frontend/`):

```bash
node plugins/scripts/store-images.mjs
```

`node plugins/scripts/check-store-images.mjs` (run in CI) checks the sizes and
that each is a 24-bit PNG with no alpha channel, which the Chrome Web Store
requires. `images.json` lists each image with a description for its alt text.

## Where each one goes

| File | Chrome Web Store | Firefox Add-ons | Edge Add-ons |
|---|---|---|---|
| `*/screenshot-N.png` (1280 × 800) | Screenshots | Screenshots | Screenshots |
| `*/promo-small.png` (440 × 280) | Small promo tile (required) | Not used | Small promotional tile |
| `*/marquee.png` (1400 × 560) | Marquee promo tile (optional) | Not used | Large promotional tile |

### Browser extension (`browser-extension/`)

1. The popup over a course page: load, context and what makes it up.
2. Focus mode running in the popup.
3. A distracting site paused during focus mode.

### LMS connector (`lms-connector/`)

1. Imported deadlines in the CLR task list, the one due today on top.
2. The connector's options: connected, a school's own Canvas, deadlines on.
