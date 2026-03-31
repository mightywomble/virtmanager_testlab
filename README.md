# Kubernetes Cluster on QEMU/KVM with Terraform

This Terraform configuration creates 4 Ubuntu 24.04 virtual machines on QEMU/KVM using libvirt:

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

4. **Ubuntu ISO**
   - Required: `/home/david/ISO/ubuntu-24.04.4-live-server-amd64.iso`

## Usage

### Initialize Terraform
```bash
terraform init
```

### Review Changes
```bash
terraform plan
```

### Create Infrastructure
```bash
terraform apply
```

### Destroy Infrastructure
```bash
terraform destroy
```

## Configuration Files

- `providers.tf` - Terraform provider configuration
- `variables.tf` - Input variables and defaults
- `network.tf` - Network configuration
- `vms.tf` - VM resources and disk volumes
- `outputs.tf` - Output values
- `cloud-init/` - Cloud-init configuration templates

## Network Details

- Network Name: `k8s-network`
- Network CIDR: `192.168.122.0/24`
- Mode: NAT
- IP Assignments:
  - k8smaster: `192.168.122.10`
  - k8snode1: `192.168.122.11`
  - k8snode2: `192.168.122.12`
  - rancher: `192.168.122.20`

## Cloud-Init Configuration

VMs are configured with cloud-init for:
- Hostname setup
- SSH server installation and enablement
- Package updates and basic tools
- Standard Ubuntu user with passwordless sudo

## Notes

- VMs are created in `stopped` state (`running = false`)
- SSH keys should be added to the `ssh_authorized_keys` list in `cloud-init/user-data.yml`
- The storage pool defaults to `/var/lib/libvirt/images`
- All VMs use SPICE graphics protocol for console access
