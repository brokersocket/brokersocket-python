#!/usr/bin/env bash
# The GitHub side of the daily API document job (.github/workflows/spec.yml). It keeps one pull
# request for the update branch and one open issue per title, and updates them in place, so a
# change or a failure that lasts for days doesn't open a new one every day.
#
#   spec-github.sh pull-request BRANCH TITLE BODY_FILE LABEL [OTHER_LABEL]
#       Commit what is staged to BRANCH, on top of HEAD. Push it unless origin's BRANCH already
#       has the same files, then update the open pull request from BRANCH or open one. LABEL goes
#       on and OTHER_LABEL comes off; both labels must exist.
#   spec-github.sh open-issue TITLE BODY_FILE
#       Replace the body of the oldest open issue with exactly this title, or open one.
#   spec-github.sh close-issues TITLE COMMENT
#       Close every open issue with exactly this title, with COMMENT.
#
# Needs gh (with GH_TOKEN), jq, and git with an origin to push to. BASE is the pull request's base
# branch (main when unset). Every git or gh failure stops the script with its message, so the job
# fails rather than carrying on.
#
# The same file is in brokersocket-node and brokersocket-python: change both.

set -euo pipefail
shopt -s inherit_errexit

base="${BASE:-main}"
bot_name="github-actions[bot]"
bot_email="41898282+github-actions[bot]@users.noreply.github.com"

usage() {
  echo "usage: spec-github.sh pull-request BRANCH TITLE BODY_FILE LABEL [OTHER_LABEL]" >&2
  echo "       spec-github.sh open-issue TITLE BODY_FILE" >&2
  echo "       spec-github.sh close-issues TITLE COMMENT" >&2
  exit 2
}

pull_request() {
  local branch="$1" title="$2" body label="$4" other="${5:-}"
  body="$(fitted "$3")"
  git switch --quiet -C "$branch"
  git -c user.name="$bot_name" -c user.email="$bot_email" commit --quiet -m "$title"

  local remote
  remote="$(remote_tree "$branch")"
  if [ "$remote" = "$(git rev-parse 'HEAD^{tree}')" ]; then
    echo "origin/$branch already has these files: not pushing."
  else
    git push --force origin "HEAD:refs/heads/$branch"
  fi

  local number
  number="$(gh pr list --head "$branch" --base "$base" --state open --json number --jq '.[0].number // empty')"
  if [ -n "$number" ]; then
    local edit=(--title "$title" --body-file "$body" --add-label "$label")
    if [ -n "$other" ]; then edit+=(--remove-label "$other"); fi
    gh pr edit "$number" "${edit[@]}"
    echo "Updated pull request #$number."
  else
    gh pr create --head "$branch" --base "$base" --title "$title" --body-file "$body" --label "$label"
  fi
}

# BODY_FILE, or a copy cut to GitHub's limit of 65536 characters for a body (a long test log or
# oasdiff changelog can pass it). Prints the path to use.
fitted() {
  local limit=60000
  if [ "$(wc -c < "$1")" -le "$limit" ]; then
    echo "$1"
    return
  fi
  local cut="$1.fitted"
  {
    head -c "$limit" "$1" | sed '$d' # the last line may be cut mid-character
    printf '\n\n(Cut to fit: the whole report is in the run log.)\n'
  } > "$cut"
  echo "$cut"
}

# The tree of origin's BRANCH, or nothing when origin has no such branch.
remote_tree() {
  local status=0
  git ls-remote --exit-code --heads origin "refs/heads/$1" > /dev/null || status=$?
  case "$status" in
    0)
      git fetch --quiet --no-tags --depth=1 origin "refs/heads/$1"
      git rev-parse 'FETCH_HEAD^{tree}'
      ;;
    2) ;;
    *) return "$status" ;;
  esac
}

open_issue() {
  local title="$1" body numbers
  body="$(fitted "$2")"
  numbers="$(issues_titled "$title")"
  if [ -z "$numbers" ]; then
    gh issue create --title "$title" --body-file "$body"
    return
  fi
  local first="${numbers%%$'\n'*}"
  gh issue edit "$first" --body-file "$body"
  echo "Updated issue #$first."
  local others
  others="$(tail -n +2 <<< "$numbers" | sed 's/^/#/' | paste -sd ' ' -)"
  if [ -n "$others" ]; then
    echo "::warning::Other open issues have the title \"$title\": $others. Close them as duplicates of #$first."
  fi
}

close_issues() {
  local title="$1" comment="$2" numbers number
  numbers="$(issues_titled "$title")"
  for number in $numbers; do
    gh issue close "$number" --comment "$comment"
  done
}

# Open issues with exactly this title, oldest first. Lists rather than searches: the search index
# can lag behind an issue opened moments ago.
issues_titled() {
  gh issue list --state open --limit 1000 --json number,title |
    jq -r --arg title "$1" '[.[] | select(.title == $title) | .number] | sort | .[]'
}

command="${1:-}"
if [ $# -gt 0 ]; then shift; fi
case "$command" in
  pull-request) if [ $# -lt 4 ] || [ $# -gt 5 ]; then usage; fi; pull_request "$@" ;;
  open-issue) if [ $# -ne 2 ]; then usage; fi; open_issue "$@" ;;
  close-issues) if [ $# -ne 2 ]; then usage; fi; close_issues "$@" ;;
  *) usage ;;
esac
