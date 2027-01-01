from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .constants import HID_FILE_CLOSE, HID_FILE_OPEN, REPORT_LENGTH
from .errors import FileTooLargeError, FileTransferError
from .protocol import (
    FileInfoResponse,
    build_file_data_packet,
    build_file_info_packet,
    parse_file_data_response,
    parse_file_info_response,
    status_name,
)

_MTD_RE = re.compile(
    r'^\s*mtd(?P<number>\d+):\s+(?P<size>[0-9a-fA-F]+)\s+'
    r'(?P<erasesize>[0-9a-fA-F]+)\s+"(?P<name>[^"]+)"'
)
ProgressCallback = Callable[[int, int], None]


def normalize_hid_path(path: str) -> str:
    if not path:
        raise FileTransferError("remote path must not be empty")
    if "\x00" in path:
        raise FileTransferError("remote path must not contain NUL bytes")
    if path in ("/", "/dev"):
        raise FileTransferError("remote path must name a file")
    if path.startswith("/dev/"):
        relative = path[5:]
    elif path.startswith("/"):
        relative = "../" + path.lstrip("/")
    else:
        relative = path
    if not relative or relative.endswith("/"):
        raise FileTransferError("remote path must name a file")
    if len(relative.encode("utf-8")) > REPORT_LENGTH - 25:
        raise FileTransferError("remote path exceeds HID report capacity")
    return relative


@dataclass(frozen=True, slots=True)
class RemoteFileInfo:

    path: str
    size: int
    status: int

    @property
    def status_text(self) -> str:
        return status_name(self.status)


@dataclass(frozen=True, slots=True)
class MtdPartition:

    number: int
    size: int
    erasesize: int
    name: str



def parse_mtd_text(text: str) -> tuple[MtdPartition, ...]:
    partitions: list[MtdPartition] = []
    for line in text.splitlines():
        match = _MTD_RE.match(line)
        if match is None:
            continue
        partitions.append(
            MtdPartition(
                number=int(match.group("number")),
                size=int(match.group("size"), 16),
                erasesize=int(match.group("erasesize"), 16),
                name=match.group("name"),
            )
        )
    return tuple(partitions)


class RemoteFileSystem:

    def __init__(
        self,
        transport: object,
        *,
        max_read_size: int = 64 * 1024 * 1024,
        progress: ProgressCallback | None = None,
        shell: Any | None = None,
    ) -> None:
        self.transport = transport
        self.report_len = int(getattr(transport, "report_len", REPORT_LENGTH))
        self.chunk_size = self.report_len - 24
        self.max_read_size = int(max_read_size)
        self.progress = progress
        self.shell = shell

    def _transact(self, packet: bytes | bytearray) -> bytearray:
        transact = getattr(self.transport, "transact")
        return transact(packet)

    def open(self, path: str) -> RemoteFileInfo:
        hidden_path = normalize_hid_path(path)
        packet = build_file_info_packet(self.report_len, HID_FILE_OPEN, hidden_path)
        response = self._transact(packet)
        parsed = parse_file_info_response(response)
        if not parsed.ok:
            raise FileTransferError(
                f"open {path!r} failed with status {parsed.status_text}"
            )
        return RemoteFileInfo(path=path, size=parsed.size, status=parsed.status)

    def close(self) -> None:
        packet = build_file_info_packet(self.report_len, HID_FILE_CLOSE, close=True)
        self._transact(packet)

    def probe(self, path: str) -> FileInfoResponse:
        hidden_path = normalize_hid_path(path)
        packet = build_file_info_packet(self.report_len, HID_FILE_OPEN, hidden_path)
        parsed = parse_file_info_response(self._transact(packet))
        if parsed.ok:
            self.close()
        return parsed

    def size(self, path: str) -> int:
        parsed = self.probe(path)
        if not parsed.ok:
            raise FileTransferError(
                f"open {path!r} failed with status {parsed.status_text}"
            )
        return parsed.size

    def read_ex(
        self,
        path: str,
        *,
        max_size: int | None = None,
        truncate: bool = False,
        preopened_size: int | None = None,
    ) -> tuple[bytes, bool, int]:
        limit = self.max_read_size if max_size is None else int(max_size)
        opened_here = preopened_size is None
        if preopened_size is None:
            info = self.open(path)
            total_size = info.size
        else:
            total_size = int(preopened_size)
        truncated = False
        read_size = total_size
        if total_size > limit:
            if not truncate:
                if opened_here:
                    self.close()
                raise FileTooLargeError(
                    f"remote file {path!r} is {total_size} bytes, limit is {limit}"
                )
            truncated = True
            read_size = limit
        data = bytearray()
        try:
            offset = 0
            while offset < read_size:
                length = min(self.chunk_size, read_size - offset)
                packet = build_file_data_packet(self.report_len, offset, length)
                response = self._transact(packet)
                chunk = parse_file_data_response(response, length)
                if len(chunk) != length:
                    raise FileTransferError(
                        f"short chunk for {path!r} at {offset}: got {len(chunk)} of {length}"
                    )
                data.extend(chunk)
                offset += length
                if self.progress is not None:
                    self.progress(offset, read_size)
        finally:
            self.close()
        return bytes(data), truncated, total_size

    def read(
        self,
        path: str,
        *,
        max_size: int | None = None,
        truncate: bool = False,
        preopened_size: int | None = None,
    ) -> bytes:
        data, _, _ = self.read_ex(
            path,
            max_size=max_size,
            truncate=truncate,
            preopened_size=preopened_size,
        )
        return data

    def read_text(
        self,
        path: str,
        *,
        encoding: str = "utf-8",
        errors: str = "replace",
        max_size: int | None = None,
    ) -> str:
        return self.read(path, max_size=max_size).decode(encoding, errors)

    def list_mtd(self) -> tuple[MtdPartition, ...]:
        partitions = parse_mtd_text(self.read_text("/proc/mtd"))
        if not partitions and self.shell is not None:
            result = self.shell.run("cat /proc/mtd", check=True)
            partitions = parse_mtd_text(result.stdout)
        return partitions

    def dump_mtd(
        self,
        output_dir: str | Path,
        *,
        partitions: tuple[MtdPartition, ...] | None = None,
        max_size: int | None = None,
    ) -> tuple[Path, ...]:
        target = Path(output_dir)
        target.mkdir(parents=True, exist_ok=True)
        selected = partitions if partitions is not None else self.list_mtd()
        written: list[Path] = []
        for partition in selected:
            remote = f"/dev/mtdblock{partition.number}"
            data = self.read(remote, max_size=max_size)
            path = target / f"mtdblock{partition.number}.bin"
            path.write_bytes(data)
            written.append(path)
        return tuple(written)
