from __future__ import annotations

import struct
from pathlib import Path

import pytest

from ft270.crc import crc16_xmodem
from ft270.errors import ConfigError, ProtocolError
from ft270.features import (
    FEATURES,
    FeatureKind,
    feature_expected_values,
    parse_bool_value,
)
from ft270.ini import IniDocument, KeyValueDocument, parse_ini_dict
from ft270.protocol import (
    build_command_packet,
    build_file_data_packet,
    build_file_info_packet,
    build_version_packet,
    parse_file_data_response,
    parse_file_info_response,
    parse_version_response,
    p32le,
    status_name,
    u16le,
    u32le,
)
from ft270.safety import (
    Permission,
    RiskLevel,
    SafetyPolicy,
)


def test_public_exports_include_runtime_and_xu_probe_types() -> None:
    import ft270

    for name in (
        "RuntimeInspector",
        "RuntimeSnapshot",
        "SAFE_SYSTEM_FILES",
        "XuControlInfo",
        "MENU_ACTION_NAMES",
        "MENU_SELECTORS",
        "MENU_UNIT",
        "MenuAction",
        "MenuController",
        "MenuState",
    ):
        assert name in ft270.__all__
        assert getattr(ft270, name) is not None
    assert ft270.MENU_UNIT == 19
    assert set(ft270.__all__).issubset(set(dir(ft270)))


def test_public_exports_include_proxy_symbols_and_proxy_error() -> None:
    import ft270
    from ft270.errors import ProxyError

    for name in (
        "AUTOFRAME_NOTIFY_PORTS",
        "AUTOFOCUS_POSITION_FILE",
        "AUTOFOCUS_REPLY_PORT",
        "AUTOFOCUS_UDP_PORT",
        "AUTOFOCUS_VERSION_FILE",
        "HELPER_REMOTE_PATH",
        "PERSON_TRACK_DETECT_PORT",
        "PERSON_TRACK_REMOTE_PORT",
        "VISCA_PAN_TILT_STOP",
        "VISCA_PORT",
        "VISCA_UDP_PORTS",
        "VISCA_ZOOM_STOP",
        "AutofocusFrame",
        "ProxyError",
        "ProxyHelperStatus",
        "ProxyMapping",
        "UdpProxyServer",
        "UdpReply",
        "UdpTunnel",
        "ViscaReply",
        "build_autofocus_frame",
        "build_visca_command",
        "parse_autofocus_frame",
        "parse_proxy_mapping",
        "parse_visca_reply",
    ):
        assert name in ft270.__all__
        assert getattr(ft270, name) is not None
    assert ft270.ProxyError is ProxyError
    assert issubclass(ProxyError, ft270.FC270Error)
    assert str(ProxyError("helper failed")) == "helper failed"
    assert set(ft270.__all__).issubset(set(dir(ft270)))


def test_crc_known_vector_and_empty() -> None:
    assert crc16_xmodem(b"123456789") == 0x31C3
    assert crc16_xmodem(b"") == 0


def test_integer_helpers_and_status() -> None:
    buf = bytearray(8)
    assert u16le(b"\x34\x12", 0) == 0x1234
    assert u32le(b"\x78\x56\x34\x12", 0) == 0x12345678
    p32le(buf, 2, 0xCAFEBABE)
    assert buf[2:6] == b"\xbe\xba\xfe\xca"
    assert status_name(8) == "8 (ACK)"
    assert status_name(99) == "99 (?)"


def test_version_packets_and_errors() -> None:
    with pytest.raises(ValueError):
        build_version_packet(32)
    packet = build_version_packet()
    assert packet[2] == ord("V")
    assert packet[8] == 1
    response = bytearray(64)
    response[2] = ord("V")
    response[9:13] = struct.pack("<I", 5)
    response[13:18] = b"9.0.3"
    assert parse_version_response(response) == b"9.0.3"
    with pytest.raises(ProtocolError):
        parse_version_response(b"short")
    bad_head = bytearray(response)
    bad_head[2] = ord("F")
    with pytest.raises(ProtocolError):
        parse_version_response(bad_head)
    too_big = bytearray(response)
    too_big[9:13] = struct.pack("<I", 100)
    with pytest.raises(ProtocolError):
        parse_version_response(too_big)


def test_file_info_packets_and_parse() -> None:
    packet = build_file_info_packet(128, 1, b"/data/config.ini")
    assert packet[2] == ord("F")
    assert packet[3] == ord("i")
    assert packet[12] == 1
    assert packet[24:24 + 16] == b"/data/config.ini"
    close_packet = build_file_info_packet(128, 1, close=True)
    assert close_packet[12] == 2
    with pytest.raises(ProtocolError):
        build_file_info_packet(64, 1, "")
    with pytest.raises(ProtocolError):
        build_file_info_packet(64, 1, b"a\x00b")
    with pytest.raises(ProtocolError):
        build_file_info_packet(64, 1, "x" * 41)
    with pytest.raises(ProtocolError):
        build_file_info_packet(64, 3, "x")
    response = bytearray(64)
    response[2] = ord("F")
    response[8:12] = struct.pack("<I", 1234)
    response[13] = 8
    parsed = parse_file_info_response(response)
    assert parsed.ok
    assert parsed.size == 1234
    assert parsed.status_text == "8 (ACK)"
    bad = bytearray(response)
    bad[13] = 10
    assert not parse_file_info_response(bad).ok
    with pytest.raises(ProtocolError):
        parse_file_info_response(b"short")
    bad_head = bytearray(response)
    bad_head[2] = ord("V")
    with pytest.raises(ProtocolError):
        parse_file_info_response(bad_head)


def test_file_data_packets_and_parse() -> None:
    packet = build_file_data_packet(128, 4096, 100)
    assert packet[2] == ord("F")
    assert packet[3] == ord("d")
    assert u32le(packet, 12) == 4096
    assert u32le(packet, 20) == 100
    with pytest.raises(ProtocolError):
        build_file_data_packet(128, -1, 1)
    with pytest.raises(ProtocolError):
        build_file_data_packet(128, 0, 0)
    with pytest.raises(ProtocolError):
        build_file_data_packet(128, 0, 200)
    response = bytearray(128)
    response[2] = ord("F")
    response[17] = 8
    response[24:24 + 4] = b"data"
    assert parse_file_data_response(response, 4) == b"data"
    with pytest.raises(ProtocolError):
        parse_file_data_response(b"short", 1)
    bad_head = bytearray(response)
    bad_head[2] = ord("V")
    with pytest.raises(ProtocolError):
        parse_file_data_response(bad_head, 4)
    bad_status = bytearray(response)
    bad_status[17] = 10
    with pytest.raises(ProtocolError):
        parse_file_data_response(bad_status, 4)


def test_command_packet_limit() -> None:
    packet = build_command_packet(128, "reboot")
    assert packet[2] == ord("C")
    assert b"to sys:(reboot)" in packet
    with pytest.raises(ValueError):
        build_command_packet(128, "x" * 32)


def test_ini_document_roundtrip_and_edits() -> None:
    text = "; comment\n[Video]\nLDC = 3\n# keep\nH265_Enable = 0\n\n[Audio]\nAudio_Mode = MIC\n"
    doc = IniDocument.parse(text)
    assert doc.render() == text
    assert doc.has_section("Video")
    assert not doc.has_section("Missing")
    assert doc.get("Video", "LDC") == "3"
    assert doc.get("Video", "Missing", "x") == "x"
    assert doc.get("Other", "LDC", "x") == "x"
    assert doc.get("Video", "H265_Enable") == "0"
    doc.set("Video", "LDC", 4)
    assert doc.get("Video", "LDC") == "4"
    doc.set("Video", "NewKey", True)
    assert doc.get("Video", "NewKey") == "1"
    doc.set("Video", "AfterBlank", "yes")
    doc.set("NewSection", "k", "v")
    assert doc.get("NewSection", "k") == "v"
    assert doc.sections()["Audio"]["Audio_Mode"] == "MIC"
    assert doc.remove("Video", "H265_Enable")
    assert not doc.remove("Video", "H265_Enable")
    assert not doc.remove("Missing", "x")
    assert doc.remove("Video", "Missing") is False
    doc.set("Video", "A", "2")
    assert "A = 2" in doc.render()
    with pytest.raises(ConfigError):
        doc.set("Video", "Bad", "line1\nline2")
    empty = IniDocument()
    assert empty.render() == ""
    empty.set("S", "k", "v")
    assert empty.get("S", "k") == "v"
    doc_no_trailing_blank = IniDocument.parse("[A]\nk = 1\n\n[B]\nx = 2\n")
    doc_no_trailing_blank.set("A", "new", "3")
    assert doc_no_trailing_blank.get("A", "new") == "3"
    parsed = parse_ini_dict(text)
    assert parsed["Audio"]["Audio_Mode"] == "MIC"
    weird = IniDocument.parse("orphan=1\n[S]\ncomment\nnot an assignment\nkey=value\n")
    assert weird.sections() == {"S": {"key": "value"}}
    assert weird.get("S", "comment") is None
    weird.set("S", "comment", "now")
    assert weird.get("S", "comment") == "now"
    assert weird.get("S", "not an assignment") is None


def test_key_value_document() -> None:
    text = "# comment\nshutter=1\n\r\nbright=7\nbad line\n"
    doc = KeyValueDocument.parse(text)
    assert doc.render() == text.replace("\r\n", "\n")
    assert doc.get("shutter") == "1"
    assert doc.get("missing", "default") == "default"
    assert doc.items() == {"shutter": "1", "bright": "7"}
    doc.set("shutter", 2)
    assert doc.get("shutter") == "2"
    doc.set("new", True)
    assert doc.get("new") == "1"
    assert doc.remove("bright")
    assert not doc.remove("bright")
    with pytest.raises(ConfigError):
        doc.set("bad", "a\rb")
    empty = KeyValueDocument()
    assert empty.render() == ""


def test_safety_policy_permissions_and_confirmation() -> None:
    read_only = SafetyPolicy.read_only()
    assert not read_only.allow_config_writes
    writer = SafetyPolicy.config_writer()
    assert writer.allow_config_writes
    developer = SafetyPolicy.local_developer(confirm=lambda _: True)
    assert developer.allow_experimental
    assert developer.allow_shell
    assert not developer.allow_dangerous
    custom = SafetyPolicy.local_developer(
        allow_experimental=False,
        allow_dangerous=True,
        allow_network=True,
        allow_reboot=False,
        allow_shell=False,
        confirm=lambda _: False,
    )
    assert custom.allow_dangerous
    with pytest.raises(Exception):
        read_only.guard(Permission.CONFIG_WRITE, "write")
    writer.guard(Permission.CONFIG_WRITE, "write")
    writer.require_config_write()
    policy_no_confirm = SafetyPolicy(allow_experimental=True, allow_dangerous=True, allow_network=True, allow_flash=True)
    for permission in (
        Permission.EXPERIMENTAL,
        Permission.DANGEROUS,
        Permission.NETWORK,
        Permission.FLASH,
    ):
        with pytest.raises(Exception):
            policy_no_confirm.guard(permission, "desc")
    policy_yes = SafetyPolicy(
        allow_config_writes=True,
        allow_shell=True,
        allow_reboot=True,
        allow_experimental=True,
        allow_dangerous=True,
        allow_network=True,
        allow_flash=True,
        confirm=lambda _: True,
    )
    for permission in Permission:
        policy_yes.guard(permission, "desc")
    policy_deny = SafetyPolicy(
        allow_experimental=True,
        confirm=lambda _: False,
    )
    with pytest.raises(Exception):
        policy_deny.guard(Permission.EXPERIMENTAL, "desc")
    policy_force = SafetyPolicy(allow_config_writes=True, confirm=lambda _: True)
    policy_force.guard(Permission.CONFIG_WRITE, "desc", force_confirm=True)
    policy_force_missing = SafetyPolicy(allow_config_writes=True)
    with pytest.raises(Exception):
        policy_force_missing.guard(Permission.CONFIG_WRITE, "desc", force_confirm=True)
    policy_no_confirm_off = SafetyPolicy(
        allow_experimental=True,
        require_confirmation=False,
    )
    policy_no_confirm_off.guard(Permission.EXPERIMENTAL, "desc")
    for risk in RiskLevel:
        if risk is RiskLevel.FORBIDDEN:
            with pytest.raises(Exception):
                policy_yes.guard_risk(risk, "desc")
        else:
            policy_yes.guard_risk(risk, "desc")
        if risk in (RiskLevel.SAFE, RiskLevel.CAUTION):
            policy_no_confirm_off.guard_risk(RiskLevel.SAFE, "desc")
    with pytest.raises(Exception):
        policy_yes.guard_forbidden("unknown_operation")
    with pytest.raises(Exception):
        policy_yes.guard_forbidden("dfu_mode")
    policy_yes.validate_combination({"h265": True, "uvc15": False})
    with pytest.raises(Exception):
        policy_yes.validate_combination({"uvc15": True, "stream2": True})
    with pytest.raises(Exception):
        policy_yes.validate_combination(["h265", "stream2"])
    with pytest.raises(Exception):
        policy_yes.validate_combination(["h265", "uvc15", "stream2", "bulk"])
    with pytest.raises(Exception):
        policy_yes.validate_combination(["stream2", "bulk"])
    policy_yes.validate_combination(["safe"])


def test_feature_registry_and_validation() -> None:
    assert "h265" in FEATURES
    assert "audio_sample_rate" in FEATURES
    assert "dfu_enable" in FEATURES
    assert parse_bool_value(True) is True
    assert parse_bool_value(False) is False
    assert parse_bool_value(1) is True
    assert parse_bool_value(0) is False
    for text in ("1", "on", "true", "yes"):
        assert parse_bool_value(text) is True
    for text in ("0", "off", "false", "no"):
        assert parse_bool_value(text) is False
    with pytest.raises(Exception):
        parse_bool_value(2)
    with pytest.raises(Exception):
        parse_bool_value("maybe")
    with pytest.raises(Exception):
        feature_expected_values("missing", True)
    normalized, expected = feature_expected_values("h265", "on")
    assert normalized == "1"
    assert len(expected) == 5
    normalized, expected = feature_expected_values("h265", "off")
    assert normalized == "0"
    assert len(expected) == 5
    normalized, expected = feature_expected_values("stream2", True)
    assert normalized == "1"
    assert any(value == "4" for value in expected.values())
    normalized, expected = feature_expected_values("stream2", False)
    assert normalized == "0"
    assert any(value == "2" for value in expected.values())
    normalized, expected = feature_expected_values("audio_sample_rate", 48000)
    assert normalized == "48000"
    assert len(expected) == 1
    with pytest.raises(Exception):
        feature_expected_values("audio_sample_rate", "")
    with pytest.raises(Exception):
        feature_expected_values("audio_sample_rate", "bad\nvalue")
    with pytest.raises(Exception):
        feature_expected_values("audio_sample_rate", "not-an-int")
    with pytest.raises(Exception):
        feature_expected_values("antiflicker", 3)
    with pytest.raises(Exception):
        feature_expected_values("audio_mode", "")
    normalized, _ = feature_expected_values("audio_mode", "MIC")
    assert normalized == "MIC"
    for name, definition in FEATURES.items():
        if definition.kind is FeatureKind.BOOLEAN:
            feature_expected_values(name, True)
        elif definition.allowed is not None:
            feature_expected_values(name, definition.allowed[0])
        else:
            feature_expected_values(name, "1")
