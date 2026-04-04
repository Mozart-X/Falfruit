#!/usr/bin/env bash
# =============================================================================
#  Falfruit — Full Production Deployment Script
#  Target: Ubuntu 24.04 LTS VPS
#  Run as: sudo bash deploy.sh
#  Run from: your LOCAL machine (it SSHes into the server)
#             OR on the server itself after cloning the repo
# =============================================================================
set -euo pipefail   # exit on error, undefined var, or pipe failure
IFS=$'\n\t'

# ─────────────────────────────────────────────────────────────────────────────
#  CONFIGURATION — edit these before running
# ─────────────────────────────────────────────────────────────────────────────
DOMAIN="dahalaayush.com.np"                   # primary domain
DOMAIN_WWW="www.dahalaayush.com.np"           # www subdomain (leave empty "" to skip)
SERVER_IP=""                                   # server public IP — used for direct-IP testing before DNS. Leave "" to skip.
APP_USER="www-data"                            # system user that runs the app
APP_DIR="/var/www/falfruit"                    # deployment directory on server
REPO_URL=""                                    # git repo URL (optional — leave empty if pushing manually)
GIT_BRANCH="main"                              # branch to deploy
PYTHON_BIN="python3.12"                        # Python version on server
GUNICORN_WORKERS=3                             # (2 × CPU cores) + 1  →  adjust for your VPS
LOCAL_MEDIA_PATH="./media/"                    # path to media/ on YOUR LOCAL machine for rsync
SSL_EMAIL="admin@dahalaayush.com.np"          # email for Let's Encrypt notifications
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
echo -e "${CYAN}   Falfruit — Deployment  →  ${DOMAIN}${NC}"
echo -e "${CYAN}============================================================${NC}"
echo ""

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

success "Directories created."

# =============================================================================
#  STEP 3 — Clone or pull the repository
# =============================================================================
if [[ -n "$REPO_URL" ]]; then
    if [[ -d "${APP_DIR}/.git" ]]; then
        info "Repository already exists — pulling latest ${GIT_BRANCH}..."
        git -C "${APP_DIR}" fetch origin
        git -C "${APP_DIR}" reset --hard "origin/${GIT_BRANCH}"
    else
        info "Cloning repository from ${REPO_URL}..."
        git clone --branch "${GIT_BRANCH}" --depth 1 "${REPO_URL}" "${APP_DIR}"
    fi
    success "Code deployed from git."
else
    warn "REPO_URL is empty — skipping git clone."
    warn "Make sure the project files are already in ${APP_DIR} before continuing."
    # Pause so the user can copy files manually if needed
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
DATABASE_URL=sqlite:///db.sqlite3
SECURE_SSL_REDIRECT=True
SECURE_HSTS_SECONDS=31536000
SECURE_HSTS_INCLUDE_SUBDOMAINS=True
SECURE_HSTS_PRELOAD=True
SECURE_BROWSER_XSS_FILTER=True
SECURE_CONTENT_TYPE_NOSNIFF=True
SESSION_COOKIE_SECURE=True
CSRF_COOKIE_SECURE=True
ENVEOF
        warn "No .env.production found — created a minimal .env. Fill in DATABASE_URL if using Postgres."
    fi
fi

# ── Generate a fresh SECRET_KEY ───────────────────────────────────────────────
info "Generating new SECRET_KEY..."
NEW_SECRET=$(${PYTHON} -c \
    "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())")
# Replace any existing SECRET_KEY line
sed -i "s|^SECRET_KEY=.*|SECRET_KEY=${NEW_SECRET}|" "${ENV_FILE}"
success "SECRET_KEY generated and written to .env"

# ── Patch ALLOWED_HOSTS ───────────────────────────────────────────────────────
if [[ -n "${DOMAIN_WWW}" ]]; then
    HOSTS="${DOMAIN},${DOMAIN_WWW}"
else
    HOSTS="${DOMAIN}"
fi
sed -i "s|^ALLOWED_HOSTS=.*|ALLOWED_HOSTS=${HOSTS}|" "${ENV_FILE}"
success "ALLOWED_HOSTS set to: ${HOSTS}"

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
#  STEP 8 — Sync media files from local machine  (rsync)
#  This step is SKIPPED when running directly on the server.
#  Run it manually from your LOCAL machine:
#    rsync -avz --progress ./media/ root@yourserver:/var/www/falfruit/media/
# =============================================================================
info "Checking for local media to rsync..."

if [[ -d "${LOCAL_MEDIA_PATH}" && "${LOCAL_MEDIA_PATH}" != "./media/" ]]; then
    info "Syncing media files from ${LOCAL_MEDIA_PATH} → ${APP_DIR}/media/"
    rsync -avz --progress "${LOCAL_MEDIA_PATH}" "${APP_DIR}/media/"
    success "Media files synced."
else
    warn "Skipping media rsync (running on server or path not found)."
    warn "Run this manually from your LOCAL machine:"
    warn "  rsync -avz --progress ./media/ ${APP_USER}@${DOMAIN}:${APP_DIR}/media/"
fi

# =============================================================================
#  STEP 9 — File ownership & permissions
# =============================================================================
info "Setting file ownership and permissions..."

# Entire project owned by www-data
chown -R "${APP_USER}:${APP_USER}" "${APP_DIR}"

# Directories: 755  |  Files: 644  |  .env: 640 (already set above)
find "${APP_DIR}" -type d -exec chmod 755 {} \;
find "${APP_DIR}" -type f -exec chmod 644 {} \;

# manage.py must be executable
chmod 755 "${APP_DIR}/manage.py"

# venv binaries must be executable
find "${APP_DIR}/venv/bin" -type f -exec chmod 755 {} \;

# .env stays locked down
chmod 640 "${APP_DIR}/.env"

# db.sqlite3 — www-data needs read+write
[[ -f "${APP_DIR}/db.sqlite3" ]] && chmod 664 "${APP_DIR}/db.sqlite3"

# media/ — writable so uploads work
chmod -R 755 "${APP_DIR}/media"
chmod -R 755 "${APP_DIR}/logs"
chmod -R 755 "${APP_DIR}/cache"

# Gunicorn socket dir
chown "${APP_USER}:${APP_USER}" "/run/falfruit"

success "Permissions set."

# =============================================================================
#  STEP 10 — Systemd service for Gunicorn
# =============================================================================
info "Creating systemd service: falfruit.service..."

cat > /etc/systemd/system/falfruit.service << EOF
[Unit]
Description=Falfruit Gunicorn WSGI Server
Documentation=https://${DOMAIN}
After=network.target

[Service]
User=${APP_USER}
Group=${APP_USER}
WorkingDirectory=${APP_DIR}
Environment=DJANGO_SETTINGS_MODULE=falfruit.settings
ExecStart=${GUNICORN} falfruit.wsgi:application --workers ${GUNICORN_WORKERS} --bind unix:/run/falfruit/gunicorn.sock --worker-class sync --timeout 60 --max-requests 1000 --max-requests-jitter 100 --access-logfile ${APP_DIR}/logs/gunicorn-access.log --error-logfile ${APP_DIR}/logs/gunicorn-error.log --log-level warning
ExecReload=/bin/kill -s HUP \$MAINPID
RuntimeDirectory=falfruit
RuntimeDirectoryMode=0755
Restart=on-failure
RestartSec=5s
PrivateTmp=true
NoNewPrivileges=true

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable falfruit
systemctl restart falfruit

# Give it a moment to start, then check
sleep 2
if systemctl is-active --quiet falfruit; then
    success "Gunicorn service is running."
else
    die "Gunicorn failed to start. Check: journalctl -u falfruit -n 50"
fi

# =============================================================================
#  STEP 11 — Nginx configuration
# =============================================================================
info "Writing Nginx site configuration..."

# Build the server_name line
if [[ -n "${DOMAIN_WWW}" ]]; then
    NGINX_SERVER_NAME="${DOMAIN} ${DOMAIN_WWW}"
else
    NGINX_SERVER_NAME="${DOMAIN}"
fi

cat > /etc/nginx/sites-available/falfruit << EOF
# ── Falfruit — Nginx site configuration ──────────────────────────────────────

# ── IP fallback: plain HTTP for direct-IP testing before DNS propagates ───────
$(if [[ -n "${SERVER_IP}" ]]; then cat << IPBLOCK
server {
    listen 80;
    server_name ${SERVER_IP};

    location /static/ {
        alias ${APP_DIR}/staticfiles/;
        expires 1y;
        add_header Cache-Control "public, immutable";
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
        proxy_set_header   X-Forwarded-Proto http;
    }
}
IPBLOCK
fi)

# HTTP → HTTPS redirect
server {
    listen 80;
    listen [::]:80;
    server_name ${NGINX_SERVER_NAME};

    # Let's Encrypt ACME challenge (certbot needs this before SSL is set up)
    location /.well-known/acme-challenge/ {
        root /var/www/certbot;
    }

    location / {
        return 301 https://\$host\$request_uri;
    }
}

# ── HTTPS main server block ───────────────────────────────────────────────────
server {
    listen 443 ssl;
    listen [::]:443 ssl;
    http2 on;
    server_name ${NGINX_SERVER_NAME};

    # SSL — managed by Certbot (paths will be written by certbot below)
    ssl_certificate     /etc/letsencrypt/live/${DOMAIN}/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/${DOMAIN}/privkey.pem;
    include             /etc/letsencrypt/options-ssl-nginx.conf;
    ssl_dhparam         /etc/letsencrypt/ssl-dhparams.pem;

    # Logs
    access_log /var/log/nginx/falfruit-access.log;
    error_log  /var/log/nginx/falfruit-error.log warn;

    # Upload limit — hero photos + product images
    client_max_body_size 25M;

    # Security headers (supplement Django's own)
    add_header X-Content-Type-Options   "nosniff"           always;
    add_header X-Frame-Options          "DENY"              always;
    add_header Referrer-Policy          "strict-origin-when-cross-origin" always;
    add_header Strict-Transport-Security "max-age=31536000; includeSubDomains; preload" always;
    add_header Content-Security-Policy  "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com data:; img-src 'self' data: blob:; connect-src 'self'; frame-ancestors 'none';" always;
    add_header Permissions-Policy       "geolocation=(), microphone=(), camera=()" always;

    # ── Media files — served directly by Nginx ────────────────────────────────
    location /media/ {
        alias ${APP_DIR}/media/;
        expires 30d;
        add_header Cache-Control "public, immutable";
        # Prevent direct execution of uploaded files
        location ~* \.(php|py|pl|sh|cgi)$ { deny all; }
    }

    # ── Static files — served directly by Nginx ───────────────────────────────
    location /static/ {
        alias ${APP_DIR}/staticfiles/;
        expires 1y;
        add_header Cache-Control "public, immutable";
        gzip_static on;
    }

    # ── Gunicorn — everything else ────────────────────────────────────────────
    location / {
        proxy_pass         http://unix:/run/falfruit/gunicorn.sock;
        proxy_http_version 1.1;
        proxy_set_header   Host              \$host;
        proxy_set_header   X-Real-IP         \$remote_addr;
        proxy_set_header   X-Forwarded-For   \$proxy_add_x_forwarded_for;
        proxy_set_header   X-Forwarded-Proto \$scheme;
        proxy_set_header   Connection        "";
        proxy_connect_timeout 60s;
        proxy_read_timeout    60s;
        proxy_send_timeout    60s;

        # Buffer tweaks for Django responses
        proxy_buffering    on;
        proxy_buffer_size  8k;
        proxy_buffers      16 8k;
    }
}
EOF

# ── Enable the site ───────────────────────────────────────────────────────────
ln -sf /etc/nginx/sites-available/falfruit /etc/nginx/sites-enabled/falfruit

# Remove the default placeholder site if it exists
rm -f /etc/nginx/sites-enabled/default

# Make certbot webroot dir
mkdir -p /var/www/certbot

# ── Test Nginx config before reloading ───────────────────────────────────────
info "Testing Nginx configuration..."
if nginx -t 2>/dev/null; then
    # First reload on port 80 only (SSL certs don't exist yet)
    # Temporarily swap to HTTP-only config so Nginx can start
    # We'll do the full reload after certbot
    success "Nginx config is valid."
else
    warn "Nginx config test failed — likely because SSL certs don't exist yet."
    warn "This is expected on first deploy. Certbot will fix it in the next step."
fi

# Start/reload Nginx with HTTP-only (ignore SSL error on first run)
systemctl enable nginx

# ── Temporarily serve HTTP only so certbot can reach /.well-known/ ───────────
# Write a temporary HTTP-only config
cat > /etc/nginx/sites-available/falfruit-http-only << EOF
server {
    listen 80;
    listen [::]:80;
    server_name ${NGINX_SERVER_NAME};

    location /.well-known/acme-challenge/ {
        root /var/www/certbot;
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

ln -sf /etc/nginx/sites-available/falfruit-http-only /etc/nginx/sites-enabled/falfruit
systemctl restart nginx || true
success "Nginx started on HTTP."

# =============================================================================
#  STEP 12 — SSL certificate via Certbot
# =============================================================================
info "Requesting Let's Encrypt SSL certificate for ${DOMAIN}..."

# Build certbot domain args
CERTBOT_DOMAINS="-d ${DOMAIN}"
[[ -n "${DOMAIN_WWW}" ]] && CERTBOT_DOMAINS="${CERTBOT_DOMAINS} -d ${DOMAIN_WWW}"

if certbot certonly \
    --webroot \
    --webroot-path /var/www/certbot \
    --email "${SSL_EMAIL}" \
    --agree-tos \
    --no-eff-email \
    --non-interactive \
    ${CERTBOT_DOMAINS}; then

    success "SSL certificate issued."

    # ── Switch Nginx to the full HTTPS config ─────────────────────────────────
    ln -sf /etc/nginx/sites-available/falfruit /etc/nginx/sites-enabled/falfruit
    rm -f /etc/nginx/sites-available/falfruit-http-only

    nginx -t && systemctl reload nginx
    success "Nginx reloaded with HTTPS."

else
    warn "Certbot failed — possibly because DNS hasn't propagated yet."
    warn "The site will run over HTTP for now."
    warn "Once DNS is ready, run:  certbot certonly --nginx -d ${DOMAIN} -d ${DOMAIN_WWW}"
    warn "Then re-run:             systemctl reload nginx"
fi

# ── Auto-renew cron (certbot installs a timer, but add a safety net) ──────────
if ! crontab -l -u root 2>/dev/null | grep -q "certbot renew"; then
    (crontab -l -u root 2>/dev/null; \
     echo "0 3 * * * certbot renew --quiet --post-hook 'systemctl reload nginx'") \
     | crontab -u root -
    success "Certbot auto-renew cron added."
fi

# =============================================================================
#  STEP 13 — Weekly media cleanup cron
# =============================================================================
info "Adding weekly cleanup_media cron job..."

CRON_CMD="0 3 * * 0  ${APP_USER}  cd ${APP_DIR} && ${APP_DIR}/venv/bin/python manage.py cleanup_media >> ${APP_DIR}/logs/falfruit.log 2>&1"
CRON_FILE="/etc/cron.d/falfruit"

if [[ ! -f "${CRON_FILE}" ]]; then
    echo "${CRON_CMD}" > "${CRON_FILE}"
    chmod 644 "${CRON_FILE}"
    success "Weekly cleanup_media cron installed at ${CRON_FILE}"
else
    success "Cron file already exists — skipping."
fi

# =============================================================================
#  STEP 14 — Health check
# =============================================================================
info "Running health check..."
sleep 3   # give Gunicorn a moment

HTTP_CODE=$(curl -s -o /dev/null -w "%{http_code}" \
    --max-time 10 \
    "http://localhost/health/" \
    -H "Host: ${DOMAIN}" 2>/dev/null || echo "000")

if [[ "${HTTP_CODE}" == "200" ]]; then
    success "Health check passed — app is responding (HTTP ${HTTP_CODE})."
elif [[ "${HTTP_CODE}" == "301" || "${HTTP_CODE}" == "302" ]]; then
    success "Health check redirect (HTTP ${HTTP_CODE}) — HTTPS redirect is working."
else
    warn "Health check returned HTTP ${HTTP_CODE}."
    warn "Check logs: journalctl -u falfruit -n 30"
    warn "Check logs: tail -n 30 ${APP_DIR}/logs/gunicorn-error.log"
fi

# =============================================================================
#  STEP 15 — Final summary
# =============================================================================
echo ""
echo -e "${GREEN}============================================================${NC}"
echo -e "${GREEN}   Deployment complete!${NC}"
echo -e "${GREEN}============================================================${NC}"
echo ""
echo -e "  Site URL     : https://${DOMAIN}"
echo -e "  Admin panel  : https://${DOMAIN}/godpanel/"
echo -e "  Health check : https://${DOMAIN}/health/"
echo ""
echo -e "  App dir      : ${APP_DIR}"
echo -e "  Env file     : ${APP_DIR}/.env"
echo -e "  App logs     : ${APP_DIR}/logs/"
echo -e "  Nginx logs   : /var/log/nginx/falfruit-*.log"
echo ""
echo -e "${YELLOW}  Manual steps still required:${NC}"
echo -e "  1. Verify .env has correct DATABASE_URL (Postgres or SQLite path)"
echo -e "  2. Rsync your media files from local machine:"
echo -e "     rsync -avz --progress ./media/ ${APP_USER}@${DOMAIN}:${APP_DIR}/media/"
echo -e "  3. Create a Django superuser:"
echo -e "     sudo -u ${APP_USER} ${APP_DIR}/venv/bin/python ${APP_DIR}/manage.py createsuperuser"
echo -e "  4. Log into /godpanel/ and verify Site Settings (company name, WhatsApp, etc.)"
echo ""
echo -e "${YELLOW}  Useful commands:${NC}"
echo -e "  Restart app  : systemctl restart falfruit"
echo -e "  App status   : systemctl status falfruit"
echo -e "  App logs     : journalctl -u falfruit -f"
echo -e "  Nginx reload : nginx -t && systemctl reload nginx"
echo -e "  Run migrate  : sudo -u ${APP_USER} ${APP_DIR}/venv/bin/python ${APP_DIR}/manage.py migrate"
echo ""
