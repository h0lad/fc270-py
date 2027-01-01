from __future__ import annotations

from types import SimpleNamespace

import pytest

import ft270.client as client_module
from ft270.audio import AudioManager
from ft270.client import FC270
from ft270.config import ConfigManager
from ft270.constants import DEFAULT_TIMEOUT_MS, HID_INTERFACE, PID, REPORT_LENGTH, VID
from ft270.descriptors import HidReportLayout
from ft270.errors import (
    DangerousFeatureBlockedError,
    FC270Error,
    ReadOnlyModeError,
    UnsupportedFeatureError,
)
from ft270.features import DANGEROUS_FEATURES, HIDDEN_FEATURES, XU_CATALOG
from ft270.files import RemoteFileSystem
from ft270.menu import MENU_UNIT, MenuController
from ft270.proxy import UdpTunnel
from ft270.raw_vif import VifDumper
from ft270.runtime import RuntimeInspector
from ft270.safety import SafetyPolicy
from ft270.shell import RemoteShell
from ft270.uvc import UvcController


class FakeTransport:
    def __init__(self, dev: object | None = None) -> None:
        self.dev = dev
        self.report_len = 64
        self.transacted: list[bytes] = []

    def transact(self, packet: bytes | bytearray) -> bytes:
        self.transacted.append(bytes(packet))
        return b"response"


class FakeShell:
    def __init__(self) -> None:
        self.uploaded: list[tuple[str, bytes | str]] = []
        self.commands: list[str] = []
        self.fail_with: BaseException | None = None

    def upload_file(self, path: str, data: bytes | str) -> str:
        self.uploaded.append((path, data))
        return path

    def _send_camera_command(self, command: str) -> bytearray:
        self.commands.append(command)
        if self.fail_with is not None:
            raise self.fail_with
        return bytearray()


class FakeFiles:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    def read(
        self,
        path: str,
        *,
        max_size: int | None = None,
        truncate: bool = False,
    ) -> bytes:
        self.calls.append(
            {"path": path, "max_size": max_size, "truncate": truncate}
        )
        return b"blob"


class FakeUvc:
    def __init__(self, control: object, descriptors: object) -> None:
        self.control = control
        self.descriptors = descriptors


class RecordingUvc:
    instances: list[tuple[object, object]] = []
    last_reopen: object = None

    def __init__(self, control: object, descriptors: object, *, reopen: object = None) -> None:
        self.control = control
        self.descriptors = descriptors
        self.reopen = reopen
        RecordingUvc.instances.append((control, descriptors))
        RecordingUvc.last_reopen = reopen


def test_init_defaults_and_injected_dependencies() -> None:
    transport = FakeTransport()
    client = FC270(transport)
    assert client.transport is transport
    assert isinstance(client.policy, SafetyPolicy)
    assert isinstance(client.files, RemoteFileSystem)
    assert isinstance(client.shell, RemoteShell)
    assert isinstance(client.config, ConfigManager)
    assert isinstance(client.vif, VifDumper)
    assert isinstance(client.audio, AudioManager)
    assert isinstance(client.runtime, RuntimeInspector)
    assert isinstance(client.proxy, UdpTunnel)
    assert client.proxy.shell is client.shell
    assert client.proxy.policy is client.policy
    assert client.files.shell is client.shell
    assert client._control is None
    assert client._uvc is None
    assert client._menu is None
    assert client.closed is False

    policy = SafetyPolicy(allow_shell=True, allow_reboot=True)
    files = FakeFiles()
    shell = FakeShell()
    config = object()
    vif = object()
    audio = object()
    control = object()
    uvc = object()
    menu = object()
    injected = FC270(
        transport,
        policy=policy,
        control=control,
        files=files,
        shell=shell,
        config=config,
        vif=vif,
        audio=audio,
        uvc=uvc,
        menu=menu,
    )
    assert injected.policy is policy
    assert injected.files is files
    assert injected.shell is shell
    assert injected.config is config
    assert injected.vif is vif
    assert injected.audio is audio
    assert injected._control is control
    assert injected._uvc is uvc
    assert injected._menu is menu
    assert injected.menu is menu
    assert isinstance(injected.proxy, UdpTunnel)
    assert injected.proxy.shell is shell
    assert injected.proxy.policy is policy

    existing_shell = object()
    files_with_shell = SimpleNamespace(shell=existing_shell)
    with_files_shell = FC270(transport, files=files_with_shell)
    assert with_files_shell.files.shell is existing_shell


def test_open_finds_device_and_builds_transport(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    device = SimpleNamespace(name="usb-device")
    found: list[tuple[int, int, object]] = []
    transports: list[tuple[object, int, int, int]] = []

    def fake_find(vid: int, pid: int, *, backend: object) -> object:
        found.append((vid, pid, backend))
        return device

    class FakeHidTransport:
        def __init__(
            self,
            dev: object,
            *,
            interface: int,
            report_len: int,
            timeout_ms: int,
        ) -> None:
            transports.append((dev, interface, report_len, timeout_ms))
            self.dev = dev
            self.interface = interface
            self.report_len = report_len
            self.timeout_ms = timeout_ms

    monkeypatch.setattr(client_module, "find_device", fake_find)
    monkeypatch.setattr(client_module, "HidTransport", FakeHidTransport)
    policy = SafetyPolicy(allow_shell=True)
    backend = object()
    client = FC270.open(
        vid=0x1234,
        pid=0x5678,
        policy=policy,
        interface=3,
        report_len=128,
        timeout_ms=999,
        backend=backend,
    )
    assert found == [(0x1234, 0x5678, backend)]
    assert transports == [(device, 3, 128, 999)]
    assert client.transport.dev is device
    assert client._control is device
    assert client.policy is policy


def test_open_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    device = object()
    found: list[tuple[int, int, object]] = []
    transports: list[tuple[object, int, int, int]] = []

    def fake_find(vid: int, pid: int, *, backend: object) -> object:
        found.append((vid, pid, backend))
        return device

    class FakeHidTransport:
        def __init__(
            self,
            dev: object,
            *,
            interface: int,
            report_len: int,
            timeout_ms: int,
        ) -> None:
            transports.append((dev, interface, report_len, timeout_ms))

    monkeypatch.setattr(client_module, "find_device", fake_find)
    monkeypatch.setattr(client_module, "HidTransport", FakeHidTransport)
    client = FC270.open()
    assert found == [(VID, PID, None)]
    assert transports == [(device, HID_INTERFACE, REPORT_LENGTH, DEFAULT_TIMEOUT_MS)]
    assert client._control is device


class ClosableTransport(FakeTransport):
    def __init__(self) -> None:
        super().__init__()
        self.close_calls = 0

    def close(self) -> None:
        self.close_calls += 1


def test_context_manager_and_close() -> None:
    client = FC270(FakeTransport())
    assert client.__enter__() is client
    with client as entered:
        assert entered is client
        assert not client.closed
    assert client.closed
    assert client.__exit__(None, None, None) is None

    transport = ClosableTransport()
    closable = FC270(transport)
    assert not closable.closed
    assert transport.close_calls == 0
    closable.close()
    closable.close()
    closable.__exit__(None, None, None)
    assert closable.closed is True
    assert transport.close_calls == 1


def test_device_requires_usb_device() -> None:
    client = FC270(FakeTransport(dev=None))
    with pytest.raises(UnsupportedFeatureError, match="no underlying USB device"):
        client._device()
    dev = object()
    assert FC270(FakeTransport(dev=dev))._device() is dev


def test_version_queries_transport(monkeypatch: pytest.MonkeyPatch) -> None:
    transport = FakeTransport()
    client = FC270(transport)
    monkeypatch.setattr(client_module, "build_version_packet", lambda length: b"pkt")
    monkeypatch.setattr(
        client_module, "parse_version_text", lambda response: f"ver:{response!r}"
    )
    assert client.version() == "ver:b'response'"
    assert transport.transacted == [b"pkt"]


def test_device_descriptor_caches_and_refreshes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dev = object()
    reads: list[object] = []
    raw_values = [b"one", b"two"]
    parsed = {b"one": object(), b"two": object()}

    def fake_read(device: object) -> bytes:
        reads.append(device)
        return raw_values.pop(0)

    monkeypatch.setattr(client_module, "read_device_descriptor_raw", fake_read)
    monkeypatch.setattr(
        client_module, "parse_device_descriptor", lambda raw: parsed[raw]
    )
    client = FC270(FakeTransport(dev=dev))
    first = client.device_descriptor()
    assert first is parsed[b"one"]
    assert client.device_descriptor() is first
    assert reads == [dev]
    refreshed = client.device_descriptor(refresh=True)
    assert refreshed is parsed[b"two"]
    assert reads == [dev, dev]


def test_descriptors_cache_refresh_and_default_ids(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dev = SimpleNamespace(idVendor=0x1111, idProduct=0x2222)
    calls: list[tuple[object, int, int]] = []
    raws = [b"cfg1", b"cfg2"]

    def fake_read_config(device: object, vid: int, pid: int) -> bytes:
        calls.append((device, vid, pid))
        return raws.pop(0)

    monkeypatch.setattr(client_module, "read_config_descriptor", fake_read_config)
    monkeypatch.setattr(
        client_module, "parse_config_descriptor", lambda raw: SimpleNamespace(raw=raw)
    )
    client = FC270(FakeTransport(dev=dev))
    first = client.descriptors()
    assert first.raw == b"cfg1"
    assert client.descriptors() is first
    assert calls == [(dev, 0x1111, 0x2222)]
    second = client.descriptors(refresh=True)
    assert second.raw == b"cfg2"
    assert calls == [(dev, 0x1111, 0x2222), (dev, 0x1111, 0x2222)]

    plain_dev = SimpleNamespace()
    default_calls: list[tuple[object, int, int]] = []

    def fake_default_read(device: object, vid: int, pid: int) -> bytes:
        default_calls.append((device, vid, pid))
        return b"default"

    monkeypatch.setattr(client_module, "read_config_descriptor", fake_default_read)
    plain_client = FC270(FakeTransport(dev=plain_dev))
    assert plain_client.descriptors().raw == b"default"
    assert default_calls == [(plain_dev, VID, PID)]


def test_hid_report_layout_variants(monkeypatch: pytest.MonkeyPatch) -> None:
    dev = object()
    info_no_hid = SimpleNamespace(number=2, hid=None)
    info_with_hid = SimpleNamespace(number=3, hid=SimpleNamespace(report_length=22))
    get_calls: list[tuple[object, int, int | None]] = []
    parse_calls: list[bytes] = []
    layout = HidReportLayout(lengths={("input", 0): 8}, report_ids_used=True)

    def fake_get(device: object, interface: int, length: int | None) -> bytes:
        get_calls.append((device, interface, length))
        return b"report"

    def fake_parse(raw: bytes) -> HidReportLayout:
        parse_calls.append(raw)
        return layout

    monkeypatch.setattr(client_module, "get_report_descriptor", fake_get)
    monkeypatch.setattr(client_module, "parse_hid_report_descriptor", fake_parse)

    client_no_hid = FC270(FakeTransport(dev=dev))
    client_no_hid._descriptors = SimpleNamespace(
        hid_interface=lambda: info_no_hid
    )
    assert client_no_hid.hid_report_layout() is layout

    client_with_hid = FC270(FakeTransport(dev=dev))
    client_with_hid._descriptors = SimpleNamespace(
        hid_interface=lambda: info_with_hid
    )
    assert client_with_hid.hid_report_layout() is layout
    assert get_calls == [(dev, 2, None), (dev, 3, 22)]
    assert parse_calls == [b"report", b"report"]

    client_missing = FC270(FakeTransport(dev=dev))
    client_missing._descriptors = SimpleNamespace(hid_interface=lambda: None)
    with pytest.raises(UnsupportedFeatureError, match="no HID interface"):
        client_missing.hid_report_layout()


def test_uvc_lazy_creation_paths(monkeypatch: pytest.MonkeyPatch) -> None:
    descriptors = object()
    dev = object()
    control = object()
    injected = object()

    monkeypatch.setattr(client_module, "UvcController", RecordingUvc)
    RecordingUvc.instances = []

    client_injected = FC270(
        FakeTransport(dev=dev), control=control, uvc=injected
    )
    assert client_injected.uvc is injected
    assert RecordingUvc.instances == []

    client_with_control = FC270(FakeTransport(dev=dev), control=control)
    client_with_control._descriptors = descriptors
    created = client_with_control.uvc
    assert isinstance(created, RecordingUvc)
    assert created.control is control
    assert created.descriptors is descriptors
    assert client_with_control.uvc is created
    assert RecordingUvc.instances == [(control, descriptors)]

    client_with_device = FC270(FakeTransport(dev=dev))
    client_with_device._descriptors = descriptors
    created_device = client_with_device.uvc
    assert isinstance(created_device, RecordingUvc)
    assert created_device.control is dev
    assert RecordingUvc.instances == [(control, descriptors), (dev, descriptors)]

    reopen = lambda: object()
    client_with_reopen = FC270(
        FakeTransport(dev=dev), control=control, uvc_reopen=reopen
    )
    client_with_reopen._descriptors = descriptors
    created_reopened = client_with_reopen.uvc
    assert isinstance(created_reopened, RecordingUvc)
    assert created_reopened.reopen is reopen
    assert RecordingUvc.last_reopen is reopen


def test_menu_lazy_creation_uses_uvc_and_policy_and_caches() -> None:
    policy = SafetyPolicy(allow_config_writes=True)
    uvc = object()
    client = FC270(FakeTransport(), policy=policy, uvc=uvc)
    assert client._menu is None
    menu = client.menu
    assert isinstance(menu, MenuController)
    assert menu.uvc is uvc
    assert menu.policy is policy
    assert menu.unit == MENU_UNIT
    assert client.menu is menu
    assert client._menu is menu


def test_read_file_forwards_options() -> None:
    files = FakeFiles()
    client = FC270(FakeTransport(), files=files)
    assert client.read_file("/data/a", max_size=5, truncate=True) == b"blob"
    assert files.calls == [{"path": "/data/a", "max_size": 5, "truncate": True}]


def test_write_file_guards_and_uploads() -> None:
    denied = FC270(FakeTransport())
    with pytest.raises(ReadOnlyModeError):
        denied.write_file("/data/file", b"data")

    shell = FakeShell()
    allowed = FC270(
        FakeTransport(),
        policy=SafetyPolicy(allow_shell=True),
        shell=shell,
    )
    assert allowed.write_file("/data/file", "text") == "/data/file"
    assert shell.uploaded == [("/data/file", "text")]


def test_reboot_success_denied_and_exception_suppression() -> None:
    denied = FC270(FakeTransport())
    with pytest.raises(ReadOnlyModeError):
        denied.reboot()

    shell = FakeShell()
    client = FC270(
        FakeTransport(),
        policy=SafetyPolicy(allow_reboot=True),
        shell=shell,
    )
    assert client.reboot() is True
    assert shell.commands == ["reboot"]

    for exc in (FC270Error("boom"), OSError("io")):
        failing_shell = FakeShell()
        failing_shell.fail_with = exc
        failing = FC270(
            FakeTransport(),
            policy=SafetyPolicy(allow_reboot=True),
            shell=failing_shell,
        )
        assert failing.reboot() is True
        assert failing_shell.commands == ["reboot"]


def test_feature_inventories_return_copies() -> None:
    client = FC270(FakeTransport())
    hidden = client.hidden_features()
    dangerous = client.dangerous_features()
    xu = client.xu_catalog()
    assert hidden == HIDDEN_FEATURES
    assert dangerous == DANGEROUS_FEATURES
    assert xu == XU_CATALOG
    assert hidden is not HIDDEN_FEATURES
    assert dangerous is not DANGEROUS_FEATURES
    assert xu is not XU_CATALOG
    first_entry = next(iter(xu))
    assert xu[first_entry] is not XU_CATALOG[first_entry]
    hidden.clear()
    assert HIDDEN_FEATURES
    xu[first_entry]["role"] = "changed"
    assert XU_CATALOG[first_entry]["role"] != "changed"


@pytest.mark.parametrize(
    "method",
    [
        "trigger_dfu_mode",
        "trigger_ufu_mode",
        "trigger_zte_upgrade",
        "trigger_xu_upgrade",
        "flash_firmware",
        "write_mtd",
        "erase_mtd",
        "write_uboot_env",
        "set_net_upgrade_flag",
        "trigger_hid_update",
        "run_uboot_dfu",
        "run_uboot_ufu",
        "update_ubi",
        "write_nand",
    ],
)
def test_blocked_firmware_methods(method: str) -> None:
    client = FC270(
        FakeTransport(),
        policy=SafetyPolicy(
            allow_dangerous=True,
            allow_experimental=True,
            confirm=lambda _prompt: True,
        ),
    )
    with pytest.raises(DangerousFeatureBlockedError):
        getattr(client, method)("arg", kwarg="value")
