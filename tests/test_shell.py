from __future__ import annotations

import base64
import re

import pytest

from ft270.errors import FC270Error, ProtocolError, RemoteCommandError
from ft270.files import RemoteFileSystem
from ft270.safety import SafetyPolicy
from ft270.shell import RemoteShell, ShellResult, parse_version_text
from ft270.protocol import u32le


class FakeFileTransport:
    report_len = 2048

    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}
        self.current_path: str | None = None
        self.current_data = b""

    def _lookup(self, hidden: str) -> str:
        if hidden.startswith("../"):
            return "/" + hidden[3:]
        if hidden.startswith("/"):
            return hidden
        return "/dev/" + hidden

    def transact(self, packet: bytes | bytearray) -> bytes:
        if packet[2] != ord("F"):
            raise AssertionError("unexpected packet")
        if packet[3] == ord("i"):
            response = bytearray(2048)
            response[2] = ord("F")
            if packet[12] == 1:
                hidden = bytes(packet[24:]).split(b"\x00", 1)[0].decode()
                absolute = self._lookup(hidden)
                data = self.files.get(absolute)
                if data is None:
                    response[13] = 10
                else:
                    self.current_path = absolute
                    self.current_data = data
                    response[8:12] = len(data).to_bytes(4, "little")
                    response[13] = 8
            else:
                response[13] = 8
                self.current_path = None
            return bytes(response)
        if packet[3] == ord("d"):
            start = u32le(packet, 12)
            size = u32le(packet, 20)
            chunk = self.current_data[start:start + size]
            response = bytearray(24 + size)
            response[2] = ord("F")
            response[17] = 8
            response[24:24 + len(chunk)] = chunk
            return bytes(response)
        raise AssertionError("unexpected op")


class FakeShellEnv:
    def __init__(self) -> None:
        self.file_transport = FakeFileTransport()
        self.files = RemoteFileSystem(self.file_transport)
        self.commands: list[str] = []
        self.scripts: list[str] = []
        self.run_handler = None
        self.fail_stage = False
        self.fail_cleanup = False

    def transact(self, packet: bytes | bytearray) -> bytes:
        if packet[2] != ord("C"):
            raise AssertionError("unexpected packet type")
        raw = bytes(packet[12:]).split(b"\x00", 1)[0].decode()
        assert raw.startswith("to sys:(") and raw.endswith(")")
        command = raw[len("to sys:("):-1]
        self.commands.append(command)
        if self.fail_stage and command.startswith("echo"):
            raise ProtocolError("stage failed")
        if self.fail_cleanup and command.startswith("rm"):
            raise ProtocolError("cleanup failed")
        self.execute(command)
        return bytes(2048)

    def execute(self, command: str) -> None:
        if command.startswith("rm -f "):
            for path in command[len("rm -f "):].split():
                self.file_transport.files.pop(path, None)
            return
        if command.startswith("echo -n '") and ">>" in command:
            prefix, path = command.split(">>", 1)
            chunk = prefix[len("echo -n '"):]
            assert chunk.endswith("'")
            chunk = chunk[:-1]
            self.file_transport.files[path] = self.file_transport.files.get(path, b"") + chunk.encode()
            return
        if command.startswith("base64 -d "):
            source, destination = command[len("base64 -d "):].split(">", 1)
            decoded = base64.b64decode(self.file_transport.files[source.strip()].decode())
            self.file_transport.files[destination.strip()] = decoded
            return
        if command.startswith("chmod "):
            return
        if command == "reboot":
            return
        if command.startswith("sh "):
            script_path = command.split()[1]
            script = self.file_transport.files[script_path].decode()
            self.scripts.append(script)
            if self.run_handler is not None:
                stdout, stderr, code = self.run_handler(script)
                if stdout is not None:
                    self.file_transport.files["/dev/o"] = stdout.encode()
                self.file_transport.files["/dev/r"] = stderr.encode()
                self.file_transport.files["/dev/x"] = str(code).encode()
            elif "base64 -d /dev/d >" in script:
                match = re.search(r"base64 -d /dev/d > (.+?) && sync", script)
                if match:
                    destination = match.group(1).strip().strip("'")
                    destination = destination.replace("'\"'\"'", "'")
                    decoded = base64.b64decode(self.file_transport.files["/dev/d"].decode())
                    self.file_transport.files[destination] = decoded
                    self.file_transport.files["/dev/o"] = b""
                    self.file_transport.files["/dev/r"] = b""
                    self.file_transport.files["/dev/x"] = b"0"
            return
        raise AssertionError(f"unexpected command {command}")


def make_shell(**kwargs: object) -> tuple[RemoteShell, FakeShellEnv]:
    env = FakeShellEnv()
    policy = kwargs.pop("policy", SafetyPolicy(allow_shell=True))
    shell = RemoteShell(env, env.files, policy=policy, **kwargs)
    return shell, env


def test_init_and_version_text() -> None:
    shell, env = make_shell()
    assert shell.max_command_length == 31
    assert shell.report_len == 2048
    version = bytearray(2048)
    version[2] = ord("V")
    version[9:13] = (3).to_bytes(4, "little")
    version[13:16] = b"9.0"
    assert parse_version_text(bytes(version)) == "9.0"
    with pytest.raises(FC270Error):
        RemoteShell(env, env.files, policy=SafetyPolicy.read_only()).execute_short("x")


def test_command_length_and_short_execution() -> None:
    shell, env = make_shell()
    response = shell.execute_short("reboot")
    assert len(response) == 2048
    assert env.commands[-1] == "reboot"
    with pytest.raises(ValueError):
        shell._send_camera_command("x" * 32)
    with pytest.raises(ValueError):
        shell.execute_short("x" * 32)
    shell.max_command_length = 5
    with pytest.raises(ValueError):
        shell.execute_short("abcdef")
    shell.max_command_length = 31


def test_upload_script_and_cleanup_errors() -> None:
    shell, env = make_shell()
    assert shell.upload_script("echo hi\n", "/dev/e") == "/dev/e"
    assert env.file_transport.files["/dev/e"] == b"echo hi\n"
    assert env.commands[0] == "rm -f /dev/s"
    with pytest.raises(ValueError):
        shell.upload_script("x", "a" * 50)
    short_shell, short_env = make_shell(max_command_length=18)
    with pytest.raises(ValueError):
        short_shell.upload_script("abc")
    tiny_shell, _ = make_shell(max_command_length=5)
    with pytest.raises(ValueError):
        tiny_shell.upload_script("abc")
    with pytest.raises(ValueError):
        tiny_shell._stage_base64(b"abc")
    long_path_shell, long_path_env = make_shell(max_command_length=31)
    with pytest.raises(ValueError):
        long_path_shell.upload_script("x", "/dev/verylongscriptname")
    failing_env = FakeShellEnv()
    failing = RemoteShell(failing_env, failing_env.files, policy=SafetyPolicy(allow_shell=True))
    failing_env.fail_stage = True
    with pytest.raises(ProtocolError):
        failing.upload_script("abc")
    failing_env.fail_stage = False
    failing_env.fail_cleanup = True
    failing.cleanup()


def test_run_and_results() -> None:
    shell, env = make_shell()
    env.run_handler = lambda script: ("hello\n", "", 0)
    result = shell.run("echo hello")
    assert result.stdout == "hello\n"
    assert result.stderr == ""
    assert result.exit_code == 0
    assert result.ok
    assert "(\necho hello\n) >/dev/o 2>/dev/r\n" in env.scripts[-1]
    assert env.commands[-3:] == [
        "rm -f /dev/e /dev/s",
        "rm -f /dev/o /dev/r",
        "rm -f /dev/x /dev/i",
    ]
    env.run_handler = lambda script: ("", "bad", 2)
    failed = shell.run("false")
    assert failed.exit_code == 2
    assert not failed.ok
    with pytest.raises(RemoteCommandError):
        shell.run("false", check=True)
    with pytest.raises(ProtocolError):
        shell.run("   ")
    env.run_handler = lambda script: ("", "", "notint")
    with pytest.raises(ProtocolError):
        shell.run("true")
    env.run_handler = lambda script: ("ok", "", 0)
    stdin_result = shell.run("cat", stdin=b"input data")
    assert stdin_result.stdout == "ok"
    assert env.file_transport.files.get("/dev/i") is None
    assert env.fail_cleanup is False


def test_run_truncation_and_empty_outputs() -> None:
    shell, env = make_shell(max_output=3)
    env.run_handler = lambda script: ("abcdef", "uvwxyz", 0)
    result = shell.run("x")
    assert result.stdout == "abc"
    assert result.stderr == "uvw"
    assert result.stdout_truncated
    assert result.stderr_truncated
    shell2, env2 = make_shell()
    env2.run_handler = lambda script: ("", "", 0)
    env2.file_transport.files["/dev/x"] = b""

    orig_hash = env2.file_transport.files

    def handler(script: str) -> tuple[str | None, str, int]:
        return None, "", 0

    env2.run_handler = handler
    with pytest.raises(Exception):
        shell2.run("x")


def test_upload_file_and_md5sum() -> None:
    shell, env = make_shell()
    env.run_handler = None
    assert shell.upload_file("/data/test.bin", b"data") == "/data/test.bin"
    assert env.file_transport.files["/data/test.bin"] == b"data"
    with pytest.raises(ValueError):
        shell._upload_short_bytes("x" * 13, b"a")
    assert shell._stage_base64("text") is None
    env.run_handler = lambda script: ("", "failed", 1)
    with pytest.raises(RemoteCommandError):
        shell.upload_file("/data/test.bin", b"data")
    env.run_handler = lambda script: ("d41d8cd98f00b204e9800998ecf8427e  /data/x\n", "", 0)
    assert shell.md5sum("/data/x") == "d41d8cd98f00b204e9800998ecf8427e"
    env.run_handler = lambda script: ("nonsense\n", "", 0)
    with pytest.raises(ProtocolError):
        shell.md5sum("/data/x")
    env.run_handler = lambda script: ("zzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzz  /data/x\n", "", 0)
    with pytest.raises(ProtocolError):
        shell.md5sum("/data/x")


def test_interactive(monkeypatch: pytest.MonkeyPatch) -> None:
    shell, env = make_shell()
    env.run_handler = lambda script: ("out\n", "err\n", 0)
    inputs = iter(["", "echo hi", "exit"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(inputs))
    assert shell.interactive() == 1
    env.run_handler = lambda script: ("", "err", 1)
    inputs2 = iter(["bad", "quit"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(inputs2))
    assert shell.interactive() == 1
    outputs: list[str] = []
    env.run_handler = lambda script: ("", "", 0)

    def boom(script: str) -> tuple[str, str, int]:
        raise ProtocolError("run failed")

    env.run_handler = boom
    inputs3 = iter(["bad", "exit"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(inputs3))
    assert shell.interactive(output_fn=outputs.append) == 0
    assert any("error:" in line for line in outputs)
    def eof(prompt: str) -> str:
        raise EOFError

    assert shell.interactive(input_fn=eof) == 0
    monkeypatch.setattr(
        "builtins.input",
        lambda prompt: (_ for _ in ()).throw(KeyboardInterrupt()),
    )
    assert shell.interactive() == 0
