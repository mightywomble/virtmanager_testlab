from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Iterable

import json
import shutil
import subprocess

import yaml

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QFont, QPalette

import qtawesome as qta
from PySide6.QtWidgets import (
    QApplication,
    QAbstractItemView,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QPlainTextEdit,
    QSpinBox,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .generators import (
    ROLE_GROUPS,
    available_target_names,
    build_warning_messages,
    write_temp_inventory,
    write_tfvars,
)
from .models import AppState, NodeConfig, PlaybookAssignment
from .playbook_scanner import PlaybookInfo, scan_playbooks
from .runner import (
    CommandRunner,
    CommandSpec,
    build_ansible_playbooks,
    build_ssh_test,
    build_terraform_apply,
    build_terraform_init_plan,
    check_mkisofs_available,
)
from .storage import generated_dir, list_profiles, load_profile, save_profile
from .ip_discovery import DiscoveredNode, discover_vm_ips, discover_vm_ips_from_terraform


DEFAULT_TERRAFORM_ROOT = Path(__file__).resolve().parents[2]
APP_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PLAYBOOKS_ROOT = DEFAULT_TERRAFORM_ROOT / "playbooks"
ROLE_OPTIONS = ["master", "worker", "generic", "rancher"]


class NodeTable(QTableWidget):
    def __init__(self) -> None:
        super().__init__(0, 6)
        self.setHorizontalHeaderLabels(["Name", "Role", "CPU", "RAM (MB)", "Disk (GB)", "Extra Groups"])
        self.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.verticalHeader().setDefaultSectionSize(44)
        self.setStyleSheet(
            "QLineEdit, QSpinBox, QComboBox { min-height: 32px; padding: 6px 10px; font-size: 11pt; }"
            "QComboBox::drop-down { border: 0px; width: 28px; }"
            "QComboBox::down-arrow { image: none; border-left: 6px solid transparent; border-right: 6px solid transparent; border-top: 8px solid #ffffff; margin-right: 8px; }"
        )

    def set_node_count(self, count: int) -> None:
        while self.rowCount() < count:
            self._append_default_row()
        while self.rowCount() > count:
            self.removeRow(self.rowCount() - 1)

    def _append_default_row(self) -> None:
        row = self.rowCount()
        self.insertRow(row)

        name = QLineEdit(f"node{row + 1}")
        name.setMinimumHeight(32)
        role = QComboBox()
        role.setMinimumHeight(32)
        role.addItems(ROLE_OPTIONS)
        if row == 0:
            role.setCurrentText("master")
            name.setText("k8smaster")
        elif row == 1:
            role.setCurrentText("worker")
            name.setText("k8snode1")
        elif row == 2:
            role.setCurrentText("worker")
            name.setText("k8snode2")
        elif row == 3:
            role.setCurrentText("rancher")
            name.setText("rancher")

        cpu = QSpinBox()
        cpu.setMinimumHeight(32)
        cpu.setRange(1, 64)
        cpu.setValue(4 if row == 3 else 2)

        ram = QSpinBox()
        ram.setMinimumHeight(32)
        ram.setRange(512, 262144)
        ram.setSingleStep(512)
        ram.setValue(8192 if row == 3 else 4096)

        disk = QSpinBox()
        disk.setMinimumHeight(32)
        disk.setRange(10, 4096)
        disk.setValue(120 if row == 3 else 80)

        extra_groups = QLineEdit()
        extra_groups.setMinimumHeight(32)
        extra_groups.setPlaceholderText("comma,separated,optional")

        self.setCellWidget(row, 0, name)
        self.setCellWidget(row, 1, role)
        self.setCellWidget(row, 2, cpu)
        self.setCellWidget(row, 3, ram)
        self.setCellWidget(row, 4, disk)
        self.setCellWidget(row, 5, extra_groups)

    def load_nodes(self, nodes: Iterable[NodeConfig]) -> None:
        items = list(nodes)
        self.set_node_count(len(items))
        for row, node in enumerate(items):
            self.cellWidget(row, 0).setText(node.name)
            self.cellWidget(row, 1).setCurrentText(node.role)
            self.cellWidget(row, 2).setValue(node.cpu)
            self.cellWidget(row, 3).setValue(node.ram_mb)
            self.cellWidget(row, 4).setValue(node.disk_gb)
            self.cellWidget(row, 5).setText(",".join(node.extra_groups))

    def nodes(self) -> list[NodeConfig]:
        result: list[NodeConfig] = []
        for row in range(self.rowCount()):
            result.append(
                NodeConfig(
                    name=self.cellWidget(row, 0).text().strip(),
                    role=self.cellWidget(row, 1).currentText(),
                    cpu=self.cellWidget(row, 2).value(),
                    ram_mb=self.cellWidget(row, 3).value(),
                    disk_gb=self.cellWidget(row, 4).value(),
                    extra_groups=[
                        part.strip()
                        for part in self.cellWidget(row, 5).text().split(",")
                        if part.strip()
                    ],
                )
            )
        return result


class LabWizardWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("K8s Terraform Lab Wizard")
        self.resize(1280, 840)

        # Apply dark, card-based styling (Termix-inspired)
        self._apply_dark_theme()

        # Initial scan so _default_state can seed playbook assignments.
        self.scanned_playbooks: list[PlaybookInfo] = scan_playbooks(DEFAULT_PLAYBOOKS_ROOT)
        self.state = self._default_state()

        # Resolve configurable roots
        self.terraform_root = (
            Path(self.state.terraform_root)
            if self.state.terraform_root
            else DEFAULT_TERRAFORM_ROOT
        )
        self.playbooks_root = (
            Path(self.state.playbooks_root)
            if self.state.playbooks_root
            else DEFAULT_PLAYBOOKS_ROOT
        )

        # Re-scan playbooks from the configured root and rebuild assignments.
        self.scanned_playbooks = scan_playbooks(self.playbooks_root)
        existing = {a.playbook_path: a for a in self.state.playbooks}
        rebuilt: list[PlaybookAssignment] = []
        for pb in self.scanned_playbooks:
            prior = existing.get(pb.relative_path, PlaybookAssignment(pb.relative_path))
            rebuilt.append(replace(prior, playbook_path=pb.relative_path))
        self.state = replace(self.state, playbooks=rebuilt)
        self.runner: CommandRunner | None = None
        self.ssh_connected = False
        self.discovered_nodes: list[DiscoveredNode] = []
        self.selected_nodes_for_ssh: list[str] = []

        self.ansible_inventory_ini_path: Path | None = None
        self.ansible_ready_nodes: list[DiscoveredNode] = []

        self.profile_combo = QComboBox()
        self.refresh_profiles()
        self.save_profile_button = QPushButton("Save Profile")
        self.load_profile_button = QPushButton("Load Profile")
        self.save_profile_button.clicked.connect(self.save_current_profile)
        self.load_profile_button.clicked.connect(self.load_selected_profile)

        # Profile controls are shown on the Playbooks screen (not in the global top bar).
        top_bar = QHBoxLayout()
        top_bar.addWidget(QLabel("K8s Terraform Lab Wizard"))
        top_bar.addStretch(1)

        self.pages = QStackedWidget()
        self.page_titles = [
            "1. Preflight",
            "2. Cluster",
            "3. Playbooks",
            "4. Target Mapping",
            "5. Review",
            "6. Run",
        ]

        self.preflight_required_ok = False

        self.step_label = QLabel()
        self.step_label.setFont(QFont("Noto Sans", 14, QFont.Bold))

        self.prev_button = QPushButton("Back")
        self.next_button = QPushButton("Next")
        self.prev_button.clicked.connect(self.go_previous)
        self.next_button.clicked.connect(self.go_next)

        self._build_preflight_page()
        self._build_cluster_page()
        self._build_playbook_page()
        self._build_target_page()
        self._build_review_page()
        self._build_run_page()
        self._apply_page2_icons()
        self._apply_run_page_icons()
        self._apply_profile_icons()
        self._refresh_from_state()
        self._run_preflight_checks()

        nav = QHBoxLayout()
        nav.addWidget(self.prev_button)
        nav.addStretch(1)
        nav.addWidget(self.next_button)

        central = QWidget()
        layout = QVBoxLayout(central)
        layout.addLayout(top_bar)
        layout.addWidget(self.step_label)
        layout.addWidget(self.pages, 1)
        layout.addLayout(nav)
        self.setCentralWidget(central)
        self._update_nav()

    def _default_state(self) -> AppState:
        state = AppState(
            ssh_user="david",
            terraform_root=str(DEFAULT_TERRAFORM_ROOT),
            playbooks_root=str(DEFAULT_PLAYBOOKS_ROOT),
            nodes=[
                NodeConfig(name="k8smaster", role="master"),
                NodeConfig(name="k8snode1", role="worker"),
                NodeConfig(name="k8snode2", role="worker"),
                NodeConfig(name="rancher", role="rancher", cpu=4, ram_mb=8192, disk_gb=120),
            ],
            playbooks=[
                PlaybookAssignment(playbook.relative_path, False, [])
                for playbook in self.scanned_playbooks
            ],
        )
        return state

    def _build_preflight_page(self) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)

        header = QLabel("Host preflight checks")
        header.setStyleSheet("font-weight: 700; font-size: 13pt;")
        layout.addWidget(header)

        blurb = QLabel(
            "This step verifies required tools and libvirt connectivity.\n"
            "Fix any failed required checks before continuing."
        )
        blurb.setWordWrap(True)
        layout.addWidget(blurb)

        # Paths section
        paths = QGroupBox("Paths")
        paths_layout = QGridLayout(paths)
        paths_layout.setHorizontalSpacing(16)
        paths_layout.setVerticalSpacing(12)

        self.terraform_root_edit = QLineEdit(str(self.terraform_root))
        self.playbooks_root_edit = QLineEdit(str(self.playbooks_root))
        for w in [self.terraform_root_edit, self.playbooks_root_edit]:
            w.setMinimumHeight(36)

        tf_browse = QPushButton("Browse…")
        tf_browse.setMinimumHeight(36)
        pb_browse = QPushButton("Browse…")
        pb_browse.setMinimumHeight(36)

        def choose_dir(edit: QLineEdit) -> None:
            directory = QFileDialog.getExistingDirectory(self, "Select directory", edit.text().strip() or str(DEFAULT_TERRAFORM_ROOT))
            if directory:
                edit.setText(directory)

        tf_browse.clicked.connect(lambda: choose_dir(self.terraform_root_edit))
        pb_browse.clicked.connect(lambda: choose_dir(self.playbooks_root_edit))

        paths_layout.addWidget(self._label_with_icon("Terraform root", self._icon_folder()), 0, 0)
        paths_layout.addWidget(self.terraform_root_edit, 0, 1)
        paths_layout.addWidget(tf_browse, 0, 2)
        paths_layout.addWidget(self._label_with_icon("Playbooks root", self._icon_folder()), 1, 0)
        paths_layout.addWidget(self.playbooks_root_edit, 1, 1)
        paths_layout.addWidget(pb_browse, 1, 2)

        apply_paths = QPushButton("Apply paths")
        apply_paths.setIcon(self._icon_apply())
        apply_paths.clicked.connect(self._apply_roots_from_preflight)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(apply_paths)
        paths_layout.addLayout(row, 2, 0, 1, 3)

        layout.addWidget(paths)

        self.preflight_table = QTableWidget(0, 3)
        self.preflight_table.setHorizontalHeaderLabels(["Check", "Status", "Details"])
        self.preflight_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.preflight_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.preflight_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.preflight_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.preflight_table.setSelectionMode(QAbstractItemView.NoSelection)
        layout.addWidget(self.preflight_table, 1)

        self.preflight_hint = QLabel("")
        self.preflight_hint.setWordWrap(True)
        layout.addWidget(self.preflight_hint)

        actions = QHBoxLayout()
        self.preflight_refresh_button = QPushButton("Refresh checks")
        self.preflight_refresh_button.setIcon(self._icon_refresh())
        self.preflight_refresh_button.clicked.connect(self._run_preflight_checks)
        actions.addWidget(self.preflight_refresh_button)
        actions.addStretch(1)
        layout.addLayout(actions)

        self.pages.addWidget(page)

    def _build_cluster_page(self) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)

        # Profile controls live here (requested)
        profile_row = QHBoxLayout()
        profile_row.addWidget(QLabel("Profile"))
        profile_row.addWidget(self.profile_combo, 1)
        profile_row.addWidget(self.load_profile_button)
        profile_row.addWidget(self.save_profile_button)
        layout.addLayout(profile_row)

        basics = QGroupBox("Cluster Settings")
        basics_layout = QGridLayout(basics)
        basics_layout.setHorizontalSpacing(16)
        basics_layout.setVerticalSpacing(12)

        self.node_count_spin = QSpinBox()
        self.node_count_spin.setRange(1, 100)
        self.node_count_spin.valueChanged.connect(self._sync_node_count)
        self.node_count_spin.setMinimumHeight(36)

        self.ssh_user_edit = QLineEdit()
        self.ssh_user_edit.setMinimumHeight(36)

        self.ssh_key_edit = QLineEdit()
        self.ssh_key_edit.setMinimumHeight(36)

        key_button = QPushButton("Browse…")
        key_button.setMinimumHeight(36)
        key_button.clicked.connect(self._choose_ssh_key)
        self.network_mode_label = QLabel("NAT")
        self.network_name_edit = QLineEdit()
        self.network_cidr_edit = QLineEdit()
        self.ubuntu_image_source_edit = QLineEdit()
        self.libvirt_pool_path_edit = QLineEdit()

        for w in [
            self.network_name_edit,
            self.network_cidr_edit,
            self.ubuntu_image_source_edit,
            self.libvirt_pool_path_edit,
        ]:
            w.setMinimumHeight(36)

        basics_layout.addWidget(self._label_with_icon("Node Count", self._icon_hash()), 0, 0)
        basics_layout.addWidget(self.node_count_spin, 0, 1)
        basics_layout.addWidget(self._label_with_icon("SSH User", self._icon_user()), 1, 0)
        basics_layout.addWidget(self.ssh_user_edit, 1, 1)
        basics_layout.addWidget(self._label_with_icon("SSH Private Key", self._icon_key()), 2, 0)
        basics_layout.addWidget(self.ssh_key_edit, 2, 1)
        basics_layout.addWidget(key_button, 2, 2)
        basics_layout.addWidget(self._label_with_icon("Network Mode", self._icon_network()), 3, 0)
        basics_layout.addWidget(self.network_mode_label, 3, 1)
        basics_layout.addWidget(self._label_with_icon("Network Name", self._icon_tag()), 4, 0)
        basics_layout.addWidget(self.network_name_edit, 4, 1)
        basics_layout.addWidget(self._label_with_icon("Network CIDR", self._icon_globe()), 5, 0)
        basics_layout.addWidget(self.network_cidr_edit, 5, 1)
        basics_layout.addWidget(self._label_with_icon("Ubuntu Image Source", self._icon_link()), 6, 0)
        basics_layout.addWidget(self.ubuntu_image_source_edit, 6, 1)
        basics_layout.addWidget(self._label_with_icon("Libvirt Pool Path", self._icon_hdd()), 7, 0)
        basics_layout.addWidget(self.libvirt_pool_path_edit, 7, 1)

        self.node_table = NodeTable()
        layout.addWidget(basics)
        layout.addWidget(self.node_table, 1)
        self.pages.addWidget(page)

    def _build_playbook_page(self) -> None:
        page = QWidget()
        outer = QVBoxLayout(page)

        layout = QHBoxLayout()

        self.playbook_list = QListWidget()
        self.playbook_list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.playbook_list.currentRowChanged.connect(self._render_playbook_details)

        playbook_icon = self._icon_playbook()
        for playbook in self.scanned_playbooks:
            item = QListWidgetItem(playbook.relative_path)
            item.setIcon(playbook_icon)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Unchecked)
            self.playbook_list.addItem(item)

        details_box = QVBoxLayout()
        self.playbook_details = QLabel("Select a playbook to view details.")
        self.playbook_details.setWordWrap(True)

        order_buttons = QHBoxLayout()
        up = QPushButton("Move Up")
        down = QPushButton("Move Down")
        self.move_up_button = up
        self.move_down_button = down
        up.clicked.connect(lambda: self._move_playbook(-1))
        down.clicked.connect(lambda: self._move_playbook(1))
        order_buttons.addWidget(up)
        order_buttons.addWidget(down)
        order_buttons.addStretch(1)

        details_box.addWidget(self.playbook_details)
        details_box.addLayout(order_buttons)
        details_box.addStretch(1)

        layout.addWidget(self.playbook_list, 2)
        right = QWidget()
        right.setLayout(details_box)
        layout.addWidget(right, 3)

        outer.addLayout(layout, 1)
        self.pages.addWidget(page)

    def _build_target_page(self) -> None:
        page = QWidget()
        layout = QHBoxLayout(page)

        left = QVBoxLayout()
        self.assignment_list = QListWidget()
        self.assignment_list.currentRowChanged.connect(self._load_assignment_targets)
        left.addWidget(QLabel("Enabled Playbooks"))
        left.addWidget(self.assignment_list, 1)

        right = QVBoxLayout()
        right.addWidget(QLabel("Target Nodes / Groups"))
        self.target_list = QListWidget()
        self.target_list.itemChanged.connect(self._save_current_assignment_targets)
        right.addWidget(self.target_list, 1)

        helper = QLabel("Select one or more hostnames or groups. The app will pass them to ansible with --limit.")
        helper.setWordWrap(True)
        right.addWidget(helper)

        layout.addLayout(left, 2)
        layout.addLayout(right, 3)
        self.pages.addWidget(page)

    def _build_review_page(self) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)
        self.review_text = QPlainTextEdit()
        self.review_text.setReadOnly(True)
        self.review_text.setStyleSheet(
            "QPlainTextEdit { font-family: 'JetBrains Mono', 'Fira Code', 'DejaVu Sans Mono', monospace; "
            "color: #39ff14; }"
        )
        layout.addWidget(self.review_text)
        self.pages.addWidget(page)

    def _build_run_page(self) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)

        # Terraform controls
        tf_controls = QHBoxLayout()
        self.terraform_plan_button = QPushButton("Terraform Plan")
        self.terraform_apply_button = QPushButton("Terraform Apply")
        self.terraform_destroy_button = QPushButton("Terraform Destroy")

        self.terraform_plan_button.clicked.connect(lambda: self._reset_action_button(self.terraform_plan_button))
        self.terraform_apply_button.clicked.connect(lambda: self._reset_action_button(self.terraform_apply_button))
        self.terraform_destroy_button.clicked.connect(lambda: self._reset_action_button(self.terraform_destroy_button))
        # Destroy button uses KDE destructive action color
        self.terraform_destroy_button.setStyleSheet(
            "QPushButton { background-color: #da4453; color: white; padding: 4px 8px; border-radius: 3px; }"
            "QPushButton:hover { background-color: #c1384a; }"
            "QPushButton:pressed { background-color: #a82a40; }"
        )
        self.download_tfstate_button = QPushButton("Download tfstate")
        self.terraform_plan_button.clicked.connect(self.run_terraform_plan)
        self.terraform_apply_button.clicked.connect(self.run_terraform_apply)
        self.terraform_destroy_button.clicked.connect(self.run_terraform_destroy)
        self.download_tfstate_button.clicked.connect(self.download_tfstate)
        tf_controls.addWidget(QLabel("Terraform:"))
        tf_controls.addWidget(self.terraform_plan_button)
        tf_controls.addWidget(self.terraform_apply_button)
        tf_controls.addWidget(self.terraform_destroy_button)
        tf_controls.addWidget(self.download_tfstate_button)
        tf_controls.addStretch(1)

        # Ansible controls
        ansible_controls = QHBoxLayout()
        self.test_ssh_button = QPushButton("Setup Ansible")
        self.test_ssh_button.setEnabled(False)  # Enabled after Terraform Apply discovers VMs
        self.deploy_ansible_button = QPushButton("Deploy Ansible")
        self.deploy_ansible_button.setEnabled(False)
        self.test_ssh_button.clicked.connect(lambda: self._reset_action_button(self.test_ssh_button))
        self.deploy_ansible_button.clicked.connect(lambda: self._reset_action_button(self.deploy_ansible_button))
        self.test_ssh_button.clicked.connect(self.setup_ansible)
        self.deploy_ansible_button.clicked.connect(self.deploy_ansible_playbooks)
        ansible_controls.addWidget(QLabel("Ansible:"))
        ansible_controls.addWidget(self.test_ssh_button)
        ansible_controls.addWidget(self.deploy_ansible_button)
        ansible_controls.addStretch(1)

        # Playbook status list
        status_group = QGroupBox("Playbook Deployment Status")
        status_layout = QVBoxLayout(status_group)
        self.playbook_status_list = QListWidget()
        self.playbook_status_list.setMaximumHeight(120)
        status_layout.addWidget(self.playbook_status_list)
        self.ssh_status_label = QLabel("Setup Status: Not completed")
        self.ssh_status_label.setFont(QFont("Noto Sans", 9))
        status_layout.addWidget(self.ssh_status_label)

        self.run_summary = QLabel("No run started yet.")
        self.run_summary.setWordWrap(True)

        self.log_toggle = QToolButton()
        self.log_toggle.setText("Hide Logs")
        self.log_toggle.setCheckable(True)
        self.log_toggle.setChecked(True)
        self.log_toggle.toggled.connect(self._toggle_log_visibility)

        self.log_output = QPlainTextEdit()
        self.log_output.setReadOnly(True)
        self.log_output.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.log_output.setStyleSheet(
            "QPlainTextEdit { font-family: 'JetBrains Mono', 'Fira Code', 'DejaVu Sans Mono', monospace; "
            "color: #39ff14; }"
        )
        self.log_frame = QFrame()
        log_layout = QVBoxLayout(self.log_frame)
        log_layout.addWidget(self.log_toggle, 0, Qt.AlignLeft)
        log_layout.addWidget(self.log_output, 1)

        layout.addLayout(tf_controls)
        layout.addLayout(ansible_controls)
        layout.addWidget(status_group)
        layout.addWidget(self.run_summary)
        layout.addWidget(self.log_frame, 1)
        self.pages.addWidget(page)

    def refresh_profiles(self) -> None:
        current = self.profile_combo.currentText()
        self.profile_combo.clear()
        self.profile_combo.addItems(list_profiles(APP_ROOT))
        if current:
            index = self.profile_combo.findText(current)
            if index >= 0:
                self.profile_combo.setCurrentIndex(index)

    def save_current_profile(self) -> None:
        self._capture_state_from_widgets()
        name, accepted = QInputDialog.getText(self, "Save Profile", "Profile name")
        if not accepted or not name.strip():
            return
        save_profile(APP_ROOT, name.strip(), self.state)
        self.refresh_profiles()
        index = self.profile_combo.findText(name.strip())
        if index >= 0:
            self.profile_combo.setCurrentIndex(index)

    def load_selected_profile(self) -> None:
        profile_name = self.profile_combo.currentText().strip()
        if not profile_name:
            return
        self.state = load_profile(APP_ROOT, profile_name)
        self._refresh_from_state()
        QMessageBox.information(self, "Profile Loaded", f"Loaded profile '{profile_name}'.")

    def _refresh_from_state(self) -> None:
        self.node_count_spin.setValue(max(1, len(self.state.nodes)))
        self.node_table.load_nodes(self.state.nodes)
        self.ssh_user_edit.setText(self.state.ssh_user)
        self.ssh_key_edit.setText(self.state.ssh_private_key)
        self.network_name_edit.setText(self.state.network_name)
        self.network_cidr_edit.setText(self.state.network_cidr)
        self.ubuntu_image_source_edit.setText(self.state.ubuntu_image_source)
        self.libvirt_pool_path_edit.setText(self.state.libvirt_pool_path)
        self._sync_playbook_checks()
        self._refresh_assignment_list()
        self._render_review()

    def _sync_node_count(self) -> None:
        self.node_table.set_node_count(self.node_count_spin.value())

    def _choose_ssh_key(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(self, "Select SSH Private Key")
        if filename:
            self.ssh_key_edit.setText(filename)

    def _capture_state_from_widgets(self) -> None:
        nodes = self.node_table.nodes()
        current_assignments = {assignment.playbook_path: assignment for assignment in self.state.playbooks}
        assignments: list[PlaybookAssignment] = []
        for row in range(self.playbook_list.count()):
            item = self.playbook_list.item(row)
            existing = current_assignments.get(item.text(), PlaybookAssignment(item.text(), False, []))
            assignments.append(
                replace(
                    existing,
                    playbook_path=item.text(),
                    enabled=item.checkState() == Qt.Checked,
                )
            )
        self.state = AppState(
            ssh_user=self.ssh_user_edit.text().strip() or "david",
            ssh_private_key=self.ssh_key_edit.text().strip(),
            network_mode="nat",
            network_name=self.network_name_edit.text().strip() or "k8s-network",
            network_cidr=self.network_cidr_edit.text().strip() or "192.168.123.0/24",
            ubuntu_image_source=self.ubuntu_image_source_edit.text().strip() or "https://cloud-images.ubuntu.com/noble/current/noble-server-cloudimg-amd64.img",
            libvirt_pool_path=self.libvirt_pool_path_edit.text().strip() or "/var/lib/libvirt/images-k8s",
            terraform_root=str(getattr(self, "terraform_root", DEFAULT_TERRAFORM_ROOT)),
            playbooks_root=str(getattr(self, "playbooks_root", DEFAULT_PLAYBOOKS_ROOT)),
            nodes=nodes,
            playbooks=assignments,
        )

    def _sync_playbook_checks(self) -> None:
        enabled_map = {playbook.playbook_path: playbook for playbook in self.state.playbooks}
        self.playbook_list.clear()
        playbook_icon = self._icon_playbook()
        for playbook in self.scanned_playbooks:
            assignment = enabled_map.get(playbook.relative_path, PlaybookAssignment(playbook.relative_path))
            item = QListWidgetItem(playbook.relative_path)
            item.setIcon(playbook_icon)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if assignment.enabled else Qt.Unchecked)
            self.playbook_list.addItem(item)

    def _render_playbook_details(self, row: int) -> None:
        if row < 0 or row >= len(self.scanned_playbooks):
            self.playbook_details.setText("Select a playbook to view details.")
            return
        playbook = self.scanned_playbooks[row]
        tags = ", ".join(playbook.tags) if playbook.tags else "none"
        hosts = playbook.hosts_hint or "not declared in metadata"
        self.playbook_details.setText(
            f"<b>{playbook.display_name}</b><br>"
            f"Path: <code>{playbook.relative_path}</code><br>"
            f"Hosts hint: <code>{hosts}</code><br>"
            f"Tags: <code>{tags}</code>"
        )

    def _move_playbook(self, offset: int) -> None:
        row = self.playbook_list.currentRow()
        if row < 0:
            return
        next_row = row + offset
        if next_row < 0 or next_row >= self.playbook_list.count():
            return
        item = self.playbook_list.takeItem(row)
        self.playbook_list.insertItem(next_row, item)
        self.playbook_list.setCurrentRow(next_row)

    def _refresh_assignment_list(self) -> None:
        self._capture_state_from_widgets()
        self.assignment_list.clear()
        play_icon = self._icon_playbook()
        for assignment in self.state.playbooks:
            if assignment.enabled:
                item = QListWidgetItem(assignment.playbook_path)
                item.setIcon(play_icon)
                self.assignment_list.addItem(item)
        if self.assignment_list.count() > 0:
            self.assignment_list.setCurrentRow(0)
        else:
            self.target_list.clear()

    def _load_assignment_targets(self, row: int) -> None:
        self._capture_state_from_widgets()
        self.target_list.blockSignals(True)
        self.target_list.clear()
        if row < 0 or row >= self.assignment_list.count():
            self.target_list.blockSignals(False)
            return
        playbook_path = self.assignment_list.item(row).text()
        target_options = available_target_names(self.state)
        assignment = next(
            (assignment for assignment in self.state.playbooks if assignment.playbook_path == playbook_path),
            None,
        )
        selected_targets = set(assignment.targets if assignment else [])

        node_names = {node.name for node in self.state.nodes}
        host_icon = self._icon_host()
        group_icon = self._icon_group()

        for target in target_options:
            item = QListWidgetItem(target)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if target in selected_targets else Qt.Unchecked)
            item.setIcon(host_icon if target in node_names else group_icon)
            self.target_list.addItem(item)
        self.target_list.blockSignals(False)

    def _save_current_assignment_targets(self) -> None:
        row = self.assignment_list.currentRow()
        if row < 0:
            return
        playbook_path = self.assignment_list.item(row).text()
        selected = []
        for index in range(self.target_list.count()):
            item = self.target_list.item(index)
            if item.checkState() == Qt.Checked:
                selected.append(item.text())
        updated = []
        for assignment in self.state.playbooks:
            if assignment.playbook_path == playbook_path:
                updated.append(replace(assignment, targets=selected))
            else:
                updated.append(assignment)
        self.state = replace(self.state, playbooks=updated)
        self._render_review()

    def _render_review(self) -> None:
        try:
            self._capture_state_from_widgets()
            warnings = build_warning_messages(self.state)
            tfvars_path, materialized = write_tfvars(self.terraform_root, self.state)
            generated_dir(APP_ROOT)
            preview_lines = [
                f"terraform.tfvars.json: {tfvars_path}",
                "",
                "Nodes:",
            ]
            for node in materialized.nodes:
                preview_lines.append(
                    f"- {node.hostname} [{node.role}] CPU {node.cpu}, RAM {node.ram_mb} MB, Disk {node.disk_gb} GB, IP {node.ip_address}"
                )
            preview_lines.append("")
            preview_lines.append("Enabled playbooks in execution order:")
            enabled = [playbook for playbook in self.state.playbooks if playbook.enabled]
            if enabled:
                for playbook in enabled:
                    targets = ", ".join(playbook.targets) if playbook.targets else "(no targets selected)"
                    preview_lines.append(f"- {playbook.playbook_path} -> {targets}")
            else:
                preview_lines.append("- none")
            preview_lines.append("")
            if warnings:
                preview_lines.append("Warnings:")
                preview_lines.extend(f"- {warning}" for warning in warnings)
            else:
                preview_lines.append("Warnings: none")
            self.review_text.setPlainText("\n".join(preview_lines))
        except Exception as exc:
            self.review_text.setPlainText(f"Validation issue:\n{exc}")

    def _toggle_log_visibility(self, checked: bool) -> None:
        self.log_output.setVisible(checked)
        self.log_toggle.setText("Hide Logs" if checked else "Show Logs")

    def _apply_dark_theme(self) -> None:
        """Apply a dark, card-based theme with high contrast (white-on-black).

        Uses a QPalette baseline so dialogs inherit correct colors, then a stylesheet
        for the Termix-like look.
        """

        app = QApplication.instance()
        if app is not None:
            palette = QPalette()

            # Base colors
            window = QColor("#000000")
            card = QColor("#0b0b0b")
            border = QColor("#1f1f1f")
            text = QColor("#ffffff")
            muted = QColor("#cfcfcf")
            highlight = QColor("#3daee9")
            highlighted_text = QColor("#000000")

            palette.setColor(QPalette.Window, window)
            palette.setColor(QPalette.WindowText, text)
            palette.setColor(QPalette.Base, window)
            palette.setColor(QPalette.AlternateBase, card)
            palette.setColor(QPalette.Text, text)
            palette.setColor(QPalette.PlaceholderText, muted)
            palette.setColor(QPalette.Button, card)
            palette.setColor(QPalette.ButtonText, text)
            palette.setColor(QPalette.ToolTipBase, card)
            palette.setColor(QPalette.ToolTipText, text)
            palette.setColor(QPalette.Highlight, highlight)
            palette.setColor(QPalette.HighlightedText, highlighted_text)

            app.setPalette(palette)

        # Styling layer
        # Note: keep backgrounds mostly black; cards get a slight lift.
        stylesheet = """
            * {
                font-family: Inter, "Noto Sans", "DejaVu Sans";
                font-size: 11pt;
            }

            /* Make checkbox indicators obvious in lists */
            QListWidget::indicator {
                width: 16px;
                height: 16px;
                border: 1px solid #ffffff;
                border-radius: 4px;
                background: #000000;
            }
            QListWidget::indicator:checked {
                background: #3daee9;
                border: 1px solid #3daee9;
            }

            QMainWindow, QWidget, QDialog, QMessageBox {
                background-color: #000000;
                color: #ffffff;
            }

            QLabel {
                color: #ffffff;
            }

            QGroupBox {
                background-color: #0b0b0b;
                border: 1px solid #1f1f1f;
                border-radius: 12px;
                margin-top: 10px;
                padding: 10px;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 10px;
                padding: 0 6px 0 6px;
                color: #ffffff;
                font-weight: 600;
            }

            QLineEdit, QPlainTextEdit, QSpinBox, QComboBox {
                background-color: #000000;
                color: #ffffff;
                border: 1px solid #ffffff;
                border-radius: 10px;
                padding: 8px 10px;
                selection-background-color: #3daee9;
                selection-color: #000000;
            }
            QLineEdit:focus, QPlainTextEdit:focus, QSpinBox:focus, QComboBox:focus {
                border: 1px solid #3daee9;
            }

            QListWidget, QTableWidget {
                background-color: #000000;
                alternate-background-color: #0b0b0b;
                color: #ffffff;
                border: 1px solid #1f1f1f;
                border-radius: 12px;
            }
            QListWidget::item, QTableWidget::item {
                padding: 6px;
            }
            QListWidget::item:selected, QTableWidget::item:selected {
                background-color: #3daee9;
                color: #000000;
            }

            QHeaderView::section {
                background-color: #0b0b0b;
                color: #ffffff;
                padding: 8px;
                border: 1px solid #1f1f1f;
            }

            QPushButton {
                background-color: #0b0b0b;
                color: #ffffff;
                border: 1px solid #1f1f1f;
                border-radius: 12px;
                padding: 8px 14px;
                font-weight: 600;
            }
            QPushButton[result="ok"] {
                background-color: #27ae60;
                border: 1px solid #27ae60;
                color: #000000;
            }
            QPushButton[result="fail"] {
                background-color: #da4453;
                border: 1px solid #da4453;
                color: #000000;
            }
            QPushButton:hover {
                border-color: #3daee9;
            }
            QPushButton:pressed {
                background-color: #111111;
            }
            QPushButton:disabled {
                color: #7a7a7a;
                border-color: #141414;
            }

            QToolButton {
                background-color: transparent;
                color: #ffffff;
                border: 1px solid #1f1f1f;
                border-radius: 10px;
                padding: 6px 10px;
            }
            QToolButton:hover {
                border-color: #3daee9;
            }

            QFrame#Card {
                background-color: #0b0b0b;
                border: 1px solid #1f1f1f;
                border-radius: 12px;
            }
        """

        self.setStyleSheet(stylesheet)

    def _label_with_icon(self, text: str, icon) -> QWidget:
        w = QWidget()
        row = QHBoxLayout(w)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)

        icon_label = QLabel()
        icon_label.setPixmap(icon.pixmap(16, 16))
        icon_label.setFixedWidth(18)

        text_label = QLabel(text)
        row.addWidget(icon_label)
        row.addWidget(text_label)
        row.addStretch(1)
        return w

    def _icon_host(self):
        # computer icon
        return qta.icon("fa5s.desktop", color="#ffffff")

    def _icon_group(self):
        return qta.icon("fa5s.layer-group", color="#ffffff")

    def _icon_play(self):
        return qta.icon("fa5s.play", color="#ffffff")

    def _icon_close(self):
        return qta.icon("fa5s.times", color="#ffffff")

    def _icon_plan(self):
        return qta.icon("fa5s.clipboard-list", color="#ffffff")

    def _icon_apply(self):
        return qta.icon("fa5s.check", color="#ffffff")

    def _icon_destroy(self):
        return qta.icon("fa5s.trash", color="#ffffff")

    def _icon_download(self):
        return qta.icon("fa5s.download", color="#ffffff")

    def _icon_setup(self):
        return qta.icon("fa5s.tools", color="#ffffff")

    def _icon_deploy(self):
        return qta.icon("fa5s.rocket", color="#ffffff")

    def _icon_playbook(self):
        return qta.icon("fa5s.scroll", color="#ffffff")

    def _icon_user(self):
        return qta.icon("fa5s.user", color="#ffffff")

    def _icon_key(self):
        return qta.icon("fa5s.key", color="#ffffff")

    def _icon_network(self):
        return qta.icon("fa5s.project-diagram", color="#ffffff")

    def _icon_tag(self):
        return qta.icon("fa5s.tag", color="#ffffff")

    def _icon_globe(self):
        return qta.icon("fa5s.globe", color="#ffffff")

    def _icon_link(self):
        return qta.icon("fa5s.link", color="#ffffff")

    def _icon_hdd(self):
        return qta.icon("fa5s.hdd", color="#ffffff")

    def _icon_hash(self):
        return qta.icon("fa5s.hashtag", color="#ffffff")

    def _icon_folder(self):
        return qta.icon("fa5s.folder", color="#ffffff")

    def _icon_test(self):
        return qta.icon("fa5s.vial", color="#ffffff")

    def _icon_save(self):
        return qta.icon("fa5s.save", color="#39ff14")

    def _icon_load(self):
        return qta.icon("fa5s.folder-open", color="#ffd400")

    def _icon_up(self):
        return qta.icon("fa5s.arrow-up", color="#ffffff")

    def _icon_down(self):
        return qta.icon("fa5s.arrow-down", color="#ffffff")

    def _icon_refresh(self):
        return qta.icon("fa5s.sync-alt", color="#ffffff")

    def _apply_profile_icons(self) -> None:
        self.save_profile_button.setIcon(self._icon_save())
        self.load_profile_button.setIcon(self._icon_load())

    def _apply_page2_icons(self) -> None:
        # Move Up/Down buttons
        if hasattr(self, "move_up_button"):
            self.move_up_button.setIcon(self._icon_up())
        if hasattr(self, "move_down_button"):
            self.move_down_button.setIcon(self._icon_down())

    def _apply_roots_from_preflight(self) -> None:
        tf_root = Path(self.terraform_root_edit.text().strip() or str(DEFAULT_TERRAFORM_ROOT))
        pb_root = Path(self.playbooks_root_edit.text().strip() or str(DEFAULT_PLAYBOOKS_ROOT))

        self.terraform_root = tf_root
        self.playbooks_root = pb_root
        self.state = replace(
            self.state,
            terraform_root=str(tf_root),
            playbooks_root=str(pb_root),
        )

        # Re-scan playbooks and refresh UI/state assignments.
        self.scanned_playbooks = scan_playbooks(self.playbooks_root)
        self._sync_playbook_checks()
        self._refresh_assignment_list()
        self._render_review()

        self._run_preflight_checks()

    def _run_preflight_checks(self) -> None:
        tick = "✓"
        cross = "✗"

        def set_row(check: str, ok: bool, details: str) -> None:
            row = self.preflight_table.rowCount()
            self.preflight_table.insertRow(row)
            self.preflight_table.setItem(row, 0, QTableWidgetItem(check))
            status_item = QTableWidgetItem(tick if ok else cross)
            status_item.setForeground(QBrush(QColor("#27ae60")) if ok else QBrush(QColor("#da4453")))
            self.preflight_table.setItem(row, 1, status_item)
            self.preflight_table.setItem(row, 2, QTableWidgetItem(details))

        def which(name: str) -> str | None:
            return shutil.which(name)

        def run(cmd: list[str], timeout: int = 5) -> tuple[bool, str]:
            try:
                r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
            except FileNotFoundError:
                return False, "not found"
            except subprocess.TimeoutExpired:
                return False, "timeout"
            if r.returncode != 0:
                msg = (r.stderr or r.stdout or "failed").strip()
                return False, msg
            return True, (r.stdout or "ok").strip()

        def read_meminfo() -> tuple[str, str]:
            total_kb = None
            avail_kb = None
            try:
                with open("/proc/meminfo", "r", encoding="utf-8") as f:
                    for line in f:
                        if line.startswith("MemTotal:"):
                            total_kb = int(line.split()[1])
                        if line.startswith("MemAvailable:"):
                            avail_kb = int(line.split()[1])
            except Exception:
                return "unknown", "unknown"
            def fmt(kb: int | None) -> str:
                if kb is None:
                    return "unknown"
                gb = kb / 1024 / 1024
                return f"{gb:.1f} GiB"
            return fmt(total_kb), fmt(avail_kb)

        # Reset
        self.preflight_table.setRowCount(0)
        problems: list[str] = []

        # Tools
        required_tools = {
            "virsh": "Install libvirt client tools (virsh)",
            "terraform": "Install Terraform",
            "ansible": "Install Ansible",
            "ansible-playbook": "Install Ansible (ansible-playbook)",
            "mkisofs": "Install mkisofs (cdrtools)",
        }
        optional_tools = {
            "virt-manager": "Install virt-manager (optional GUI)",
            "lspci": "Install pciutils for GPU detection (optional)",
            "nvidia-smi": "Install NVIDIA drivers/tools (optional)",
            "qemu-system-x86_64": "Install QEMU system emulator (qemu-system-x86_64)",
        }

        required_ok = True
        for tool, hint in required_tools.items():
            path = which(tool)
            ok = path is not None
            required_ok = required_ok and ok
            set_row(f"Tool: {tool}", ok, path or hint)
            if not ok:
                problems.append(hint)

        for tool, hint in optional_tools.items():
            path = which(tool)
            ok = path is not None
            set_row(f"Tool: {tool} (optional)", ok, path or hint)

        # Libvirt connectivity + networks
        ok_ver, ver_out = run(["virsh", "-c", "qemu:///system", "version"], timeout=8) if which("virsh") else (False, "virsh missing")
        set_row("Libvirt: virsh version", ok_ver, ver_out.splitlines()[0] if ver_out else ver_out)
        if not ok_ver:
            required_ok = False
            problems.append("Check libvirt service permissions and qemu:///system access")

        ok_nets, nets_out = run(["virsh", "-c", "qemu:///system", "net-list", "--all"], timeout=8) if which("virsh") else (False, "virsh missing")
        if ok_nets:
            # show first few lines
            preview = " / ".join([line.strip() for line in nets_out.splitlines()[:4] if line.strip()])
            set_row("Libvirt: networks", True, preview or "ok")
        else:
            set_row("Libvirt: networks", False, nets_out)
            problems.append("Ensure at least one libvirt network exists and is accessible")

        # Host resources
        cpu = "unknown"
        cores = "unknown"
        try:
            ok_cpu, out = run(["lscpu"], timeout=5) if which("lscpu") else (False, "")
            if ok_cpu:
                model = None
                cpus = None
                for line in out.splitlines():
                    if line.startswith("Model name:"):
                        model = line.split(":", 1)[1].strip()
                    if line.startswith("CPU(s):"):
                        cpus = line.split(":", 1)[1].strip()
                cpu = model or "unknown"
                cores = cpus or "unknown"
        except Exception:
            pass
        set_row("Host: CPU", True, f"{cpu} / CPUs: {cores}")

        mem_total, mem_avail = read_meminfo()
        set_row("Host: RAM", True, f"Total {mem_total} / Available {mem_avail}")

        # Disk overview
        try:
            du = shutil.disk_usage(str(self.terraform_root))
            free_gb = du.free / 1024 / 1024 / 1024
            set_row("Host: Disk (terraform root)", True, f"Free {free_gb:.1f} GiB at {self.terraform_root}")
        except Exception as exc:
            set_row("Host: Disk (repo)", False, str(exc))

        # GPU best-effort
        gpu_details = "unknown"
        if which("lspci"):
            ok_gpu, out = run(["lspci"], timeout=5)
            if ok_gpu:
                lines = [l for l in out.splitlines() if "vga" in l.lower() or "3d" in l.lower()]
                gpu_details = "; ".join(lines[:3]) or "no GPU entries found"
                if any("nvidia" in l.lower() for l in lines) and which("nvidia-smi"):
                    ok_n, nout = run(["nvidia-smi"], timeout=5)
                    if ok_n:
                        gpu_details += " | nvidia-smi: " + (nout.splitlines()[0] if nout else "ok")
        set_row("Host: GPU", True, gpu_details)

        self.preflight_required_ok = required_ok
        if required_ok:
            self.preflight_hint.setText("All required checks passed. You can continue.")
            self.preflight_hint.setStyleSheet("color: #27ae60; font-weight: 600;")
        else:
            suggestions = "\n".join(f"- {p}" for p in sorted(set(problems)))
            self.preflight_hint.setText("Fix these before continuing:\n" + suggestions)
            self.preflight_hint.setStyleSheet("color: #da4453; font-weight: 600;")

        self._update_nav()

    def _reset_action_button(self, button: QPushButton) -> None:
        button.setProperty("result", "")
        button.style().unpolish(button)
        button.style().polish(button)

    def _set_action_button_result(self, button: QPushButton, success: bool) -> None:
        button.setProperty("result", "ok" if success else "fail")
        button.style().unpolish(button)
        button.style().polish(button)

    def _apply_run_page_icons(self) -> None:
        # Page 5 buttons: icon + text
        self.terraform_plan_button.setIcon(self._icon_plan())
        self.terraform_apply_button.setIcon(self._icon_apply())
        self.terraform_destroy_button.setIcon(self._icon_destroy())
        self.download_tfstate_button.setIcon(self._icon_download())
        self.test_ssh_button.setIcon(self._icon_setup())
        self.deploy_ansible_button.setIcon(self._icon_deploy())

    def go_previous(self) -> None:
        index = max(0, self.pages.currentIndex() - 1)
        self.pages.setCurrentIndex(index)
        self._update_nav()

    def go_next(self) -> None:
        # With preflight inserted at index 0, the previous special-case indices shift by +1.
        if self.pages.currentIndex() == 1:
            self._capture_state_from_widgets()
            self._render_review()
        elif self.pages.currentIndex() == 2:
            self._refresh_assignment_list()
        elif self.pages.currentIndex() == 3:
            self._render_review()
        index = min(self.pages.count() - 1, self.pages.currentIndex() + 1)
        self.pages.setCurrentIndex(index)
        self._update_nav()

    def _update_nav(self) -> None:
        index = self.pages.currentIndex()
        self.step_label.setText(self.page_titles[index])
        self.prev_button.setEnabled(index > 0)

        # Gate progression on preflight required checks.
        if index == 0:
            self.next_button.setEnabled(self.preflight_required_ok)
        else:
            self.next_button.setEnabled(index < self.pages.count() - 1)

    def _generated_inventory_path(self) -> Path:
        return generated_dir(APP_ROOT) / "inventory.current.yml"

    def write_config_only(self) -> None:
        try:
            self._capture_state_from_widgets()
            tfvars_path, _ = write_tfvars(REPO_ROOT, self.state)
            inventory_path, materialized = write_temp_inventory(self._generated_inventory_path(), self.state)
        except Exception as exc:
            QMessageBox.critical(self, "Config Error", str(exc))
            return
        nodes_text = "\n".join(f"- {node.hostname}: {node.ip_address}" for node in materialized.nodes)
        self.run_summary.setText(
            f"Wrote configuration files:\n- {tfvars_path}\n- {inventory_path}\n\nDerived hostnames/IPs:\n{nodes_text}"
        )
        self.pages.setCurrentIndex(4)
        self._update_nav()

    def run_pipeline(self) -> None:
        try:
            self._capture_state_from_widgets()
            if not self.state.ssh_private_key:
                raise ValueError("SSH private key is required.")
            tfvars_path, materialized = write_tfvars(REPO_ROOT, self.state)
            inventory_path, _ = write_temp_inventory(self._generated_inventory_path(), self.state)
            commands = build_command_queue(REPO_ROOT, inventory_path, self.state)
        except Exception as exc:
            QMessageBox.critical(self, "Run Error", str(exc))
            return

        self.log_output.clear()
        self.run_summary.setText(
            f"Running Terraform and Ansible.\nterraform.tfvars.json: {tfvars_path}\nTemporary inventory: {inventory_path}"
        )
        self.pages.setCurrentIndex(4)
        self._update_nav()
        self.runner = CommandRunner(commands, materialized.nodes)
        self.runner.command_started.connect(lambda command: self.log_output.appendPlainText(f"$ {command}"))
        self.runner.log_line.connect(self.log_output.appendPlainText)
        self.runner.all_finished.connect(self._handle_run_complete)
        self.runner.start()

    def _handle_run_complete(self, success: bool) -> None:
        # Used by Terraform Plan.
        self._set_action_button_result(self.terraform_plan_button, success)
        if success:
            self.run_summary.setText(self.run_summary.text() + "\n\nRun finished successfully.")
        else:
            self.run_summary.setText(self.run_summary.text() + "\n\nRun failed. Check logs.")

    def _discover_vm_ips(self) -> bool:
        """Discover VM IPs when Setup Ansible is clicked.

        Returns:
            True if VMs were discovered, False otherwise.
        """

        self.log_output.appendPlainText("")
        self.log_output.appendPlainText("Discovering VM IP addresses...")

        # Try virsh discovery first
        self.discovered_nodes = discover_vm_ips(self.state.network_name)

        # Fallback to tfstate if virsh discovery failed
        if not self.discovered_nodes:
            tfstate_path = self.terraform_root / "terraform.tfstate"
            self.discovered_nodes = discover_vm_ips_from_terraform(tfstate_path)

        if self.discovered_nodes:
            self.log_output.appendPlainText(f"✓ Discovered {len(self.discovered_nodes)} VMs:")
            for node in self.discovered_nodes:
                self.log_output.appendPlainText(f"  - {node.name}: {node.ip_address}")
            return True

        self.log_output.appendPlainText(
            "✗ Could not discover VM IPs. Verify VMs are running and have IP addresses."
        )
        return False

    def _show_run_page(self) -> None:
        self.pages.setCurrentIndex(self.pages.count() - 1)
        self._update_nav()

    def run_terraform_plan(self) -> None:
        if not check_mkisofs_available():
            QMessageBox.critical(
                self,
                "Missing Dependency",
                "mkisofs is not available in your PATH. \n\n"
                "Please install it using: pacman -S cdrtools\n\n"
                "Then restart the application."
            )
            return
        
        try:
            self._capture_state_from_widgets()
            tfvars_path, _ = write_tfvars(self.terraform_root, self.state)
        except Exception as exc:
            QMessageBox.critical(self, "Config Error", str(exc))
            return
        
        commands = build_terraform_init_plan(self.terraform_root)
        self.log_output.clear()
        self.run_summary.setText(
            f"Running Terraform Plan.\nterraform.tfvars.json: {tfvars_path}"
        )
        self._show_run_page()
        self.runner = CommandRunner(commands, [])
        self.runner.command_started.connect(lambda command: self.log_output.appendPlainText(f"$ {command}"))
        self.runner.log_line.connect(self.log_output.appendPlainText)
        self.runner.all_finished.connect(self._handle_run_complete)
        self.runner.start()

    def run_terraform_apply(self) -> None:
        if not check_mkisofs_available():
            QMessageBox.critical(
                self,
                "Missing Dependency",
                "mkisofs is not available in your PATH. \n\n"
                "Please install it using: pacman -S cdrtools\n\n"
                "Then restart the application."
            )
            return
        
        commands = build_terraform_apply(self.terraform_root)
        self.log_output.clear()
        self.run_summary.setText("Running Terraform Apply.")
        self._show_run_page()
        self.test_ssh_button.setEnabled(False)  # Disable until IPs are discovered
        self.runner = CommandRunner(commands, [])
        self.runner.command_started.connect(lambda command: self.log_output.appendPlainText(f"$ {command}"))
        self.runner.log_line.connect(self.log_output.appendPlainText)
        self.runner.all_finished.connect(self._handle_terraform_apply_complete)
        self.runner.start()

    def _handle_terraform_apply_complete(self, success: bool) -> None:
        self._set_action_button_result(self.terraform_apply_button, success)
        if success:
            self.run_summary.setText(self.run_summary.text() + "\n\nTerraform Apply completed successfully.")
            self.test_ssh_button.setEnabled(True)  # Enable Setup Ansible button
        else:
            self.run_summary.setText(self.run_summary.text() + "\n\nTerraform Apply failed. Check logs.")

    def setup_ansible(self) -> None:
        """Setup Ansible by discovering running VMs, validating QEMU guest agent, and generating inventory.ini."""

        self.log_output.clear()
        self.run_summary.setText("Discovering current systems...")

        if not self._discover_vm_ips():
            self._set_action_button_result(self.test_ssh_button, False)
            QMessageBox.warning(
                self,
                "No VMs Found",
                "Could not discover any VMs. Make sure:\n- Terraform Apply has completed\n- VMs are running\n- VMs have IP addresses assigned",
            )
            return

        if not self._show_current_systems_dialog(self.discovered_nodes):
            return

        test_results = self._run_guest_agent_tests_dialog(self.discovered_nodes)
        if test_results is None:
            self._set_action_button_result(self.test_ssh_button, False)
            return

        successful = [node for node in self.discovered_nodes if test_results.get(node.name, False)]
        if not successful:
            self._set_action_button_result(self.test_ssh_button, False)
            QMessageBox.warning(
                self,
                "No Successful Systems",
                "None of the systems passed the guest-agent checks. Fix the VM guest agent and retry.",
            )
            self.ssh_status_label.setText("Setup Status: ✗ No systems passed")
            self.ssh_status_label.setStyleSheet("color: #da4453; font-weight: bold;")
            self.deploy_ansible_button.setEnabled(False)
            self.ansible_ready_nodes = []
            self.ansible_inventory_ini_path = None
            return

        self.ansible_ready_nodes = successful
        inventory_path = self._write_libvirt_inventory_ini(successful)
        self.ansible_inventory_ini_path = inventory_path

        if not self._show_inventory_ini_dialog(inventory_path):
            self._set_action_button_result(self.test_ssh_button, False)
            return

        self._run_ansible_ping_dialog(inventory_path, successful)

        self._set_action_button_result(self.test_ssh_button, True)
        self.ssh_status_label.setText(f"Setup Status: ✓ Ready ({len(successful)} systems)")
        self.ssh_status_label.setStyleSheet("color: #27ae60; font-weight: bold;")
        self.deploy_ansible_button.setEnabled(True)
        self.run_summary.setText("Setup Ansible completed. You can now deploy playbooks.")

    def _show_current_systems_dialog(self, nodes: list[DiscoveredNode]) -> bool:
        dialog = QDialog(self)
        dialog.setWindowTitle("Current systems")
        dialog.resize(520, 320)

        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel("Discovered running systems (from libvirt):"))

        table = QTableWidget(0, 3)
        table.setHorizontalHeaderLabels(["ID", "Name", "IP"]) 
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setSelectionMode(QAbstractItemView.SingleSelection)

        for node in nodes:
            row = table.rowCount()
            table.insertRow(row)
            table.setItem(row, 0, QTableWidgetItem(str(getattr(node, "vm_id", ""))))
            table.setItem(row, 1, QTableWidgetItem(node.name))
            table.setItem(row, 2, QTableWidgetItem(node.ip_address))

        layout.addWidget(table, 1)

        buttons = QHBoxLayout()
        next_button = QPushButton("Next")
        cancel_button = QPushButton("Cancel")
        buttons.addStretch(1)
        buttons.addWidget(next_button)
        buttons.addWidget(cancel_button)
        layout.addLayout(buttons)

        accepted = {"ok": False}

        def on_next() -> None:
            accepted["ok"] = True
            dialog.accept()

        next_button.clicked.connect(on_next)
        cancel_button.clicked.connect(dialog.reject)

        dialog.exec()
        return accepted["ok"]

    def _virsh_qemu_agent(self, vm_name: str, execute: str) -> dict | None:
        payload = json.dumps({"execute": execute})
        try:
            result = subprocess.run(
                [
                    "virsh",
                    "-c",
                    "qemu:///system",
                    "qemu-agent-command",
                    vm_name,
                    payload,
                ],
                capture_output=True,
                text=True,
                timeout=8,
            )
        except (subprocess.TimeoutExpired, FileNotFoundError):
            return None

        if result.returncode != 0:
            return None

        try:
            data = json.loads(result.stdout.strip() or "{}")
        except json.JSONDecodeError:
            return None

        if not isinstance(data, dict):
            return None
        return data

    def _guest_info_fields(self, guest_info_payload: dict | None) -> list[tuple[str, str]]:
        if not guest_info_payload or "return" not in guest_info_payload:
            return [("status", "failed")]

        ret = guest_info_payload.get("return", {})
        version = str(ret.get("version", ""))
        supported = ret.get("supported_commands", [])

        enabled_names: list[str] = []
        disabled_names: list[str] = []
        if isinstance(supported, list):
            for item in supported:
                if not isinstance(item, dict):
                    continue
                name = str(item.get("name", ""))
                if not name:
                    continue
                if item.get("enabled") is True:
                    enabled_names.append(name)
                else:
                    disabled_names.append(name)

        return [
            ("status", "ok"),
            ("version", version),
            ("enabled commands", ", ".join(sorted(enabled_names)) or "(none)"),
            ("disabled commands", ", ".join(sorted(disabled_names)) or "(none)"),
        ]

    def _osinfo_fields(self, osinfo_payload: dict | None) -> list[tuple[str, str]]:
        if not osinfo_payload or "return" not in osinfo_payload:
            return [("status", "failed")]
        ret = osinfo_payload.get("return", {})
        if not isinstance(ret, dict):
            return [("status", "failed")]

        fields: list[tuple[str, str]] = [("status", "ok")]
        for key in sorted(ret.keys()):
            fields.append((str(key), str(ret.get(key, ""))))
        return fields

    def _run_guest_agent_tests_dialog(self, nodes: list[DiscoveredNode]) -> dict[str, bool] | None:
        """Run guest-agent tests and show UI with tick/cross + key/value details.

        Returns:
            Mapping vm_name -> success, or None if user cancelled.
        """

        dialog = QDialog(self)
        dialog.setWindowTitle("Guest agent checks")
        dialog.resize(980, 520)

        root = QVBoxLayout(dialog)
        root.addWidget(QLabel("Running guest-agent checks (guest-info + guest-get-osinfo)"))

        content = QHBoxLayout()

        table = QTableWidget(0, 4)
        table.setHorizontalHeaderLabels(["Name", "IP", "guest-info", "guest-get-osinfo"]) 
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectRows)
        table.setSelectionMode(QAbstractItemView.SingleSelection)

        details_box = QVBoxLayout()
        guest_info_group = QGroupBox("guest-info")
        guest_info_form = QFormLayout(guest_info_group)
        osinfo_group = QGroupBox("guest-get-osinfo")
        osinfo_form = QFormLayout(osinfo_group)
        details_box.addWidget(guest_info_group)
        details_box.addWidget(osinfo_group)
        details_box.addStretch(1)

        content.addWidget(table, 3)
        right = QWidget()
        right.setLayout(details_box)
        content.addWidget(right, 4)
        root.addLayout(content, 1)

        buttons = QHBoxLayout()
        retry_button = QPushButton("Test")
        retry_button.setIcon(self._icon_test())
        retry_note = QLabel("This may take several minutes")
        retry_note.setStyleSheet("color: #cfcfcf;")
        retry_countdown = QLabel("")
        retry_countdown.setStyleSheet("color: #8ab4f8; font-weight: 600;")
        retry_countdown.setVisible(False)
        next_button = QPushButton("Next")
        cancel_button = QPushButton("Cancel")
        buttons.addWidget(retry_button)
        buttons.addWidget(retry_note)
        buttons.addWidget(retry_countdown)
        buttons.addStretch(1)
        buttons.addWidget(next_button)
        buttons.addWidget(cancel_button)
        root.addLayout(buttons)

        results: dict[str, dict[str, object]] = {}
        success_map: dict[str, bool] = {}

        def set_form(form: QFormLayout, fields: list[tuple[str, str]]) -> None:
            while form.rowCount() > 0:
                form.removeRow(0)
            for key, value in fields:
                key_label = QLabel(f"{key}:")
                value_label = QLabel(value)
                value_label.setWordWrap(True)
                form.addRow(key_label, value_label)

        def run_tests() -> bool:
            table.setRowCount(0)
            results.clear()
            success_map.clear()

            all_ok = True

            for node in nodes:
                guest_info = self._virsh_qemu_agent(node.name, "guest-info")
                osinfo = self._virsh_qemu_agent(node.name, "guest-get-osinfo")

                guest_ok = bool(guest_info and isinstance(guest_info, dict) and "return" in guest_info)
                os_ok = bool(osinfo and isinstance(osinfo, dict) and "return" in osinfo)

                overall_ok = guest_ok and os_ok
                all_ok = all_ok and overall_ok
                success_map[node.name] = overall_ok

                results[node.name] = {
                    "guest_info": guest_info,
                    "osinfo": osinfo,
                }

                tick = "✓"
                cross = "✗"

                row = table.rowCount()
                table.insertRow(row)
                table.setItem(row, 0, QTableWidgetItem(node.name))
                table.setItem(row, 1, QTableWidgetItem(node.ip_address))
                guest_item = QTableWidgetItem(tick if guest_ok else cross)
                os_item = QTableWidgetItem(tick if os_ok else cross)

                good_brush = QBrush(QColor("#27ae60"))
                bad_brush = QBrush(QColor("#da4453"))
                guest_item.setForeground(good_brush if guest_ok else bad_brush)
                os_item.setForeground(good_brush if os_ok else bad_brush)

                table.setItem(row, 2, guest_item)
                table.setItem(row, 3, os_item)

            if table.rowCount() > 0:
                table.selectRow(0)

            next_button.setEnabled(all_ok)
            return all_ok

        def on_row_changed() -> None:
            row = table.currentRow()
            if row < 0:
                return
            name_item = table.item(row, 0)
            if name_item is None:
                return
            name = name_item.text()
            payloads = results.get(name, {})

            set_form(guest_info_form, self._guest_info_fields(payloads.get("guest_info")))
            set_form(osinfo_form, self._osinfo_fields(payloads.get("osinfo")))

        timer = QTimer(dialog)
        timer.setInterval(5000)

        countdown_timer = QTimer(dialog)
        countdown_timer.setInterval(1000)

        auto_retry = {"active": False, "remaining": 0}

        def stop_auto_retry() -> None:
            auto_retry["active"] = False
            auto_retry["remaining"] = 0
            timer.stop()
            countdown_timer.stop()
            retry_button.setText("Test")
            retry_countdown.setVisible(False)

        def start_auto_retry() -> None:
            auto_retry["active"] = True
            retry_button.setText("Stop")
            auto_retry["remaining"] = 5
            retry_countdown.setText("Next retry in 5s")
            retry_countdown.setVisible(True)
            countdown_timer.start()

        def tick_retry() -> None:
            all_ok = run_tests()
            if all_ok:
                stop_auto_retry()
                return
            auto_retry["remaining"] = 5
            retry_countdown.setText("Next retry in 5s")

        def on_retry_clicked() -> None:
            if auto_retry["active"]:
                stop_auto_retry()
                return
            # Immediate run, then keep retrying every 5s until success.
            start_auto_retry()
            tick_retry()
            if auto_retry["active"]:
                timer.start()

        table.currentCellChanged.connect(lambda *_: on_row_changed())
        def tick_countdown() -> None:
            if not auto_retry["active"]:
                retry_countdown.setVisible(False)
                return
            if auto_retry["remaining"] > 0:
                auto_retry["remaining"] -= 1
            retry_countdown.setText(f"Next retry in {auto_retry['remaining']}s")

        retry_button.clicked.connect(on_retry_clicked)
        timer.timeout.connect(tick_retry)
        countdown_timer.timeout.connect(tick_countdown)

        accepted = {"ok": False}

        def on_next() -> None:
            stop_auto_retry()
            accepted["ok"] = True
            dialog.accept()

        def on_cancel() -> None:
            stop_auto_retry()
            dialog.reject()

        next_button.clicked.connect(on_next)
        cancel_button.clicked.connect(on_cancel)

        next_button.setEnabled(False)
        run_tests()
        dialog.exec()
        if not accepted["ok"]:
            return None
        return success_map

    def _write_libvirt_inventory_ini(self, nodes: list[DiscoveredNode]) -> Path:
        """Write a minimal INI inventory for libvirt connection.

        We keep a single group ([build]) here. Some playbooks may target other host
        patterns (e.g. `hosts: rancher_nodes`). For those, the app generates a
        per-playbook inventory overlay at deploy time.
        """

        out_path = generated_dir(APP_ROOT) / "inventory.ini"
        lines: list[str] = ["[build]"]
        for node in nodes:
            lines.append(
                f"{node.name} ansible_connection=community.libvirt.libvirt_qemu ansible_libvirt_uri=qemu:///system"
            )
        out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return out_path

    def _show_inventory_ini_dialog(self, inventory_path: Path) -> bool:
        dialog = QDialog(self)
        dialog.setWindowTitle("Inventory (inventory.ini)")
        dialog.resize(780, 460)

        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel("This inventory.ini will be used by the app for future Ansible runs:"))

        text = QPlainTextEdit()
        text.setReadOnly(True)
        text.setStyleSheet(
            "QPlainTextEdit { font-family: 'JetBrains Mono', 'Fira Code', 'DejaVu Sans Mono', monospace; "
            "color: #39ff14; }"
        )
        try:
            text.setPlainText(inventory_path.read_text(encoding="utf-8"))
        except Exception as exc:
            text.setPlainText(f"Failed to read inventory.ini: {exc}")

        layout.addWidget(text, 1)

        action_label = QLabel("Run Ansible Ping Test")
        action_label.setStyleSheet("font-weight: 600;")

        next_btn = QPushButton("Next")
        next_btn.setIcon(self._icon_play())
        cancel_btn = QPushButton("Cancel")
        cancel_btn.setIcon(self._icon_close())

        accepted = {"ok": False}

        def on_next() -> None:
            accepted["ok"] = True
            dialog.accept()

        next_btn.clicked.connect(on_next)
        cancel_btn.clicked.connect(dialog.reject)

        button_row = QHBoxLayout()
        button_row.addWidget(action_label)
        button_row.addStretch(1)
        button_row.addWidget(next_btn)
        button_row.addWidget(cancel_btn)
        layout.addLayout(button_row)

        dialog.exec()
        return accepted["ok"]

    def _run_ansible_ping_dialog(self, inventory_path: Path, nodes: list[DiscoveredNode]) -> None:
        """Final setup stage: run `ansible -i inventory.ini -m ping <host>` for each host."""

        dialog = QDialog(self)
        dialog.setWindowTitle("Ansible connectivity checks")
        dialog.resize(780, 420)

        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel("Running Ansible ping checks for each discovered system."))

        example_label = QLabel(
            f"Command you can run in a terminal for a single host:\n"
            f"ansible -i {inventory_path} -m ping <vm name>"
        )
        example_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        example_label.setWordWrap(True)
        layout.addWidget(example_label)

        table = QTableWidget(0, 3)
        table.setHorizontalHeaderLabels(["Name", "IP", "Ping"]) 
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        layout.addWidget(table, 1)

        output = QTextEdit()
        output.setReadOnly(True)
        output.setMaximumHeight(140)
        output.setStyleSheet(
            "QTextEdit { font-family: 'JetBrains Mono', 'Fira Code', 'DejaVu Sans Mono', monospace; color: #ffffff; }"
        )
        layout.addWidget(output)

        def run_ping_checks() -> None:
            table.setRowCount(0)
            output.clear()
            tick = "✓"
            cross = "✗"

            for node in nodes:
                cmd = ["ansible", "-i", str(inventory_path), "-m", "ping", node.name]
                output.append(f"<span style='color:#8ab4f8'>$ {' '.join(cmd)}</span>")

                try:
                    result = subprocess.run(
                        cmd,
                        capture_output=True,
                        text=True,
                        timeout=20,
                    )
                except (subprocess.TimeoutExpired, FileNotFoundError) as exc:
                    rc = 1
                    stdout = ""
                    stderr = str(exc)
                else:
                    rc = result.returncode
                    stdout = result.stdout
                    stderr = result.stderr

                ok = rc == 0 and ("SUCCESS" in stdout or "SUCCESS" in stderr or "pong" in stdout)

                row = table.rowCount()
                table.insertRow(row)
                table.setItem(row, 0, QTableWidgetItem(node.name))
                table.setItem(row, 1, QTableWidgetItem(node.ip_address))
                ping_item = QTableWidgetItem(tick if ok else cross)
                ping_item.setForeground(QBrush(QColor("#27ae60")) if ok else QBrush(QColor("#da4453")))
                table.setItem(row, 2, ping_item)

                def emit(payload: str) -> None:
                    for line in payload.splitlines():
                        upper = line.upper()
                        if "SUCCESS" in upper or "PONG" in upper:
                            color = "#39ff14"
                        elif "WARNING" in upper:
                            color = "#b36bff"
                        elif "FAILED" in upper or "UNREACHABLE" in upper or "ERROR" in upper:
                            color = "#da4453"
                        else:
                            color = "#ffffff"
                        safe = (
                            line.replace("&", "&amp;")
                            .replace("<", "&lt;")
                            .replace(">", "&gt;")
                        )
                        output.append(f"<span style='color:{color}'>{safe}</span>")

                if stdout.strip():
                    emit(stdout.rstrip())
                if stderr.strip():
                    emit(stderr.rstrip())
                output.append("<br/>")

        run_ping_checks()

        ok_button = QPushButton("OK")
        ok_button.clicked.connect(dialog.accept)
        button_row = QHBoxLayout()
        button_row.addStretch(1)
        button_row.addWidget(ok_button)
        layout.addLayout(button_row)

        dialog.exec()

    def _expand_targets_to_hosts(self, targets: list[str]) -> list[str]:
        """Expand selected targets (hostnames or groups) into concrete hostnames."""

        hostnames = {node.name for node in self.state.nodes}
        result: set[str] = set()

        # Precompute group membership from state
        group_to_hosts: dict[str, set[str]] = {"all": set(hostnames)}
        for node in self.state.nodes:
            group_to_hosts.setdefault(node.name, set()).add(node.name)
            if node.role == "rancher":
                group_to_hosts.setdefault("rancher_nodes", set()).add(node.name)
            else:
                group_to_hosts.setdefault("k8s_nodes", set()).add(node.name)
                group_to_hosts.setdefault(ROLE_GROUPS.get(node.role, "generic_nodes"), set()).add(node.name)
            for extra in node.extra_groups:
                group_to_hosts.setdefault(extra, set()).add(node.name)

        for target in targets:
            if target in hostnames:
                result.add(target)
            elif target in group_to_hosts:
                result.update(group_to_hosts[target])

        return sorted(result)

    def _resolve_playbook_path(self, playbook_path: str) -> Path:
        p = Path(playbook_path)
        if p.is_absolute():
            return p

        # Prefer relative to playbooks root parent (so `playbooks/...` works)
        candidate = self.playbooks_root.parent / p
        if candidate.exists():
            return candidate

        # Fallback to terraform root
        return self.terraform_root / p

    def _playbook_host_patterns(self, playbook_path: str) -> set[str]:
        """Return all `hosts:` patterns used by plays in a playbook file."""

        full_path = self._resolve_playbook_path(playbook_path)
        if not full_path.exists():
            return set()

        try:
            payload = yaml.safe_load(full_path.read_text(encoding="utf-8"))
        except Exception:
            return set()

        patterns: set[str] = set()
        if isinstance(payload, list):
            for play in payload:
                if isinstance(play, dict) and "hosts" in play:
                    value = play.get("hosts")
                    if isinstance(value, str) and value.strip():
                        patterns.add(value.strip())
        elif isinstance(payload, dict) and "hosts" in payload:
            value = payload.get("hosts")
            if isinstance(value, str) and value.strip():
                patterns.add(value.strip())

        return patterns

    def _write_deploy_inventory_overlay(
        self,
        base_inventory_path: Path,
        *,
        hosts_pattern: str,
        limited_hosts: list[str],
    ) -> Path:
        """Create a per-deploy inventory that defines the playbook's hosts pattern.

        This keeps the persistent inventory as a single [build] group, while still
        allowing playbooks that use `hosts: <group>` to match.
        """

        overlay_path = generated_dir(APP_ROOT) / f"inventory.deploy.{hosts_pattern}.ini"
        base = base_inventory_path.read_text(encoding="utf-8")

        lines: list[str] = [base.rstrip(), "", f"[{hosts_pattern}]"]
        for host in limited_hosts:
            lines.append(host)

        overlay_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return overlay_path

    def deploy_ansible_playbooks(self) -> None:
        if self.ansible_inventory_ini_path is None:
            QMessageBox.warning(self, "Ansible Not Set Up", "Please run Setup Ansible first.")
            return

        try:
            self._capture_state_from_widgets()
            _, _ = write_tfvars(self.terraform_root, self.state)

            base_inventory_path = self.ansible_inventory_ini_path

            commands: list[CommandSpec] = []
            for assignment in self.state.playbooks:
                if not assignment.enabled:
                    continue

                # Expand limits to concrete hostnames
                limit_hosts = self._expand_targets_to_hosts(assignment.targets)
                limit_expr = ",".join(limit_hosts) if limit_hosts else ""

                # Ensure playbook host patterns exist in inventory (overlay if needed)
                inventory_path = base_inventory_path
                patterns = self._playbook_host_patterns(assignment.playbook_path)

                # If playbook targets a non-built-in group, define it to the limited hosts.
                # This is needed because Ansible matches play hosts BEFORE applying --limit.
                for pat in patterns:
                    if pat in {"all", "build"}:
                        continue
                    if limit_hosts:
                        inventory_path = self._write_deploy_inventory_overlay(
                            base_inventory_path,
                            hosts_pattern=pat,
                            limited_hosts=limit_hosts,
                        )
                        break

                play_path = self._resolve_playbook_path(assignment.playbook_path)
                args = ["-i", str(inventory_path), str(play_path)]
                if limit_expr:
                    args.extend(["--limit", limit_expr])

                commands.append(
                    CommandSpec(
                        program="ansible-playbook",
                        arguments=args,
                        workdir=self.playbooks_root.parent,
                    )
                )

        except Exception as exc:
            QMessageBox.critical(self, "Config Error", str(exc))
            return

        if not commands:
            QMessageBox.information(self, "No Playbooks", "No playbooks are enabled for deployment.")
            return

        # Populate playbook status list
        self.playbook_status_list.clear()
        enabled = [pb for pb in self.state.playbooks if pb.enabled]
        for assignment in enabled:
            item = QListWidgetItem(f"⏳ {assignment.playbook_path}")
            self.playbook_status_list.addItem(item)

        self.log_output.clear()
        self.run_summary.setText(f"Deploying {len(enabled)} playbooks...")
        self._show_run_page()
        self.runner = CommandRunner(commands, [])
        self.runner.command_started.connect(lambda command: self.log_output.appendPlainText(f"$ {command}"))
        self.runner.log_line.connect(self.log_output.appendPlainText)
        self.runner.all_finished.connect(self._handle_ansible_deploy_complete)
        self.runner.start()

    def _handle_ansible_deploy_complete(self, success: bool) -> None:
        self._set_action_button_result(self.deploy_ansible_button, success)
        if success:
            self.run_summary.setText(self.run_summary.text() + "\n\nAll playbooks deployed successfully!")
            # Update status icons to green
            for i in range(self.playbook_status_list.count()):
                item = self.playbook_status_list.item(i)
                text = item.text().replace("⏳", "✓").replace("⚠️", "✓").replace("✗", "✓")
                item.setText(text)
        else:
            self.run_summary.setText(self.run_summary.text() + "\n\nSome playbooks failed. Check logs.")

    def run_terraform_destroy(self) -> None:
        reply = QMessageBox.warning(
            self,
            "Confirm Terraform Destroy",
            "Are you sure you want to destroy all infrastructure?\n\n"
            "This will delete all VMs and resources created by Terraform.\n\n"
            "This action cannot be undone.",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No
        )
        if reply != QMessageBox.Yes:
            return

        # Second confirmation
        reply = QMessageBox.warning(
            self,
            "Final Confirmation",
            "Type 'destroy' below to confirm deletion:\n",
            QMessageBox.Ok | QMessageBox.Cancel,
            QMessageBox.Cancel
        )
        if reply != QMessageBox.Ok:
            return

        commands = [
            CommandSpec(
                program="terraform",
                arguments=[f"-chdir={self.terraform_root}", "destroy", "-auto-approve", "-var-file=terraform.tfvars.json"],
                workdir=self.terraform_root,
            )
        ]
        self.log_output.clear()
        self.run_summary.setText("Destroying infrastructure...")
        self._show_run_page()
        self.runner = CommandRunner(commands, [])
        self.runner.command_started.connect(lambda command: self.log_output.appendPlainText(f"$ {command}"))
        self.runner.log_line.connect(self.log_output.appendPlainText)
        self.runner.all_finished.connect(self._handle_destroy_complete)
        self.runner.start()

    def _handle_destroy_complete(self, success: bool) -> None:
        self._set_action_button_result(self.terraform_destroy_button, success)
        if success:
            self.run_summary.setText(self.run_summary.text() + "\n\nInfrastructure destroyed successfully.")
            self.ssh_connected = False
            self.ansible_inventory_ini_path = None
            self.ansible_ready_nodes = []
            self.ssh_status_label.setText("Setup Status: Not completed")
            self.ssh_status_label.setStyleSheet("color: #9b9c9e;")
            self.deploy_ansible_button.setEnabled(False)
        else:
            self.run_summary.setText(self.run_summary.text() + "\n\nDestroy failed. Check logs.")

    def download_tfstate(self) -> None:
        tfstate_path = self.terraform_root / "terraform.tfstate"
        if not tfstate_path.exists():
            QMessageBox.warning(self, "File Not Found", "terraform.tfstate not found. Have you run Terraform Apply?")
            return

        save_path, _ = QFileDialog.getSaveFileName(
            self,
            "Save terraform.tfstate",
            "terraform.tfstate",
            "Terraform State Files (*.tfstate)"
        )
        if not save_path:
            return

        try:
            import shutil
            shutil.copy(str(tfstate_path), save_path)
            QMessageBox.information(self, "Success", f"terraform.tfstate downloaded to:\n{save_path}")
        except Exception as exc:
            QMessageBox.critical(self, "Download Error", f"Failed to download tfstate:\n{str(exc)}")


def main() -> int:
    application = QApplication([])
    # Try to use KDE Plasma 6 Breeze style if available
    try:
        application.setStyle("org.kde.breeze")
    except Exception:
        # Fallback to Fusion if Breeze is not available
        application.setStyle("Fusion")
    window = LabWizardWindow()
    window.show()
    return application.exec()
