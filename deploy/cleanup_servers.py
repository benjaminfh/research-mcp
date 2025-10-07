#!/usr/bin/env python3
"""
Vultr Server Cleanup Script

Automatically terminates Vultr servers that have been running for more than N hours.
Designed to be run as a cron job to prevent accidentally leaving expensive servers running.

Usage:
    python cleanup_servers.py                           # Dry-run, show what would be deleted
    python cleanup_servers.py --hours 12 --interactive  # Delete servers older than 12h with confirmation
    python cleanup_servers.py --hours 24 --force       # Delete servers older than 24h (for cron)
    python cleanup_servers.py --only-tags temp,test    # Only cleanup servers with specific tags
    python cleanup_servers.py --server <name|id> --force  # Delete specific server by name or ID

Cron job examples:
    # Run daily at 2 AM, delete servers older than 24 hours
    0 2 * * * cd /path/to/research-mcp && python deploy/cleanup_servers.py --hours 24 --force

    # More aggressive - every 6 hours, delete servers older than 12 hours
    0 */6 * * * cd /path/to/research-mcp && python deploy/cleanup_servers.py --hours 12 --force

    # Conservative - weekly cleanup of servers older than 3 days, exclude production
    0 3 * * 0 cd /path/to/research-mcp && python deploy/cleanup_servers.py --hours 72 --exclude-tags prod --force

Safety features:
- Dry-run mode by default (no actual deletions)
- Whitelist support via tags
- Interactive confirmation mode
- Detailed logging of all actions
"""

import sys
import argparse
from datetime import datetime, timezone
from vultr_common import vultr_request, load_vultr_api_key


def load_config():
    """Load configuration from .env file."""
    return {"api_key": load_vultr_api_key()}




def get_server_age_hours(created_date_str):
    """
    Calculate server age in hours from Vultr's created date.

    Args:
        created_date_str: ISO format datetime string from Vultr API

    Returns:
        float: Age in hours
    """
    try:
        # Parse Vultr's ISO format: "2023-12-07T15:30:45+00:00"
        created_date = datetime.fromisoformat(created_date_str.replace('Z', '+00:00'))
        now = datetime.now(timezone.utc)
        age_seconds = (now - created_date).total_seconds()
        return age_seconds / 3600.0
    except Exception as e:
        print(f"WARNING: Could not parse date '{created_date_str}': {e}")
        return 0.0


def matches_tags(instance_tags, target_tags):
    """
    Check if instance has any of the target tags.

    Args:
        instance_tags: List of tags from Vultr instance
        target_tags: List of tag strings to match

    Returns:
        bool: True if any target tags match instance tags
    """
    if not target_tags or not instance_tags:
        return False

    return any(tag in instance_tags for tag in target_tags)


def list_instances(api_key, hours_threshold, only_tags=None, exclude_tags=None, target_server=None):
    """
    Get list of instances that should be deleted based on criteria.

    Args:
        api_key: Vultr API key
        hours_threshold: Delete servers older than this many hours
        only_tags: List of tags - only consider servers with these tags
        exclude_tags: List of tags - exclude servers with these tags
        target_server: Specific server name or ID to delete (ignores other filters)

    Returns:
        tuple: (instances_to_delete, all_instances_info)
    """
    print("Fetching server list from Vultr API...")

    try:
        response = vultr_request("GET", "/instances", api_key)

        if response.status_code != 200:
            print(f"ERROR: Failed to fetch instances: {response.text}")
            sys.exit(1)

    except Exception as e:
        print(f"ERROR: Failed to connect to Vultr API: {e}")
        sys.exit(1)

    data = response.json()
    instances = data.get("instances", [])

    if not instances:
        print("No instances found")
        return [], []

    print(f"Found {len(instances)} total instances")

    instances_to_delete = []
    all_info = []

    for instance in instances:
        instance_id = instance["id"]
        label = instance["label"]
        status = instance["status"]
        power_status = instance.get("power_status", "unknown")
        main_ip = instance.get("main_ip", "N/A")
        created_date = instance.get("date_created", "")
        tags = instance.get("tags", [])

        age_hours = get_server_age_hours(created_date)

        info = {
            "id": instance_id,
            "label": label,
            "status": status,
            "power_status": power_status,
            "ip": main_ip,
            "age_hours": age_hours,
            "created": created_date,
            "tags": tags
        }
        all_info.append(info)

        # If targeting specific server, match by name or ID
        if target_server:
            if instance_id == target_server or label == target_server:
                instances_to_delete.append(info)
            continue

        # Skip if not running
        if status != "active" or power_status != "running":
            continue

        # Apply tag filters
        if only_tags and not matches_tags(tags, only_tags):
            continue

        if exclude_tags and matches_tags(tags, exclude_tags):
            continue

        # Check age threshold
        if age_hours >= hours_threshold:
            instances_to_delete.append(info)

    return instances_to_delete, all_info


def delete_instance(api_key, instance_id, dry_run=True):
    """
    Delete a Vultr instance.

    Args:
        api_key: Vultr API key
        instance_id: Instance ID to delete
        dry_run: If True, don't actually delete

    Returns:
        bool: Success status
    """
    if dry_run:
        print(f"  [DRY-RUN] Would delete instance {instance_id}")
        return True

    try:
        response = vultr_request("DELETE", f"/instances/{instance_id}", api_key)

        if response.status_code == 204:
            print(f"  ✓ Deleted instance {instance_id}")
            return True
        else:
            print(f"  ✗ Failed to delete {instance_id}: {response.text}")
            return False

    except Exception as e:
        print(f"  ✗ Error deleting {instance_id}: {e}")
        return False


def format_duration(hours):
    """Format hours as human-readable duration."""
    if hours < 1:
        return f"{int(hours * 60)}m"
    elif hours < 24:
        return f"{hours:.1f}h"
    else:
        days = int(hours // 24)
        remaining_hours = hours % 24
        if remaining_hours < 0.1:
            return f"{days}d"
        else:
            return f"{days}d {remaining_hours:.1f}h"


def print_summary(instances_to_delete, all_instances, hours_threshold):
    """Print summary of instances and what will be deleted."""
    print(f"\n=== SERVER CLEANUP SUMMARY ===")
    print(f"Age threshold: {format_duration(hours_threshold)}")
    print(f"Total instances: {len(all_instances)}")

    running_count = len([i for i in all_instances if i['status'] == 'active' and i['power_status'] == 'running'])
    print(f"Running instances: {running_count}")
    print(f"Instances to delete: {len(instances_to_delete)}")

    if instances_to_delete:
        print(f"\nServers to be deleted:")
        for instance in instances_to_delete:
            age_str = format_duration(instance['age_hours'])
            tags_str = f" [tags: {','.join(instance['tags'])}]" if instance['tags'] else ""
            print(f"  • {instance['label']} - ID: {instance['id']} - {age_str} old - {instance['ip']}{tags_str}")

    if len(all_instances) > len(instances_to_delete):
        print(f"\nServers that will be kept:")
        for instance in all_instances:
            if instance not in instances_to_delete and instance['status'] == 'active':
                age_str = format_duration(instance['age_hours'])
                reason = "under threshold" if instance['age_hours'] < hours_threshold else "excluded by filters"
                tags_str = f" [tags: {','.join(instance['tags'])}]" if instance['tags'] else ""
                print(f"  • {instance['label']} - ID: {instance['id']} - {age_str} old - {reason}{tags_str}")


def main():
    """Main entry point."""
    parser = argparse.ArgumentParser(
        description="Clean up old Vultr servers",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python cleanup_servers.py                           # Dry-run with 24h threshold
  python cleanup_servers.py --hours 12               # Show servers older than 12h
  python cleanup_servers.py --hours 6 --force        # Delete servers older than 6h
  python cleanup_servers.py --only-tags temp,test    # Only consider tagged servers
  python cleanup_servers.py --exclude-tags prod      # Skip production servers
        """
    )

    parser.add_argument("--hours", type=float, default=24.0,
                       help="Delete servers older than N hours (default: 24)")
    parser.add_argument("--dry-run", action="store_true", default=True,
                       help="Show what would be deleted without deleting (default)")
    parser.add_argument("--force", action="store_true",
                       help="Actually delete servers (turns off dry-run)")
    parser.add_argument("--interactive", action="store_true",
                       help="Prompt for confirmation before deleting each server")
    parser.add_argument("--only-tags", type=str,
                       help="Comma-separated list of tags - only delete servers with these tags")
    parser.add_argument("--exclude-tags", type=str,
                       help="Comma-separated list of tags - skip servers with these tags")
    parser.add_argument("--server", type=str,
                       help="Delete specific server by name (label) or instance ID (ignores other filters)")
    parser.add_argument("--log", type=str,
                       help="Log file path for cron jobs")

    args = parser.parse_args()

    # Parse tag filters
    only_tags = [tag.strip() for tag in args.only_tags.split(",")] if args.only_tags else None
    exclude_tags = [tag.strip() for tag in args.exclude_tags.split(",")] if args.exclude_tags else None

    # Determine run mode
    dry_run = not args.force
    if args.force and args.interactive:
        print("WARNING: --force and --interactive are mutually exclusive. Using interactive mode.")
        dry_run = False

    # Load configuration
    config = load_config()

    # Get instances to delete
    instances_to_delete, all_instances = list_instances(
        config["api_key"],
        args.hours,
        only_tags=only_tags,
        exclude_tags=exclude_tags,
        target_server=args.server
    )

    # Show summary
    print_summary(instances_to_delete, all_instances, args.hours)

    # Exit if nothing to delete
    if not instances_to_delete:
        if args.server:
            print(f"\n✗ Server '{args.server}' not found")
            sys.exit(1)
        else:
            print(f"\n✓ No servers to delete")
            sys.exit(0)

    # Confirm deletion in interactive mode
    if args.interactive and not dry_run:
        print(f"\nThis will permanently delete {len(instances_to_delete)} server(s).")
        response = input("Continue? (yes/no): ").lower().strip()
        if response != "yes":
            print("Aborted.")
            sys.exit(0)

    # Delete instances
    print(f"\n=== {'DRY-RUN MODE' if dry_run else 'DELETING SERVERS'} ===")

    success_count = 0
    for instance in instances_to_delete:
        print(f"Processing {instance['label']} (ID: {instance['id']})...")
        if delete_instance(config["api_key"], instance["id"], dry_run):
            success_count += 1

    # Final summary
    if dry_run:
        print(f"\n✓ Dry-run complete. {success_count}/{len(instances_to_delete)} servers would be deleted.")
        print("Use --force to actually delete servers.")
    else:
        print(f"\n✓ Cleanup complete. {success_count}/{len(instances_to_delete)} servers deleted successfully.")

        if success_count < len(instances_to_delete):
            failed_count = len(instances_to_delete) - success_count
            print(f"⚠ {failed_count} servers failed to delete. Check the logs above.")
            sys.exit(1)


if __name__ == "__main__":
    main()