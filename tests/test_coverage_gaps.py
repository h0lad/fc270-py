from __future__ import annotations

import errno
import struct
from pathlib import Path

import pytest

from ft270.descriptors import (
    _parse_audio_format,
    _parse_hid_descriptor,
    parse_config_descriptor,
    parse_hid_report_descriptor,
)
from ft270.errors import InvalidConfigError, ProtocolError
from ft270.features import parse_bool_value
from ft270.files import RemoteFileSystem
from ft270.raw_vif import parse_vif_info
from ft270.safety import SafetyPolicy
from ft270.shell import RemoteShell
from ft270.transport import HidTransport, read_sysfs_descriptors


def test_private_helpers_and_descriptors_branches() -> None:
    with pytest.raises(InvalidConfigError):
        parse_bool_value(1.5)
    assert parse_vif_info("Bayer: 09\n").bayer_id is None
    with pytest.raises(ProtocolError):
        _parse_hid_descriptor(b"short")
    parsed_hid = _parse_hid_descriptor(bytes([9, 0x21, 0x11, 0x01, 0, 2, 0x22, 4, 0]))
    assert parsed_hid.report_length == 4
    assert _parse_audio_format(bytes(4)) == (None, None, [])
    assert _parse_audio_format(bytes([8, 0x24, 0x02, 1, 2, 2, 16, 0])) == (2, 16, [])
    assert _parse_audio_format(bytes([11, 0x24, 0x02, 1, 2, 2, 16, 2]) + b"\x01\x02\x03") == (2, 16, [197121])
    interface = bytes([9, 4, 0, 0, 0, 0x0E, 1, 0, 0])
    unknown_cs = bytes([4, 0x24, 0x7F, 0])
    audio_interface = bytes([9, 4, 1, 0, 0, 1, 2, 0, 0])
    invalid_audio = bytes([8, 0x24, 0x02, 0x02, 2, 2, 16, 1])
    valid_audio = bytes([14, 0x24, 0x02, 0x01, 1, 2, 16, 0]) + (8000).to_bytes(3, "little") + (96000).to_bytes(3, "little")
    unknown_descriptor = bytes([3, 0x99, 0])
    body = interface + unknown_cs + unknown_descriptor + audio_interface + invalid_audio + valid_audio
    config = bytes([9, 2]) + struct.pack("<H", 9 + len(body)) + bytes([2, 2, 0, 0x80, 250]) + body
    parsed = parse_config_descriptor(config)
    assert parsed.audio_channels == 1
    assert parsed.audio_rates == (8000, 96000)

    with pytest.raises(ProtocolError):
        parse_config_descriptor(bytes([1, 0]) + config)

    no_hid = bytes([9, 2, 18, 0, 1, 1, 0, 0x80, 250]) + interface
    assert parse_config_descriptor(no_hid).hid_interface() is None
    alt_interface = bytes([9, 4, 0, 1, 0, 3, 0, 0, 0])
    real_hid = bytes([9, 4, 3, 0, 0, 3, 0, 0, 0])
    hid_body = alt_interface + real_hid
    hid_config = bytes([9, 2]) + struct.pack("<H", 9 + len(hid_body)) + bytes([2, 1, 0, 0x80, 250]) + hid_body
    found = parse_config_descriptor(hid_config).hid_interface()
    assert found is not None
    assert found.number == 3

    report_with_zero_id = bytes.fromhex("06 00 ff 85 00 09 01 75 08 95 01 B1 02")
    layout = parse_hid_report_descriptor(report_with_zero_id)
    assert layout.report_ids_used is False
    assert layout.lengths[("feature", 0)] == 1


def test_transport_finalize_and_sysfs_branches(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    class Dev:
        def ctrl_transfer(self, *args: object, **kwargs: object) -> object:
            return None

    transport = HidTransport(Dev(), 2, 64)
    finalized = transport.finalize(b"abcdef")
    assert len(finalized) == 64
    assert finalized[2] == ord("c")
    device_dir = tmp_path / "1-1"
    device_dir.mkdir()
    (device_dir / "idVendor").write_text("2e7e")
    (device_dir / "idProduct").write_text("0877")
    (device_dir / "descriptors").write_bytes(b"short")
    monkeypatch.setattr("ft270.transport.SYSFS_USB_DEVICES", tmp_path)
    assert read_sysfs_descriptors(Dev()) is None
    raw = bytearray(18 + 9)
    raw[18] = 9
    raw[19] = 2
    raw[20:22] = struct.pack("<H", 99)
    (device_dir / "descriptors").write_bytes(bytes(raw))
    assert read_sysfs_descriptors(Dev()) is None


def test_shell_and_files_uncovered_branches(monkeypatch: pytest.MonkeyPatch) -> None:
    class Env:
        report_len = 2048
        def __init__(self) -> None:
            self.commands: list[str] = []
        def transact(self, packet: bytes | bytearray) -> bytes:
            self.commands.append(bytes(packet[12:]).split(b"\x00", 1)[0].decode())
            return bytes(2048)

    class Files:
        def read(self, *args: object, **kwargs: object) -> bytes:
            return b""
        def read_text(self, *args: object, **kwargs: object) -> str:
            return ""

    env = Env()
    shell = RemoteShell(env, Files(), policy=SafetyPolicy(allow_shell=True), max_command_length=13)
    with pytest.raises(ValueError):
        shell._stage_base64(b"abc")
    env2 = Env()
    shell2 = RemoteShell(env2, Files(), policy=SafetyPolicy(allow_shell=True), max_command_length=20)
    with pytest.raises(ValueError):
        shell2._upload_short_bytes("/dev/x", b"abc")
    env3 = Env()
    tiny = RemoteShell(env3, Files(), policy=SafetyPolicy(allow_shell=True), max_command_length=5)
    with pytest.raises(ValueError):
        tiny._execute_script_unchecked()

    outputs: list[str] = []
    env4 = Env()
    shell4 = RemoteShell(env4, Files(), policy=SafetyPolicy(allow_shell=True))
    from ft270.shell import ShellResult

    shell4.run = lambda command: ShellResult(command, "out", "", 0)
    lines = iter(["echo hi", "exit"])
    count = shell4.interactive(input_fn=lambda prompt: next(lines), output_fn=outputs.append)
    assert count == 1
    assert outputs == ["out"]


    class FileTransport:
        report_len = 2048
        def transact(self, packet: bytes | bytearray) -> bytes:
            response = bytearray(2048)
            response[2] = ord("F")
            response[13] = 8
            return bytes(response)

    fs = RemoteFileSystem(FileTransport())
    with pytest.raises(Exception):
        fs.read_ex("/data/config.ini", max_size=5, truncate=False, preopened_size=10)
    import ft270.files as files_module

    monkeypatch.setattr(files_module, "parse_file_data_response", lambda response, length: b"x")
    fs2 = RemoteFileSystem(FileTransport())
    with pytest.raises(Exception):
        fs2.read_ex("/data/config.ini", max_size=10, preopened_size=10)
