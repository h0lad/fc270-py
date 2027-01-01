from __future__ import annotations

import uuid
from dataclasses import dataclass

from .constants import HID_INTERFACE
from .errors import ProtocolError
from .protocol import u16le, u32le

KNOWN_FORMAT_GUIDS: dict[str, str] = {
    "{32595559-0000-0010-8000-00AA00389B71}": "YUY2",
    "{47504A4D-0000-0010-8000-00AA00389B71}": "MJPEG",
    "{34363248-0000-0010-8000-00AA00389B71}": "H264",
    "{35363248-0000-0010-8000-00AA00389B71}": "H265",
}


def guid_from_usb_bytes(raw: bytes) -> str:
    if len(raw) != 16:
        return "?"
    return "{" + str(uuid.UUID(bytes_le=bytes(raw))).upper() + "}"


def format_bcd(value: int) -> str:
    return f"{value >> 8}.{value & 0xFF:02x}"


@dataclass(frozen=True, slots=True)
class DeviceDescriptor:

    raw: bytes
    bcd_usb: int
    device_class: int
    device_subclass: int
    device_protocol: int
    max_packet_size: int
    id_vendor: int
    id_product: int
    bcd_device: int
    manufacturer_index: int
    product_index: int
    serial_index: int
    num_configurations: int

    @property
    def bcd_usb_text(self) -> str:
        return format_bcd(self.bcd_usb)

    @property
    def bcd_device_text(self) -> str:
        return format_bcd(self.bcd_device)


@dataclass(frozen=True, slots=True)
class EndpointInfo:

    address: int
    transfer_type: int
    max_packet_size: int
    interval: int

    @property
    def direction(self) -> str:
        return "IN" if self.address & 0x80 else "OUT"

    @property
    def transfer_name(self) -> str:
        return {0: "control", 1: "isochronous", 2: "bulk", 3: "interrupt"}.get(
            self.transfer_type, "unknown"
        )


@dataclass(frozen=True, slots=True)
class HidInfo:

    bcd_hid: int
    country: int
    report_descriptors: tuple[tuple[int, int], ...]
    report_length: int | None

    @property
    def bcd_hid_text(self) -> str:
        return format_bcd(self.bcd_hid)


@dataclass(frozen=True, slots=True)
class InterfaceInfo:

    number: int
    alternate: int
    num_endpoints: int
    class_code: int
    subclass: int
    protocol: int
    endpoints: tuple[EndpointInfo, ...]
    hid: HidInfo | None


@dataclass(frozen=True, slots=True)
class XuInfo:

    unit_id: int
    guid: str
    num_controls: int
    source_pins: tuple[int, ...]
    bm_controls: bytes


@dataclass(frozen=True, slots=True)
class ConfigDescriptor:

    raw: bytes
    configuration_value: int
    total_length: int
    num_interfaces: int
    attributes: int
    max_power_ma: int
    interfaces: tuple[InterfaceInfo, ...]
    xus: tuple[XuInfo, ...]
    bcd_uvc: int | None
    audio_rates: tuple[int, ...]
    audio_channels: int | None
    audio_bits: int | None
    formats: tuple[str, ...]

    def interface(self, number: int, alternate: int = 0) -> InterfaceInfo | None:
        for item in self.interfaces:
            if item.number == number and item.alternate == alternate:
                return item
        return None

    def hid_interface(self) -> InterfaceInfo | None:
        direct = self.interface(HID_INTERFACE)
        if direct is not None:
            return direct
        for item in self.interfaces:
            if item.alternate == 0 and item.class_code == 3:
                return item
        return None

    def format_names(self) -> tuple[str, ...]:
        return self.formats


@dataclass(frozen=True, slots=True)
class HidReportLayout:

    lengths: dict[tuple[str, int], int]
    report_ids_used: bool

    @property
    def max_length(self) -> int | None:
        return max(self.lengths.values()) if self.lengths else None


def parse_device_descriptor(raw: bytes | bytearray) -> DeviceDescriptor:
    if len(raw) < 18:
        raise ProtocolError("device descriptor is shorter than 18 bytes")
    if raw[1] != 0x01:
        raise ProtocolError("descriptor is not a device descriptor")
    return DeviceDescriptor(
        raw=bytes(raw[:18]),
        bcd_usb=u16le(raw, 2),
        device_class=raw[4],
        device_subclass=raw[5],
        device_protocol=raw[6],
        max_packet_size=raw[7],
        id_vendor=u16le(raw, 8),
        id_product=u16le(raw, 10),
        bcd_device=u16le(raw, 12),
        manufacturer_index=raw[14],
        product_index=raw[15],
        serial_index=raw[16],
        num_configurations=raw[17],
    )


def _parse_hid_descriptor(descriptor: bytes) -> HidInfo:
    if len(descriptor) < 9:
        raise ProtocolError("HID descriptor is shorter than 9 bytes")
    count = descriptor[5]
    pairs: list[tuple[int, int]] = []
    for index in range(count):
        offset = 6 + index * 3
        if offset + 3 > len(descriptor):
            break
        pairs.append((descriptor[offset], u16le(descriptor, offset + 1)))
    report_length = None
    for descriptor_type, length in pairs:
        if descriptor_type == 0x22:
            report_length = length
            break
    return HidInfo(
        bcd_hid=u16le(descriptor, 2),
        country=descriptor[4],
        report_descriptors=tuple(pairs),
        report_length=report_length,
    )


def _parse_audio_format(descriptor: bytes) -> tuple[int | None, int | None, list[int]]:
    if len(descriptor) < 8 or descriptor[3] != 1:
        return None, None, []
    channels = descriptor[4]
    bits = descriptor[6]
    frequency_type = descriptor[7]
    rates: list[int] = []
    if frequency_type == 0:
        if len(descriptor) >= 14:
            low = int.from_bytes(descriptor[8:11], "little")
            high = int.from_bytes(descriptor[11:14], "little")
            rates.extend([low, high])
    else:
        for index in range(frequency_type):
            offset = 8 + index * 3
            if offset + 3 > len(descriptor):
                break
            rates.append(int.from_bytes(descriptor[offset:offset + 3], "little"))
    return channels, bits, rates


def parse_config_descriptor(raw: bytes | bytearray) -> ConfigDescriptor:
    data = bytes(raw)
    if len(data) < 9:
        raise ProtocolError("configuration descriptor is too short")
    offset = 0
    config_offset: int | None = None
    total_length = 0
    while offset + 2 <= len(data):
        length = data[offset]
        descriptor_type = data[offset + 1]
        if length < 2 or offset + length > len(data):
            break
        if descriptor_type == 0x02:
            if length < 9:
                raise ProtocolError("configuration header is shorter than 9 bytes")
            config_offset = offset
            total_length = u16le(data, offset + 2)
            break
        offset += length
    if config_offset is None:
        raise ProtocolError("no configuration descriptor found")
    end = config_offset + total_length
    if total_length < 9 or end > len(data):
        raise ProtocolError("configuration descriptor is truncated")
    config = data[config_offset:end]
    configuration_value = config[5]
    num_interfaces = config[4]
    attributes = config[7]
    max_power_ma = config[8] * 2

    interface_dicts: list[dict[str, object]] = []
    current: dict[str, object] | None = None
    xus: list[XuInfo] = []
    bcd_uvc: int | None = None
    audio_rates: list[int] = []
    audio_channels: int | None = None
    audio_bits: int | None = None
    formats: list[str] = []

    position = config[0]
    while position + 2 <= len(config):
        length = config[position]
        descriptor_type = config[position + 1]
        if length < 2 or position + length > len(config):
            break
        descriptor = config[position:position + length]
        if descriptor_type == 0x04 and length >= 9:
            current = {
                "number": descriptor[2],
                "alternate": descriptor[3],
                "num_endpoints": descriptor[4],
                "class_code": descriptor[5],
                "subclass": descriptor[6],
                "protocol": descriptor[7],
                "endpoints": [],
                "hid": None,
            }
            interface_dicts.append(current)
        elif descriptor_type == 0x05 and length >= 7 and current is not None:
            attributes_ep = descriptor[3]
            endpoints = current["endpoints"]
            assert isinstance(endpoints, list)
            endpoints.append(
                EndpointInfo(
                    address=descriptor[2],
                    transfer_type=attributes_ep & 0x03,
                    max_packet_size=u16le(descriptor, 4) & 0x7FF,
                    interval=descriptor[6],
                )
            )
        elif descriptor_type == 0x21 and length >= 9 and current is not None:
            current["hid"] = _parse_hid_descriptor(descriptor)
        elif descriptor_type == 0x24 and length >= 3 and current is not None:
            subtype = descriptor[2]
            class_code = int(current["class_code"])
            subclass = int(current["subclass"])
            if (
                subtype == 0x01
                and length >= 5
                and class_code == 0x0E
                and subclass == 0x01
            ):
                bcd_uvc = u16le(descriptor, 3)
            elif (
                subtype == 0x06
                and length >= 22
                and class_code == 0x0E
                and subclass == 0x01
            ):
                unit_id = descriptor[3]
                guid = guid_from_usb_bytes(descriptor[4:20])
                num_controls = descriptor[20]
                num_pins = descriptor[21]
                pin_end = min(len(descriptor), 22 + num_pins)
                pins = tuple(descriptor[22:pin_end])
                control_bytes = (num_controls + 7) // 8
                controls = bytes(descriptor[pin_end:pin_end + control_bytes])
                xus.append(
                    XuInfo(
                        unit_id=unit_id,
                        guid=guid,
                        num_controls=num_controls,
                        source_pins=pins,
                        bm_controls=controls,
                    )
                )
            elif (
                subtype == 0x02
                and class_code == 0x01
                and subclass == 0x02
            ):
                channels, bits, rates = _parse_audio_format(descriptor)
                if channels is not None:
                    audio_channels = channels
                if bits is not None:
                    audio_bits = bits
                for rate in rates:
                    if rate not in audio_rates:
                        audio_rates.append(rate)
            elif subtype in (0x04, 0x06, 0x10, 0x13) and length >= 21:
                if class_code == 0x0E:
                    guid = guid_from_usb_bytes(descriptor[5:21])
                    formats.append(KNOWN_FORMAT_GUIDS.get(guid, guid))
        position += length

    interfaces = tuple(
        InterfaceInfo(
            number=int(item["number"]),
            alternate=int(item["alternate"]),
            num_endpoints=int(item["num_endpoints"]),
            class_code=int(item["class_code"]),
            subclass=int(item["subclass"]),
            protocol=int(item["protocol"]),
            endpoints=tuple(item["endpoints"]),
            hid=item["hid"],
        )
        for item in interface_dicts
    )
    return ConfigDescriptor(
        raw=config,
        configuration_value=configuration_value,
        total_length=total_length,
        num_interfaces=num_interfaces,
        attributes=attributes,
        max_power_ma=max_power_ma,
        interfaces=interfaces,
        xus=tuple(xus),
        bcd_uvc=bcd_uvc,
        audio_rates=tuple(audio_rates),
        audio_channels=audio_channels,
        audio_bits=audio_bits,
        formats=tuple(dict.fromkeys(formats)),
    )


def parse_hid_report_descriptor(descriptor: bytes | bytearray) -> HidReportLayout:
    data = bytes(descriptor)
    index = 0
    report_size = 0
    report_count = 0
    report_id = 0
    bits: dict[tuple[str, int], int] = {}
    ids_used = False
    while index < len(data):
        prefix = data[index]
        if prefix == 0xFE:
            if index + 2 >= len(data):
                break
            size = data[index + 1] + 3
            index += size
            continue
        size_code = prefix & 0x03
        size = (0, 1, 2, 4)[size_code]
        btype = (prefix >> 2) & 0x03
        tag = (prefix >> 4) & 0x0F
        if index + 1 + size > len(data):
            break
        udata = int.from_bytes(data[index + 1:index + 1 + size], "little") if size else 0
        if btype == 1:
            if tag == 0x7:
                report_size = udata
            elif tag == 0x8:
                report_id = udata
                if report_id != 0:
                    ids_used = True
            elif tag == 0x9:
                report_count = udata
        elif btype == 0 and tag in (0x8, 0x9, 0x0B):
            report_type = {0x08: "input", 0x09: "output", 0x0B: "feature"}[tag]
            key = (report_type, report_id)
            bits[key] = bits.get(key, 0) + report_size * report_count
        index += 1 + size
    lengths: dict[tuple[str, int], int] = {}
    for key, bit_count in bits.items():
        length = (bit_count + 7) // 8
        if ids_used:
            length += 1
        lengths[key] = length
    return HidReportLayout(lengths=lengths, report_ids_used=ids_used)
