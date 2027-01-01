from __future__ import annotations

import errno
import hashlib
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace

import pytest

from ft270.audio import AudioManager, parse_alsa_stream0
from ft270.constants import VIDEO_CONTROL_INTERFACE
from ft270.descriptors import XuInfo
from ft270.errors import (
    FileTransferError,
    InvalidConfigError,
    ProtocolError,
    UvcError,
)
from ft270.raw_vif import VifDumper, parse_vif_info
from ft270.safety import SafetyPolicy
from ft270.shell import ShellResult
from ft270.uvc import (
    STANDARD_UNIT_SELECTORS,
    UvcController,
    UvcQueryResult,
    XuControlInfo,
    normalize_guid,
)


def test_parse_alsa_stream0_full_and_edge_lines() -> None:
    text = """\
Playback:
Altset 1
Format: S16_LE
Channels: 2
Endpoint: 0x01 (1 OUT) (ASYNC)
Rates: 16000 bad 32000
Bits: 16
Data packet interval: 1000
Unknown field: value
Capture:
Format: ignored before activation
Interface 4
Altset 1
Format: S16_LE
Channels: 2
Endpoint: 0x83 (3 IN) (ASYNC)
Rates: 48000 44100 oops
Bits: 16
Data packet interval: 1000
Altset 2
Format: S32_LE
Channels: 1
Endpoint: 0x83 (3 IN) (ASYNC)
Rates: 96000
Bits: 32
Data packet interval: 500
Noise line
"""
    streams = parse_alsa_stream0(text)
    assert len(streams) == 3
    first = streams[0]
    assert first.direction == "playback"
    assert first.interface is None
    assert first.altset == 1
    assert first.format == "S16_LE"
    assert first.channels == 2
    assert first.endpoint == "0x01"
    assert first.endpoint_direction == "OUT"
    assert first.rates == (16000, 32000)
    assert first.bits == 16
    assert first.interval_us == 1000
    second = streams[1]
    assert second.direction == "capture"
    assert second.interface == 4
    assert second.altset == 1
    assert second.rates == (48000, 44100)
    third = streams[2]
    assert third.altset == 2
    assert third.rates == (96000,)
    assert third.bits == 32
    assert third.interval_us == 500
    assert parse_alsa_stream0("nothing\n") == ()

    weird = "Capture:\nFormat: foo\nAltset 3\nAltset 4\n"
    weird_streams = parse_alsa_stream0(weird)
    assert len(weird_streams) == 2
    assert [stream.altset for stream in weird_streams] == [3, 4]
    assert weird_streams[0].direction == "capture"


class FakeConfig:
    def __init__(self) -> None:
        self.policy = SafetyPolicy(
            allow_config_writes=True,
            allow_experimental=True,
            confirm=lambda _: True,
        )
        self.calls: list[tuple[str, object, dict[str, object]]] = []
        self.status = SimpleNamespace(audio_sample_rate="48000")
        self.return_value = object()

    def read_status(self) -> object:
        return self.status

    def set_feature(self, name: str, value: object, **kwargs: object) -> object:
        self.calls.append((name, value, kwargs))
        return self.return_value


def test_audio_manager_validation_state_and_set() -> None:
    fake = FakeConfig()
    manager = AudioManager(fake)
    assert manager.validate_rate(16000) == 16000
    assert manager.validate_rate("48000") == 48000
    with pytest.raises(InvalidConfigError):
        manager.validate_rate("abc")
    with pytest.raises(InvalidConfigError):
        manager.validate_rate(32000)
    assert manager.validate_rate(32000, allow_unverified=True) == 32000
    with pytest.raises(InvalidConfigError):
        manager.validate_rate(4000, allow_unverified=True)
    with pytest.raises(InvalidConfigError):
        manager.validate_rate(200000, allow_unverified=True)
    state = manager.state()
    assert state.configured_rate == "48000"
    assert state.host_streams == ()
    state2 = manager.state(
        descriptor_rates=(48000,),
        descriptor_channels=2,
        descriptor_bits=16,
        host_stream_text="Capture:\nInterface 4\nAltset 1\nRates: 48000\n",
    )
    assert state2.descriptor_rates == (48000,)
    assert state2.descriptor_channels == 2
    assert state2.descriptor_bits == 16
    assert len(state2.host_streams) == 1
    result = manager.set_sample_rate(48000)
    assert result is fake.return_value
    assert fake.calls[-1] == (
        "audio_sample_rate",
        48000,
        {"apply": False, "reboot": False, "local_backup_dir": None},
    )
    manager.set_sample_rate(
        32000,
        allow_unverified=True,
        apply=False,
        reboot=True,
        local_backup_dir="backup",
    )
    assert fake.calls[-1][2]["reboot"] is True
    assert fake.calls[-1][2]["local_backup_dir"] == "backup"
    manager.set_sample_rate(
        32000,
        allow_unverified=True,
        apply=True,
        reboot=False,
        local_backup_dir=None,
    )
    assert fake.calls[-1][2]["apply"] is True
    assert STANDARD_UNIT_SELECTORS["brightness"] == 0x02


class FakeControl:
    def __init__(self, responses: list[object]) -> None:
        self.responses = list(responses)
        self.calls: list[tuple[int, int, int, int, object, int | None]] = []

    def ctrl_transfer(
        self,
        request_type: int,
        request: int,
        value: int,
        index: int,
        data_or_length: object,
        timeout: int | None = None,
    ) -> object:
        self.calls.append((request_type, request, value, index, data_or_length, timeout))
        response = self.responses.pop(0)
        if isinstance(response, BaseException):
            raise response
        return response


def test_uvc_queries_and_writes() -> None:
    control = FakeControl(
        [
            b"\x01\x02",
            b"\x03\x04",
            b"\x05\x06",
            b"\x07\x08",
            b"\x10\x00",
            b"\x01",
            b"\x09\x0A",
            b"\x01\x02",
            b"\x01\x02",
            b"\x01",
        ]
    )
    controller = UvcController(control, timeout_ms=123)
    assert controller.get_cur(12, 1, 2) == b"\x01\x02"
    assert controller.get_min(12, 1, 2) == b"\x03\x04"
    assert controller.get_max(12, 1, 2) == b"\x05\x06"
    assert controller.get_res(12, 1, 2) == b"\x07\x08"
    assert controller.get_len(12, 1) == 0x10
    assert controller.get_info(12, 1) == b"\x01"
    assert controller.get_def(12, 1, 2) == b"\x09\x0A"
    result = controller.query(unit=12, selector=1, query=0x81, size=2)
    assert result == UvcQueryResult(unit=12, selector=1, query=0x81, data=b"\x01\x02")
    assert control.calls[0][0] == 0xA1
    assert control.calls[0][2] == 1 << 8
    assert control.calls[0][3] == 12 << 8
    assert control.calls[0][5] == 123
    assert controller.query_named("get_cur", 12, 1, 2).data == b"\x01\x02"
    assert controller.query_named("get_info", 12, 1, 1).data == b"\x01"
    with pytest.raises(ProtocolError):
        controller.query_named("nope", 12, 1, 1)
    with pytest.raises(UvcError):
        controller.query(unit=1, selector=1, query=0x01, size=1)
    with pytest.raises(UvcError):
        controller.query(unit=1, selector=1, query=0x7F, size=1)
    empty_controller = UvcController(FakeControl([None]))
    assert empty_controller.get_cur(1, 1, 0) == b""
    short_controller = UvcController(FakeControl([b"x"]))
    with pytest.raises(UvcError):
        short_controller.get_cur(1, 1, 2)
    set_control = FakeControl([None, 0, b"x", 3, 2])
    setter = UvcController(set_control)
    assert setter.set_cur(1, 2, b"abc") == 3
    with pytest.raises(UvcError):
        setter.set_cur(1, 2, b"abc")
    assert setter.set_cur(1, 2, b"abc") == 3
    assert setter.set_cur(1, 2, b"abc") == 3
    with pytest.raises(UvcError):
        setter.set_cur(1, 2, b"abc")
    assert set_control.calls[0][0] == 0x21
    assert set_control.calls[0][1] == 0x01
    assert set_control.calls[0][2] == 2 << 8
    assert set_control.calls[0][3] == 1 << 8
    assert set_control.calls[0][4] == b"abc"
    failing = UvcController(FakeControl([OSError("boom")]))
    with pytest.raises(UvcError):
        failing.get_cur(1, 1, 1)
    timeout = UvcController(FakeControl([TimeoutError("slow")]))
    with pytest.raises(UvcError):
        timeout.get_cur(1, 1, 1)


class FakeReopenDevice(FakeControl):
    def __init__(self, responses: list[object], *, active: bool | None = None) -> None:
        super().__init__(responses)
        self.detaches: list[int] = []
        self.attaches: list[int] = []
        if active is not None:
            self.is_kernel_driver_active = lambda interface: active

    def detach_kernel_driver(self, interface: int) -> None:
        self.detaches.append(interface)

    def attach_kernel_driver(self, interface: int) -> None:
        self.attaches.append(interface)


def test_uvc_ebusy_reopen_dispose_active_and_detach_paths() -> None:
    busy = OSError(errno.EBUSY, "busy")
    with pytest.raises(UvcError, match="UVC control transfer failed"):
        UvcController(FakeControl([busy])).get_cur(1, 1, 1)
    with pytest.raises(UvcError, match="UVC control transfer failed"):
        UvcController(
            FakeControl([OSError(errno.EIO, "io")]), reopen=lambda: object()
        ).get_cur(1, 1, 1)

    disposals: list[object] = []
    inactive = FakeReopenDevice([b"\x07"], active=False)
    controller = UvcController(
        FakeControl([busy]), reopen=lambda: inactive, dispose=disposals.append
    )
    assert controller.get_cur(1, 1, 1) == b"\x07"
    assert inactive.detaches == []
    assert inactive.attaches == []
    assert disposals == [inactive]
    assert inactive.calls[0][0] == 0xA1

    active_dev = FakeReopenDevice([b"\x08"], active=True)
    reattached = FakeReopenDevice([])
    reopened: list[object] = []

    def reopen() -> FakeReopenDevice:
        reopened.append(None)
        return active_dev if len(reopened) == 1 else reattached

    disposals.clear()
    controller2 = UvcController(
        FakeControl([busy]), reopen=reopen, dispose=disposals.append
    )
    assert controller2.get_cur(2, 3, 1) == b"\x08"
    assert active_dev.detaches == [VIDEO_CONTROL_INTERFACE]
    assert reattached.attaches == [VIDEO_CONTROL_INTERFACE]
    assert disposals == [active_dev, reattached]

    no_active = FakeReopenDevice([b"\x09"])
    disposals.clear()
    controller3 = UvcController(
        FakeControl([busy]), reopen=lambda: no_active, dispose=disposals.append
    )
    assert controller3.get_cur(1, 1, 1) == b"\x09"
    assert no_active.detaches == [VIDEO_CONTROL_INTERFACE]
    assert no_active.attaches == [VIDEO_CONTROL_INTERFACE]
    assert disposals == [no_active, no_active]

    failing = FakeReopenDevice([OSError(errno.EIO, "detached fail")], active=True)
    controller4 = UvcController(
        FakeControl([busy]), reopen=lambda: failing, dispose=disposals.append
    )
    with pytest.raises(UvcError, match="after kernel driver detach"):
        controller4.get_cur(1, 1, 1)
    assert failing.detaches == [VIDEO_CONTROL_INTERFACE]


def test_uvc_xu_helpers() -> None:
    assert normalize_guid("abc") == "{ABC}"
    assert normalize_guid("{abc}") == "{ABC}"
    assert normalize_guid("abc}") == "{ABC}"
    guid = "{11111111-2222-3333-4444-555555555555}"
    xu = XuInfo(
        unit_id=12,
        guid=guid,
        num_controls=2,
        source_pins=(1,),
        bm_controls=b"\x03",
    )
    descriptors = SimpleNamespace(xus=(xu,))
    control = FakeControl([b"\x01", b"\x02"])
    controller = UvcController(control, descriptors)
    assert controller.list_xus() == (xu,)
    assert controller.unit_for_guid("11111111-2222-3333-4444-555555555555") == 12
    with pytest.raises(UvcError):
        controller.unit_for_guid("{00000000-0000-0000-0000-000000000000}")
    assert controller.get_xu(guid, 1, 1) == b"\x01"
    assert controller.get_xu(guid.lower(), 1, 1, query="get_def") == b"\x02"

    controller2 = UvcController(FakeControl([None]), descriptors)
    assert controller2.set_xu(guid, 1, b"\x05") == 1
    missing = UvcController(FakeControl([]), None)
    with pytest.raises(UvcError):
        missing.list_xus()
    with pytest.raises(UvcError):
        missing.unit_for_guid(guid)


class FakeProbeControl:
    def __init__(self, handler: Callable[[int, int, object], object]) -> None:
        self.handler = handler
        self.calls: list[tuple[int, int, int, int, object]] = []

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
        response = self.handler(request, value, data_or_length)
        if isinstance(response, BaseException):
            raise response
        return response


def probe_responses(length: int = 3, *, size: int | None = None) -> dict[int, object]:
    payload = bytes(
        (index % 256) + 1 for index in range(length if size is None else size)
    )
    return {
        0x86: b"\x03",
        0x85: length.to_bytes(2, "little"),
        0x81: payload,
        0x87: payload,
        0x82: payload,
        0x83: payload,
        0x84: payload,
    }


def test_probe_selector_success_and_truncation() -> None:
    responses = probe_responses(3)
    control = FakeProbeControl(lambda request, _value, _size: responses[request])
    controller = UvcController(control)
    info = controller.probe_selector(7, 2)
    assert info == XuControlInfo(
        unit=7,
        selector=2,
        info=b"\x03",
        length=3,
        cur=b"\x01\x02\x03",
        default=b"\x01\x02\x03",
        minimum=b"\x01\x02\x03",
        maximum=b"\x01\x02\x03",
        resolution=b"\x01\x02\x03",
        truncated=False,
        errors={},
    )
    assert [call[1] for call in control.calls] == [0x86, 0x85, 0x81, 0x87, 0x82, 0x83, 0x84]
    assert all(call[0] == 0xA1 and call[2] == 2 << 8 for call in control.calls)
    assert all(call[3] == (7 << 8) | VIDEO_CONTROL_INTERFACE for call in control.calls)
    assert [call[4] for call in control.calls] == [1, 2, 3, 3, 3, 3, 3]

    exact = UvcController(
        FakeProbeControl(lambda request, _value, size: probe_responses(4, size=size)[request])
    )
    exact_info = exact.probe_selector(7, 2, max_size=4, interface=3)
    assert exact_info.truncated is False
    assert exact_info.length == 4
    assert exact_info.cur == b"\x01\x02\x03\x04"
    assert all(call[3] == (7 << 8) | 3 for call in exact.control.calls)

    truncated_control = FakeProbeControl(
        lambda request, _value, size: probe_responses(10, size=size)[request]
    )
    truncated_info = UvcController(truncated_control).probe_selector(7, 2, max_size=4)
    assert truncated_info.truncated is True
    assert truncated_info.length == 10
    assert truncated_info.cur == b"\x01\x02\x03\x04"
    assert [call[4] for call in truncated_control.calls] == [1, 2, 4, 4, 4, 4, 4]

    for bad_size in (0, -1):
        with pytest.raises(ValueError, match="max_size must be positive"):
            UvcController(FakeProbeControl(lambda *_args: None)).probe_selector(
                7, 2, max_size=bad_size
            )


@pytest.mark.parametrize(
    ("query_code", "key"),
    [
        (0x86, "info"),
        (0x85, "length"),
        (0x81, "cur"),
        (0x87, "def"),
        (0x82, "min"),
        (0x83, "max"),
        (0x84, "res"),
    ],
)
def test_probe_selector_captures_individual_uvc_errors(
    query_code: int, key: str
) -> None:
    responses = probe_responses(3)
    responses[query_code] = OSError("boom")
    control = FakeProbeControl(lambda code, _value, _size: responses[code])
    info = UvcController(control).probe_selector(7, 2)
    assert info.errors == {key: "UVC control transfer failed: boom"}
    if key == "info":
        assert info.info is None
        assert info.length == 3
    elif key == "length":
        assert info.length is None
        assert info.cur is None
        assert info.default is None
        assert info.minimum is None
        assert info.maximum is None
        assert info.resolution is None
    else:
        assert info.info == b"\x03"
        assert info.length == 3
        assert info.truncated is False


def test_probe_selector_skips_values_when_length_missing_or_zero() -> None:
    zero = FakeProbeControl(lambda request, _value, _size: probe_responses(0)[request])
    zero_info = UvcController(zero).probe_selector(7, 2)
    assert zero_info == XuControlInfo(
        unit=7,
        selector=2,
        info=b"\x03",
        length=0,
        cur=None,
        default=None,
        minimum=None,
        maximum=None,
        resolution=None,
        truncated=False,
        errors={},
    )
    assert [call[1] for call in zero.calls] == [0x86, 0x85]

    failing = probe_responses(3)
    failing[0x85] = OSError("no length")
    none_control = FakeProbeControl(lambda request, _value, _size: failing[request])
    none_info = UvcController(none_control).probe_selector(7, 2)
    assert none_info.length is None
    assert none_info.errors == {"length": "UVC control transfer failed: no length"}
    assert [call[1] for call in none_control.calls] == [0x86, 0x85]


def test_discover_xus_requires_descriptors_and_filters_units() -> None:
    with pytest.raises(UvcError, match="configuration descriptors"):
        UvcController(FakeProbeControl(lambda *_args: None)).discover_xus()

    xus = (
        XuInfo(12, "{A}", 2, (1,), b"\x03"),
        XuInfo(13, "{B}", 1, (1,), b"\x01"),
    )
    descriptors = SimpleNamespace(xus=xus)

    def handler(request: int, _value: int, size: object) -> object:
        if request == 0x86:
            return b"\x01"
        if request == 0x85:
            return (2).to_bytes(2, "little")
        return bytes((index % 256) + 1 for index in range(int(size)))

    control = FakeProbeControl(handler)
    all_info = UvcController(control, descriptors).discover_xus()
    assert [(item.unit, item.selector) for item in all_info] == [
        (12, 1),
        (12, 2),
        (13, 1),
    ]
    assert all(item.length == 2 and item.errors == {} for item in all_info)
    assert all(item.truncated is False for item in all_info)

    filtered_control = FakeProbeControl(handler)
    filtered = UvcController(filtered_control, descriptors).discover_xus(
        unit_ids=(13,), max_size=1
    )
    assert len(filtered) == 1
    assert filtered[0].unit == 13
    assert filtered[0].selector == 1
    assert filtered[0].truncated is True
    assert filtered[0].cur == b"\x01"
    assert [call[2] for call in filtered_control.calls] == [1 << 8] * 7


def test_parse_vif_info_and_int_edges() -> None:
    text = """\
BayerID: 2
HdrType: 0
Width: 3840
Height: 2160
Other_Field: 12
Odd line
"""
    info = parse_vif_info(text)
    assert info.bayer_id == 2
    assert info.hdr_type == 0
    assert info.width == 3840
    assert info.height == 2160
    assert info.fields["other_field"] == "12"
    hex_info = parse_vif_info("Bayer: 00000010\nHDR: zzz\nWidth=0x780\nHeight: bad\n")
    assert hex_info.bayer_id == 16
    assert hex_info.hdr_type is None
    assert hex_info.width == 0x780
    assert hex_info.height is None
    negative = parse_vif_info("Bayer: -3\nHDR: 0x10\n")
    assert negative.bayer_id == -3
    assert negative.hdr_type == 16
    nothing = parse_vif_info("no fields here\n")
    assert nothing.bayer_id is None
    assert nothing.fields == {}


class FakeShell:
    def __init__(self) -> None:
        self.handler = None
        self.calls: list[tuple[str, bool]] = []

    def run(self, command: str, *, check: bool = False, stdin: object = None) -> ShellResult:
        self.calls.append((command, check))
        assert self.handler is not None
        result = self.handler(command, check)
        if isinstance(result, BaseException):
            raise result
        return result


class FakeFiles:
    def __init__(self) -> None:
        self.handler = None
        self.calls: list[tuple[str, int | None]] = []

    def read(self, path: str, *, max_size: int | None = None) -> bytes:
        self.calls.append((path, max_size))
        assert self.handler is not None
        result = self.handler(path, max_size)
        if isinstance(result, BaseException):
            raise result
        return result


def result(stdout: str = "", exit_code: int = 0) -> ShellResult:
    return ShellResult("cmd", stdout, "", exit_code)


def test_vif_navigation_and_chunk_download() -> None:
    shell = FakeShell()
    files = FakeFiles()
    dumper = VifDumper(files, shell, max_chunk_size=100)
    shell.handler = lambda command, check: result("BayerID: 2\nWidth: 3840\nHeight: 2160\n")
    info = dumper.info()
    assert info.bayer_id == 2
    assert shell.calls[-1] == ("cat /proc/mi_modules/mi_vif/mi_vif0", True)
    shell.handler = lambda command, check: result(
        "notraw\n /tmp/mi_vif_1x1_Pixel1_1.raw \n/tmp/other.raw\n"
    )
    assert dumper.list_dumps() == ("/tmp/mi_vif_1x1_Pixel1_1.raw",)
    shell.handler = lambda command, check: result("")
    assert dumper.list_dumps() == ()
    shell.handler = lambda command, check: result("")
    dumper.trigger(1, 2)
    assert shell.calls[-1] == ("echo 'dump 1 2 /tmp' > /proc/mi_modules/mi_vif/mi_vif0", True)
    shell.handler = lambda command, check: result("")
    with pytest.raises(FileTransferError):
        dumper.latest_metadata()
    shell.handler = lambda command, check: result("/tmp/bad.raw\n")
    with pytest.raises(FileTransferError):
        dumper.latest_metadata()
    shell.handler = lambda command, check: result("/tmp/mi_vif_a.raw\n")
    with pytest.raises(ProtocolError):
        dumper.latest_metadata()
    shell.handler = lambda command, check: result("/tmp/mi_vif_a.raw\n") if command.startswith("ls") else result("12 /tmp/mi_vif_a.raw\n")
    assert dumper.latest_metadata() == ("/tmp/mi_vif_a.raw", 12)
    with pytest.raises(ValueError):
        dumper.download_chunk("/tmp/mi_vif_a.raw", 0, 0)
    with pytest.raises(ValueError):
        dumper.download_chunk("/tmp/mi_vif_a.raw", 0, 101)
    shell.handler = lambda command, check: result("")
    files.handler = lambda path, max_size: b"\x01\x02"
    assert dumper.download_chunk("/tmp/mi_vif_a.raw", 1, 50) == b"\x01\x02"
    assert files.calls[-1] == ("/dev/c", 50)
    assert shell.calls[-1][0].startswith("dd if=/tmp/mi_vif_a.raw of=/dev/c bs=50 skip=1 count=1")


def test_vif_dump_success_and_cleanup(tmp_path: Path) -> None:
    shell = FakeShell()
    files = FakeFiles()
    dumper = VifDumper(files, shell, max_chunk_size=100)
    payload = b"abcdefghij"
    md5_hex = hashlib.md5(payload).hexdigest()
    state = {"chunk": 0}

    def shell_handler(command: str, check: bool) -> ShellResult:
        if command.startswith("echo 'dump"):
            return result("")
        if command.startswith("ls -t") and "wc -c" not in command:
            return result("/tmp/mi_vif_x.raw\n")
        if command.startswith("wc -c"):
            return result(f"{len(payload)} /tmp/mi_vif_x.raw\n")
        if command.startswith("dd if="):
            return result("")
        if command.startswith("md5sum"):
            return result(f"{md5_hex}  /tmp/mi_vif_x.raw\n")
        if command.startswith("rm -f"):
            return result("")
        raise AssertionError(command)

    def files_handler(path: str, max_size: int | None) -> bytes:
        index = state["chunk"]
        state["chunk"] += 1
        return payload[index * 4:(index + 1) * 4]

    shell.handler = shell_handler
    files.handler = files_handler
    output = tmp_path / "out.raw"
    slept: list[float] = []
    dump = dumper.dump(output, chunk_size=4, wait=0.5, sleeper=slept.append)
    assert slept == [0.5]
    assert dump.camera_path == "/tmp/mi_vif_x.raw"
    assert dump.size == 10
    assert dump.md5 == md5_hex
    assert dump.output_path == output
    assert dump.data == payload
    assert output.read_bytes() == payload
    assert any(command.startswith("md5sum") for command, _ in shell.calls)
    assert any(command == "rm -f /tmp/mi_vif_x.raw" for command, _ in shell.calls)

    state["chunk"] = 0
    dump2 = dumper.dump(None, chunk_size=4, keep=True, verify_md5=False)
    assert dump2.output_path is None
    assert dump2.data == payload
    assert not any(command.startswith("md5sum") for command, _ in shell.calls[-6:])
    with pytest.raises(ValueError):
        dumper.dump(None, chunk_size=0)
    with pytest.raises(ValueError):
        dumper.dump(None, chunk_size=101)


def test_vif_dump_error_paths(tmp_path: Path) -> None:
    shell = FakeShell()
    files = FakeFiles()
    dumper = VifDumper(files, shell, max_chunk_size=100)
    base_calls = {"count": 0}

    def base_handler(command: str, check: bool) -> ShellResult:
        if command.startswith("echo 'dump"):
            return result("")
        if command.startswith("ls -t"):
            return result("/tmp/mi_vif_x.raw\n")
        if command.startswith("wc -c"):
            return result("4 /tmp/mi_vif_x.raw\n")
        if command.startswith("dd if="):
            return result("")
        if command.startswith("rm -f"):
            return result("")
        if command.startswith("md5sum"):
            return result("deadbeef  /tmp/mi_vif_x.raw\n")
        raise AssertionError(command)

    shell.handler = base_handler
    files.handler = lambda path, max_size: b"ab"
    with pytest.raises(FileTransferError):
        dumper.dump(None, chunk_size=4)
    files.handler = lambda path, max_size: b"abcd"
    shell.handler = lambda command, check: result("no md5 here\n") if command.startswith("md5sum") else base_handler(command, check)
    with pytest.raises(ProtocolError):
        dumper.dump(None, chunk_size=4)
    shell.handler = lambda command, check: result("00000000000000000000000000000000  /tmp/mi_vif_x.raw\n") if command.startswith("md5sum") else base_handler(command, check)
    with pytest.raises(FileTransferError):
        dumper.dump(None, chunk_size=4)
    shell.handler = base_handler
    files.handler = lambda path, max_size: (_ for _ in ()).throw(OSError("disk"))
    with pytest.raises(OSError):
        dumper.dump(None, chunk_size=4)

    shell.handler = lambda command, check: result("") if command.startswith("ls") else (_ for _ in ()).throw(ProtocolError("cleanup"))
    assert dumper.clean_latest() is False
    shell.handler = lambda command, check: result("/tmp/mi_vif_x.raw\n") if command.startswith("ls") else result("")
    assert dumper.clean_latest() is True
    shell.handler = lambda command, check: result("/tmp/bad.raw\n") if command.startswith("ls") else result("")
    assert dumper.clean_latest() is False
