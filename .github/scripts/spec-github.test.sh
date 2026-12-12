#!/usr/bin/env bash
# Tests for spec-github.sh, with a fake gh on PATH and a local bare repository as origin, so
# nothing reaches GitHub.   bash .github/scripts/spec-github.test.sh
#
# The same file is in brokersocket-node and brokersocket-python: change both.

set -euo pipefail

helper="$(cd "$(dirname "$0")" && pwd)/spec-github.sh"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
failures=0

# The fake gh logs each call to $FAKE/calls. It prints $FAKE/pr-number for `pr list` (what the
# real one prints after --jq) and $FAKE/issues for `issue list`. A $FAKE/fail file makes the call
# named on its first line fail, with the rest of the file on stderr.
mkdir -p "$work/bin"
cat > "$work/bin/gh" << 'EOF'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "$FAKE/calls"
if [ -f "$FAKE/fail" ] && [ "$(head -n 1 "$FAKE/fail")" = "$1 $2" ]; then
  tail -n +2 "$FAKE/fail" >&2
  exit 1
fi
case "$1 $2" in
  "pr list") cat "$FAKE/pr-number" 2> /dev/null || true ;;
  "issue list") cat "$FAKE/issues" 2> /dev/null || echo "[]" ;;
  "pr create") echo "https://github.com/example/sdk/pull/9" ;;
  "issue create") echo "https://github.com/example/sdk/issues/12" ;;
esac
EOF
chmod +x "$work/bin/gh"
export PATH="$work/bin:$PATH"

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

fails() { ! "$@"; }
called() { grep -qxF -- "$1" "$FAKE/calls"; }
not_called() { ! grep -q -- "$1" "$FAKE/calls" 2> /dev/null; }

# A fresh fake and a clone of a fresh origin whose main has one file.
setup() {
  export FAKE="$work/fake-$1"
  mkdir -p "$FAKE"
  : > "$FAKE/calls"
  git init --quiet --bare "$work/origin-$1.git"
  git clone --quiet "$work/origin-$1.git" "$work/repo-$1" 2> /dev/null
  cd "$work/repo-$1"
  git switch --quiet -c main
  echo '{"v": 1}' > openapi.json
  git add openapi.json
  git -c user.name=t -c user.email=t@example.com commit --quiet -m "initial"
  git push --quiet origin main
  echo "body" > "$work/body.md"
}

# A day's run: main checked out, the document regenerated and staged. Each day commits at a new
# time, so pushing a commit with the same files would still move origin's branch.
day=0
regenerate() {
  day=$((day + 1))
  export GIT_AUTHOR_DATE="2026-01-$((10 + day))T05:17:00Z" GIT_COMMITTER_DATE="2026-01-$((10 + day))T05:17:00Z"
  git switch --quiet --detach main
  echo "{\"v\": $1}" > openapi.json
  git add openapi.json
}

origin_head() { git --git-dir="$work/origin-$1.git" rev-parse --verify --quiet "refs/heads/spec/update"; }
has_branch() { origin_head "$1" > /dev/null; }

run() { bash "$helper" "$@" > "$FAKE/out" 2>&1; }

# Pull requests
setup pr
regenerate 2
check "the first change pushes the branch and opens the pull request" run pull-request spec/update "Update the API document snapshot" "$work/body.md" "spec: tests passed" "spec: tests failed"
check "  origin has the branch" has_branch pr
check "  gh pr create with the base, title and label" called "pr create --head spec/update --base main --title Update the API document snapshot --body-file $work/body.md --label spec: tests passed"
first_push="$(origin_head pr)"

: > "$FAKE/calls"
echo 7 > "$FAKE/pr-number"
regenerate 2
check "the same change the next day updates the open pull request" run pull-request spec/update "Update the API document snapshot" "$work/body.md" "spec: tests failed" "spec: tests passed"
check "  without pushing again" test "$(origin_head pr)" = "$first_push"
check "  and says so" grep -q "already has these files" "$FAKE/out"
check "  gh pr edit swaps the labels" called "pr edit 7 --title Update the API document snapshot --body-file $work/body.md --add-label spec: tests failed --remove-label spec: tests passed"
check "  no second pull request" not_called "pr create"

: > "$FAKE/calls"
regenerate 3
check "a newer change pushes the branch again" run pull-request spec/update "Update the API document snapshot" "$work/body.md" "spec: tests passed"
check "  origin's branch moved" test "$(origin_head pr)" != "$first_push"
check "  gh pr edit without a label to remove" called "pr edit 7 --title Update the API document snapshot --body-file $work/body.md --add-label spec: tests passed"

: > "$FAKE/calls"
rm "$FAKE/pr-number"
printf 'pr create\npull request create failed: GraphQL: GitHub Actions is not permitted to create or approve pull requests (createPullRequest)\n' > "$FAKE/fail"
regenerate 4
check "a refused pull request fails the run" fails run pull-request spec/update "Update the API document snapshot" "$work/body.md" "spec: tests passed"
check "  with gh's message" grep -q "not permitted to create or approve pull requests" "$FAKE/out"
rm "$FAKE/fail"

: > "$FAKE/calls"
git remote set-url origin "$work/missing.git"
regenerate 5
check "an unreachable origin fails the run" fails run pull-request spec/update "Update the API document snapshot" "$work/body.md" "spec: tests passed"
check "  before any pull request call" not_called "pr "

# Issues
setup issues
title="Regenerating from the API document failed"
echo '[{"number": 3, "title": "Something else"}]' > "$FAKE/issues"
check "a first failure opens an issue" run open-issue "$title" "$work/body.md"
check "  gh issue create" called "issue create --title $title --body-file $work/body.md"

: > "$FAKE/calls"
echo "[{\"number\": 7, \"title\": \"$title\"}, {\"number\": 3, \"title\": \"Something else\"}, {\"number\": 6, \"title\": \"$title\"}]" > "$FAKE/issues"
check "a repeated failure updates the oldest open issue" run open-issue "$title" "$work/body.md"
check "  gh issue edit on #6" called "issue edit 6 --body-file $work/body.md"
check "  no new issue" not_called "issue create"
check "  warns about the duplicate" grep -q "::warning::.*#7. Close them as duplicates of #6" "$FAKE/out"

: > "$FAKE/calls"
echo "[{\"number\": 5, \"title\": \"$title (old)\"}]" > "$FAKE/issues"
check "a similar title is not the same issue" run open-issue "$title" "$work/body.md"
check "  gh issue create" called "issue create --title $title --body-file $work/body.md"

: > "$FAKE/calls"
printf 'issue list\nHTTP 502\n' > "$FAKE/fail"
check "an unreadable issue list fails the run" fails run open-issue "$title" "$work/body.md"
check "  without opening an issue" not_called "issue create"
rm "$FAKE/fail"

: > "$FAKE/calls"
echo "[]" > "$FAKE/issues"
for _ in $(seq 2000); do echo "A long test log line, repeated to pass GitHub's body limit."; done > "$work/long.md"
check "a body over GitHub's limit is cut to fit" run open-issue "$title" "$work/long.md"
check "  gh issue create with the cut copy" called "issue create --title $title --body-file $work/long.md.fitted"
check "  under 65536 characters" test "$(wc -c < "$work/long.md.fitted")" -lt 65536
check "  says where the rest is" grep -q "the whole report is in the run log" "$work/long.md.fitted"

: > "$FAKE/calls"
echo "[{\"number\": 7, \"title\": \"$title\"}, {\"number\": 6, \"title\": \"$title\"}]" > "$FAKE/issues"
check "a fix closes every open issue with the title" run close-issues "$title" "Fixed in run 1."
check "  #6" called "issue close 6 --comment Fixed in run 1."
check "  #7" called "issue close 7 --comment Fixed in run 1."

: > "$FAKE/calls"
echo "[]" > "$FAKE/issues"
check "with no open issue, nothing is closed" run close-issues "$title" "Fixed."
check "  no gh issue close" not_called "issue close"

check "a wrong call prints the usage and fails" fails run open-issue "$title"
check "  the usage" grep -q "usage: spec-github.sh" "$FAKE/out"

if [ "$failures" -gt 0 ]; then
  echo "$failures failed"
  exit 1
fi
echo "all passed"
