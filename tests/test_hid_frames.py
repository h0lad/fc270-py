from __future__ import annotations

import struct

import pytest

import ft270
from ft270 import (
    DangerousFeatureBlockedError,
    FC270,
    FC270Error,
    FileMd5Response,
    HidStatusResponse,
    ProtocolError,
    SerialWriteFrame,
    UploadDataFrame,
    UploadInfoFrame,
    UploadStartFrame,
    build_file_md5_packet,
    build_hid_token_packet,
    build_serial_write_packet,
    build_upload_data_packet,
    build_upload_info_packet,
    build_upload_start_packet,
    parse_file_md5_response,
    parse_hid_status_response,
    parse_serial_write_packet,
    parse_upload_data_packet,
    parse_upload_info_packet,
    parse_upload_start_packet,
)
from ft270.constants import (
    HID_HEAD_COMMAND,
    HID_HEAD_FILE,
    HID_OP_COMMAND,
    HID_OP_FILE_MD5,
    STATUS_ACK,
)


def _frame(size: int = 64) -> bytearray:
    return bytearray(size)


def _hid_status_frame(status: int = STATUS_ACK) -> bytes:
    packet = _frame()
    packet[2] = HID_HEAD_COMMAND
    packet[3] = HID_OP_COMMAND
    packet[12] = status
    return bytes(packet)


def test_reexports() -> None:
    assert ft270.HidStatusResponse is HidStatusResponse
    assert ft270.parse_upload_data_packet is parse_upload_data_packet


@pytest.mark.parametrize(
    ("status", "ok", "text"),
    [(STATUS_ACK, True, "8 (ACK)"), (7, True, "7 (FINISH)"), (9, False, "9 (NAK)"), (250, False, "250 (?)")],
)
def test_hid_status_response(status: int, ok: bool, text: str) -> None:
    parsed = HidStatusResponse(status=status, raw=b"raw")
    assert parsed.ok is ok
    assert parsed.status_text == text


@pytest.mark.parametrize(
    ("status", "ok", "text"),
    [(STATUS_ACK, True, "8 (ACK)"), (10, False, "10 (ERROR)"), (250, False, "250 (?)")],
)
def test_file_md5_response(status: int, ok: bool, text: str) -> None:
    parsed = FileMd5Response(status=status, file_size=1, length=16, digest=b"d" * 16, raw=b"raw")
    assert parsed.ok is ok
    assert parsed.status_text == text


def test_build_hid_token_packet() -> None:
    packet = build_hid_token_packet(64, "query")
    assert packet[2] == HID_HEAD_COMMAND
    assert packet[3] == HID_OP_COMMAND
    assert struct.unpack_from("<I", packet, 4)[0] == 64
    assert bytes(packet[12:17]) == b"query"
    assert bytes(packet) == bytes(build_hid_token_packet(64, b"query"))


@pytest.mark.parametrize(
    ("report_len", "token", "message"),
    [
        (64, "", "must not be empty"),
        (64, b"a\x00b", "must not contain NUL bytes"),
        (13, "abcdef", "exceeds report capacity"),
        (63, "a", "at least 64"),
    ],
)
def test_build_hid_token_packet_errors(report_len: int, token: str | bytes, message: str) -> None:
    with pytest.raises((ProtocolError, ValueError), match=message):
        build_hid_token_packet(report_len, token)


def test_parse_hid_status_response() -> None:
    packet = _hid_status_frame(7)
    parsed = parse_hid_status_response(packet)
    assert isinstance(parsed, HidStatusResponse)
    assert parsed.status == 7
    assert parsed.raw == packet
    assert parsed.ok is True


@pytest.mark.parametrize(
    ("packet", "message"),
    [
        (_frame(12), "shorter than 13"),
        (_frame(64), "unexpected HID status response class"),
    ],
)
def test_parse_hid_status_response_errors(packet: bytearray, message: str) -> None:
    with pytest.raises(ProtocolError, match=message):
        parse_hid_status_response(packet)


def test_parse_hid_status_response_wrong_op() -> None:
    packet = _frame()
    packet[2] = HID_HEAD_COMMAND
    packet[3] = ord("X")
    with pytest.raises(ProtocolError, match="unexpected HID status response class"):
        parse_hid_status_response(packet)


def test_file_md5_packet() -> None:
    packet = build_file_md5_packet()
    assert len(packet) == 2048
    assert packet[2] == HID_HEAD_FILE
    assert packet[3] == HID_OP_FILE_MD5
    assert struct.unpack_from("<I", packet, 4)[0] == 2048
    assert build_file_md5_packet(64)[4:8] == struct.pack("<I", 64)
    with pytest.raises(ValueError, match="at least 64"):
        build_file_md5_packet(10)


def test_parse_file_md5_response() -> None:
    packet = _frame(64)
    packet[2] = HID_HEAD_FILE
    packet[3] = HID_OP_FILE_MD5
    struct.pack_into("<I", packet, 8, 1234)
    packet[13] = STATUS_ACK
    packet[14] = 16
    packet[24:40] = b"a" * 16
    parsed = parse_file_md5_response(packet)
    assert isinstance(parsed, FileMd5Response)
    assert (parsed.status, parsed.file_size, parsed.length, parsed.digest) == (
        STATUS_ACK,
        1234,
        16,
        b"a" * 16,
    )
    assert parsed.raw == bytes(packet)
    assert parsed.ok is True


@pytest.mark.parametrize(
    ("packet", "message"),
    [
        (_frame(39), "shorter than 40"),
        (_frame(64), "unexpected file MD5 response class"),
    ],
)
def test_parse_file_md5_response_errors(packet: bytearray, message: str) -> None:
    with pytest.raises(ProtocolError, match=message):
        parse_file_md5_response(packet)


def test_parse_file_md5_response_wrong_op() -> None:
    packet = _frame(64)
    packet[2] = HID_HEAD_FILE
    with pytest.raises(ProtocolError, match="unexpected file MD5 response class"):
        parse_file_md5_response(packet)


def test_build_serial_write_packet() -> None:
    packet = build_serial_write_packet(64, "AB1", subtype=5)
    assert (packet[2], packet[3]) == (ord("D"), 5)
    assert struct.unpack_from("<I", packet, 4)[0] == 64
    assert struct.unpack_from("<I", packet, 20)[0] == 6
    assert bytes(packet[24:30]) == b"A\x00B\x001\x00"
    assert build_serial_write_packet(64, "AB1")[3] == 0


@pytest.mark.parametrize(
    ("serial", "subtype", "message"),
    [
        ("", 0, "must not be empty"),
        ("A" * 32, 0, "exceeds 31"),
        ("é", 0, "must be ASCII"),
        ("\x1f", 0, "control characters"),
        ("\x7f", 0, "control characters"),
        ("A", -1, "must be one byte"),
        ("A", 256, "must be one byte"),
    ],
)
def test_build_serial_write_packet_errors(serial: str, subtype: int, message: str) -> None:
    with pytest.raises(ProtocolError, match=message):
        build_serial_write_packet(64, serial, subtype=subtype)


def test_parse_serial_write_packet() -> None:
    packet = build_serial_write_packet(64, "SN42", subtype=3)
    parsed = parse_serial_write_packet(packet)
    assert isinstance(parsed, SerialWriteFrame)
    assert (parsed.subtype, parsed.serial_number, parsed.length) == (3, "SN42", 8)
    assert parsed.raw == bytes(packet)

    trailing = _frame(64)
    trailing[2] = ord("D")
    struct.pack_into("<I", trailing, 20, 6)
    trailing[24:30] = b"A\x00B\x00\x00\x00"
    assert parse_serial_write_packet(trailing).serial_number == "AB"


@pytest.mark.parametrize(
    ("packet", "message"),
    [
        (_frame(23), "unexpected serial write frame"),
        (_frame(24), "invalid serial write length"),
    ],
)
def test_parse_serial_write_packet_errors(packet: bytearray, message: str) -> None:
    if len(packet) == 24:
        packet[2] = ord("D")
    with pytest.raises(ProtocolError, match=message):
        parse_serial_write_packet(packet)


@pytest.mark.parametrize("length", [0, 3, 50])
def test_parse_serial_write_packet_bad_length(length: int) -> None:
    packet = _frame(64)
    packet[2] = ord("D")
    struct.pack_into("<I", packet, 20, length)
    with pytest.raises(ProtocolError, match="invalid serial write length"):
        parse_serial_write_packet(packet)


def test_upload_start_packet_roundtrip() -> None:
    digest = bytes(range(16))
    packet = build_upload_start_packet(64, 1234, 2, 1, digest, subtype=ord("M"))
    assert (packet[2], packet[3], packet[12], packet[13], packet[14]) == (ord("F"), ord("M"), 2, 1, 16)
    assert struct.unpack_from("<I", packet, 8)[0] == 1234
    assert bytes(packet[24:40]) == digest
    parsed = parse_upload_start_packet(packet)
    assert isinstance(parsed, UploadStartFrame)
    assert (parsed.file_size, parsed.file_type, parsed.flag, parsed.md5_length, parsed.md5) == (
        1234,
        2,
        1,
        16,
        digest,
    )
    assert parsed.raw == bytes(packet)
    assert build_upload_start_packet(64, 0, 0, 0)[14] == 0


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"md5": b"x" * 34}, "must not exceed 33"),
        ({"file_size": -1}, "invalid upload start field"),
        ({"file_type": -1}, "invalid upload start field"),
        ({"file_type": 256}, "invalid upload start field"),
        ({"flag": -1}, "invalid upload start field"),
        ({"flag": 256}, "invalid upload start field"),
        ({"subtype": -1}, "upload subtype must be one byte"),
        ({"subtype": 256}, "upload subtype must be one byte"),
    ],
)
def test_build_upload_start_packet_errors(kwargs: dict[str, object], message: str) -> None:
    params = {"report_len": 64, "file_size": 1, "file_type": 1, "flag": 1}
    params.update(kwargs)
    with pytest.raises(ProtocolError, match=message):
        build_upload_start_packet(**params)


@pytest.mark.parametrize(
    ("packet", "message"),
    [
        (_frame(23), "unexpected upload start frame"),
        (_frame(64), "unexpected upload start frame"),
    ],
)
def test_parse_upload_start_packet_bad_frame(packet: bytearray, message: str) -> None:
    with pytest.raises(ProtocolError, match=message):
        parse_upload_start_packet(packet)


def test_parse_upload_start_packet_bad_subtype() -> None:
    packet = _frame(64)
    packet[2] = HID_HEAD_FILE
    with pytest.raises(ProtocolError, match="unexpected upload start frame"):
        parse_upload_start_packet(packet)


@pytest.mark.parametrize(("length", "size", "message"), [(34, 64, "invalid upload MD5 length"), (20, 40, "invalid upload MD5 length")])
def test_parse_upload_start_packet_bad_md5_length(length: int, size: int, message: str) -> None:
    packet = _frame(size)
    packet[2] = HID_HEAD_FILE
    packet[3] = ord("M")
    packet[14] = length
    with pytest.raises(ProtocolError, match=message):
        parse_upload_start_packet(packet)


def test_upload_info_packet_roundtrip() -> None:
    packet = build_upload_info_packet(64, 99, "fw.bin")
    assert (packet[2], packet[3], packet[18]) == (ord("F"), ord("I"), 1)
    assert struct.unpack_from("<I", packet, 12)[0] == 99
    assert bytes(packet[24:30]) == b"fw.bin"
    parsed = parse_upload_info_packet(packet)
    assert isinstance(parsed, UploadInfoFrame)
    assert (parsed.file_size, parsed.store_name, parsed.filename) == (99, True, "fw.bin")
    assert parsed.raw == bytes(packet)

    empty = build_upload_info_packet(64, 5)
    assert empty[18] == 0
    parsed_empty = parse_upload_info_packet(empty)
    assert (parsed_empty.store_name, parsed_empty.filename) == (False, "")

    terminated = bytearray(packet)
    terminated[30] = 0
    assert parse_upload_info_packet(terminated).filename == "fw.bin"


@pytest.mark.parametrize(
    ("filename", "size", "message"),
    [
        ("x" * 256, 1, "exceeds 255 bytes"),
        ("a\x00b", 1, "must not contain NUL bytes"),
        ("ok", -1, "must not be negative"),
    ],
)
def test_build_upload_info_packet_errors(filename: str, size: int, message: str) -> None:
    with pytest.raises(ProtocolError, match=message):
        build_upload_info_packet(64, size, filename)


@pytest.mark.parametrize(
    ("packet", "message"),
    [
        (_frame(23), "unexpected upload info frame"),
        (_frame(64), "unexpected upload info frame"),
    ],
)
def test_parse_upload_info_packet_bad_frame(packet: bytearray, message: str) -> None:
    with pytest.raises(ProtocolError, match=message):
        parse_upload_info_packet(packet)


def test_parse_upload_info_packet_bad_subtype() -> None:
    packet = _frame(64)
    packet[2] = HID_HEAD_FILE
    with pytest.raises(ProtocolError, match="unexpected upload info frame"):
        parse_upload_info_packet(packet)


def test_upload_data_packet_roundtrip() -> None:
    packet = build_upload_data_packet(64, 2, 5, 3, 1, b"hello")
    assert (packet[2], packet[3], packet[16], packet[17]) == (ord("F"), ord("D"), 3, 1)
    assert struct.unpack_from("<II", packet, 8) == (2, 5)
    assert struct.unpack_from("<I", packet, 20)[0] == 5
    assert bytes(packet[24:29]) == b"hello"
    parsed = parse_upload_data_packet(packet)
    assert isinstance(parsed, UploadDataFrame)
    assert (parsed.chunk_index, parsed.total_chunks, parsed.file_type, parsed.flag, parsed.length, parsed.data) == (
        2,
        5,
        3,
        1,
        5,
        b"hello",
    )
    assert parsed.raw == bytes(packet)


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"chunk_index": 0, "total_chunks": 1, "file_type": 0, "flag": 0, "data": b"x" * 41}, "exceeds report capacity"),
        ({"chunk_index": -1, "total_chunks": 1, "file_type": 0, "flag": 0, "data": b""}, "invalid upload chunk index"),
        ({"chunk_index": 0, "total_chunks": 0, "file_type": 0, "flag": 0, "data": b""}, "invalid upload chunk index"),
        ({"chunk_index": 1, "total_chunks": 1, "file_type": 0, "flag": 0, "data": b""}, "invalid upload chunk index"),
        ({"chunk_index": 0, "total_chunks": 1, "file_type": 256, "flag": 0, "data": b""}, "invalid upload data field"),
        ({"chunk_index": 0, "total_chunks": 1, "file_type": 0, "flag": -1, "data": b""}, "invalid upload data field"),
    ],
)
def test_build_upload_data_packet_errors(kwargs: dict[str, object], message: str) -> None:
    with pytest.raises(ProtocolError, match=message):
        build_upload_data_packet(64, **kwargs)


@pytest.mark.parametrize(
    ("packet", "message"),
    [
        (_frame(23), "unexpected upload data frame"),
        (_frame(64), "unexpected upload data frame"),
    ],
)
def test_parse_upload_data_packet_bad_frame(packet: bytearray, message: str) -> None:
    with pytest.raises(ProtocolError, match=message):
        parse_upload_data_packet(packet)


def test_parse_upload_data_packet_bad_subtype() -> None:
    packet = _frame(64)
    packet[2] = HID_HEAD_FILE
    with pytest.raises(ProtocolError, match="unexpected upload data frame"):
        parse_upload_data_packet(packet)


def test_parse_upload_data_packet_bad_length() -> None:
    packet = _frame(64)
    packet[2] = HID_HEAD_FILE
    packet[3] = ord("D")
    struct.pack_into("<I", packet, 20, 41)
    with pytest.raises(ProtocolError, match="exceeds report size"):
        parse_upload_data_packet(packet)


class FakeTransport:
    def __init__(self, responses: list[bytes]) -> None:
        self.report_len = 64
        self.responses = responses
        self.packets: list[bytes] = []

    def transact(self, packet: bytes | bytearray) -> bytes:
        self.packets.append(bytes(packet))
        return self.responses.pop(0)


class FakeFiles:
    def __init__(self, size: int = 32) -> None:
        self.size = size
        self.opened: list[str] = []
        self.closed = 0

    def open(self, path: str) -> object:
        self.opened.append(path)
        return type("Info", (), {"size": self.size})()

    def close(self) -> None:
        self.closed += 1


def _md5_response(status: int, size: int, digest: bytes = b"d" * 16) -> bytes:
    packet = _frame(64)
    packet[2] = HID_HEAD_FILE
    packet[3] = HID_OP_FILE_MD5
    struct.pack_into("<I", packet, 8, size)
    packet[13] = status
    packet[14] = 16
    packet[24:40] = digest
    return bytes(packet)


def test_client_hid_status() -> None:
    transport = FakeTransport([_hid_status_frame(7)])
    client = FC270(transport, files=FakeFiles())
    parsed = client.hid_status()
    assert parsed.status == 7
    assert parsed.ok is True
    assert transport.packets[0] == bytes(build_hid_token_packet(64, "query hid status"))


def test_client_file_md5_success() -> None:
    transport = FakeTransport([_md5_response(STATUS_ACK, 32)])
    files = FakeFiles(32)
    client = FC270(transport, files=files)
    assert client.file_md5("/data/config.ini") == b"d" * 16
    assert files.opened == ["/data/config.ini"]
    assert files.closed == 1
    assert transport.packets == [bytes(build_file_md5_packet(64))]


def test_client_file_md5_error_and_mismatch() -> None:
    transport = FakeTransport([_md5_response(10, 32), _md5_response(STATUS_ACK, 16)])
    files = FakeFiles(32)
    client = FC270(transport, files=files)
    with pytest.raises(FC270Error, match="failed with status 10 \\(ERROR\\)"):
        client.file_md5("/a")
    with pytest.raises(FC270Error, match="size mismatch for '/a': 16 != 32"):
        client.file_md5("/a")
    assert files.closed == 2


def test_client_blocked_operations() -> None:
    client = FC270(FakeTransport([]), files=FakeFiles())
    for call in (
        lambda: client.write_serial_number("SN"),
        lambda: client.hid_upload(b"frame"),
    ):
        with pytest.raises(DangerousFeatureBlockedError):
            call()
