#!/usr/bin/env bash
# =============================================================
#  Falfruit — Server-side redeploy script
#  Run automatically by qdeploy from your local machine.
#  Can also be run manually: sudo bash /var/www/falfruit/redeploy.sh
# =============================================================
set -euo pipefail

APP=/var/www/falfruit
VENV=$APP/venv/bin
GIT_SSH="ssh -i $APP/.ssh/deploy_key -o StrictHostKeyChecking=no"

GREEN='\033[0;32m'; CYAN='\033[0;36m'; RED='\033[0;31m'; NC='\033[0m'
ok()  { echo -e "${GREEN}[OK]${NC}    $*"; }
inf() { echo -e "${CYAN}[..]${NC}    $*"; }
die() { echo -e "${RED}[FAIL]${NC} $*" >&2; exit 1; }

echo ""
echo -e "${CYAN}=== Falfruit Redeploy ===${NC}  $(date '+%Y-%m-%d %H:%M:%S')"
echo ""

# 1. Pull latest code (fetch + reset so local modifications never block a deploy)
inf "Pulling latest code from GitHub..."
cd "$APP"
GIT_SSH_COMMAND="$GIT_SSH" git fetch origin main 2>&1
git reset --hard origin/main
git clean -fd cache/ 2>/dev/null || true   # wipe any stale cache files
COMMIT=$(git log -1 --format="%h %s")
ok "Code updated → $COMMIT"

# 2. Install any new Python packages
inf "Checking Python dependencies..."
$VENV/pip install -r "$APP/requirements.txt" -q
ok "Dependencies up to date."

# 3. Run migrations — auto-recover if DB is corrupted
inf "Running migrations..."
migrate_output=$($VENV/python "$APP/manage.py" migrate --noinput 2>&1 || true)
if echo "$migrate_output" | grep -q "malformed\|DatabaseError\|OperationalError"; then
    echo "[!!] DB corrupted — rebuilding..."
    mv "$APP/db.sqlite3" "$APP/db.sqlite3.bak.$(date +%s)" 2>/dev/null || true
    $VENV/python "$APP/manage.py" migrate --noinput 2>&1
    $VENV/python "$APP/manage.py" createsuperuser --noinput \
        --username admin --email chaulagainavishek14@gmail.com 2>/dev/null || true
    $VENV/python "$APP/manage.py" shell -c \
        "from django.contrib.auth.models import User; u=User.objects.get(username='admin'); u.set_password('Falfruit@2024'); u.save()" 2>/dev/null || true
    chown www-data:www-data "$APP/db.sqlite3"
    echo "[OK] DB rebuilt — login: admin / Falfruit@2024"
fi
ok "Migrations done."

# 4. Collect static files only if any changed
inf "Collecting static files..."
$VENV/python "$APP/manage.py" collectstatic --noinput --clear -v 0 2>&1   | tail -1
ok "Static files ready."

# 5. Fix permissions on any new files
chown -R www-data:www-data "$APP/staticfiles" "$APP/logs" 2>/dev/null || true

# 6. Reload gunicorn (graceful — zero downtime, no requests dropped)
inf "Reloading Gunicorn (zero downtime)..."
systemctl reload falfruit 2>/dev/null || systemctl restart falfruit
sleep 1
systemctl is-active falfruit > /dev/null || die "Gunicorn failed to start!"
ok "Gunicorn reloaded."

echo ""
echo -e "${GREEN}Deploy complete in $SECONDS seconds.${NC}"
echo -e "  Commit : $COMMIT"
echo -e "  Live at: http://$(hostname -I | awk '{print $1}')"
echo ""
