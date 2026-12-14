#!/usr/bin/env bash
# Makes the Android upload key and gives it to GitHub, in one go, on your own
# computer. You type the password here (it never goes in a file or the
# repository); the key file is written outside the repository, to keep in a
# safe place with the password (a password manager).
#
#   scripts/android-upload-key.sh             make the key and add the four secrets
#   scripts/android-upload-key.sh --no-github make the key only (add the secrets by hand: README)
#
# Needs keytool (comes with Android Studio's JDK or any JDK) and, for the
# secrets, the GitHub CLI signed in to an account that can edit this repository.
set -euo pipefail

dir="${CLR_KEY_DIR:-$HOME/clr-keys}"
key="$dir/clr-upload.jks"
alias=upload
github=1
[ "${1:-}" = "--no-github" ] && github=0

command -v keytool >/dev/null || { echo "keytool isn't installed: install Android Studio or a JDK first." >&2; exit 1; }
if [ "$github" = 1 ]; then
  command -v gh >/dev/null || { echo "The GitHub CLI (gh) isn't installed. Run with --no-github and add the secrets by hand." >&2; exit 1; }
  gh auth status >/dev/null 2>&1 || { echo "Sign in first: gh auth login" >&2; exit 1; }
fi
if [ -e "$key" ]; then
  echo "$key already exists. Google Play only takes bundles signed with one key, so this won't replace it." >&2
  exit 1
fi

read -r -s -p "Choose a password for the key (at least 6 characters): " pass; echo
read -r -s -p "Type it again: " again; echo
[ "$pass" = "$again" ] || { echo "The passwords don't match." >&2; exit 1; }
[ "${#pass}" -ge 6 ] || { echo "It needs at least 6 characters." >&2; exit 1; }

mkdir -p "$dir"
chmod 700 "$dir"
CLR_PASS="$pass" keytool -genkeypair -keystore "$key" -alias "$alias" -keyalg RSA -keysize 2048 \
  -validity 10000 -storepass:env CLR_PASS -keypass:env CLR_PASS -dname "CN=Cognitive Load Router" -noprompt
chmod 600 "$key"
echo "Made $key. Keep it and the password somewhere safe: Google Play only takes bundles signed with it."

if [ "$github" = 1 ]; then
  base64 < "$key" | tr -d '\n' | gh secret set ANDROID_UPLOAD_KEYSTORE_BASE64
  printf '%s' "$pass" | gh secret set ANDROID_UPLOAD_STORE_PASSWORD
  printf '%s' "$alias" | gh secret set ANDROID_UPLOAD_KEY_ALIAS
  printf '%s' "$pass" | gh secret set ANDROID_UPLOAD_KEY_PASSWORD
  echo "Added the four ANDROID_UPLOAD_* secrets. The next push to main builds a signed App Bundle."
else
  echo "Add the four secrets by hand (README, Android release signing)."
fi
