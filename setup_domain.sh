#!/usr/bin/env bash
# =============================================================================
#  Falfruit -- Domain + SSL Script
#  Usage:  sudo bash setup_domain.sh yourdomain.com [ssl-email]
#  Example: sudo bash setup_domain.sh falfruitnepal.com admin@falfruitnepal.com
#
#  What this does:
#    1. Validates domain & checks DNS points here
#    2. Installs certbot
#    3. Writes temp HTTP Nginx config for ACME challenge
#    4. Gets a free Let's Encrypt SSL certificate
#    5. Writes production Nginx config (HTTPS + security headers)
#    6. Updates .env with domain + HTTPS flags
#    7. Fixes file permissions
#    8. Sets up SSL auto-renewal
#    9. Restarts Gunicorn + Nginx
#   10. Health check
#
#  NO firewall changes. NO SSH changes. Safe to re-run.
# =============================================================================
set -euo pipefail

APP_DIR="/var/www/falfruit"
APP_USER="www-data"

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; CYAN='\033[0;36m'; BOLD='\033[1m'; NC='\033[0m'
info()    { echo -e "${CYAN}[INFO]${NC}  $*"; }
success() { echo -e "${GREEN}[OK]${NC}    $*"; }
warn()    { echo -e "${YELLOW}[WARN]${NC}  $*"; }
die()     { echo -e "${RED}[ERROR]${NC} $*" >&2; exit 1; }
header()  { echo -e "\n${BOLD}${CYAN}-- $* --${NC}"; }

[[ $EUID -eq 0 ]] || die "Run as root:  sudo bash setup_domain.sh yourdomain.com"
[[ $# -lt 1 ]]   && die "Usage: sudo bash setup_domain.sh yourdomain.com [admin@email.com]"

RAW_DOMAIN="$1"
SSL_EMAIL="${2:-}"

RAW_DOMAIN="${RAW_DOMAIN#https://}"
RAW_DOMAIN="${RAW_DOMAIN#http://}"
RAW_DOMAIN="${RAW_DOMAIN%/}"
BARE_DOMAIN="${RAW_DOMAIN#www.}"
DOMAIN="${BARE_DOMAIN}"
DOMAIN_WWW="www.${BARE_DOMAIN}"

[[ "$DOMAIN" =~ ^[a-zA-Z0-9][a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$ ]] \
  || die "Invalid domain: '$DOMAIN'"

if [[ -z "$SSL_EMAIL" ]]; then
  SSL_EMAIL="admin@${DOMAIN}"
  warn "No email provided -- using ${SSL_EMAIL} for Let's Encrypt"
fi

echo ""
echo -e "${BOLD}${CYAN}============================================================${NC}"
echo -e "${BOLD}${CYAN}   Falfruit -- Domain + SSL Setup${NC}"
echo -e "${BOLD}${CYAN}============================================================${NC}"
echo -e "  Domain  : ${BOLD}${DOMAIN}${NC}  +  ${BOLD}${DOMAIN_WWW}${NC}"
echo -e "  Email   : ${SSL_EMAIL}"
echo -e "  App dir : ${APP_DIR}"
echo ""

# =============================================================================
#  STEP 0 - Pre-flight checks
# =============================================================================
header "STEP 0 - Pre-flight checks"

[[ -f "${APP_DIR}/manage.py" ]] || die "App not found at ${APP_DIR}. Run deploy.sh first."
[[ -f "${APP_DIR}/.env" ]]      || die ".env not found at ${APP_DIR}/.env"

SERVER_IP=$(curl -s --max-time 5 https://api.ipify.org 2>/dev/null \
         || curl -s --max-time 5 http://ifconfig.me 2>/dev/null \
         || hostname -I | awk '{print $1}' \
         || echo "")
info "Server public IP: ${SERVER_IP:-unknown}"

info "Checking DNS for ${DOMAIN}..."
RESOLVED_IP=$(dig +short "${DOMAIN}" A 2>/dev/null | tail -1 || true)
if [[ -z "$RESOLVED_IP" ]]; then
  warn "Could not resolve ${DOMAIN} -- DNS may not be set yet."
  read -r -p "  Continue anyway? SSL will fail if DNS is not ready. [y/N] " CONFIRM
  [[ "${CONFIRM,,}" == "y" ]] || die "Aborted."
elif [[ "$RESOLVED_IP" != "$SERVER_IP" ]]; then
  warn "${DOMAIN} resolves to ${RESOLVED_IP}, but this server is ${SERVER_IP:-unknown}"
  read -r -p "  Continue anyway? [y/N] " CONFIRM
  [[ "${CONFIRM,,}" == "y" ]] || die "Aborted. Fix DNS first."
else
  success "${DOMAIN} -> ${RESOLVED_IP}"
fi

# =============================================================================
#  STEP 1 - Install certbot
# =============================================================================
header "STEP 1 - Installing certbot"

apt-get update -qq
apt-get install -y -qq certbot python3-certbot-nginx dnsutils 2>/dev/null
success "certbot installed."

# =============================================================================
#  STEP 2 - Temp HTTP Nginx config for ACME challenge
# =============================================================================
header "STEP 2 - Writing temp HTTP config for Certbot"

mkdir -p /var/www/certbot

cat > /etc/nginx/sites-available/falfruit-temp-http << EOF
server {
    listen 80;
    listen [::]:80;
    server_name ${DOMAIN} ${DOMAIN_WWW};

    location /.well-known/acme-challenge/ {
        root /var/www/certbot;
    }

    location / {
        return 200 'SSL setup in progress...';
        add_header Content-Type text/plain;
    }
}
EOF

ln -sf /etc/nginx/sites-available/falfruit-temp-http /etc/nginx/sites-enabled/falfruit
rm -f /etc/nginx/sites-enabled/default

# Test before applying
nginx -t || die "Nginx config test failed. Check the temp config above."
systemctl reload nginx
success "Temp HTTP config active."

# =============================================================================
#  STEP 3 - Get SSL certificate
# =============================================================================
header "STEP 3 - Obtaining SSL certificate from Let's Encrypt"

certbot certonly \
  --webroot \
  --webroot-path /var/www/certbot \
  --email "${SSL_EMAIL}" \
  --agree-tos \
  --no-eff-email \
  --non-interactive \
  -d "${DOMAIN}" \
  -d "${DOMAIN_WWW}" \
  || die "Certbot failed. Check DNS points to this server."

success "SSL certificate issued for ${DOMAIN} + ${DOMAIN_WWW}"

# =============================================================================
#  STEP 4 - Production Nginx config (HTTPS + headers)
# =============================================================================
header "STEP 4 - Writing production Nginx config"

# Back up existing config if any
NGINX_SITE="/etc/nginx/sites-available/falfruit"
if [[ -f "${NGINX_SITE}" ]]; then
  cp "${NGINX_SITE}" "${NGINX_SITE}.bak.$(date +%Y%m%d%H%M%S)"
fi

cat > "${NGINX_SITE}" << EOF
# Falfruit Production Nginx Config -- generated $(date)

server_tokens off;

# Block direct IP access (HTTP + HTTPS)
server {
    listen 80 default_server;
    listen [::]:80 default_server;
    listen 443 ssl default_server;
    listen [::]:443 ssl default_server;
    server_name _;
    ssl_certificate     /etc/letsencrypt/live/${DOMAIN}/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/${DOMAIN}/privkey.pem;
    return 444;
}

# HTTP -> HTTPS redirect
server {
    listen 80;
    listen [::]:80;
    server_name ${DOMAIN} ${DOMAIN_WWW};

    location /.well-known/acme-challenge/ {
        root /var/www/certbot;
    }

    location / {
        return 301 https://\$host\$request_uri;
    }
}

# HTTPS
server {
    listen 443 ssl http2;
    listen [::]:443 ssl http2;
    server_name ${DOMAIN} ${DOMAIN_WWW};

    ssl_certificate     /etc/letsencrypt/live/${DOMAIN}/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/${DOMAIN}/privkey.pem;

    ssl_protocols       TLSv1.2 TLSv1.3;
    ssl_ciphers         HIGH:!aNULL:!MD5;
    ssl_session_cache   shared:SSL:10m;
    ssl_session_timeout 1d;
    ssl_stapling        on;
    ssl_stapling_verify on;

    # Compression — speeds up text responses for Nepal users on slow connections
    gzip              on;
    gzip_vary         on;
    gzip_proxied      any;
    gzip_comp_level   5;
    gzip_min_length   256;
    gzip_types
        text/plain text/css text/xml text/javascript
        application/json application/javascript application/xml
        application/x-font-ttf image/svg+xml;

    add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;
    add_header X-Frame-Options           "DENY"                                always;
    add_header X-Content-Type-Options    "nosniff"                             always;
    add_header Referrer-Policy           "strict-origin-when-cross-origin"     always;

    client_max_body_size 25M;

    location /static/ {
        alias   ${APP_DIR}/staticfiles/;
        expires 1y;
        add_header Cache-Control "public, immutable";
        gzip_static on;
    }

    location /media/ {
        alias   ${APP_DIR}/media/;
        expires 30d;
    }

    location / {
        proxy_pass            http://unix:/run/falfruit/gunicorn.sock;
        proxy_set_header      Host              \$host;
        proxy_set_header      X-Real-IP         \$remote_addr;
        proxy_set_header      X-Forwarded-For   \$proxy_add_x_forwarded_for;
        proxy_set_header      X-Forwarded-Proto \$scheme;
        proxy_read_timeout    60s;
        proxy_connect_timeout 10s;
        proxy_buffering       on;
        proxy_buffer_size     8k;
        proxy_buffers         8 16k;
    }

    location ~ /\. {
        deny all;
        return 404;
    }
}
EOF

# Test -- if fails, restore backup
if ! nginx -t; then
  warn "Nginx config test failed -- restoring previous config..."
  if [[ -f "${NGINX_SITE}.bak."* ]]; then
    cp "${NGINX_SITE}.bak."* "${NGINX_SITE}" 2>/dev/null || true
  fi
  die "Check /etc/nginx/sites-available/falfruit for errors."
fi

ln -sf "${NGINX_SITE}" /etc/nginx/sites-enabled/falfruit
rm -f /etc/nginx/sites-available/falfruit-temp-http
systemctl reload nginx
success "Production Nginx config active with HTTPS."

# =============================================================================
#  STEP 5 - Update .env for HTTPS
# =============================================================================
header "STEP 5 - Updating .env for HTTPS + domain"

ENV_FILE="${APP_DIR}/.env"

HOSTS="${DOMAIN},${DOMAIN_WWW}"
[[ -n "${SERVER_IP}" ]] && HOSTS="${HOSTS},${SERVER_IP}"
CSRF_ORIGINS="https://${DOMAIN},https://${DOMAIN_WWW}"
[[ -n "${SERVER_IP}" ]] && CSRF_ORIGINS="${CSRF_ORIGINS},http://${SERVER_IP}"

update_env() {
  local key="$1" val="$2"
  if grep -q "^${key}=" "${ENV_FILE}"; then
    sed -i "s|^${key}=.*|${key}=${val}|" "${ENV_FILE}"
  else
    echo "${key}=${val}" >> "${ENV_FILE}"
  fi
}

update_env "ALLOWED_HOSTS"                  "${HOSTS}"
update_env "CSRF_TRUSTED_ORIGINS"           "${CSRF_ORIGINS}"
update_env "SECURE_SSL_REDIRECT"            "True"
update_env "SECURE_HSTS_SECONDS"            "31536000"
update_env "SECURE_HSTS_INCLUDE_SUBDOMAINS" "True"
update_env "SECURE_HSTS_PRELOAD"            "True"
update_env "SECURE_BROWSER_XSS_FILTER"     "True"
update_env "SECURE_CONTENT_TYPE_NOSNIFF"   "True"
update_env "SESSION_COOKIE_SECURE"          "True"
update_env "CSRF_COOKIE_SECURE"             "True"
update_env "DEBUG"                          "False"

chmod 640 "${ENV_FILE}"
chown "${APP_USER}:${APP_USER}" "${ENV_FILE}"
success ".env updated."

# =============================================================================
#  STEP 6 - Fix file permissions
# =============================================================================
header "STEP 6 - Fixing permissions"

chown -R "${APP_USER}:${APP_USER}" "${APP_DIR}"
find "${APP_DIR}" -type d -exec chmod 755 {} \;
find "${APP_DIR}" -type f -exec chmod 644 {} \;
find "${APP_DIR}/venv/bin" -type f -exec chmod 755 {} \;
chmod 755 "${APP_DIR}/manage.py"
chmod 640 "${APP_DIR}/.env"
[[ -f "${APP_DIR}/db.sqlite3" ]] && chmod 660 "${APP_DIR}/db.sqlite3"
success "Permissions set."

# =============================================================================
#  STEP 7 - SSL auto-renewal
# =============================================================================
header "STEP 7 - SSL auto-renewal"

systemctl enable certbot.timer 2>/dev/null || true
systemctl start  certbot.timer 2>/dev/null || true
echo "0 3 * * * root certbot renew --quiet --post-hook 'systemctl reload nginx'" \
  > /etc/cron.d/falfruit-ssl-renew
chmod 644 /etc/cron.d/falfruit-ssl-renew
success "SSL auto-renewal configured."

# =============================================================================
#  STEP 8 - Restart app
# =============================================================================
header "STEP 8 - Restarting Gunicorn"

systemctl restart falfruit
sleep 3
systemctl is-active falfruit || die "Gunicorn failed to start. Check: journalctl -u falfruit -n 50"
success "Gunicorn restarted."

# =============================================================================
#  STEP 9 - Health checks
# =============================================================================
header "STEP 9 - Health checks"
sleep 2

check_url() {
  local url="$1" label="$2"
  local code
  code=$(curl -s -o /dev/null -w "%{http_code}" --max-time 10 -L "${url}" 2>/dev/null || echo "000")
  if [[ "$code" == "200" || "$code" == "301" || "$code" == "302" ]]; then
    success "${label}  ->  HTTP ${code}"
  else
    warn "${label}  ->  HTTP ${code}"
  fi
}

check_url "https://${DOMAIN}/"     "https://${DOMAIN}/"
check_url "https://${DOMAIN_WWW}/" "https://${DOMAIN_WWW}/"
check_url "http://${DOMAIN}/"      "HTTP->HTTPS redirect"

CERT_EXPIRY=$(echo | openssl s_client -connect "${DOMAIN}:443" -servername "${DOMAIN}" 2>/dev/null \
  | openssl x509 -noout -enddate 2>/dev/null | cut -d= -f2 || echo "unknown")
success "SSL certificate expires: ${CERT_EXPIRY}"

# =============================================================================
#  DONE
# =============================================================================
echo ""
echo -e "${GREEN}${BOLD}============================================================${NC}"
echo -e "${GREEN}${BOLD}   Done! Site is live.${NC}"
echo -e "${GREEN}${BOLD}============================================================${NC}"
echo ""
echo -e "  Site URL   : https://${DOMAIN}"
echo -e "  Admin      : https://${DOMAIN}/godpanel/"
echo -e "  SSL expiry : ${CERT_EXPIRY}"
echo -e "  SSL renew  : Automatic (certbot.timer)"
echo ""
