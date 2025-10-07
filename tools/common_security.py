"""Common security settings and utilities for all MCP tools."""

from pathlib import Path
import sys
sys.path.append(str(Path(__file__).parent.parent))
from core.config import DOWNLOAD_DIR

# Security: Whitelist of allowed file extensions for download/processing
ALLOWED_EXTENSIONS = {".pdf", ".md", ".txt"}

# Security: Blacklist of executable extensions to explicitly refuse
BLOCKED_EXTENSIONS = {
    # Windows executables
    ".exe", ".bat", ".cmd", ".msi", ".com", ".scr", ".vbs", ".vbe",
    ".ws", ".wsf", ".wsc", ".wsh", ".ps1", ".psc1", ".psc2",

    # Unix/Linux executables
    ".sh", ".bash", ".zsh", ".fish", ".ksh", ".csh", ".tcsh",
    ".deb", ".rpm", ".snap", ".AppImage", ".run", ".bin",

    # macOS executables
    ".app", ".dmg", ".pkg", ".command", ".tool",

    # Cross-platform executables
    ".jar", ".jnlp", ".war", ".ear",  # Java
    ".py", ".pyc", ".pyo", ".pyw", ".pyz",  # Python
    ".rb", ".rbw",  # Ruby
    ".pl", ".pm", ".t", ".pod",  # Perl
    ".php", ".phar",  # PHP
    ".js", ".mjs", ".cjs",  # JavaScript
    ".ts", ".tsx", ".jsx",  # TypeScript/React
    ".asp", ".aspx", ".jsp", ".do",  # Web scripts
    ".cgi", ".fcgi", ".wsgi",  # CGI scripts

    # Compiled binaries
    ".o", ".so", ".dll", ".dylib", ".a", ".lib",
    ".elf", ".out", ".ko",  # Kernel modules

    # Archives that could contain executables
    ".iso", ".img", ".vhd", ".vhdx", ".ova", ".ovf",

    # Other potentially dangerous
    ".reg", ".inf", ".sct", ".msc",  # Windows registry/config
    ".action", ".workflow", ".automator",  # macOS automation
    ".desktop", ".service",  # Linux desktop/systemd
}


def is_safe_extension(filepath: Path) -> bool:
    """
    Check if a file extension is safe (in whitelist and not in blacklist).

    Args:
        filepath: Path object to check

    Returns:
        True if the extension is safe, False otherwise
    """
    ext = filepath.suffix.lower()

    # Must be in allowed list
    if ext not in ALLOWED_EXTENSIONS:
        return False

    # Double-check not in blocked list (defense in depth)
    if ext in BLOCKED_EXTENSIONS:
        return False

    return True


def validate_download_path(url: str, allowed_domains: list = None) -> bool:
    """
    Validate that a download URL is from an allowed domain.

    Args:
        url: URL to validate
        allowed_domains: List of allowed domain patterns

    Returns:
        True if URL is from an allowed domain
    """
    if allowed_domains is None:
        allowed_domains = ["arxiv.org"]  # Default to only arXiv

    url_lower = url.lower()

    for domain in allowed_domains:
        if domain.lower() in url_lower:
            return True

    return False


def get_safe_download_path(filename: str, subdirectory: str = None) -> Path:
    """
    Get a safe download path for a file, ensuring it's in the secure directory.

    Args:
        filename: Name of the file to download
        subdirectory: Optional subdirectory within the download folder

    Returns:
        Safe Path object for the file
    """
    # Sanitize filename - remove path traversal attempts
    safe_filename = Path(filename).name  # Gets just the filename, no path
    safe_filename = safe_filename.replace("..", "")  # Remove any remaining ..

    if subdirectory:
        safe_dir = DOWNLOAD_DIR / subdirectory
    else:
        safe_dir = DOWNLOAD_DIR

    safe_dir.mkdir(parents=True, exist_ok=True)

    return safe_dir / safe_filename