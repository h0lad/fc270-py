from __future__ import annotations

import errno
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from .constants import (
    UVC_QUERY_GET_CUR,
    UVC_QUERY_GET_DEF,
    UVC_QUERY_GET_INFO,
    UVC_QUERY_GET_LEN,
    UVC_QUERY_GET_MAX,
    UVC_QUERY_GET_MIN,
    UVC_QUERY_GET_RES,
    UVC_QUERY_SET_CUR,
    UVC_REQUEST_TYPE_GET,
    UVC_REQUEST_TYPE_SET,
    VIDEO_CONTROL_INTERFACE,
)
from .descriptors import ConfigDescriptor, XuInfo
from .errors import ProtocolError, UvcError
from .transport import dispose_device

STANDARD_UNIT_SELECTORS: dict[str, int] = {
    "scanning_mode": 0x01,
    "ae_mode": 0x02,
    "ae_priority": 0x03,
    "exposure_time_absolute": 0x04,
    "exposure_time_relative": 0x05,
    "focus_absolute": 0x06,
    "focus_relative": 0x08,
    "focus_auto": 0x0A,
    "iris_absolute": 0x0B,
    "iris_relative": 0x0C,
    "zoom_absolute": 0x0D,
    "zoom_relative": 0x0F,
    "pantilt_absolute": 0x10,
    "pantilt_relative": 0x12,
    "roll_absolute": 0x13,
    "roll_relative": 0x14,
    "brightness": 0x02,
    "contrast": 0x03,
    "hue": 0x06,
    "saturation": 0x07,
    "sharpness": 0x08,
    "gamma": 0x09,
    "white_balance_temperature": 0x0A,
    "white_balance_component": 0x0B,
    "backlight_compensation": 0x01,
    "gain": 0x04,
    "power_line_frequency": 0x05,
    "digital_multiplier": 0x0C,
}

_STRING_TO_QUERY = {
    "get_cur": UVC_QUERY_GET_CUR,
    "get_min": UVC_QUERY_GET_MIN,
    "get_max": UVC_QUERY_GET_MAX,
    "get_res": UVC_QUERY_GET_RES,
    "get_len": UVC_QUERY_GET_LEN,
    "get_info": UVC_QUERY_GET_INFO,
    "get_def": UVC_QUERY_GET_DEF,
}


@dataclass(frozen=True, slots=True)
class UvcQueryResult:

    unit: int
    selector: int
    query: int
    data: bytes


@dataclass(frozen=True, slots=True)
class XuControlInfo:

    unit: int
    selector: int
    info: bytes | None
    length: int | None
    cur: bytes | None
    default: bytes | None
    minimum: bytes | None
    maximum: bytes | None
    resolution: bytes | None
    truncated: bool
    errors: dict[str, str] = field(default_factory=dict)


def normalize_guid(guid: str) -> str:
    text = guid.strip().upper()
    if not text.startswith("{"):
        text = "{" + text
    if not text.endswith("}"):
        text = text + "}"
    return text


class UvcController:

    def __init__(
        self,
        control: Any,
        descriptors: ConfigDescriptor | None = None,
        *,
        timeout_ms: int = 2000,
        reopen: Callable[[], Any] | None = None,
        dispose: Callable[[Any], None] = dispose_device,
    ) -> None:
        self.control = control
        self.descriptors = descriptors
        self.timeout_ms = int(timeout_ms)
        self.reopen = reopen
        self.dispose = dispose

    def _raw_transfer(
        self,
        control: Any,
        request_type: int,
        request: int,
        value: int,
        index: int,
        data_or_length: Any,
    ) -> Any:
        return control.ctrl_transfer(
            request_type,
            request,
            value,
            index,
            data_or_length,
            timeout=self.timeout_ms,
        )

    def _detached_transfer(
        self,
        request_type: int,
        request: int,
        value: int,
        index: int,
        data_or_length: Any,
    ) -> Any:
        try:
            device = self.reopen()
            detached = False
            try:
                active = getattr(device, "is_kernel_driver_active", None)
                if active is not None and not active(VIDEO_CONTROL_INTERFACE):
                    return self._raw_transfer(
                        device,
                        request_type,
                        request,
                        value,
                        index,
                        data_or_length,
                    )
                device.detach_kernel_driver(VIDEO_CONTROL_INTERFACE)
                detached = True
                return self._raw_transfer(
                    device,
                    request_type,
                    request,
                    value,
                    index,
                    data_or_length,
                )
            finally:
                self.dispose(device)
                if detached:
                    reattach = self.reopen()
                    try:
                        reattach.attach_kernel_driver(VIDEO_CONTROL_INTERFACE)
                    finally:
                        self.dispose(reattach)
        except (OSError, TimeoutError) as exc:
            raise UvcError(
                f"UVC control transfer failed after kernel driver detach: {exc}"
            ) from exc

    def _ctrl_transfer(
        self,
        request_type: int,
        request: int,
        value: int,
        index: int,
        data_or_length: Any,
    ) -> Any:
        try:
            return self._raw_transfer(
                self.control,
                request_type,
                request,
                value,
                index,
                data_or_length,
            )
        except (OSError, TimeoutError) as exc:
            if getattr(exc, "errno", None) == errno.EBUSY and self.reopen is not None:
                return self._detached_transfer(
                    request_type,
                    request,
                    value,
                    index,
                    data_or_length,
                )
            raise UvcError(f"UVC control transfer failed: {exc}") from exc

    def query(
        self,
        *,
        unit: int,
        selector: int,
        query: int,
        size: int,
        interface: int = VIDEO_CONTROL_INTERFACE,
    ) -> UvcQueryResult:
        if query == UVC_QUERY_SET_CUR or not (query & 0x80):
            raise UvcError("query must be a GET style UVC request")
        raw = self._ctrl_transfer(
            UVC_REQUEST_TYPE_GET,
            query,
            selector << 8,
            (unit << 8) | interface,
            size,
        )
        data = bytes(raw) if raw is not None else b""
        if len(data) < size:
            raise UvcError(f"short UVC response: got {len(data)} expected {size}")
        return UvcQueryResult(unit=unit, selector=selector, query=query, data=data[:size])

    def get_cur(
        self,
        unit: int,
        selector: int,
        size: int,
        *,
        interface: int = VIDEO_CONTROL_INTERFACE,
    ) -> bytes:
        return self.query(
            unit=unit,
            selector=selector,
            query=UVC_QUERY_GET_CUR,
            size=size,
            interface=interface,
        ).data

    def get_min(
        self,
        unit: int,
        selector: int,
        size: int,
        *,
        interface: int = VIDEO_CONTROL_INTERFACE,
    ) -> bytes:
        return self.query(
            unit=unit,
            selector=selector,
            query=UVC_QUERY_GET_MIN,
            size=size,
            interface=interface,
        ).data

    def get_max(
        self,
        unit: int,
        selector: int,
        size: int,
        *,
        interface: int = VIDEO_CONTROL_INTERFACE,
    ) -> bytes:
        return self.query(
            unit=unit,
            selector=selector,
            query=UVC_QUERY_GET_MAX,
            size=size,
            interface=interface,
        ).data

    def get_res(
        self,
        unit: int,
        selector: int,
        size: int,
        *,
        interface: int = VIDEO_CONTROL_INTERFACE,
    ) -> bytes:
        return self.query(
            unit=unit,
            selector=selector,
            query=UVC_QUERY_GET_RES,
            size=size,
            interface=interface,
        ).data

    def get_len(
        self,
        unit: int,
        selector: int,
        *,
        interface: int = VIDEO_CONTROL_INTERFACE,
    ) -> int:
        data = self.query(
            unit=unit,
            selector=selector,
            query=UVC_QUERY_GET_LEN,
            size=2,
            interface=interface,
        ).data
        return int.from_bytes(data, "little")

    def get_info(
        self,
        unit: int,
        selector: int,
        *,
        interface: int = VIDEO_CONTROL_INTERFACE,
    ) -> bytes:
        return self.query(
            unit=unit,
            selector=selector,
            query=UVC_QUERY_GET_INFO,
            size=1,
            interface=interface,
        ).data

    def get_def(
        self,
        unit: int,
        selector: int,
        size: int,
        *,
        interface: int = VIDEO_CONTROL_INTERFACE,
    ) -> bytes:
        return self.query(
            unit=unit,
            selector=selector,
            query=UVC_QUERY_GET_DEF,
            size=size,
            interface=interface,
        ).data

    def set_cur(
        self,
        unit: int,
        selector: int,
        value: bytes | bytearray,
        *,
        interface: int = VIDEO_CONTROL_INTERFACE,
    ) -> int:
        payload = bytes(value)
        sent = self._ctrl_transfer(
            UVC_REQUEST_TYPE_SET,
            UVC_QUERY_SET_CUR,
            selector << 8,
            (unit << 8) | interface,
            payload,
        )
        if sent is None:
            return len(payload)
        if isinstance(sent, int):
            if sent != len(payload):
                raise UvcError(f"short UVC write: sent {sent} of {len(payload)} bytes")
            return sent
        return len(payload)

    def query_named(
        self,
        name: str,
        unit: int,
        selector: int,
        size: int,
        *,
        interface: int = VIDEO_CONTROL_INTERFACE,
    ) -> UvcQueryResult:
        query = _STRING_TO_QUERY.get(name)
        if query is None:
            raise ProtocolError(f"unknown UVC query name {name!r}")
        return self.query(
            unit=unit,
            selector=selector,
            query=query,
            size=size,
            interface=interface,
        )

    def _capture(
        self,
        errors: dict[str, str],
        name: str,
        query: Callable[[], Any],
    ) -> Any:
        try:
            return query()
        except UvcError as exc:
            errors[name] = str(exc)
            return None

    def probe_selector(
        self,
        unit: int,
        selector: int,
        *,
        max_size: int = 64,
        interface: int = VIDEO_CONTROL_INTERFACE,
    ) -> XuControlInfo:
        if max_size < 1:
            raise ValueError("max_size must be positive")
        errors: dict[str, str] = {}
        info = self._capture(
            errors,
            "info",
            lambda: self.get_info(unit, selector, interface=interface),
        )
        length = self._capture(
            errors,
            "length",
            lambda: self.get_len(unit, selector, interface=interface),
        )
        cur = default = minimum = maximum = resolution = None
        truncated = False
        if isinstance(length, int) and length > 0:
            size = min(length, max_size)
            truncated = length > max_size
            cur = self._capture(
                errors,
                "cur",
                lambda: self.get_cur(unit, selector, size, interface=interface),
            )
            default = self._capture(
                errors,
                "def",
                lambda: self.get_def(unit, selector, size, interface=interface),
            )
            minimum = self._capture(
                errors,
                "min",
                lambda: self.get_min(unit, selector, size, interface=interface),
            )
            maximum = self._capture(
                errors,
                "max",
                lambda: self.get_max(unit, selector, size, interface=interface),
            )
            resolution = self._capture(
                errors,
                "res",
                lambda: self.get_res(unit, selector, size, interface=interface),
            )
        return XuControlInfo(
            unit=unit,
            selector=selector,
            info=info,
            length=length,
            cur=cur,
            default=default,
            minimum=minimum,
            maximum=maximum,
            resolution=resolution,
            truncated=truncated,
            errors=errors,
        )

    def discover_xus(
        self,
        *,
        unit_ids: tuple[int, ...] | None = None,
        max_size: int = 64,
    ) -> tuple[XuControlInfo, ...]:
        if self.descriptors is None:
            raise UvcError("configuration descriptors are required to resolve XUs")
        discovered: list[XuControlInfo] = []
        for info in self.descriptors.xus:
            if unit_ids is not None and info.unit_id not in unit_ids:
                continue
            for selector in range(1, info.num_controls + 1):
                discovered.append(
                    self.probe_selector(
                        info.unit_id,
                        selector,
                        max_size=max_size,
                    )
                )
        return tuple(discovered)

    def list_xus(self) -> tuple[XuInfo, ...]:
        if self.descriptors is None:
            raise UvcError("configuration descriptors are required to resolve XUs")
        return self.descriptors.xus

    def unit_for_guid(self, guid: str) -> int:
        if self.descriptors is None:
            raise UvcError("configuration descriptors are required to resolve XUs")
        wanted = normalize_guid(guid)
        for info in self.descriptors.xus:
            if info.guid.upper() == wanted:
                return info.unit_id
        raise UvcError(f"extension unit GUID {wanted} not found")
    def get_xu(
        self,
        guid: str,
        selector: int,
        size: int,
        *,
        query: str = "get_cur",
        interface: int = VIDEO_CONTROL_INTERFACE,
    ) -> bytes:
        unit = self.unit_for_guid(guid)
        result = self.query_named(
            query,
            unit,
            selector,
            size,
            interface=interface,
        )
        return result.data

    def set_xu(
        self,
        guid: str,
        selector: int,
        value: bytes | bytearray,
        *,
        interface: int = VIDEO_CONTROL_INTERFACE,
    ) -> int:
        unit = self.unit_for_guid(guid)
        return self.set_cur(unit, selector, value, interface=interface)
