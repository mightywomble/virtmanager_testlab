# Kubernetes Cluster on QEMU/KVM with Terraform

## Version history

| Date | Area | Change |
|------|------|--------|
| 2026-04-03 | Lab Wizard | AppImage packaging notes and writable profile storage (XDG dirs) for read-only bundle mounts. |
| 2026-04-03 | Lab Wizard | Added a Preflight screen (required tool + libvirt connectivity checks, plus host resources and network discovery). |
| 2026-04-03 | Lab Wizard | Added configurable Terraform/Playbooks root paths. |
| 2026-04-03 | Lab Wizard | Replaced SSH test with Setup Ansible (libvirt connection plugin inventory + guest agent checks + ping validation). |
| 2026-04-03 | Lab Wizard | Improved Deploy Ansible to work with playbooks that use `hosts:` groups while still honoring UI `--limit`. |
| 2026-04-03 | Lab Wizard | Dark, card-based UI theme with icons and improved readability (monospace logs/review/inventory, colored statuses). |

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

5. **Python application dependencies**
   - Python 3 with `venv`
   - Install the Python packages from `apps/requirements.txt`:
     - `PySide6>=6.7`
     - `PyYAML>=6.0`
     - `qtawesome>=1.3.1`

## Python Lab Wizard Setup

The repository includes a local GUI helper under `apps/` that can generate `terraform.tfvars.json`, run Terraform, and help you set up Ansible to run playbooks against the created libvirt VMs.

### Lab Wizard features

- Dark, high-contrast UI (white-on-black) with a card-based layout
- Profile save/load for common lab configurations
- Terraform controls: plan, apply, destroy, download `terraform.tfstate`
  - Run buttons indicate result state (green on success, red on failure)
- Playbook selection, ordering (move up/down), and target mapping (`--limit`)
- Guided Ansible setup using libvirt/QEMU (no SSH required):
  - Discovers running VMs using:
    - `virsh -c qemu:///system list`
    - `virsh -c qemu:///system domifaddr <vm name>`
  - Shows a “Current systems” dialog (ID / Name / IP)
  - Runs QEMU guest agent checks per VM:
    - `guest-info`
    - `guest-get-osinfo`
    - Results are shown as readable key/value fields with ✓/✗ status per VM
  - Generates an `inventory.ini` using the libvirt Ansible connection plugin:
    - `ansible_connection=community.libvirt.libvirt_qemu`
    - `ansible_libvirt_uri=qemu:///system`
  - Final connectivity check runs:
    - `ansible -i <inventory.ini> -m ping <vm name>`

### Create the virtual environment
```bash
python3 -m venv apps/.venv
source apps/.venv/bin/activate
pip install --upgrade pip
pip install -r apps/requirements.txt
```

For fish:
```bash
source apps/.venv/bin/activate.fish
```

### Launch the app
```bash
python apps/run_lab_wizard.py
```

### Running playbooks
After Terraform Apply completes, use the app’s **Setup Ansible** button to generate the `inventory.ini` it will use moving forward. Once Setup Ansible is successful, you can deploy selected playbooks from within the app.

### Python dependencies installed by pip
- `PySide6>=6.7`
- `PyYAML>=6.0`
- `qtawesome>=1.3.1` (icons)

### AppImage build (TestLab)

The Lab Wizard can be packaged into an AppImage for easy distribution on Linux.

- Local build output: `appimage/TestLab-x86_64.AppImage`
- Link: [`TestLab-x86_64.AppImage`](appimage/TestLab-x86_64.AppImage)

The build output is placed in `appimage/`.

Notes:
- AppImages mount the application bundle read-only at runtime. The app stores user profiles and generated output under XDG directories:
  - Profiles: `~/.local/share/TestLab/profiles` (or `$XDG_DATA_HOME/TestLab/profiles`)
  - Generated output: `~/.local/state/TestLab/.generated` (or `$XDG_STATE_HOME/TestLab/.generated`)
- Build on a reasonably old Linux baseline if you want better compatibility across distros (glibc matters).

#### Dependencies
- Python 3 + `venv`
- `apps/requirements.txt`
- `pyinstaller`
- `curl`
- `rsvg-convert` (from `librsvg`) to convert `apps/testlab.svg` into a PNG icon

#### Build steps (bash)

From the repo root:

```bash
# 1) Prepare venv for the apps
python3 -m venv apps/.venv
source apps/.venv/bin/activate
pip install --upgrade pip wheel
pip install -r apps/requirements.txt
pip install pyinstaller

# 2) Build a one-folder bundle (recommended over one-file)
rm -rf appimage/pyinstaller-dist appimage/pyinstaller-build appimage/pyinstaller-spec
apps/.venv/bin/pyinstaller \
  --noconfirm --clean --windowed --onedir \
  --name TestLab \
  --distpath appimage/pyinstaller-dist \
  --workpath appimage/pyinstaller-build \
  --specpath appimage/pyinstaller-spec \
  apps/main.py

# 3) Create an AppDir
rm -rf appimage/TestLab.AppDir
mkdir -p appimage/TestLab.AppDir/usr/bin \
         appimage/TestLab.AppDir/usr/share/applications \
         appimage/TestLab.AppDir/usr/share/icons/hicolor/scalable/apps \
         appimage/TestLab.AppDir/usr/share/icons/hicolor/256x256/apps

cp -a appimage/pyinstaller-dist/TestLab appimage/TestLab.AppDir/usr/bin/

# Desktop entry (use relative Exec/Icon for AppImage)
cat > appimage/TestLab.AppDir/usr/share/applications/TestLab.desktop <<'EOF'
[Desktop Entry]
Version=1.0
Type=Application
Name=TestLab
Comment=Launch the K8s Terraform lab wizard
Exec=TestLab
Icon=testlab
Terminal=false
Categories=Development;System;
StartupNotify=true
EOF
cp appimage/TestLab.AppDir/usr/share/applications/TestLab.desktop appimage/TestLab.AppDir/

# Icon
cp -a apps/testlab.svg appimage/TestLab.AppDir/usr/share/icons/hicolor/scalable/apps/testlab.svg
rsvg-convert -w 256 -h 256 -o appimage/TestLab.AppDir/usr/share/icons/hicolor/256x256/apps/testlab.png apps/testlab.svg
cp appimage/TestLab.AppDir/usr/share/icons/hicolor/256x256/apps/testlab.png appimage/TestLab.AppDir/

# AppRun launcher
cat > appimage/TestLab.AppDir/AppRun <<'EOF'
#!/bin/sh
HERE="$(dirname "$(readlink -f "$0")")"
exec "$HERE/usr/bin/TestLab/TestLab" "$@"
EOF
chmod +x appimage/TestLab.AppDir/AppRun

# 4) Download appimagetool and build the AppImage
mkdir -p appimage
curl -L -o appimage/appimagetool.AppImage \
  https://github.com/AppImage/AppImageKit/releases/download/continuous/appimagetool-x86_64.AppImage
chmod +x appimage/appimagetool.AppImage

ARCH=x86_64 appimage/appimagetool.AppImage \
  appimage/TestLab.AppDir \
  appimage/TestLab-x86_64.AppImage
```

## Screenshots

![Lab Wizard preflight screen](docs/screenshots/preflight.png)

## Desktop Launcher

A desktop entry is included for launching TestLab from an application menu or desktop icon.

- Desktop file in the repo: `apps/TestLab.desktop`
- Launcher script: `apps/testlab-launcher.sh`
- Icon asset: `apps/testlab.svg`

The launcher script starts the app with `apps/.venv`. If that virtual environment does not exist yet, it creates it and installs the dependencies from `apps/requirements.txt` before launching the GUI.

To install the desktop entry locally:
```bash
mkdir -p ~/.local/share/applications
chmod +x apps/testlab-launcher.sh
install -m 0644 apps/TestLab.desktop ~/.local/share/applications/TestLab.desktop
```

## Terraform Variable Files

- `terraform.tfvars.example.json` contains a sample configuration you can copy and adjust
- `terraform.tfvars.json` is treated as a generated local file and is not committed

To start from the example file:
```bash
cp terraform.tfvars.example.json terraform.tfvars.json
```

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
terraform plan -var-file=terraform.tfvars.json
```

### Destroy Infrastructure
```bash
terraform destroy -auto-approve
```

### Apply using the example-backed tfvars file
```bash
cp terraform.tfvars.example.json terraform.tfvars.json
terraform init
terraform plan --out plan.out -var-file=terraform.tfvars.json
terraform apply plan.out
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
- `terraform.tfvars.example.json` - Example Terraform input values
- `cloud-init/` - Cloud-init configuration templates
- `apps/` - Local PySide6 lab wizard and supporting Python modules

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
