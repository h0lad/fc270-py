from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from .constants import UVC_SECTIONS
from .errors import InvalidConfigError
from .safety import RiskLevel


class ConfigFile(StrEnum):

    UCAM = "ucam"
    DATA = "data"
    SYSCONFIG = "sysconfig"


class FeatureKind(StrEnum):

    BOOLEAN = "boolean"
    INTEGER = "integer"
    STRING = "string"


@dataclass(frozen=True, slots=True)
class ConfigRef:

    file: ConfigFile
    section: str | None
    key: str


@dataclass(frozen=True, slots=True)
class BoolRef:

    ref: ConfigRef
    on: str = "1"
    off: str = "0"


@dataclass(frozen=True, slots=True)
class FeatureDefinition:

    name: str
    title: str
    description: str
    risk: RiskLevel
    kind: FeatureKind = FeatureKind.BOOLEAN
    bool_refs: tuple[BoolRef, ...] = ()
    refs: tuple[ConfigRef, ...] = ()
    allowed: tuple[str, ...] | None = None
    note: str = ""


def _bool_ref(file: ConfigFile, section: str | None, key: str, on: str = "1", off: str = "0") -> BoolRef:
    return BoolRef(ConfigRef(file, section, key), on=on, off=off)


def _ref(file: ConfigFile, section: str | None, key: str) -> ConfigRef:
    return ConfigRef(file, section, key)


def _bool_feature(
    name: str,
    title: str,
    description: str,
    risk: RiskLevel,
    refs: tuple[BoolRef, ...],
    *,
    note: str = "",
) -> FeatureDefinition:
    return FeatureDefinition(
        name=name,
        title=title,
        description=description,
        risk=risk,
        kind=FeatureKind.BOOLEAN,
        bool_refs=refs,
        note=note,
    )


def _scalar_feature(
    name: str,
    title: str,
    description: str,
    risk: RiskLevel,
    kind: FeatureKind,
    refs: tuple[ConfigRef, ...],
    *,
    allowed: tuple[str, ...] | None = None,
    note: str = "",
) -> FeatureDefinition:
    return FeatureDefinition(
        name=name,
        title=title,
        description=description,
        risk=risk,
        kind=kind,
        refs=refs,
        allowed=allowed,
        note=note,
    )


SYSCONFIG_ALLOWED_VALUES: Final[dict[str, tuple[str, ...]]] = {
    "exposuremode": tuple(str(i) for i in range(0, 4)),
    "shutter": tuple(str(i) for i in range(0, 17)),
    "bright": tuple(str(i) for i in range(0, 24)),
    "expcomp": tuple(str(i) for i in range(-7, 8)),
    "expcompmode": ("0", "1"),
    "gainlimit": tuple(str(i) for i in range(0, 16)),
    "manual_gain": tuple(str(i) for i in range(0, 65)),
    "backlight": ("0", "1"),
    "drcstrength": tuple(str(i) for i in range(0, 9)),
    "antiflicker": ("0", "1", "2"),
    "wdrstrength": tuple(str(i) for i in range(0, 7)),
    "wbmode": tuple(str(i) for i in range(0, 6)),
    "colortemp": tuple(str(i) for i in range(0, 56)),
    "rgain": tuple(str(i) for i in range(0, 256)),
    "bgain": tuple(str(i) for i in range(0, 256)),
    "rgaintuning": tuple(str(i) for i in range(-10, 11)),
    "bgaintuning": tuple(str(i) for i in range(-10, 11)),
    "saturation": tuple(str(i) for i in range(60, 201, 10)),
    "hue": tuple(str(i) for i in range(0, 15)),
    "irfilter": ("1", "2", "3"),
    "awbsensitivity": ("0", "1", "2"),
    "style": tuple(str(i) for i in range(0, 7)),
    "luminance": tuple(str(i) for i in range(0, 15)),
    "contrast": tuple(str(i) for i in range(0, 15)),
    "sharpness": tuple(str(i) for i in range(0, 15)),
    "effect": ("0", "1", "2"),
    "fliph": ("0", "1"),
    "flipv": ("0", "1"),
    "ldc": tuple(str(i) for i in range(0, 11)),
    "gamma": tuple(str(i) for i in range(0, 6)),
    "autofocus": ("0", "1", "2"),
    "focusarea": ("0", "1", "2", "3"),
    "nr2dlevel": tuple(str(i) for i in range(0, 7)),
    "nr3dlevel": tuple(str(i) for i in range(0, 10)),
    "dynamicfilter": tuple(str(i) for i in range(0, 6)),
    "language": ("0", "1", "2", "3"),
    "afsensitivity": ("0", "1", "2"),
    "HDMIenable": ("0", "1"),
    "dvimode": ("0", "1"),
    "videoformat": ("0", "1", "2", "3"),
    "eptz": ("0", "1"),
    "zoomlimit": ("0", "1", "2", "3", "4"),
    "bulkenable": ("0", "1"),
    "imageinfo": ("0", "1"),
    "osdtimeout": ("0", "1"),
    "OSprotocol": ("0", "1"),
    "fov": ("0", "1", "2"),
    "targettracking": ("0", "1", "2"),
    "allfliph": ("0", "1"),
}


def _build_features() -> dict[str, FeatureDefinition]:
    features: list[FeatureDefinition] = []
    features.extend(
        [
            _bool_feature(
                "h265",
                "H.265 / HEVC stream",
                "Advertise frame based H.265 in every UVC streaming section.",
                RiskLevel.EXPERIMENTAL,
                (
                    _bool_ref(ConfigFile.DATA, "Video", "H265_Enable"),
                    *(
                        _bool_ref(ConfigFile.UCAM, section, "uvc110_h265_enable")
                        for section in UVC_SECTIONS
                    ),
                ),
                note="Experimental transport and codec path. Test individually.",
            ),
            _bool_feature(
                "uvc15",
                "UVC 1.5 configuration",
                "Enable the hidden config 2 descriptor with bcdUVC 1.50.",
                RiskLevel.EXPERIMENTAL,
                (
                    _bool_ref(ConfigFile.DATA, "Video", "UVC_V150_Enable"),
                    _bool_ref(ConfigFile.UCAM, "UCAM", "uvc_c2_v150_enable"),
                ),
                note="libcomposite currently advertises only bNumConfigurations 1.",
            ),
            _bool_feature(
                "stream2",
                "UVC Stream 2",
                "Enable the second streaming interface and its routing keys.",
                RiskLevel.EXPERIMENTAL,
                (
                    _bool_ref(ConfigFile.DATA, "Video", "UVC_Stream2_Enable"),
                    _bool_ref(ConfigFile.UCAM, "UCAM", "uvc_s2_enable"),
                    _bool_ref(ConfigFile.UCAM, "UVC", "uvc_video_stream_max", on="4", off="2"),
                    _bool_ref(ConfigFile.UCAM, "UVC", "s1_to_s2_entity_id_c1", on="0x0d", off="0x0c"),
                    _bool_ref(ConfigFile.DATA, "Video", "S1_To_S2_Entity_ID_C1", on="0x0d", off="0x0c"),
                ),
                note="Known to break USB enumeration together with UVC 1.5.",
            ),
            _bool_feature(
                "bulk",
                "UVC bulk endpoint",
                "Select bulk streaming endpoints instead of isochronous endpoints.",
                RiskLevel.EXPERIMENTAL,
                (
                    _bool_ref(ConfigFile.DATA, "Video", "UVC_BULK_EP_Enable"),
                    *(
                        _bool_ref(ConfigFile.UCAM, section, "uvc_ep_mode")
                        for section in UVC_SECTIONS
                    ),
                ),
                note="Bulk mode can reduce host compatibility.",
            ),
            _bool_feature(
                "h264",
                "H.264 stream",
                "Enable or disable the standard H.264 UVC format.",
                RiskLevel.CAUTION,
                (
                    _bool_ref(ConfigFile.DATA, "Video", "H264_Enable"),
                    *(
                        _bool_ref(ConfigFile.UCAM, section, "uvc110_h264_enable")
                        for section in UVC_SECTIONS
                    ),
                ),
            ),
            _bool_feature(
                "tracking",
                "AI person tracking",
                "Enable the person tracking application and config flag.",
                RiskLevel.CAUTION,
                (
                    _bool_ref(ConfigFile.DATA, "Video", "Tracking_Enable"),
                    _bool_ref(ConfigFile.SYSCONFIG, None, "tracking"),
                ),
                note="Consumes Cortex-A7 and IPU resources.",
            ),
            _bool_feature(
                "hdmi",
                "HDMI output",
                "Enable the hidden HDMI configuration flag.",
                RiskLevel.CAUTION,
                (_bool_ref(ConfigFile.DATA, "Video", "HDMI_Enable"),),
            ),
            _bool_feature(
                "audio_enable",
                "Audio enable",
                "Enable the camera audio subsystem.",
                RiskLevel.CAUTION,
                (_bool_ref(ConfigFile.DATA, "Audio", "Audio_Enable"),),
            ),
            _bool_feature(
                "audio_algorithm",
                "WebRTC audio algorithm",
                "Enable the embedded WebRTC noise suppression and AGC stage.",
                RiskLevel.CAUTION,
                (_bool_ref(ConfigFile.DATA, "Audio", "Audio_Algorithm_Enable"),),
            ),
            _bool_feature(
                "mic_mute",
                "Microphone mute",
                "Mute the microphone at the application layer.",
                RiskLevel.CAUTION,
                (_bool_ref(ConfigFile.DATA, "Audio", "Mic_Mute"),),
            ),
            _bool_feature(
                "uac_enable",
                "UAC audio interface",
                "Enable the USB audio class interface.",
                RiskLevel.CAUTION,
                (_bool_ref(ConfigFile.UCAM, "UCAM", "uac_enable"),),
            ),
            _bool_feature(
                "uac_mic",
                "UAC microphone",
                "Enable the microphone channel in UAC.",
                RiskLevel.CAUTION,
                (_bool_ref(ConfigFile.UCAM, "UAC", "uac_mic_enable"),),
            ),
            _bool_feature(
                "uac_speaker",
                "UAC speaker",
                "Enable the hidden UAC speaker path when supported by hardware.",
                RiskLevel.EXPERIMENTAL,
                (_bool_ref(ConfigFile.UCAM, "UAC", "uac_speak_enable"),),
            ),
            _bool_feature(
                "uvc_enable",
                "UVC video interface",
                "Enable the USB video class interface.",
                RiskLevel.CAUTION,
                (_bool_ref(ConfigFile.UCAM, "UCAM", "uvc_enable"),),
            ),
            _bool_feature(
                "hid_vhd_enable",
                "ValueHD HID control channel",
                "Enable the HID control channel used by this library.",
                RiskLevel.DANGEROUS,
                (_bool_ref(ConfigFile.UCAM, "UCAM", "hid_vhd_enable"),),
                note="Disabling it can remove all remote control access.",
            ),
            _bool_feature(
                "hid_custom_enable",
                "Custom HID interface",
                "Enable the hidden custom HID interface.",
                RiskLevel.DANGEROUS,
                (_bool_ref(ConfigFile.UCAM, "UCAM", "hid_custom_enable"),),
            ),
            _bool_feature(
                "usb_serial_enable",
                "USB serial gadget",
                "Enable the hidden USB serial gadget.",
                RiskLevel.DANGEROUS,
                (_bool_ref(ConfigFile.UCAM, "UCAM", "usb_serial_enable"),),
            ),
            _bool_feature(
                "usb_storage_enable",
                "USB storage gadget",
                "Enable the hidden USB mass storage gadget.",
                RiskLevel.DANGEROUS,
                (_bool_ref(ConfigFile.UCAM, "UCAM", "usb_storage_enable"),),
            ),
            _bool_feature(
                "usb_rndis_enable",
                "USB RNDIS network gadget",
                "Enable RNDIS networking and the unauthenticated telnet shell.",
                RiskLevel.DANGEROUS,
                (_bool_ref(ConfigFile.UCAM, "UCAM", "usb_rndis_enable"),),
                note="Never enable on an untrusted or shared network.",
            ),
            _bool_feature(
                "dfu_enable",
                "DFU mode hook",
                "Runtime DFU configuration flag. Toggling is permanently blocked.",
                RiskLevel.FORBIDDEN,
                (_bool_ref(ConfigFile.UCAM, "UCAM", "dfu_enable"),),
            ),
            _bool_feature(
                "dfu_video_enable",
                "DFU video config flag",
                "Video section DFU flag. Toggling is permanently blocked.",
                RiskLevel.FORBIDDEN,
                (_bool_ref(ConfigFile.DATA, "Video", "DFU_Enable"),),
            ),
            _bool_feature(
                "zte_hid",
                "ZTE HID upgrade daemon",
                "Enable the ZTE HID NAND and UBI upgrade interface.",
                RiskLevel.FORBIDDEN,
                (_bool_ref(ConfigFile.DATA, "Video", "ZTE_HID_Enable"),),
            ),
            _bool_feature(
                "win7_usb3",
                "Windows 7 USB3 compatibility",
                "Legacy no-op compatibility flag and UVC isochronous alias.",
                RiskLevel.CAUTION,
                (
                    _bool_ref(ConfigFile.DATA, "Video", "WIN7_USB3_Enable"),
                    _bool_ref(ConfigFile.UCAM, "UCAM", "win7_usb3_enable"),
                    _bool_ref(ConfigFile.UCAM, "UVC", "usb3_isoc_win7_mode"),
                ),
            ),
            _bool_feature(
                "reset_usb_sn",
                "Reset USB serial number",
                "Allow the firmware to regenerate the USB serial number.",
                RiskLevel.CAUTION,
                (_bool_ref(ConfigFile.UCAM, "UCAM", "reset_usb_sn_enable"),),
            ),
            _bool_feature(
                "af_osd",
                "Autofocus OSD",
                "Show the hidden autofocus OSD indicator.",
                RiskLevel.CAUTION,
                (_bool_ref(ConfigFile.DATA, "Camera", "AF_Osd_Display"),),
            ),
        ]
    )
    features.extend(
        [
            _scalar_feature(
                "audio_sample_rate",
                "UAC capture sample rate",
                "Microphone sample rate written to uac_samplepsec.",
                RiskLevel.CAUTION,
                FeatureKind.INTEGER,
                (_ref(ConfigFile.UCAM, "UAC", "uac_samplepsec"),),
                note="16000 and 48000 are validated on FC270-4K hardware.",
            ),
            _scalar_feature(
                "audio_mode",
                "Audio mode",
                "Application audio mode such as MIC.",
                RiskLevel.CAUTION,
                FeatureKind.STRING,
                (_ref(ConfigFile.DATA, "Audio", "Audio_Mode"),),
            ),
            _scalar_feature(
                "image_style",
                "Image style",
                "Image style preset used by the ISP.",
                RiskLevel.CAUTION,
                FeatureKind.INTEGER,
                (_ref(ConfigFile.DATA, "Video", "Image_Style"),),
            ),
            _scalar_feature(
                "antiflicker",
                "Antiflicker mode",
                "Antiflicker preset. 0 is off, 1 is 50 Hz and 2 is 60 Hz.",
                RiskLevel.CAUTION,
                FeatureKind.INTEGER,
                (
                    _ref(ConfigFile.DATA, "Video", "Antiflicker_def"),
                    _ref(ConfigFile.SYSCONFIG, None, "antiflicker"),
                ),
                allowed=("0", "1", "2"),
            ),
            _scalar_feature(
                "usb_speed_max",
                "Maximum USB speed",
                "Maximum USB speed selector. 3 is USB 2.0, 5 is USB 3.0 and 6 is USB 3.1.",
                RiskLevel.DANGEROUS,
                FeatureKind.INTEGER,
                (_ref(ConfigFile.UCAM, "UCAM", "usb_speed_max"),),
                allowed=("3", "5", "6"),
            ),
        ]
    )

    sysconfig_features: list[tuple[str, str, str, FeatureKind]] = [
        ("exposure_mode", "Exposure mode", "sysconfig exposuremode value", FeatureKind.INTEGER),
        ("shutter", "Shutter", "sysconfig shutter value", FeatureKind.INTEGER),
        ("brightness", "Brightness", "sysconfig bright value", FeatureKind.INTEGER),
        ("exposure_compensation", "Exposure compensation", "sysconfig expcomp value", FeatureKind.INTEGER),
        ("exposure_comp_mode", "Exposure compensation mode", "sysconfig expcompmode value", FeatureKind.INTEGER),
        ("gain_limit", "Gain limit", "sysconfig gainlimit value", FeatureKind.INTEGER),
        ("manual_gain", "Manual gain", "sysconfig manual_gain value", FeatureKind.INTEGER),
        ("backlight", "Backlight compensation", "sysconfig backlight value", FeatureKind.INTEGER),
        ("drc_strength", "DRC strength", "sysconfig drcstrength value", FeatureKind.INTEGER),
        ("wdr_strength", "WDR strength", "sysconfig wdrstrength value", FeatureKind.INTEGER),
        ("wb_mode", "White balance mode", "sysconfig wbmode value", FeatureKind.INTEGER),
        ("color_temp", "Color temperature", "sysconfig colortemp value", FeatureKind.INTEGER),
        ("red_gain", "Red gain", "sysconfig rgain value", FeatureKind.INTEGER),
        ("blue_gain", "Blue gain", "sysconfig bgain value", FeatureKind.INTEGER),
        ("saturation", "Saturation", "sysconfig saturation value", FeatureKind.INTEGER),
        ("hue", "Hue", "sysconfig hue value", FeatureKind.INTEGER),
        ("ir_filter", "IR filter", "sysconfig irfilter value", FeatureKind.INTEGER),
        ("awb_sensitivity", "AWB sensitivity", "sysconfig awbsensitivity value", FeatureKind.INTEGER),
        ("sys_image_style", "ISP style", "sysconfig style value", FeatureKind.INTEGER),
        ("luminance", "Luminance", "sysconfig luminance value", FeatureKind.INTEGER),
        ("contrast", "Contrast", "sysconfig contrast value", FeatureKind.INTEGER),
        ("sharpness", "Sharpness", "sysconfig sharpness value", FeatureKind.INTEGER),
        ("effect", "Image effect", "sysconfig effect value", FeatureKind.INTEGER),
        ("flip_h", "Horizontal flip", "sysconfig fliph value", FeatureKind.INTEGER),
        ("flip_v", "Vertical flip", "sysconfig flipv value", FeatureKind.INTEGER),
        ("gamma", "Gamma", "sysconfig gamma value", FeatureKind.INTEGER),
        ("autofocus", "Autofocus mode", "sysconfig autofocus value", FeatureKind.INTEGER),
        ("focus_area", "Focus area", "sysconfig focusarea value", FeatureKind.INTEGER),
        ("nr2d", "2D noise reduction", "sysconfig nr2dlevel value", FeatureKind.INTEGER),
        ("nr3d", "3D noise reduction", "sysconfig nr3dlevel value", FeatureKind.INTEGER),
        ("dynamic_filter", "Dynamic filter", "sysconfig dynamicfilter value", FeatureKind.INTEGER),
        ("language", "OSD language", "sysconfig language value", FeatureKind.INTEGER),
        ("af_sensitivity", "Autofocus sensitivity", "sysconfig afsensitivity value", FeatureKind.INTEGER),
        ("sys_hdmi", "HDMI enable sysconfig", "sysconfig HDMIenable value", FeatureKind.INTEGER),
        ("dvi_mode", "DVI mode", "sysconfig dvimode value", FeatureKind.INTEGER),
        ("video_format", "HDMI video format", "sysconfig videoformat value", FeatureKind.INTEGER),
        ("eptz", "Electronic PTZ", "sysconfig eptz value", FeatureKind.INTEGER),
        ("zoom_limit", "Zoom limit", "sysconfig zoomlimit value", FeatureKind.INTEGER),
        ("target_tracking", "Target tracking", "sysconfig targettracking value", FeatureKind.INTEGER),
        ("fov", "Field of view preset", "sysconfig fov value", FeatureKind.INTEGER),
        ("all_fliph", "All axis horizontal flip", "sysconfig allfliph value", FeatureKind.INTEGER),
        ("osd_timeout", "OSD timeout", "sysconfig osdtimeout value", FeatureKind.INTEGER),
        ("os_protocol", "OSD protocol", "sysconfig OSprotocol value", FeatureKind.INTEGER),
        ("image_info", "Image info overlay", "sysconfig imageinfo value", FeatureKind.INTEGER),
        ("bulk_sysconfig", "Bulk enable sysconfig", "sysconfig bulkenable value", FeatureKind.INTEGER),
    ]
    for name, title, description, kind in sysconfig_features:
        key = {
            "exposure_mode": "exposuremode",
            "brightness": "bright",
            "exposure_compensation": "expcomp",
            "exposure_comp_mode": "expcompmode",
            "gain_limit": "gainlimit",
            "drc_strength": "drcstrength",
            "wdr_strength": "wdrstrength",
            "wb_mode": "wbmode",
            "color_temp": "colortemp",
            "red_gain": "rgain",
            "blue_gain": "bgain",
            "ir_filter": "irfilter",
            "awb_sensitivity": "awbsensitivity",
            "sys_image_style": "style",
            "focus_area": "focusarea",
            "dynamic_filter": "dynamicfilter",
            "af_sensitivity": "afsensitivity",
            "nr2d": "nr2dlevel",
            "nr3d": "nr3dlevel",
            "sys_hdmi": "HDMIenable",
            "target_tracking": "targettracking",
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
        }.get(name, name)
        features.append(
            _scalar_feature(
                name,
                title,
                description,
                RiskLevel.CAUTION,
                kind,
                (_ref(ConfigFile.SYSCONFIG, None, key),),
                allowed=SYSCONFIG_ALLOWED_VALUES.get(key),
            )
        )
    _add_discovered_features(features)
    return {feature.name: feature for feature in features}


def _add_discovered_features(features: list[FeatureDefinition]) -> None:
    features.extend(
        [
            _scalar_feature(
                "chip_id",
                "SoC chip id",
                "SigmaStar chip id reported in the UCAM section.",
                RiskLevel.FORBIDDEN,
                FeatureKind.STRING,
                (_ref(ConfigFile.UCAM, "UCAM", "chip_id"),),
            ),
            _scalar_feature(
                "usb_vid",
                "USB vendor id",
                "UCAM USB vendor id string.",
                RiskLevel.FORBIDDEN,
                FeatureKind.STRING,
                (_ref(ConfigFile.UCAM, "UCAM", "usb_vid"),),
            ),
            _scalar_feature(
                "usb_pid",
                "USB product id",
                "UCAM USB product id string.",
                RiskLevel.FORBIDDEN,
                FeatureKind.STRING,
                (_ref(ConfigFile.UCAM, "UCAM", "usb_pid"),),
            ),
            _scalar_feature(
                "usb_dfu_pid",
                "USB DFU product id",
                "UCAM USB DFU product id string.",
                RiskLevel.FORBIDDEN,
                FeatureKind.STRING,
                (_ref(ConfigFile.UCAM, "UCAM", "usb_dfu_pid"),),
            ),
            _scalar_feature(
                "usb_bcd",
                "USB device bcd",
                "UCAM USB device release number string.",
                RiskLevel.FORBIDDEN,
                FeatureKind.STRING,
                (_ref(ConfigFile.UCAM, "UCAM", "usb_bcd"),),
            ),
            _scalar_feature(
                "usb_serial_number",
                "USB serial number string",
                "UCAM serial number passed to the gadget as a string.",
                RiskLevel.CAUTION,
                FeatureKind.STRING,
                (_ref(ConfigFile.UCAM, "UCAM", "usb_serial_number"),),
            ),
            _scalar_feature(
                "usb_vendor_strings",
                "USB vendor strings",
                "UCAM vendor string passed to g_webcam.",
                RiskLevel.CAUTION,
                FeatureKind.STRING,
                (_ref(ConfigFile.UCAM, "UCAM", "usb_vendor_strings"),),
            ),
            _scalar_feature(
                "usb_product_strings",
                "USB product strings",
                "UCAM product string passed to g_webcam.",
                RiskLevel.CAUTION,
                FeatureKind.STRING,
                (_ref(ConfigFile.UCAM, "UCAM", "usb_product_strings"),),
            ),
            _scalar_feature(
                "build_date",
                "Firmware build date",
                "Configuration build date in the MISC section.",
                RiskLevel.CAUTION,
                FeatureKind.STRING,
                (_ref(ConfigFile.DATA, "MISC", "DATE"),),
            ),
            _scalar_feature(
                "device_model",
                "Device model",
                "ODM device model identifier in the MISC section.",
                RiskLevel.FORBIDDEN,
                FeatureKind.STRING,
                (_ref(ConfigFile.DATA, "MISC", "Device_Model"),),
            ),
            _scalar_feature(
                "customer_code",
                "Customer code",
                "ODM customer code in the MISC section.",
                RiskLevel.FORBIDDEN,
                FeatureKind.STRING,
                (_ref(ConfigFile.DATA, "MISC", "Customer_Code"),),
            ),
            _scalar_feature(
                "menu_language",
                "Menu language",
                "Camera menu language code.",
                RiskLevel.CAUTION,
                FeatureKind.STRING,
                (_ref(ConfigFile.DATA, "MISC", "Menu_Language"),),
            ),
            _bool_feature(
                "change_language",
                "Change language enable",
                "Allow changing the camera menu language.",
                RiskLevel.CAUTION,
                (_bool_ref(ConfigFile.DATA, "MISC", "Change_Language_Enable"),),
            ),
            _scalar_feature(
                "usb_vendor_id",
                "USB vendor id config",
                "Runtime USB vendor id in config.ini.",
                RiskLevel.FORBIDDEN,
                FeatureKind.STRING,
                (_ref(ConfigFile.DATA, "USB", "USB_Vendor_ID"),),
            ),
            _scalar_feature(
                "usb_product_id",
                "USB product id config",
                "Runtime USB product id in config.ini.",
                RiskLevel.FORBIDDEN,
                FeatureKind.STRING,
                (_ref(ConfigFile.DATA, "USB", "USB_Product_ID"),),
            ),
            _scalar_feature(
                "usb_device_bcd",
                "USB device bcd config",
                "Runtime USB device release number in config.ini.",
                RiskLevel.FORBIDDEN,
                FeatureKind.STRING,
                (_ref(ConfigFile.DATA, "USB", "USB_Device_BCD"),),
            ),
            _scalar_feature(
                "usb_product_label",
                "USB product label",
                "USB product string label in config.ini.",
                RiskLevel.CAUTION,
                FeatureKind.STRING,
                (_ref(ConfigFile.DATA, "USB", "USB_Product_Label"),),
            ),
            _scalar_feature(
                "usb_dfu_product_id",
                "USB DFU product id config",
                "Runtime USB DFU product id in config.ini.",
                RiskLevel.FORBIDDEN,
                FeatureKind.STRING,
                (_ref(ConfigFile.DATA, "USB", "USB_DFU_Product_ID"),),
            ),
            _scalar_feature(
                "usb_vendor_label",
                "USB vendor label",
                "USB vendor string label read by iniparser when present.",
                RiskLevel.CAUTION,
                FeatureKind.STRING,
                (_ref(ConfigFile.DATA, "USB", "USB_Vendor_Label"),),
            ),
            _scalar_feature(
                "usb_uvc_mode",
                "USB UVC mode",
                "UVC format filter with 0 all, 1 MJPEG only and 2 YUV only.",
                RiskLevel.CAUTION,
                FeatureKind.INTEGER,
                (_ref(ConfigFile.DATA, "USB", "USB_UVC_MODE"),),
                allowed=("0", "1", "2"),
            ),
            _scalar_feature(
                "image_style_default",
                "Default image style",
                "Default style index with 0 normal, 1 Clarity, 2 Tencent, 3 Zoom and 4 Teams.",
                RiskLevel.CAUTION,
                FeatureKind.INTEGER,
                (_ref(ConfigFile.DATA, "Video", "Image_Style_Default"),),
                allowed=("0", "1", "2", "3", "4"),
            ),
            _scalar_feature(
                "goto_preset0",
                "Power on preset zero",
                "Preset zero target used on power on.",
                RiskLevel.CAUTION,
                FeatureKind.INTEGER,
                (_ref(ConfigFile.DATA, "Video", "Goto_Preset0"),),
            ),
            _scalar_feature(
                "lens_type",
                "Lens calibration type",
                "Lens type selector with 1 IMX274, 2 SC8238 and 3 SC8235.",
                RiskLevel.CAUTION,
                FeatureKind.INTEGER,
                (_ref(ConfigFile.DATA, "Camera", "Lens_Type"),),
                allowed=("1", "2", "3"),
            ),
            _scalar_feature(
                "ldc",
                "Lens distortion correction",
                "Lens distortion correction strength in config.ini and sysconfig.",
                RiskLevel.CAUTION,
                FeatureKind.INTEGER,
                (
                    _ref(ConfigFile.DATA, "Video", "LDC"),
                    _ref(ConfigFile.SYSCONFIG, None, "ldc"),
                ),
                allowed=tuple(str(i) for i in range(0, 11)),
            ),
            _scalar_feature(
                "s1_to_s2_entity_id_c2",
                "Stream 2 UVC 1.5 entity id",
                "UVC 1.5 entity id route written to config and UCAM files.",
                RiskLevel.EXPERIMENTAL,
                FeatureKind.STRING,
                (
                    _ref(ConfigFile.UCAM, "UVC", "s1_to_s2_entity_id_c2"),
                    _ref(ConfigFile.DATA, "Video", "S1_To_S2_Entity_ID_C2"),
                ),
            ),
            _bool_feature(
                "zte_upgrade_hid",
                "ZTE upgrade HID daemon",
                "Hidden ZTE upgrade HID interface wired to g_zte_upgrade_hid_enable.",
                RiskLevel.FORBIDDEN,
                (_bool_ref(ConfigFile.DATA, "Video", "ZTE_UPGRADE_HID_Enable"),),
            ),
            _bool_feature(
                "mfr_strings",
                "Manufacturer strings override",
                "Pass ManufacturerStrings to the USB gadget.",
                RiskLevel.CAUTION,
                (_bool_ref(ConfigFile.DATA, "USB", "MFR_Strings_Enable"),),
            ),
            _bool_feature(
                "sfb_hid_mode",
                "SFB HID mode",
                "Enable the SFB HID gadget mode wired to g_sfb_hid_enable.",
                RiskLevel.EXPERIMENTAL,
                (_bool_ref(ConfigFile.DATA, "Video", "SFB_HID_Mode"),),
                note="Conflicts with the custom HID interface when both are enabled.",
            ),
            _bool_feature(
                "dfu_last",
                "DFU last mode",
                "DFU last mode flag wired to g_dfu_last.",
                RiskLevel.FORBIDDEN,
                (_bool_ref(ConfigFile.DATA, "Video", "DFU_Last"),),
            ),
            _bool_feature(
                "hid_interrupt_ep",
                "HID interrupt endpoint",
                "Switch the HID gadget to the hidden interrupt endpoint configuration.",
                RiskLevel.EXPERIMENTAL,
                (_bool_ref(ConfigFile.UCAM, "UCAM", "hid_interrupt_ep_enable"),),
            ),
        ]
    )
    for name, key, title in (
        ("rgain_tuning", "rgaintuning", "Red gain tuning"),
        ("bgain_tuning", "bgaintuning", "Blue gain tuning"),
        ("onepush_rgain", "onepush_rgain", "One push red gain"),
        ("onepush_ggain", "onepush_ggain", "One push green gain"),
        ("onepush_bgain", "onepush_bgain", "One push blue gain"),
    ):
        features.append(
            _scalar_feature(
                name,
                title,
                f"sysconfig {key} value",
                RiskLevel.CAUTION,
                FeatureKind.INTEGER,
                (_ref(ConfigFile.SYSCONFIG, None, key),),
            )
        )
    uvc_bool_keys: tuple[tuple[str, str, RiskLevel], ...] = (
        ("uvc_ct_scanning_mode_en", "UVC CT scanning mode", RiskLevel.CAUTION),
        ("uvc_ct_ae_mode_en", "UVC CT auto exposure mode", RiskLevel.CAUTION),
        ("uvc_ct_ae_priority_en", "UVC CT auto exposure priority", RiskLevel.CAUTION),
        ("uvc_ct_exposure_time_absolute_en", "UVC CT absolute exposure", RiskLevel.CAUTION),
        ("uvc_ct_exposure_time_relative_en", "UVC CT relative exposure", RiskLevel.CAUTION),
        ("uvc_ct_focus_absolute_en", "UVC CT absolute focus", RiskLevel.CAUTION),
        ("uvc_ct_focus_relative_en", "UVC CT relative focus", RiskLevel.CAUTION),
        ("uvc_ct_focus_auto_en", "UVC CT auto focus", RiskLevel.CAUTION),
        ("uvc_ct_iris_absolute_en", "UVC CT absolute iris", RiskLevel.CAUTION),
        ("uvc_ct_iris_relative_en", "UVC CT relative iris", RiskLevel.CAUTION),
        ("uvc_ct_zoom_absolute_en", "UVC CT absolute zoom", RiskLevel.CAUTION),
        ("uvc_ct_zoom_relative_en", "UVC CT relative zoom", RiskLevel.CAUTION),
        ("uvc_ct_pantilt_absolute_en", "UVC CT absolute pan tilt", RiskLevel.CAUTION),
        ("uvc_ct_pantilt_relative_en", "UVC CT relative pan tilt", RiskLevel.CAUTION),
        ("uvc_ct_roll_absolute_en", "UVC CT absolute roll", RiskLevel.CAUTION),
        ("uvc_ct_roll_relative_en", "UVC CT relative roll", RiskLevel.CAUTION),
        ("uvc_pu_brightness_en", "UVC PU brightness", RiskLevel.CAUTION),
        ("uvc_pu_contrast_en", "UVC PU contrast", RiskLevel.CAUTION),
        ("uvc_pu_hue_en", "UVC PU hue", RiskLevel.CAUTION),
        ("uvc_pu_saturation_en", "UVC PU saturation", RiskLevel.CAUTION),
        ("uvc_pu_sharpness_en", "UVC PU sharpness", RiskLevel.CAUTION),
        ("uvc_pu_gamma_en", "UVC PU gamma", RiskLevel.CAUTION),
        ("uvc_pu_white_balance_temperature_en", "UVC PU white balance temperature", RiskLevel.CAUTION),
        ("uvc_pu_white_balance_component_en", "UVC PU white balance component", RiskLevel.CAUTION),
        ("uvc_pu_backlight_compensation_en", "UVC PU backlight compensation", RiskLevel.CAUTION),
        ("uvc_pu_gain_en", "UVC PU gain", RiskLevel.CAUTION),
        ("uvc_pu_power_line_frequency_en", "UVC PU power line frequency", RiskLevel.CAUTION),
        ("uvc_pu_hue_auto_en", "UVC PU auto hue", RiskLevel.CAUTION),
        ("uvc_pu_white_balance_temperature_auto_en", "UVC PU auto white balance temperature", RiskLevel.CAUTION),
        ("uvc_pu_white_balance_component_auto_en", "UVC PU auto white balance component", RiskLevel.CAUTION),
        ("uvc_pu_digital_multiplier_en", "UVC PU digital multiplier", RiskLevel.CAUTION),
        ("uvc_pu_digital_multiplier_limit_en", "UVC PU digital multiplier limit", RiskLevel.CAUTION),
    )
    for key, title, risk in uvc_bool_keys:
        features.append(
            _bool_feature(
                key,
                title,
                f"Enable or disable descriptor control {key}.",
                risk,
                (_bool_ref(ConfigFile.UCAM, "UVC", key),),
            )
        )
    section_bools: tuple[tuple[str, str, RiskLevel], ...] = (
        ("yuy2", "uvc_yuy2_enable", "YUY2 format", RiskLevel.CAUTION),
        ("nv12", "uvc_nv12_enable", "NV12 format", RiskLevel.CAUTION),
        ("mjpeg", "uvc_mjpeg_enable", "MJPEG format", RiskLevel.CAUTION),
        ("s2_h264", "uvc110_s2_h264_enable", "Stream 2 H.264 format", RiskLevel.CAUTION),
        ("s2_h265", "uvc110_s2_h265_enable", "Stream 2 H.265 format", RiskLevel.EXPERIMENTAL),
        ("simulcast", "uvc150_simulcast_en", "UVC 1.5 simulcast mode", RiskLevel.EXPERIMENTAL),
    )
    section_scalars: tuple[tuple[str, str, FeatureKind, RiskLevel, tuple[str, ...] | None], ...] = (
        ("protocol", "uvc_protocol", FeatureKind.INTEGER, RiskLevel.EXPERIMENTAL, ("0x0110", "0x0150")),
        ("resolution_width_min", "resolution_width_min", FeatureKind.INTEGER, RiskLevel.CAUTION, None),
        ("resolution_height_min", "resolution_height_min", FeatureKind.INTEGER, RiskLevel.CAUTION, None),
        ("resolution_width_max", "resolution_width_max", FeatureKind.INTEGER, RiskLevel.CAUTION, None),
        ("resolution_height_max", "resolution_height_max", FeatureKind.INTEGER, RiskLevel.CAUTION, None),
        ("fps_min", "fps_min", FeatureKind.INTEGER, RiskLevel.CAUTION, None),
        ("fps_max", "fps_max", FeatureKind.INTEGER, RiskLevel.CAUTION, None),
        ("yuv_resolution_width_min", "yuv_resolution_width_min", FeatureKind.INTEGER, RiskLevel.CAUTION, None),
        ("yuv_resolution_height_min", "yuv_resolution_height_min", FeatureKind.INTEGER, RiskLevel.CAUTION, None),
        ("yuv_resolution_width_max", "yuv_resolution_width_max", FeatureKind.INTEGER, RiskLevel.CAUTION, None),
        ("yuv_resolution_height_max", "yuv_resolution_height_max", FeatureKind.INTEGER, RiskLevel.CAUTION, None),
        ("yuv_fps_min", "yuv_fps_min", FeatureKind.INTEGER, RiskLevel.CAUTION, None),
        ("yuv_fps_max", "yuv_fps_max", FeatureKind.INTEGER, RiskLevel.CAUTION, None),
        ("max_format_bufsize", "uvc_max_format_bufsize", FeatureKind.INTEGER, RiskLevel.CAUTION, None),
        ("max_queue_num", "uvc_max_queue_num", FeatureKind.INTEGER, RiskLevel.CAUTION, None),
        ("venc_chn", "uvc_venc_chn", FeatureKind.INTEGER, RiskLevel.CAUTION, None),
        ("simulcast_stream_0_venc_chn", "uvc150_simulcast_stream_0_venc_chn", FeatureKind.INTEGER, RiskLevel.CAUTION, None),
        ("simulcast_stream_1_venc_chn", "uvc150_simulcast_stream_1_venc_chn", FeatureKind.INTEGER, RiskLevel.CAUTION, None),
        ("simulcast_stream_2_venc_chn", "uvc150_simulcast_stream_2_venc_chn", FeatureKind.INTEGER, RiskLevel.CAUTION, None),
    )
    for section in UVC_SECTIONS:
        prefix = section.lower()
        for suffix, key, title, risk in section_bools:
            features.append(
                _bool_feature(
                    f"{prefix}_{suffix}",
                    f"{section} {title}",
                    f"Enable {title} in UVC section {section}.",
                    risk,
                    (_bool_ref(ConfigFile.UCAM, section, key),),
                )
            )
        for suffix, key, kind, risk, allowed in section_scalars:
            features.append(
                _scalar_feature(
                    f"{prefix}_{suffix}",
                    f"{section} {key}",
                    f"Configure {key} in UVC section {section}.",
                    risk,
                    kind,
                    (_ref(ConfigFile.UCAM, section, key),),
                    allowed=allowed,
                )
            )


FEATURES: Final[dict[str, FeatureDefinition]] = _build_features()
FEATURE_NAMES: Final[tuple[str, ...]] = tuple(FEATURES)

HIDDEN_FEATURES: Final[dict[str, str]] = {
    "h265": "H.265 / HEVC UVC stream present but disabled by default",
    "uvc15": "UVC 1.5 config 2 descriptor hidden by bNumConfigurations 1",
    "stream2": "Second UVC streaming interface, known risky with UVC 1.5",
    "bulk": "Bulk streaming endpoint mode instead of isochronous",
    "rndis": "USB RNDIS network gadget with unauthenticated telnet root shell",
    "uac_speaker": "USB audio speaker path present in UAC descriptor config",
    "hid_custom": "Custom HID interface hidden behind config flag",
    "usb_serial": "USB serial gadget hidden behind config flag",
    "usb_storage": "USB mass storage gadget hidden behind config flag",
    "hid_interrupt_ep": "HID interrupt endpoint option in g_webcam module",
    "ai_tracking": "YOLOv3 SPP person tracking and SORT tracker on IPU",
    "ai_autoframe": "YOLOv3 SPP face detection autoframe on IPU",
    "autofocus": "Autofocus helper using ssplc and lens calibration data",
    "sensor_hdr": "SmartSens SC8235 HDR sensor mode and VIF HDR planes",
    "raw_bayer_dump": "mi_vif procfs raw Bayer frame dump before ISP",
    "hdmi_osd": "HDMI and OSD menu configuration including logo images",
    "x_to_uvc": "XU controls for HX menu zoom custom H264 and upgrade",
    "dfu_ufu": "DFU and UFU upgrade modes present in U-Boot and firmware",
    "zte_upgrade": "ZTE HID NAND and UBI upgrade daemon present but disabled",
    "win7_usb3": "Legacy Windows 7 USB3 compatibility flag with no effect",
    "uac_48khz": "UAC sample rate is configurable and 48 kHz was validated",
    "beamforming_library": "libBF_LINUX.so exists but vhd_app does not link it",
    "ipu_npu": "SSC9381G IPU100 DLA with TFLite derived firmware",
    "sfb_hid": "SFB HID keyboard and consumer gadget mode wired through g_sfb_hid_enable",
    "zte_upgrade_hid": "Second ZTE upgrade HID daemon wired through g_zte_upgrade_hid_enable",
    "mfr_strings": "ManufacturerStrings gadget override read from USB config",
    "dfu_last": "DFU last mode flag wired through g_dfu_last",
    "net_upgrade_flag": "U-Boot network upgrade flag set through fw_setenv net_upgrade_flag",
    "hid_update_commands": "HID tokens go into update, update probe, update commit and query hid status",
    "mass_storage_params": "Mass storage gadget parameters cdrom, luns, file, removable, ro and nofua remain in g_webcam",
    "always_on_ssh_telnet": "rcS starts telnetd and sshd unconditionally in the stock root filesystem",
    "secure_boot": "U-Boot exposes secauth, sigauth, AES and OTP efuse commands with auth on and off",
    "factory_partition": "U-Boot default environment defines an extra FACTORY partition missing from active env",
    "auto_update_txt": "U-Boot supports auto_update.txt and USB upgrade modes for DFU, UFU and network upgrades",
    "speaker_volume": "usb_f_uac1_speak.ko exposes speaker_volume parameters and Lenovo VOIP strings",
    "uvc_control_toggles": "UCAM config exposes per control UVC CT and PU enable flags",
    "uvc_simulcast": "UVC 1.5 sections expose simulcast enables and venc channel routing",
    "autofocus_udp": "Autofocus helper exposes a localhost UDP control protocol and calibration files",
    "runtime_state_files": "vhd_app maintains binary runtime telemetry under /dev/vhd_*.dat",
    "xu_debug_commands": "vhd_app XU debug commands SET_LEVEL CLEAR SET_DEBUG_MODE CREATE_KERNEL_LOG and TAR_UNPACK_ALL_LOG",
    "sfb_hid_keyboard": "SFB keyboard gadget is present but hardcoded disabled in insmod_uvc.sh",
    "module_parameters": "Runtime g_webcam and usb_f_uvc module parameters reveal live gadget configuration",
    "camera_log_files": "vhd_app exposes /dev/vhd_ucam.log and /dev/vhd_usb_hid.log diagnostic logs",
    "osd_menu_control": "OSD graphical menu is controllable through UVC XU unit 19 selectors 1 to 10",
}

DANGEROUS_FEATURES: Final[dict[str, str]] = {
    "dfu_mode": "Switches the camera into USB DFU mode for firmware overwrite",
    "ufu_mode": "Switches the camera into UFU upgrade mode",
    "zte_upgrade": "ZTE HID upgrade daemon can erase and write NAND and UBI",
    "xu_upgrade": "UVC XU upgrade protocol can rewrite firmware",
    "flash_firmware": "Raw firmware flashing is not implemented and stays blocked",
    "write_mtd": "Direct MTD partition writes can destroy bootloaders",
    "rndis": "RNDIS starts an unauthenticated telnet root shell on the network",
    "uvc15_stream2": "UVC 1.5 with Stream 2 broke USB enumeration",
    "combined_experimental": "H.265 with UVC 1.5 and Stream 2 and bulk caused a boot loop",
    "write_uboot_env": "Rewriting the U-Boot environment can make the camera unbootable",
    "net_upgrade_flag": "Setting the network upgrade flag can trigger automatic U-Boot firmware replacement",
    "hid_update": "HID upgrade commands rewrite NAND and UBI volumes",
    "sfb_hid_mode": "Enabling SFB HID mode changes the HID gadget layout",
}

XU_CATALOG: Final[dict[str, dict[str, object]]] = {
    "{9D33BBE7-E619-435C-8FAC-528EECCCBCA4}": {
        "unit_hint": 15,
        "role": "menu / upgrade / HX mixed extension unit",
        "controls": 9,
    },
    "{A29E7641-DE04-47E3-8B2B-F4341AFF003B}": {
        "unit_hint": 12,
        "role": "H.264 extension unit",
        "controls": 7,
    },
    "{A7A6A934-3A4A-4351-85F4-042EF2CDCAAB}": {
        "unit_hint": 16,
        "role": "custom commands extension unit",
        "controls": 1,
    },
    "{A8BD5DF2-1A98-474E-8DD0-D92672D194FA}": {
        "unit_hint": 20,
        "role": "zoom control extension unit",
        "controls": 5,
    },
    "{661DCD8C-ADB0-B344-8CB4-D335115FC18C}": {
        "unit_hint": 19,
        "role": "menu / HX / upgrade extension unit",
        "controls": 10,
    },
    "{1B7FDAAF-9F57-4F6F-AD21-3BD92341BB54}": {
        "unit_hint": 23,
        "role": "menu / HX / upgrade extension unit",
        "controls": 7,
    },
}

HIDDEN_XU_CONTROL_NAMES: Final[tuple[str, ...]] = (
    "face_count",
    "face_counting",
    "ldc",
    "focus_area",
    "zoom_limit",
    "nr2d",
    "nr3d",
    "device_status",
    "device_info",
    "exposure_compensation",
    "drc",
    "image_style",
    "gain_tuning",
    "bad_pixel",
    "tracking",
    "person_tracking",
    "h264_enable",
    "osd_string",
    "heartbeat",
    "test_mode",
    "camera_mode",
    "restore_defaults",
    "h_flip",
    "v_flip",
    "audio_enable",
    "webrtc_enable",
    "pan_tilt_absolute",
    "camera_version",
    "ai_view_enable",
    "speaker_enable",
    "camera_used",
    "zoom_preset",
    "auto_frame",
    "auto_frame_available",
    "zoom_get_number",
    "goto_preset",
    "set_preset",
    "face_num",
    "face_counting_enable",
    "exposure_compensation_value",
    "drc_value",
    "bgain_tuning",
    "rgain_tuning",
    "badpixel",
    "flip_v",
    "flip_h",
    "restore_default",
    "webrtc_enable",
    "pantilt_absolute_control",
    "camera_version",
    "ai_view_enable",
    "speaker_enable",
    "camera_used",
    "menu_ctrl_up",
    "menu_ctrl_down",
    "menu_ctrl_left",
    "menu_ctrl_right",
    "menu_ctrl_ok",
    "menu_ctrl_back",
    "menu_open_close",
    "menu_open",
    "menu_close",
    "menu_query_status",
    "get_mjpeg_qfactor",
    "get_antiflicker_def",
    "get_image_style_def",
    "get_camera_mode",
    "get_hdmi_osd_display",
    "get_imageinfo_display",
    "set_NV12_enable2file",
    "set_usb3_isoc_win7_mode2file",
    "osd_menu_navigation",
)


def parse_bool_value(value: object) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        if value in (0, 1):
            return bool(value)
        raise InvalidConfigError(f"boolean integer value must be 0 or 1, got {value!r}")
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"1", "on", "true", "yes"}:
            return True
        if lowered in {"0", "off", "false", "no"}:
            return False
    raise InvalidConfigError(f"invalid boolean value {value!r}")


def feature_expected_values(name: str, value: object) -> tuple[str, dict[ConfigRef, str]]:
    if name not in FEATURES:
        raise InvalidConfigError(f"unknown feature {name!r}")
    definition = FEATURES[name]
    if definition.kind is FeatureKind.BOOLEAN:
        enabled = parse_bool_value(value)
        normalized = "1" if enabled else "0"
        expected = {
            bool_ref.ref: (bool_ref.on if enabled else bool_ref.off)
            for bool_ref in definition.bool_refs
        }
        return normalized, expected
    text = str(value).strip()
    if not text or "\n" in text or "\r" in text:
        raise InvalidConfigError(f"invalid value for feature {name!r}: {value!r}")
    if definition.kind is FeatureKind.INTEGER:
        try:
            int(text, 0)
        except ValueError as exc:
            raise InvalidConfigError(
                f"feature {name!r} requires an integer value, got {value!r}"
            ) from exc
    if definition.allowed is not None and text not in definition.allowed:
        allowed = ", ".join(definition.allowed)
        raise InvalidConfigError(
            f"feature {name!r} value {text!r} is not allowed, expected one of {allowed}"
        )
    expected = {ref: text for ref in definition.refs}
    return text, expected
