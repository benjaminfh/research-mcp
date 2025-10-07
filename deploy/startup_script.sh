#!/bin/bash
# Vultr GPU Instance Startup Script for MCP
# This script runs on first boot to configure the server

set -e  # Exit on error

# Setup logging
LOG_FILE="/var/log/startup.log"
exec 1> >(tee -a "$LOG_FILE")
exec 2>&1

echo "=========================================="
echo "MCP GPU Instance Setup - $(date)"
echo "=========================================="

# Function to log with timestamp
log() {
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] $1"
}

log "Starting MCP instance configuration..."

# ============================================
# SYSTEM UPDATE
# ============================================
log "Updating system packages..."
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get upgrade -y

# ============================================
# CREATE MCP USER
# ============================================
log "Creating mcp user..."
if ! id -u mcp >/dev/null 2>&1; then
    useradd -m -s /bin/bash mcp
    usermod -aG sudo mcp
    echo "mcp ALL=(ALL) NOPASSWD:ALL" > /etc/sudoers.d/mcp
    log "User 'mcp' created with sudo privileges"
else
    log "User 'mcp' already exists"
fi

# ============================================
# SSH KEY SETUP
# ============================================
log "Setting up SSH keys for mcp user..."
mkdir -p /home/mcp/.ssh
chmod 700 /home/mcp/.ssh

# Copy root's authorized keys (from Vultr) to mcp user
if [ -f /root/.ssh/authorized_keys ]; then
    cp /root/.ssh/authorized_keys /home/mcp/.ssh/
    log "SSH keys copied from root"
else
    log "WARNING: No SSH keys found in /root/.ssh/authorized_keys"
    log "Skipping SSH key setup for mcp user"
fi

# Only proceed if authorized_keys exists and has content
if [ -f /home/mcp/.ssh/authorized_keys ] && [ -s /home/mcp/.ssh/authorized_keys ]; then
    chmod 600 /home/mcp/.ssh/authorized_keys
    chown -R mcp:mcp /home/mcp/.ssh
    log "SSH keys configured for mcp user"

    # Verify the keys are readable
    key_count=$(wc -l < /home/mcp/.ssh/authorized_keys)
    log "Found $key_count SSH key(s) for mcp user"
else
    log "ERROR: No SSH keys configured for mcp user - NOT disabling root login!"
    SKIP_SSH_HARDENING=1
fi

# ============================================
# SECURITY CONFIGURATION
# ============================================
log "Configuring security..."

# Install security packages
apt-get install -y ufw fail2ban unattended-upgrades

# Configure firewall
ufw default deny incoming
ufw default allow outgoing
ufw allow 22/tcp    # SSH
ufw allow 80/tcp    # HTTP (if needed for MCP)
ufw allow 443/tcp   # HTTPS (if needed for MCP)
ufw allow 8000/tcp  # MCP service port
ufw --force enable
log "Firewall configured"

# Configure fail2ban but don't start it yet
cat > /etc/fail2ban/jail.local <<EOF
[DEFAULT]
bantime = 3600
findtime = 600
maxretry = 5
# Whitelist localhost and private networks for monitoring
ignoreip = 127.0.0.1/8 ::1 10.0.0.0/8 172.16.0.0/12 192.168.0.0/16

[sshd]
enabled = true
port = 22
EOF

# Don't start fail2ban yet - will be started at the end
systemctl stop fail2ban
log "fail2ban configured (not started yet)"

# SSH hardening moved to phase2_setup.sh for safety
log "SSH hardening will be applied in Phase 2 after all setup is complete"

# ============================================
# INSTALL DEPENDENCIES
# ============================================
log "Installing system dependencies..."

# Install the specific Python version needed
PYTHON_VERSION="PYTHON_VERSION_PLACEHOLDER"
log "Installing Python $PYTHON_VERSION..."

# Add deadsnakes PPA for newer Python versions
apt-get install -y software-properties-common
add-apt-repository -y ppa:deadsnakes/ppa
apt-get update

# Install the specific Python version and web server packages
apt-get install -y \
    python${PYTHON_VERSION} \
    python${PYTHON_VERSION}-venv \
    python${PYTHON_VERSION}-dev \
    python3-pip \
    git \
    build-essential \
    curl \
    wget \
    htop \
    nvtop \
    tmux \
    vim \
    nginx \
    certbot \
    python3-certbot-nginx

log "System dependencies installed"

# Verify Python installation
log "Verifying Python $PYTHON_VERSION installation..."
if ! command -v python${PYTHON_VERSION} &> /dev/null; then
    log "ERROR: python${PYTHON_VERSION} not found after installation!"
    log "Installation of Python $PYTHON_VERSION failed"
    log "Available Python versions:"
    ls -la /usr/bin/python* | grep -v ".gz"
    exit 1
fi

# Verify Python venv module is available
if ! python${PYTHON_VERSION} -m venv --help &> /dev/null; then
    log "ERROR: python${PYTHON_VERSION}-venv module not available!"
    log "The venv module is required but not installed"
    exit 1
fi

log "Python $PYTHON_VERSION verified: $(which python${PYTHON_VERSION})"

# ============================================
# VERIFY GPU/CUDA
# ============================================
log "Checking GPU availability..."
if command -v nvidia-smi &> /dev/null; then
    nvidia-smi
    log "GPU detected successfully"

    # Install CUDA toolkit if not present
    if ! command -v nvcc &> /dev/null; then
        log "Installing CUDA toolkit..."
        # Vultr GPU instances should have CUDA pre-installed
        # But install if missing
        if ! apt-get install -y nvidia-cuda-toolkit; then
            log "ERROR: Failed to install CUDA toolkit"
            log "GPU instance requires CUDA - cannot continue"
            exit 1
        fi
    fi
else
    log "WARNING: No GPU detected. MCP will run in CPU mode."
fi

# ============================================
# PREPARATION FOR PHASE 2
# ============================================
log "System preparation complete."
log "Waiting for Phase 2 deployment (repository clone and service setup)..."
log "Phase 2 will be triggered after secrets are pushed."

# ============================================
# DATA DIRECTORIES
# ============================================
log "Creating data directories..."

# Create data directories with new structure
mkdir -p /opt/mcp-data/{papers/{arxiv,mirrors,openalex,unpaywall},processed}
chown -R mcp:mcp /opt/mcp-data
log "Data directories created at /opt/mcp-data"

# ============================================
# PHASE 2 PREPARATION
# ============================================
log "Phase 1 setup complete. System is ready for Phase 2 deployment."
log "Phase 2 will:"
log "  - Clone the repository"
log "  - Set up Python environment"
log "  - Create and start the MCP service"

# ============================================
# FINAL SETUP
# ============================================
log "Setting up monitoring and maintenance..."

# Create a status check script (updated for Phase 2)
cat > /home/mcp/check_status.sh <<'EOF'
#!/bin/bash
echo "=== System Status Check ==="
echo "Date: $(date)"
echo ""

# Read SERVICE_NAME from .env (required)
SERVICE_NAME=""
if [ -f ~/.env ]; then
    SERVICE_NAME=$(grep "^SERVICE_NAME=" ~/.env | cut -d= -f2)
fi

# SERVICE_NAME must be set - fail if not found
if [ -z "$SERVICE_NAME" ]; then
    echo "ERROR: SERVICE_NAME not found in ~/.env"
    echo "The status check script requires SERVICE_NAME to be configured."
    exit 1
fi

# Check if repository directory exists
REPO_DIR="/home/mcp/$SERVICE_NAME"
if [ -d "$REPO_DIR" ]; then
    echo "=== Repository Status ==="
    echo "Repository cloned: YES ($SERVICE_NAME)"
    if [ -f "$REPO_DIR/.venv/bin/python" ]; then
        echo "Python venv: READY"
    else
        echo "Python venv: NOT SET UP"
    fi
else
    echo "=== Repository Status ==="
    echo "Repository cloned: NO (waiting for Phase 2)"
fi
echo ""

# Check service status
if systemctl is-enabled "$SERVICE_NAME" &>/dev/null; then
    echo "=== Service Status ==="
    systemctl status "$SERVICE_NAME" --no-pager
    echo ""
    echo "=== Recent Logs ==="
    journalctl -u "$SERVICE_NAME" -n 20 --no-pager
else
    echo "=== Service Status ==="
    echo "Service not yet configured (waiting for Phase 2)"
fi
echo ""
echo "=== GPU Status ==="
nvidia-smi 2>/dev/null || echo "No GPU detected"
EOF

chmod +x /home/mcp/check_status.sh
chown mcp:mcp /home/mcp/check_status.sh

# ============================================
# COMPLETION
# ============================================
log "=========================================="
log "PHASE1_COMPLETE"
log "=========================================="
log ""
log "Phase 1 complete! System is prepared."
log "SSH as: mcp@$(curl -s http://169.254.169.254/v1/public-ipv4 || echo 'IP-UNAVAILABLE')"
log ""
log "Check status: /home/mcp/check_status.sh"
log "Waiting for Phase 2 deployment to complete setup..."
log ""

# fail2ban startup moved to phase2_setup.sh for safety
log "fail2ban will be started in Phase 2 after all setup is complete"

log "Setup completed at $(date)"
log "IP address: $(curl -s http://169.254.169.254/v1/public-ipv4 || echo 'IP-UNAVAILABLE')"
log "=========================================="