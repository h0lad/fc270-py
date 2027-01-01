from __future__ import annotations

from types import SimpleNamespace

import pytest

from ft270.config import ConfigDocuments, ConfigManager
from ft270.errors import DangerousFeatureBlockedError, InvalidConfigError, UnsafeConfigurationError
from ft270.features import (
    DANGEROUS_FEATURES,
    FEATURES,
    HIDDEN_FEATURES,
    HIDDEN_XU_CONTROL_NAMES,
    SYSCONFIG_ALLOWED_VALUES,
    ConfigFile,
    FeatureKind,
    RiskLevel,
    feature_expected_values,
)
from ft270.ini import IniDocument, KeyValueDocument
from ft270.safety import FORBIDDEN_OPERATIONS, SafetyPolicy


def _bool_targets(name: str) -> set[tuple[ConfigFile, str | None, str]]:
    return {
        (item.ref.file, item.ref.section, item.ref.key)
        for item in FEATURES[name].bool_refs
    }


def _scalar_targets(name: str) -> set[tuple[ConfigFile, str | None, str]]:
    return {
        (item.file, item.section, item.key)
        for item in FEATURES[name].refs
    }


def test_sysconfig_key_aliases_match_extracted_firmware() -> None:
    expected = {
        "flip_h": "fliph",
        "flip_v": "flipv",
        "dvi_mode": "dvimode",
        "video_format": "videoformat",
        "zoom_limit": "zoomlimit",
        "all_fliph": "allfliph",
        "osd_timeout": "osdtimeout",
        "os_protocol": "OSprotocol",
        "image_info": "imageinfo",
        "bulk_sysconfig": "bulkenable",
    }
    for name, key in expected.items():
        assert _scalar_targets(name) == {(ConfigFile.SYSCONFIG, None, key)}
    assert _scalar_targets("antiflicker") == {
        (ConfigFile.DATA, "Video", "Antiflicker_def"),
        (ConfigFile.SYSCONFIG, None, "antiflicker"),
    }
    assert _scalar_targets("ldc") == {
        (ConfigFile.DATA, "Video", "LDC"),
        (ConfigFile.SYSCONFIG, None, "ldc"),
    }
    assert _scalar_targets("rgain_tuning") == {
        (ConfigFile.SYSCONFIG, None, "rgaintuning")
    }
    assert _scalar_targets("bgain_tuning") == {
        (ConfigFile.SYSCONFIG, None, "bgaintuning")
    }


def test_ucam_and_data_keys_cover_descriptor_and_gadget_fields() -> None:
    assert {
        (ConfigFile.UCAM, "UCAM", "usb_vid"),
        (ConfigFile.UCAM, "UCAM", "usb_pid"),
        (ConfigFile.UCAM, "UCAM", "usb_dfu_pid"),
        (ConfigFile.UCAM, "UCAM", "usb_bcd"),
        (ConfigFile.UCAM, "UCAM", "usb_serial_number"),
        (ConfigFile.UCAM, "UCAM", "usb_vendor_strings"),
        (ConfigFile.UCAM, "UCAM", "usb_product_strings"),
        (ConfigFile.UCAM, "UCAM", "chip_id"),
    } <= _scalar_targets("chip_id") | {
        target for name in FEATURES if name.startswith("usb_") for target in _scalar_targets(name)
    }
    assert _bool_targets("h264") == {
        (ConfigFile.DATA, "Video", "H264_Enable"),
        *(
            (ConfigFile.UCAM, section, "uvc110_h264_enable")
            for section in ("UVC_C1_S1", "UVC_C1_S2", "UVC_C2_S1", "UVC_C2_S2")
        ),
    }
    assert (ConfigFile.UCAM, "UVC", "usb3_isoc_win7_mode") in _bool_targets("win7_usb3")
    assert _scalar_targets("usb_uvc_mode") == {
        (ConfigFile.DATA, "USB", "USB_UVC_MODE")
    }
    assert _scalar_targets("image_style_default") == {
        (ConfigFile.DATA, "Video", "Image_Style_Default")
    }
    assert _scalar_targets("lens_type") == {
        (ConfigFile.DATA, "Camera", "Lens_Type")
    }
    assert _scalar_targets("goto_preset0") == {
        (ConfigFile.DATA, "Video", "Goto_Preset0")
    }
    assert _scalar_targets("s1_to_s2_entity_id_c2") == {
        (ConfigFile.UCAM, "UVC", "s1_to_s2_entity_id_c2"),
        (ConfigFile.DATA, "Video", "S1_To_S2_Entity_ID_C2"),
    }


def test_hidden_gadget_features_and_risks() -> None:
    assert FEATURES["zte_upgrade_hid"].risk is RiskLevel.FORBIDDEN
    assert FEATURES["dfu_last"].risk is RiskLevel.FORBIDDEN
    assert FEATURES["chip_id"].risk is RiskLevel.FORBIDDEN
    assert FEATURES["sfb_hid_mode"].risk is RiskLevel.EXPERIMENTAL
    assert FEATURES["hid_interrupt_ep"].risk is RiskLevel.EXPERIMENTAL
    assert _bool_targets("zte_upgrade_hid") == {
        (ConfigFile.DATA, "Video", "ZTE_UPGRADE_HID_Enable")
    }
    assert _bool_targets("sfb_hid_mode") == {
        (ConfigFile.DATA, "Video", "SFB_HID_Mode")
    }
    assert _bool_targets("dfu_last") == {
        (ConfigFile.DATA, "Video", "DFU_Last")
    }
    assert _bool_targets("mfr_strings") == {
        (ConfigFile.DATA, "USB", "MFR_Strings_Enable")
    }
    assert _bool_targets("hid_interrupt_ep") == {
        (ConfigFile.UCAM, "UCAM", "hid_interrupt_ep_enable")
    }
    for key in (
        "sfb_hid",
        "zte_upgrade_hid",
        "mfr_strings",
        "dfu_last",
        "net_upgrade_flag",
        "hid_update_commands",
        "always_on_ssh_telnet",
        "secure_boot",
        "factory_partition",
        "auto_update_txt",
        "speaker_volume",
        "uvc_control_toggles",
        "uvc_simulcast",
        "osd_menu_control",
    ):
        assert key in HIDDEN_FEATURES
    assert "unit 19" in HIDDEN_FEATURES["osd_menu_control"]
    for key in ("write_uboot_env", "net_upgrade_flag", "hid_update", "sfb_hid_mode"):
        assert key in DANGEROUS_FEATURES


def test_uvc_control_and_section_feature_generation() -> None:
    assert FEATURES["uvc_ct_scanning_mode_en"].kind is FeatureKind.BOOLEAN
    assert FEATURES["uvc_ct_ae_mode_en"].kind is FeatureKind.BOOLEAN
    assert len([name for name in FEATURES if name.startswith("uvc_ct_")]) == 16
    assert len([name for name in FEATURES if name.startswith("uvc_pu_")]) == 16
    assert FEATURES["uvc_pu_brightness_en"].kind is FeatureKind.BOOLEAN
    for section in ("c1_s1", "c1_s2", "c2_s1", "c2_s2"):
        prefix = f"uvc_{section}"
        for suffix in (
            "protocol",
            "yuy2",
            "nv12",
            "mjpeg",
            "s2_h264",
            "s2_h265",
            "simulcast",
            "max_format_bufsize",
            "max_queue_num",
            "venc_chn",
            "simulcast_stream_0_venc_chn",
            "simulcast_stream_1_venc_chn",
            "simulcast_stream_2_venc_chn",
            "resolution_width_min",
            "resolution_height_min",
            "resolution_width_max",
            "resolution_height_max",
            "fps_min",
            "fps_max",
            "yuv_resolution_width_min",
            "yuv_resolution_height_min",
            "yuv_resolution_width_max",
            "yuv_resolution_height_max",
            "yuv_fps_min",
            "yuv_fps_max",
        ):
            assert f"{prefix}_{suffix}" in FEATURES
    assert FEATURES["uvc_c1_s1_protocol"].kind is FeatureKind.INTEGER
    assert FEATURES["uvc_c2_s2_simulcast"].kind is FeatureKind.BOOLEAN
    assert FEATURES["uvc_c1_s1_resolution_width_max"].kind is FeatureKind.INTEGER
    normalized, expected = feature_expected_values("uvc_c1_s1_protocol", "0x0150")
    assert normalized == "0x0150"
    assert expected[next(iter(expected))] == "0x0150"
    normalized, _ = feature_expected_values("usb_uvc_mode", 2)
    assert normalized == "2"
    normalized, _ = feature_expected_values("image_style_default", 4)
    assert normalized == "4"
    normalized, _ = feature_expected_values("lens_type", 3)
    assert normalized == "3"
    with pytest.raises(InvalidConfigError):
        feature_expected_values("uvc_c1_s1_protocol", "0x0200")
    with pytest.raises(InvalidConfigError):
        feature_expected_values("usb_uvc_mode", 3)
    with pytest.raises(InvalidConfigError):
        feature_expected_values("image_style_default", 5)
    with pytest.raises(InvalidConfigError):
        feature_expected_values("lens_type", 4)


def test_sysconfig_allowed_values_and_ldc_validation() -> None:
    assert SYSCONFIG_ALLOWED_VALUES["exposuremode"] == ("0", "1", "2", "3")
    assert SYSCONFIG_ALLOWED_VALUES["expcomp"] == tuple(str(i) for i in range(-7, 8))
    assert SYSCONFIG_ALLOWED_VALUES["irfilter"] == ("1", "2", "3")
    assert SYSCONFIG_ALLOWED_VALUES["ldc"] == tuple(str(i) for i in range(0, 11))
    assert FEATURES["ldc"].allowed == SYSCONFIG_ALLOWED_VALUES["ldc"]
    assert FEATURES["ldc"].refs == (
        next(ref for ref in FEATURES["ldc"].refs if ref.file is ConfigFile.DATA),
        next(ref for ref in FEATURES["ldc"].refs if ref.file is ConfigFile.SYSCONFIG),
    )

    for value in SYSCONFIG_ALLOWED_VALUES["ldc"]:
        normalized, expected = feature_expected_values("ldc", value)
        assert normalized == value
        assert set(expected.values()) == {value}
    with pytest.raises(InvalidConfigError, match="not allowed"):
        feature_expected_values("ldc", "11")

    for feature, valid, invalid in (
        ("exposure_mode", "3", "4"),
        ("exposure_compensation", "-7", "8"),
        ("ir_filter", "2", "4"),
        ("saturation", "200", "65"),
    ):
        key = {
            "exposure_mode": "exposuremode",
            "exposure_compensation": "expcomp",
            "ir_filter": "irfilter",
        }.get(feature, feature)
        assert FEATURES[feature].allowed == SYSCONFIG_ALLOWED_VALUES[key]
        assert feature_expected_values(feature, valid)[0] == valid
        with pytest.raises(InvalidConfigError, match="not allowed"):
            feature_expected_values(feature, invalid)


def test_new_hidden_features_and_xu_control_names() -> None:
    for key in (
        "runtime_state_files",
        "xu_debug_commands",
        "sfb_hid_keyboard",
        "module_parameters",
        "camera_log_files",
        "mass_storage_params",
        "always_on_ssh_telnet",
        "secure_boot",
        "factory_partition",
    ):
        assert key in HIDDEN_FEATURES
    for name in (
        "ldc",
        "face_count",
        "face_counting",
        "camera_mode",
        "restore_defaults",
        "ai_view_enable",
        "speaker_enable",
        "camera_used",
        "menu_ctrl_up",
        "menu_ctrl_ok",
        "menu_ctrl_back",
    ):
        assert name in HIDDEN_XU_CONTROL_NAMES


def test_new_safety_rules() -> None:
    policy = SafetyPolicy(allow_dangerous=True, allow_experimental=True)
    with pytest.raises(UnsafeConfigurationError):
        policy.validate_combination(["sfb_hid_mode", "hid_custom_enable"])
    for operation in (
        "hid_update",
        "net_upgrade_flag",
        "write_uboot_env",
        "ubi_update",
        "nand_write",
        "mtd_erase",
    ):
        assert operation in FORBIDDEN_OPERATIONS
        with pytest.raises(DangerousFeatureBlockedError) as excinfo:
            policy.guard_forbidden(operation)
        assert operation in str(excinfo.value)


def test_new_features_status_reads_config_keys() -> None:
    manager = ConfigManager(
        SimpleNamespace(),
        SimpleNamespace(),
        SafetyPolicy(),
    )
    docs = ConfigDocuments(
        ucam=IniDocument.parse(
            "[UCAM]\nusb_vid = 0x2E7E\nhid_interrupt_ep_enable = 0\n"
            "[UVC]\nusb3_isoc_win7_mode = 0\nuvc_ct_ae_mode_en = 1\n"
            "[UVC_C1_S1]\nuvc_protocol = 0x0110\nuvc110_h264_enable = 1\n"
            "uvc_yuy2_enable = 1\nuvc_venc_chn = 0\n"
        ),
        data=IniDocument.parse(
            "[USB]\nUSB_UVC_MODE = 0\n"
            "[Video]\nH264_Enable = 1\nLDC = 3\nAntiflicker_def = 1\n"
            "WIN7_USB3_Enable = 0\nSFB_HID_Mode = 0\n"
            "[Camera]\nLens_Type = 2\n"
        ),
        sysconfig=KeyValueDocument.parse(
            "ldc=3\nantiflicker=1\nrgaintuning=0\nfliph=1\n"
        ),
    )
    status = manager.status(docs)
    assert status.values["usb_vid"] == "0x2E7E"
    assert status.values["usb_uvc_mode"] == "0"
    assert status.values["lens_type"] == "2"
    assert status.values["uvc_c1_s1_protocol"] == "0x0110"
    assert status.values["uvc_ct_ae_mode_en"] == "1"
    assert status.enabled("hid_interrupt_ep") is False
    assert status.enabled("sfb_hid_mode") is False
    assert status.enabled("uvc_c1_s1_yuy2") is True
    assert status.values["ldc"] == "3"
    assert status.values["flip_h"] == "1"
    assert status.values["rgain_tuning"] == "0"
