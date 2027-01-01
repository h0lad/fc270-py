from __future__ import annotations

import struct

import pytest

from ft270.descriptors import (
    format_bcd,
    guid_from_usb_bytes,
    parse_config_descriptor,
    parse_device_descriptor,
    parse_hid_report_descriptor,
)
from ft270.errors import ProtocolError


def _device_descriptor() -> bytes:
    return struct.pack(
        "<BBHBBBBHHHBBBB",
        18,
        1,
        0x0210,
        0xEF,
        2,
        1,
        64,
        0x2E7E,
        0x0877,
        0x9037,
        1,
        2,
        3,
        1,
    )


def _interface(number: int, alt: int, endpoints: int, cls: int, sub: int, proto: int) -> bytes:
    return bytes([9, 4, number, alt, endpoints, cls, sub, proto, 0])


def _endpoint(address: int, attrs: int, packet: int, interval: int) -> bytes:
    return bytes([7, 5, address, attrs]) + struct.pack("<H", packet) + bytes([interval])


def _hid(length: int) -> bytes:
    return bytes([9, 0x21, 0x11, 0x01, 0, 1, 0x22]) + struct.pack("<H", length)


def _xu(unit: int, guid_bytes: bytes, controls: int, pins: bytes, bm: bytes) -> bytes:
    body = bytes([4, 0x24, 0x06, unit]) + guid_bytes + bytes([controls, len(pins)]) + pins + bm + bytes([0])
    return bytes([len(body)]) + body[1:]


def _config_blob() -> bytes:
    vid_guid = bytes.fromhex("48 32 36 35 00 00 10 00 80 00 00 AA 00 38 9B 71")
    yuy2_guid = bytes.fromhex("59 55 59 32 00 00 10 00 80 00 00 AA 00 38 9B 71")
    unknown_guid = bytes(range(16))
    xus = _xu(12, vid_guid, 7, b"\x01", b"\x7f")
    xus2 = _xu(16, unknown_guid, 1, b"", b"\x01\x00")
    audio_format = bytes([14, 0x24, 0x02, 0x01, 2, 2, 16, 2]) + (48000).to_bytes(3, "little") + (16000).to_bytes(3, "little")
    audio_continuous = bytes([14, 0x24, 0x02, 0x01, 1, 2, 16, 0]) + (8000).to_bytes(3, "little") + (96000).to_bytes(3, "little")
    vc_header = bytes([13, 0x24, 0x01, 0x50, 0x01, 0, 0, 0, 0, 1, 1, 0, 0])
    vc_header_short = bytes([4, 0x24, 0x01, 0x10])
    short_xu = bytes([8, 0x24, 0x06, 12, 1, 2, 3, 4])


    ac_header = bytes([9, 0x24, 0x01, 0x00, 0x01, 1, 0, 0, 0])
    ac_input_terminal = bytes([12, 0x24, 0x01, 0x01, 0x02, 0x01, 0x01, 0, 0, 0, 0, 0])
    ac_output_terminal = bytes([9, 0x24, 0x01, 0x03, 0x03, 0x01, 0, 0, 0])


    ac_bogus_format = bytes([9, 0x24, 0x02, 0x00, 0, 0, 3, 0, 0])
    ac_wrong_class_xu = bytes([26, 0x24, 0x06, 99]) + unknown_guid + bytes([1, 0]) + b"\x01" + bytes(3)
    format_h264 = bytes([27, 0x24, 0x10, 1, 1]) + vid_guid + bytes([0]) * 6
    format_yuy2 = bytes([27, 0x24, 0x04, 1, 1]) + yuy2_guid + bytes([0]) * 6
    format_other = bytes([27, 0x24, 0x13, 1, 1]) + vid_guid + bytes([0]) * 6
    format_short = bytes([5, 0x24, 0x04, 1, 1])
    vs_wrong_subclass_header = bytes([5, 0x24, 0x01, 0x50, 0x01])


    as_short_format = bytes([4, 0x24, 0x02, 0x01])
    as_bad_tag = bytes([8, 0x24, 0x02, 0x02, 2, 2, 16, 2])
    as_short_continuous = bytes([10, 0x24, 0x02, 0x01, 1, 2, 16, 0, 0, 0])
    as_truncated_discrete = bytes([11, 0x24, 0x02, 0x01, 1, 2, 16, 2]) + (48000).to_bytes(3, "little")
    body = b"".join(
        [
            _interface(0, 0, 1, 0x0E, 1, 0),
            vc_header,
            vc_header_short,
            short_xu,
            xus,
            xus2,
            _endpoint(0x87, 3, 64, 8),
            _interface(1, 0, 0, 0x0E, 2, 0),
            vs_wrong_subclass_header,
            format_h264,
            format_yuy2,
            format_other,
            format_short,
            _interface(2, 0, 0, 3, 0, 0),
            _hid(22),
            _interface(3, 0, 0, 1, 1, 0),
            ac_header,
            ac_input_terminal,
            ac_output_terminal,
            ac_bogus_format,
            ac_wrong_class_xu,
            _interface(4, 0, 1, 1, 2, 0),
            audio_format,
            audio_continuous,
            as_short_format,
            as_bad_tag,
            as_short_continuous,
            as_truncated_discrete,
            _endpoint(0x83, 1, 64, 1),
            b"\x06\x00\x00",
        ]
    )
    header = bytes([9, 2]) + struct.pack("<H", 9 + len(body)) + bytes([6, 2, 0, 0x80, 250])
    return header + body


def test_guid_and_bcd_helpers() -> None:
    raw = bytes.fromhex("48 32 36 35 00 00 10 00 80 00 00 AA 00 38 9B 71")
    assert guid_from_usb_bytes(raw) == "{35363248-0000-0010-8000-00AA00389B71}"
    assert guid_from_usb_bytes(b"x") == "?"
    assert format_bcd(0x0110) == "1.10"
    assert format_bcd(0x0150) == "1.50"


def test_device_descriptor_parse_and_errors() -> None:
    raw = _device_descriptor()
    parsed = parse_device_descriptor(raw)
    assert parsed.id_vendor == 0x2E7E
    assert parsed.id_product == 0x0877
    assert parsed.bcd_usb_text == "2.10"
    assert parsed.bcd_device_text == "144.37"
    assert parsed.num_configurations == 1
    assert len(parsed.raw) == 18
    with pytest.raises(ProtocolError):
        parse_device_descriptor(b"short")
    bad = bytearray(raw)
    bad[1] = 2
    with pytest.raises(ProtocolError):
        parse_device_descriptor(bad)


def test_config_descriptor_parse_full_features() -> None:
    config = _config_blob()
    full = _device_descriptor() + config
    parsed = parse_config_descriptor(full)
    assert parsed.configuration_value == 2
    assert parsed.total_length == len(config)
    assert parsed.num_interfaces == 6
    assert parsed.max_power_ma == 500


    assert parsed.bcd_uvc == 0x0150
    assert parsed.audio_channels == 1
    assert parsed.audio_bits == 16
    assert parsed.audio_rates == (48000, 16000, 8000, 96000)
    assert 3 not in parsed.audio_rates
    assert [xu.unit_id for xu in parsed.xus] == [12, 16]
    assert parsed.formats == ("H265", "YUY2")
    assert parsed.interface(0) is not None
    assert parsed.interface(0, 99) is None
    assert parsed.hid_interface() is not None
    assert parsed.hid_interface().hid.report_length == 22
    assert parsed.hid_interface().hid.bcd_hid_text == "1.11"
    assert parsed.interfaces[0].endpoints[0].direction == "IN"
    assert parsed.interfaces[0].endpoints[0].transfer_name == "interrupt"
    assert parsed.interfaces[-1].endpoints[0].transfer_name == "isochronous"
    assert parsed.interface(1).hid is None
    assert [xu.unit_id for xu in parsed.xus] == [12, 16]
    assert parsed.xus[0].source_pins == (1,)
    assert parsed.xus[0].bm_controls == b"\x7f"
    assert parsed.format_names() == ("H265", "YUY2")


def test_config_descriptor_edge_branches() -> None:
    config = _config_blob()
    parsed = parse_config_descriptor(config)
    assert parsed.interface(3) is not None
    custom = bytearray(config)
    offset = 0
    while offset + 2 <= len(custom):
        length = custom[offset]
        if length < 2:
            break
        if custom[offset + 1] == 0x04 and length >= 9 and custom[offset + 5] == 0x0E:
            custom[offset + 5] = 0xFF
        offset += length
    parsed_custom = parse_config_descriptor(bytes(custom))
    assert parsed_custom.formats == ()

    minimal_audio = ConfigAudioBuilder()
    parsed_audio = parse_config_descriptor(minimal_audio.blob)
    assert parsed_audio.audio_channels == 1
    assert parsed_audio.audio_bits == 16
    assert parsed_audio.audio_rates == (8000, 96000)

    no_hid_report_length = ConfigHidBuilder().blob
    parsed_hid = parse_config_descriptor(no_hid_report_length)
    assert parsed_hid.hid_interface().hid.report_length is None

    fallback_hid = ConfigFallbackHidBuilder().blob
    parsed_fallback = parse_config_descriptor(fallback_hid)
    assert parsed_fallback.hid_interface().number == 3
    assert parsed_fallback.hid_interface().hid is None

    with pytest.raises(ProtocolError):
        parse_config_descriptor(b"short")
    with pytest.raises(ProtocolError):
        parse_config_descriptor(bytes([9, 4, 0, 0, 0, 0, 0, 0, 0]))
    bad_header = bytes([8, 2, 9, 0, 1, 1, 0, 0x80, 250])
    with pytest.raises(ProtocolError):
        parse_config_descriptor(bad_header)
    truncated = bytes([9, 2, 100, 0, 1, 1, 0, 0x80, 250])
    with pytest.raises(ProtocolError):
        parse_config_descriptor(truncated)
    weird = bytes([9, 2, 12, 0, 1, 1, 0, 0x80, 250, 1, 0x04, 0])
    parsed_weird = parse_config_descriptor(weird)
    assert parsed_weird.total_length == 12
    with pytest.raises(ProtocolError):
        parse_config_descriptor(bytes([2, 1, 0]))

    extra_descriptor = bytes([9, 2, 15, 0, 1, 1, 0, 0x80, 250, 0, 0x04, 0, 3, 0x99, 0])
    parsed_extra = parse_config_descriptor(extra_descriptor)
    assert parsed_extra.total_length == 15


class ConfigAudioBuilder:
    blob = b"".join(
        [
            bytes([9, 2, 9 + 9 + 14, 0, 1, 1, 0, 0x80, 250]),
            _interface(0, 0, 0, 1, 2, 0),
            bytes([14, 0x24, 0x02, 0x01, 1, 2, 16, 0])
            + (8000).to_bytes(3, "little")
            + (96000).to_bytes(3, "little"),
        ]
    )


class ConfigHidBuilder:
    hid_no_report = bytes([9, 0x21, 0x11, 0x01, 0, 1, 0x21]) + struct.pack("<H", 4)
    blob = b"".join(
        [
            bytes([9, 2, 9 + 9 + 9, 0, 1, 1, 0, 0x80, 250]),
            _interface(2, 0, 0, 3, 0, 0),
            hid_no_report,
        ]
    )


class ConfigFallbackHidBuilder:
    blob = b"".join(
        [
            bytes([9, 2, 9 + 9, 0, 1, 1, 0, 0x80, 250]),
            _interface(3, 0, 0, 3, 0, 0),
        ]
    )


def test_hid_descriptor_parse_errors_and_report_layout() -> None:
    with pytest.raises(ProtocolError):
        parse_config_descriptor(
            b"".join(
                [
                    bytes([9, 2, 9 + 9 + 9, 0, 1, 1, 0, 0x80, 250]),
                    _interface(2, 0, 0, 3, 0, 0),
                    bytes([9, 0x21, 0, 0]),
                ]
            )
        )
    report = bytes.fromhex(
        "06 00 ff 09 00 a1 01 09 01 15 00 26 ff 00 75 08 96 00 08 b1 02 c0"
    )
    layout = parse_hid_report_descriptor(report)
    assert layout.lengths[("feature", 0)] == 2048
    assert layout.report_ids_used is False
    assert layout.max_length == 2048
    report_ids = bytes.fromhex("06 00 ff 85 01 09 01 75 08 95 01 81 02 91 02 00")
    layout_ids = parse_hid_report_descriptor(report_ids)
    assert layout_ids.report_ids_used is True
    assert layout_ids.lengths[("input", 1)] == 2
    assert layout_ids.lengths[("output", 1)] == 2
    long_item = bytes([0xFE, 1, 0, 0xAA, 0x75, 8, 0x95, 1, 0xB1, 1])
    layout_long = parse_hid_report_descriptor(long_item)
    assert layout_long.lengths[("feature", 0)] == 1
    assert parse_hid_report_descriptor(bytes([0xFE])).lengths == {}
    assert parse_hid_report_descriptor(bytes([0x75, 8])).lengths == {}
    assert parse_hid_report_descriptor(bytes([0x26, 1])).lengths == {}
    assert parse_hid_report_descriptor(b"").max_length is None
