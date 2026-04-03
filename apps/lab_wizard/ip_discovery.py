"""Discover actual IP addresses of libvirt VMs."""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass
class DiscoveredNode:
    """A discovered VM node with its IP address."""

    vm_id: str
    name: str
    ip_address: str
    role: str = ""


@dataclass
class DiscoveredVm:
    vm_id: str
    name: str


def get_running_vms() -> list[DiscoveredVm]:
    """Return running VMs from `virsh -c qemu:///system list`.

    Returns:
        List of DiscoveredVm (vm_id + name)
    """

    vms: list[DiscoveredVm] = []

    try:
        result = subprocess.run(
            ["virsh", "-c", "qemu:///system", "list"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if result.returncode != 0:
            return []

        lines = result.stdout.strip().split("\n")
        # Expected format:
        #  Id   Name   State
        # --------------------
        #  1    vm1    running
        for line in lines[2:]:
            parts = line.split()
            if len(parts) >= 2:
                vm_id, name = parts[0], parts[1]
                if vm_id != "-" and name:
                    vms.append(DiscoveredVm(vm_id=vm_id, name=name))
    except (subprocess.TimeoutExpired, FileNotFoundError, IndexError):
        return []

    return vms

def get_vm_ip(vm_name: str) -> str | None:
    """Get the IP address of a specific VM via `virsh domifaddr`.

    Args:
        vm_name: Name of the VM

    Returns:
        IP address (without CIDR notation) or None if not found
    """

    try:
        result = subprocess.run(
            ["virsh", "-c", "qemu:///system", "domifaddr", vm_name],
            capture_output=True,
            text=True,
            timeout=5,
        )

        if result.returncode == 0:
            lines = result.stdout.strip().split("\n")
            # Skip header lines (first 2 lines)
            for line in lines[2:]:
                if "/" in line:  # Line contains an IP address
                    parts = line.split()
                    if parts:
                        # Last column is the address with CIDR
                        ip_with_cidr = parts[-1]
                        if ip_with_cidr != "-":
                            ip_address = ip_with_cidr.split("/")[0]
                            if ip_address:
                                return ip_address
    except (subprocess.TimeoutExpired, IndexError):
        return None

    return None


def discover_vm_ips(network_name: str = "k8s-network") -> list[DiscoveredNode]:
    """Discover actual IP addresses of running VMs.

    Uses virsh commands to list VMs and get their IP addresses.

    Args:
        network_name: The libvirt network name (unused but kept for compatibility)

    Returns:
        List of DiscoveredNode objects with VM IDs, names and IPs
    """

    discovered: list[DiscoveredNode] = []

    # Get list of running VMs
    vms = get_running_vms()

    # For each VM, try to get its IP address
    for vm in vms:
        ip_address = get_vm_ip(vm.name)
        if ip_address:
            discovered.append(DiscoveredNode(vm_id=vm.vm_id, name=vm.name, ip_address=ip_address))

    return discovered


def discover_vm_ips_from_terraform(tfstate_path: Path) -> list[DiscoveredNode]:
    """
    Attempt to discover VM IPs from Terraform state file.
    
    This is a fallback if libvirt discovery doesn't work.
    
    Args:
        tfstate_path: Path to terraform.tfstate file
    
    Returns:
        List of DiscoveredNode objects extracted from tfstate
    """
    discovered = []
    
    if not tfstate_path.exists():
        return []
    
    try:
        state_data = json.loads(tfstate_path.read_text())
        
        # Look for libvirt_domain resources
        resources = state_data.get("resources", [])
        for resource in resources:
            if resource.get("type") == "libvirt_domain":
                for instance in resource.get("instances", []):
                    attributes = instance.get("attributes", {})
                    name = attributes.get("name", "")
                    
                    # Try to get IP from network interface
                    network_interfaces = attributes.get("network_interface", [])
                    if isinstance(network_interfaces, list) and network_interfaces:
                        first_nic = network_interfaces[0]
                        if isinstance(first_nic, dict):
                            addresses = first_nic.get("addresses", [])
                            if isinstance(addresses, list) and addresses:
                                ip_address = addresses[0]
                                if name and ip_address:
                                    discovered.append(
                                        DiscoveredNode(
                                            vm_id="tfstate",
                                            name=name,
                                            ip_address=ip_address,
                                        )
                                    )
    except (json.JSONDecodeError, KeyError, TypeError):
        pass
    
    return discovered
