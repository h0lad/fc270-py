from __future__ import annotations

import hashlib
import re
import shlex
import time
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path

from .constants import CAMERA_TEMP_CHUNK, VIF_PROC_PATH
from .errors import FC270Error, FileTransferError, ProtocolError
from .files import RemoteFileSystem
from .shell import RemoteShell

_RAW_NAME_RE = re.compile(r"^/tmp/mi_vif_.*\.raw$")
_MD5_RE = re.compile(r"\b([0-9a-fA-F]{32})\b")
_FIELD_RE = re.compile(r"([A-Za-z][A-Za-z0-9 _-]*)\s*[:=]\s*([^\r\n]+)")
_HEX32_RE = re.compile(r"\b([0-9a-fA-F]{8})\b")


@dataclass(frozen=True, slots=True)
class VifInfo:

    text: str
    fields: dict[str, str]
    bayer_id: int | None
    hdr_type: int | None
    width: int | None
    height: int | None


@dataclass(frozen=True, slots=True)
class RawDumpResult:

    camera_path: str
    size: int
    md5: str
    output_path: Path | None
    data: bytes


def _parse_int(value: str | None) -> int | None:
    if value is None:
        return None
    text = value.strip()
    match = _HEX32_RE.search(text)
    if match is not None:
        return int(match.group(1), 16)
    number = re.match(r"^[+-]?(?:0x[0-9a-fA-F]+|\d+)", text)
    if number is None:
        return None
    try:
        return int(number.group(0), 0)
    except ValueError:
        return None


def parse_vif_info(text: str) -> VifInfo:
    fields: dict[str, str] = {}
    for line in text.splitlines():
        match = _FIELD_RE.search(line.strip())
        if match is None:
            continue
        key = re.sub(r"\s+", "", match.group(1)).lower()
        fields[key] = match.group(2).strip()
    bayer_id = _parse_int(fields.get("bayerid") or fields.get("bayer"))
    hdr_type = _parse_int(fields.get("hdrtype") or fields.get("hdr"))
    width = _parse_int(fields.get("width"))
    height = _parse_int(fields.get("height"))
    return VifInfo(
        text=text,
        fields=fields,
        bayer_id=bayer_id,
        hdr_type=hdr_type,
        width=width,
        height=height,
    )


class VifDumper:

    def __init__(
        self,
        files: RemoteFileSystem,
        shell: RemoteShell,
        *,
        max_chunk_size: int = 4 * 1024 * 1024,
    ) -> None:
        self.files = files
        self.shell = shell
        self.max_chunk_size = int(max_chunk_size)

    def info(self) -> VifInfo:
        result = self.shell.run(f"cat {VIF_PROC_PATH}", check=True)
        return parse_vif_info(result.stdout)

    def list_dumps(self) -> tuple[str, ...]:
        result = self.shell.run("ls -t /tmp/mi_vif_*.raw 2>/dev/null", check=False)
        paths: list[str] = []
        for line in result.stdout.splitlines():
            candidate = line.strip()
            if _RAW_NAME_RE.match(candidate):
                paths.append(candidate)
        return tuple(paths)

    def trigger(self, dev: int = 0, port: int = 0) -> None:
        self.shell.run(
            f"echo 'dump {int(dev)} {int(port)} /tmp' > {VIF_PROC_PATH}",
            check=True,
        )

    def latest_metadata(self) -> tuple[str, int]:
        result = self.shell.run(
            "ls -t /tmp/mi_vif_*.raw 2>/dev/null | head -n 1",
            check=False,
        )
        lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
        if not lines or not _RAW_NAME_RE.match(lines[0]):
            raise FileTransferError("no raw VIF dump file found after trigger")
        camera_path = lines[0]
        size_result = self.shell.run(
            f"wc -c {shlex.quote(camera_path)}",
            check=True,
        )
        match = re.search(r"^\s*(\d+)\s+", size_result.stdout, re.MULTILINE)
        if match is None:
            raise ProtocolError(f"could not parse raw dump size: {size_result.stdout!r}")
        return camera_path, int(match.group(1))

    def download_chunk(self, camera_path: str, index: int, chunk_size: int) -> bytes:
        if chunk_size < 1 or chunk_size > self.max_chunk_size:
            raise ValueError(f"chunk_size must be between 1 and {self.max_chunk_size}")
        command = (
            f"dd if={shlex.quote(camera_path)} of={CAMERA_TEMP_CHUNK} "
            f"bs={chunk_size} skip={index} count=1 2>/dev/null"
        )
        self.shell.run(command, check=True)
        return self.files.read(CAMERA_TEMP_CHUNK, max_size=chunk_size)

    def dump(
        self,
        output_path: str | Path | None = None,
        *,
        dev: int = 0,
        port: int = 0,
        wait: float = 2.0,
        chunk_size: int = 512 * 1024,
        keep: bool = False,
        verify_md5: bool = True,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> RawDumpResult:
        if chunk_size < 1 or chunk_size > self.max_chunk_size:
            raise ValueError(f"chunk_size must be between 1 and {self.max_chunk_size}")
        self.trigger(dev, port)
        sleeper(max(0.0, wait))
        camera_path, total_size = self.latest_metadata()
        target: Path | None = None
        output = None
        if output_path is not None:
            target = Path(output_path)
            target.parent.mkdir(parents=True, exist_ok=True)
            output = target.open("wb")
        md5 = hashlib.md5()
        data = bytearray()
        try:
            for index, offset in enumerate(range(0, total_size, chunk_size)):
                expected = min(chunk_size, total_size - offset)
                blob = self.download_chunk(camera_path, index, chunk_size)
                if len(blob) != expected:
                    raise FileTransferError(
                        f"chunk {index}: got {len(blob)} bytes expected {expected}"
                    )
                if output is not None:
                    output.write(blob)
                data.extend(blob)
                md5.update(blob)
        finally:
            if output is not None:
                output.close()
            with suppress(FC270Error, ValueError):
                self.shell.run(f"rm -f {CAMERA_TEMP_CHUNK}", check=False)
        local_md5 = md5.hexdigest()
        if verify_md5:
            result = self.shell.run(
                f"md5sum {shlex.quote(camera_path)}",
                check=True,
            )
            match = _MD5_RE.search(result.stdout)
            if match is None:
                raise ProtocolError(f"could not parse camera md5: {result.stdout!r}")
            camera_md5 = match.group(1).lower()
            if camera_md5 != local_md5:
                raise FileTransferError(
                    f"MD5 mismatch: camera={camera_md5} local={local_md5}"
                )
        if not keep:
            with suppress(FC270Error, ValueError):
                self.shell.run(f"rm -f {shlex.quote(camera_path)}", check=False)
        return RawDumpResult(
            camera_path=camera_path,
            size=total_size,
            md5=local_md5,
            output_path=target,
            data=bytes(data),
        )

    def clean_latest(self) -> bool:
        result = self.shell.run(
            "ls -t /tmp/mi_vif_*.raw 2>/dev/null | head -n 1",
            check=False,
        )
        lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
        if not lines or not _RAW_NAME_RE.match(lines[0]):
            return False
        self.shell.run(f"rm -f {shlex.quote(lines[0])}", check=True)
        return True
