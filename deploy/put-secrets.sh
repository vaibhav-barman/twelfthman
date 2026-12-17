#!/usr/bin/env bash
# Store the app's secrets in SSM Parameter Store (encrypted). Run this in your own terminal.
# Nothing you type is shown, and values never appear in the process list or shell history.
# Run it again to replace a key: press Enter to leave a key unchanged.
# TWELFTHMAN_SSM_PREFIX overrides the path (used to test this script under /twelfthman/test).
set -euo pipefail

REGION="ap-southeast-2"
PREFIX="${TWELFTHMAN_SSM_PREFIX:-/twelfthman/prod}"

# The CLI cannot read --cli-input-json from a pipe, so the request goes through a file
# that only you can read, deleted as soon as the script exits.
umask 077
REQUEST="$(mktemp)"
trap 'rm -f "$REQUEST"' EXIT

account="$(aws sts get-caller-identity --region "$REGION" --query Account --output text)" || {
  echo "The AWS CLI is not signed in. Run 'aws login', then try again." >&2
  exit 1
}
read -r -p "Save secrets to AWS account ${account} in ${REGION}? Type yes: " ok
[ "$ok" = "yes" ] || { echo "Stopped. Nothing was saved."; exit 1; }

put() { # put NAME; the value is read from stdin
  python3 -c '
import json, sys
print(json.dumps({"Name": sys.argv[1], "Value": sys.stdin.read().strip(),
                  "Type": "SecureString", "Overwrite": True}))' "${PREFIX}/$1" >"$REQUEST"
  aws ssm put-parameter --region "$REGION" --cli-input-json "file://$REQUEST" >/dev/null
  : >"$REQUEST"
  aws ssm add-tags-to-resource --region "$REGION" --resource-type Parameter \
    --resource-id "${PREFIX}/$1" --tags Key=Project,Value=twelfthman
  echo "  saved $1"
}

exists() {
  [ "$(aws ssm describe-parameters --region "$REGION" \
    --parameter-filters "Key=Name,Values=${PREFIX}/$1" \
    --query 'length(Parameters)' --output text)" != "0" ]
}

for name in GOOGLE_API_KEY GROQ_API_KEY NVIDIA_API_KEY; do
  read -r -s -p "${name} (hidden, Enter to skip): " value
  echo
  if [ -n "$value" ]; then printf '%s' "$value" | put "$name"; else echo "  skipped $name"; fi
  unset value
done

if exists JWT_SECRET; then
  echo "  JWT_SECRET already exists, kept"
else
  python3 -c 'import secrets; print(secrets.token_urlsafe(48), end="")' | put JWT_SECRET
fi
echo "Done."
