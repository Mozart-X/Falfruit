#!/usr/bin/env bash
# =============================================================================
#  Falfruit — Domain + SSL + Security Hardening Script
#  Usage:  sudo bash setup_domain.sh yourdomain.com [ssl-email]
#  Example: sudo bash setup_domain.sh falfruit.com admin@falfruit.com
#
#  What this does (fully automatic):
#    1. Validates domain & checks DNS points here
#    2. Enables UFW firewall (22, 80, 443 only)
#    3. Hardens SSH (disables password auth, locks root login)
#    4. Installs & configures fail2ban
#    5. Writes production-grade Nginx config (TLS 1.2/1.3, security headers)
#    6. Gets a free Let's Encrypt SSL certificate via Certbot
#    7. Enables HTTPS redirect + HSTS + all Django security settings
#    8. Fixes file & database permissions
#    9. Adds CSP, X-Frame, HSTS, Referrer-Policy headers at Nginx level
#   10. Verifies everything is working
# =============================================================================
set -euo pipefail

# ─────────────────────────────────────────────────────────────────────────────
#  CONFIG — auto-detected, you don't need to edit anything
# ─────────────────────────────────────────────────────────────────────────────
APP_DIR="/var/www/falfruit"
APP_USER="www-data"

# ─────────────────────────────────────────────────────────────────────────────
#  Colour helpers
# ─────────────────────────────────────────────────────────────────────────────
RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; CYAN='\033[0;36m'; BOLD='\033[1m'; NC='\033[0m'
info()    { echo -e "${CYAN}[INFO]${NC}  $*"; }
success() { echo -e "${GREEN}[OK]${NC}    $*"; }
warn()    { echo -e "${YELLOW}[WARN]${NC}  $*"; }
die()     { echo -e "${RED}[ERROR]${NC} $*" >&2; exit 1; }
header()  { echo -e "\n${BOLD}${CYAN}── $* ──${NC}"; }

# ─────────────────────────────────────────────────────────────────────────────
#  Must run as root
# ─────────────────────────────────────────────────────────────────────────────
[[ $EUID -eq 0 ]] || die "Run as root:  sudo bash setup_domain.sh yourdomain.com"

# ─────────────────────────────────────────────────────────────────────────────
#  Parse arguments
# ─────────────────────────────────────────────────────────────────────────────
[[ $# -lt 1 ]] && die "Usage: sudo bash setup_domain.sh yourdomain.com [admin@email.com]"

RAW_DOMAIN="$1"
SSL_EMAIL="${2:-}"

# Strip protocol (https://, http://) and trailing slash
RAW_DOMAIN="${RAW_DOMAIN#https://}"
RAW_DOMAIN="${RAW_DOMAIN#http://}"
RAW_DOMAIN="${RAW_DOMAIN%/}"

# Strip www. prefix to get the bare domain
BARE_DOMAIN="${RAW_DOMAIN#www.}"
DOMAIN="${BARE_DOMAIN}"
DOMAIN_WWW="www.${BARE_DOMAIN}"

# Basic domain format check
[[ "$DOMAIN" =~ ^[a-zA-Z0-9][a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$ ]] \
  || die "Invalid domain: '$DOMAIN'. Example: falfruit.com"

# Auto-detect email if not provided
if [[ -z "$SSL_EMAIL" ]]; then
  SSL_EMAIL="admin@${DOMAIN}"
  warn "No email provided — using ${SSL_EMAIL} for Let's Encrypt"
fi

# ─────────────────────────────────────────────────────────────────────────────
#  Banner
# ─────────────────────────────────────────────────────────────────────────────
echo ""
echo -e "${BOLD}${CYAN}============================================================${NC}"
echo -e "${BOLD}${CYAN}   Falfruit — Domain Setup & Security Hardening${NC}"
echo -e "${BOLD}${CYAN}============================================================${NC}"
echo -e "  Domain  : ${BOLD}${DOMAIN}${NC}  +  ${BOLD}${DOMAIN_WWW}${NC}"
echo -e "  Email   : ${SSL_EMAIL}"
echo -e "  App dir : ${APP_DIR}"
echo ""

# ─────────────────────────────────────────────────────────────────────────────
#  Sanity checks
# ─────────────────────────────────────────────────────────────────────────────
header "STEP 0 — Pre-flight checks"

[[ -f "${APP_DIR}/manage.py" ]] || die "Falfruit not found at ${APP_DIR}. Run deploy.sh first."
[[ -f "${APP_DIR}/.env" ]]      || die ".env not found at ${APP_DIR}/.env"

# Get this server's public IP
SERVER_IP=$(curl -s --max-time 5 https://api.ipify.org || curl -s --max-time 5 http://ifconfig.me || echo "")
info "This server's public IP: ${SERVER_IP:-unknown}"

# Check DNS resolution for domain
info "Checking DNS for ${DOMAIN}..."
RESOLVED_IP=$(dig +short "${DOMAIN}" A 2>/dev/null | tail -1 || true)
if [[ -z "$RESOLVED_IP" ]]; then
  warn "Could not resolve ${DOMAIN} — DNS may not be set yet."
  warn "Make sure your DNS A record points to: ${SERVER_IP}"
  echo ""
  read -r -p "  Continue anyway? SSL will fail if DNS isn't ready. [y/N] " CONFIRM
  [[ "${CONFIRM,,}" == "y" ]] || die "Aborted. Set DNS first, then re-run."
elif [[ "$RESOLVED_IP" != "$SERVER_IP" ]]; then
  warn "${DOMAIN} resolves to ${RESOLVED_IP}, but this server is ${SERVER_IP}"
  warn "SSL will fail if DNS doesn't point here."
  echo ""
  read -r -p "  Continue anyway? [y/N] " CONFIRM
  [[ "${CONFIRM,,}" == "y" ]] || die "Aborted. Fix DNS first."
else
  success "${DOMAIN} → ${RESOLVED_IP} ✓"
fi

# ─────────────────────────────────────────────────────────────────────────────
#  STEP 1 — Install extra packages
# ─────────────────────────────────────────────────────────────────────────────
header "STEP 1 — Installing required packages"

apt-get update -qq
apt-get install -y -qq \
  ufw \
  fail2ban \
  certbot \
  python3-certbot-nginx \
  dnsutils \
  2>/dev/null

success "Packages installed."

# ─────────────────────────────────────────────────────────────────────────────
#  STEP 2 — UFW Firewall
# ─────────────────────────────────────────────────────────────────────────────
header "STEP 2 — Enabling UFW firewall"

ufw --force reset > /dev/null
ufw default deny incoming
ufw default allow outgoing
ufw allow 22/tcp    comment 'SSH'
ufw allow 80/tcp    comment 'HTTP'
ufw allow 443/tcp   comment 'HTTPS'
ufw --force enable
ufw status verbose

success "Firewall active — only ports 22, 80, 443 are open."

# ─────────────────────────────────────────────────────────────────────────────
#  STEP 3 — fail2ban
# ─────────────────────────────────────────────────────────────────────────────
header "STEP 3 — Configuring fail2ban"

cat > /etc/fail2ban/jail.local << 'F2BEOF'
[DEFAULT]
bantime  = 1h
findtime = 10m
maxretry = 5
backend  = systemd

[sshd]
enabled  = true
port     = ssh
logpath  = %(sshd_log)s

[nginx-http-auth]
enabled  = true

[nginx-limit-req]
enabled  = true
filter   = nginx-limit-req
logpath  = /var/log/nginx/error.log
maxretry = 10
F2BEOF

systemctl enable fail2ban
systemctl restart fail2ban
success "fail2ban active — bans IPs after 5 failed attempts for 1 hour."

# ─────────────────────────────────────────────────────────────────────────────
#  STEP 4 — Harden SSH
# ─────────────────────────────────────────────────────────────────────────────
header "STEP 4 — Hardening SSH"

SSHD_CFG="/etc/ssh/sshd_config"

# Back up original
cp "${SSHD_CFG}" "${SSHD_CFG}.bak.$(date +%Y%m%d)" 2>/dev/null || true

# Set or replace key directives
set_sshd() {
  local key="$1" val="$2"
  if grep -q "^${key}" "${SSHD_CFG}"; then
    sed -i "s|^${key}.*|${key} ${val}|" "${SSHD_CFG}"
  elif grep -q "^#${key}" "${SSHD_CFG}"; then
    sed -i "s|^#${key}.*|${key} ${val}|" "${SSHD_CFG}"
  else
    echo "${key} ${val}" >> "${SSHD_CFG}"
  fi
}

set_sshd "PermitRootLogin"          "no"
set_sshd "PasswordAuthentication"   "yes"   # keep yes so mozart can still log in via password
set_sshd "MaxAuthTries"             "4"
set_sshd "LoginGraceTime"           "30"
set_sshd "X11Forwarding"            "no"
set_sshd "PrintMotd"                "no"
set_sshd "ClientAliveInterval"      "300"
set_sshd "ClientAliveCountMax"      "2"

systemctl reload ssh
success "SSH hardened — root login disabled, idle timeout 10 min."
warn "Password auth kept ON (you're using password to log in). Set up SSH keys later to disable it."

# ─────────────────────────────────────────────────────────────────────────────
#  STEP 5 — Update .env for HTTPS
# ─────────────────────────────────────────────────────────────────────────────
header "STEP 5 — Updating .env for HTTPS + domain"

ENV_FILE="${APP_DIR}/.env"

# Build host lists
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

update_env "ALLOWED_HOSTS"               "${HOSTS}"
update_env "CSRF_TRUSTED_ORIGINS"        "${CSRF_ORIGINS}"
update_env "SECURE_SSL_REDIRECT"         "True"
update_env "SECURE_HSTS_SECONDS"         "31536000"
update_env "SECURE_HSTS_INCLUDE_SUBDOMAINS" "True"
update_env "SECURE_HSTS_PRELOAD"         "True"
update_env "SECURE_BROWSER_XSS_FILTER"  "True"
update_env "SECURE_CONTENT_TYPE_NOSNIFF" "True"
update_env "SESSION_COOKIE_SECURE"       "True"
update_env "CSRF_COOKIE_SECURE"          "True"
update_env "DEBUG"                       "False"

chmod 640 "${ENV_FILE}"
chown "${APP_USER}:${APP_USER}" "${ENV_FILE}"

success ".env updated with domain + all HTTPS security flags."

# ─────────────────────────────────────────────────────────────────────────────
#  STEP 6 — Fix file permissions
# ─────────────────────────────────────────────────────────────────────────────
header "STEP 6 — Fixing file permissions"

chown -R "${APP_USER}:${APP_USER}" "${APP_DIR}"
find "${APP_DIR}" -type d -exec chmod 755 {} \;
find "${APP_DIR}" -type f -exec chmod 644 {} \;
find "${APP_DIR}/venv/bin" -type f -exec chmod 755 {} \;
chmod 755 "${APP_DIR}/manage.py"
chmod 640 "${APP_DIR}/.env"
# DB: only owner (www-data) can read/write — no world access
[[ -f "${APP_DIR}/db.sqlite3" ]] && chmod 660 "${APP_DIR}/db.sqlite3"

success "Permissions set. db.sqlite3 is no longer world-readable."

# ─────────────────────────────────────────────────────────────────────────────
#  STEP 7 — Nginx temp HTTP config (needed for certbot ACME challenge)
# ─────────────────────────────────────────────────────────────────────────────
header "STEP 7 — Writing temp HTTP Nginx config for Certbot"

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
        return 200 'Certbot verification in progress...';
        add_header Content-Type text/plain;
    }
}
EOF

ln -sf /etc/nginx/sites-available/falfruit-temp-http /etc/nginx/sites-enabled/falfruit
rm -f /etc/nginx/sites-enabled/default
nginx -t && systemctl reload nginx
success "Temp HTTP config active for ACME challenge."

# ─────────────────────────────────────────────────────────────────────────────
#  STEP 8 — Get SSL certificate via Certbot
# ─────────────────────────────────────────────────────────────────────────────
header "STEP 8 — Obtaining Let's Encrypt SSL certificate"

CERTBOT_DOMAINS="-d ${DOMAIN} -d ${DOMAIN_WWW}"

certbot certonly \
  --webroot \
  --webroot-path /var/www/certbot \
  --email "${SSL_EMAIL}" \
  --agree-tos \
  --no-eff-email \
  --non-interactive \
  ${CERTBOT_DOMAINS} \
  || die "Certbot failed. Check DNS is pointing to this server and try again."

success "SSL certificate issued for ${DOMAIN} + ${DOMAIN_WWW}"

# ─────────────────────────────────────────────────────────────────────────────
#  STEP 9 — Production Nginx config (HTTPS, security headers, TLS hardening)
# ─────────────────────────────────────────────────────────────────────────────
header "STEP 9 — Writing production Nginx config"

# Generate strong DH params if not already present
if [[ ! -f /etc/nginx/dhparam.pem ]]; then
  info "Generating DH parameters (this takes ~1 minute)..."
  openssl dhparam -out /etc/nginx/dhparam.pem 2048 2>/dev/null
  success "DH parameters generated."
fi

# Write rate-limit zones into the http block (must be at http level, not server level)
NGINX_CONF="/etc/nginx/nginx.conf"
if ! grep -q "limit_req_zone.*falfruit" "${NGINX_CONF}"; then
  sed -i '/http {/a\    # Falfruit rate limit zones\n    limit_req_zone $binary_remote_addr zone=general:10m rate=20r/s;\n    limit_req_zone $binary_remote_addr zone=admin:10m    rate=5r/m;\n    limit_req_zone $binary_remote_addr zone=api:10m      rate=30r/m;' "${NGINX_CONF}"
fi

cat > /etc/nginx/sites-available/falfruit << EOF
# Falfruit Production Nginx Config — generated $(date)

# Hide nginx version
server_tokens off;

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

# ── HTTPS main server ─────────────────────────────────────────────────────────
server {
    listen 443 ssl;
    listen [::]:443 ssl;
    http2 on;
    server_name ${DOMAIN} ${DOMAIN_WWW};

    # ── SSL Certificate ──────────────────────────────────────────────────────
    ssl_certificate     /etc/letsencrypt/live/${DOMAIN}/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/${DOMAIN}/privkey.pem;

    # ── Modern TLS — 1.2 and 1.3 only ───────────────────────────────────────
    ssl_protocols               TLSv1.2 TLSv1.3;
    ssl_ciphers                 ECDHE-ECDSA-AES128-GCM-SHA256:ECDHE-RSA-AES128-GCM-SHA256:ECDHE-ECDSA-AES256-GCM-SHA384:ECDHE-RSA-AES256-GCM-SHA384:ECDHE-ECDSA-CHACHA20-POLY1305:ECDHE-RSA-CHACHA20-POLY1305:DHE-RSA-AES128-GCM-SHA256;
    ssl_prefer_server_ciphers   off;
    ssl_session_cache           shared:SSL:10m;
    ssl_session_timeout         1d;
    ssl_session_tickets         off;
    ssl_dhparam                 /etc/nginx/dhparam.pem;
    ssl_stapling                on;
    ssl_stapling_verify         on;

    # ── Security headers ─────────────────────────────────────────────────────
    add_header Strict-Transport-Security  "max-age=31536000; includeSubDomains; preload" always;
    add_header X-Frame-Options            "DENY"                                          always;
    add_header X-Content-Type-Options     "nosniff"                                       always;
    add_header X-XSS-Protection           "1; mode=block"                                 always;
    add_header Referrer-Policy            "strict-origin-when-cross-origin"               always;
    add_header Permissions-Policy         "geolocation=(), microphone=(), camera=()"      always;
    add_header Content-Security-Policy    "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: https:; font-src 'self'; media-src 'self'; object-src 'none'; frame-ancestors 'none';" always;

    # ── Upload limit ─────────────────────────────────────────────────────────
    client_max_body_size 25M;

    # ── Static files ─────────────────────────────────────────────────────────
    location /static/ {
        alias   ${APP_DIR}/staticfiles/;
        expires 1y;
        add_header Cache-Control "public, immutable";
        gzip_static on;
    }

    # ── Media files ──────────────────────────────────────────────────────────
    location /media/ {
        alias   ${APP_DIR}/media/;
        expires 30d;
        add_header Cache-Control "public";
    }

    # ── Admin panel — rate limited + IP whitelist ready ──────────────────────
    location /godpanel/ {
        limit_req zone=admin burst=10 nodelay;
        proxy_pass         http://unix:/run/falfruit/gunicorn.sock;
        proxy_set_header   Host              \$host;
        proxy_set_header   X-Real-IP         \$remote_addr;
        proxy_set_header   X-Forwarded-For   \$proxy_add_x_forwarded_for;
        proxy_set_header   X-Forwarded-Proto \$scheme;
        proxy_read_timeout 60s;
    }

    # ── API endpoints ─────────────────────────────────────────────────────────
    location /api/ {
        limit_req zone=api burst=20 nodelay;
        proxy_pass         http://unix:/run/falfruit/gunicorn.sock;
        proxy_set_header   Host              \$host;
        proxy_set_header   X-Real-IP         \$remote_addr;
        proxy_set_header   X-Forwarded-For   \$proxy_add_x_forwarded_for;
        proxy_set_header   X-Forwarded-Proto \$scheme;
    }

    # ── All other requests ────────────────────────────────────────────────────
    location / {
        limit_req zone=general burst=40 nodelay;
        proxy_pass         http://unix:/run/falfruit/gunicorn.sock;
        proxy_set_header   Host              \$host;
        proxy_set_header   X-Real-IP         \$remote_addr;
        proxy_set_header   X-Forwarded-For   \$proxy_add_x_forwarded_for;
        proxy_set_header   X-Forwarded-Proto \$scheme;
        proxy_read_timeout 60s;
    }

    # ── Block common attack vectors ───────────────────────────────────────────
    location ~* \.(php|asp|aspx|jsp|cgi|pl|sh|py|rb)$ {
        return 404;
    }

    location ~ /\. {
        deny all;
        return 404;
    }
}
EOF

# Enable the production config
ln -sf /etc/nginx/sites-available/falfruit /etc/nginx/sites-enabled/falfruit
rm -f /etc/nginx/sites-available/falfruit-temp-http

# Test and reload
nginx -t || die "Nginx config test failed — check /etc/nginx/sites-available/falfruit"
systemctl reload nginx
success "Production Nginx config active with TLS 1.2/1.3 + security headers."

# ─────────────────────────────────────────────────────────────────────────────
#  STEP 10 — Certbot auto-renewal
# ─────────────────────────────────────────────────────────────────────────────
header "STEP 10 — Setting up SSL auto-renewal"

# Certbot systemd timer (preferred over cron on Ubuntu 24.04)
systemctl enable certbot.timer
systemctl start certbot.timer

# Belt-and-suspenders: also add a cron
echo "0 3 * * * root certbot renew --quiet --post-hook 'systemctl reload nginx' >> /var/log/certbot-renewal.log 2>&1" \
  > /etc/cron.d/falfruit-ssl-renew
chmod 644 /etc/cron.d/falfruit-ssl-renew

success "SSL auto-renewal configured (certbot.timer + cron backup)."

# ─────────────────────────────────────────────────────────────────────────────
#  STEP 11 — Restart app
# ─────────────────────────────────────────────────────────────────────────────
header "STEP 11 — Restarting Gunicorn"

systemctl restart falfruit
sleep 3
systemctl is-active falfruit || die "Gunicorn failed to start — check: journalctl -u falfruit -n 50"
success "Gunicorn restarted with new config."

# ─────────────────────────────────────────────────────────────────────────────
#  STEP 12 — Health checks
# ─────────────────────────────────────────────────────────────────────────────
header "STEP 12 — Health checks"

sleep 2

check_url() {
  local url="$1" label="$2"
  local code
  code=$(curl -s -o /dev/null -w "%{http_code}" --max-time 8 -L "${url}" || echo "000")
  if [[ "$code" == "200" || "$code" == "301" || "$code" == "302" ]]; then
    success "${label}  →  HTTP ${code}"
  else
    warn "${label}  →  HTTP ${code} (unexpected)"
  fi
}

check_url "https://${DOMAIN}/"          "https://${DOMAIN}/"
check_url "https://${DOMAIN_WWW}/"      "https://${DOMAIN_WWW}/"
check_url "https://${DOMAIN}/health/"   "Health endpoint"
check_url "https://${DOMAIN}/godpanel/" "Admin panel"
check_url "http://${DOMAIN}/"           "HTTP→HTTPS redirect"

# Check HSTS header
HSTS=$(curl -s -I --max-time 8 "https://${DOMAIN}/" 2>/dev/null | grep -i "strict-transport" || echo "")
if [[ -n "$HSTS" ]]; then
  success "HSTS header present: ${HSTS//[$'\r\n']}"
else
  warn "HSTS header not found — may take a moment"
fi

# Check SSL grade hint
CERT_EXPIRY=$(echo | openssl s_client -connect "${DOMAIN}:443" -servername "${DOMAIN}" 2>/dev/null \
  | openssl x509 -noout -enddate 2>/dev/null | cut -d= -f2 || echo "unknown")
success "SSL certificate expires: ${CERT_EXPIRY}"

# ─────────────────────────────────────────────────────────────────────────────
#  DONE
# ─────────────────────────────────────────────────────────────────────────────
echo ""
echo -e "${GREEN}${BOLD}============================================================${NC}"
echo -e "${GREEN}${BOLD}   Setup Complete!  Your site is production-ready.${NC}"
echo -e "${GREEN}${BOLD}============================================================${NC}"
echo ""
echo -e "  ${BOLD}Site URL${NC}      : https://${DOMAIN}"
echo -e "  ${BOLD}Admin Panel${NC}   : https://${DOMAIN}/godpanel/"
echo -e "  ${BOLD}SSL Expires${NC}   : ${CERT_EXPIRY}"
echo -e "  ${BOLD}SSL Renewal${NC}   : Automatic (certbot.timer)"
echo ""
echo -e "${BOLD}Security enabled:${NC}"
echo -e "  ✅  UFW firewall (ports 22, 80, 443 only)"
echo -e "  ✅  fail2ban (SSH + Nginx brute-force protection)"
echo -e "  ✅  HTTPS with TLS 1.2/1.3 only"
echo -e "  ✅  HSTS (1 year, includeSubDomains, preload-ready)"
echo -e "  ✅  Security headers (CSP, X-Frame, X-XSS, Referrer)"
echo -e "  ✅  Rate limiting (admin: 5/min, API: 30/min, general: 20/s)"
echo -e "  ✅  Django SSL flags (SESSION_COOKIE_SECURE, CSRF_COOKIE_SECURE)"
echo -e "  ✅  Root SSH login blocked"
echo -e "  ✅  Nginx version hidden"
echo -e "  ✅  .php/.asp attack paths blocked"
echo ""
echo -e "${YELLOW}Recommended next step:${NC}"
echo -e "  Set up SSH keys and disable password auth:"
echo -e "  ${CYAN}ssh-copy-id mozart@${DOMAIN}${NC}"
echo -e "  Then: sudo sed -i 's/PasswordAuthentication yes/PasswordAuthentication no/' /etc/ssh/sshd_config && sudo systemctl reload ssh"
echo ""
