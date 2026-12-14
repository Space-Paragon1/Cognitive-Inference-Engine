# Security

## Reporting a problem

Please don't open a public issue. Email **alexaumeasa4dev@gmail.com** with what you found and how to reproduce it. You'll get an answer within a week. Please give us a reasonable time to fix it before you tell anyone else.

## How CLR protects accounts

**Passwords and sign-ins**

- Passwords are stored as Argon2 hashes. A sign-in with an unknown email runs the same hash check, so the response time doesn't show whether an account exists.
- Access tokens are JWTs that last 15 minutes and name their sign-in. Every request checks that the sign-in still exists.
- Refresh tokens are random 256-bit values, stored as SHA-256 hashes. They change on every use, and using an old one after 30 seconds ends the sign-in.
- Reset links, email confirmation links, pairing codes and device keys are single-use or expiring, and stored only as hashes.
- A hosted engine refuses to start with the built-in JWT secret, and logs a warning if the secret is shorter than 32 characters.

**Rate limits**

Every sign-in, account, pairing and feedback route has a limit, checked before any slow work. `tests/test_security.py` fails if a route is added without one.

| What | Limit | Per |
|---|---|---|
| Sign in | 10 / 15 min, and 50 / 15 min | email, and address |
| Sign up | 20 / hour | address |
| Forgot password | 5 / hour, and 20 / hour | email, and address |
| Reset link check and use | 30 / 15 min | address |
| Email confirmation | 5 sends / hour, and 30 checks / 15 min | account, and address |
| Renew a sign-in | 30 / 15 min | refresh token |
| Sign out | 120 / 15 min | address |
| Account, sign-ins, paired devices | 300 / 15 min | account |
| Claim a pairing code | 20 / 15 min | address |
| Export my data | 10 / hour | account |
| Delete my account | 5 / 15 min | account |
| Feedback | 5 / hour | account |

Limits are kept in the engine's memory, which works for one engine process. Move them to a shared store such as Redis before running more than one.

**Headers**

- **Engine:** `default-src 'none'; frame-ancestors 'none'`, `nosniff`, `no-referrer`, and HSTS when hosted. Sign-in and pairing answers carry `Cache-Control: no-store`. Cross-origin requests never carry credentials, since sign-ins use the Authorization header and not cookies. The interactive API docs are off on a hosted engine.
- **Web app (Caddy):**
  - **Content-Security-Policy:** built from the page at deploy time by `frontend/scripts/csp.mjs`. It allows scripts from the app itself plus the theme script, matched by its hash (no `unsafe-inline` or `unsafe-eval`), and connections only to the app and its engine. CI checks the served policy against the served page.
  - **Other headers:** HSTS, `X-Frame-Options: DENY`, `nosniff`, `Cross-Origin-Opener-Policy: same-origin` and a Permissions-Policy that turns off the camera, microphone, location and payments.

**Dependencies**

- CI fails on known vulnerabilities: `pip-audit` checks the engine's packages, and `npm audit` (high and critical, runtime packages) checks the app and the VS Code extension.
- Updates are made by hand and committed under the maintainer's name: there is no Dependabot. The CI audits above are what catch a vulnerable package.

**Secrets**

- Secrets live only in Railway's service variables or a local `.env`, which git ignores.
- `.gitignore` also covers signing keys (`*.jks`, `*.keystore`, `keystore.properties`) and SQLite's side files.
- `python scripts/check_secrets.py` looks for API keys, tokens, private keys, database URLs with passwords, signing passwords and key files. The test suite runs it on every push. `--history` checks every commit; the last review (12 December 2026) found nothing.

## Known and accepted

- **Sign-up says when an email already has an account.** The alternative is to email the address and finish sign-up from the link. That needs email delivery, which isn't set up yet. Until then, sign-up is limited to 20 an hour per address. Sign-in, forgot-password and resend-confirmation don't reveal it.
- **Limits are per engine process** (see above).
