from __future__ import annotations

import errno
import struct
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .constants import (
    DEFAULT_TIMEOUT_MS,
    HID_INTERFACE,
    PID,
    REPORT_LENGTH,
    VID,
)
from .crc import crc16_xmodem
from .errors import (
    CrcError,
    DeviceNotFoundError,
    PermissionDeniedError,
    ProtocolError,
    TransportError,
)
from .protocol import u16le

REPORT_TYPES: dict[str, int] = {"input": 1, "output": 2, "feature": 3}
SYSFS_USB_DEVICES = "/sys/bus/usb/devices"


def _translate_usb_error(exc: BaseException) -> Exception:
    errnum = getattr(exc, "errno", None)
    if isinstance(exc, PermissionError) or errnum in (errno.EACCES, errno.EPERM):
        return PermissionDeniedError(
            "USB device access denied. Add a udev rule for 2e7e:0877 with MODE 0660 "
            "and TAG uaccess or run on the host with the proper user permissions."
        )
    if isinstance(exc, TimeoutError) or errnum == errno.ETIMEDOUT:
        return TransportError(f"USB control transfer timed out: {exc}")
    return TransportError(f"USB control transfer failed: {exc}")


def safe_ctrl_transfer(
    dev: Any,
    request_type: int,
    request: int,
    value: int,
    index: int,
    data_or_length: Any,
    *,
    timeout_ms: int = DEFAULT_TIMEOUT_MS,
) -> Any:
    try:
        return dev.ctrl_transfer(
            request_type,
            request,
            value,
            index,
            data_or_length,
            timeout=timeout_ms,
        )
    except (OSError, TimeoutError) as exc:
        raise _translate_usb_error(exc) from exc


def dispose_device(device: Any) -> None:
    import usb.util

    usb.util.dispose_resources(device)


class HidTransport:

    def __init__(
        self,
        dev: Any,
        interface: int = HID_INTERFACE,
        report_len: int = REPORT_LENGTH,
        *,
        report_id: int = 0,
        set_type: str = "feature",
        get_type: str = "feature",
        timeout_ms: int = DEFAULT_TIMEOUT_MS,
        verify_crc: bool = True,
        lock: threading.RLock | None = None,
    ) -> None:
        if report_len < 64:
            raise ValueError("report_len must be at least 64 bytes")
        if set_type not in REPORT_TYPES:
            raise ValueError(f"unknown set report type {set_type!r}")
        if get_type not in REPORT_TYPES:
            raise ValueError(f"unknown get report type {get_type!r}")
        self.dev = dev
        self.interface = int(interface)
        self.report_len = int(report_len)
        self.report_id = int(report_id)
        self.set_type_code = REPORT_TYPES[set_type]
        self.get_type_code = REPORT_TYPES[get_type]
        self.timeout_ms = int(timeout_ms)
        self.verify_crc = bool(verify_crc)
        self.lock = lock if lock is not None else threading.RLock()

    def finalize(self, packet: bytes | bytearray) -> bytearray:
        result = bytearray(packet[:self.report_len])
        if len(result) < self.report_len:
            result.extend(b"\x00" * (self.report_len - len(result)))
        crc = crc16_xmodem(bytes(result[2:self.report_len]))
        struct.pack_into("<H", result, 0, crc)
        return result

    def transact(self, packet: bytes | bytearray) -> bytearray:
        outgoing = self.finalize(packet)
        with self.lock:
            set_value = (self.set_type_code << 8) | self.report_id
            sent = safe_ctrl_transfer(
                self.dev,
                0x21,
                0x09,
                set_value,
                self.interface,
                outgoing,
                timeout_ms=self.timeout_ms,
            )
            if isinstance(sent, int) and sent != len(outgoing):
                raise TransportError(
                    f"SET_REPORT sent {sent} of {len(outgoing)} bytes"
                )
            get_value = (self.get_type_code << 8) | self.report_id
            raw = safe_ctrl_transfer(
                self.dev,
                0xA1,
                0x01,
                get_value,
                self.interface,
                self.report_len,
                timeout_ms=self.timeout_ms,
            )
        response = bytearray(self.report_len)
        raw_bytes = bytes(raw) if raw is not None else b""
        response[:min(len(raw_bytes), self.report_len)] = raw_bytes[:self.report_len]
        if self.verify_crc:
            received = u16le(response, 0)
            expected = crc16_xmodem(bytes(response[2:self.report_len]))
            if received != expected:
                raise CrcError(
                    f"response CRC mismatch: got 0x{received:04x}, expected 0x{expected:04x}"
                )
        return response

    def close(self) -> None:
        dispose_device(self.dev)


def find_device(
    vid: int = VID,
    pid: int = PID,
    *,
    backend: Any | None = None,
) -> Any:
    if backend is None:
        import usb.core

        finder: Callable[..., Any] = usb.core.find
    else:
        finder = backend.find
    try:
        device = finder(idVendor=vid, idProduct=pid)
    except (OSError, TimeoutError) as exc:
        raise _translate_usb_error(exc) from exc
    if device is None:
        raise DeviceNotFoundError(
            f"USB device {vid:04x}:{pid:04x} not found. Check cabling, power and "
            "that the camera has not entered DFU or a broken experimental mode."
        )
    return device


def read_sysfs_descriptors(dev: Any, vid: int = VID, pid: int = PID) -> bytes | None:
    base = Path(SYSFS_USB_DEVICES)
    if not base.exists():
        return None
    for directory in sorted(base.glob("*")):
        try:
            vendor = int((directory / "idVendor").read_text().strip(), 16)
            product = int((directory / "idProduct").read_text().strip(), 16)
            if vendor != vid or product != pid:
                continue
            bus = getattr(dev, "bus", None)
            address = getattr(dev, "address", None)
            if bus is not None:
                if int((directory / "busnum").read_text().strip(), 10) != bus:
                    continue
            if address is not None:
                if int((directory / "devnum").read_text().strip(), 10) != address:
                    continue
            descriptor_path = directory / "descriptors"
            if not descriptor_path.exists():
                continue
            raw = descriptor_path.read_bytes()
            if len(raw) >= 18:
                total = 18 + u16le(raw, 20)
                if len(raw) >= total:
                    return raw
        except (OSError, ValueError, IndexError):
            continue
    return None


def read_config_descriptor(dev: Any, vid: int = VID, pid: int = PID) -> bytes:
    raw = read_sysfs_descriptors(dev, vid, pid)
    if raw is not None:
        return raw
    head_raw = safe_ctrl_transfer(dev, 0x80, 0x06, 0x0200, 0, 9, timeout_ms=1500)
    head = bytes(head_raw)
    if len(head) < 9 or head[1] != 2:
        raise ProtocolError(f"unexpected configuration descriptor: {head.hex()}")
    total = u16le(head, 2)
    if total > 4096:
        raise TransportError(
            f"configuration descriptor is {total} bytes, above the 4096 byte "
            "libusb control transfer limit, and sysfs was not readable"
        )
    raw_data = safe_ctrl_transfer(dev, 0x80, 0x06, 0x0200, 0, total, timeout_ms=2000)
    result = bytes(raw_data)
    if len(result) < total:
        raise TransportError(
            f"short configuration descriptor: got {len(result)} of {total} bytes"
        )
    return result


def read_device_descriptor_raw(dev: Any) -> bytes:
    raw = bytes(safe_ctrl_transfer(dev, 0x80, 0x06, 0x0100, 0, 18, timeout_ms=1500))
    if len(raw) < 18:
        raise ProtocolError(f"short device descriptor: {len(raw)} bytes")
    return raw


def get_report_descriptor(dev: Any, interface: int, length: int | None = None) -> bytes:
    request_length = length if length is not None else 4096
    raw = bytes(
        safe_ctrl_transfer(
            dev,
            0x81,
            0x06,
            0x2200,
            interface,
            request_length,
            timeout_ms=1500,
        )
    )
    if length is not None and len(raw) < length:
        raw += b"\x00" * (length - len(raw))
    return raw


def read_string_descriptor(dev: Any, index: int, langid: int = 0x0409) -> str:
    if index == 0:
        value = 0x0300
        raw = bytes(safe_ctrl_transfer(dev, 0x80, 0x06, value, 0, 255, timeout_ms=1500))
    else:
        value = 0x0300 | (index & 0xFF)
        raw = bytes(
            safe_ctrl_transfer(dev, 0x80, 0x06, value, langid, 255, timeout_ms=1500)
        )
    if len(raw) < 2 or raw[1] != 3:
        raise ProtocolError("invalid string descriptor")
    declared = raw[0]
    end = min(declared, len(raw))
    return raw[2:end].decode("utf-16-le", errors="replace")
