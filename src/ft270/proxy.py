from __future__ import annotations

import hashlib
import select
import socket
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from .errors import FC270Error, InvalidConfigError, ProxyError
from .safety import Permission, SafetyPolicy
from .shell import RemoteShell

HELPER_REMOTE_PATH = "/tmp/ft270_udp_helper"
HELPER_LOCAL_PATH = Path(__file__).resolve().parent / "data" / "ft270_udp_helper"
MAX_PROXY_PAYLOAD = 512
MAX_PROXY_TIMEOUT_MS = 1500

AUTOFOCUS_UDP_PORT = 6789
AUTOFOCUS_REPLY_PORT = 7000
AUTOFOCUS_REQUEST_MAGICS = (b"W", b"w")
AUTOFOCUS_RESPONSE_MAGICS = (b"R", b"r")
AUTOFOCUS_MAX_COMMAND_ID = 15
AUTOFOCUS_MAX_PAYLOAD = 18

VISCA_UDP_PORTS: tuple[int, ...] = (11888, 1259)
VISCA_PORT = 1259
VISCA_PAN_TILT_STOP = bytes.fromhex("8101060103030303ff")
VISCA_ZOOM_STOP = bytes.fromhex("8101040700ff")
AUTOFOCUS_VERSION_FILE = "/dev/af_version_file"
AUTOFOCUS_POSITION_FILE = "/dev/sm_af_zoom_focus_value"
AUTOFRAME_NOTIFY_PORTS: tuple[int, ...] = (12888, 13888)
PERSON_TRACK_DETECT_PORT = 11666
PERSON_TRACK_REMOTE_PORT = 11920


@dataclass(frozen=True, slots=True)
class UdpReply:

    source_port: int
    data: bytes


@dataclass(frozen=True, slots=True)
class ProxyHelperStatus:

    remote_path: str
    local_md5: str
    remote_md5: str | None
    installed: bool


@dataclass(frozen=True, slots=True)
class AutofocusFrame:

    magic: bytes
    command_id: int
    payload: bytes

    def encode(self) -> bytes:
        return self.magic + bytes([self.command_id]) + self.payload

    @property
    def is_request(self) -> bool:
        return self.magic in AUTOFOCUS_REQUEST_MAGICS


def build_autofocus_frame(
    command_id: int,
    payload: bytes | bytearray = b"",
    *,
    magic: bytes | str = b"W",
) -> bytes:
    if isinstance(magic, str):
        magic_bytes = magic.encode("ascii")
    else:
        magic_bytes = bytes(magic)
    if len(magic_bytes) != 1:
        raise InvalidConfigError("autofocus magic must be one byte")
    if magic_bytes not in (*AUTOFOCUS_REQUEST_MAGICS, *AUTOFOCUS_RESPONSE_MAGICS):
        raise InvalidConfigError(f"invalid autofocus magic {magic_bytes!r}")
    if not 0 <= int(command_id) <= AUTOFOCUS_MAX_COMMAND_ID:
        raise InvalidConfigError(
            f"autofocus command id must be 0..{AUTOFOCUS_MAX_COMMAND_ID}"
        )
    raw = bytes(payload)
    if len(raw) > AUTOFOCUS_MAX_PAYLOAD:
        raise InvalidConfigError(
            f"autofocus payload exceeds {AUTOFOCUS_MAX_PAYLOAD} bytes"
        )
    return magic_bytes + bytes([int(command_id)]) + raw.ljust(
        AUTOFOCUS_MAX_PAYLOAD, b"\x00"
    )


@dataclass(frozen=True, slots=True)
class ViscaReply:

    raw: bytes

    @property
    def payload(self) -> bytes:
        return self.raw[1:-1]

    @property
    def is_error(self) -> bool:
        return self.payload[:1] == b"\x60"

    @property
    def error_code(self) -> int | None:
        if not self.is_error or len(self.payload) < 2:
            return None
        return self.payload[1]


def build_visca_command(
    payload: bytes | bytearray,
    *,
    address: int = 1,
) -> bytes:
    if not 1 <= int(address) <= 7:
        raise InvalidConfigError(f"VISCA address must be 1..7, got {address!r}")
    body = bytes(payload)
    if not body:
        raise InvalidConfigError("VISCA payload must not be empty")
    if b"\xff" in body:
        raise InvalidConfigError("VISCA payload must not contain 0xFF")
    return bytes([0x80 | int(address)]) + body + b"\xff"


def parse_visca_reply(data: bytes | bytearray) -> ViscaReply:
    raw = bytes(data)
    if len(raw) < 3 or raw[-1] != 0xFF:
        raise InvalidConfigError("invalid VISCA reply framing")
    if raw[0] & 0x80 == 0:
        raise InvalidConfigError("invalid VISCA reply header")
    return ViscaReply(raw=raw)


def parse_autofocus_frame(data: bytes | bytearray) -> AutofocusFrame:
    raw = bytes(data)
    if len(raw) < 2:
        raise InvalidConfigError("autofocus frame is shorter than two bytes")
    magic = raw[:1]
    if magic not in (*AUTOFOCUS_REQUEST_MAGICS, *AUTOFOCUS_RESPONSE_MAGICS):
        raise InvalidConfigError(f"invalid autofocus magic {magic!r}")
    command_id = raw[1]
    if command_id > AUTOFOCUS_MAX_COMMAND_ID:
        raise InvalidConfigError(
            f"autofocus command id {command_id} exceeds {AUTOFOCUS_MAX_COMMAND_ID}"
        )
    payload = raw[2:]
    if len(payload) > AUTOFOCUS_MAX_PAYLOAD:
        raise InvalidConfigError(
            f"autofocus payload exceeds {AUTOFOCUS_MAX_PAYLOAD} bytes"
        )
    return AutofocusFrame(magic=magic, command_id=command_id, payload=payload)


@dataclass(frozen=True, slots=True)
class ProxyMapping:

    listen_port: int
    camera_port: int
    camera_bind_port: int = 0


def _validate_port(value: int, *, allow_zero: bool = False) -> int:
    number = int(value)
    minimum = 0 if allow_zero else 1
    if not minimum <= number <= 65535:
        raise InvalidConfigError(f"UDP port out of range: {value!r}")
    return number


def parse_proxy_mapping(text: str) -> ProxyMapping:
    parts = text.split(":")
    if len(parts) not in (2, 3):
        raise InvalidConfigError(
            f"invalid proxy mapping {text!r}, expected host:camera[:bind]"
        )
    try:
        listen_port = _validate_port(int(parts[0], 10))
        camera_port = _validate_port(int(parts[1], 10))
        bind_port = (
            _validate_port(int(parts[2], 10), allow_zero=True)
            if len(parts) == 3
            else 0
        )
    except ValueError as exc:
        raise InvalidConfigError(f"invalid proxy mapping {text!r}") from exc
    return ProxyMapping(
        listen_port=listen_port,
        camera_port=camera_port,
        camera_bind_port=bind_port,
    )


class UdpTunnel:

    def __init__(self, shell: RemoteShell, policy: SafetyPolicy) -> None:
        self.shell = shell
        self.policy = policy

    @property
    def local_md5(self) -> str:
        return hashlib.md5(HELPER_LOCAL_PATH.read_bytes()).hexdigest()

    def _require_shell(self, description: str) -> None:
        self.policy.guard(Permission.SHELL, description)

    def _remote_md5(self) -> str | None:
        result = self.shell.run(
            f"if [ -x {HELPER_REMOTE_PATH} ]; then md5sum {HELPER_REMOTE_PATH}; fi",
            check=False,
        )
        first = result.stdout.strip().split()
        if not first or len(first[0]) != 32:
            return None
        try:
            int(first[0], 16)
        except ValueError:
            return None
        return first[0].lower()

    def status(self) -> ProxyHelperStatus:
        self._require_shell("inspect UDP proxy helper")
        remote = self._remote_md5()
        local = self.local_md5
        return ProxyHelperStatus(
            remote_path=HELPER_REMOTE_PATH,
            local_md5=local,
            remote_md5=remote,
            installed=remote == local,
        )

    def install(self, *, force: bool = False) -> bool:
        self._require_shell("install UDP proxy helper")
        if not force and self._remote_md5() == self.local_md5:
            return False
        data = HELPER_LOCAL_PATH.read_bytes()
        self.shell.upload_file(HELPER_REMOTE_PATH, data)
        self.shell.run(f"chmod 755 {HELPER_REMOTE_PATH}", check=True)
        if self._remote_md5() != self.local_md5:
            raise ProxyError("UDP proxy helper checksum mismatch after upload")
        return True

    def remove(self) -> bool:
        self._require_shell("remove UDP proxy helper")
        result = self.shell.run(f"rm -f {HELPER_REMOTE_PATH}", check=True)
        return result.exit_code == 0

    def request(
        self,
        camera_port: int,
        payload: bytes | bytearray = b"",
        *,
        bind_port: int = 0,
        timeout_ms: int = 500,
        install: bool = True,
    ) -> UdpReply | None:
        port = _validate_port(camera_port)
        local_port = _validate_port(bind_port, allow_zero=True)
        timeout = int(timeout_ms)
        if not 1 <= timeout <= MAX_PROXY_TIMEOUT_MS:
            raise InvalidConfigError(
                f"proxy timeout must be 1..{MAX_PROXY_TIMEOUT_MS} ms"
            )
        raw = bytes(payload)
        if len(raw) > MAX_PROXY_PAYLOAD:
            raise InvalidConfigError(
                f"proxy payload exceeds {MAX_PROXY_PAYLOAD} bytes"
            )
        self._require_shell(f"UDP proxy request to port {port}")
        if install:
            self.install()
        command = (
            f"{HELPER_REMOTE_PATH} request {port} {local_port} "
            f"{timeout} {raw.hex()}"
        )
        result = self.shell.run(command, check=True)
        lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
        if not lines:
            raise ProxyError("empty UDP proxy helper response")
        line = lines[-1]
        if line == "TIMEOUT":
            return None
        if line.startswith("OK "):
            parts = line.split(" ", 2)
            if len(parts) != 3:
                raise ProxyError(f"malformed UDP proxy reply: {line!r}")
            try:
                source_port = int(parts[1], 10)
                data = bytes.fromhex(parts[2])
            except ValueError as exc:
                raise ProxyError(f"malformed UDP proxy reply: {line!r}") from exc
            return UdpReply(source_port=source_port, data=data)
        raise ProxyError(f"unexpected UDP proxy helper output: {line!r}")

    def autofocus(
        self,
        command_id: int,
        payload: bytes | bytearray = b"",
        *,
        magic: bytes | str = b"W",
        timeout_ms: int = 500,
    ) -> UdpReply | None:
        frame = build_autofocus_frame(command_id, payload, magic=magic)
        return self.request(
            AUTOFOCUS_UDP_PORT,
            frame,
            bind_port=AUTOFOCUS_REPLY_PORT,
            timeout_ms=timeout_ms,
        )


    def visca(
        self,
        payload: bytes | bytearray,
        *,
        address: int = 1,
        timeout_ms: int = 500,
    ) -> ViscaReply | None:
        frame = build_visca_command(payload, address=address)
        reply = self.request(
            VISCA_PORT,
            frame,
            timeout_ms=timeout_ms,
        )
        if reply is None:
            return None
        return parse_visca_reply(reply.data)


class UdpProxyServer:

    def __init__(
        self,
        tunnel: UdpTunnel,
        mappings: Iterable[ProxyMapping],
        *,
        timeout_ms: int = 500,
        listen_host: str = "127.0.0.1",
    ) -> None:
        self.tunnel = tunnel
        self.mappings = tuple(mappings)
        if not self.mappings:
            raise InvalidConfigError("at least one proxy mapping is required")
        self.timeout_ms = int(timeout_ms)
        if not 1 <= self.timeout_ms <= MAX_PROXY_TIMEOUT_MS:
            raise InvalidConfigError(
                f"proxy timeout must be 1..{MAX_PROXY_TIMEOUT_MS} ms"
            )
        self.listen_host = listen_host
        self.handled = 0
        self.bound_ports: dict[int, int] = {}

    def forward(self, mapping: ProxyMapping, payload: bytes) -> bytes | None:
        reply = self.tunnel.request(
            mapping.camera_port,
            payload,
            bind_port=mapping.camera_bind_port,
            timeout_ms=self.timeout_ms,
        )
        return None if reply is None else reply.data

    def serve_forever(self, *, max_packets: int | None = None) -> int:
        if max_packets is not None and max_packets < 0:
            raise InvalidConfigError("max_packets must not be negative")
        sockets: dict[socket.socket, ProxyMapping] = {}
        try:
            for mapping in self.mappings:
                sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                sock.bind((self.listen_host, mapping.listen_port))
                actual_port = int(sock.getsockname()[1])
                self.bound_ports[mapping.listen_port] = actual_port
                if mapping.listen_port == 0:
                    sockets[sock] = ProxyMapping(
                        listen_port=actual_port,
                        camera_port=mapping.camera_port,
                        camera_bind_port=mapping.camera_bind_port,
                    )
                else:
                    sockets[sock] = mapping
            while max_packets is None or self.handled < max_packets:
                ready, _, _ = select.select(list(sockets), [], [], 0.5)
                for sock in ready:
                    payload, address = sock.recvfrom(65535)
                    mapping = sockets[sock]
                    reply = self.forward(mapping, payload)
                    if reply is not None:
                        sock.sendto(reply, address)
                    self.handled += 1
        finally:
            for sock in sockets:
                sock.close()
        return self.handled
