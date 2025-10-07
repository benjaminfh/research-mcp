"""Local file system tools for MCP (read-only operations)."""

import os
import glob
import mimetypes
from pathlib import Path
from typing import Dict, Any, List, Optional
import json

# Import common security settings
import sys
sys.path.append(str(Path(__file__).parent.parent))
from common_security import (
    ALLOWED_EXTENSIONS,
    BLOCKED_EXTENSIONS,
    is_safe_extension
)


def file_search(
    pattern: str,
    directory: Optional[str] = None,
    recursive: bool = True
) -> List[Dict[str, Any]]:
    """
    Search for files matching a glob pattern.

    Args:
        pattern: Glob pattern to match (e.g., "*.pdf", "paper_*.txt")
        directory: Directory to search in (defaults to current working directory)
        recursive: If True, search recursively in subdirectories

    Returns:
        List of dictionaries with file information
    """
    if directory is None:
        directory = os.getcwd()

    search_path = Path(directory)
    if not search_path.exists():
        raise ValueError(f"Directory {directory} does not exist")

    # Build the glob pattern
    if recursive:
        full_pattern = str(search_path / "**" / pattern)
    else:
        full_pattern = str(search_path / pattern)

    # Find matching files
    matches = glob.glob(full_pattern, recursive=recursive)

    # Get file info for each match
    results = []
    for filepath in matches:
        path = Path(filepath)
        if path.is_file():  # Only include files, not directories
            stat = path.stat()
            results.append({
                "path": str(path.absolute()),
                "name": path.name,
                "size": stat.st_size,
                "size_mb": round(stat.st_size / (1024 * 1024), 2),
                "modified": stat.st_mtime,
                "extension": path.suffix,
                "parent": str(path.parent)
            })

    # Sort by modified time (most recent first)
    results.sort(key=lambda x: x["modified"], reverse=True)

    return results


def file_read(
    filepath: str,
    encoding: str = "utf-8",
    lines: Optional[int] = None,
    start_line: int = 0
) -> Dict[str, Any]:
    """
    Read contents of a file.

    Args:
        filepath: Path to the file to read
        encoding: Text encoding (default: utf-8)
        lines: Number of lines to read (None for all)
        start_line: Line number to start reading from

    Returns:
        Dictionary with file content and metadata
    """
    path = Path(filepath)

    if not path.exists():
        raise FileNotFoundError(f"File {filepath} not found")

    if not path.is_file():
        raise ValueError(f"{filepath} is not a file")

    # Get file info
    stat = path.stat()
    mime_type, _ = mimetypes.guess_type(str(path))

    result = {
        "path": str(path.absolute()),
        "name": path.name,
        "size": stat.st_size,
        "size_mb": round(stat.st_size / (1024 * 1024), 2),
        "mime_type": mime_type,
        "extension": path.suffix
    }

    # Check if it's a text file
    text_extensions = {".txt", ".md", ".json", ".py", ".js", ".html", ".css", ".xml", ".csv", ".log", ".yaml", ".yml", ".ini", ".cfg", ".conf", ".sh", ".bash", ".tex"}

    if path.suffix.lower() in text_extensions or (mime_type and mime_type.startswith("text/")):
        try:
            with open(path, 'r', encoding=encoding) as f:
                if lines is None:
                    # Read all content
                    content = f.read()
                else:
                    # Read specific lines
                    all_lines = f.readlines()
                    end_line = start_line + lines if lines else len(all_lines)
                    content = "".join(all_lines[start_line:end_line])

            result["content"] = content
            result["readable"] = True
            result["line_count"] = content.count('\n') + 1
        except UnicodeDecodeError:
            result["readable"] = False
            result["error"] = f"Unable to decode file with {encoding} encoding"
    else:
        result["readable"] = False
        result["note"] = "Binary file - content not included"

    return result


def file_info(filepath: str) -> Dict[str, Any]:
    """
    Get detailed information about a file without reading its contents.

    Args:
        filepath: Path to the file

    Returns:
        Dictionary with file metadata
    """
    path = Path(filepath)

    if not path.exists():
        raise FileNotFoundError(f"File {filepath} not found")

    stat = path.stat()
    mime_type, _ = mimetypes.guess_type(str(path))

    info = {
        "path": str(path.absolute()),
        "name": path.name,
        "size": stat.st_size,
        "size_mb": round(stat.st_size / (1024 * 1024), 2),
        "size_gb": round(stat.st_size / (1024 * 1024 * 1024), 2),
        "is_file": path.is_file(),
        "is_dir": path.is_dir(),
        "is_symlink": path.is_symlink(),
        "extension": path.suffix,
        "parent": str(path.parent),
        "mime_type": mime_type,
        "readable": path.suffix.lower() in {".txt", ".md", ".json", ".py", ".js", ".html", ".css", ".xml", ".csv", ".log", ".yaml", ".yml"},
        "modified": stat.st_mtime,
        "created": stat.st_ctime,
        "accessed": stat.st_atime
    }

    return info


def directory_list(
    directory: Optional[str] = None,
    pattern: Optional[str] = None,
    include_hidden: bool = False
) -> List[Dict[str, Any]]:
    """
    List contents of a directory.

    Args:
        directory: Directory to list (defaults to current working directory)
        pattern: Optional glob pattern to filter results
        include_hidden: Include hidden files (starting with .)

    Returns:
        List of dictionaries with file/directory information
    """
    if directory is None:
        directory = os.getcwd()

    dir_path = Path(directory)
    if not dir_path.exists():
        raise ValueError(f"Directory {directory} does not exist")

    if not dir_path.is_dir():
        raise ValueError(f"{directory} is not a directory")

    # Get directory contents
    if pattern:
        items = dir_path.glob(pattern)
    else:
        items = dir_path.iterdir()

    results = []
    for item in items:
        # Skip hidden files if requested
        if not include_hidden and item.name.startswith('.'):
            continue

        stat = item.stat()
        info = {
            "name": item.name,
            "path": str(item.absolute()),
            "type": "directory" if item.is_dir() else "file",
            "size": stat.st_size if item.is_file() else None,
            "modified": stat.st_mtime
        }

        if item.is_file():
            info["extension"] = item.suffix
            info["size_mb"] = round(stat.st_size / (1024 * 1024), 2)

        results.append(info)

    # Sort by type (directories first) then by name
    results.sort(key=lambda x: (x["type"] != "directory", x["name"].lower()))

    return results


def register(mcp):
    """Register local file tools with the MCP server."""

    @mcp.tool
    def local_file_search(
        pattern: str,
        directory: Optional[str] = None,
        recursive: bool = True
    ) -> List[Dict[str, Any]]:
        """
        Search for files in the local filesystem using glob patterns.

        Purpose:
            Discover files that match specific patterns, essential for finding processed
            documents, downloaded papers, or any files created by other tools. Safe,
            read-only file discovery.

        When to use:
            - Finding downloaded PDFs from arXiv
            - Locating processed documents from Docling
            - Discovering files by type or naming pattern
            - Exploring project structure

        Args:
            pattern (str): Glob pattern to match files. Examples:
                - "*.pdf" - All PDF files
                - "2310.*.pdf" - PDFs starting with arXiv ID
                - "**/processed/*.md" - All markdown in processed dirs
                - "table_*.html" - All extracted table files
            directory (str, optional): Directory to search in (default: current working directory)
            recursive (bool): Search in subdirectories (default: True)

        Examples:
            1. Find arXiv downloads: pattern="*.pdf", directory="~/Documents/.mcp-downloads/arxiv_papers"
            2. Find processed docs: pattern="*_processed.md", recursive=True
            3. Find tables: pattern="table_*.md", directory="~/Documents/.mcp-downloads/processed"

        Workflow:
            After downloads/processing → Search for files → Read or further process

        Notes:
            - Returns file paths and metadata (size, modified time)
            - Sorted by modification time (newest first)
            - Safe read-only operation
            - Use recursive=True to search subdirectories

        Returns:
            List of dicts with file paths, sizes, and timestamps
        """
        return file_search(pattern, directory, recursive)

    @mcp.tool
    def local_file_read(
        filepath: str,
        lines: Optional[int] = None,
        start_line: int = 0
    ) -> Dict[str, Any]:
        """
        Read the contents of a text file safely.

        Purpose:
            Access file contents for analysis or processing. Security-restricted to only
            allow reading safe file types (.txt, .md, .json, etc.). Perfect for reading
            processed documents, extracted tables, or configuration files.

        When to use:
            - Reading Docling-processed markdown files
            - Accessing extracted table content
            - Reading JSON exports or metadata
            - Viewing text-based results

        Args:
            filepath (str): Path to the file to read (absolute or relative)
            lines (int, optional): Number of lines to read (None = all lines)
            start_line (int): Line number to start reading from (0-indexed, default: 0)

        Examples:
            1. Read full processed doc: filepath="/path/to/processed.md"
            2. Read first 100 lines: filepath="/path/to/large.txt", lines=100
            3. Read from middle: filepath="/path/to/file.txt", start_line=50, lines=20

        Workflow:
            Find files with local_file_search → Read content → Analyze/summarize

        Notes:
            - Only reads allowed extensions (.txt, .md, .json, .csv, etc.)
            - Returns content as string plus metadata
            - Use lines parameter for large files
            - Binary files return metadata only (no content)

        Returns:
            Dict with file content (if text) and metadata
        """
        return file_read(filepath, lines=lines, start_line=start_line)

    @mcp.tool
    def local_file_info(filepath: str) -> Dict[str, Any]:
        """
        Get file metadata without reading contents.

        Purpose:
            Quickly check file properties before processing. Useful for verifying file
            existence, checking size before reading, or getting timestamps. Faster than
            reading for large files.

        When to use:
            - Verifying a file exists before processing
            - Checking file size before reading
            - Getting modification times
            - Determining file type

        Args:
            filepath (str): Path to the file (absolute or relative)

        Examples:
            1. Check PDF exists: filepath="~/Documents/.mcp-downloads/arxiv_papers/2301.08023.pdf"
            2. Verify processed file: filepath="/path/to/processed.md"

        Workflow:
            Often used before reading large files or to verify downloads completed

        Notes:
            - Returns size, timestamps, MIME type
            - No content returned (faster than reading)
            - Works on any file type

        Returns:
            Dict with file metadata (size, type, timestamps)
        """
        return file_info(filepath)

    @mcp.tool
    def local_directory_list(
        directory: Optional[str] = None,
        pattern: Optional[str] = None,
        include_hidden: bool = False
    ) -> List[Dict[str, Any]]:
        """
        List directory contents with metadata.

        Purpose:
            Explore directory structure to understand organization of downloaded and
            processed files. Essential for navigating the .mcp-downloads directory
            structure or understanding project layout.

        When to use:
            - Exploring download/processing directories
            - Understanding file organization
            - Finding all files in a specific location
            - Checking what's been downloaded/processed

        Args:
            directory (str, optional): Directory to list (default: current working directory)
            pattern (str, optional): Glob pattern to filter results (e.g., "*.pdf")
            include_hidden (bool): Include hidden files starting with '.' (default: False)

        Examples:
            1. List downloads: directory="~/Documents/.mcp-downloads/arxiv_papers"
            2. List processed: directory="~/Documents/.mcp-downloads/processed"
            3. Filter PDFs: directory="/path", pattern="*.pdf"

        Workflow:
            Navigate directories → Find files → Process or read

        Notes:
            - Returns both files and subdirectories
            - Sorted with directories first, then by name
            - Use pattern to filter results
            - Hidden files excluded by default

        Returns:
            List of dicts with names, paths, types, and sizes
        """
        return directory_list(directory, pattern, include_hidden)