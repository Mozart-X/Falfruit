#!/usr/bin/env bash
# =============================================================================
#  Falfruit — Full Production Deployment Script
#  Target: Ubuntu 24.04 LTS VPS
#  Run as: sudo bash deploy.sh
# =============================================================================
set -euo pipefail   # exit on error, undefined var, or pipe failure
# NOTE: IFS left at default (space/tab/newline) so MANAGE variable word-splits correctly

# ─────────────────────────────────────────────────────────────────────────────
#  CONFIGURATION — edit these before running
# ─────────────────────────────────────────────────────────────────────────────
DOMAIN=""                                      # primary domain (leave empty if not yet purchased)
DOMAIN_WWW=""                                  # www subdomain (leave empty "" to skip)
SERVER_IP="116.203.166.249"                    # server public IP — used for direct-IP testing and fallback.
APP_USER="www-data"                            # system user that runs the app
APP_DIR="/var/www/falfruit"                    # deployment directory on server
REPO_URL="https://github.com/Mozart-X/Falfruit" # git repo URL (optional — leave empty if pushing manually)
GIT_BRANCH="main"                              # branch to deploy
GITHUB_TOKEN=""                                # GitHub PAT — injected at deploy time, not stored in git
PYTHON_BIN="python3.12"                        # Python version on server (use python3.12 for Ubuntu 24.04)
GUNICORN_WORKERS=5                             # (2 × CPU cores) + 1  →  adjust for your VPS
LOCAL_MEDIA_PATH="./media/"                    # path to media/ on YOUR LOCAL machine for rsync
SSL_EMAIL="admin@example.com"                  # email for Let's Encrypt notifications
# ─────────────────────────────────────────────────────────────────────────────

# ── Colour helpers ────────────────────────────────────────────────────────────
RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; CYAN='\033[0;36m'; NC='\033[0m'
info()    { echo -e "${CYAN}[INFO]${NC}  $*"; }
success() { echo -e "${GREEN}[OK]${NC}    $*"; }
warn()    { echo -e "${YELLOW}[WARN]${NC}  $*"; }
die()     { echo -e "${RED}[ERROR]${NC} $*" >&2; exit 1; }

# ── Must run as root ──────────────────────────────────────────────────────────
[[ $EUID -eq 0 ]] || die "Run this script as root:  sudo bash deploy.sh"

echo ""
echo -e "${CYAN}============================================================${NC}"
echo -e "${CYAN}   Falfruit — Deployment${NC}"
echo -e "${CYAN}============================================================${NC}"
echo ""

if [[ -z "${DOMAIN}" && -z "${SERVER_IP}" ]]; then
    die "You must provide either a DOMAIN or a SERVER_IP in deploy.sh"
fi

# =============================================================================
#  STEP 1 — System packages
# =============================================================================
info "Updating system and installing dependencies..."

apt-get update -qq
apt-get install -y -qq \
    python3.12 \
    python3.12-venv \
    python3.12-dev \
    python3-pip \
    python3-certbot-nginx \
    nginx \
    git \
    curl \
    rsync \
    libjpeg-dev \
    libpng-dev \
    libwebp-dev \
    zlib1g-dev \
    build-essential \
    sqlite3 \
    2>/dev/null

success "System packages installed."

# =============================================================================
#  STEP 2 — Directory structure
# =============================================================================
info "Creating directory structure at ${APP_DIR}..."

mkdir -p "${APP_DIR}"
mkdir -p "${APP_DIR}/media"
mkdir -p "${APP_DIR}/staticfiles"
mkdir -p "${APP_DIR}/logs"
mkdir -p "/run/falfruit"               # Gunicorn socket directory

# Create media subdirectories that the app expects
mkdir -p "${APP_DIR}/media/about"
mkdir -p "${APP_DIR}/media/hero"
mkdir -p "${APP_DIR}/media/logos"
mkdir -p "${APP_DIR}/media/products"
mkdir -p "${APP_DIR}/media/login"
mkdir -p "${APP_DIR}/cache"

# Ensure the log file exists so ownership can be set
touch "${APP_DIR}/logs/falfruit.log"

success "Directories created."

# =============================================================================
#  STEP 3 — Clone or pull the repository
# =============================================================================
if [[ -n "$REPO_URL" ]]; then
    # Inject GitHub token for private repos
    CLONE_URL="${REPO_URL}"
    if [[ -n "${GITHUB_TOKEN}" && "${REPO_URL}" == https://github.com/* ]]; then
        CLONE_URL="https://${GITHUB_TOKEN}@${REPO_URL#https://}"
    fi

    if [[ -d "${APP_DIR}/.git" ]]; then
        info "Repository already exists — pulling latest ${GIT_BRANCH}..."
        git -C "${APP_DIR}" fetch origin
        git -C "${APP_DIR}" reset --hard "origin/${GIT_BRANCH}"
    else
        info "Cloning repository from ${REPO_URL}..."
        git clone --branch "${GIT_BRANCH}" "${CLONE_URL}" "${APP_DIR}"
        # Remove token from git remote to avoid storing credentials on disk
        git -C "${APP_DIR}" remote set-url origin "${REPO_URL}"
    fi
    success "Code deployed from git."
else
    warn "REPO_URL is empty — skipping git clone."
    warn "Assuming project files are already in ${APP_DIR}."
    if [[ ! -f "${APP_DIR}/manage.py" ]]; then
        die "manage.py not found in ${APP_DIR}. Copy project files first, then re-run."
    fi
fi

# =============================================================================
#  STEP 4 — Python virtualenv
# =============================================================================
info "Setting up Python virtualenv..."

if [[ ! -d "${APP_DIR}/venv" ]]; then
    ${PYTHON_BIN} -m venv "${APP_DIR}/venv"
    success "Virtualenv created."
else
    success "Virtualenv already exists — skipping creation."
fi

PYTHON="${APP_DIR}/venv/bin/python"
PIP="${APP_DIR}/venv/bin/pip"
GUNICORN="${APP_DIR}/venv/bin/gunicorn"
MANAGE="${APP_DIR}/venv/bin/python ${APP_DIR}/manage.py"

info "Upgrading pip and installing requirements..."
${PIP} install --upgrade pip -q
${PIP} install -r "${APP_DIR}/requirements.txt" -q
success "Python dependencies installed."

# =============================================================================
#  STEP 5 — Environment file
# =============================================================================
info "Configuring .env..."

ENV_FILE="${APP_DIR}/.env"

if [[ ! -f "${ENV_FILE}" ]]; then
    if [[ -f "${APP_DIR}/.env.production" ]]; then
        cp "${APP_DIR}/.env.production" "${ENV_FILE}"
        success "Copied .env.production → .env"
    else
        # Create a minimal .env from scratch
        cat > "${ENV_FILE}" << 'ENVEOF'
DEBUG=False
SECRET_KEY=PLACEHOLDER
ALLOWED_HOSTS=PLACEHOLDER
CSRF_TRUSTED_ORIGINS=PLACEHOLDER
DATABASE_URL=sqlite:///db.sqlite3
SECURE_SSL_REDIRECT=False
SECURE_HSTS_SECONDS=0
SECURE_HSTS_INCLUDE_SUBDOMAINS=False
SECURE_HSTS_PRELOAD=False
SECURE_BROWSER_XSS_FILTER=True
SECURE_CONTENT_TYPE_NOSNIFF=True
SESSION_COOKIE_SECURE=False
CSRF_COOKIE_SECURE=False
ENVEOF
        warn "No .env.production found — created a minimal .env."
    fi
fi

# ── Ensure CSRF_TRUSTED_ORIGINS key exists in .env ───────────────────────────
grep -q "^CSRF_TRUSTED_ORIGINS=" "${ENV_FILE}" || echo "CSRF_TRUSTED_ORIGINS=" >> "${ENV_FILE}"

# ── For IP-only deploys, reset SSL flags that .env.production sets to True ────
if [[ -z "${DOMAIN}" ]]; then
    sed -i "s|^SECURE_SSL_REDIRECT=.*|SECURE_SSL_REDIRECT=False|"            "${ENV_FILE}"
    sed -i "s|^SESSION_COOKIE_SECURE=.*|SESSION_COOKIE_SECURE=False|"        "${ENV_FILE}"
    sed -i "s|^CSRF_COOKIE_SECURE=.*|CSRF_COOKIE_SECURE=False|"              "${ENV_FILE}"
    sed -i "s|^SECURE_HSTS_SECONDS=.*|SECURE_HSTS_SECONDS=0|"               "${ENV_FILE}"
    sed -i "s|^SECURE_HSTS_INCLUDE_SUBDOMAINS=.*|SECURE_HSTS_INCLUDE_SUBDOMAINS=False|" "${ENV_FILE}"
    sed -i "s|^SECURE_HSTS_PRELOAD=.*|SECURE_HSTS_PRELOAD=False|"            "${ENV_FILE}"
fi

# ── Generate a fresh SECRET_KEY ───────────────────────────────────────────────
info "Generating new SECRET_KEY..."
NEW_SECRET=$(${PYTHON} -c \
    "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())")
# Replace any existing SECRET_KEY line
sed -i "s|^SECRET_KEY=.*|SECRET_KEY='${NEW_SECRET}'|" "${ENV_FILE}"
success "SECRET_KEY generated."

# ── Patch ALLOWED_HOSTS ───────────────────────────────────────────────────────
HOSTS_LIST=""
[[ -n "${DOMAIN}" ]] && HOSTS_LIST="${DOMAIN}"
[[ -n "${DOMAIN_WWW}" ]] && HOSTS_LIST="${HOSTS_LIST},${DOMAIN_WWW}"
[[ -n "${SERVER_IP}" ]] && {
    if [[ -n "${HOSTS_LIST}" ]]; then HOSTS_LIST="${HOSTS_LIST},${SERVER_IP}"; else HOSTS_LIST="${SERVER_IP}"; fi
}
# Fallback to localhost if somehow empty
[[ -z "${HOSTS_LIST}" ]] && HOSTS_LIST="localhost,127.0.0.1"

sed -i "s|^ALLOWED_HOSTS=.*|ALLOWED_HOSTS=${HOSTS_LIST}|" "${ENV_FILE}"
success "ALLOWED_HOSTS set to: ${HOSTS_LIST}"

# ── Set CSRF_TRUSTED_ORIGINS (Django 4.x requires explicit scheme+host) ──────
CSRF_ORIGINS=""
[[ -n "${DOMAIN}" ]]     && CSRF_ORIGINS="https://${DOMAIN}"
[[ -n "${DOMAIN_WWW}" ]] && CSRF_ORIGINS="${CSRF_ORIGINS:+${CSRF_ORIGINS},}https://${DOMAIN_WWW}"
[[ -n "${SERVER_IP}" ]]  && CSRF_ORIGINS="${CSRF_ORIGINS:+${CSRF_ORIGINS},}http://${SERVER_IP}"
[[ -z "${CSRF_ORIGINS}" ]] && CSRF_ORIGINS="http://localhost"
sed -i "s|^CSRF_TRUSTED_ORIGINS=.*|CSRF_TRUSTED_ORIGINS=${CSRF_ORIGINS}|" "${ENV_FILE}"
success "CSRF_TRUSTED_ORIGINS set to: ${CSRF_ORIGINS}"

# ── Lock down the .env file ───────────────────────────────────────────────────
chmod 640 "${ENV_FILE}"

# =============================================================================
#  STEP 6 — Database migrations
# =============================================================================
info "Running database migrations..."
cd "${APP_DIR}"
${MANAGE} migrate --noinput
success "Migrations applied."

# =============================================================================
#  STEP 7 — Collect static files
# =============================================================================
info "Collecting static files..."
cd "${APP_DIR}"
${MANAGE} collectstatic --noinput --clear -v 0
success "Static files collected to ${APP_DIR}/staticfiles/"

# =============================================================================
#  STEP 8 — Sync media files from local machine (rsync info)
# =============================================================================
info "Media directory prepared at ${APP_DIR}/media/"
warn "Rsync media from LOCAL machine manually:"
warn "  rsync -avz --progress ./media/ ${APP_USER}@${DOMAIN:-${SERVER_IP}}:${APP_DIR}/media/"

# =============================================================================
#  STEP 9 — File ownership & permissions
# =============================================================================
info "Setting file ownership and permissions..."

chown -R "${APP_USER}:${APP_USER}" "${APP_DIR}"
find "${APP_DIR}" -type d -exec chmod 755 {} \;
find "${APP_DIR}" -type f -exec chmod 644 {} \;
chmod 755 "${APP_DIR}/manage.py"
find "${APP_DIR}/venv/bin" -type f -exec chmod 755 {} \;
chmod 640 "${APP_DIR}/.env"
[[ -f "${APP_DIR}/db.sqlite3" ]] && chmod 664 "${APP_DIR}/db.sqlite3"

success "Permissions set."

# =============================================================================
#  STEP 10 — Systemd service for Gunicorn
# =============================================================================
info "Creating systemd service: falfruit.service..."

# Pre-create log files so gunicorn can write them immediately
touch "${APP_DIR}/logs/gunicorn-access.log"
touch "${APP_DIR}/logs/gunicorn-error.log"
chown "${APP_USER}:${APP_USER}" "${APP_DIR}/logs/gunicorn-access.log" "${APP_DIR}/logs/gunicorn-error.log"

cat > /etc/systemd/system/falfruit.service << EOF
[Unit]
Description=Falfruit Gunicorn WSGI Server
After=network.target

[Service]
User=${APP_USER}
Group=${APP_USER}
WorkingDirectory=${APP_DIR}
RuntimeDirectory=falfruit
RuntimeDirectoryMode=0755
Environment=DJANGO_SETTINGS_MODULE=falfruit.settings
ExecStart=${GUNICORN} falfruit.wsgi:application \
    --workers ${GUNICORN_WORKERS} \
    --worker-class gthread \
    --threads 2 \
    --timeout 60 \
    --bind unix:/run/falfruit/gunicorn.sock \
    --access-logfile ${APP_DIR}/logs/gunicorn-access.log \
    --error-logfile ${APP_DIR}/logs/gunicorn-error.log
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable falfruit
systemctl restart falfruit
success "Gunicorn service configured."

# =============================================================================
#  STEP 11 — Nginx configuration
# =============================================================================
info "Writing Nginx site configuration..."

# ── 1. Create the HTTPS config ───────────────────────────────────────────────
cat > /etc/nginx/sites-available/falfruit << EOF
# ── Falfruit — Nginx Final Config

# HTTP -> HTTPS Redirect
server {
    listen 80;
    listen [::]:80;
    server_name ${DOMAIN} ${DOMAIN_WWW} ${SERVER_IP};

    location /.well-known/acme-challenge/ {
        root /var/www/certbot;
    }

    location / {
        $(if [[ -n "${DOMAIN}" ]]; then
            echo "return 301 https://\$host\$request_uri;"
          else
            cat << IPPROXY
        proxy_pass         http://unix:/run/falfruit/gunicorn.sock;
        proxy_set_header   Host              \$host;
        proxy_set_header   X-Real-IP         \$remote_addr;
        proxy_set_header   X-Forwarded-For   \$proxy_add_x_forwarded_for;
        proxy_set_header   X-Forwarded-Proto \$scheme;
IPPROXY
          fi)
    }
}

$(if [[ -n "${DOMAIN}" ]]; then cat << HTTPS_BLOCK
# HTTPS Main Server
server {
    listen 443 ssl;
    listen [::]:443 ssl;
    http2 on;
    server_name ${DOMAIN} ${DOMAIN_WWW};

    ssl_certificate     /etc/letsencrypt/live/${DOMAIN}/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/${DOMAIN}/privkey.pem;
    include             /etc/letsencrypt/options-ssl-nginx.conf;
    ssl_dhparam         /etc/letsencrypt/ssl-dhparams.pem;

    client_max_body_size 25M;

    location /media/ {
        alias ${APP_DIR}/media/;
        expires 30d;
    }

    location /static/ {
        alias ${APP_DIR}/staticfiles/;
        expires 1y;
        gzip_static on;
    }

    location / {
        proxy_pass         http://unix:/run/falfruit/gunicorn.sock;
        proxy_set_header   Host              \$host;
        proxy_set_header   X-Real-IP         \$remote_addr;
        proxy_set_header   X-Forwarded-For   \$proxy_add_x_forwarded_for;
        proxy_set_header   X-Forwarded-Proto \$scheme;
    }
}
HTTPS_BLOCK
fi)
EOF

# ── 2. Create a temporary HTTP-only config for initial spin-up ────────────────
#    This is also active when certbot runs, so it MUST serve /.well-known/
cat > /etc/nginx/sites-available/falfruit-temp-http << EOF
server {
    listen 80;
    listen [::]:80;
    server_name ${DOMAIN} ${DOMAIN_WWW} ${SERVER_IP};

    client_max_body_size 25M;

    location /.well-known/acme-challenge/ {
        root /var/www/certbot;
    }

    location /static/ {
        alias ${APP_DIR}/staticfiles/;
        expires 1y;
    }

    location /media/ {
        alias ${APP_DIR}/media/;
        expires 30d;
    }

    location / {
        proxy_pass         http://unix:/run/falfruit/gunicorn.sock;
        proxy_set_header   Host              \$host;
        proxy_set_header   X-Real-IP         \$remote_addr;
        proxy_set_header   X-Forwarded-For   \$proxy_add_x_forwarded_for;
        proxy_set_header   X-Forwarded-Proto \$scheme;
    }
}
EOF

ln -sf /etc/nginx/sites-available/falfruit-temp-http /etc/nginx/sites-enabled/falfruit
rm -f /etc/nginx/sites-enabled/default
systemctl restart nginx
success "Nginx started on HTTP."

# =============================================================================
#  STEP 12 — SSL certificate via Certbot
# =============================================================================
if [[ -n "${DOMAIN}" ]]; then
    info "Requesting Let's Encrypt SSL certificate for ${DOMAIN}..."
    mkdir -p /var/www/certbot
    
    CERTBOT_DOMAINS="-d ${DOMAIN}"
    [[ -n "${DOMAIN_WWW}" ]] && CERTBOT_DOMAINS="${CERTBOT_DOMAINS} -d ${DOMAIN_WWW}"

    if certbot certonly --webroot --webroot-path /var/www/certbot --email "${SSL_EMAIL}" --agree-tos --no-eff-email --non-interactive ${CERTBOT_DOMAINS}; then
        success "SSL certificate issued."
        ln -sf /etc/nginx/sites-available/falfruit /etc/nginx/sites-enabled/falfruit
        nginx -t && systemctl reload nginx

        sed -i "s|^SECURE_SSL_REDIRECT=.*|SECURE_SSL_REDIRECT=True|"         "${ENV_FILE}"
        sed -i "s|^SESSION_COOKIE_SECURE=.*|SESSION_COOKIE_SECURE=True|"     "${ENV_FILE}"
        sed -i "s|^CSRF_COOKIE_SECURE=.*|CSRF_COOKIE_SECURE=True|"           "${ENV_FILE}"
        sed -i "s|^SECURE_HSTS_SECONDS=.*|SECURE_HSTS_SECONDS=31536000|"     "${ENV_FILE}"
        sed -i "s|^SECURE_HSTS_INCLUDE_SUBDOMAINS=.*|SECURE_HSTS_INCLUDE_SUBDOMAINS=True|" "${ENV_FILE}"
        # Upgrade CSRF_TRUSTED_ORIGINS to https:// now that SSL is live
        sed -i "s|http://${SERVER_IP}|http://${SERVER_IP}|" "${ENV_FILE}"  # keep IP as http
        systemctl restart falfruit
        success "Nginx reloaded with HTTPS."
    else
        warn "Certbot failed — site will stay on HTTP."
    fi
else
    warn "DOMAIN not provided — skipping SSL setup. Site running on HTTP only."
fi

# =============================================================================
#  STEP 13 — Weekly media cleanup & SSL cron
# =============================================================================
info "Installing cron jobs..."
echo "0 3 * * 0  root  cd ${APP_DIR} && ${APP_DIR}/venv/bin/python manage.py cleanup_media >> ${APP_DIR}/logs/falfruit.log 2>&1" > /etc/cron.d/falfruit-cleanup
if [[ -n "${DOMAIN}" ]]; then
    echo "0 4 * * *  root  certbot renew --quiet --post-hook 'systemctl reload nginx' >> /var/log/certbot-renewal.log 2>&1" > /etc/cron.d/falfruit-ssl
fi
chmod 644 /etc/cron.d/falfruit-*
success "Cron jobs installed."

# =============================================================================
#  STEP 14 — Health check
# =============================================================================
info "Running health check..."
sleep 2
CHECK_HOST="${DOMAIN:-${SERVER_IP}}"
HTTP_CODE=$(curl -s -o /dev/null -w "%{http_code}" --max-time 5 "http://localhost/health/" -H "Host: ${CHECK_HOST}" || echo "000")

if [[ "${HTTP_CODE}" == "200" || "${HTTP_CODE}" == "301" ]]; then
    success "Health check passed (HTTP ${HTTP_CODE})."
else
    warn "Health check returned HTTP ${HTTP_CODE}."
fi

# =============================================================================
#  STEP 15 — Final summary
# =============================================================================
echo ""
echo -e "${GREEN}============================================================${NC}"
echo -e "${GREEN}   Deployment Complete!${NC}"
echo -e "${GREEN}============================================================${NC}"
echo ""
echo -e "  Site URL     : http://${CHECK_HOST}"
echo -e "  Admin panel  : http://${CHECK_HOST}/godpanel/"
echo -e "  App dir      : ${APP_DIR}"
echo -e "  Env file     : ${APP_DIR}/.env"
echo ""
echo -e "${YELLOW}Next Steps:${NC}"
echo -e "1. Create superuser: sudo -u ${APP_USER} ${APP_DIR}/venv/bin/python ${APP_DIR}/manage.py createsuperuser"
echo -e "2. Rsync media: rsync -avz ./media/ root@${CHECK_HOST}:${APP_DIR}/media/"
echo ""
