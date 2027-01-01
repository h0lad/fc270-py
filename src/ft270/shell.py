from __future__ import annotations

import base64
import shlex
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass

from .constants import (
    CAMERA_TEMP_EXIT,
    CAMERA_TEMP_FILES,
    CAMERA_TEMP_SCRIPT,
    CAMERA_TEMP_STAGE,
    CAMERA_TEMP_STDERR,
    CAMERA_TEMP_STDIN,
    CAMERA_TEMP_STDOUT,
    MAX_CAMERA_COMMAND_LENGTH,
)
from .errors import (
    FC270Error,
    ProtocolError,
    RemoteCommandError,
)
from .files import RemoteFileSystem
from .protocol import build_command_packet, parse_version_response
from .safety import Permission, SafetyPolicy

DATA_STAGE_PATH = "/dev/d"


@dataclass(frozen=True, slots=True)
class ShellResult:

    command: str
    stdout: str
    stderr: str
    exit_code: int
    stdout_truncated: bool = False
    stderr_truncated: bool = False

    @property
    def ok(self) -> bool:
        return self.exit_code == 0


class RemoteShell:

    def __init__(
        self,
        transport: object,
        files: RemoteFileSystem,
        *,
        policy: SafetyPolicy,
        max_command_length: int = MAX_CAMERA_COMMAND_LENGTH,
        max_output: int = 1024 * 1024,
    ) -> None:
        self.transport = transport
        self.files = files
        self.policy = policy
        self.report_len = int(getattr(transport, "report_len", 2048))
        self.max_command_length = int(max_command_length)
        self.max_output = int(max_output)

    def _require_shell(self, description: str) -> None:
        self.policy.guard(Permission.SHELL, description)

    def _send_camera_command(self, command: str) -> bytearray:
        if len(command) > self.max_command_length:
            raise ValueError(
                f"camera command too long ({len(command)} > {self.max_command_length}): "
                f"{command!r}"
            )
        packet = build_command_packet(self.report_len, command)
        transact = getattr(self.transport, "transact")
        return transact(packet)

    def execute_short(self, command: str) -> bytes:
        self._require_shell(f"short command {command!r}")
        response = self._send_camera_command(command)
        return bytes(response)

    def upload_script(self, content: str | bytes, remote_path: str = CAMERA_TEMP_SCRIPT) -> str:
        raw = content.encode("utf-8") if isinstance(content, str) else bytes(content)
        encoded = base64.b64encode(raw).decode("ascii")
        self._send_camera_command(f"rm -f {CAMERA_TEMP_STAGE}")
        prefix = f"echo -n ''>>{CAMERA_TEMP_STAGE}"
        chunk_size = self.max_command_length - len(prefix)
        if chunk_size < 1:
            raise ValueError("command budget is too small for script upload")
        for index in range(0, len(encoded), chunk_size):
            chunk = encoded[index:index + chunk_size]
            self._send_camera_command(f"echo -n '{chunk}'>>{CAMERA_TEMP_STAGE}")
        decode_command = f"base64 -d {CAMERA_TEMP_STAGE}>{remote_path}"
        if len(decode_command) > self.max_command_length:
            raise ValueError("remote script path is too long for the command channel")
        self._send_camera_command(decode_command)
        self._send_camera_command(f"chmod 755 {remote_path}")
        self._send_camera_command(f"rm -f {CAMERA_TEMP_STAGE}")
        return remote_path

    def _stage_base64(self, data: bytes | str, stage_path: str = DATA_STAGE_PATH) -> None:
        raw = data.encode("utf-8") if isinstance(data, str) else bytes(data)
        encoded = base64.b64encode(raw).decode("ascii")
        self._send_camera_command(f"rm -f {stage_path}")
        prefix = f"echo -n ''>>{stage_path}"
        chunk_size = self.max_command_length - len(prefix)
        if chunk_size < 1:
            raise ValueError("command budget is too small for data upload")
        for index in range(0, len(encoded), chunk_size):
            chunk = encoded[index:index + chunk_size]
            self._send_camera_command(f"echo -n '{chunk}'>>{stage_path}")

    def _upload_short_bytes(self, remote_path: str, data: bytes | str) -> None:
        if len(remote_path) > 12:
            raise ValueError("short remote path is required for direct upload")
        self._stage_base64(data)
        decode_command = f"base64 -d {DATA_STAGE_PATH}>{remote_path}"
        if len(decode_command) > self.max_command_length:
            raise ValueError("decode command exceeds the command channel limit")
        self._send_camera_command(decode_command)
        self._send_camera_command(f"rm -f {DATA_STAGE_PATH}")

    def _execute_script_unchecked(self, remote_path: str = CAMERA_TEMP_SCRIPT) -> None:
        command = f"sh {remote_path}"
        if len(command) > self.max_command_length:
            raise ValueError("script command exceeds the command channel limit")
        self._send_camera_command(command)

    def cleanup(self) -> None:
        for command in (
            "rm -f /dev/e /dev/s",
            "rm -f /dev/o /dev/r",
            "rm -f /dev/x /dev/i",
        ):
            with suppress(FC270Error, ValueError):
                self._send_camera_command(command)

    def run(
        self,
        command: str,
        *,
        stdin: bytes | str | None = None,
        check: bool = False,
    ) -> ShellResult:
        self._require_shell(f"command {command!r}")
        if not command.strip():
            raise ProtocolError("command must not be empty")
        stdin_redirect = ""
        if stdin is not None:
            self._upload_short_bytes(CAMERA_TEMP_STDIN, stdin)
            stdin_redirect = f" < {CAMERA_TEMP_STDIN}"
        script = (
            "#!/bin/sh\n"
            f"rm -f {CAMERA_TEMP_STDOUT} {CAMERA_TEMP_STDERR} {CAMERA_TEMP_EXIT}\n"
            "(\n"
            f"{command}\n"
            f"){stdin_redirect} >{CAMERA_TEMP_STDOUT} 2>{CAMERA_TEMP_STDERR}\n"
            f"echo $? >{CAMERA_TEMP_EXIT}\n"
        )
        try:
            self.upload_script(script, CAMERA_TEMP_SCRIPT)
            self._execute_script_unchecked(CAMERA_TEMP_SCRIPT)
            stdout_bytes, stdout_cut, _ = self.files.read_ex(
                CAMERA_TEMP_STDOUT,
                max_size=self.max_output,
                truncate=True,
            )
            stderr_bytes, stderr_cut, _ = self.files.read_ex(
                CAMERA_TEMP_STDERR,
                max_size=self.max_output,
                truncate=True,
            )
            exit_blob = self.files.read(CAMERA_TEMP_EXIT, max_size=64)
            try:
                exit_code = int(exit_blob.decode("ascii", "replace").strip() or "1")
            except ValueError as exc:
                raise ProtocolError(
                    f"could not parse remote exit code {exit_blob!r}"
                ) from exc
        finally:
            self.cleanup()
        result = ShellResult(
            command=command,
            stdout=stdout_bytes.decode("utf-8", "replace"),
            stderr=stderr_bytes.decode("utf-8", "replace"),
            exit_code=exit_code,
            stdout_truncated=stdout_cut,
            stderr_truncated=stderr_cut,
        )
        if check and exit_code != 0:
            raise RemoteCommandError(
                f"remote command exited with status {exit_code}: {command}",
                result=result,
            )
        return result

    def upload_file(self, remote_path: str, data: bytes | str) -> str:
        self._require_shell(f"write remote file {remote_path!r}")
        self._stage_base64(data)
        quoted = shlex.quote(remote_path)
        try:
            result = self.run(f"base64 -d {DATA_STAGE_PATH} > {quoted} && sync")
            if result.exit_code != 0:
                raise RemoteCommandError(
                    f"remote write failed with status {result.exit_code}: {result.stderr}",
                    result=result,
                )
        finally:
            with suppress(FC270Error, ValueError):
                self._send_camera_command(f"rm -f {DATA_STAGE_PATH}")
        return remote_path

    def md5sum(self, remote_path: str) -> str:
        result = self.run(f"md5sum {shlex.quote(remote_path)}", check=True)
        digest = result.stdout.strip().split()
        if not digest or len(digest[0]) != 32:
            raise ProtocolError(f"unexpected md5sum output: {result.stdout!r}")
        try:
            int(digest[0], 16)
        except ValueError as exc:
            raise ProtocolError(f"unexpected md5sum output: {result.stdout!r}") from exc
        return digest[0].lower()

    def interactive(
        self,
        *,
        input_fn: Callable[[str], str] | None = None,
        output_fn: Callable[[str], None] | None = None,
    ) -> int:
        self._require_shell("interactive remote shell")
        reader = input if input_fn is None else input_fn
        writer = print if output_fn is None else output_fn
        count = 0
        while True:
            try:
                line = reader("ft270> ")
            except (EOFError, KeyboardInterrupt):
                break
            command = line.strip()
            if not command:
                continue
            if command in {"exit", "quit"}:
                break
            try:
                result = self.run(command)
            except FC270Error as exc:
                writer(f"error: {exc}")
                continue
            count += 1
            if result.stdout:
                writer(result.stdout.rstrip("\n"))
            if result.stderr:
                writer(result.stderr.rstrip("\n"))
            if result.exit_code != 0:
                writer(f"[exit {result.exit_code}]")
        return count


def parse_version_text(response: bytes | bytearray) -> str:
    raw = parse_version_response(response)
    return raw.rstrip(b"\x00").decode("utf-8", "replace")
