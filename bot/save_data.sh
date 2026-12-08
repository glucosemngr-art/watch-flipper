#!/usr/bin/env bash
# Save the data folder as the single commit on the "data" branch.
# The dashboard writes notes.enc to that branch too, so take its newest copy
# right before pushing, and only push if nobody changed the branch meanwhile.
set -euo pipefail
dir="$1"; remote="$2"
cd "$dir"
rm -f ./*.tmp

for attempt in 1 2 3 4 5; do
  rm -rf .git
  git init -q
  git config user.name "watch-flipper-bot"
  git config user.email "watch-flipper-bot@users.noreply.github.com"
  base=""
  if git fetch -q --depth=1 "$remote" data 2>/dev/null; then
    base="$(git rev-parse FETCH_HEAD)"
    if git cat-file -e FETCH_HEAD:notes.enc 2>/dev/null; then
      # same key on both sides: take the dashboard's newest notes. Different (a passphrase was just
      # set and this run encrypted everything): keep the encrypted copy made here
      if [ "$(git show FETCH_HEAD:meta.json 2>/dev/null)" = "$(cat meta.json)" ]; then
        git show FETCH_HEAD:notes.enc > notes.enc
      fi
    else
      rm -f notes.enc
    fi
    # lookups (dashboard photo searches) are written straight to the branch: keep the newest 20
    rm -rf lookup
    if git cat-file -e FETCH_HEAD:lookup 2>/dev/null; then
      git archive FETCH_HEAD lookup | tar -x
      ls -1 lookup/*.json 2>/dev/null | grep -v '/req-' | sort -r | tail -n +21 | xargs -r rm -f  # ids sort by time
    fi
  fi
  git add -A
  git commit -q -m "data $(date -u +%Y-%m-%dT%H:%MZ)"
  if git push -q --force-with-lease="data:${base}" "$remote" HEAD:refs/heads/data; then
    echo "Saved (attempt $attempt)."
    exit 0
  fi
  echo "Branch changed during save (a note from the dashboard?). Retrying..."
  sleep $((attempt * 2))
done
echo "Could not save data after 5 attempts." >&2
exit 1
