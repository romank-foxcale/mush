#!/bin/sh
# Copy the read-only login into the writable home, run the command, then copy the login back out so mush can
# keep a token the CLI refreshed (plan D12). MUSH_LOGIN is the login's path relative to $HOME, or empty.
set -u
if [ -n "${MUSH_LOGIN:-}" ] && [ -f /run/mush/login/in ]; then
  mkdir -p "$(dirname "$HOME/$MUSH_LOGIN")"
  cp /run/mush/login/in "$HOME/$MUSH_LOGIN"
  chmod 600 "$HOME/$MUSH_LOGIN"
fi
"$@"
rc=$?
if [ -n "${MUSH_LOGIN:-}" ] && [ -f "$HOME/$MUSH_LOGIN" ] && [ -d /run/mush/login/out ]; then
  cp "$HOME/$MUSH_LOGIN" /run/mush/login/out/login 2>/dev/null || true
fi
exit $rc
