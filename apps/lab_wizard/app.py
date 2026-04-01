from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Iterable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QAbstractItemView,
    QComboBox,
    QFileDialog,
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
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .generators import (
    available_target_names,
    build_warning_messages,
    write_temp_inventory,
    write_tfvars,
)
from .models import AppState, NodeConfig, PlaybookAssignment
from .playbook_scanner import PlaybookInfo, scan_playbooks
from .runner import CommandRunner, build_command_queue
from .storage import generated_dir, list_profiles, load_profile, save_profile


REPO_ROOT = Path(__file__).resolve().parents[2]
APP_ROOT = Path(__file__).resolve().parents[1]
PLAYBOOKS_ROOT = REPO_ROOT / "playbooks"
ROLE_OPTIONS = ["master", "worker", "generic", "rancher"]


class NodeTable(QTableWidget):
    def __init__(self) -> None:
        super().__init__(0, 6)
        self.setHorizontalHeaderLabels(["Name", "Role", "CPU", "RAM (MB)", "Disk (GB)", "Extra Groups"])
        self.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)

    def set_node_count(self, count: int) -> None:
        while self.rowCount() < count:
            self._append_default_row()
        while self.rowCount() > count:
            self.removeRow(self.rowCount() - 1)

    def _append_default_row(self) -> None:
        row = self.rowCount()
        self.insertRow(row)

        name = QLineEdit(f"node{row + 1}")
        role = QComboBox()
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
        cpu.setRange(1, 64)
        cpu.setValue(4 if row == 3 else 2)

        ram = QSpinBox()
        ram.setRange(512, 262144)
        ram.setSingleStep(512)
        ram.setValue(8192 if row == 3 else 4096)

        disk = QSpinBox()
        disk.setRange(10, 4096)
        disk.setValue(120 if row == 3 else 80)

        extra_groups = QLineEdit()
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

        self.scanned_playbooks: list[PlaybookInfo] = scan_playbooks(PLAYBOOKS_ROOT)
        self.state = self._default_state()
        self.runner: CommandRunner | None = None

        self.profile_combo = QComboBox()
        self.refresh_profiles()
        save_profile_button = QPushButton("Save Profile")
        load_profile_button = QPushButton("Load Profile")
        save_profile_button.clicked.connect(self.save_current_profile)
        load_profile_button.clicked.connect(self.load_selected_profile)

        top_bar = QHBoxLayout()
        top_bar.addWidget(QLabel("Profile"))
        top_bar.addWidget(self.profile_combo, 1)
        top_bar.addWidget(load_profile_button)
        top_bar.addWidget(save_profile_button)

        self.pages = QStackedWidget()
        self.page_titles = [
            "1. Cluster",
            "2. Playbooks",
            "3. Target Mapping",
            "4. Review",
            "5. Run",
        ]

        self.step_label = QLabel()
        self.step_label.setStyleSheet("font-size: 18px; font-weight: 600;")

        self.prev_button = QPushButton("Back")
        self.next_button = QPushButton("Next")
        self.prev_button.clicked.connect(self.go_previous)
        self.next_button.clicked.connect(self.go_next)

        self._build_cluster_page()
        self._build_playbook_page()
        self._build_target_page()
        self._build_review_page()
        self._build_run_page()
        self._refresh_from_state()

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

    def _build_cluster_page(self) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)

        basics = QGroupBox("Cluster Settings")
        basics_layout = QGridLayout(basics)
        self.node_count_spin = QSpinBox()
        self.node_count_spin.setRange(1, 100)
        self.node_count_spin.valueChanged.connect(self._sync_node_count)
        self.ssh_user_edit = QLineEdit()
        self.ssh_key_edit = QLineEdit()
        key_button = QPushButton("Browse…")
        key_button.clicked.connect(self._choose_ssh_key)
        self.network_mode_label = QLabel("NAT")
        self.network_name_edit = QLineEdit()
        self.network_cidr_edit = QLineEdit()

        basics_layout.addWidget(QLabel("Node Count"), 0, 0)
        basics_layout.addWidget(self.node_count_spin, 0, 1)
        basics_layout.addWidget(QLabel("SSH User"), 1, 0)
        basics_layout.addWidget(self.ssh_user_edit, 1, 1)
        basics_layout.addWidget(QLabel("SSH Private Key"), 2, 0)
        basics_layout.addWidget(self.ssh_key_edit, 2, 1)
        basics_layout.addWidget(key_button, 2, 2)
        basics_layout.addWidget(QLabel("Network Mode"), 3, 0)
        basics_layout.addWidget(self.network_mode_label, 3, 1)
        basics_layout.addWidget(QLabel("Network Name"), 4, 0)
        basics_layout.addWidget(self.network_name_edit, 4, 1)
        basics_layout.addWidget(QLabel("Network CIDR"), 5, 0)
        basics_layout.addWidget(self.network_cidr_edit, 5, 1)

        self.node_table = NodeTable()
        layout.addWidget(basics)
        layout.addWidget(self.node_table, 1)
        self.pages.addWidget(page)

    def _build_playbook_page(self) -> None:
        page = QWidget()
        layout = QHBoxLayout(page)

        self.playbook_list = QListWidget()
        self.playbook_list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.playbook_list.currentRowChanged.connect(self._render_playbook_details)

        for playbook in self.scanned_playbooks:
            item = QListWidgetItem(playbook.relative_path)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Unchecked)
            self.playbook_list.addItem(item)

        details_box = QVBoxLayout()
        self.playbook_details = QLabel("Select a playbook to view details.")
        self.playbook_details.setWordWrap(True)

        order_buttons = QHBoxLayout()
        up = QPushButton("Move Up")
        down = QPushButton("Move Down")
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
        layout.addWidget(self.review_text)
        self.pages.addWidget(page)

    def _build_run_page(self) -> None:
        page = QWidget()
        layout = QVBoxLayout(page)

        controls = QHBoxLayout()
        self.write_config_button = QPushButton("Write Config Only")
        self.run_button = QPushButton("Run Terraform + Ansible")
        self.write_config_button.clicked.connect(self.write_config_only)
        self.run_button.clicked.connect(self.run_pipeline)
        controls.addWidget(self.write_config_button)
        controls.addWidget(self.run_button)
        controls.addStretch(1)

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
        self.log_frame = QFrame()
        log_layout = QVBoxLayout(self.log_frame)
        log_layout.addWidget(self.log_toggle, 0, Qt.AlignLeft)
        log_layout.addWidget(self.log_output, 1)

        layout.addLayout(controls)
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
            nodes=nodes,
            playbooks=assignments,
        )

    def _sync_playbook_checks(self) -> None:
        enabled_map = {playbook.playbook_path: playbook for playbook in self.state.playbooks}
        self.playbook_list.clear()
        for playbook in self.scanned_playbooks:
            assignment = enabled_map.get(playbook.relative_path, PlaybookAssignment(playbook.relative_path))
            item = QListWidgetItem(playbook.relative_path)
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
        for assignment in self.state.playbooks:
            if assignment.enabled:
                self.assignment_list.addItem(assignment.playbook_path)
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
        for target in target_options:
            item = QListWidgetItem(target)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if target in selected_targets else Qt.Unchecked)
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
            tfvars_path, materialized = write_tfvars(REPO_ROOT, self.state)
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

    def go_previous(self) -> None:
        index = max(0, self.pages.currentIndex() - 1)
        self.pages.setCurrentIndex(index)
        self._update_nav()

    def go_next(self) -> None:
        if self.pages.currentIndex() == 0:
            self._capture_state_from_widgets()
            self._render_review()
        elif self.pages.currentIndex() == 1:
            self._refresh_assignment_list()
        elif self.pages.currentIndex() == 2:
            self._render_review()
        index = min(self.pages.count() - 1, self.pages.currentIndex() + 1)
        self.pages.setCurrentIndex(index)
        self._update_nav()

    def _update_nav(self) -> None:
        index = self.pages.currentIndex()
        self.step_label.setText(self.page_titles[index])
        self.prev_button.setEnabled(index > 0)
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
        if success:
            self.run_summary.setText(self.run_summary.text() + "\n\nRun finished successfully.")
        else:
            self.run_summary.setText(self.run_summary.text() + "\n\nRun failed. Check logs.")


def main() -> int:
    application = QApplication([])
    window = LabWizardWindow()
    window.show()
    return application.exec()
