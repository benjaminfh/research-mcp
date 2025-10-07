#!/usr/bin/env python3
"""
Simple Vultr GPU instance launcher for MCP deployment.
Following KISS principles - straightforward, debuggable, no magic.

Usage:
    python launch.py           # Deploy new instance (default)
    python launch.py update    # Update existing instance
    python launch.py update --ip 111.111.x.x  # Update specific IP

To clean up:
    python cleanup_servers.py   # Get the list of servers
    python cleanup_servers.py  --server id|name --force  # Kill by id or name
"""

import os
import sys
import time
import json
import base64
import subprocess
import requests
import argparse
import socket
import ssl
from urllib3.exceptions import SSLError as UrllibSSLError
from cert_manager import CertificateManager
from pathlib import Path
from datetime import datetime
from dotenv import load_dotenv
from vultr_common import vultr_request


def load_env_with_overlap_check(primary_path, secondary_path, exclude_from_check=None):
    """
    Load two env files and error if they have overlapping variables.

    Args:
        primary_path: Path to primary .env file (e.g., ".env")
        secondary_path: Path to secondary .env file (e.g., "deploy/.env.server")
        exclude_from_check: List of variable names to exclude from overlap checking

    Raises:
        SystemExit: If overlapping variables are found
    """
    if exclude_from_check is None:
        exclude_from_check = []
    # Parse variables from both files without loading into environment
    primary_vars = {}
    secondary_vars = {}

    # Read primary file
    if Path(primary_path).exists():
        with open(primary_path, 'r') as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith('#') and '=' in line:
                    key = line.split('=', 1)[0].strip()
                    primary_vars[key] = True

    # Read secondary file
    if Path(secondary_path).exists():
        with open(secondary_path, 'r') as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith('#') and '=' in line:
                    key = line.split('=', 1)[0].strip()
                    secondary_vars[key] = True

    # Check for overlaps, excluding specified variables
    all_overlaps = set(primary_vars.keys()) & set(secondary_vars.keys())
    overlapping_vars = all_overlaps - set(exclude_from_check)

    if overlapping_vars:
        print("✗ ERROR: Variables defined in both .env files!")
        print(f"Primary file: {primary_path}")
        print(f"Secondary file: {secondary_path}")
        print(f"Overlapping variables: {', '.join(sorted(overlapping_vars))}")
        if all_overlaps != overlapping_vars:
            excluded = sorted(all_overlaps & set(exclude_from_check))
            print(f"Excluded from check: {', '.join(excluded)}")
        print("Each variable should be defined in exactly one file.")
        sys.exit(1)

    # No overlaps - safe to load both files
    load_dotenv(primary_path)
    load_dotenv(secondary_path)

    print(f"✓ Loaded {primary_path} and {secondary_path} (no overlaps)")


def pre_flight_check(mode="deploy"):
    """
    Pre-flight check: validate requirements before operations.

    Args:
        mode: "deploy" for new deployments, "update" for updates
    """
    if mode == "deploy":
        print("=== PRE-FLIGHT CHECK ===")
    else:
        print("=== PRE-FLIGHT CHECK (UPDATE MODE) ===")

    config = {}

    # Check .env.server exists first
    server_env_path = None
    if Path("deploy/.env.server").exists():
        server_env_path = "deploy/.env.server"
    else:
        print("✗ ERROR: No .env.server file found")
        sys.exit(1)

    # Load both .env files with overlap detection
    # Exclude variables that legitimately need different values locally vs server
    exclude_vars = ["MCP_STORAGE_BASE", "DATABASE_PATH"]
    if Path(".env").exists():
        load_env_with_overlap_check(".env", server_env_path, exclude_vars)
    else:
        print("✗ ERROR: No .env file found")
        sys.exit(1)

    # Define required variables based on mode
    if mode == "deploy":
        required_vars = [
            "VULTR_API_KEY",
            "VULTR_REGION",
            "VULTR_PLAN",
            "VULTR_SSH_KEYS",
            "SSH_KEY_PATH",
            "DOMAIN_NAME",  # Required for HTTPS
            "VULTR_RESERVED_IP_ID",  # Required - Reserved IP UUID
            "SERVICE_NAME",
            "CERT_LOCAL_BACKUP_PATH",  # Required for certificate backup/restore
            "MCP_HOST",
            "MCP_PORT",
            "MCP_PATH",
            "STATELESS_HTTP",
            "JWT_SECRET",  # Required for production authentication
        ]

        # Check if using custom certificates
        custom_cert_dir = os.getenv("CA_CERT_DIR_PATH")
        if custom_cert_dir:
            print("✓ Custom certificate directory configured")
            config["CA_CERT_DIR_PATH"] = custom_cert_dir
            # For custom certs, Let's Encrypt config is optional
            letsencrypt_email = os.getenv("LETSENCRYPT_EMAIL")
            if letsencrypt_email:
                config["LETSENCRYPT_EMAIL"] = letsencrypt_email
                print(f"✓ LETSENCRYPT_EMAIL = {letsencrypt_email} (backup for custom certs)")
            letsencrypt_mode = os.getenv("LETSENCRYPT_MODE", "prod")
            config["LETSENCRYPT_MODE"] = letsencrypt_mode
            print(f"✓ LETSENCRYPT_MODE = {letsencrypt_mode}")
        else:
            # Using Let's Encrypt - require email and mode
            required_vars.extend(["LETSENCRYPT_EMAIL", "LETSENCRYPT_MODE"])

    else:  # update mode
        required_vars = [
            "SSH_KEY_PATH",
            "CERT_LOCAL_BACKUP_PATH",  # Required for certificate backup
            "DOMAIN_NAME",  # Required for backup functionality
            "SERVICE_NAME",  # Required for backup functionality
        ]

        # Check if using custom certificates
        custom_cert_dir = os.getenv("CA_CERT_DIR_PATH")
        if custom_cert_dir:
            print("✓ Custom certificate directory configured")
            config["CA_CERT_DIR_PATH"] = custom_cert_dir
            # For custom certs, LETSENCRYPT_MODE is optional
            letsencrypt_mode = os.getenv("LETSENCRYPT_MODE")
            if letsencrypt_mode:
                config["LETSENCRYPT_MODE"] = letsencrypt_mode
                print(f"✓ LETSENCRYPT_MODE = {letsencrypt_mode}")
        else:
            # Using Let's Encrypt - require mode
            required_vars.append("LETSENCRYPT_MODE")

    # Check all required environment variables
    for var in required_vars:
        value = os.getenv(var)
        if not value:
            print(f"✗ ERROR: {var} not set in .env")
            sys.exit(1)
        config[var] = value
        if "KEY" in var or "TOKEN" in var:
            print(f"✓ {var} is set")
        else:
            print(f"✓ {var} = {value}")

    # Deploy-specific additional checks
    if mode == "deploy":
        # Validate JWT_SECRET strength
        jwt_secret = config.get("JWT_SECRET")
        if jwt_secret:
            if len(jwt_secret) < 32:
                print(f"✗ ERROR: JWT_SECRET must be at least 32 characters for security (currently {len(jwt_secret)})")
                print("Generate a secure secret with: python -m auth.jwt_token generate-secret")
                sys.exit(1)
            print(f"✓ JWT_SECRET is secure ({len(jwt_secret)} characters)")
        else:
            print("✗ ERROR: JWT_SECRET is required for production authentication")
            print("Generate a secure secret with: python -m auth.jwt_token generate-secret")
            sys.exit(1)

        # Validate ENVIRONMENT configuration in .env.server
        def parse_env_file(file_path):
            """Parse .env file and return dictionary of variables."""
            env_vars = {}
            try:
                with open(file_path, 'r') as f:
                    for line in f:
                        line = line.strip()
                        if line and not line.startswith('#') and '=' in line:
                            key, value = line.split('=', 1)
                            env_vars[key.strip()] = value.strip()
            except FileNotFoundError:
                pass
            return env_vars

        server_env_vars = parse_env_file(server_env_path)
        server_environment = server_env_vars.get("ENVIRONMENT")

        if not server_environment:
            print("⚠️  WARNING: ENVIRONMENT not set in .env.server, will default to 'prod'")
        elif server_environment == "local-dev":
            print("✗ ERROR: ENVIRONMENT=local-dev in .env.server is invalid for deployment")
            print("Remove ENVIRONMENT from .env.server (defaults to 'prod') or set ENVIRONMENT=prod")
            sys.exit(1)
        else:
            print(f"✓ ENVIRONMENT = {server_environment}")

        # Validate custom certificate files if configured
        custom_cert_dir = config.get("CA_CERT_DIR_PATH")
        if custom_cert_dir:
            cert_mgr = CertificateManager(config, config["SSH_KEY_PATH"], "localhost")
            cert_file, ca_bundle_file, key_file = cert_mgr.validate_custom_certificate_files()
            if not cert_file or not ca_bundle_file or not key_file:
                print("✗ ERROR: Invalid custom certificate files")
                sys.exit(1)

        # Check all required files exist
        required_files = [
            ("SSH private key", config["SSH_KEY_PATH"]),
            ("startup_script.sh", "deploy/startup_script.sh"),
            ("phase2_setup.sh", "deploy/phase2_setup.sh"),
            (".env.server", server_env_path)
        ]

        for name, path in required_files:
            if not Path(path).exists():
                print(f"✗ ERROR: {name} not found at {path}")
                sys.exit(1)
            print(f"✓ {name} exists")
    else:
        # Update-specific checks
        if not Path(config["SSH_KEY_PATH"]).exists():
            print(f"✗ ERROR: SSH key not found at {config['SSH_KEY_PATH']}")
            sys.exit(1)
        print(f"✓ SSH key exists")

    # Store server env path for later use
    config["SERVER_ENV_PATH"] = server_env_path

    print("\nPre-flight check PASSED!\n")
    return config


def get_python_version():
    """Get Python version from local .venv."""
    venv_python = Path(".venv/bin/python")
    if not venv_python.exists():
        print("ERROR: .venv/bin/python not found")
        print("Please create a virtual environment first: python -m venv .venv")
        sys.exit(1)

    result = subprocess.run([str(venv_python), "--version"], capture_output=True, text=True)
    if result.returncode != 0:
        print("ERROR: Failed to get Python version from .venv")
        sys.exit(1)

    # Parse "Python 3.13.5" -> "3.13"
    version_str = result.stdout.strip().split()[1]
    version = ".".join(version_str.split(".")[:2])
    print(f"Detected Python {version} from local .venv")
    return version


def create_instance(config):
    """Step 1: Create Vultr instance with startup script."""
    print("\n=== STEP 1: Creating Vultr instance ===")

    # Get Python version from local .venv
    python_version = get_python_version()

    # Load and prepare startup script
    script_path = Path("deploy/startup_script.sh")
    if not script_path.exists():
        print("ERROR: startup_script.sh not found")
        sys.exit(1)

    with open(script_path, 'r') as f:
        script_content = f.read()

    # Replace Python version placeholder with detected version
    script_content = script_content.replace("PYTHON_VERSION_PLACEHOLDER", python_version)

    # Base64 encode the script
    encoded_script = base64.b64encode(script_content.encode()).decode()

    # Get SSH keys from Vultr
    print("Fetching SSH keys from Vultr...")
    response = vultr_request("GET", "/ssh-keys", config["VULTR_API_KEY"])
    if response.status_code != 200:
        print(f"ERROR: Failed to fetch SSH keys: {response.text}")
        sys.exit(1)

    ssh_keys = response.json()["ssh_keys"]
    key_map = {k["name"]: k["id"] for k in ssh_keys}

    # Find our SSH key IDs
    key_names = [k.strip() for k in config["VULTR_SSH_KEYS"].split(",")]
    key_ids = []
    for name in key_names:
        if name not in key_map:
            print(f"ERROR: SSH key '{name}' not found in Vultr")
            print(f"Available keys: {', '.join(key_map.keys())}")
            sys.exit(1)
        key_ids.append(key_map[name])

    print(f"Using SSH keys: {', '.join(key_names)}")

    # Create startup script in Vultr
    print("Creating startup script...")
    script_data = {
        "name": f"mcp-startup-{datetime.now().strftime('%Y%m%d-%H%M%S')}",
        "script": encoded_script,
        "type": "boot"
    }

    response = vultr_request("POST", "/startup-scripts", config["VULTR_API_KEY"], script_data)
    if response.status_code != 201:
        print(f"ERROR: Failed to create startup script: {response.text}")
        sys.exit(1)

    script_id = response.json()["startup_script"]["id"]
    print(f"Startup script created: {script_id}")

    # Create the instance
    instance_name = f"mcp-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    instance_data = {
        "region": config["VULTR_REGION"],
        "plan": config["VULTR_PLAN"],
        "label": instance_name,
        "hostname": instance_name,
        "os_id": 1743,  # Ubuntu 22.04
        "sshkey_id": key_ids,
        "script_id": script_id,
        "backups": "disabled",
        "enable_ipv6": False,
        "tags": ["mcp"],
        "reserved_ipv4": config["VULTR_RESERVED_IP_ID"],  # Use the UUID directly
    }

    print(f"Creating instance '{instance_name}'...")
    print(f"  Region: {config['VULTR_REGION']}")
    print(f"  Plan: {config['VULTR_PLAN']}")

    response = vultr_request("POST", "/instances", config["VULTR_API_KEY"], instance_data)
    if response.status_code != 202:
        print(f"ERROR: Failed to create instance: {response.text}")
        sys.exit(1)

    instance = response.json()["instance"]
    print(f"Instance created: {instance['id']}")

    return instance


def poll_instance_status(instance_id, api_key, config):
    """Step 2: Poll Vultr API for instance status."""
    print("\n=== STEP 2: Waiting for instance to be ready ===")

    reserved_ip = None

    for attempt in range(30):  # Max 5 minutes
        try:
            response = vultr_request("GET", f"/instances/{instance_id}", api_key)
            if response.status_code != 200:
                print(f"ERROR: Failed to get instance status: {response.text}")
                if attempt < 29:  # Don't exit immediately, retry a few times
                    print("  Retrying in 10 seconds...")
                    time.sleep(10)
                    continue
                else:
                    sys.exit(1)
        except Exception as e:
            print(f"  Connection error on attempt {attempt + 1}/30: {str(e)[:100]}...")
            if attempt < 29:
                print("  Retrying in 10 seconds...")
                time.sleep(10)
                continue
            else:
                print("  Failed to connect to Vultr API after 30 attempts")
                sys.exit(1)

        instance = response.json()["instance"]
        status = instance["status"]
        power = instance["power_status"]
        ip = instance.get("main_ip", "0.0.0.0")

        # Check for reserved IP in the response
        v4_network = instance.get("v4_network_ip", None)
        if v4_network:
            reserved_ip = v4_network

        print(f"  Status: {status}, Power: {power}, IP: {ip}")

        if status == "active" and power == "running" and ip != "0.0.0.0":
            # The reserved IP should be assigned by now
            if reserved_ip:
                print(f"Instance is ready!")
                print(f"  Instance IP: {ip}")
                print(f"  Reserved IP: {reserved_ip} (using this for connection)")
                # Store reserved IP in config for later use
                config["RESERVED_IP"] = reserved_ip
                return reserved_ip
            else:
                # If we have a reserved IP ID but no reserved IP assigned yet, use main IP
                print(f"Instance is ready!")
                print(f"  Using main IP: {ip}")
                return ip

        time.sleep(10)

    print("ERROR: Instance not ready after 5 minutes")
    sys.exit(1)


def wait_for_ssh(ip, ssh_key_path):
    """Step 4: Poll SSH availability."""
    print("\n=== STEP 4: Waiting for SSH ===")

    for i in range(20):  # Max 10 minutes
        cmd = f"ssh -o ConnectTimeout=5 -o StrictHostKeyChecking=no -i {ssh_key_path} root@{ip} 'echo SSH_OK'"
        result = subprocess.run(cmd, shell=True, capture_output=True, text=True)

        if result.returncode == 0 and "SSH_OK" in result.stdout:
            print("SSH is ready!")
            return True

        print(f"  SSH not ready yet... ({i*30}s elapsed)")
        time.sleep(30)

    print("ERROR: SSH not available after 10 minutes")
    sys.exit(1)


def tail_logs(ip, ssh_key_path, phase_marker):
    """Step 5/8: Tail logs until completion marker found."""
    print(f"\n=== Tailing logs for {phase_marker} ===")

    cmd = f"ssh -o StrictHostKeyChecking=no -i {ssh_key_path} root@{ip} 'tail -f /var/log/startup.log'"
    proc = subprocess.Popen(cmd, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1)

    start_time = time.time()
    timeout = 600  # 10 minutes max

    try:
        for line in proc.stdout:
            print(line.rstrip())
            if phase_marker in line:
                print(f"\n{phase_marker} detected!")
                proc.terminate()
                return True

            if time.time() - start_time > timeout:
                print(f"\nERROR: Timeout waiting for {phase_marker}")
                proc.terminate()
                sys.exit(1)

    except KeyboardInterrupt:
        proc.terminate()
        print("\nLog tailing interrupted by user")
        sys.exit(1)

    # If we get here, the SSH connection died
    proc.terminate()
    print(f"\nERROR: Lost connection while waiting for {phase_marker}")
    sys.exit(1)


def transfer_assets(ip, ssh_key_path, config):
    """Step 6: Transfer assets to server."""
    print("\n=== STEP 6: Transferring assets ===")

    # Get Python version for phase2
    python_version = get_python_version()

    # Copy .env.server
    print("Copying .env.server...")
    cmd = f"scp -o StrictHostKeyChecking=no -i {ssh_key_path} {config['SERVER_ENV_PATH']} mcp@{ip}:~/.env"
    result = subprocess.run(cmd, shell=True, capture_output=True)
    if result.returncode != 0:
        print(f"ERROR: Failed to copy .env.server: {result.stderr.decode()}")
        sys.exit(1)

    # Append Python version to .env (with newline first to ensure it's on its own line)
    print(f"Setting PYTHON_VERSION={python_version} in .env...")
    cmd = f"ssh -o StrictHostKeyChecking=no -i {ssh_key_path} mcp@{ip} 'echo -e \"\\nPYTHON_VERSION={python_version}\" >> ~/.env'"
    result = subprocess.run(cmd, shell=True, capture_output=True)
    if result.returncode != 0:
        print(f"ERROR: Failed to append PYTHON_VERSION: {result.stderr.decode()}")
        sys.exit(1)

    # Handle certificate configuration
    cert_mgr = CertificateManager(config, ssh_key_path, ip)
    if not cert_mgr.transfer_domain_config():
        print("ERROR: Failed to transfer domain configuration")
        sys.exit(1)

    # Verify it was added
    cmd = f"ssh -o StrictHostKeyChecking=no -i {ssh_key_path} mcp@{ip} 'grep PYTHON_VERSION ~/.env'"
    result = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    if result.returncode != 0 or "PYTHON_VERSION" not in result.stdout:
        print("ERROR: PYTHON_VERSION not found in .env after append")
        sys.exit(1)
    print(f"Verified: {result.stdout.strip()}")

    # Copy phase2 script
    print("Copying phase2_setup.sh...")
    cmd = f"scp -o StrictHostKeyChecking=no -i {ssh_key_path} deploy/phase2_setup.sh mcp@{ip}:~/phase2_setup.sh"
    result = subprocess.run(cmd, shell=True, capture_output=True)
    if result.returncode != 0:
        print(f"ERROR: Failed to copy phase2_setup.sh: {result.stderr.decode()}")
        sys.exit(1)

    # Handle certificate deployment (custom certs or Let's Encrypt restore)
    cert_mgr.handle_certificate_deployment()

    print("Assets transferred successfully")


def trigger_phase2(ip, ssh_key_path):
    """Step 7: Trigger phase 2 script."""
    print("\n=== STEP 7: Triggering Phase 2 ===")

    # First make executable and check it exists
    cmd = f"ssh -o StrictHostKeyChecking=no -i {ssh_key_path} mcp@{ip} 'chmod +x ~/phase2_setup.sh && ls -la ~/phase2_setup.sh'"
    result = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    if result.returncode != 0:
        print(f"ERROR: phase2_setup.sh not found or not accessible: {result.stderr}")
        sys.exit(1)

    # Now trigger it (keep output to see any immediate errors)
    cmd = f"ssh -o StrictHostKeyChecking=no -i {ssh_key_path} mcp@{ip} 'sudo nohup ~/phase2_setup.sh > /dev/null 2>&1 & echo Phase2_PID: $!'"
    result = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    if result.returncode != 0:
        print(f"ERROR: Failed to trigger phase2: {result.stderr}")
        sys.exit(1)

    if "Phase2_PID:" in result.stdout:
        print(f"Phase 2 triggered: {result.stdout.strip()}")
    else:
        print("ERROR: Phase 2 may not have started properly")
        sys.exit(1)

    time.sleep(3)  # Give it a moment to start


def verify_success(ip, ssh_key_path, config):
    """Step 9: Verify deployment success."""
    print("\n=== STEP 9: Verifying deployment ===")

    # Get service name and generate repo path from it
    service_name = config["SERVICE_NAME"]
    repo_path = f"/home/mcp/{service_name}"

    # Check if service is running
    cmd = f"ssh -o StrictHostKeyChecking=no -i {ssh_key_path} mcp@{ip} 'sudo systemctl is-active {service_name}'"
    result = subprocess.run(cmd, shell=True, capture_output=True, text=True)

    if "active" in result.stdout:
        print(f"✓ {service_name} service is running")
    else:
        print(f"✗ {service_name} service not running")
        return False

    # Check if repository exists
    cmd = f"ssh -o StrictHostKeyChecking=no -i {ssh_key_path} mcp@{ip} 'ls -d {repo_path}'"
    result = subprocess.run(cmd, shell=True, capture_output=True)

    if result.returncode == 0:
        print("✓ Repository cloned")
    else:
        print("✗ Repository not found")
        return False

    # Check nginx if HTTPS is configured
    domain = config.get("DOMAIN_NAME", "")
    if domain:
        cmd = f"ssh -o StrictHostKeyChecking=no -i {ssh_key_path} mcp@{ip} 'sudo systemctl is-active nginx'"
        result = subprocess.run(cmd, shell=True, capture_output=True, text=True)

        if "active" in result.stdout:
            print("✓ Nginx is running")

            # Check SSL certificate - handle both custom and Let's Encrypt certificates
            use_custom_cert = bool(config.get("CA_CERT_DIR_PATH"))

            if use_custom_cert:
                cert_path = f"/etc/ssl/custom/{domain}/fullchain.pem"
            else:
                cert_path = f"/etc/letsencrypt/live/{domain}/fullchain.pem"

            cmd = f"ssh -o StrictHostKeyChecking=no -i {ssh_key_path} mcp@{ip} 'sudo ls {cert_path} 2>/dev/null'"
            result = subprocess.run(cmd, shell=True, capture_output=True)

            if result.returncode == 0:
                print("✓ SSL certificate installed")
                print(f"✓ HTTPS endpoint: https://{domain}/mcp")
            else:
                print("⚠ SSL certificate not found - using HTTP only")
        else:
            print("⚠ Nginx not running - using HTTP only")

    return True


def get_server_ip(config):
    """Get server IP from domain or use provided IP."""
    # Check if IP was provided via command line
    if config.get("SERVER_IP"):
        return config["SERVER_IP"]

    # Try to resolve from domain
    domain = config.get("DOMAIN_NAME", "")
    if domain:
        try:
            ip = socket.gethostbyname(domain)
            print(f"Resolved {domain} to {ip}")
            return ip
        except socket.gaierror:
            print(f"ERROR: Could not resolve domain {domain}")
            sys.exit(1)

    print("ERROR: No server IP or domain provided")
    print("Use --ip flag or set DOMAIN_NAME in .env")
    sys.exit(1)


def check_server_health(ip, ssh_key_path, config=None):
    """Check if server is alive and services are running."""
    print("Checking server health...")

    # Get service name from config (required)
    if not config or "SERVICE_NAME" not in config:
        print("ERROR: SERVICE_NAME not in config")
        return False
    service_name = config["SERVICE_NAME"]

    # Test SSH connection
    cmd = f"ssh -o ConnectTimeout=5 -o StrictHostKeyChecking=no -i {ssh_key_path} mcp@{ip} 'echo SSH_OK'"
    result = subprocess.run(cmd, shell=True, capture_output=True, text=True)

    if result.returncode != 0 or "SSH_OK" not in result.stdout:
        print(f"✗ Cannot connect to server at {ip}")
        return False
    print(f"✓ SSH connection successful")

    # Check MCP service
    cmd = f"ssh -o StrictHostKeyChecking=no -i {ssh_key_path} mcp@{ip} 'sudo systemctl is-active {service_name}'"
    result = subprocess.run(cmd, shell=True, capture_output=True, text=True)

    if "active" in result.stdout:
        print("✓ MCP service is running")
    else:
        print("✗ MCP service is not running")
        return False

    # Check nginx (if HTTPS configured)
    cmd = f"ssh -o StrictHostKeyChecking=no -i {ssh_key_path} mcp@{ip} 'sudo systemctl is-active nginx 2>/dev/null || echo not_installed'"
    result = subprocess.run(cmd, shell=True, capture_output=True, text=True)

    if "active" in result.stdout:
        print("✓ Nginx is running")
    elif "not_installed" not in result.stdout:
        print("⚠ Nginx is installed but not running")

    return True


def reset_database(ip, ssh_key_path, config=None):
    """Reset the MCP database and storage with backup."""
    print("\nRESETTING DATABASE AND STORAGE...")

    # Get service name from config (required)
    if not config or "SERVICE_NAME" not in config:
        print("ERROR: SERVICE_NAME not in config")
        return False
    service_name = config["SERVICE_NAME"]

    # Stop the service first
    cmd = f"ssh -o StrictHostKeyChecking=no -i {ssh_key_path} mcp@{ip} 'sudo systemctl stop {service_name}'"
    subprocess.run(cmd, shell=True, capture_output=True)

    # Get the actual database and storage paths from the environment
    cmd = f"ssh -o StrictHostKeyChecking=no -i {ssh_key_path} mcp@{ip} 'grep -E \"DATABASE_PATH|MCP_STORAGE_BASE\" ~/.env'"
    result = subprocess.run(cmd, shell=True, capture_output=True, text=True)

    if result.returncode != 0 or not result.stdout.strip():
        print("ERROR: Could not read DATABASE_PATH or MCP_STORAGE_BASE from server's .env")
        return False

    db_path = None
    storage_base = None

    for line in result.stdout.strip().split('\n'):
        if 'DATABASE_PATH=' in line:
            db_path = line.split('=', 1)[1].strip()
        elif 'MCP_STORAGE_BASE=' in line:
            storage_base = line.split('=', 1)[1].strip()

    if not db_path:
        print("ERROR: DATABASE_PATH not found in server's .env")
        return False
    if not storage_base:
        print("ERROR: MCP_STORAGE_BASE not found in server's .env")
        return False

    print(f"  Database path: {db_path}")
    print(f"  Storage base: {storage_base}")

    # Backup existing database (just in case)
    timestamp = time.strftime("%Y%m%d_%H%M%S")
    backup_name = f"{db_path}.backup.{timestamp}"
    cmd = f"ssh -o StrictHostKeyChecking=no -i {ssh_key_path} mcp@{ip} 'if [ -f {db_path} ]; then sudo cp {db_path} {backup_name}; echo \"Database backed up to {backup_name}\"; fi'"
    result = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    if result.stdout:
        print(f"  {result.stdout.strip()}")

    # Remove the database (needs sudo since it's in /opt)
    cmd = f"ssh -o StrictHostKeyChecking=no -i {ssh_key_path} mcp@{ip} 'sudo rm -f {db_path}'"
    result = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    if result.returncode == 0:
        print("  Database removed")
    else:
        print(f"  Failed to remove database: {result.stderr}")

    # Clear storage directories (papers and processed)
    print("  Clearing storage directories...")
    cmd = f"ssh -o StrictHostKeyChecking=no -i {ssh_key_path} mcp@{ip} 'sudo rm -rf {storage_base}/papers/* {storage_base}/processed/* 2>/dev/null; echo \"Storage cleared\"'"
    result = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    if result.stdout:
        print(f"  {result.stdout.strip()}")

    # Recreate directory structure
    cmd = f"ssh -o StrictHostKeyChecking=no -i {ssh_key_path} mcp@{ip} 'sudo mkdir -p {storage_base}/papers/{{arxiv,mirrors,openalex,unpaywall}} {storage_base}/processed && sudo chown -R mcp:mcp {storage_base} && echo \"Directory structure recreated\"'"
    result = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    if result.stdout:
        print(f"  {result.stdout.strip()}")

    print("  Reset complete")
    return True


def update_and_restart(ip, ssh_key_path, config, reset_db=False):
    """Pull latest code and restart services."""
    print("\n=== Updating MCP Service ===")

    # Generate repository path from SERVICE_NAME
    repo_path = f"/home/mcp/{config['SERVICE_NAME']}"

    # Check current branch and status
    print("Checking git status...")
    cmd = f"ssh -o StrictHostKeyChecking=no -i {ssh_key_path} mcp@{ip} 'cd {repo_path} && git status --short'"
    result = subprocess.run(cmd, shell=True, capture_output=True, text=True)

    if result.stdout.strip():
        print("Local changes detected, stashing...")
        cmd = f"ssh -o StrictHostKeyChecking=no -i {ssh_key_path} mcp@{ip} 'cd {repo_path} && git stash'"
        subprocess.run(cmd, shell=True, capture_output=True)

    # Get current commit for rollback if needed
    cmd = f"ssh -o StrictHostKeyChecking=no -i {ssh_key_path} mcp@{ip} 'cd {repo_path} && git rev-parse HEAD'"
    result = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    previous_commit = result.stdout.strip()
    print(f"Current commit: {previous_commit[:8]}")

    # Pull latest from master
    print("Pulling latest from master branch...")
    branch = config.get("GITHUB_BRANCH", "master")
    cmd = f"ssh -o StrictHostKeyChecking=no -i {ssh_key_path} mcp@{ip} 'cd {repo_path} && git checkout {branch} && git pull origin {branch}'"
    result = subprocess.run(cmd, shell=True, capture_output=True, text=True)

    if result.returncode != 0:
        print(f"ERROR: Git pull failed: {result.stderr}")
        print("Attempting rollback...")
        cmd = f"ssh -o StrictHostKeyChecking=no -i {ssh_key_path} mcp@{ip} 'cd {repo_path} && git reset --hard {previous_commit}'"
        subprocess.run(cmd, shell=True)
        return False

    print(result.stdout)

    # Check if requirements changed
    print("Checking for dependency updates...")
    cmd = f"ssh -o StrictHostKeyChecking=no -i {ssh_key_path} mcp@{ip} 'cd {repo_path} && git diff {previous_commit}..HEAD requirements.txt 2>/dev/null'"
    result = subprocess.run(cmd, shell=True, capture_output=True, text=True)

    if result.stdout:
        print("Requirements changed, installing dependencies...")
        python_cmd = f"ssh -o StrictHostKeyChecking=no -i {ssh_key_path} mcp@{ip} 'grep PYTHON_VERSION ~/.env | cut -d= -f2'"
        python_result = subprocess.run(python_cmd, shell=True, capture_output=True, text=True)
        python_version = python_result.stdout.strip() or "3.12"

        cmd = f"ssh -o StrictHostKeyChecking=no -i {ssh_key_path} mcp@{ip} 'cd {repo_path} && /usr/bin/python{python_version} -m pip install -r requirements.txt'"
        result = subprocess.run(cmd, shell=True, capture_output=True, text=True)
        if result.returncode != 0:
            print(f"WARNING: Failed to install requirements: {result.stderr}")

    # Reset database if requested
    if reset_db:
        if not reset_database(ip, ssh_key_path, config):
            print("WARNING: Database reset failed, continuing with update anyway...")

    # Restart MCP service
    service_name = config["SERVICE_NAME"]
    print(f"Restarting {service_name} service...")
    cmd = f"ssh -o StrictHostKeyChecking=no -i {ssh_key_path} mcp@{ip} 'sudo systemctl restart {service_name}'"
    result = subprocess.run(cmd, shell=True, capture_output=True, text=True)

    if result.returncode != 0:
        print(f"ERROR: Failed to restart service: {result.stderr}")
        return False

    # Wait for service to come up
    print("Waiting for service to start...")
    time.sleep(5)

    # Verify service is running
    cmd = f"ssh -o StrictHostKeyChecking=no -i {ssh_key_path} mcp@{ip} 'sudo systemctl is-active {service_name}'"
    result = subprocess.run(cmd, shell=True, capture_output=True, text=True)

    if "active" not in result.stdout:
        print("ERROR: Service failed to start")
        print("Checking logs...")
        cmd = f"ssh -o StrictHostKeyChecking=no -i {ssh_key_path} mcp@{ip} 'sudo journalctl -u {service_name} -n 20'"
        result = subprocess.run(cmd, shell=True, capture_output=True, text=True)
        print(result.stdout)
        return False

    print("✓ Service restarted successfully")

    # Get new commit
    cmd = f"ssh -o StrictHostKeyChecking=no -i {ssh_key_path} mcp@{ip} 'cd {repo_path} && git rev-parse HEAD'"
    result = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    new_commit = result.stdout.strip()

    if new_commit != previous_commit:
        print(f"Updated from {previous_commit[:8]} to {new_commit[:8]}")
    else:
        print("Already up to date")

    return True


def update_instance(config, reset_db=False):
    """Update an existing MCP instance."""
    print("\n=== MCP Service Updater ===\n")

    # Get server IP
    ip = get_server_ip(config)
    ssh_key_path = config["SSH_KEY_PATH"]

    # Check server health
    if not check_server_health(ip, ssh_key_path, config):
        print("\nERROR: Server health check failed")
        print(f"Debug with: ssh -i {ssh_key_path} mcp@{ip}")
        sys.exit(1)

    # Update and restart
    if update_and_restart(ip, ssh_key_path, config, reset_db=reset_db):
        print("\n" + "="*50)
        print("UPDATE SUCCESSFUL!")
        print("="*50)
        print(f"Server IP: {ip}")

        domain = config.get("DOMAIN_NAME", "")
        if domain:
            print(f"Access URL: https://{domain}/mcp")
        else:
            print(f"Access URL: http://{ip}:8000/mcp")

        print("="*50)

        # Backup Let's Encrypt certificate after successful update
        cert_mgr = CertificateManager(config, ssh_key_path, ip)
        cert_mgr.backup_letsencrypt_cert()
    else:
        print("\nUPDATE FAILED")
        print(f"Debug with: ssh -i {ssh_key_path} mcp@{ip}")
        sys.exit(1)


def deploy_new(config):
    """Deploy a new instance (current main logic)."""
    # Step 1: Create instance
    instance = create_instance(config)
    instance_id = instance["id"]

    # Step 2: Poll for instance ready
    ip = poll_instance_status(instance_id, config["VULTR_API_KEY"], config)

    # Step 3: Wait 30s
    print("\n=== STEP 3: Waiting 30s for system to stabilize ===")
    time.sleep(30)

    # Step 4: Wait for SSH
    wait_for_ssh(ip, config["SSH_KEY_PATH"])

    # Step 5: Tail Phase 1 logs
    if not tail_logs(ip, config["SSH_KEY_PATH"], "PHASE1_COMPLETE"):
        print("ERROR: Phase 1 did not complete")
        sys.exit(1)

    # Step 6: Transfer assets
    transfer_assets(ip, config["SSH_KEY_PATH"], config)

    # Step 7: Trigger Phase 2
    trigger_phase2(ip, config["SSH_KEY_PATH"])

    # Step 8: Tail Phase 2 logs
    if not tail_logs(ip, config["SSH_KEY_PATH"], "PHASE2_COMPLETE"):
        print("ERROR: Phase 2 did not complete")
        sys.exit(1)

    # Step 9: Verify
    if verify_success(ip, config["SSH_KEY_PATH"], config):
        print("\n" + "="*50)
        print("DEPLOYMENT SUCCESSFUL!")
        print("="*50)
        print(f"Instance ID: {instance_id}")
        print(f"IP Address: {ip}")
        print(f"SSH: ssh -i {config['SSH_KEY_PATH']} mcp@{ip}")

        # Show access URL based on HTTPS configuration
        domain = config.get("DOMAIN_NAME", "")
        if domain:
            print(f"Access URL: https://{domain}/mcp")
        else:
            print(f"Access URL: http://{ip}:8000/mcp")
            print("WARNING: No HTTPS configured - tokens transmitted unencrypted!")

        # Show reserved IP if we have it
        if config.get("RESERVED_IP"):
            print(f"Reserved IP: {config['RESERVED_IP']} (attached to this instance)")
        else:
            print(f"Reserved IP ID: {config['VULTR_RESERVED_IP_ID']}")

        print("="*50)

        # Backup Let's Encrypt certificate
        cert_mgr = CertificateManager(config, config["SSH_KEY_PATH"], ip)
        cert_mgr.backup_letsencrypt_cert()

        # Save instance info
        instance["default_password"] = "[redacted]"

        if not Path(".backup/instances").exists():
            Path(".backup/instances").mkdir(parents=True, exist_ok=True)
        with open(f".backup/instances/instance_{instance['label']}.json", 'w') as f:
            json.dump(instance, f, indent=2)
    else:
        print("\nDEPLOYMENT VERIFICATION FAILED")
        print(f"Debug with: ssh -i {config['SSH_KEY_PATH']} mcp@{ip}")


def main():
    """Main entry point with command routing."""
    # Parse command-line arguments
    parser = argparse.ArgumentParser(description="MCP Vultr Deployment Tool")
    parser.add_argument("command", nargs="?", default="deploy",
                       choices=["deploy", "update", "upload-cert"],
                       help="Command to run (default: deploy)")
    parser.add_argument("--ip", help="Server IP for update/upload-cert commands")
    parser.add_argument("--domain", help="Domain name for update command")
    parser.add_argument("--reset-db", action="store_true",
                       help="Reset the database during update (WARNING: destroys all data)")
    parser.add_argument("--cert", help="Path to certificate file for upload-cert command")
    parser.add_argument("--key", help="Path to private key file for upload-cert command")

    args = parser.parse_args()

    # Handle update command
    if args.command == "update":
        # For update, we need less validation
        config = pre_flight_check("update")

        # Add command-line overrides
        if args.ip:
            config["SERVER_IP"] = args.ip
        if args.domain:
            config["DOMAIN_NAME"] = args.domain

        # Load GITHUB_BRANCH from environment (already loaded by dotenv)
        if os.getenv("GITHUB_BRANCH"):
            config["GITHUB_BRANCH"] = os.getenv("GITHUB_BRANCH")

        # Confirm database reset if requested
        if args.reset_db:
            print("\nWARNING: Database reset requested!")
            print("This will DELETE all existing papers, processing history, and cached data.")
            response = input("Are you sure you want to continue? (yes/no): ")
            if response.lower() != "yes":
                print("Aborted.")
                sys.exit(1)

        update_instance(config, reset_db=args.reset_db)
    elif args.command == "upload-cert":
        # Upload custom certificate to existing server
        if not args.ip:
            print("ERROR: --ip is required for upload-cert command")
            sys.exit(1)

        # Load minimal config needed for certificate upload
        config = {"SSH_KEY_PATH": os.getenv("SSH_KEY_PATH")}
        if not config["SSH_KEY_PATH"]:
            print("ERROR: SSH_KEY_PATH not configured in .env")
            sys.exit(1)

        # Set up certificate paths
        if args.cert and args.key:
            # Use provided paths
            cert_mgr = CertificateManager(config, config["SSH_KEY_PATH"], args.ip)
            success = cert_mgr.upload_custom_certificate(args.cert, args.key)
        else:
            # Use CA_CERT_DIR_PATH from .env
            config["CA_CERT_DIR_PATH"] = os.getenv("CA_CERT_DIR_PATH")
            config["DOMAIN_NAME"] = os.getenv("DOMAIN_NAME")

            if not config["CA_CERT_DIR_PATH"]:
                print("ERROR: Either --cert/--key or CA_CERT_DIR_PATH must be configured")
                sys.exit(1)

            cert_mgr = CertificateManager(config, config["SSH_KEY_PATH"], args.ip)
            success = cert_mgr.upload_custom_certificate()

        if success:
            print("\n✓ Certificate uploaded successfully")
            print("Restart nginx on the server to use the new certificate:")
            print(f"  ssh -i {config['SSH_KEY_PATH']} mcp@{args.ip} 'sudo systemctl restart nginx'")
        else:
            print("\n✗ Certificate upload failed")
            sys.exit(1)
    else:
        # Deploy new instance
        config = pre_flight_check("deploy")
        deploy_new(config)


if __name__ == "__main__":
    main()