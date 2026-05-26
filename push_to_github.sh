#!/bin/bash
set -euo pipefail

REMOTE_URL="${REMOTE_URL:-git@github.com:junxie01/fish_guard.git}"
BRANCH="${BRANCH:-main}"
COMMIT_MESSAGE="${COMMIT_MESSAGE:-Initial fish_guard release}"

cd "$(dirname "$0")"

if [ ! -d .git ]; then
    git init
fi

git branch -M "$BRANCH"

if git remote get-url origin >/dev/null 2>&1; then
    git remote set-url origin "$REMOTE_URL"
else
    git remote add origin "$REMOTE_URL"
fi

git add .

if git diff --cached --quiet; then
    echo "No local changes to commit."
else
    git commit -m "$COMMIT_MESSAGE"
fi

git push -u origin "$BRANCH"
