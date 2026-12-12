#!/usr/bin/env bash
# Tests for scripts/spec_diff.py, which the daily API document job (.github/workflows/spec.yml)
# runs, against small documents in a temporary directory.   bash .github/scripts/spec-diff.test.sh
# PYTHON picks the interpreter (python3 when unset); the script needs only the standard library.

# The expected report lines quote names in backticks, literally.
# shellcheck disable=SC2016

set -euo pipefail

script="$(cd "$(dirname "$0")/../.." && pwd)/scripts/spec_diff.py"
python="${PYTHON:-python3}"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
cd "$work"
failures=0

check() {
  local name="$1"
  shift
  if "$@"; then
    echo "ok - $name"
  else
    echo "not ok - $name"
    failures=$((failures + 1))
  fi
}

# Runs spec_diff.py; its exit status is in $status and its output in out.txt.
diff_spec() {
  status=0
  "$python" "$script" "$@" > out.txt 2>&1 || status=$?
}
exited() { [ "$status" = "$1" ]; }
says() { grep -qF -- "$1" out.txt; }

# One account call, one Trade copier call and one webhook call: the three parts of the API.
cat > snapshot.json << 'EOF'
{
  "openapi": "3.1.0",
  "paths": {
    "/v1/accounts/{account}": {
      "parameters": [{ "name": "account", "in": "path" }],
      "get": { "operationId": "account", "responses": {} }
    },
    "/v1/copiers": { "get": { "operationId": "list_copiers", "responses": {} } },
    "/v1/webhooks": { "post": { "operationId": "create_webhook", "summary": "Add", "responses": {} } }
  },
  "components": { "schemas": { "Account": { "type": "object" }, "Copier": { "type": "object" } } },
  "x-brokersocket": {
    "errors": [{ "code": "not_found", "status": 404 }],
    "retcodes": [{ "code": 10009, "name": "DONE", "price": 1.0 }]
  }
}
EOF

# The published document is minified and writes 1.0 as 1.
jq -c '.["x-brokersocket"].retcodes[0].price = 1' snapshot.json > same.json
diff_spec snapshot.json same.json --report report.md
check "the same document, minified, matches" exited 0
check "  and counts every part's operations" says "3 operations: accounts 1, copiers 1, webhooks 1"

jq '
  .paths["/v1/copiers/{copier}"] = { "delete": { "operationId": "delete_copier", "responses": {} } }
  | .paths["/v1/webhooks"].post.summary = "Add a webhook endpoint"
  | .paths["/v1/accounts/{account}"].parameters[0].description = "The account id"
  | .paths["/v1/history"] = { "get": .paths["/v1/copiers"].get }
  | del(.paths["/v1/copiers"])
  | del(.components.schemas.Copier)
  | .components.schemas.Webhook = { "type": "object" }
  | .info = { "title": "Brokersocket API" }
  | .["x-brokersocket"].errors += [{ "code": "rate_limited", "status": 429 }]
' snapshot.json > changed.json
diff_spec snapshot.json changed.json --report report.md
check "a changed document differs" exited 1
check "  counts the operations, control ones included" says "4 operations (the snapshot has 3): accounts 1, webhooks 1, copiers 1, history 1"
check "  an added control operation" says '- added `delete_copier`: DELETE /v1/copiers/{copier}'
check "  a moved operation" says '- moved `list_copiers`: GET /v1/copiers to GET /v1/history'
check "  a changed operation, with what changed" says '- changed `create_webhook` (POST /v1/webhooks): summary'
check "  a path's shared parameters" says '- changed `account` (GET /v1/accounts/{account}): path parameters'
check "  schemas" says '- removed `Copier`'
check "  another part of the document" says "Also changed: info."
check "  error codes" says '- added `rate_limited`: status 429'
check "  the same report in the file" cmp -s out.txt report.md

jq 'del(.paths["/v1/webhooks"])' snapshot.json > removed.json
diff_spec snapshot.json removed.json
check "a removed operation differs" exited 1
check "  and is listed" says '- removed `create_webhook`: POST /v1/webhooks'
check "  with the count" says "2 operations (the snapshot has 3): accounts 1, copiers 1"

rm -f report.md
echo '<!DOCTYPE html><title>Access denied</title>' > blocked.json
diff_spec snapshot.json blocked.json --report report.md
check "a page that isn't JSON is an error, not a change" exited 2
check "  naming the file" says "blocked.json:"
check "  without a report" test ! -e report.md

jq '.paths = {}' snapshot.json > empty.json
diff_spec snapshot.json empty.json
check "a document without operations is an error" exited 2
check "  saying so" says "empty.json is not the API document: no operations"

jq '.paths["/v1/webhooks"].post.operationId = "account"' snapshot.json > twice.json
diff_spec snapshot.json twice.json
check "a duplicate operationId is an error" exited 2
check "  saying which" says "operationId account is used twice"

jq 'del(.paths["/v1/copiers"].get.operationId)' snapshot.json > anonymous.json
diff_spec snapshot.json anonymous.json
check "an operation without an id is an error" exited 2
check "  saying which" says "GET /v1/copiers has no operationId"

jq 'del(.["x-brokersocket"])' snapshot.json > bare.json
diff_spec snapshot.json bare.json
check "a document without the error table is an error" exited 2

jq '.paths["/v1/copiers"] = "oops"' snapshot.json > odd.json
diff_spec snapshot.json odd.json
check "an unexpected shape is an error, not a change" exited 2

diff_spec snapshot.json missing.json
check "a missing file is an error" exited 2

jq -cS . snapshot.json > minified.json
diff_spec --fingerprint minified.json
check "the fingerprint ignores whitespace and key order" test "$(cat out.txt)" = "$("$python" "$script" --fingerprint snapshot.json)"

if [ "$failures" -gt 0 ]; then
  echo "$failures failed"
  exit 1
fi
echo "all passed"
