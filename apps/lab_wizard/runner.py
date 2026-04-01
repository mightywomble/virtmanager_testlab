from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QProcess, QObject, Signal

from .generators import NodeRuntime
from .models import AppState, PlaybookAssignment


@dataclass
class CommandSpec:
    program: str
    arguments: list[str]
    workdir: Path

    def display(self) -> str:
        return " ".join([self.program, *self.arguments])


def _limit_expression(assignment: PlaybookAssignment) -> str:
    return ",".join(assignment.targets)


def build_command_queue(
    repo_root: Path,
    inventory_path: Path,
    state: AppState,
) -> list[CommandSpec]:
    commands = [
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
        CommandSpec(
            program="terraform",
            arguments=[f"-chdir={repo_root}", "apply", "plan.out"],
            workdir=repo_root,
        ),
    ]

    for assignment in state.playbooks:
        if not assignment.enabled:
            continue
        arguments = [
            "-i",
            str(inventory_path),
            assignment.playbook_path,
            "--private-key",
            state.ssh_private_key,
            "-u",
            state.ssh_user,
        ]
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
            for line in payload.rstrip("\n").splitlines():
                self.log_line.emit(line)

    def _emit_stderr(self) -> None:
        if self.process is None:
            return
        payload = bytes(self.process.readAllStandardError()).decode("utf-8", errors="replace")
        if payload:
            for line in payload.rstrip("\n").splitlines():
                self.log_line.emit(line)

    def _handle_finished(self, exit_code: int, _exit_status: QProcess.ExitStatus) -> None:
        self.command_finished.emit(exit_code)
        if exit_code != 0:
            self.log_line.emit(f"Command failed with exit code {exit_code}.")
            self.all_finished.emit(False)
            return
        self._start_next()
