#!/usr/bin/env python3
"""Test runner script for MCP tools with detailed reporting."""
import sys
import subprocess
import argparse
from pathlib import Path


def run_command(cmd, description):
    """Run a command and return success status."""
    print(f"\n{'='*60}")
    print(f"Running: {description}")
    print(f"Command: {' '.join(cmd)}")
    print(f"{'='*60}")

    try:
        result = subprocess.run(cmd, check=True, capture_output=False)
        print(f"✅ {description} completed successfully")
        return True
    except subprocess.CalledProcessError as e:
        print(f"❌ {description} failed with exit code {e.returncode}")
        return False
    except FileNotFoundError:
        print(f"❌ Command not found: {cmd[0]}")
        print("Please ensure pytest is installed: pip install pytest")
        return False


def main():
    parser = argparse.ArgumentParser(description="Run MCP tools test suite")
    parser.add_argument(
        "--test-type",
        choices=["all", "unit", "performance", "security", "specific"],
        default="all",
        help="Type of tests to run"
    )
    parser.add_argument(
        "--coverage",
        action="store_true",
        help="Run with coverage reporting"
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Verbose test output"
    )
    parser.add_argument(
        "--file",
        help="Specific test file to run (for --test-type specific)"
    )
    parser.add_argument(
        "--parallel",
        "-n",
        type=int,
        help="Number of parallel workers (requires pytest-xdist)"
    )

    args = parser.parse_args()

    # Base pytest command
    cmd = ["python", "-m", "pytest"]

    # Add verbosity
    if args.verbose:
        cmd.append("-v")

    # Add parallel execution
    if args.parallel:
        cmd.extend(["-n", str(args.parallel)])

    # Add coverage if requested
    if args.coverage:
        cmd.extend(["--cov=tools", "--cov-report=html", "--cov-report=term-missing"])

    # Test selection
    if args.test_type == "all":
        cmd.append("tests/")
    elif args.test_type == "unit":
        cmd.append("tests/unit/")
    elif args.test_type == "performance":
        cmd.extend(["-m", "performance", "tests/"])
    elif args.test_type == "security":
        cmd.extend(["-m", "security", "tests/"])
    elif args.test_type == "specific":
        if not args.file:
            print("❌ --file is required when --test-type is 'specific'")
            return False
        cmd.append(f"tests/unit/{args.file}")

    # Check if we're in the right directory
    if not Path("tools").exists():
        print("❌ Please run from the project root directory")
        return False

    # Run the tests
    success = run_command(cmd, f"MCP Tools Test Suite ({args.test_type})")

    if success:
        print(f"\n🎉 All tests passed!")
        if args.coverage:
            print("📊 Coverage report generated in htmlcov/index.html")
    else:
        print(f"\n💥 Some tests failed. See output above for details.")

    return success


if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)