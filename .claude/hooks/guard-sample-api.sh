#!/usr/bin/env bash
# Blocks shell commands that talk to the counted sample-request API directly.
# Fails closed: any problem reading the host or the hook input blocks the call (exit 2).
dir="$(cd "$(dirname "$0")" && pwd)"
host="$(tr -d '[:space:]' < "$dir/sample-api-host.txt" 2>/dev/null)"
if [ -z "$host" ]; then
  echo "Blocked: $dir/sample-api-host.txt is missing or empty; put the sample API host there." >&2
  exit 2
fi
if ! cmd="$(jq -er '.tool_input.command')"; then
  echo "Blocked: request guard could not read the hook input (is jq installed?)." >&2
  exit 2
fi
if printf '%s' "$cmd" | grep -qiF -- "$host"; then
  echo "Blocked: direct calls to $host are counted sample requests. Use the sample client (cache, ledger, cap) and ask Marcel first." >&2
  exit 2
fi
# The cockpit's send endpoint is Marcel's approval button: a shell command must never press it.
if printf '%s' "$cmd" | grep -qiF -- "/api/send/"; then
  echo "Blocked: the cockpit's send endpoint is Marcel's approval button. Only his click in the cockpit page may call it." >&2
  exit 2
fi
exit 0
