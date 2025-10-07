"""
Shared Vultr API functions for MCP deployment tools.

Common functions for interacting with the Vultr API, including request handling,
retry logic, and configuration loading.
"""

import os
import ssl
import time
import requests
from pathlib import Path
from dotenv import load_dotenv
from urllib3.exceptions import SSLError as UrllibSSLError


def vultr_request(method, endpoint, api_key, json_data=None, max_retries=3, timeout=30):
    """
    Make a request to Vultr API with retry logic and error handling.

    Args:
        method: HTTP method (GET, POST, DELETE)
        endpoint: Vultr API endpoint (e.g. "/instances")
        api_key: Vultr API key
        json_data: Optional JSON data for POST requests
        max_retries: Number of retry attempts (default: 3)
        timeout: Request timeout in seconds (default: 30)

    Returns:
        requests.Response: The response object

    Raises:
        Exception: If all retry attempts fail
    """
    url = f"https://api.vultr.com/v2{endpoint}"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json"
    }

    for attempt in range(max_retries):
        try:
            if method == "GET":
                response = requests.get(url, headers=headers, timeout=timeout)
            elif method == "DELETE":
                response = requests.delete(url, headers=headers, timeout=timeout)
            elif method == "POST":
                response = requests.post(url, headers=headers, json=json_data, timeout=timeout)
            else:
                raise ValueError(f"Unsupported method: {method}")

            return response

        except (requests.exceptions.SSLError, UrllibSSLError, ssl.SSLError) as e:
            if attempt < max_retries - 1:
                wait_time = (2 ** attempt) * 1  # Exponential backoff: 1s, 2s, 4s
                print(f"  SSL error on attempt {attempt + 1}/{max_retries}: {str(e)[:100]}...")
                print(f"  Retrying in {wait_time} seconds...")
                time.sleep(wait_time)
                continue
            else:
                print(f"  SSL error after {max_retries} attempts: {str(e)}")
                raise

        except requests.exceptions.RequestException as e:
            if attempt < max_retries - 1:
                wait_time = (2 ** attempt) * 1
                print(f"  Request error on attempt {attempt + 1}/{max_retries}: {str(e)[:100]}...")
                print(f"  Retrying in {wait_time} seconds...")
                time.sleep(wait_time)
                continue
            else:
                print(f"  Request failed after {max_retries} attempts: {str(e)}")
                raise

    raise Exception("Unexpected end of retry loop")


def load_vultr_api_key():
    """
    Load Vultr API key from .env file.

    Returns:
        str: The API key

    Raises:
        SystemExit: If .env file or API key not found
    """
    if Path(".env").exists():
        load_dotenv(".env")
    else:
        print("ERROR: .env file not found")
        print("Run this script from the project root directory")
        exit(1)

    api_key = os.getenv("VULTR_API_KEY")
    if not api_key:
        print("ERROR: VULTR_API_KEY not found in .env")
        exit(1)

    return api_key