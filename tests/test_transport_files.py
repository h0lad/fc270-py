from __future__ import annotations

import errno
import struct
from pathlib import Path
from types import SimpleNamespace

import pytest

from ft270.crc import crc16_xmodem
from ft270.errors import (
    CrcError,
    DeviceNotFoundError,
    FileTooLargeError,
    FileTransferError,
    PermissionDeniedError,
    ProtocolError,
    TransportError,
)
from ft270.files import (
    MtdPartition,
    RemoteFileSystem,
    normalize_hid_path,
    parse_mtd_text,
)
from ft270.protocol import u32le
from ft270.transport import (
    HidTransport,
    _translate_usb_error,
    dispose_device,
    find_device,
    get_report_descriptor,
    read_config_descriptor,
    read_device_descriptor_raw,
    read_string_descriptor,
    read_sysfs_descriptors,
    safe_ctrl_transfer,
)


class FakeDev:
    def __init__(self, responses: list[object] | None = None) -> None:
        self.responses = list(responses or [])
        self.calls: list[tuple[int, int, int, int, object]] = []
        self.bus = 1
        self.address = 15
        self.idVendor = 0x2E7E
        self.idProduct = 0x0877

    def ctrl_transfer(
        self,
        request_type: int,
        request: int,
        value: int,
        index: int,
        data_or_length: object,
        timeout: int | None = None,
    ) -> object:
        self.calls.append((request_type, request, value, index, data_or_length))
        response = self.responses.pop(0)
        if isinstance(response, BaseException):
            raise response
        return response


class FakeBackend:
    def __init__(self, result: object) -> None:
        self.result = result
        self.calls: list[tuple[int, int]] = []

    def find(self, idVendor: int, idProduct: int) -> object:
        self.calls.append((idVendor, idProduct))
        if isinstance(self.result, BaseException):
            raise self.result
        return self.result


def test_error_translation_and_safe_ctrl_transfer() -> None:
    assert isinstance(_translate_usb_error(PermissionError("x")), PermissionDeniedError)
    err = OSError(errno.EACCES, "denied")
    assert isinstance(_translate_usb_error(err), PermissionDeniedError)
    timeout_err = OSError(errno.ETIMEDOUT, "timeout")
    assert isinstance(_translate_usb_error(timeout_err), TransportError)
    generic_os = OSError(errno.EIO, "io")
    translated = _translate_usb_error(generic_os)
    assert isinstance(translated, TransportError)
    assert "USB control transfer failed" in str(translated)
    assert isinstance(_translate_usb_error(ValueError("x")), TransportError)
    dev = FakeDev([b"abc"])
    assert safe_ctrl_transfer(dev, 0x80, 6, 1, 2, 8) == b"abc"
    failing = FakeDev([OSError(errno.EACCES, "no")])
    with pytest.raises(PermissionDeniedError):
        safe_ctrl_transfer(failing, 0x80, 6, 1, 2, 8)


def test_hid_transport_set_get_and_crc() -> None:
    dev = FakeDev([None, b""])
    transport = HidTransport(dev, 2, 2048)
    assert transport.interface == 2
    assert transport.report_len == 2048
    struct.unpack("<H", transport.finalize(bytearray(2048))[0:2])
    payload = bytearray(2048)
    payload[2] = ord("V")
    response = bytearray(2048)
    response[2] = ord("V")
    response[0:2] = struct.pack("<H", crc16_xmodem(bytes(response)[2:]))
    dev2 = FakeDev([None, bytes(response)])
    transport2 = HidTransport(dev2, 2, 2048)
    result = transport2.transact(payload)
    assert result[2] == ord("V")
    assert dev2.calls[0][0] == 0x21
    assert dev2.calls[0][2] == 0x0300
    assert dev2.calls[0][3] == 2
    assert dev2.calls[1][0] == 0xA1
    with pytest.raises(ValueError):
        HidTransport(dev, 2, 32)
    with pytest.raises(ValueError):
        HidTransport(dev, 2, 2048, set_type="bad")
    with pytest.raises(ValueError):
        HidTransport(dev, 2, 2048, get_type="bad")


def test_hid_transport_error_paths_and_verification_toggle() -> None:
    dev = FakeDev([None, b"short"])
    transport = HidTransport(dev, 2, 64)
    with pytest.raises(CrcError):
        transport.transact(bytearray(64))
    bad_crc = bytes([1, 0]) + bytes(62)
    dev2 = FakeDev([None, bad_crc])
    with pytest.raises(CrcError):
        HidTransport(dev2, 2, 64).transact(bytearray(64))
    dev3 = FakeDev([None, bad_crc])
    result = HidTransport(dev3, 2, 64, verify_crc=False).transact(bytearray(64))
    assert len(result) == 64
    long_response = bytes([0xAA] * 100)
    dev4 = FakeDev([None, long_response])
    result4 = HidTransport(dev4, 2, 64, verify_crc=False).transact(bytearray(64))
    assert result4 == bytes([0xAA] * 64)
    short_set = FakeDev([1])
    with pytest.raises(TransportError):
        HidTransport(short_set, 2, 64, verify_crc=False).transact(bytearray(64))
    timeout_dev = FakeDev([None, TimeoutError("t")])
    with pytest.raises(TransportError):
        HidTransport(timeout_dev, 2, 64, verify_crc=False).transact(bytearray(64))
    err_dev = FakeDev([OSError(errno.EIO, "e"), b""])
    with pytest.raises(TransportError):
        HidTransport(err_dev, 2, 64, verify_crc=False).transact(bytearray(64))
    ok_response = bytes(64)
    ok_dev = FakeDev([None, ok_response])
    assert HidTransport(ok_dev, 2, 64, verify_crc=False).transact(bytearray(64)) == ok_response
    none_dev = FakeDev([None, None])
    assert HidTransport(none_dev, 2, 64, verify_crc=False).transact(bytearray(64)) == bytes(64)
    set_none_dev = FakeDev([64, None])

    assert HidTransport(set_none_dev, 2, 64, verify_crc=False).transact(bytearray(64)) is not None


def test_dispose_device_and_hid_transport_close(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import usb.util

    disposed: list[object] = []
    monkeypatch.setattr(usb.util, "dispose_resources", disposed.append)
    dev = FakeDev()
    dispose_device(dev)
    assert disposed == [dev]
    HidTransport(dev, 2, 64).close()
    assert disposed == [dev, dev]


def test_find_device_paths(monkeypatch: pytest.MonkeyPatch) -> None:
    found = FakeDev()
    backend = FakeBackend(found)
    assert find_device(backend=backend) is found
    assert backend.calls == [(0x2E7E, 0x0877)]
    missing_backend = FakeBackend(None)
    with pytest.raises(DeviceNotFoundError):
        find_device(backend=missing_backend)
    error_backend = FakeBackend(OSError(errno.EACCES, "denied"))
    with pytest.raises(PermissionDeniedError):
        find_device(backend=error_backend)

    import usb.core

    calls: list[tuple[int, int]] = []

    def fake_find(idVendor: int, idProduct: int) -> object:
        calls.append((idVendor, idProduct))
        return found

    monkeypatch.setattr(usb.core, "find", fake_find)
    assert find_device() is found
    assert calls == [(0x2E7E, 0x0877)]


def test_sysfs_and_descriptor_reads(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    raw = bytearray(18 + 9)
    raw[0] = 18
    raw[1] = 1
    raw[18] = 9
    raw[19] = 2
    raw[20:22] = struct.pack("<H", 9)
    device_dir = tmp_path / "1-1"
    device_dir.mkdir()
    (device_dir / "idVendor").write_text("2e7e\n")
    (device_dir / "idProduct").write_text("0877\n")
    (device_dir / "busnum").write_text("1\n")
    (device_dir / "devnum").write_text("15\n")
    (device_dir / "descriptors").write_bytes(bytes(raw))
    monkeypatch.setattr("ft270.transport.SYSFS_USB_DEVICES", tmp_path)
    dev = FakeDev()
    assert read_sysfs_descriptors(dev) == bytes(raw)
    other = FakeDev()
    other.bus = 2
    assert read_sysfs_descriptors(other) is None
    other2 = FakeDev()
    other2.address = 99
    assert read_sysfs_descriptors(other2) is None
    other3 = FakeDev()
    other3.bus = None
    other3.address = None
    assert read_sysfs_descriptors(other3) == bytes(raw)
    (device_dir / "idVendor").write_text("nothex")
    assert read_sysfs_descriptors(dev) is None
    (device_dir / "idVendor").write_text("ffff")
    assert read_sysfs_descriptors(dev) is None
    (device_dir / "idVendor").write_text("2e7e")
    (device_dir / "idProduct").write_text("ffff")
    assert read_sysfs_descriptors(dev) is None
    (device_dir / "idProduct").write_text("0877")
    (device_dir / "descriptors").unlink()
    assert read_sysfs_descriptors(dev) is None
    monkeypatch.setattr("ft270.transport.SYSFS_USB_DEVICES", tmp_path / "missing")
    assert read_sysfs_descriptors(dev) is None
    (device_dir / "descriptors").write_bytes(bytes(raw))
    monkeypatch.setattr("ft270.transport.SYSFS_USB_DEVICES", tmp_path)
    assert read_config_descriptor(dev) == bytes(raw)

    monkeypatch.setattr("ft270.transport.SYSFS_USB_DEVICES", tmp_path / "missing")
    config_only = bytes([9, 2, 20, 0, 1, 1, 0, 0x80, 250]) + bytes(11)
    head = bytes([9, 2]) + struct.pack("<H", 20) + bytes(5)
    fallback = FakeDev(responses=[head, config_only])
    assert read_config_descriptor(fallback) == config_only
    bad_head = FakeDev([bytes([9, 1]) + bytes(7)])
    with pytest.raises(ProtocolError):
        read_config_descriptor(bad_head)
    too_large_head = bytes([9, 2]) + struct.pack("<H", 4097) + bytes(5)
    with pytest.raises(TransportError):
        read_config_descriptor(FakeDev([too_large_head]))
    short_data = FakeDev([head, config_only[:4]])
    with pytest.raises(TransportError):
        read_config_descriptor(short_data)


def test_descriptor_and_string_helpers() -> None:
    device_raw = bytes(range(18))
    dev = FakeDev([device_raw])
    assert read_device_descriptor_raw(dev) == device_raw
    with pytest.raises(ProtocolError):
        read_device_descriptor_raw(FakeDev([b"short"]))
    report = bytes([1, 2, 3, 4])
    report_dev = FakeDev([report, report, report])
    assert get_report_descriptor(report_dev, 2, 3) == report
    assert get_report_descriptor(report_dev, 2, None) == report
    assert get_report_descriptor(report_dev, 2, 10) == report + bytes(6)
    string0 = bytes([4, 3, 0x09, 0x04])
    assert read_string_descriptor(FakeDev([string0]), 0) == "\u0409"
    string_item = bytes([8, 3]) + "AB".encode("utf-16le")
    assert read_string_descriptor(FakeDev([string_item]), 4) == "AB"
    with pytest.raises(ProtocolError):
        read_string_descriptor(FakeDev([b"short"]), 4)
    bad_type = bytes([4, 1, 0, 0])
    with pytest.raises(ProtocolError):
        read_string_descriptor(FakeDev([bad_type]), 4)
    partial = bytes([20, 3]) + "CD".encode("utf-16le")
    assert read_string_descriptor(FakeDev([partial]), 4) == "CD"


class FakeFileTransport:
    report_len = 2048

    def __init__(self, files: dict[str, bytes]) -> None:
        self.files = files
        self.opened: list[str] = []
        self.current_path: str | None = None
        self.current_data: bytes = b""
        self.closed = 0
        self.return_short = False
        self.force_error = False
        self.preopen_fail = False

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
            control = packet[12]
            response = bytearray(2048)
            response[2] = ord("F")
            if control == 1:
                hidden = bytes(packet[24:]).split(b"\x00", 1)[0].decode()
                self.opened.append(hidden)
                absolute = self._lookup(hidden)
                data = self.files.get(absolute)
                if self.preopen_fail or data is None:
                    response[13] = 10
                else:
                    self.current_path = absolute
                    self.current_data = data
                    response[8:12] = struct.pack("<I", len(data))
                    response[13] = 8
            else:
                self.closed += 1
                self.current_path = None
                response[13] = 8
            return bytes(response)
        if packet[3] == ord("d"):
            start = u32le(packet, 12)
            size = u32le(packet, 20)
            if self.force_error:
                response = bytearray(24)
                response[2] = ord("F")
                response[17] = 10
                return bytes(response)
            chunk = self.current_data[start:start + size]
            if self.return_short and chunk:
                chunk = chunk[:-1]
            response = bytearray(24 + len(chunk))
            response[2] = ord("F")
            response[17] = 8
            response[24:24 + len(chunk)] = chunk
            return bytes(response)
        raise AssertionError("unexpected op")


def test_normalize_hid_path() -> None:
    assert normalize_hid_path("/dev/foo") == "foo"
    assert normalize_hid_path("/data/config.ini") == "../data/config.ini"
    assert normalize_hid_path("relative") == "relative"
    with pytest.raises(FileTransferError):
        normalize_hid_path("")
    with pytest.raises(FileTransferError):
        normalize_hid_path("a\x00b")
    with pytest.raises(FileTransferError):
        normalize_hid_path("/dev")
    with pytest.raises(FileTransferError):
        normalize_hid_path("/")
    with pytest.raises(FileTransferError):
        normalize_hid_path("dir/")
    with pytest.raises(FileTransferError):
        normalize_hid_path("/" + "x" * 3000)


def test_file_open_close_probe_and_read() -> None:
    files = {"/data/config.ini": b"0123456789"}
    transport = FakeFileTransport(files)
    fs = RemoteFileSystem(transport)
    info = fs.probe("/data/config.ini")
    assert info.ok
    assert info.size == 10
    assert not fs.probe("/data/missing").ok
    assert fs.size("/data/config.ini") == 10
    with pytest.raises(FileTransferError):
        fs.size("/data/missing")
    opened = fs.open("/data/config.ini")
    assert opened.size == 10
    assert opened.status_text == "8 (ACK)"
    assert fs.read_ex("/data/config.ini", preopened_size=10)[0] == b"0123456789"
    fs.close()
    with pytest.raises(FileTransferError):
        fs.open("/data/missing")
    data, truncated, total = fs.read_ex(
        "/data/config.ini",
        preopened_size=10,
    )
    assert data == b"0123456789"
    assert not truncated
    assert total == 10
    chunks: list[tuple[int, int]] = []
    fs2 = RemoteFileSystem(transport, progress=lambda done, size: chunks.append((done, size)))
    assert fs2.read("/data/config.ini") == b"0123456789"
    assert chunks == [(10, 10)]


def test_file_progress_limits_short_chunks_and_text() -> None:
    files = {"/data/big": b"abcdefghij"}
    transport = FakeFileTransport(files)
    progress: list[tuple[int, int]] = []
    fs = RemoteFileSystem(transport, progress=lambda done, size: progress.append((done, size)))
    data, truncated, total = fs.read_ex("/data/big", max_size=5, truncate=True)
    assert data == b"abcde"
    assert truncated
    assert total == 10
    assert progress == [(5, 5)]
    with pytest.raises(FileTooLargeError):
        fs.read_ex("/data/big", max_size=5)
    assert fs.read("/data/big", max_size=50) == b"abcdefghij"
    transport.preopen_fail = True
    with pytest.raises(FileTransferError):
        fs.read_ex("/data/big")
    transport.preopen_fail = False
    transport.force_error = True
    with pytest.raises(ProtocolError):
        fs.read("/data/big")
    transport.force_error = False
    transport.return_short = True
    with pytest.raises(ProtocolError):
        fs.read("/data/big")
    transport.return_short = False
    files["/data/text"] = "héllo".encode()
    fs2 = RemoteFileSystem(transport)
    assert fs2.read_text("/data/text") == "héllo"
    files["/data/bad"] = b"\xff\xfe"
    assert fs2.read_text("/data/bad") == "\ufffd\ufffd"
    assert fs2.read_text("/data/bad", encoding="latin-1", errors="strict") == "ÿþ"


def test_parse_mtd_text_invalid_lines_and_uppercase_hex() -> None:
    text = (
        "dev:    size   erasesize  name\n"
        'mtd0: 000C0000 00020000 "IPL0"\n'
        "garbage line\n"
        'mtd1: 00060000 00020000\n'
        'mtdx: 00060000 00020000 "bad"\n'
    )
    assert parse_mtd_text(text) == (
        MtdPartition(number=0, size=0x000C0000, erasesize=0x00020000, name="IPL0"),
    )
    assert parse_mtd_text("") == ()


def test_list_mtd_shell_fallback_and_no_shell() -> None:
    mtd_table = (
        'mtd0: 000c0000 00020000 "IPL0"\n'
        'mtd1: 00060000 00020000 "IPL_CUST0"\n'
    )
    fs_no_shell = RemoteFileSystem(FakeFileTransport({"/proc/mtd": b""}))
    assert fs_no_shell.shell is None
    assert fs_no_shell.list_mtd() == ()

    calls: list[tuple[str, bool]] = []

    def fake_run(command: str, *, check: bool) -> SimpleNamespace:
        calls.append((command, check))
        return SimpleNamespace(stdout=mtd_table)

    fs = RemoteFileSystem(FakeFileTransport({"/proc/mtd": b""}))
    fs.shell = SimpleNamespace(run=fake_run)
    entries = fs.list_mtd()
    assert calls == [("cat /proc/mtd", True)]
    assert [entry.number for entry in entries] == [0, 1]
    assert entries[1].name == "IPL_CUST0"

    fs_with_proc = RemoteFileSystem(
        FakeFileTransport({"/proc/mtd": mtd_table.encode()})
    )
    fs_with_proc.shell = SimpleNamespace(run=fake_run)
    assert [entry.number for entry in fs_with_proc.list_mtd()] == [0, 1]
    assert calls == [("cat /proc/mtd", True)]


def test_list_mtd_and_dump_mtd(tmp_path: Path) -> None:
    mtd_table = (
        "dev:    size   erasesize  name\n"
        "mtd0: 000c0000 00020000 \"IPL0\"\n"
        "mtd1: 00060000 00020000 \"IPL_CUST0\"\n"
        "not a line\n"
        "mtd2: 00060000 00020000\n"
    )
    files = {"/proc/mtd": mtd_table.encode(), "/dev/mtdblock0": b"PAYLOAD", "/dev/mtdblock1": b"PAYLOAD1", "/dev/mtdblock2": b"PAYLOAD2"}
    transport = FakeFileTransport(files)
    fs = RemoteFileSystem(transport)
    entries = fs.list_mtd()
    assert [entry.number for entry in entries] == [0, 1]
    assert entries[0].name == "IPL0"
    out = tmp_path / "mtd"
    written = fs.dump_mtd(out, partitions=(entries[0],), max_size=100)
    assert written == (out / "mtdblock0.bin",)
    assert (out / "mtdblock0.bin").read_bytes() == b"PAYLOAD"
    written_all = fs.dump_mtd(out, partitions=entries[1:], max_size=100)
    assert len(written_all) == 1
    missing_dir = tmp_path / "missing"
    with pytest.raises(FileTransferError):
        fs.dump_mtd(missing_dir, partitions=(type(entries[0])(number=3, size=1, erasesize=1, name="MISSING"),), max_size=100)
