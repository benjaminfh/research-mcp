#!/bin/bash
# Phase 2 Setup - Simple and straightforward
# Runs after .env.server is transferred to the server

set -e

# Setup logging
LOG_FILE="/var/log/startup.log"
exec 1>>"$LOG_FILE"
exec 2>&1

log() {
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] PHASE2: $1"
}

log "=========================================="
log "Starting Phase 2 Setup"
log "=========================================="

# Load environment
if [ ! -f /home/mcp/.env ]; then
    log "ERROR: /home/mcp/.env not found!"
    exit 1
fi

# Source with set -a to export all vars
set -a
source /home/mcp/.env
set +a

# Debug: Show what we loaded
log "Loaded environment variables from .env"
log "GITHUB_REPO=${GITHUB_REPO:-NOT_SET}"
log "GITHUB_BRANCH=${GITHUB_BRANCH:-NOT_SET}"
log "PYTHON_VERSION=${PYTHON_VERSION:-NOT_SET}"

if [ -z "$GITHUB_REPO" ]; then
    log "ERROR: GITHUB_REPO not set in .env"
    exit 1
fi

# Validate SERVICE_NAME is set
if [ -z "$SERVICE_NAME" ]; then
    log "ERROR: SERVICE_NAME not set in .env"
    exit 1
fi
log "Service name: $SERVICE_NAME"

# Clone repository (public repo - HTTPS)
log "Cloning repository: $GITHUB_REPO"
cd /home/mcp
rm -rf $SERVICE_NAME

# Clone public repository via HTTPS (no authentication needed)
if ! sudo -u mcp git clone "$GITHUB_REPO" $SERVICE_NAME; then
    log "ERROR: Failed to clone repository"
    exit 1
fi

cd $SERVICE_NAME

# Checkout the specified branch if GITHUB_BRANCH is set
if [ -n "$GITHUB_BRANCH" ] && [ "$GITHUB_BRANCH" != "NOT_SET" ]; then
    log "Checking out branch: $GITHUB_BRANCH"
    if ! sudo -u mcp git checkout "$GITHUB_BRANCH"; then
        log "ERROR: Failed to checkout branch $GITHUB_BRANCH"
        log "Available branches:"
        sudo -u mcp git branch -a
        exit 1
    fi
    log "Successfully checked out branch: $GITHUB_BRANCH"
else
    CURRENT_BRANCH=$(sudo -u mcp git branch --show-current)
    log "No GITHUB_BRANCH specified, using default branch: $CURRENT_BRANCH"
fi

# Get Python version from environment (set by launch.py via startup_script.sh)
if [ -z "$PYTHON_VERSION" ]; then
    log "ERROR: PYTHON_VERSION not set in environment"
    exit 1
fi

log "Using Python $PYTHON_VERSION"

# Verify Python is installed with full path
PYTHON_BIN="/usr/bin/python${PYTHON_VERSION}"
if [ ! -x "$PYTHON_BIN" ]; then
    log "ERROR: Python $PYTHON_VERSION not found at $PYTHON_BIN"
    log "Available Python versions:"
    ls -la /usr/bin/python* | grep -v ".gz"
    exit 1
fi

# Verify venv module is available
if ! $PYTHON_BIN -m venv --help &> /dev/null; then
    log "ERROR: python${PYTHON_VERSION}-venv module not available"
    exit 1
fi

# Create virtual environment with full path
log "Creating Python virtual environment with $PYTHON_BIN..."
if ! sudo -u mcp $PYTHON_BIN -m venv .venv; then
    log "ERROR: Failed to create virtual environment"
    exit 1
fi

# Install requirements
log "Installing Python requirements..."
if ! sudo -u mcp .venv/bin/pip install -r requirements.txt; then
    log "ERROR: Failed to install requirements"
    exit 1
fi

# Copy .env to project directory
log "Setting up environment file..."
cp /home/mcp/.env /home/mcp/$SERVICE_NAME/.env
chown mcp:mcp /home/mcp/$SERVICE_NAME/.env

# Debug: Verify .env file and contents
log "Verifying environment file..."
log "  File exists: $([ -f /home/mcp/$SERVICE_NAME/.env ] && echo 'YES' || echo 'NO')"
log "  File readable by mcp: $(sudo -u mcp test -r /home/mcp/$SERVICE_NAME/.env && echo 'YES' || echo 'NO')"
log "  File size: $(stat -c%s /home/mcp/$SERVICE_NAME/.env 2>/dev/null || echo 'UNKNOWN') bytes"
log "  MCP_STORAGE_BASE: $(grep MCP_STORAGE_BASE /home/mcp/$SERVICE_NAME/.env | cut -d= -f2 || echo 'NOT FOUND')"
log "  DATABASE_PATH: $(grep DATABASE_PATH /home/mcp/$SERVICE_NAME/.env | cut -d= -f2 || echo 'NOT FOUND')"
log "  ENVIRONMENT: $(grep ^ENVIRONMENT /home/mcp/$SERVICE_NAME/.env | cut -d= -f2 || echo 'NOT FOUND')"

# Test Python can load the environment
log "Testing Python environment loading..."
TEST_OUTPUT=$(sudo -u mcp bash -c "cd /home/mcp/$SERVICE_NAME && /home/mcp/$SERVICE_NAME/.venv/bin/python -c '
import os
import sys
from pathlib import Path

print(\"Python test starting...\")
print(\"  Working dir:\", os.getcwd())
print(\"  .env exists:\", Path(\".env\").exists())
print(\"  .env absolute:\", Path(\".env\").absolute())

# Test dotenv loading
try:
    from dotenv import load_dotenv
    print(\"  dotenv module found\")
    result = load_dotenv()
    print(\"  dotenv load_dotenv() returned:\", result)
    print(\"  MCP_STORAGE_BASE after load:\", os.getenv(\"MCP_STORAGE_BASE\", \"NOT SET\"))
    print(\"  DATABASE_PATH after load:\", os.getenv(\"DATABASE_PATH\", \"NOT SET\"))
except Exception as e:
    print(\"  ERROR loading dotenv:\", e)
    sys.exit(1)
'" 2>&1)

if [ $? -eq 0 ]; then
    log "Python environment test PASSED:"
    echo "$TEST_OUTPUT" | while IFS= read -r line; do
        log "    $line"
    done
else
    log "Python environment test FAILED:"
    echo "$TEST_OUTPUT" | while IFS= read -r line; do
        log "    $line"
    done
    log "ERROR: Python cannot load environment variables. This will cause service startup to fail."
fi

# Create systemd service
log "Creating systemd service..."

# Get server file from environment
SERVER_FILE="${SERVER_FILE:-NOT_SET}"
if [ "$SERVER_FILE" = "NOT_SET" ]; then
    log "ERROR: SERVER_FILE not set"
    exit 1
fi
log "Using server file: $SERVER_FILE"

cat > /etc/systemd/system/$SERVICE_NAME.service <<EOF
[Unit]
Description=$SERVICE_NAME MCP Server
After=network.target

[Service]
Type=simple
User=mcp
WorkingDirectory=/home/mcp/$SERVICE_NAME
Environment="ENVIRONMENT=prod"
ExecStart=/home/mcp/$SERVICE_NAME/.venv/bin/python $SERVER_FILE
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
EOF

# Start service
log "Starting MCP service..."
systemctl daemon-reload
systemctl enable $SERVICE_NAME
systemctl start $SERVICE_NAME

# Wait a moment for service to start
sleep 5

# Check service status
if systemctl is-active $SERVICE_NAME >/dev/null 2>&1; then
    log "MCP service started successfully"
else
    log "ERROR: MCP service failed to start"

    # Show service status
    log "Service status:"
    systemctl status $SERVICE_NAME --no-pager 2>&1 | while IFS= read -r line; do
        log "  $line"
    done

    # Get detailed error from journald
    log "Recent service logs from journald:"
    journalctl -u $SERVICE_NAME -n 50 --no-pager 2>&1 | while IFS= read -r line; do
        log "  $line"
    done

    # Try running the service manually to see the actual Python error
    log "Attempting manual run to capture Python error:"
    log "  Command: cd /home/mcp/$SERVICE_NAME && /home/mcp/$SERVICE_NAME/.venv/bin/python $SERVER_FILE"
    MANUAL_OUTPUT=$(sudo -u mcp bash -c "cd /home/mcp/$SERVICE_NAME && /home/mcp/$SERVICE_NAME/.venv/bin/python $SERVER_FILE" 2>&1 | head -100)
    echo "$MANUAL_OUTPUT" | while IFS= read -r line; do
        log "  $line"
    done

    exit 1
fi

# SSH hardening (do this last so we don't lock ourselves out during setup)
log "Applying SSH hardening..."
sed -i 's/#*PermitRootLogin.*/PermitRootLogin no/' /etc/ssh/sshd_config
sed -i 's/#*PasswordAuthentication.*/PasswordAuthentication no/' /etc/ssh/sshd_config
systemctl restart sshd

# ============================================
# HTTPS/SSL SETUP
# ============================================
log "=========================================="
log "Starting HTTPS/SSL configuration..."
log "=========================================="

# Get domain and email from environment
DOMAIN_NAME="${DOMAIN_NAME:-}"
LETSENCRYPT_EMAIL="${LETSENCRYPT_EMAIL:-}"

if [ -z "$DOMAIN_NAME" ]; then
    log "ERROR: DOMAIN_NAME not set"
    log "DOMAIN_NAME=${DOMAIN_NAME:-NOT_SET}"
    log "CRITICAL: Cannot proceed without HTTPS configuration"
    log "Service would be exposed without encryption!"
    exit 1
fi

# Check if using custom cert or Let's Encrypt (detect by file existence)
if [ -f "/etc/ssl/custom/$DOMAIN_NAME/cert.pem" ]; then
    log "HTTPS Configuration: Custom Certificate"
    log "  Domain: $DOMAIN_NAME"
    log "  Certificate: Custom SSL certificate"
else
    if [ -z "$LETSENCRYPT_EMAIL" ]; then
        log "ERROR: LETSENCRYPT_EMAIL not set for Let's Encrypt"
        log "LETSENCRYPT_EMAIL=${LETSENCRYPT_EMAIL:-NOT_SET}"
        log "CRITICAL: Cannot proceed without email for Let's Encrypt"
        exit 1
    fi
    log "HTTPS Configuration: Let's Encrypt"
    log "  Domain: $DOMAIN_NAME"
    log "  Email: $LETSENCRYPT_EMAIL"
fi

# Stop nginx if running (from phase1 install)
log "Stopping nginx service..."
if systemctl stop nginx; then
    log "nginx stopped successfully"
else
    log "nginx was not running (this is OK)"
fi

# Create webroot directory for Let's Encrypt
log "Creating Let's Encrypt webroot directory..."
if ! mkdir -p /var/www/certbot; then
    log "ERROR: Failed to create /var/www/certbot"
    exit 1
fi

if ! chown www-data:www-data /var/www/certbot; then
    log "ERROR: Failed to set permissions on /var/www/certbot"
    exit 1
fi
log "Webroot directory created: /var/www/certbot"

    # Create initial nginx config for HTTP (needed for Let's Encrypt challenge)
    log "Creating initial nginx configuration for HTTP..."
    cat > /etc/nginx/sites-available/mcp <<EOF
server {
    listen 80;
    listen [::]:80;
    server_name $DOMAIN_NAME;

    location /.well-known/acme-challenge/ {
        root /var/www/certbot;
    }

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host \$host;
        proxy_set_header X-Real-IP \$remote_addr;
        proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto \$scheme;
    }
}
EOF

    if [ $? -ne 0 ]; then
        log "ERROR: Failed to create nginx configuration file"
        exit 1
    fi
    log "nginx configuration file created"

    # Enable the site
    log "Enabling nginx site configuration..."
    if ! ln -sf /etc/nginx/sites-available/mcp /etc/nginx/sites-enabled/; then
        log "ERROR: Failed to enable nginx site"
        exit 1
    fi

    if ! rm -f /etc/nginx/sites-enabled/default; then
        log "WARNING: Could not remove default nginx site (may not exist)"
    fi

    # Test nginx config
    log "Testing nginx configuration..."
    NGINX_TEST_OUTPUT=$(nginx -t 2>&1)
    if [ $? -eq 0 ]; then
        log "nginx configuration test passed"
        log "nginx test output: $NGINX_TEST_OUTPUT"

        log "Starting nginx service..."
        if ! systemctl restart nginx; then
            log "ERROR: Failed to start nginx"
            log "nginx status: $(systemctl status nginx 2>&1)"
            exit 1
        fi

        # Verify nginx is running
        sleep 3
        if ! systemctl is-active nginx > /dev/null; then
            log "ERROR: nginx failed to stay running"
            log "nginx status: $(systemctl status nginx 2>&1)"
            exit 1
        fi
        log "nginx started successfully"

        # Check if we should use custom certificate (detect by file existence)
        if [ -f "/etc/ssl/custom/$DOMAIN_NAME/cert.pem" ]; then
            log "Using custom SSL certificate"

            # Check if custom cert component files exist
            CUSTOM_CERT_FILE="/etc/ssl/custom/$DOMAIN_NAME/cert.pem"
            CUSTOM_CA_BUNDLE="/etc/ssl/custom/$DOMAIN_NAME/ca-bundle.pem"
            CUSTOM_KEY_PATH="/etc/ssl/custom/$DOMAIN_NAME/privkey.pem"
            CUSTOM_FULLCHAIN_PATH="/etc/ssl/custom/$DOMAIN_NAME/fullchain.pem"

            if [ -f "$CUSTOM_CERT_FILE" ] && [ -f "$CUSTOM_CA_BUNDLE" ] && [ -f "$CUSTOM_KEY_PATH" ]; then
                log "Custom certificate components verified:"
                log "  Certificate: $CUSTOM_CERT_FILE"
                log "  CA Bundle: $CUSTOM_CA_BUNDLE"
                log "  Private Key: $CUSTOM_KEY_PATH"

                # Create fullchain by concatenating certificate + CA bundle (with proper newline)
                log "Creating fullchain certificate from components..."
                if { cat "$CUSTOM_CERT_FILE"; echo; cat "$CUSTOM_CA_BUNDLE"; } > "$CUSTOM_FULLCHAIN_PATH"; then
                    log "✓ Fullchain certificate created: $CUSTOM_FULLCHAIN_PATH"
                    CERT_EXIT_CODE=0  # Set success code to proceed with SSL setup
                    CERT_FULLCHAIN_PATH="$CUSTOM_FULLCHAIN_PATH"
                    CERT_PRIVKEY_PATH="$CUSTOM_KEY_PATH"
                else
                    log "ERROR: Failed to create fullchain certificate"
                    exit 1
                fi
            else
                log "ERROR: Custom certificate component files not found!"
                log "Expected files:"
                log "  Certificate: $CUSTOM_CERT_FILE"
                log "  CA Bundle: $CUSTOM_CA_BUNDLE"
                log "  Private Key: $CUSTOM_KEY_PATH"
                exit 1
            fi
        # Check if we should skip certbot (restored from backup)
        elif [ "${SKIP_CERTBOT:-false}" = "true" ]; then
            log "Using restored Let's Encrypt certificate, skipping certbot"

            # Verify restored cert exists
            if [ -f "/etc/letsencrypt/live/$DOMAIN_NAME/fullchain.pem" ]; then
                log "Restored certificate verified at /etc/letsencrypt/live/$DOMAIN_NAME/"
                CERT_EXIT_CODE=0  # Set success code to proceed with SSL setup
                CERT_FULLCHAIN_PATH="/etc/letsencrypt/live/$DOMAIN_NAME/fullchain.pem"
                CERT_PRIVKEY_PATH="/etc/letsencrypt/live/$DOMAIN_NAME/privkey.pem"
            else
                log "ERROR: Restored certificate not found!"
                exit 1
            fi
        else
            # Request Let's Encrypt certificate
            log "Requesting Let's Encrypt certificate..."

            # Check if we're using staging mode
            LETSENCRYPT_MODE="${LETSENCRYPT_MODE:-prod}"
            STAGING_FLAG=""
            if [ "$LETSENCRYPT_MODE" = "staging" ]; then
                STAGING_FLAG="--staging"
                log "Using Let's Encrypt STAGING environment (certificates will not be trusted)"
            else
                log "Using Let's Encrypt PRODUCTION environment"
            fi

            log "Running: certbot certonly --webroot --webroot-path /var/www/certbot --email $LETSENCRYPT_EMAIL --agree-tos --no-eff-email --domains $DOMAIN_NAME $STAGING_FLAG --non-interactive"

            CERTBOT_OUTPUT=$(certbot certonly \
                --webroot \
                --webroot-path /var/www/certbot \
                --email "$LETSENCRYPT_EMAIL" \
                --agree-tos \
                --no-eff-email \
                --domains "$DOMAIN_NAME" \
                $STAGING_FLAG \
                --non-interactive 2>&1)

            CERT_EXIT_CODE=$?

            # Log full certbot output regardless of success/failure
            log "Certbot output:"
            echo "$CERTBOT_OUTPUT" | while IFS= read -r line; do
                log "  $line"
            done
        fi

        # Unified certificate verification - works for all certificate sources
        if [ $CERT_EXIT_CODE -eq 0 ]; then
            log "SUCCESS: SSL certificate obtained"

            # For fresh Let's Encrypt certificates, set the paths
            if [ ! -f "/etc/ssl/custom/$DOMAIN_NAME/cert.pem" ] && [ "${SKIP_CERTBOT:-false}" = "false" ]; then
                CERT_FULLCHAIN_PATH="/etc/letsencrypt/live/$DOMAIN_NAME/fullchain.pem"
                CERT_PRIVKEY_PATH="/etc/letsencrypt/live/$DOMAIN_NAME/privkey.pem"
            fi

            # Unified verification - works for ANY certificate source
            if [ ! -f "$CERT_FULLCHAIN_PATH" ] || [ ! -f "$CERT_PRIVKEY_PATH" ]; then
                log "ERROR: Certificate files not found at expected paths"
                log "Expected files:"
                log "  Certificate: $CERT_FULLCHAIN_PATH"
                log "  Private Key: $CERT_PRIVKEY_PATH"
                exit 1
            fi

            log "Certificate files verified:"
            log "  Certificate: $CERT_FULLCHAIN_PATH"
            log "  Private Key: $CERT_PRIVKEY_PATH"

            # Update nginx config with SSL
            log "Updating nginx configuration with SSL..."
            cat > /etc/nginx/sites-available/mcp <<EOF
# HTTP server - redirect to HTTPS
server {
    listen 80;
    listen [::]:80;
    server_name $DOMAIN_NAME;

    location /.well-known/acme-challenge/ {
        root /var/www/certbot;
    }

    location / {
        return 301 https://\$server_name\$request_uri;
    }
}

# HTTPS server - reverse proxy to MCP
server {
    listen 443 ssl http2;
    listen [::]:443 ssl http2;
    server_name $DOMAIN_NAME;

    ssl_certificate $CERT_FULLCHAIN_PATH;
    ssl_certificate_key $CERT_PRIVKEY_PATH;

    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_ciphers HIGH:!aNULL:!MD5;
    ssl_prefer_server_ciphers off;
    ssl_session_cache shared:SSL:10m;
    ssl_session_timeout 10m;
    ssl_stapling on;
    ssl_stapling_verify on;

    add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;
    add_header X-Frame-Options "SAMEORIGIN" always;
    add_header X-Content-Type-Options "nosniff" always;
    add_header X-XSS-Protection "1; mode=block" always;

    access_log /var/log/nginx/mcp_access.log;
    error_log /var/log/nginx/mcp_error.log;

    proxy_http_version 1.1;
    proxy_set_header Upgrade \$http_upgrade;
    proxy_set_header Connection 'upgrade';
    proxy_set_header Host \$host;
    proxy_set_header X-Real-IP \$remote_addr;
    proxy_set_header X-Forwarded-For \$proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto \$scheme;
    proxy_cache_bypass \$http_upgrade;

    proxy_connect_timeout 300s;
    proxy_send_timeout 300s;
    proxy_read_timeout 300s;

    location /mcp {
        proxy_pass http://127.0.0.1:8000/mcp;
        proxy_set_header Authorization \$http_authorization;
        proxy_buffering off;
        client_max_body_size 100M;
    }

    location /health {
        proxy_pass http://127.0.0.1:8000/health;
        access_log off;
    }

    location / {
        return 404;
    }
}
EOF

            # Test and reload nginx with SSL config
            log "Testing nginx SSL configuration..."
            NGINX_SSL_TEST=$(nginx -t 2>&1)
            if [ $? -eq 0 ]; then
                log "nginx SSL configuration test passed"
                log "nginx test output: $NGINX_SSL_TEST"

                log "Reloading nginx with SSL configuration..."
                if ! systemctl reload nginx; then
                    log "ERROR: Failed to reload nginx with SSL config"
                    log "nginx status: $(systemctl status nginx 2>&1)"
                    exit 1
                fi

                # Verify nginx is still running with SSL
                sleep 2
                if ! systemctl is-active nginx > /dev/null; then
                    log "ERROR: nginx failed after SSL reload"
                    log "nginx status: $(systemctl status nginx 2>&1)"
                    exit 1
                fi

                log "SUCCESS: HTTPS successfully configured!"
                log "MCP service available at: https://$DOMAIN_NAME/mcp"

                # Set up auto-renewal
                log "Setting up SSL certificate auto-renewal..."
                if ! systemctl enable certbot.timer; then
                    log "ERROR: Failed to enable certbot timer"
                    exit 1
                fi

                if ! systemctl start certbot.timer; then
                    log "ERROR: Failed to start certbot timer"
                    exit 1
                fi

                # Verify timer is active
                TIMER_STATUS=$(systemctl is-active certbot.timer)
                if [ "$TIMER_STATUS" = "active" ]; then
                    log "Auto-renewal timer is active"
                    log "Timer status: $(systemctl status certbot.timer --no-pager | head -n 5)"
                else
                    log "ERROR: Certbot timer is not active"
                    log "Timer status: $(systemctl status certbot.timer --no-pager)"
                    exit 1
                fi
            else
                log "ERROR: nginx SSL configuration test failed"
                log "nginx test output: $NGINX_SSL_TEST"
                log "CRITICAL: Cannot proceed with invalid SSL configuration"
                exit 1
            fi
        else
            log "ERROR: Failed to obtain SSL certificate (exit code: $CERT_EXIT_CODE)"
            log "CRITICAL: Cannot proceed without SSL certificate"
            log "Common issues:"
            log "  - Domain DNS not pointing to this server's IP"
            log "  - Port 80 not accessible from internet"
            log "  - Domain already has too many certificates (rate limit)"
            exit 1
        fi
    else
        log "ERROR: nginx configuration test failed"
        log "nginx test output: $NGINX_TEST_OUTPUT"
        log "CRITICAL: Cannot proceed with invalid nginx configuration"
        exit 1
    fi

# Start fail2ban now that everything is set up
log "Starting fail2ban..."
systemctl start fail2ban
systemctl enable fail2ban

log "=========================================="
log "PHASE2_COMPLETE"
log "=========================================="

# Report final status
IP_ADDRESS=$(curl -s http://169.254.169.254/v1/public-ipv4 || echo 'IP-UNAVAILABLE')

# Since we fail hard if HTTPS setup fails, if we get here, HTTPS is configured
log "SUCCESS: MCP service is running with HTTPS"
log "Access URL: https://$DOMAIN_NAME/mcp"
log "Bearer token required in Authorization header"
log ""
log "Server Details:"
log "  IP Address: $IP_ADDRESS"
log "  SSH access: mcp@$IP_ADDRESS"
log ""
log "Service Commands:"
log "  Service status: systemctl status $SERVICE_NAME"
log "  Service logs: journalctl -u $SERVICE_NAME -f"
log "  Nginx status: systemctl status nginx"
log "  Nginx logs: tail -f /var/log/nginx/mcp_*.log"
log "  SSL cert status: certbot certificates"
log "  Timer status: systemctl status certbot.timer"
log "=========================================="
log ""

# Final certificate mode warning - this is ALWAYS the last message
LETSENCRYPT_MODE="${LETSENCRYPT_MODE:-prod}"
if [ "$LETSENCRYPT_MODE" = "staging" ]; then
    log "=========================================="
    log "⚠️  CERTIFICATE MODE: STAGING (NOT TRUSTED) ⚠️"
    log "=========================================="
    log "Your browser will show security warnings."
    log "This is EXPECTED for staging certificates."
    log "Change LETSENCRYPT_MODE=prod for real certs."
else
    log "=========================================="
    log "✅ CERTIFICATE MODE: PRODUCTION (TRUSTED)"
    log "=========================================="
    log "Your certificates are production-ready."
fi
log "=========================================="