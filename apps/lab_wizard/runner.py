from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QProcess, QObject, Signal

from .generators import NodeRuntime
from .models import AppState, PlaybookAssignment


def check_mkisofs_available() -> bool:
    """Check if mkisofs is available in PATH."""
    return shutil.which("mkisofs") is not None


@dataclass
class CommandSpec:
    program: str
    arguments: list[str]
    workdir: Path

    def display(self) -> str:
        return " ".join([self.program, *self.arguments])


def _limit_expression(assignment: PlaybookAssignment) -> str:
    return ",".join(assignment.targets)


def build_terraform_init_plan(
    repo_root: Path,
) -> list[CommandSpec]:
    return [
        CommandSpec(
            program="terraform",
            arguments=[f"-chdir={repo_root}", "init"],
            workdir=repo_root,
        ),
        CommandSpec(
            program="terraform",
            arguments=[
                f"-chdir={repo_root}",
                "plan",
                "--out",
                "plan.out",
                "-var-file=terraform.tfvars.json",
            ],
            workdir=repo_root,
        ),
    ]


def build_terraform_apply(
    repo_root: Path,
) -> list[CommandSpec]:
    return [
        CommandSpec(
            program="terraform",
            arguments=[f"-chdir={repo_root}", "apply", "plan.out"],
            workdir=repo_root,
        ),
    ]


def build_ansible_playbooks(
    repo_root: Path,
    inventory_path: Path,
    state: AppState,
    *,
    use_ssh: bool = True,
) -> list[CommandSpec]:
    """Build only the ansible-playbook commands (no terraform).

    When use_ssh is False, we rely on inventory variables (e.g. libvirt connection plugin)
    and omit SSH-specific flags.
    """

    commands = []
    for assignment in state.playbooks:
        if not assignment.enabled:
            continue

        arguments = [
            "-i",
            str(inventory_path),
            assignment.playbook_path,
        ]

        if use_ssh:
            arguments.extend(
                [
                    "--private-key",
                    state.ssh_private_key,
                    "-u",
                    state.ssh_user,
                ]
            )

        if assignment.targets:
            arguments.extend(["--limit", _limit_expression(assignment)])

        commands.append(
            CommandSpec(
                program="ansible-playbook",
                arguments=arguments,
                workdir=repo_root,
            )
        )

    return commands


def build_ssh_test(
    inventory_path: Path,
    state: AppState,
) -> list[CommandSpec]:
    """Build SSH connectivity test command."""
    return [
        CommandSpec(
            program="ansible",
            arguments=[
                "-i",
                str(inventory_path),
                "all",
                "-m",
                "ping",
                "--private-key",
                state.ssh_private_key,
                "-u",
                state.ssh_user,
            ],
            workdir=Path("."),
        )
    ]


def build_command_queue(
    repo_root: Path,
    inventory_path: Path,
    state: AppState,
) -> list[CommandSpec]:
    commands = build_terraform_init_plan(repo_root) + build_terraform_apply(repo_root)
    commands.extend(build_ansible_playbooks(repo_root, inventory_path, state))
    return commands


_ANSI_RE = re.compile(r"\x1B\[[0-?]*[ -/]*[@-~]")


def _strip_ansi(value: str) -> str:
    return _ANSI_RE.sub("", value)


class CommandRunner(QObject):
    log_line = Signal(str)
    command_started = Signal(str)
    command_finished = Signal(int)
    all_finished = Signal(bool)

    def __init__(self, commands: list[CommandSpec], node_runtime: list[NodeRuntime]) -> None:
        super().__init__()
        self.commands = commands
        self.node_runtime = node_runtime
        self.index = -1
        self.process: QProcess | None = None

    def start(self) -> None:
        self.index = -1
        self._start_next()

    def _start_next(self) -> None:
        self.index += 1
        if self.index >= len(self.commands):
            self.log_line.emit("")
            self.log_line.emit("Run complete.")
            self.log_line.emit("Assigned hostnames and IPs:")
            for node in self.node_runtime:
                self.log_line.emit(f"  - {node.hostname}: {node.ip_address}")
            self.all_finished.emit(True)
            return

        command = self.commands[self.index]
        self.process = QProcess(self)
        env = self.process.processEnvironment()
        env.insert("ANSIBLE_HOST_KEY_CHECKING", "False")
        # Ensure /usr/bin is in PATH for mkisofs and other system tools
        current_path = env.value("PATH", "")
        if "/usr/bin" not in current_path:
            env.insert("PATH", f"/usr/bin:{current_path}")
        self.process.setProcessEnvironment(env)
        self.process.setWorkingDirectory(str(command.workdir))
        self.process.readyReadStandardOutput.connect(self._emit_stdout)
        self.process.readyReadStandardError.connect(self._emit_stderr)
        self.process.finished.connect(self._handle_finished)
        self.command_started.emit(command.display())
        self.process.start(command.program, command.arguments)

    def _emit_stdout(self) -> None:
        if self.process is None:
            return
        payload = bytes(self.process.readAllStandardOutput()).decode("utf-8", errors="replace")
        if payload:
            payload = _strip_ansi(payload)
            for line in payload.rstrip("\n").splitlines():
                self.log_line.emit(line)

    def _emit_stderr(self) -> None:
        if self.process is None:
            return
        payload = bytes(self.process.readAllStandardError()).decode("utf-8", errors="replace")
        if payload:
            payload = _strip_ansi(payload)
            for line in payload.rstrip("\n").splitlines():
                self.log_line.emit(line)

    def _handle_finished(self, exit_code: int, _exit_status: QProcess.ExitStatus) -> None:
        self.command_finished.emit(exit_code)
        if exit_code != 0:
            self.log_line.emit(f"Command failed with exit code {exit_code}.")
            self.all_finished.emit(False)
            return
        self._start_next()
