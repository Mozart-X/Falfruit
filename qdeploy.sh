#!/usr/bin/env bash
# =============================================================
#  Falfruit — Quick Deploy
#  Usage:  bash qdeploy.sh "your commit message"
#  Example: bash qdeploy.sh "fix: order button crash on mobile"
#
#  What it does:
#    1. Commits all your local changes
#    2. Pushes to GitHub
#    3. SSHs into the VPS and runs redeploy.sh
#       (git pull → migrate → collectstatic → graceful reload)
#  Total time: ~10-15 seconds
# =============================================================

VPS="mozart@116.203.166.249"

# ── Colours ──────────────────────────────────────────────────
GREEN='\033[0;32m'; CYAN='\033[0;36m'; YELLOW='\033[1;33m'; RED='\033[0;31m'; BOLD='\033[1m'; NC='\033[0m'
ok()   { echo -e "${GREEN}[OK]${NC}  $*"; }
inf()  { echo -e "${CYAN}[..] $*${NC}"; }
warn() { echo -e "${YELLOW}[!!]${NC}  $*"; }
die()  { echo -e "${RED}[FAIL]${NC} $*" >&2; exit 1; }

echo ""
echo -e "${BOLD}${CYAN}  Falfruit Quick Deploy${NC}"
echo -e "${CYAN}  ─────────────────────────────────${NC}"

# ── Get commit message ────────────────────────────────────────
MSG="${1:-}"
if [[ -z "$MSG" ]]; then
  # Auto-generate from changed files if no message given
  CHANGED=$(git diff --cached --name-only 2>/dev/null; git diff --name-only 2>/dev/null; git ls-files --others --exclude-standard 2>/dev/null)
  if [[ -z "$CHANGED" ]]; then
    warn "No changes to deploy."
    exit 0
  fi
  MSG="update: $(echo "$CHANGED" | head -3 | tr '\n' ', ' | sed 's/,$//')"
fi

# ── Step 1: Stage and commit ──────────────────────────────────
inf "Staging all changes..."
git add -A

# Check if there's anything to commit
if git diff --cached --quiet; then
  warn "Nothing new to commit — pushing current HEAD and redeploying anyway."
else
  inf "Committing: \"$MSG\""
  git commit -m "$MSG" || die "git commit failed"
  ok "Committed."
fi

# ── Step 2: Push to GitHub ────────────────────────────────────
inf "Pushing to GitHub..."
git push origin main || die "git push failed. Check your GitHub credentials."
ok "Pushed to GitHub."

# ── Step 3: SSH into VPS and redeploy ────────────────────────
inf "Deploying to VPS (${VPS})..."
echo ""
ssh -o StrictHostKeyChecking=no \
    -o ConnectTimeout=10 \
    "$VPS" \
    "sudo bash /var/www/falfruit/redeploy.sh" \
  || die "VPS deploy failed. SSH in and check: journalctl -u falfruit -n 30"

echo ""
echo -e "${BOLD}${GREEN}  Done! Your fix is live.${NC}"
echo -e "  Site: ${CYAN}http://116.203.166.249${NC}"
echo ""
