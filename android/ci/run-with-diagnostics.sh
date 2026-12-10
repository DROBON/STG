#!/usr/bin/env bash
# Relay concise failure details to a GitHub check annotation when logs are unavailable.
# Use only with commands that do not print credentials; never upload these logs.
set -uo pipefail
log="$(mktemp "${RUNNER_TEMP:-/tmp}/stg-ci.XXXXXX")"
trap 'rm -f "$log"' EXIT
# Maven Central occasionally rate-limits GitHub runners. Retry only explicit
# HTTP 429 failures, not compilation, test, lint or arbitrary network errors.
# Preserve the final command exit code and emit diagnostics if retries exhaust.
for attempt in 1 2 3; do
  "$@" 2>&1 | tee "$log"
  status=${PIPESTATUS[0]}
  if [ "$status" -eq 0 ] || [ "$attempt" -eq 3 ] || ! grep -q 'Received status code 429' "$log"; then
    break
  fi
  echo "::notice::Dependency endpoint rate limited this runner; retrying attempt $((attempt + 1)) of 3"
  sleep $((attempt * 15))
done
if [ "$status" -ne 0 ]; then
  # One annotation avoids GitHub's per-step annotation limit. Gradle places
  # root causes near the top, not at the tail of a long Java stack trace.
  detail=$(grep -E -A 4 'What went wrong|Caused by:|Could not |FAILURE:|^e: |^error:|error: |failed|FAILED' "$log" | head -n 35 || true)
  if [ -z "$detail" ]; then detail=$(tail -n 12 "$log"); fi
  detail=${detail//'%'/'%25'}
  detail=${detail//$'\r'/'%0D'}
  detail=${detail//$'\n'/'%0A'}
  echo "::error::Command failed (exit $status). Diagnostic excerpt:%0A$detail"
fi
exit "$status"
