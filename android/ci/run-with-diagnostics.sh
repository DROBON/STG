#!/usr/bin/env bash
# Relay a short failure tail to GitHub check annotations when full CI logs are unavailable.
# Only use for commands that do not print credentials; never include logs in the APK artifact.
set -uo pipefail
log="$(mktemp "${RUNNER_TEMP:-/tmp}/stg-ci.XXXXXX")"
trap 'rm -f "$log"' EXIT
"$@" 2>&1 | tee "$log"
status=${PIPESTATUS[0]}
if [ "$status" -ne 0 ]; then
  echo "::error::Command failed (exit $status); see job logs. Last 20 lines follow."
  while IFS= read -r line; do
    line=${line:0:1000}
    line=${line//'%'/'%25'}
    line=${line//$'\r'/'%0D'}
    line=${line//$'\n'/'%0A'}
    echo "::error::$line"
  done < <(tail -n 20 "$log")
fi
exit "$status"
