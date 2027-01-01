from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .audio import AudioManager
from .config import ConfigManager
from .constants import (
    DEFAULT_TIMEOUT_MS,
    HID_INTERFACE,
    PID,
    REPORT_LENGTH,
    VID,
)
from .descriptors import (
    ConfigDescriptor,
    DeviceDescriptor,
    HidReportLayout,
    parse_config_descriptor,
    parse_device_descriptor,
    parse_hid_report_descriptor,
)
from .errors import FC270Error, UnsupportedFeatureError
from .features import DANGEROUS_FEATURES, HIDDEN_FEATURES, XU_CATALOG
from .files import RemoteFileSystem
from .menu import MenuController
from .protocol import (
    build_file_md5_packet,
    build_hid_token_packet,
    build_version_packet,
    parse_file_md5_response,
    parse_hid_status_response,
)
from .proxy import UdpTunnel
from .raw_vif import VifDumper
from .runtime import RuntimeInspector
from .safety import Permission, SafetyPolicy
from .shell import RemoteShell, parse_version_text
from .transport import (
    HidTransport,
    find_device,
    get_report_descriptor,
    read_config_descriptor,
    read_device_descriptor_raw,
)
from .uvc import UvcController


class FC270:

    def __init__(
        self,
        transport: Any,
        *,
        policy: SafetyPolicy | None = None,
        control: Any | None = None,
        files: RemoteFileSystem | None = None,
        shell: RemoteShell | None = None,
        config: ConfigManager | None = None,
        vif: VifDumper | None = None,
        audio: AudioManager | None = None,
        uvc: UvcController | None = None,
        menu: MenuController | None = None,
        uvc_reopen: Callable[[], Any] | None = None,
    ) -> None:
        self.transport = transport
        self.policy = policy if policy is not None else SafetyPolicy()
        self.files = files if files is not None else RemoteFileSystem(transport)
        self.shell = (
            shell
            if shell is not None
            else RemoteShell(transport, self.files, policy=self.policy)
        )
        self.config = (
            config
            if config is not None
            else ConfigManager(self.files, self.shell, self.policy)
        )
        if isinstance(self.files, RemoteFileSystem) and self.files.shell is None:
            self.files.shell = self.shell
        self.vif = vif if vif is not None else VifDumper(self.files, self.shell)
        self.audio = audio if audio is not None else AudioManager(self.config)
        self.runtime = RuntimeInspector(self.files, self.shell)
        self.proxy = UdpTunnel(self.shell, self.policy)
        self._control = control
        self._uvc = uvc
        self._menu = menu
        self._uvc_reopen = uvc_reopen
        self._descriptors: ConfigDescriptor | None = None
        self._device_descriptor: DeviceDescriptor | None = None
        self._closed = False

    @classmethod
    def open(
        cls,
        *,
        vid: int = VID,
        pid: int = PID,
        policy: SafetyPolicy | None = None,
        interface: int = HID_INTERFACE,
        report_len: int = REPORT_LENGTH,
        timeout_ms: int = DEFAULT_TIMEOUT_MS,
        backend: Any | None = None,
    ) -> FC270:
        device = find_device(vid, pid, backend=backend)
        transport = HidTransport(
            device,
            interface=interface,
            report_len=report_len,
            timeout_ms=timeout_ms,
        )
        return cls(
            transport,
            policy=policy,
            control=device,
            uvc_reopen=lambda: find_device(vid, pid, backend=backend),
        )

    @property
    def closed(self) -> bool:
        return self._closed

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        close = getattr(self.transport, "close", None)
        if callable(close):
            close()

    def __enter__(self) -> FC270:
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        self.close()

    def _device(self) -> Any:
        device = getattr(self.transport, "dev", None)
        if device is None:
            raise UnsupportedFeatureError("transport has no underlying USB device")
        return device

    def version(self) -> str:
        packet = build_version_packet(self.transport.report_len)
        response = self.transport.transact(packet)
        return parse_version_text(response)

    def device_descriptor(self, *, refresh: bool = False) -> DeviceDescriptor:
        if self._device_descriptor is None or refresh:
            raw = read_device_descriptor_raw(self._device())
            self._device_descriptor = parse_device_descriptor(raw)
        return self._device_descriptor

    def descriptors(self, *, refresh: bool = False) -> ConfigDescriptor:
        if self._descriptors is None or refresh:
            device = self._device()
            raw = read_config_descriptor(
                device,
                getattr(device, "idVendor", VID),
                getattr(device, "idProduct", PID),
            )
            self._descriptors = parse_config_descriptor(raw)
        return self._descriptors

    def hid_report_layout(self) -> HidReportLayout:
        info = self.descriptors().hid_interface()
        if info is None:
            raise UnsupportedFeatureError("configuration has no HID interface")
        configured_length = info.hid.report_length if info.hid is not None else None
        raw = get_report_descriptor(
            self._device(),
            info.number,
            configured_length,
        )
        return parse_hid_report_descriptor(raw)

    @property
    def uvc(self) -> UvcController:
        if self._uvc is None:
            control = self._control if self._control is not None else self._device()
            if self._uvc_reopen is None:
                self._uvc = UvcController(control, self.descriptors())
            else:
                self._uvc = UvcController(
                    control,
                    self.descriptors(),
                    reopen=self._uvc_reopen,
                )
        return self._uvc

    @property
    def menu(self) -> MenuController:
        if self._menu is None:
            self._menu = MenuController(self.uvc, self.policy)
        return self._menu

    def hid_status(self) -> Any:
        packet = build_hid_token_packet(self.transport.report_len, "query hid status")
        response = self.transport.transact(packet)
        return parse_hid_status_response(response)

    def file_md5(self, path: str) -> bytes:
        opened = self.files.open(path)
        try:
            packet = build_file_md5_packet(self.transport.report_len)
            response = self.transport.transact(packet)
            parsed = parse_file_md5_response(response)
            if not parsed.ok:
                raise FC270Error(
                    f"file MD5 query for {path!r} failed with status {parsed.status_text}"
                )
            if parsed.file_size != opened.size:
                raise FC270Error(
                    f"file MD5 size mismatch for {path!r}: {parsed.file_size} != {opened.size}"
                )
            return parsed.digest
        finally:
            self.files.close()

    def write_serial_number(self, *args: object, **kwargs: object) -> None:
        self._blocked("serial_write")

    def hid_upload(self, *args: object, **kwargs: object) -> None:
        self._blocked("hid_upload")

    def read_file(
        self,
        path: str,
        *,
        max_size: int | None = None,
        truncate: bool = False,
    ) -> bytes:
        return self.files.read(path, max_size=max_size, truncate=truncate)

    def write_file(self, path: str, data: bytes | str) -> str:
        self.policy.guard(Permission.SHELL, f"write remote file {path!r}")
        return self.shell.upload_file(path, data)

    def reboot(self) -> bool:
        self.policy.guard(Permission.REBOOT, "reboot camera")
        try:
            self.shell._send_camera_command("reboot")
        except (FC270Error, OSError):
            pass
        return True

    def hidden_features(self) -> dict[str, str]:
        return dict(HIDDEN_FEATURES)

    def dangerous_features(self) -> dict[str, str]:
        return dict(DANGEROUS_FEATURES)

    def xu_catalog(self) -> dict[str, dict[str, object]]:
        return {key: dict(value) for key, value in XU_CATALOG.items()}

    def _blocked(self, operation: str) -> None:
        self.policy.guard_forbidden(operation)

    def trigger_dfu_mode(self, *args: object, **kwargs: object) -> None:
        self._blocked("dfu_mode")

    def trigger_ufu_mode(self, *args: object, **kwargs: object) -> None:
        self._blocked("ufu_mode")

    def trigger_zte_upgrade(self, *args: object, **kwargs: object) -> None:
        self._blocked("zte_upgrade")

    def trigger_xu_upgrade(self, *args: object, **kwargs: object) -> None:
        self._blocked("xu_upgrade")

    def flash_firmware(self, *args: object, **kwargs: object) -> None:
        self._blocked("flash_firmware")

    def write_mtd(self, *args: object, **kwargs: object) -> None:
        self._blocked("write_mtd")

    def erase_mtd(self, *args: object, **kwargs: object) -> None:
        self._blocked("mtd_erase")

    def write_uboot_env(self, *args: object, **kwargs: object) -> None:
        self._blocked("write_uboot_env")

    def set_net_upgrade_flag(self, *args: object, **kwargs: object) -> None:
        self._blocked("net_upgrade_flag")

    def trigger_hid_update(self, *args: object, **kwargs: object) -> None:
        self._blocked("hid_update")

    def run_uboot_dfu(self, *args: object, **kwargs: object) -> None:
        self._blocked("dfu_mode")

    def run_uboot_ufu(self, *args: object, **kwargs: object) -> None:
        self._blocked("ufu_mode")

    def update_ubi(self, *args: object, **kwargs: object) -> None:
        self._blocked("ubi_update")

    def write_nand(self, *args: object, **kwargs: object) -> None:
        self._blocked("nand_write")
