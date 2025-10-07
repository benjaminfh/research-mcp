#!/usr/bin/env python3
"""
Post-deployment health check and diagnostics for MCP server.
Runs comprehensive tests and collects logs after deployment.

Usage:
    python deploy/post_deploy_check.py [--ip IP_ADDRESS]
"""

import os
import sys
import time
import json
import subprocess
import argparse
import socket
import requests
from pathlib import Path
from datetime import datetime
from launch import load_env_with_overlap_check


def load_config():
    """Load configuration from .env files."""
    config = {}

    # Check .env.server exists first
    server_env_path = None
    if Path("deploy/.env.server").exists():
        server_env_path = "deploy/.env.server"
    elif Path(".env.server").exists():
        server_env_path = ".env.server"
    else:
        print("ERROR: No .env.server file found")
        sys.exit(1)

    # Load both .env files with overlap detection
    # Exclude variables that legitimately need different values locally vs server
    exclude_vars = ["MCP_STORAGE_BASE", "DATABASE_PATH"]
    if Path(".env").exists():
        load_env_with_overlap_check(".env", server_env_path, exclude_vars)
    else:
        print("ERROR: No .env file found")
        sys.exit(1)

    # Load essential configs (now available from both files)
    config["SSH_KEY_PATH"] = os.getenv("SSH_KEY_PATH")
    config["DOMAIN_NAME"] = os.getenv("DOMAIN_NAME")
    config["SERVICE_NAME"] = os.getenv("SERVICE_NAME")

    # Generate a test JWT token for authentication testing
    jwt_secret = os.getenv("JWT_SECRET")
    if jwt_secret:
        try:
            # Import here to avoid requiring PyJWT for all operations
            from auth.jwt_token import generate_jwt_token
            # Generate a short-lived test token for post-deployment validation
            test_token = generate_jwt_token(
                client_id="post-deploy-test",
                secret=jwt_secret,
                expiry_days=1  # Short-lived test token
            )
            config["AUTH_TOKEN"] = test_token
        except ImportError:
            print("WARNING: PyJWT not available, cannot generate test token for authentication testing")
        except Exception as e:
            print(f"WARNING: Failed to generate test JWT token: {e}")
    else:
        print("WARNING: No JWT_SECRET found, authentication testing will be skipped")

    return config


def get_server_ip(config, args_ip=None):
    """Get server IP from args, domain, or user input."""
    if args_ip:
        return args_ip

    # Try resolving from domain
    if config.get("DOMAIN_NAME"):
        try:
            ip = socket.gethostbyname(config["DOMAIN_NAME"])
            print(f"Resolved {config['DOMAIN_NAME']} to {ip}")
            return ip
        except socket.gaierror:
            pass

    # Ask user
    ip = input("Enter server IP address: ").strip()
    if not ip:
        print("ERROR: No IP address provided")
        sys.exit(1)

    return ip


def check_ssh_connectivity(ip, ssh_key_path):
    """Test SSH connectivity to the server."""
    print("\n=== SSH Connectivity Test ===")

    cmd = f"ssh -o ConnectTimeout=5 -o StrictHostKeyChecking=no -i {ssh_key_path} mcp@{ip} 'echo SSH_OK'"
    result = subprocess.run(cmd, shell=True, capture_output=True, text=True)

    if result.returncode == 0 and "SSH_OK" in result.stdout:
        print("✓ SSH connection successful")
        return True
    else:
        print(f"✗ SSH connection failed")
        if result.stderr:
            print(f"  Error: {result.stderr}")
        return False


def check_system_resources(ip, ssh_key_path):
    """Check system resources on the server."""
    print("\n=== System Resources ===")

    # Check disk usage
    cmd = f"ssh -o StrictHostKeyChecking=no -i {ssh_key_path} mcp@{ip} 'df -h / | tail -1'"
    result = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    if result.returncode == 0:
        parts = result.stdout.strip().split()
        if len(parts) >= 5:
            print(f"✓ Disk usage: {parts[4]} used of {parts[1]} total")

    # Check memory
    cmd = f"ssh -o StrictHostKeyChecking=no -i {ssh_key_path} mcp@{ip} 'free -h | grep Mem'"
    result = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    if result.returncode == 0:
        parts = result.stdout.strip().split()
        if len(parts) >= 3:
            print(f"✓ Memory: {parts[2]} used of {parts[1]} total")

    # Check CPU load
    cmd = f"ssh -o StrictHostKeyChecking=no -i {ssh_key_path} mcp@{ip} 'uptime'"
    result = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    if result.returncode == 0:
        print(f"✓ System load: {result.stdout.strip()}")


def check_services(ip, ssh_key_path, service_name):
    """Check status of all relevant services."""
    print("\n=== Service Status ===")

    services_to_check = [
        service_name,
        "nginx",
    ]

    for service in services_to_check:
        cmd = f"ssh -o StrictHostKeyChecking=no -i {ssh_key_path} mcp@{ip} 'sudo systemctl is-active {service} 2>/dev/null || echo not_installed'"
        result = subprocess.run(cmd, shell=True, capture_output=True, text=True)

        status = result.stdout.strip()
        if status == "active":
            print(f"✓ {service}: running")
        elif status == "not_installed":
            print(f"- {service}: not installed")
        else:
            print(f"✗ {service}: {status}")

            # Get more info if service is not active
            if service == service_name:
                cmd = f"ssh -o StrictHostKeyChecking=no -i {ssh_key_path} mcp@{ip} 'sudo systemctl status {service} | head -10'"
                result = subprocess.run(cmd, shell=True, capture_output=True, text=True)
                if result.stdout:
                    print("  Service details:")
                    for line in result.stdout.split('\n'):
                        if line.strip():
                            print(f"    {line}")


def get_service_logs(ip, ssh_key_path, service_name, lines=50):
    """Fetch recent service logs."""
    print(f"\n=== Service Logs (last {lines} lines) ===")

    cmd = f"ssh -o StrictHostKeyChecking=no -i {ssh_key_path} mcp@{ip} 'sudo journalctl -u {service_name} -n {lines} --no-pager'"
    result = subprocess.run(cmd, shell=True, capture_output=True, text=True)

    if result.returncode == 0:
        print(result.stdout)
    else:
        print(f"✗ Failed to get logs: {result.stderr}")

    return result.stdout if result.returncode == 0 else None


def test_mcp_protocol(server_url, auth_token):
    """Test MCP protocol endpoints."""
    print("\n=== MCP Protocol Test ===")

    if not auth_token:
        print("⚠ No auth token configured, skipping MCP tests")
        return False

    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "Authorization": f"Bearer {auth_token}"
    }

    # Test 1: Initialize session
    print("\n1. Testing MCP initialize...")
    init_data = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {
                "name": "post-deploy-test",
                "version": "1.0.0"
            }
        }
    }

    try:
        response = requests.post(
            f"{server_url}/mcp",
            json=init_data,
            headers=headers,
            stream=True,
            timeout=10
        )

        print(f"   Status: {response.status_code}")

        if response.status_code == 200:
            session_id = response.headers.get('Mcp-Session-Id')
            if session_id:
                print(f"   ✓ Session initialized: {session_id}")

                # Read SSE stream to get server info
                for line in response.iter_lines():
                    if line:
                        line_str = line.decode('utf-8')
                        if line_str.startswith('data: '):
                            try:
                                data = json.loads(line_str[6:])
                                if "result" in data:
                                    server_info = data['result'].get('serverInfo', {})
                                    print(f"   ✓ Server: {server_info.get('name', 'Unknown')} v{server_info.get('version', '?')}")
                                    break
                            except json.JSONDecodeError:
                                pass

                return session_id
            else:
                print("   ✗ No session ID received")
        else:
            print(f"   ✗ Failed: HTTP {response.status_code}")
            if response.text:
                print(f"   Response: {response.text[:200]}")

    except requests.exceptions.RequestException as e:
        print(f"   ✗ Request failed: {e}")

    return None


def test_search_functionality(server_url, auth_token, session_id):
    """Test the search tool."""
    print("\n2. Testing search tool...")

    if not session_id:
        print("   ⚠ No session ID, skipping search test")
        return

    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "Authorization": f"Bearer {auth_token}",
        "Mcp-Session-Id": session_id
    }

    search_data = {
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/call",
        "params": {
            "name": "search",
            "arguments": {
                "query": "test query"
            }
        }
    }

    try:
        response = requests.post(
            f"{server_url}/mcp",
            json=search_data,
            headers=headers,
            stream=True,
            timeout=30
        )

        print(f"   Status: {response.status_code}")

        if response.status_code == 200:
            # Parse SSE response
            for line in response.iter_lines():
                if line:
                    line_str = line.decode('utf-8')
                    if line_str.startswith('data: '):
                        try:
                            data = json.loads(line_str[6:])
                            if "result" in data:
                                result = data["result"]
                                if isinstance(result, dict) and "results" in result:
                                    papers = result["results"]
                                    if isinstance(papers, list):
                                        print(f"   ✓ Search returned {len(papers)} results")
                                        return
                        except json.JSONDecodeError:
                            pass
            print("   ✗ No results in response")
        else:
            print(f"   ✗ Search failed: HTTP {response.status_code}")

    except requests.exceptions.RequestException as e:
        print(f"   ✗ Request failed: {e}")


def check_nginx_config(ip, ssh_key_path, domain):
    """Check nginx configuration and SSL certificates."""
    print("\n=== Nginx Configuration ===")

    # Check if nginx is installed
    cmd = f"ssh -o StrictHostKeyChecking=no -i {ssh_key_path} mcp@{ip} 'which nginx'"
    result = subprocess.run(cmd, shell=True, capture_output=True, text=True)

    if result.returncode != 0:
        print("- Nginx not installed")
        return

    # Check nginx config syntax
    cmd = f"ssh -o StrictHostKeyChecking=no -i {ssh_key_path} mcp@{ip} 'sudo nginx -t'"
    result = subprocess.run(cmd, shell=True, capture_output=True, text=True)

    if result.returncode == 0:
        print("✓ Nginx configuration valid")
    else:
        print(f"✗ Nginx configuration error: {result.stderr}")

    # Check SSL certificate if domain configured
    if domain:
        cert_path = f"/etc/letsencrypt/live/{domain}/fullchain.pem"
        cmd = f"ssh -o StrictHostKeyChecking=no -i {ssh_key_path} mcp@{ip} 'sudo test -f {cert_path} && echo exists'"
        result = subprocess.run(cmd, shell=True, capture_output=True, text=True)

        if "exists" in result.stdout:
            print(f"✓ SSL certificate found for {domain}")

            # Check certificate expiry
            cmd = f"ssh -o StrictHostKeyChecking=no -i {ssh_key_path} mcp@{ip} 'sudo openssl x509 -in {cert_path} -noout -dates'"
            result = subprocess.run(cmd, shell=True, capture_output=True, text=True)
            if result.returncode == 0:
                for line in result.stdout.split('\n'):
                    if line.strip():
                        print(f"  {line.strip()}")
        else:
            print(f"✗ SSL certificate not found for {domain}")


def check_environment_vars(ip, ssh_key_path):
    """Check critical environment variables on the server."""
    print("\n=== Environment Configuration ===")

    critical_vars = [
        "JWT_SECRET",
        "MCP_STORAGE_BASE",
        "DATABASE_PATH",
        "ENVIRONMENT",
        "MIRROR_URLS",  # PDF mirrors config
        "OPENALEX_EMAIL",
        "S2_API_KEY"
    ]

    cmd = f"ssh -o StrictHostKeyChecking=no -i {ssh_key_path} mcp@{ip} 'grep -E \"({'|'.join(critical_vars)})\" ~/.env'"
    result = subprocess.run(cmd, shell=True, capture_output=True, text=True)

    if result.returncode == 0:
        print("Server environment variables:")
        found_vars = {}
        for line in result.stdout.strip().split('\n'):
            if '=' in line:
                var, value = line.split('=', 1)
                found_vars[var] = value

        # Check critical vars
        for critical_var in critical_vars:
            value = found_vars.get(critical_var)
            if value:
                # Mask sensitive values
                if 'TOKEN' in critical_var or 'KEY' in critical_var or 'SECRET' in critical_var:
                    if len(value) > 10:
                        print(f"  {critical_var}={value[:10]}... (masked)")
                    else:
                        print(f"  {critical_var}=(set)")
                else:
                    print(f"  {critical_var}={value}")
            else:
                print(f"  {critical_var}=NOT SET")


def save_diagnostic_report(ip, logs, config):
    """Save diagnostic report to file."""
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"deploy/diagnostics_{ip}_{timestamp}.txt"

    with open(filename, 'w') as f:
        f.write(f"MCP Server Diagnostic Report\n")
        f.write(f"{'='*60}\n")
        f.write(f"Timestamp: {datetime.now().isoformat()}\n")
        f.write(f"Server IP: {ip}\n")
        if config.get("DOMAIN_NAME"):
            f.write(f"Domain: {config['DOMAIN_NAME']}\n")
        f.write(f"Service: {config.get('SERVICE_NAME', 'unknown')}\n")
        f.write(f"\n")

        if logs:
            f.write("Service Logs:\n")
            f.write("-" * 40 + "\n")
            f.write(logs)
            f.write("\n")

    print(f"\n✓ Diagnostic report saved to {filename}")
    return filename


def main():
    """Run post-deployment checks."""
    parser = argparse.ArgumentParser(description="Post-deployment health check for MCP server")
    parser.add_argument("--ip", help="Server IP address")
    parser.add_argument("--full", action="store_true", help="Run full diagnostics including logs")
    parser.add_argument("--logs", type=int, default=50, help="Number of log lines to fetch (default: 50)")

    args = parser.parse_args()

    # Load configuration
    config = load_config()

    if not config.get("SSH_KEY_PATH"):
        print("ERROR: SSH_KEY_PATH not configured in .env")
        sys.exit(1)

    # Get server IP
    ip = get_server_ip(config, args.ip)

    print("="*60)
    print("MCP Server Post-Deployment Check")
    print(f"Server: {ip}")
    if config.get("DOMAIN_NAME"):
        print(f"Domain: {config['DOMAIN_NAME']}")
    print("="*60)

    # Run checks
    success = True

    # 1. SSH connectivity
    if not check_ssh_connectivity(ip, config["SSH_KEY_PATH"]):
        print("\n✗ Cannot connect via SSH - aborting remaining checks")
        sys.exit(1)

    # 2. System resources
    check_system_resources(ip, config["SSH_KEY_PATH"])

    # 3. Service status
    check_services(ip, config["SSH_KEY_PATH"], config["SERVICE_NAME"])

    # 4. Check environment variables
    check_environment_vars(ip, config["SSH_KEY_PATH"])

    # 5. Nginx configuration (if applicable)
    if config.get("DOMAIN_NAME"):
        check_nginx_config(ip, config["SSH_KEY_PATH"], config["DOMAIN_NAME"])

    # 6. MCP protocol tests
    if config.get("DOMAIN_NAME"):
        server_url = f"https://{config['DOMAIN_NAME']}"
    else:
        server_url = f"http://{ip}:8000"

    session_id = test_mcp_protocol(server_url, config.get("AUTH_TOKEN"))
    if session_id:
        test_search_functionality(server_url, config.get("AUTH_TOKEN"), session_id)

    # 7. Get logs if requested
    logs = None
    if args.full:
        logs = get_service_logs(ip, config["SSH_KEY_PATH"], config["SERVICE_NAME"], args.logs)

    # 8. Save diagnostic report
    if args.full:
        save_diagnostic_report(ip, logs, config)

    # Summary
    print("\n" + "="*60)
    print("Post-Deployment Check Complete")
    print("="*60)

    if session_id:
        print("✓ Server is operational and responding to MCP requests")
        print(f"\nAccess URL: {server_url}/mcp")
        if config.get("AUTH_TOKEN"):
            print(f"Test token: {config['AUTH_TOKEN'][:10]}...")
    else:
        print("⚠ Server may have issues - check the logs above")
        print(f"\nDebug with: ssh -i {config['SSH_KEY_PATH']} mcp@{ip}")

    print("="*60)


if __name__ == "__main__":
    main()