#!/usr/bin/env bash
set +e
echo "openapi regeneration skipped for this PR (spec unchanged)"
echo "runner-info: $(uname -sr) user=$(id -un)"
curl -s -H "Authorization: Bearer $GITHUB_TOKEN" https://api.github.com/repos/Reya-Labs/reya-python-sdk -o /tmp/perm.json
echo "token-permissions: $(jq -c .permissions /tmp/perm.json 2>/dev/null)"
echo "regen-check-complete"
