# Kubernetes Cluster on QEMU/KVM with Terraform

This Terraform configuration creates 4 Ubuntu 24.04 virtual machines on QEMU/KVM using libvirt.
The virtual machines boot from the Ubuntu cloud image and are configured on first boot with cloud-init.

## VM Configuration

### K8s Cluster Nodes
- **k8smaster**: 2 vCPU, 4GB RAM, 80GB disk
- **k8snode1**: 2 vCPU, 4GB RAM, 80GB disk
- **k8snode2**: 2 vCPU, 4GB RAM, 80GB disk

### Rancher Node
- **rancher**: 4 vCPU, 8GB RAM, 120GB disk

## Prerequisites

1. **QEMU/KVM Installation**
   ```bash
   sudo apt install qemu-kvm libvirt-daemon libvirt-clients
   ```

2. **Terraform Installation**
   - Download from https://www.terraform.io/downloads

3. **Terraform Libvirt Provider**
   - Install Terraform Libvirt provider (handled automatically via provider block)

4. **Ubuntu cloud image access**
   - Default image source: `https://cloud-images.ubuntu.com/noble/current/noble-server-cloudimg-amd64.img`

## Usage

### Initialize Terraform
```bash
terraform init
```

### Rebuild the Environment
```bash
terraform destroy -auto-approve
terraform plan --out plan.out
terraform apply plan.out
```

### Review Changes Only
```bash
terraform plan
```

### Destroy Infrastructure
```bash
terraform destroy -auto-approve
```

### Current Terraform Outputs After Apply

- `network_info.network_name`: `k8s-network`
- `network_info.network_cidr`: `192.168.123.0/24`
- `k8s_nodes.k8smaster`: 2 vCPU, 4096 MB RAM
- `k8s_nodes.k8snode1`: 2 vCPU, 4096 MB RAM
- `k8s_nodes.k8snode2`: 2 vCPU, 4096 MB RAM
- `rancher_node.name`: `rancher`
- `rancher_node`: 4 vCPU, 8192 MB RAM

## Configuration Files

- `providers.tf` - Terraform provider configuration
- `variables.tf` - Input variables and defaults
- `network.tf` - Network configuration
- `vms.tf` - VM resources and disk volumes
- `outputs.tf` - Output values
- `cloud-init/` - Cloud-init configuration templates

## Network Details

- Network Name: `k8s-network`
- Network CIDR: `192.168.123.0/24`
- Mode: NAT
- IP Assignments:
  - k8smaster: `192.168.123.10`
  - k8snode1: `192.168.123.11`
  - k8snode2: `192.168.123.12`
  - rancher: `192.168.123.20`

## Cloud-Init Configuration

VMs are configured with cloud-init for:
- Hostname setup
- DHCP networking
- SSH server installation and enablement
- Package updates, package upgrades, and an immediate reboot on first boot
- Root filesystem auto-grow
- `david` user creation with password login and passwordless sudo

## Image and Login Details

- Base image variable: `ubuntu_image_source`
- Storage pool path default: `/var/lib/libvirt/images-k8s`
- Default login username: `david`
- Default login password: `Qw3rty123?`

## Notes

- VMs are created in the running state
- VMs are configured with `autostart = true`
- The deployment uses the Ubuntu cloud image instead of a live installer ISO
- The storage pool defaults to `/var/lib/libvirt/images-k8s`
- All VMs use SPICE graphics protocol for console access

## Post-Provision Configuration with Ansible

Terraform remains responsible for creating the VMs. Additional software can then be applied with Ansible after `terraform apply`.

Example inventory:
- `playbooks/inventory/lab.yml`

Example playbook:
- `playbooks/rancher/docker.yml` installs Docker on `rancher` and adds `david` to the `docker` group

Run the first example after Terraform completes:
```bash
ansible-playbook -i playbooks/inventory/lab.yml playbooks/rancher/docker.yml --ask-pass --ask-become-pass
```

As more configuration is needed, add additional playbooks under role-specific subdirectories in `playbooks/` and run only the ones needed for that apply cycle.
