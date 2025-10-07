#!/usr/bin/env python3
"""
Certificate Management for MCP Server Deployment

Handles both Let's Encrypt and custom SSL certificates for MCP server deployment.
Provides unified interface for certificate backup, restore, and upload operations.
"""

import os
import sys
import time
import subprocess
from pathlib import Path
from datetime import datetime


class CertificateManager:
    """Manages SSL certificates for MCP server deployment."""

    def __init__(self, config, ssh_key_path, server_ip):
        """
        Initialize certificate manager.

        Args:
            config: Configuration dictionary from .env
            ssh_key_path: Path to SSH private key
            server_ip: Server IP address
        """
        self.config = config
        self.ssh_key_path = ssh_key_path
        self.server_ip = server_ip

        # Certificate paths
        self.domain = config.get("DOMAIN_NAME", "")
        self.cert_backup_path = config.get("CERT_LOCAL_BACKUP_PATH", "")
        self.custom_cert_dir = config.get("CA_CERT_DIR_PATH", "")

    def get_certificate_type(self):
        """
        Determine which type of certificate to use.

        Returns:
            str: 'custom', 'letsencrypt', or None
        """
        if self.custom_cert_dir and self._has_valid_custom_cert():
            return 'custom'
        elif self.domain and self.config.get("LETSENCRYPT_EMAIL"):
            return 'letsencrypt'
        return None

    def _has_valid_custom_cert(self):
        """Check if valid custom certificate files exist."""
        if not self.custom_cert_dir:
            return False

        cert_dir = Path(self.custom_cert_dir)
        if not cert_dir.exists():
            return False

        # Look for certificate and key files
        cert_files = list(cert_dir.glob("*.crt")) + list(cert_dir.glob("*.pem"))
        key_files = list(cert_dir.glob("*.key"))

        return len(cert_files) > 0 and len(key_files) > 0

    def validate_custom_certificate_files(self):
        """
        Validate custom certificate files exist and are readable.
        Requires ALL THREE files: certificate, CA bundle, and private key.

        Returns:
            tuple: (cert_file_path, ca_bundle_path, key_file_path) or (None, None, None) if invalid
        """
        if not self.custom_cert_dir:
            return None, None, None

        cert_dir = Path(self.custom_cert_dir)
        if not cert_dir.exists():
            print(f"ERROR: Custom cert directory not found: {cert_dir}")
            return None, None, None

        # Find certificate file (exclude fullchain.pem to avoid confusion)
        cert_files = (list(cert_dir.glob("*.crt")) +
                     [f for f in cert_dir.glob("*.pem") if "fullchain" not in f.name and "chain" not in f.name and "bundle" not in f.name])

        # Find CA bundle file
        ca_bundle_files = (list(cert_dir.glob("*.ca-bundle")) +
                          list(cert_dir.glob("*chain.pem")) +
                          list(cert_dir.glob("*bundle.pem")))

        # Find key file
        key_files = (list(cert_dir.glob("*.key")) +
                    list(cert_dir.glob("privkey.pem")))

        if not cert_files:
            print(f"ERROR: No certificate files found in {cert_dir}")
            print("  Expected: *.crt or *.pem (excluding chain/bundle files)")
            return None, None, None

        if not ca_bundle_files:
            print(f"ERROR: No CA bundle files found in {cert_dir}")
            print("  Expected: *.ca-bundle, *chain.pem, or *bundle.pem")
            return None, None, None

        if not key_files:
            print(f"ERROR: No private key files found in {cert_dir}")
            print("  Expected: *.key or privkey.pem")
            return None, None, None

        cert_file = cert_files[0]
        ca_bundle_file = ca_bundle_files[0]
        key_file = key_files[0]

        # Verify files are readable
        try:
            cert_file.read_text()
            ca_bundle_file.read_text()
            key_file.read_text()
        except Exception as e:
            print(f"ERROR: Cannot read certificate files: {e}")
            return None, None, None

        print(f"✓ Found valid custom certificate: {cert_file}")
        print(f"✓ Found valid CA bundle: {ca_bundle_file}")
        print(f"✓ Found valid private key: {key_file}")

        return cert_file, ca_bundle_file, key_file

    def upload_custom_certificate(self, cert_path=None, ca_bundle_path=None, key_path=None):
        """
        Upload custom certificate to server.

        Args:
            cert_path: Optional path to certificate file (uses CA_CERT_DIR_PATH if None)
            ca_bundle_path: Optional path to CA bundle file (uses CA_CERT_DIR_PATH if None)
            key_path: Optional path to key file (uses CA_CERT_DIR_PATH if None)

        Returns:
            bool: True if successful, False otherwise
        """
        print("\n=== Uploading Custom Certificate ===")

        if not self.domain:
            print("ERROR: DOMAIN_NAME not configured")
            return False

        # Use provided paths or find files in CA_CERT_DIR_PATH
        if cert_path and ca_bundle_path and key_path:
            cert_file = Path(cert_path)
            ca_bundle_file = Path(ca_bundle_path)
            key_file = Path(key_path)
        else:
            cert_file, ca_bundle_file, key_file = self.validate_custom_certificate_files()
            if not cert_file or not ca_bundle_file or not key_file:
                return False

        # Create remote directory
        remote_cert_dir = f"/etc/ssl/custom/{self.domain}"
        cmd = f"ssh -o StrictHostKeyChecking=no -i {self.ssh_key_path} mcp@{self.server_ip} 'sudo mkdir -p {remote_cert_dir}'"
        result = subprocess.run(cmd, shell=True, capture_output=True)

        if result.returncode != 0:
            print(f"ERROR: Failed to create remote directory: {result.stderr.decode()}")
            return False

        # Upload certificate file
        print(f"Uploading certificate: {cert_file.name}")
        cmd = f"scp -o StrictHostKeyChecking=no -i {self.ssh_key_path} {cert_file} mcp@{self.server_ip}:/tmp/custom_cert.pem"
        result = subprocess.run(cmd, shell=True, capture_output=True)

        if result.returncode != 0:
            print(f"ERROR: Failed to upload certificate: {result.stderr.decode()}")
            return False

        # Upload CA bundle file
        print(f"Uploading CA bundle: {ca_bundle_file.name}")
        cmd = f"scp -o StrictHostKeyChecking=no -i {self.ssh_key_path} {ca_bundle_file} mcp@{self.server_ip}:/tmp/custom_ca_bundle.pem"
        result = subprocess.run(cmd, shell=True, capture_output=True)

        if result.returncode != 0:
            print(f"ERROR: Failed to upload CA bundle: {result.stderr.decode()}")
            return False

        # Upload key file
        print(f"Uploading private key: {key_file.name}")
        cmd = f"scp -o StrictHostKeyChecking=no -i {self.ssh_key_path} {key_file} mcp@{self.server_ip}:/tmp/custom_key.pem"
        result = subprocess.run(cmd, shell=True, capture_output=True)

        if result.returncode != 0:
            print(f"ERROR: Failed to upload private key: {result.stderr.decode()}")
            return False

        # Move files to final location with proper permissions
        print("Installing certificate files...")
        cmd = f"""ssh -o StrictHostKeyChecking=no -i {self.ssh_key_path} mcp@{self.server_ip} '
            sudo mv /tmp/custom_cert.pem {remote_cert_dir}/cert.pem &&
            sudo mv /tmp/custom_ca_bundle.pem {remote_cert_dir}/ca-bundle.pem &&
            sudo mv /tmp/custom_key.pem {remote_cert_dir}/privkey.pem &&
            sudo chmod 644 {remote_cert_dir}/cert.pem &&
            sudo chmod 644 {remote_cert_dir}/ca-bundle.pem &&
            sudo chmod 600 {remote_cert_dir}/privkey.pem &&
            sudo chown root:root {remote_cert_dir}/*
        '"""
        result = subprocess.run(cmd, shell=True, capture_output=True)

        if result.returncode != 0:
            print(f"ERROR: Failed to install certificate files: {result.stderr.decode()}")
            return False

        # Custom cert uploaded - phase2_setup.sh will detect via file existence

        print("✓ Custom certificate uploaded successfully")
        print("  Certificate files installed:")
        print(f"    {remote_cert_dir}/cert.pem")
        print(f"    {remote_cert_dir}/ca-bundle.pem")
        print(f"    {remote_cert_dir}/privkey.pem")
        return True

    def backup_letsencrypt_cert(self):
        """Download Let's Encrypt certificate from server for reuse."""
        print("\n=== Backing up Let's Encrypt certificate ===")

        if not self.domain:
            print("ERROR: DOMAIN_NAME not configured")
            return False

        if not self.cert_backup_path:
            print("ERROR: CERT_LOCAL_BACKUP_PATH not configured")
            return False

        # Skip backup for staging certificates
        mode = self.config.get("LETSENCRYPT_MODE", "prod")
        if mode == "staging":
            print("Skipping backup - staging certificates are not worth preserving")
            return False

        # Check if cert exists on server
        cmd = f"ssh -o StrictHostKeyChecking=no -i {self.ssh_key_path} mcp@{self.server_ip} 'sudo test -d /etc/letsencrypt/live/{self.domain} && echo EXISTS'"
        result = subprocess.run(cmd, shell=True, capture_output=True, text=True)

        if "EXISTS" not in result.stdout:
            print("No Let's Encrypt certificate found to backup")
            return False

        # Get backup path
        backup_dir = Path(self.cert_backup_path) / self.domain
        backup_dir.mkdir(parents=True, exist_ok=True)

        # Create tar on server (needs sudo for /etc/letsencrypt)
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        cmd = f"ssh -o StrictHostKeyChecking=no -i {self.ssh_key_path} mcp@{self.server_ip} 'sudo tar czf /tmp/le_backup.tar.gz -C /etc/letsencrypt/live {self.domain}'"
        result = subprocess.run(cmd, shell=True, capture_output=True)

        if result.returncode != 0:
            print(f"Failed to create backup: {result.stderr.decode()}")
            return False

        # Change ownership so mcp user can read it
        cmd = f"ssh -o StrictHostKeyChecking=no -i {self.ssh_key_path} mcp@{self.server_ip} 'sudo chown mcp:mcp /tmp/le_backup.tar.gz'"
        subprocess.run(cmd, shell=True)

        # Download backup
        backup_file = backup_dir / f"letsencrypt_{timestamp}.tar.gz"
        cmd = f"scp -o StrictHostKeyChecking=no -i {self.ssh_key_path} mcp@{self.server_ip}:/tmp/le_backup.tar.gz {backup_file}"
        result = subprocess.run(cmd, shell=True, capture_output=True)

        if result.returncode == 0:
            print(f"✓ Certificate backed up to {backup_file}")
            # Clean up remote
            cmd = f"ssh -o StrictHostKeyChecking=no -i {self.ssh_key_path} mcp@{self.server_ip} 'rm /tmp/le_backup.tar.gz'"
            subprocess.run(cmd, shell=True)
            return True

        return False

    def find_latest_letsencrypt_backup(self):
        """Find the most recent Let's Encrypt backup for domain."""
        if not self.cert_backup_path or not self.domain:
            return None

        backup_dir = Path(self.cert_backup_path) / self.domain

        if not backup_dir.exists():
            print(f"No backup directory found at {backup_dir}")
            return None

        # Find all backup files
        backups = list(backup_dir.glob("letsencrypt_*.tar.gz"))

        if not backups:
            print(f"No backups found in {backup_dir}")
            return None

        # Return most recent (sorted by filename which includes timestamp)
        latest = sorted(backups)[-1]
        print(f"Found Let's Encrypt backup: {latest}")
        return latest

    def restore_letsencrypt(self):
        """Restore Let's Encrypt certificate from backup."""
        print("\n=== Restoring Let's Encrypt Certificate ===")

        if not self.domain:
            print("ERROR: DOMAIN_NAME not configured")
            return False

        # Only restore production certificates - staging should always get fresh certs
        mode = self.config["LETSENCRYPT_MODE"]
        if mode == "staging":
            print("Skipping certificate restore - staging mode will request fresh certificates")
            return False

        backup_file = self.find_latest_letsencrypt_backup()
        if not backup_file:
            print("No Let's Encrypt backup found")
            return False

        # Upload backup
        cmd = f"scp -o StrictHostKeyChecking=no -i {self.ssh_key_path} {backup_file} mcp@{self.server_ip}:/tmp/le_restore.tar.gz"
        result = subprocess.run(cmd, shell=True, capture_output=True)

        if result.returncode == 0:
            # Extract on server (needs sudo for /etc/letsencrypt)
            cmd = f"ssh -o StrictHostKeyChecking=no -i {self.ssh_key_path} mcp@{self.server_ip} 'sudo mkdir -p /etc/letsencrypt/live && sudo tar xzf /tmp/le_restore.tar.gz -C /etc/letsencrypt/live && rm /tmp/le_restore.tar.gz'"
            result = subprocess.run(cmd, shell=True, capture_output=True)

            if result.returncode == 0:
                print("✓ Certificate restored from backup")
                # Tell phase2 to skip certbot
                cmd = f"ssh -o StrictHostKeyChecking=no -i {self.ssh_key_path} mcp@{self.server_ip} 'echo \"SKIP_CERTBOT=true\" >> ~/.env'"
                subprocess.run(cmd, shell=True)
                return True
            else:
                print(f"Failed to restore: {result.stderr.decode()}")
        else:
            print(f"Failed to upload backup: {result.stderr.decode()}")

        return False

    def handle_certificate_deployment(self):
        """
        Handle certificate deployment based on configuration.

        Returns:
            bool: True if certificates were handled successfully
        """
        cert_type = self.get_certificate_type()

        if cert_type == 'custom':
            print("Using custom certificate")
            return self.upload_custom_certificate()
        elif cert_type == 'letsencrypt':
            print("Using Let's Encrypt certificate")
            return self.restore_letsencrypt()
        else:
            print("No certificate configuration found")
            return False

    def transfer_domain_config(self):
        """Transfer domain and Let's Encrypt configuration to server."""
        if not self.domain:
            return True  # No domain configured, skip

        email = self.config.get("LETSENCRYPT_EMAIL", "")
        mode = self.config.get("LETSENCRYPT_MODE", "prod")

        if email:
            cmd = f"ssh -o StrictHostKeyChecking=no -i {self.ssh_key_path} mcp@{self.server_ip} 'echo -e \"DOMAIN_NAME={self.domain}\\nLETSENCRYPT_EMAIL={email}\\nLETSENCRYPT_MODE={mode}\" >> ~/.env'"
            result = subprocess.run(cmd, shell=True, capture_output=True)
            if result.returncode != 0:
                print(f"Failed to transfer domain config: {result.stderr.decode()}")
                return False
            print("Domain configuration transferred")

        return True