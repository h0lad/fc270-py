from __future__ import annotations

import struct
from dataclasses import dataclass

from .constants import (
    HID_FILE_CLOSE,
    HID_FILE_OPEN,
    HID_OP_FILE_MD5,
    HID_HEAD_COMMAND,
    HID_HEAD_FILE,
    HID_HEAD_VERSION,
    HID_OP_COMMAND,
    HID_OP_FILE_DATA,
    HID_OP_FILE_INFO,
    HID_VERSION_TYPE_SOC,
    MAX_CAMERA_COMMAND_LENGTH,
    REPORT_LENGTH,
    STATUS_ACK,
    STATUS_NAMES,
)
from .errors import ProtocolError


def u16le(buffer: bytes | bytearray | memoryview, offset: int) -> int:
    return struct.unpack_from("<H", buffer, offset)[0]


def u32le(buffer: bytes | bytearray | memoryview, offset: int) -> int:
    return struct.unpack_from("<I", buffer, offset)[0]


def p32le(buffer: bytearray, offset: int, value: int) -> None:
    struct.pack_into("<I", buffer, offset, value)


def status_name(status: int) -> str:
    return f"{status} ({STATUS_NAMES.get(status, '?')})"


def _blank_packet(report_len: int) -> bytearray:
    if report_len < 64:
        raise ValueError("report_len must be at least 64 bytes")
    return bytearray(report_len)


def _normalize_path(path: str | bytes) -> bytes:
    raw = path.encode("utf-8") if isinstance(path, str) else bytes(path)
    if not raw:
        raise ProtocolError("remote path must not be empty")
    if b"\x00" in raw:
        raise ProtocolError("remote path must not contain NUL bytes")
    return raw


def build_version_packet(
    report_len: int = REPORT_LENGTH,
    version_type: int = HID_VERSION_TYPE_SOC,
) -> bytearray:
    packet = _blank_packet(report_len)
    packet[2] = HID_HEAD_VERSION
    packet[3] = 0x00
    p32le(packet, 4, report_len)
    packet[8] = version_type
    return packet


def parse_version_response(response: bytes | bytearray) -> bytes:
    if len(response) < 13:
        raise ProtocolError("version response is shorter than 13 bytes")
    if response[2] != HID_HEAD_VERSION:
        raise ProtocolError(f"unexpected version response head 0x{response[2]:02x}")
    size = u32le(response, 9)
    available = len(response) - 13
    if size > available:
        raise ProtocolError(f"version response claims {size} bytes but only {available} are present")
    return bytes(response[13:13 + size])


def build_file_info_packet(
    report_len: int,
    control_type: int,
    path: str | bytes = b"",
    *,
    close: bool = False,
) -> bytearray:
    if close:
        control_type = HID_FILE_CLOSE
    if control_type not in (HID_FILE_OPEN, HID_FILE_CLOSE):
        raise ProtocolError(f"invalid file info control type {control_type}")
    raw_path = _normalize_path(path) if control_type == HID_FILE_OPEN else b""
    if len(raw_path) > report_len - 25:
        raise ProtocolError("remote path exceeds report capacity")
    packet = _blank_packet(report_len)
    packet[2] = HID_HEAD_FILE
    packet[3] = HID_OP_FILE_INFO
    p32le(packet, 4, report_len)
    packet[12] = control_type
    if raw_path:
        packet[24:24 + len(raw_path)] = raw_path
    return packet


@dataclass(frozen=True, slots=True)
class FileInfoResponse:

    status: int
    size: int
    raw: bytes

    @property
    def ok(self) -> bool:
        return self.status == STATUS_ACK

    @property
    def status_text(self) -> str:
        return status_name(self.status)


def parse_file_info_response(response: bytes | bytearray) -> FileInfoResponse:
    if len(response) < 24:
        raise ProtocolError("file info response is shorter than 24 bytes")
    if response[2] != HID_HEAD_FILE:
        raise ProtocolError(f"unexpected file info head 0x{response[2]:02x}")
    return FileInfoResponse(
        status=response[13],
        size=u32le(response, 8),
        raw=bytes(response),
    )


def build_file_data_packet(report_len: int, start: int, size: int) -> bytearray:
    if start < 0 or size <= 0:
        raise ProtocolError("file data start must be non negative and size positive")
    if size > report_len - 24:
        raise ProtocolError("requested file data chunk exceeds report capacity")
    packet = _blank_packet(report_len)
    packet[2] = HID_HEAD_FILE
    packet[3] = HID_OP_FILE_DATA
    p32le(packet, 4, report_len)
    p32le(packet, 12, start)
    p32le(packet, 20, size)
    return packet


def parse_file_data_response(response: bytes | bytearray, size: int) -> bytes:
    if len(response) < 24 + size:
        raise ProtocolError("file data response is shorter than requested size")
    if response[2] != HID_HEAD_FILE:
        raise ProtocolError(f"unexpected file data head 0x{response[2]:02x}")
    status = response[17]
    if status != STATUS_ACK:
        raise ProtocolError(f"GET_FILE_DATA failed with status {status_name(status)}")
    return bytes(response[24:24 + size])


def build_command_packet(report_len: int, command: str) -> bytearray:
    if len(command) > MAX_CAMERA_COMMAND_LENGTH:
        raise ValueError(
            f"camera command is {len(command)} characters, limit is "
            f"{MAX_CAMERA_COMMAND_LENGTH}"
        )
    message = f"to sys:({command})".encode("utf-8")
    packet = _blank_packet(report_len)
    packet[2] = HID_HEAD_COMMAND
    packet[3] = HID_OP_COMMAND
    p32le(packet, 4, report_len)
    packet[12:12 + len(message)] = message
    return packet

HID_SERIAL_CLASS = ord("D")
HID_UPLOAD_START = ord("M")
HID_UPLOAD_INFO = ord("I")
HID_UPLOAD_DATA = ord("D")


@dataclass(frozen=True, slots=True)
class HidStatusResponse:

    status: int
    raw: bytes

    @property
    def ok(self) -> bool:
        return self.status in (STATUS_ACK, 7)

    @property
    def status_text(self) -> str:
        return status_name(self.status)


@dataclass(frozen=True, slots=True)
class FileMd5Response:

    status: int
    file_size: int
    length: int
    digest: bytes
    raw: bytes

    @property
    def ok(self) -> bool:
        return self.status == STATUS_ACK

    @property
    def status_text(self) -> str:
        return status_name(self.status)


@dataclass(frozen=True, slots=True)
class SerialWriteFrame:

    subtype: int
    serial_number: str
    length: int
    raw: bytes


@dataclass(frozen=True, slots=True)
class UploadStartFrame:

    file_size: int
    file_type: int
    flag: int
    md5_length: int
    md5: bytes
    raw: bytes


@dataclass(frozen=True, slots=True)
class UploadInfoFrame:

    file_size: int
    store_name: bool
    filename: str
    raw: bytes


@dataclass(frozen=True, slots=True)
class UploadDataFrame:

    chunk_index: int
    total_chunks: int
    file_type: int
    flag: int
    length: int
    data: bytes
    raw: bytes


def build_hid_token_packet(
    report_len: int,
    token: str | bytes,
) -> bytearray:
    raw = token.encode("utf-8") if isinstance(token, str) else bytes(token)
    if not raw:
        raise ProtocolError("HID command token must not be empty")
    if b"\x00" in raw:
        raise ProtocolError("HID command token must not contain NUL bytes")
    if len(raw) > report_len - 13:
        raise ProtocolError("HID command token exceeds report capacity")
    packet = _blank_packet(report_len)
    packet[2] = HID_HEAD_COMMAND
    packet[3] = HID_OP_COMMAND
    p32le(packet, 4, report_len)
    packet[12:12 + len(raw)] = raw
    return packet


def parse_hid_status_response(response: bytes | bytearray) -> HidStatusResponse:
    if len(response) < 13:
        raise ProtocolError("HID status response is shorter than 13 bytes")
    if response[2] != HID_HEAD_COMMAND or response[3] != HID_OP_COMMAND:
        raise ProtocolError("unexpected HID status response class")
    return HidStatusResponse(status=response[12], raw=bytes(response))


def build_file_md5_packet(report_len: int = REPORT_LENGTH) -> bytearray:
    packet = _blank_packet(report_len)
    packet[2] = HID_HEAD_FILE
    packet[3] = HID_OP_FILE_MD5
    p32le(packet, 4, report_len)
    return packet


def parse_file_md5_response(response: bytes | bytearray) -> FileMd5Response:
    if len(response) < 40:
        raise ProtocolError("file MD5 response is shorter than 40 bytes")
    if response[2] != HID_HEAD_FILE or response[3] != HID_OP_FILE_MD5:
        raise ProtocolError("unexpected file MD5 response class")
    return FileMd5Response(
        status=response[13],
        file_size=u32le(response, 8),
        length=response[14],
        digest=bytes(response[24:40]),
        raw=bytes(response),
    )


def build_serial_write_packet(
    report_len: int,
    serial_number: str,
    *,
    subtype: int = 0,
) -> bytearray:
    if not serial_number:
        raise ProtocolError("serial number must not be empty")
    if len(serial_number) > 31:
        raise ProtocolError("serial number exceeds 31 characters")
    try:
        raw_serial = serial_number.encode("ascii")
    except UnicodeEncodeError as exc:
        raise ProtocolError("serial number must be ASCII") from exc
    if any(byte < 0x20 or byte > 0x7E for byte in raw_serial):
        raise ProtocolError("serial number contains control characters")
    if not 0 <= int(subtype) <= 255:
        raise ProtocolError("serial write subtype must be one byte")
    packet = _blank_packet(report_len)
    packet[2] = HID_SERIAL_CLASS
    packet[3] = int(subtype)
    p32le(packet, 4, report_len)
    p32le(packet, 20, len(raw_serial) * 2)
    for index, byte in enumerate(raw_serial):
        packet[24 + index * 2] = byte
    return packet


def parse_serial_write_packet(packet: bytes | bytearray) -> SerialWriteFrame:
    raw = bytes(packet)
    if len(raw) < 24 or raw[2] != HID_SERIAL_CLASS:
        raise ProtocolError("unexpected serial write frame")
    length = u32le(raw, 20)
    if length == 0 or length % 2 != 0 or 24 + length > len(raw):
        raise ProtocolError("invalid serial write length")
    chars = bytes(raw[24 + index] for index in range(0, length, 2))
    serial = chars.decode("ascii", "replace").split("\x00", 1)[0]
    return SerialWriteFrame(
        subtype=raw[3],
        serial_number=serial,
        length=length,
        raw=raw,
    )


def build_upload_start_packet(
    report_len: int,
    file_size: int,
    file_type: int,
    flag: int,
    md5: bytes | bytearray = b"",
    *,
    subtype: int = HID_UPLOAD_START,
) -> bytearray:
    digest = bytes(md5)
    if len(digest) > 33:
        raise ProtocolError("upload MD5 length must not exceed 33")
    if file_size < 0 or not 0 <= file_type <= 255 or not 0 <= flag <= 255:
        raise ProtocolError("invalid upload start field")
    if not 0 <= int(subtype) <= 255:
        raise ProtocolError("upload subtype must be one byte")
    packet = _blank_packet(report_len)
    packet[2] = HID_HEAD_FILE
    packet[3] = int(subtype)
    p32le(packet, 4, report_len)
    p32le(packet, 8, file_size)
    packet[12] = file_type
    packet[13] = flag
    packet[14] = len(digest)
    packet[24:24 + len(digest)] = digest
    return packet


def parse_upload_start_packet(packet: bytes | bytearray) -> UploadStartFrame:
    raw = bytes(packet)
    if len(raw) < 24 or raw[2] != HID_HEAD_FILE or raw[3] != HID_UPLOAD_START:
        raise ProtocolError("unexpected upload start frame")
    length = raw[14]
    if length > 33 or 24 + length > len(raw):
        raise ProtocolError("invalid upload MD5 length")
    return UploadStartFrame(
        file_size=u32le(raw, 8),
        file_type=raw[12],
        flag=raw[13],
        md5_length=length,
        md5=bytes(raw[24:24 + length]),
        raw=raw,
    )


def build_upload_info_packet(
    report_len: int,
    file_size: int,
    filename: str = "",
) -> bytearray:
    raw_name = filename.encode("utf-8")
    if len(raw_name) > 255:
        raise ProtocolError("upload filename exceeds 255 bytes")
    if b"\x00" in raw_name:
        raise ProtocolError("upload filename must not contain NUL bytes")
    if file_size < 0:
        raise ProtocolError("upload file size must not be negative")
    packet = _blank_packet(report_len)
    packet[2] = HID_HEAD_FILE
    packet[3] = HID_UPLOAD_INFO
    p32le(packet, 4, report_len)
    p32le(packet, 12, file_size)
    if raw_name:
        packet[18] = 1
        packet[24:24 + len(raw_name)] = raw_name
    return packet


def parse_upload_info_packet(packet: bytes | bytearray) -> UploadInfoFrame:
    raw = bytes(packet)
    if len(raw) < 24 or raw[2] != HID_HEAD_FILE or raw[3] != HID_UPLOAD_INFO:
        raise ProtocolError("unexpected upload info frame")
    raw_name = bytes(raw[24:])
    raw_name = raw_name.split(b"\x00", 1)[0]
    return UploadInfoFrame(
        file_size=u32le(raw, 12),
        store_name=raw[18] == 1,
        filename=raw_name.decode("utf-8", "replace"),
        raw=raw,
    )


def build_upload_data_packet(
    report_len: int,
    chunk_index: int,
    total_chunks: int,
    file_type: int,
    flag: int,
    data: bytes | bytearray,
) -> bytearray:
    payload = bytes(data)
    if len(payload) > report_len - 24:
        raise ProtocolError("upload chunk exceeds report capacity")
    if chunk_index < 0 or total_chunks <= 0 or chunk_index >= total_chunks:
        raise ProtocolError("invalid upload chunk index")
    if not 0 <= file_type <= 255 or not 0 <= flag <= 255:
        raise ProtocolError("invalid upload data field")
    packet = _blank_packet(report_len)
    packet[2] = HID_HEAD_FILE
    packet[3] = HID_UPLOAD_DATA
    p32le(packet, 4, report_len)
    p32le(packet, 8, chunk_index)
    p32le(packet, 12, total_chunks)
    packet[16] = file_type
    packet[17] = flag
    p32le(packet, 20, len(payload))
    packet[24:24 + len(payload)] = payload
    return packet


def parse_upload_data_packet(packet: bytes | bytearray) -> UploadDataFrame:
    raw = bytes(packet)
    if len(raw) < 24 or raw[2] != HID_HEAD_FILE or raw[3] != HID_UPLOAD_DATA:
        raise ProtocolError("unexpected upload data frame")
    length = u32le(raw, 20)
    if length > len(raw) - 24:
        raise ProtocolError("upload data length exceeds report size")
    return UploadDataFrame(
        chunk_index=u32le(raw, 8),
        total_chunks=u32le(raw, 12),
        file_type=raw[16],
        flag=raw[17],
        length=length,
        data=bytes(raw[24:24 + length]),
        raw=raw,
    )
