from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class NodeConfig:
    name: str
    role: str = "worker"
    cpu: int = 2
    ram_mb: int = 4096
    disk_gb: int = 80
    extra_groups: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "NodeConfig":
        return cls(
            name=str(payload.get("name", "")).strip(),
            role=str(payload.get("role", "worker")).strip() or "worker",
            cpu=int(payload.get("cpu", 2)),
            ram_mb=int(payload.get("ram_mb", 4096)),
            disk_gb=int(payload.get("disk_gb", 80)),
            extra_groups=list(payload.get("extra_groups", [])),
        )


@dataclass
class PlaybookAssignment:
    playbook_path: str
    enabled: bool = False
    targets: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "PlaybookAssignment":
        return cls(
            playbook_path=str(payload.get("playbook_path", "")).strip(),
            enabled=bool(payload.get("enabled", False)),
            targets=list(payload.get("targets", [])),
        )


@dataclass
class AppState:
    ssh_user: str = "david"
    ssh_private_key: str = ""
    network_mode: str = "nat"
    network_name: str = "k8s-network"
    network_cidr: str = "192.168.123.0/24"
    ubuntu_image_source: str = "https://cloud-images.ubuntu.com/noble/current/noble-server-cloudimg-amd64.img"
    libvirt_pool_path: str = "/var/lib/libvirt/images-k8s"

    # Root directories
    terraform_root: str = ""
    playbooks_root: str = ""

    nodes: list[NodeConfig] = field(default_factory=list)
    playbooks: list[PlaybookAssignment] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ssh_user": self.ssh_user,
            "ssh_private_key": self.ssh_private_key,
            "network_mode": self.network_mode,
            "network_name": self.network_name,
            "network_cidr": self.network_cidr,
            "ubuntu_image_source": self.ubuntu_image_source,
            "libvirt_pool_path": self.libvirt_pool_path,
            "terraform_root": self.terraform_root,
            "playbooks_root": self.playbooks_root,
            "nodes": [node.to_dict() for node in self.nodes],
            "playbooks": [playbook.to_dict() for playbook in self.playbooks],
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "AppState":
        return cls(
            ssh_user=str(payload.get("ssh_user", "david")),
            ssh_private_key=str(payload.get("ssh_private_key", "")),
            network_mode=str(payload.get("network_mode", "nat")),
            network_name=str(payload.get("network_name", "k8s-network")),
            network_cidr=str(payload.get("network_cidr", "192.168.123.0/24")),
            ubuntu_image_source=str(payload.get("ubuntu_image_source", "https://cloud-images.ubuntu.com/noble/current/noble-server-cloudimg-amd64.img")),
            libvirt_pool_path=str(payload.get("libvirt_pool_path", "/var/lib/libvirt/images-k8s")),
            terraform_root=str(payload.get("terraform_root", "")),
            playbooks_root=str(payload.get("playbooks_root", "")),
            nodes=[NodeConfig.from_dict(node) for node in payload.get("nodes", [])],
            playbooks=[
                PlaybookAssignment.from_dict(playbook)
                for playbook in payload.get("playbooks", [])
            ],
        )
