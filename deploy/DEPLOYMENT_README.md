# MCP Server Deployment Guide

This guide covers the critical details and gotchas for deploying an MCP server on Vultr with HTTPS support and successfully making tool calls.

## Table of Contents
- [Vultr Deployment Gotchas](#vultr-deployment-gotchas)
- [HTTPS/SSL Configuration](#httpsssl-configuration)
- [MCP Protocol Gotchas](#mcp-protocol-gotchas)
- [Quick Start](#quick-start)
- [Troubleshooting](#troubleshooting)

## Vultr Deployment Gotchas

### 1. Python Version Matching
**Problem**: Your local Python version (e.g., 3.13) might not be available in Ubuntu repos.

**Solution**:
- The deployment detects your local `.venv` Python version
- Installs it via deadsnakes PPA on the server
- Uses full path `/usr/bin/python3.X` to avoid PATH issues

**Gotcha**: Python 3.13+ is very new - if deadsnakes doesn't have it yet, deployment will fail.

### 2. Environment File Separation
**Problem**: Mixing deployment credentials with server runtime config is a security risk.

**Solution**: Two separate files:
- `.env` - Local only (Vultr API key, SSH paths) - NEVER sent to server
- `.env.server` - Server config only (API keys, service settings) - sent to server

**Gotcha**: `.env.server` must NOT end with a newline, or appending `PYTHON_VERSION` will corrupt it.

### 3. Two-Phase Deployment
**Problem**: Can't clone private repos or configure services until secrets are on the server.

**Solution**:
- **Phase 1**: Runs via Vultr startup script (system setup, user creation, Python install)
- **Phase 2**: Runs after secrets transferred (repo clone, service setup)

**Gotcha**: Each phase needs a clear completion marker (`PHASE1_COMPLETE`, `PHASE2_COMPLETE`) for log monitoring.

### 4. SSH Key Management
**Problem**: Multiple SSH keys needed for different purposes.

**Solution**:
- Vultr SSH key (added via dashboard) - for initial root access
- Local SSH key (in `.env`) - for your access to the server
- GitHub deploy key - for cloning private repos

**Gotcha**: The script uses `mcp` user, not `root`, after Phase 1 completes.

### 5. Service Configuration
**Problem**: Wrong server file gets deployed by default.

**Solution**: Set `SERVER_FILE=research_server.py` in `.env.server`

**Gotcha**: FastMCP needs `ENVIRONMENT=prod` to use HTTP transport instead of stdio.

### 6. Vultr Reserved IPs (Recommended)
**Problem**: Server IP changes with each deployment, requiring DNS updates.

**Solution**: Use Vultr Reserved IPs ($3/month):
- Reserve a static IP in your region
- Point DNS to Reserved IP once
- Automatically attached during deployment
- Move between servers instantly

**Configuration**: Add to your `.env` file:
```bash
VULTR_RESERVED_IP=  # Your reserved IP
```

**Benefits**:
- DNS never needs updating (point to Reserved IP once)
- Blue-green deployments (spin up new, switch IP)
- Zero downtime migrations
- Consistent IP for whitelisting

**Gotcha**: Reserved IP must be in same region as your instances.

## HTTPS/SSL Configuration

### Overview
The deployment supports two certificate options:
1. **Let's Encrypt certificates** (default) - Free, automatic via certbot
2. **Custom certificates** (new) - Use certificates from commercial CAs like Namecheap

Both options use nginx reverse proxy for SSL termination.

### Network Architecture
```
Internet → HTTPS (443) → nginx → HTTP (127.0.0.1:8000) → MCP Service
             ↓
         HTTP (80) → Redirect to HTTPS
```

### Certificate Configuration Options

#### Option 1: Let's Encrypt (Default)
In your local `.env` file:
```bash
# Domain pointing to server (via DNS A record)
DOMAIN_NAME=mcp.yourdomain.com
# Email for Let's Encrypt notifications
LETSENCRYPT_EMAIL=your-email@example.com
# Let's Encrypt mode: staging (testing) or prod (real certs)
LETSENCRYPT_MODE=prod
```

#### Option 2: Custom Certificates (New)
For commercial certificates (Namecheap, DigiCert, etc.):
```bash
# Domain name (required)
DOMAIN_NAME=mcp.yourdomain.com
# Path to custom certificate directory
CA_CERT_DIR_PATH=/Users/you/.ca_certs/your_domain/
# Let's Encrypt config becomes optional (for backup/restore)
LETSENCRYPT_EMAIL=your-email@example.com  # optional
LETSENCRYPT_MODE=staging  # optional
```

Your certificate directory must contain **all three files**:
- `*.crt` or `*.pem` - Your certificate
- `*.ca-bundle` or `*chain.pem` - Intermediate certificates
- `*.key` or `privkey.pem` - Private key

**Benefits of custom certificates**:
- No Let's Encrypt rate limits (5 certs/week per domain)
- Extended validation (EV) certificates if needed
- Organization validation (OV) certificates
- Wildcard certificates for multiple subdomains

In `.env.server`:
```bash
# CRITICAL: Bind to localhost only for nginx proxy
MCP_HOST=127.0.0.1  # NOT 0.0.0.0
MCP_PORT=8000
```

### Automatic Setup Process

#### Let's Encrypt Mode
1. **nginx Configuration**: Sets up reverse proxy to MCP service
2. **Certificate Request**: Gets Let's Encrypt certificate via certbot
3. **SSL Configuration**: Configures strong TLS 1.2/1.3 with security headers
4. **Auto-renewal**: Enables systemd timer for certificate renewal

#### Custom Certificate Mode
1. **nginx Configuration**: Sets up reverse proxy to MCP service
2. **Certificate Upload**: Uploads certificate, CA bundle, and private key
3. **Fullchain Creation**: Concatenates certificate + CA bundle on server
4. **SSL Configuration**: Configures nginx to use custom certificate paths

### Security Features
- **TLS 1.2/1.3 only** - No older protocols
- **HSTS headers** - Forces HTTPS for all connections
- **Localhost binding** - MCP service not directly accessible from internet
- **Strong ciphers** - Modern encryption only

### Fail-Hard Behavior
**The deployment will FAIL if**:
- Domain or email not configured → Pre-flight check fails
- DNS not pointing to server → Certificate request fails → Deployment stops
- nginx configuration invalid → Deployment stops
- Any SSL error → Deployment stops

**Gotcha**: There's NO fallback to HTTP-only mode. HTTPS must work or deployment fails.

### DNS Setup Options

#### Option 1: Direct DNS
1. Deploy server first to get IP
2. Create A record: `mcp.yourdomain.com` → Server IP
3. Wait for DNS propagation (5-30 minutes)

#### Option 2: Vultr Reserved IP (Recommended)
1. Reserve static IP in Vultr ($3/month)
2. Point DNS to Reserved IP once
3. Attach Reserved IP to any deployment

### Verification
After deployment:
```bash
# Test HTTPS endpoint
curl -H "Authorization: Bearer your-token" https://mcp.yourdomain.com/mcp

# Check certificate
openssl s_client -connect mcp.yourdomain.com:443 -servername mcp.yourdomain.com < /dev/null

# On server - check nginx
sudo systemctl status nginx
sudo nginx -t

# Check SSL certificate
sudo certbot certificates
sudo systemctl status certbot.timer
```

### Common HTTPS Issues
- **Certificate request fails**: Check DNS points to server IP
- **nginx won't start**: Check configuration with `nginx -t`
- **Service not accessible**: Verify both nginx and research-mcp are running
- **Rate limits**: Let's Encrypt limits 5 certs/week per domain (use custom certs to avoid)
- **Invalid certificate chain**: For custom certs, ensure all three files are present and valid

### Upload Custom Certificate to Existing Server
```bash
# Upload certificate to running server
python launch.py upload-cert --ip YOUR_SERVER_IP

# Or specify files directly
python launch.py upload-cert --ip YOUR_SERVER_IP \
  --cert /path/to/cert.pem \
  --key /path/to/key.pem \
  --ca-bundle /path/to/ca-bundle.pem

# Then restart nginx on server
ssh mcp@YOUR_SERVER_IP 'sudo systemctl restart nginx'
```

## MCP Protocol Gotchas

### 1. Session Management
**Problem**: MCP over HTTP is stateless - no sticky sessions.

**Solution**: Every request needs the session ID header.

**Critical**: The header name is `Mcp-Session-Id` (exact capitalization), NOT:
- ❌ `X-Session-ID`
- ❌ `X-Session-Id`
- ❌ `Session-ID`
- ❌ `MCP-Session-ID`

### 2. Session Lifecycle
**Problem**: Tool calls fail with "Invalid request parameters" even with correct session ID.

**Solution**: You MUST follow the complete MCP lifecycle:

```python
# 1. Initialize session
response = requests.post(f"{server}/mcp", json={
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "client", "version": "1.0.0"}
    }
})
session_id = response.headers.get('Mcp-Session-Id')

# 2. Send initialized notification (REQUIRED!)
# This is a notification (no "id" field)
requests.post(f"{server}/mcp",
    headers={"Mcp-Session-Id": session_id},
    json={
        "jsonrpc": "2.0",
        "method": "notifications/initialized",
        "params": {}
    }
)

# 3. NOW you can call tools
requests.post(f"{server}/mcp",
    headers={"Mcp-Session-Id": session_id},
    json={
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/call",
        "params": {
            "name": "search",
            "arguments": {"query": "quantum computing"}
        }
    }
)
```

**Gotcha**: Missing `notifications/initialized` causes all tool calls to fail with `-32602`.

### 3. Response Format
**Problem**: Responses are in Server-Sent Events (SSE) format, not plain JSON.

**Solution**: Parse SSE responses:
```python
for line in response.iter_lines():
    if line.decode('utf-8').startswith('data: '):
        data = json.loads(line.decode('utf-8')[6:])
        # Process data
```

**Gotcha**: HTTP 202 (Accepted) is a success for notifications, not an error.

### 4. Tool Names
**Problem**: Tool names must match exactly what's defined in `@mcp.tool` decorators.

**Solution**: Check the actual server code for tool names:
```python
@mcp.tool
def search(query: str) -> Dict[str, Any]:  # Tool name is "search"
```

**Gotcha**: Tool names are NOT:
- ❌ The file name
- ❌ The module name
- ❌ What you think they should be
- ✅ The decorated function name

### 5. Authentication
**Problem**: FastMCP with HTTP transport requires JWT Bearer token authentication.

**Solution**: Every request needs:
```python
headers = {
    "Authorization": f"Bearer {jwt_token}",  # JWT token from auth setup
    "Mcp-Session-Id": session_id,
    "Content-Type": "application/json",
    "Accept": "application/json, text/event-stream"
}
```

**Gotchas**:
- Missing `Accept: text/event-stream` returns 406 Not Acceptable
- JWT tokens expire (default: 90 days) - check with `python -m auth.jwt_token verify <token>`
- Invalid/expired tokens return 401 Unauthorized

## Quick Start

### 1. Setup JWT Authentication
First, generate a secure JWT secret and tokens for your clients:

```bash
# Generate JWT secret (64-character secure random string)
python -m auth.jwt_token generate-secret

# Example output:
# Generated JWT secret:
#   ZL5y8bpfnS_lQqBXNCCR9dcDl3tvO98f9Hmrh7Sy0vnQv-zEl6B5i179il5qD3K_o8QYtCCUXx8y2bzSVuz7EA
#
# Add to .env or export:
#   JWT_SECRET=ZL5y8bpfnS_lQqBXNCCR9dcDl3tvO98f9Hmrh7Sy0vnQv-zEl6B5i179il5qD3K_o8QYtCCUXx8y2bzSVuz7EA

# CRITICAL: Save this JWT_SECRET permanently! You'll need it for:
# 1. Server deployment (.env.server)
# 2. Future token management (Step 3)
# 3. Token rotation and troubleshooting

# Add to your local .env file for ongoing token management:
echo "JWT_SECRET=ZL5y8bpfnS_lQqBXNCCR9dcDl3tvO98f9Hmrh7Sy0vnQv-zEl6B5i179il5qD3K_o8QYtCCUXx8y2bzSVuz7EA" >> .env

# Generate client tokens (uses JWT_SECRET from environment)
python -m auth.jwt_token generate "openai-client" --days 90 --scopes read,write
python -m auth.jwt_token generate "monitoring" --days 30 --scopes read

# Example output:
# Generated JWT token for client 'openai-client':
#   eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiJvcGVuYWktY2xpZW50Iiwi...
#
# Use in Authorization header:
#   Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...

# IMPORTANT: Save these tokens securely - you'll need them for client configuration!
```

**🔐 Security Note:** Store your JWT_SECRET in a password manager or secure location. Without it, you cannot generate new tokens or verify existing ones.

**💻 Local Development Setup:**
For local development without authentication, add this to your shell profile once:
```bash
# Add to ~/.zshrc, ~/.bashrc, or ~/.profile
echo 'export ENVIRONMENT=local-dev' >> ~/.zshrc
# Then restart your terminal or: source ~/.zshrc
```

This disables authentication for local development while keeping production secure by default.

### 2. Deploy to Vultr
```bash
cd deploy

# 1. Configure environment
# Copy and rename the template files
cp ".env.server template" .env.server
# Edit .env (create new file) with:
#   - Vultr API key, SSH paths
#   - VULTR_RESERVED_IP= (optional but recommended)
#   - DOMAIN_NAME=mcp.yourdomain.com
#   - LETSENCRYPT_EMAIL=your-email@example.com

# Edit .env.server with:
#   - MCP_HOST=127.0.0.1 (NOT 0.0.0.0)
#   - SERVER_FILE=research_server.py
#   - JWT_SECRET=your-jwt-secret-from-step-1
#   - ENVIRONMENT=prod (optional - defaults to prod for security)

# 2. Setup DNS
# Create A record: mcp.yourdomain.com → Server IP (or Reserved IP)

# 3. Deploy
python launch.py

# 4. Wait for completion (watch the logs)
# Takes ~5-10 minutes total
# Look for: "HTTPS successfully configured!"
```

### Test the Deployment
```bash
# Test HTTPS endpoint with JWT token
curl -H "Authorization: Bearer YOUR_JWT_TOKEN_FROM_STEP_1" \
     https://mcp.yourdomain.com/mcp

# Test with a simple tool call using curl
curl -X POST https://mcp.yourdomain.com/mcp \
  -H "Authorization: Bearer YOUR_JWT_TOKEN_FROM_STEP_1" \
  -H "Content-Type: application/json" \
  -d '{
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
      "protocolVersion": "2025-06-18",
      "capabilities": {},
      "clientInfo": {"name": "test", "version": "1.0.0"}
    }
  }'
```

### 3. JWT Token Management

After deployment, you can manage your JWT tokens. **Important:** You need the same JWT_SECRET from Step 1 in your environment:

```bash
# Set JWT_SECRET from Step 1 (if not already in environment)
export JWT_SECRET=your-secret-from-step-1
# OR source your .env file: source .env

# List all active tokens (requires JWT_SECRET to decode token metadata)
python -m auth.jwt_token list

# Example output:
# Active JWT tokens (2):
#
#   Client ID: openai-client
#     Created: 2025-09-23 22:57:52
#     Expires: 2025-12-22 22:57:52 (89 days remaining)
#     Scopes: read, write
#
#   Client ID: monitoring
#     Created: 2025-09-23 22:58:15
#     Expires: 2025-10-23 22:58:15 (29 days remaining)
#     Scopes: read

# Verify a specific token is valid
python -m auth.jwt_token verify eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...

# Generate additional tokens as needed (requires JWT_SECRET in environment)
python -m auth.jwt_token generate "new-client" --days 60 --scopes read,write

# Rotate JWT secret (IMPORTANT: invalidates all existing tokens!)
python -m auth.jwt_token generate-secret
# 1. Update JWT_SECRET in your local .env file
# 2. Update JWT_SECRET in .env.server and redeploy
# 3. Generate new tokens for all clients (old tokens will stop working)
```

**Token Security Best Practices:**
- **Store JWT_SECRET securely** - It's the master key for all token operations
- Generate unique tokens for each client/service
- Use appropriate expiration periods (30-90 days recommended)
- Rotate tokens regularly (but coordinate secret rotation carefully)
- Store tokens securely (environment variables, secret managers)
- Monitor token usage via server logs

**If You Lose JWT_SECRET:**
- You cannot generate new tokens or verify existing ones
- All existing tokens become unverifiable
- You'll need to:
  1. Generate a new JWT_SECRET
  2. Update server configuration and redeploy
  3. Generate and distribute new tokens to all clients

## Troubleshooting

### HTTPS/SSL Issues

#### Certificate request fails
```bash
# Check DNS resolution
nslookup mcp.yourdomain.com
# Should return your server IP

# Check port 80 is accessible
curl http://mcp.yourdomain.com/.well-known/acme-challenge/test

# On server - check certbot logs
ssh mcp@SERVER_IP 'sudo tail -100 /var/log/letsencrypt/letsencrypt.log'
```

#### nginx errors
```bash
# Test configuration
ssh mcp@SERVER_IP 'sudo nginx -t'

# Check nginx logs
ssh mcp@SERVER_IP 'sudo tail -f /var/log/nginx/error.log'

# Restart nginx
ssh mcp@SERVER_IP 'sudo systemctl restart nginx'
```

#### SSL certificate renewal
```bash
# Check renewal timer
ssh mcp@SERVER_IP 'sudo systemctl status certbot.timer'

# Test renewal
ssh mcp@SERVER_IP 'sudo certbot renew --dry-run'

# Force renewal (if needed)
ssh mcp@SERVER_IP 'sudo certbot renew --force-renewal'
```

### MCP Protocol Issues

#### "Missing session ID"
- Check you're using `Mcp-Session-Id` header (exact capitalization)
- Verify session ID is from server response, not self-generated

#### "Invalid request parameters"
- Ensure you sent `notifications/initialized` after `initialize`
- Check tool name matches exactly the `@mcp.tool` function name
- Verify arguments match the tool's signature

#### "Failed to validate request: Received request before initialization was complete"
- You skipped the `notifications/initialized` step
- This is REQUIRED by MCP protocol, not optional

### Service Issues

#### Server not responding
```bash
# Check service status
ssh mcp@SERVER_IP 'sudo systemctl status research-mcp'

# Check nginx status
ssh mcp@SERVER_IP 'sudo systemctl status nginx'

# Check logs
ssh mcp@SERVER_IP 'sudo journalctl -u research-mcp -f'

# Restart services
ssh mcp@SERVER_IP 'sudo systemctl restart research-mcp'
ssh mcp@SERVER_IP 'sudo systemctl restart nginx'
```

#### Wrong server file running
```bash
# Check which file is running
ssh mcp@SERVER_IP 'ps aux | grep python'

# Update systemd service
ssh mcp@SERVER_IP
sudo vim /etc/systemd/system/research-mcp.service
# Change ExecStart line to correct server file
sudo systemctl daemon-reload
sudo systemctl restart research-mcp
```

### Deployment Issues

#### Phase 2 fails
```bash
# Check deployment logs
ssh mcp@SERVER_IP 'sudo tail -f /var/log/startup.log'

# Common causes:
# - DOMAIN_NAME/LETSENCRYPT_EMAIL not set
# - DNS not configured
# - GitHub repo inaccessible
# - Python version mismatch
```

## Key Files

- `deploy/launch.py` - Main deployment script with certificate management
- `deploy/cert_manager.py` - Certificate management (Let's Encrypt & custom certs)
- `deploy/startup_script.sh` - Phase 1 system setup (includes nginx/certbot install)
- `deploy/phase2_setup.sh` - Phase 2 application and HTTPS setup
- `deploy/post_deploy_check.py` - Health check and diagnostics tool
- `deploy/.env.server` - Server configuration (copy from template, MCP_HOST must be 127.0.0.1)
- Manual testing via curl commands with correct MCP lifecycle

## Summary of Changes in This Version

### HTTPS/SSL Support (ENHANCED)
- **Automatic Let's Encrypt certificates** via certbot
- **Custom certificate support** for commercial CAs (Namecheap, DigiCert, etc.)
- **Certificate chain handling** with automatic fullchain creation
- **nginx reverse proxy** for SSL termination
- **Fail-hard behavior** - HTTPS must work or deployment fails
- **Auto-renewal** via systemd timer (Let's Encrypt only)

### New Certificate Management Features
- **CertificateManager class** - Unified handling of all certificate types
- **Custom certificate upload** - `upload-cert` command for existing servers
- **Automatic chain validation** - Requires cert + CA bundle + private key
- **Rate limit avoidance** - Use custom certs to bypass Let's Encrypt limits
- **Staging mode support** - Test deployments without rate limits

### Critical Configuration Changes
- **`.env`**: Added `DOMAIN_NAME` and `LETSENCRYPT_EMAIL` (required for Let's Encrypt)
- **`.env`**: Added `CA_CERT_DIR_PATH` (optional, for custom certificates)
- **`.env.server`**: Changed `MCP_HOST` from `0.0.0.0` to `127.0.0.1`
- **Server file**: Updated to `research_server.py`

### Enhanced Error Handling & Diagnostics
- **Modular certificate logic** - Cleaner, maintainable code structure
- **Post-deployment health checks** - `post_deploy_check.py`
- **Unified certificate verification** - Works for all certificate sources
- **Detailed logging** for all HTTPS setup steps
- **No fallback** to HTTP-only mode

## The Four Biggest Gotchas

1. **HTTPS**: MCP_HOST must be `127.0.0.1` (not `0.0.0.0`) for nginx proxy to work
2. **Vultr**: Environment files must be separate, Python versions must match
3. **MCP**: You MUST send `notifications/initialized` before any tool calls
4. **Config Loading**: Environment variables MUST be set - no defaults! The config now fails loud if MCP_STORAGE_BASE or DATABASE_PATH are missing. The .env file is loaded at module import time to ensure variables are available when needed.

Follow the lifecycle, use exact header names, configure HTTPS properly, and ensure your .env is complete.