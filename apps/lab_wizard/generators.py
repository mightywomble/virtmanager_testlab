from __future__ import annotations
import ipaddress

import json
import re
from dataclasses import dataclass
from pathlib import Path

import yaml
from .models import AppState
from .models import AppState, NodeConfig


ROLE_GROUPS = {
    "rancher": "rancher_nodes",
    "master": "masters",
    "worker": "workers",
    "generic": "generic_nodes",
}


@dataclass
class NodeRuntime:
    tf_key: str
    hostname: str
    role: str
    cpu: int
    ram_mb: int
    disk_gb: int
    ip_address: str
    groups: list[str]


@dataclass
class MaterializedConfig:
    tfvars: dict
    nodes: list[NodeRuntime]


def sanitize_name(value: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", value.strip().lower()).strip("-")
    return slug or "node"


def materialize_config(state: AppState) -> MaterializedConfig:
    if not state.nodes:
        raise ValueError("At least one node is required.")

    rancher_nodes = [node for node in state.nodes if node.role == "rancher"]
    if len(rancher_nodes) != 1:
        raise ValueError("Exactly one rancher node is required by the current Terraform layout.")

    k8s_nodes = [node for node in state.nodes if node.role != "rancher"]
    if not k8s_nodes:
        raise ValueError("At least one non-rancher node is required by the current Terraform layout.")
    network = ipaddress.ip_network(state.network_cidr, strict=False)

    materialized_nodes: list[NodeRuntime] = []
    tfvars: dict[str, object] = {
        "network_name": state.network_name,
        "network_cidr": state.network_cidr,
        "ubuntu_image_source": state.ubuntu_image_source,
        "libvirt_pool_path": state.libvirt_pool_path,
        "k8s_nodes": {},
    }

    for index, node in enumerate(k8s_nodes, start=1):
        tf_key = f"n{index:02d}_{sanitize_name(node.name)}"
        ip_address = str(network[9 + index])
        groups = ["k8s_nodes", ROLE_GROUPS.get(node.role, "generic_nodes")]
        groups.extend(group for group in node.extra_groups if group not in groups)
        materialized_nodes.append(
            NodeRuntime(
                tf_key=tf_key,
                hostname=node.name,
                role=node.role,
                cpu=node.cpu,
                ram_mb=node.ram_mb,
                disk_gb=node.disk_gb,
                ip_address=ip_address,
                groups=groups,
            )
        )
        tfvars["k8s_nodes"][tf_key] = {
            "name": node.name,
            "vcpu": node.cpu,
            "memory": node.ram_mb,
            "disk_size": node.disk_gb,
        }

    rancher = rancher_nodes[0]
    materialized_nodes.append(
        NodeRuntime(
            tf_key="rancher",
            hostname=rancher.name,
            role=rancher.role,
            cpu=rancher.cpu,
            ram_mb=rancher.ram_mb,
            disk_gb=rancher.disk_gb,
            ip_address=str(network[20]),
            groups=["rancher_nodes"],
        )
    )
    tfvars["rancher_node"] = {
        "name": rancher.name,
        "vcpu": rancher.cpu,
        "memory": rancher.ram_mb,
        "disk_size": rancher.disk_gb,
    }

    return MaterializedConfig(tfvars=tfvars, nodes=materialized_nodes)


def write_tfvars(repo_root: Path, state: AppState) -> tuple[Path, MaterializedConfig]:
    materialized = materialize_config(state)
    path = repo_root / "terraform.tfvars.json"
    path.write_text(json.dumps(materialized.tfvars, indent=2) + "\n", encoding="utf-8")
    return path, materialized


def write_temp_inventory(output_path: Path, state: AppState) -> tuple[Path, MaterializedConfig]:
    materialized = materialize_config(state)
    inventory: dict[str, object] = {
        "all": {
            "vars": {
                "ansible_user": state.ssh_user,
            },
            "children": {},
        }
    }

    children: dict[str, dict[str, object]] = {}
    for node in materialized.nodes:
        host_payload = {"ansible_host": node.ip_address}
        for group in node.groups:
            children.setdefault(group, {"hosts": {}})
            children[group]["hosts"][node.hostname] = host_payload

    inventory["all"]["children"] = children
    output_path.write_text(yaml.safe_dump(inventory, sort_keys=False), encoding="utf-8")
    return output_path, materialized


def available_target_names(state: AppState) -> list[str]:
    names = [node.name for node in state.nodes]
    groups = {"all", "k8s_nodes", "rancher_nodes", "masters", "workers", "generic_nodes"}
    for node in state.nodes:
        groups.add(ROLE_GROUPS.get(node.role, "generic_nodes"))
        groups.update(node.extra_groups)
    return sorted(names) + sorted(groups)


def build_warning_messages(state: AppState) -> list[str]:
    warnings: list[str] = []
    rancher_hosts = {node.name for node in state.nodes if node.role == "rancher"}
    worker_hosts = {node.name for node in state.nodes if node.role == "worker"}
    master_hosts = {node.name for node in state.nodes if node.role == "master"}
    generic_hosts = {node.name for node in state.nodes if node.role == "generic"}

    for assignment in state.playbooks:
        if not assignment.enabled:
            continue
        path = assignment.playbook_path.lower()
        targets = set(assignment.targets)
        if "rancher" in path and rancher_hosts.isdisjoint(targets) and "rancher_nodes" not in targets:
            warnings.append(f"{assignment.playbook_path} looks rancher-specific but does not target rancher.")
        if "worker" in path and worker_hosts.isdisjoint(targets) and "workers" not in targets:
            warnings.append(f"{assignment.playbook_path} looks worker-specific but does not target workers.")
        if "master" in path and master_hosts.isdisjoint(targets) and "masters" not in targets:
            warnings.append(f"{assignment.playbook_path} looks master-specific but does not target masters.")
        if "generic" in path and generic_hosts.isdisjoint(targets) and "generic_nodes" not in targets:
            warnings.append(f"{assignment.playbook_path} looks generic-node-specific but does not target generic nodes.")
        if not assignment.targets:
            warnings.append(f"{assignment.playbook_path} is enabled but has no targets.")
    return warnings
