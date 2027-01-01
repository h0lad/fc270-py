from __future__ import annotations

import hashlib
import socket
import threading
from types import SimpleNamespace

import pytest

import ft270.proxy as proxy_module
from ft270.errors import (
    FC270Error,
    InvalidConfigError,
    ProxyError,
    ReadOnlyModeError,
)
from ft270.proxy import (
    AUTOFRAME_NOTIFY_PORTS,
    AUTOFOCUS_MAX_COMMAND_ID,
    AUTOFOCUS_MAX_PAYLOAD,
    AUTOFOCUS_REPLY_PORT,
    AUTOFOCUS_REQUEST_MAGICS,
    AUTOFOCUS_RESPONSE_MAGICS,
    AUTOFOCUS_UDP_PORT,
    AUTOFOCUS_POSITION_FILE,
    AUTOFOCUS_VERSION_FILE,
    HELPER_LOCAL_PATH,
    HELPER_REMOTE_PATH,
    MAX_PROXY_PAYLOAD,
    MAX_PROXY_TIMEOUT_MS,
    PERSON_TRACK_DETECT_PORT,
    PERSON_TRACK_REMOTE_PORT,
    VISCA_PAN_TILT_STOP,
    VISCA_PORT,
    VISCA_UDP_PORTS,
    VISCA_ZOOM_STOP,
    AutofocusFrame,
    ProxyHelperStatus,
    ProxyMapping,
    UdpProxyServer,
    UdpReply,
    UdpTunnel,
    ViscaReply,
    build_autofocus_frame,
    build_visca_command,
    parse_autofocus_frame,
    parse_proxy_mapping,
    parse_visca_reply,
)
from ft270.safety import SafetyPolicy
from ft270.shell import ShellResult

LOCAL_MD5 = hashlib.md5(HELPER_LOCAL_PATH.read_bytes()).hexdigest()
OTHER_MD5 = "0" * 32


class FakeShell:

    def __init__(
        self,
        *,
        md5_sequence: list[str] | None = None,
        run_outputs: list[str] | None = None,
        admin_exit_code: int = 0,
    ) -> None:
        self.md5_sequence = None if md5_sequence is None else list(md5_sequence)
        self.run_outputs = list(run_outputs or [])
        self.admin_exit_code = admin_exit_code
        self.run_calls: list[tuple[str, bool]] = []
        self.uploads: list[tuple[str, bytes]] = []

    def run(self, command: str, *, check: bool = False) -> ShellResult:
        self.run_calls.append((command, check))
        if "md5sum" in command:
            if self.md5_sequence is None:
                stdout = f"{LOCAL_MD5}  {HELPER_REMOTE_PATH}"
            else:
                stdout = self.md5_sequence.pop(0) if self.md5_sequence else ""
        elif command.startswith("chmod ") or command.startswith("rm -f "):
            stdout = ""
        else:
            stdout = self.run_outputs.pop(0) if self.run_outputs else ""
        return ShellResult(
            command=command,
            stdout=stdout,
            stderr="",
            exit_code=self.admin_exit_code,
        )

    def upload_file(self, path: str, data: bytes) -> str:
        self.uploads.append((path, data))
        return path


class FakeTunnel:

    def __init__(self, *, reply: UdpReply | None = None) -> None:
        self.reply = reply
        self.calls: list[tuple[int, bytes, int, int]] = []

    def request(
        self,
        camera_port: int,
        payload: bytes,
        *,
        bind_port: int = 0,
        timeout_ms: int = 500,
    ) -> UdpReply | None:
        self.calls.append((camera_port, bytes(payload), bind_port, timeout_ms))
        return self.reply


class FakeUdpSocket:

    def __init__(
        self,
        family: int,
        kind: int,
        *,
        actual_port: int,
        incoming: list[tuple[bytes, tuple[str, int]]] | None = None,
        bind_error: Exception | None = None,
    ) -> None:
        self.family = family
        self.kind = kind
        self.actual_port = actual_port
        self.incoming = list(incoming or [])
        self.bind_error = bind_error
        self.bind_args: tuple[str, int] | None = None
        self.sent: list[tuple[bytes, tuple[str, int]]] = []
        self.closed = False

    def bind(self, address: tuple[str, int]) -> None:
        self.bind_args = address
        if self.bind_error is not None:
            raise self.bind_error

    def getsockname(self) -> tuple[str, int]:
        return ("127.0.0.1", self.actual_port)

    def recvfrom(self, size: int) -> tuple[bytes, tuple[str, int]]:
        return self.incoming.pop(0)

    def sendto(self, data: bytes, address: tuple[str, int]) -> None:
        self.sent.append((data, address))

    def close(self) -> None:
        self.closed = True


def make_tunnel(
    *,
    md5_sequence: list[str] | None = None,
    run_outputs: list[str] | None = None,
    allow_shell: bool = True,
    admin_exit_code: int = 0,
) -> tuple[UdpTunnel, FakeShell, SafetyPolicy]:
    shell = FakeShell(
        md5_sequence=md5_sequence,
        run_outputs=run_outputs,
        admin_exit_code=admin_exit_code,
    )
    policy = SafetyPolicy(allow_shell=allow_shell)
    return UdpTunnel(shell, policy), shell, policy


def test_proxy_constants_and_dataclasses() -> None:
    assert issubclass(ProxyError, FC270Error)
    assert str(ProxyError("helper failed")) == "helper failed"
    assert HELPER_REMOTE_PATH == "/tmp/ft270_udp_helper"
    assert HELPER_LOCAL_PATH.is_file()
    assert MAX_PROXY_PAYLOAD == 512
    assert MAX_PROXY_TIMEOUT_MS == 1500
    assert AUTOFOCUS_UDP_PORT == 6789
    assert AUTOFOCUS_REPLY_PORT == 7000
    assert AUTOFOCUS_REQUEST_MAGICS == (b"W", b"w")
    assert AUTOFOCUS_RESPONSE_MAGICS == (b"R", b"r")
    assert AUTOFOCUS_MAX_COMMAND_ID == 15
    assert AUTOFOCUS_MAX_PAYLOAD == 18
    assert VISCA_UDP_PORTS == (11888, 1259)
    assert VISCA_PORT == 1259
    assert VISCA_PAN_TILT_STOP == bytes.fromhex("8101060103030303ff")
    assert VISCA_ZOOM_STOP == bytes.fromhex("8101040700ff")
    assert AUTOFOCUS_VERSION_FILE == "/dev/af_version_file"
    assert AUTOFOCUS_POSITION_FILE == "/dev/sm_af_zoom_focus_value"
    assert AUTOFRAME_NOTIFY_PORTS == (12888, 13888)
    assert PERSON_TRACK_DETECT_PORT == 11666
    assert PERSON_TRACK_REMOTE_PORT == 11920

    reply = UdpReply(source_port=7000, data=b"\x01\x02")
    assert reply == UdpReply(7000, b"\x01\x02")
    status = ProxyHelperStatus(
        remote_path=HELPER_REMOTE_PATH,
        local_md5=LOCAL_MD5,
        remote_md5=LOCAL_MD5,
        installed=True,
    )
    assert status.installed is True
    assert status.remote_path == HELPER_REMOTE_PATH

    frame = AutofocusFrame(magic=b"W", command_id=3, payload=b"abc")
    assert frame.encode() == b"W\x03abc"
    assert frame.is_request is True
    assert AutofocusFrame(magic=b"R", command_id=3, payload=b"").is_request is False

    ok = ViscaReply(raw=b"\x90\x50\xff")
    assert ok == ViscaReply(b"\x90\x50\xff")
    assert ok.payload == b"\x50"
    assert ok.is_error is False
    assert ok.error_code is None
    error = ViscaReply(raw=b"\x90\x60\x02\xff")
    assert error.payload == b"\x60\x02"
    assert error.is_error is True
    assert error.error_code == 2
    error_without_code = ViscaReply(raw=b"\x90\x60\xff")
    assert error_without_code.is_error is True
    assert error_without_code.error_code is None


def test_build_visca_command_and_validation() -> None:
    assert build_visca_command(b"\x00\x01") == b"\x81\x00\x01\xff"
    assert build_visca_command(bytearray(b"\x04\x07\x00"), address=7) == (
        b"\x87\x04\x07\x00\xff"
    )
    assert build_visca_command(b"\x01", address=1) == b"\x81\x01\xff"
    assert build_visca_command(VISCA_PAN_TILT_STOP[1:-1]) == VISCA_PAN_TILT_STOP
    assert build_visca_command(VISCA_ZOOM_STOP[1:-1]) == VISCA_ZOOM_STOP

    for address in (0, -1, 8):
        with pytest.raises(InvalidConfigError, match="VISCA address must be 1..7"):
            build_visca_command(b"\x00\x01", address=address)
    with pytest.raises(InvalidConfigError, match="VISCA payload must not be empty"):
        build_visca_command(b"")
    with pytest.raises(InvalidConfigError, match="VISCA payload must not contain 0xFF"):
        build_visca_command(b"\x01\xff\x02")


def test_parse_visca_reply_valid_and_errors() -> None:
    ok = parse_visca_reply(b"\x90\x50\xff")
    assert ok == ViscaReply(b"\x90\x50\xff")
    assert ok.payload == b"\x50"
    assert ok.is_error is False
    error = parse_visca_reply(bytearray(b"\x90\x60\x02\xff"))
    assert error.is_error is True
    assert error.error_code == 2

    for data in (b"", b"\x90", b"\x90\xff", b"\x90\x50\x00", b"\x90\x50\x00\x01"):
        with pytest.raises(InvalidConfigError, match="invalid VISCA reply framing"):
            parse_visca_reply(data)
    with pytest.raises(InvalidConfigError, match="invalid VISCA reply header"):
        parse_visca_reply(b"\x10\x50\xff")


def test_build_autofocus_frame_magics_padding_and_validation() -> None:
    frame = build_autofocus_frame(3, bytearray(b"abc"))
    assert frame == b"W\x03abc" + b"\x00" * (AUTOFOCUS_MAX_PAYLOAD - 3)
    assert len(frame) == 2 + AUTOFOCUS_MAX_PAYLOAD
    assert build_autofocus_frame(15, b"x" * 18, magic="w") == (
        b"w\x0f" + b"x" * 18
    )
    assert build_autofocus_frame(0, b"", magic="R").startswith(b"R\x00")
    assert build_autofocus_frame(1, b"", magic=bytearray(b"r")).startswith(b"r\x01")

    with pytest.raises(InvalidConfigError, match="one byte"):
        build_autofocus_frame(1, magic=b"")
    with pytest.raises(InvalidConfigError, match="one byte"):
        build_autofocus_frame(1, magic="WR")
    with pytest.raises(InvalidConfigError, match="invalid autofocus magic"):
        build_autofocus_frame(1, magic=b"X")
    with pytest.raises(InvalidConfigError, match="command id"):
        build_autofocus_frame(-1)
    with pytest.raises(InvalidConfigError, match="command id"):
        build_autofocus_frame(16)
    with pytest.raises(InvalidConfigError, match="payload exceeds"):
        build_autofocus_frame(1, b"x" * (AUTOFOCUS_MAX_PAYLOAD + 1))


def test_parse_autofocus_frame_valid_and_errors() -> None:
    request = parse_autofocus_frame(b"W\x05hello")
    assert request.magic == b"W"
    assert request.command_id == 5
    assert request.payload == b"hello"
    assert request.is_request is True

    response = parse_autofocus_frame(bytearray(b"r\x0f" + b"z" * 18))
    assert response.magic == b"r"
    assert response.command_id == 15
    assert response.payload == b"z" * 18
    assert response.is_request is False

    with pytest.raises(InvalidConfigError, match="shorter than two bytes"):
        parse_autofocus_frame(b"")
    with pytest.raises(InvalidConfigError, match="shorter than two bytes"):
        parse_autofocus_frame(b"W")
    with pytest.raises(InvalidConfigError, match="invalid autofocus magic"):
        parse_autofocus_frame(b"Z\x01")
    with pytest.raises(InvalidConfigError, match="exceeds 15"):
        parse_autofocus_frame(b"W\x10")
    with pytest.raises(InvalidConfigError, match="payload exceeds"):
        parse_autofocus_frame(b"W\x00" + b"x" * 19)


def test_validate_port_and_parse_proxy_mapping() -> None:
    assert parse_proxy_mapping("6789:6789") == ProxyMapping(6789, 6789, 0)
    assert parse_proxy_mapping("9000:11888:7000") == ProxyMapping(
        9000, 11888, 7000
    )
    assert parse_proxy_mapping("1:65535:0") == ProxyMapping(1, 65535, 0)

    for text in ("", "1234", "1:2:3:4"):
        with pytest.raises(InvalidConfigError, match="expected host:camera"):
            parse_proxy_mapping(text)
    for text in ("abc:1234", "1234:xyz", "1234:5678:xyz"):
        with pytest.raises(InvalidConfigError, match="invalid proxy mapping"):
            parse_proxy_mapping(text)
    for text in ("0:1234", "1234:0", "65536:1234", "1234:65536", "1234:5678:65536"):
        with pytest.raises(InvalidConfigError, match="UDP port out of range"):
            parse_proxy_mapping(text)

    with pytest.raises(InvalidConfigError, match="UDP port out of range"):
        proxy_module._validate_port(-1)
    with pytest.raises(InvalidConfigError, match="UDP port out of range"):
        proxy_module._validate_port(0)
    with pytest.raises(InvalidConfigError, match="UDP port out of range"):
        proxy_module._validate_port(65536)
    with pytest.raises(InvalidConfigError, match="UDP port out of range"):
        proxy_module._validate_port(-1, allow_zero=True)
    assert proxy_module._validate_port(0, allow_zero=True) == 0
    assert proxy_module._validate_port(65535, allow_zero=True) == 65535


def test_local_md5_and_require_shell_policy() -> None:
    tunnel, _, policy = make_tunnel(allow_shell=False)
    assert tunnel.local_md5 == LOCAL_MD5
    assert tunnel.policy is policy
    with pytest.raises(ReadOnlyModeError, match="shell is disabled"):
        tunnel._require_shell("inspect UDP proxy helper")
    SafetyPolicy(allow_shell=True).guard(
        proxy_module.Permission.SHELL, "inspect UDP proxy helper"
    )


def test_remote_md5_outputs() -> None:
    tunnel, shell, _ = make_tunnel(
        md5_sequence=[
            "",
            "short",
            "g" * 32,
            f"{LOCAL_MD5.upper()}  {HELPER_REMOTE_PATH}\n",
        ]
    )
    assert tunnel._remote_md5() is None
    assert tunnel._remote_md5() is None
    assert tunnel._remote_md5() is None
    assert tunnel._remote_md5() == LOCAL_MD5
    assert len(shell.run_calls) == 4
    assert all(check is False for _, check in shell.run_calls)
    assert all("md5sum /tmp/ft270_udp_helper" in cmd for cmd, _ in shell.run_calls)


def test_status_installed_and_not_installed() -> None:
    tunnel, shell, _ = make_tunnel(
        md5_sequence=[f"{LOCAL_MD5}  {HELPER_REMOTE_PATH}", ""]
    )
    installed = tunnel.status()
    assert installed == ProxyHelperStatus(
        remote_path=HELPER_REMOTE_PATH,
        local_md5=LOCAL_MD5,
        remote_md5=LOCAL_MD5,
        installed=True,
    )
    missing = tunnel.status()
    assert missing.installed is False
    assert missing.remote_md5 is None
    assert missing.local_md5 == LOCAL_MD5
    assert len(shell.run_calls) == 2


def test_install_already_current_upload_and_checksum_mismatch() -> None:
    tunnel, shell, _ = make_tunnel(md5_sequence=[LOCAL_MD5])
    assert tunnel.install() is False
    assert shell.uploads == []
    assert shell.run_calls == [
        (
            f"if [ -x {HELPER_REMOTE_PATH} ]; then md5sum {HELPER_REMOTE_PATH}; fi",
            False,
        )
    ]

    tunnel, shell, _ = make_tunnel(md5_sequence=["", LOCAL_MD5])
    assert tunnel.install() is True
    assert shell.uploads == [(HELPER_REMOTE_PATH, HELPER_LOCAL_PATH.read_bytes())]
    assert shell.run_calls[1] == (f"chmod 755 {HELPER_REMOTE_PATH}", True)
    assert len(shell.run_calls) == 3

    tunnel, shell, _ = make_tunnel(md5_sequence=[LOCAL_MD5, OTHER_MD5])
    assert tunnel.install(force=True) is True
    assert len(shell.uploads) == 1

    tunnel, shell, _ = make_tunnel(md5_sequence=["", OTHER_MD5])
    with pytest.raises(ProxyError, match="checksum mismatch after upload"):
        tunnel.install()
    assert len(shell.uploads) == 1


def test_remove() -> None:
    tunnel, shell, _ = make_tunnel()
    assert tunnel.remove() is True
    assert shell.run_calls == [(f"rm -f {HELPER_REMOTE_PATH}", True)]

    tunnel, shell, _ = make_tunnel(admin_exit_code=1)
    assert tunnel.remove() is False


def test_request_validation() -> None:
    tunnel, shell, _ = make_tunnel()
    for port in (0, -1, 65536):
        with pytest.raises(InvalidConfigError, match="UDP port out of range"):
            tunnel.request(port)
    for bind_port in (-1, 65536):
        with pytest.raises(InvalidConfigError, match="UDP port out of range"):
            tunnel.request(6789, bind_port=bind_port)
    for timeout_ms in (0, -1, MAX_PROXY_TIMEOUT_MS + 1):
        with pytest.raises(InvalidConfigError, match="proxy timeout"):
            tunnel.request(6789, timeout_ms=timeout_ms)
    with pytest.raises(InvalidConfigError, match="proxy payload exceeds"):
        tunnel.request(6789, b"x" * (MAX_PROXY_PAYLOAD + 1))
    assert shell.run_calls == []


def test_request_requires_shell_and_install_flag() -> None:
    tunnel, shell, _ = make_tunnel(
        allow_shell=False, run_outputs=["OK 7000 aa"]
    )
    with pytest.raises(ReadOnlyModeError, match="shell is disabled"):
        tunnel.request(6789)
    assert shell.run_calls == []

    tunnel, shell, _ = make_tunnel(
        md5_sequence=["", LOCAL_MD5], run_outputs=["TIMEOUT"]
    )
    assert tunnel.request(6789, b"\x01\x02", bind_port=7000, timeout_ms=250) is None
    assert shell.uploads == [(HELPER_REMOTE_PATH, HELPER_LOCAL_PATH.read_bytes())]
    assert shell.run_calls[-1] == (
        f"{HELPER_REMOTE_PATH} request 6789 7000 250 0102",
        True,
    )

    tunnel, shell, _ = make_tunnel(run_outputs=["TIMEOUT"])
    assert tunnel.request(6789, install=False) is None
    assert shell.uploads == []
    assert len(shell.run_calls) == 1


def test_request_output_variants() -> None:
    tunnel, _, _ = make_tunnel(run_outputs=["OK 7000 0102ab"])
    assert tunnel.request(11888) == UdpReply(source_port=7000, data=b"\x01\x02\xab")

    tunnel, _, _ = make_tunnel(run_outputs=["\n  \nTIMEOUT\n  \n"])
    assert tunnel.request(11888) is None

    tunnel, _, _ = make_tunnel(run_outputs=["\n\n"])
    with pytest.raises(ProxyError, match="empty UDP proxy helper response"):
        tunnel.request(11888)

    tunnel, _, _ = make_tunnel(run_outputs=["OK 7000"])
    with pytest.raises(ProxyError, match="malformed UDP proxy reply"):
        tunnel.request(11888)

    tunnel, _, _ = make_tunnel(run_outputs=["OK notaport aa"])
    with pytest.raises(ProxyError, match="malformed UDP proxy reply"):
        tunnel.request(11888)

    tunnel, _, _ = make_tunnel(run_outputs=["OK 7000 zzzz"])
    with pytest.raises(ProxyError, match="malformed UDP proxy reply"):
        tunnel.request(11888)

    tunnel, _, _ = make_tunnel(run_outputs=["ERROR busy"])
    with pytest.raises(ProxyError, match="unexpected UDP proxy helper output"):
        tunnel.request(11888)

    tunnel, _, _ = make_tunnel(run_outputs=["OK 7000 aa\nTRAILING LINE"])
    with pytest.raises(ProxyError, match="unexpected UDP proxy helper output"):
        tunnel.request(11888)

    tunnel, _, _ = make_tunnel(run_outputs=["noise\n\nOK 7000 ff\n"])
    assert tunnel.request(11888) == UdpReply(7000, b"\xff")


def test_autofocus_builds_frame_and_uses_fixed_ports() -> None:
    tunnel, shell, _ = make_tunnel(run_outputs=["OK 7000 aa"])
    frame = build_autofocus_frame(4, b"af", magic="w")
    reply = tunnel.autofocus(4, b"af", magic="w", timeout_ms=350)
    assert reply == UdpReply(7000, b"\xaa")
    assert shell.run_calls[-1] == (
        f"{HELPER_REMOTE_PATH} request 6789 7000 350 {frame.hex()}",
        True,
    )

    tunnel, shell, _ = make_tunnel(run_outputs=["TIMEOUT"])
    assert tunnel.autofocus(0) is None
    assert shell.run_calls[-1] == (
        f"{HELPER_REMOTE_PATH} request 6789 7000 500 {build_autofocus_frame(0).hex()}",
        True,
    )


def test_visca_builds_frame_and_uses_port_1259() -> None:
    frame = build_visca_command(b"\x00\x01", address=2)
    tunnel, shell, _ = make_tunnel(run_outputs=["OK 1259 9050ff"])
    reply = tunnel.visca(b"\x00\x01", address=2, timeout_ms=350)
    assert reply == ViscaReply(b"\x90\x50\xff")
    assert reply.is_error is False
    assert shell.run_calls[-1] == (
        f"{HELPER_REMOTE_PATH} request 1259 0 350 {frame.hex()}",
        True,
    )

    tunnel, shell, _ = make_tunnel(run_outputs=["OK 1259 906002ff"])
    error = tunnel.visca(VISCA_ZOOM_STOP[1:-1])
    assert error == ViscaReply(b"\x90\x60\x02\xff")
    assert error.is_error is True
    assert error.error_code == 2
    assert shell.run_calls[-1] == (
        f"{HELPER_REMOTE_PATH} request 1259 0 500 {VISCA_ZOOM_STOP.hex()}",
        True,
    )

    tunnel, shell, _ = make_tunnel(run_outputs=["TIMEOUT"])
    assert tunnel.visca(VISCA_PAN_TILT_STOP[1:-1]) is None
    assert shell.run_calls[-1] == (
        f"{HELPER_REMOTE_PATH} request 1259 0 500 {VISCA_PAN_TILT_STOP.hex()}",
        True,
    )


def test_server_init_and_forward() -> None:
    tunnel = FakeTunnel(reply=UdpReply(7000, b"reply"))
    with pytest.raises(InvalidConfigError, match="at least one proxy mapping"):
        UdpProxyServer(tunnel, [])
    with pytest.raises(InvalidConfigError, match="proxy timeout"):
        UdpProxyServer(tunnel, [ProxyMapping(9000, 11888)], timeout_ms=0)
    with pytest.raises(InvalidConfigError, match="proxy timeout"):
        UdpProxyServer(
            tunnel, [ProxyMapping(9000, 11888)], timeout_ms=MAX_PROXY_TIMEOUT_MS + 1
        )

    server = UdpProxyServer(
        tunnel, iter([ProxyMapping(9000, 11888, 7000)]), timeout_ms=250
    )
    assert server.timeout_ms == 250
    assert server.listen_host == "127.0.0.1"
    assert server.handled == 0
    assert server.bound_ports == {}
    assert server.forward(server.mappings[0], b"ping") == b"reply"
    assert tunnel.calls == [(11888, b"ping", 7000, 250)]

    tunnel.reply = None
    assert server.forward(server.mappings[0], b"ping") is None


def test_server_serve_forever_validation_and_zero_packets() -> None:
    tunnel = FakeTunnel()
    server = UdpProxyServer(tunnel, [ProxyMapping(9000, 11888)])
    with pytest.raises(InvalidConfigError, match="max_packets"):
        server.serve_forever(max_packets=-1)
    assert server.serve_forever(max_packets=0) == 0
    assert server.handled == 0
    assert server.bound_ports == {9000: 9000}
    assert tunnel.calls == []


def test_server_fake_sockets_zero_and_nonzero_ports(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tunnel = FakeTunnel(reply=UdpReply(7000, b"pong"))
    address = ("127.0.0.1", 45678)
    sock_zero = FakeUdpSocket(
        socket.AF_INET,
        socket.SOCK_DGRAM,
        actual_port=45678,
        incoming=[(b"ping", address)],
    )
    sock_named = FakeUdpSocket(
        socket.AF_INET,
        socket.SOCK_DGRAM,
        actual_port=9000,
        incoming=[(b"hello", address)],
    )
    sockets = [sock_zero, sock_named]
    monkeypatch.setattr(
        proxy_module.socket,
        "socket",
        lambda family, kind: sockets.pop(0),
    )
    ready_script: list[list[FakeUdpSocket]] = [
        [],
        [sock_zero],
        [],
        [sock_named],
    ]
    monkeypatch.setattr(
        proxy_module.select,
        "select",
        lambda read, write, error, timeout: (ready_script.pop(0), [], []),
    )

    server = UdpProxyServer(
        tunnel,
        [ProxyMapping(0, 11888, 7000), ProxyMapping(9000, 1259, 0)],
        timeout_ms=300,
    )
    assert server.serve_forever(max_packets=2) == 2
    assert server.handled == 2
    assert server.bound_ports == {0: 45678, 9000: 9000}
    assert sock_zero.bind_args == ("127.0.0.1", 0)
    assert sock_named.bind_args == ("127.0.0.1", 9000)
    assert sock_zero.sent == [(b"pong", address)]
    assert sock_named.sent == [(b"pong", address)]
    assert tunnel.calls == [
        (11888, b"ping", 7000, 300),
        (1259, b"hello", 0, 300),
    ]
    assert sock_zero.closed is True
    assert sock_named.closed is True
    assert ready_script == []


def test_server_no_reply_and_interrupt_closes_sockets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tunnel = FakeTunnel(reply=None)
    address = ("127.0.0.1", 45679)
    sock = FakeUdpSocket(
        socket.AF_INET,
        socket.SOCK_DGRAM,
        actual_port=9001,
        incoming=[(b"fire-and-forget", address)],
    )
    monkeypatch.setattr(
        proxy_module.socket, "socket", lambda family, kind: sock
    )
    calls = 0

    def fake_select(read: list[object], write: list[object], error: list[object], timeout: float):
        nonlocal calls
        calls += 1
        if calls == 1:
            return ([], [], [])
        if calls == 2:
            return (read, [], [])
        raise KeyboardInterrupt

    monkeypatch.setattr(proxy_module.select, "select", fake_select)
    server = UdpProxyServer(tunnel, [ProxyMapping(9001, 11888)])
    with pytest.raises(KeyboardInterrupt):
        server.serve_forever()
    assert server.handled == 1
    assert server.bound_ports == {9001: 9001}
    assert sock.sent == []
    assert sock.closed is True
    assert tunnel.calls == [(11888, b"fire-and-forget", 0, 500)]


def test_server_bind_failure_closes_bound_sockets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tunnel = FakeTunnel()
    good = FakeUdpSocket(socket.AF_INET, socket.SOCK_DGRAM, actual_port=9100)
    bad = FakeUdpSocket(
        socket.AF_INET,
        socket.SOCK_DGRAM,
        actual_port=9101,
        bind_error=OSError("address already in use"),
    )
    sockets = [good, bad]
    monkeypatch.setattr(
        proxy_module.socket, "socket", lambda family, kind: sockets.pop(0)
    )
    server = UdpProxyServer(
        tunnel, [ProxyMapping(9100, 11888), ProxyMapping(9101, 1259)]
    )
    with pytest.raises(OSError, match="address already in use"):
        server.serve_forever(max_packets=1)
    assert good.closed is True
    assert server.bound_ports == {9100: 9100}


def test_server_real_localhost_udp_with_fake_tunnel() -> None:
    client = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    client.settimeout(3.0)
    try:
        tunnel = FakeTunnel(reply=UdpReply(7000, b"PONG"))
        server = UdpProxyServer(
            tunnel,
            [ProxyMapping(0, 11888, 7000)],
            timeout_ms=200,
        )
        results: list[int] = []
        thread = threading.Thread(
            target=lambda: results.append(server.serve_forever(max_packets=1))
        )
        thread.start()
        for _ in range(100):
            if 0 in server.bound_ports:
                break
            threading.Event().wait(0.01)
        listen_port = server.bound_ports[0]
        client.sendto(b"PING", ("127.0.0.1", listen_port))
        thread.join(5.0)
        assert not thread.is_alive()
        assert results == [1]
        assert server.handled == 1
        assert server.bound_ports == {0: listen_port}
        assert client.recvfrom(1024) == (b"PONG", ("127.0.0.1", listen_port))
        assert tunnel.calls == [(11888, b"PING", 7000, 200)]

        tunnel.reply = None
        server2 = UdpProxyServer(
            tunnel,
            [ProxyMapping(0, 11888, 7000)],
            timeout_ms=200,
        )
        results2: list[int] = []
        thread2 = threading.Thread(
            target=lambda: results2.append(server2.serve_forever(max_packets=1))
        )
        thread2.start()
        for _ in range(100):
            if 0 in server2.bound_ports:
                break
            threading.Event().wait(0.01)
        listen_port2 = server2.bound_ports[0]
        client.sendto(b"NO-REPLY", ("127.0.0.1", listen_port2))
        thread2.join(5.0)
        assert not thread2.is_alive()
        assert results2 == [1]
        assert server2.handled == 1
        assert tunnel.calls[-1] == (11888, b"NO-REPLY", 7000, 200)
    finally:
        client.close()


def test_server_max_packets_none_with_real_socket_interrupted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tunnel = FakeTunnel(reply=None)
    sock = FakeUdpSocket(socket.AF_INET, socket.SOCK_DGRAM, actual_port=9200)
    monkeypatch.setattr(proxy_module.socket, "socket", lambda family, kind: sock)
    monkeypatch.setattr(
        proxy_module.select,
        "select",
        lambda read, write, error, timeout: (_ for _ in ()).throw(KeyboardInterrupt),
    )
    server = UdpProxyServer(tunnel, [ProxyMapping(9200, 11888)])
    with pytest.raises(KeyboardInterrupt):
        server.serve_forever(max_packets=None)
    assert server.handled == 0
    assert sock.closed is True
