#!/usr/bin/env python3
from __future__ import annotations

import sys
from pathlib import Path

# Allow running this script directly from the repo without needing an installed package.
APPS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(APPS_DIR))

from lab_wizard.ip_discovery import discover_vm_ips


def main() -> int:
    print("Testing IP discovery...")
    nodes = discover_vm_ips("k8s-network")
    if nodes:
        print(f"Found {len(nodes)} VMs:")
        for node in nodes:
            print(f"  - {node.name}: {node.ip_address}")
    else:
        print("No VMs found (this is expected if VMs aren't running yet)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
