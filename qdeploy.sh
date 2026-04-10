#!/usr/bin/env bash
# Falfruit Quick Deploy
# Usage:  bash qdeploy.sh "your commit message"
# Example: bash qdeploy.sh "fix: order button crash on mobile"

VPS="mozart@116.203.166.249"

GREEN='[0;32m'; CYAN='[0;36m'; YELLOW='[1;33m'; RED='[0;31m'; BOLD='[1m'; NC='[0m'
ok()   { echo -e "${GREEN}[OK]${NC}  $*"; }
inf()  { echo -e "${CYAN}[..]${NC}  $*"; }
warn() { echo -e "${YELLOW}[!!]${NC}  $*"; }
die()  { echo -e "${RED}[FAIL]${NC} $*" >&2; exit 1; }

echo ""
echo -e "${BOLD}${CYAN}  Falfruit Quick Deploy${NC}"
echo "  --------------------------------"

MSG="${1:-}"
if [[ -z "$MSG" ]]; then
  CHANGED=$(git diff --cached --name-only 2>/dev/null; git diff --name-only 2>/dev/null; git ls-files --others --exclude-standard 2>/dev/null)
  if [[ -z "$CHANGED" ]]; then
    warn "No changes to deploy."
    exit 0
  fi
  MSG="update: $(echo "$CHANGED" | head -3 | tr '
' ',' | sed 's/,$//')"
fi

inf "Staging all changes..."
git add -A

if git diff --cached --quiet; then
  warn "Nothing new to commit -- pushing and redeploying anyway."
else
  inf "Committing: ${MSG}"
  git commit -m "$MSG" || die "git commit failed"
  ok "Committed."
fi

inf "Pushing to GitHub..."
git push origin main || die "git push failed. Check your GitHub credentials."
ok "Pushed to GitHub."

inf "Deploying to VPS (${VPS})..."
echo ""
ssh -o StrictHostKeyChecking=accept-new -o ConnectTimeout=10 "$VPS"   "echo zdthmbcfg | sudo -S bash /var/www/falfruit/redeploy.sh 2>&1"   || die "VPS deploy failed. SSH in and check: journalctl -u falfruit -n 30"

echo ""
echo -e "${BOLD}${GREEN}  Done! Your fix is live.${NC}"
echo -e "  Site: http://116.203.166.249"
echo ""
