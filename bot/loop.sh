#!/usr/bin/env bash
# Scan on every 10-minute mark for LOOP_MINUTES, saving after each scan.
# GitHub's own schedule is best-effort (it skipped most runs), so one long job does the timing instead.
# Needs: REMOTE (push URL for the data branch). Optional: TEST_ALERT=true, LOOP_MINUTES, INTERVAL, BRANCH.
set -uo pipefail
interval="${INTERVAL:-600}"
end=$(( $(date +%s) + ${LOOP_MINUTES:-330} * 60 ))
branch="${BRANCH:-main}"
first=1
req_hash="$(sha1sum requirements.txt | cut -c1-40)"

while :; do
  started=$(date +%s)
  args=()
  if [ "$first" = 1 ] && [ "${TEST_ALERT:-false}" = "true" ]; then args+=(--test-alert); fi
  echo "::group::scan $(date -u +%H:%MZ)"
  timeout 480 python bot/scan.py --data datadir --config config.yml "${args[@]}" || echo "scan failed (exit $?)"
  if [ -f datadir/meta.json ]; then
    bash bot/save_data.sh datadir "$REMOTE" || echo "save failed"
  fi
  echo "::endgroup::"
  first=0

  # pick up config or code you pushed in the meantime
  if git fetch -q --depth=1 origin "$branch" 2>/dev/null; then
    git reset -q --hard FETCH_HEAD
    new_hash="$(sha1sum requirements.txt | cut -c1-40)"
    if [ "$new_hash" != "$req_hash" ]; then pip install -q -r requirements.txt && req_hash="$new_hash"; fi
  fi

  next=$(( (started / interval + 1) * interval ))   # the next 10-minute mark
  if [ "$next" -ge "$end" ]; then break; fi
  wait=$(( next - $(date +%s) ))
  if [ "$wait" -gt 0 ]; then sleep "$wait"; fi
done
echo "Loop finished."
