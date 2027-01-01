from __future__ import annotations

from typing import Final

VID: Final[int] = 0x2E7E
PID: Final[int] = 0x0877
DFU_PID: Final[int] = 0x0878
PRODUCT_NAME: Final[str] = "UHD Webcam FS FC270-4K"
HARDWARE_MODEL: Final[str] = "O46"
DEVICE_NAME: Final[str] = "JX1702US"
CUSTOMER_CODE: Final[str] = "FS"
FIRMWARE_VERSION: Final[str] = "SOC 9.0.37"
FIRMWARE_SVN: Final[int] = 87

HID_INTERFACE: Final[int] = 2
VIDEO_CONTROL_INTERFACE: Final[int] = 0
VIDEO_STREAMING_INTERFACE: Final[int] = 1
AUDIO_CONTROL_INTERFACE: Final[int] = 3
AUDIO_STREAMING_INTERFACE: Final[int] = 4
REPORT_LENGTH: Final[int] = 2048
HID_REPORT_SIZE: Final[int] = 2048
MAX_CAMERA_COMMAND_LENGTH: Final[int] = 31
DEFAULT_TIMEOUT_MS: Final[int] = 2000
CHUNK_HEADER_OVERHEAD: Final[int] = 24
FILE_CHUNK_SIZE: Final[int] = REPORT_LENGTH - CHUNK_HEADER_OVERHEAD

UCAM_CONFIG_PATH: Final[str] = "/customer/ucam_config.ini"
DATA_CONFIG_PATH: Final[str] = "/data/config.ini"
CUSTOMER_DEFAULT_CONFIG_PATH: Final[str] = "/customer/config.ini"
SYSCONFIG_PATH: Final[str] = "/data/sysconfig"
EXP_BACKUP_DIR: Final[str] = "/data/exp_backup"
LOCAL_BACKUP_DIR_NAME: Final[str] = "ft270-backups"

UVC_SECTIONS: Final[tuple[str, ...]] = (
    "UVC_C1_S1",
    "UVC_C1_S2",
    "UVC_C2_S1",
    "UVC_C2_S2",
)

AUDIO_RATES: Final[tuple[int, ...]] = (16000, 48000)
UNVERIFIED_AUDIO_RATE_MIN: Final[int] = 8000
UNVERIFIED_AUDIO_RATE_MAX: Final[int] = 96000

CAMERA_TEMP_SCRIPT: Final[str] = "/dev/e"
CAMERA_TEMP_STAGE: Final[str] = "/dev/s"
CAMERA_TEMP_STDOUT: Final[str] = "/dev/o"
CAMERA_TEMP_STDERR: Final[str] = "/dev/r"
CAMERA_TEMP_EXIT: Final[str] = "/dev/x"
CAMERA_TEMP_STDIN: Final[str] = "/dev/i"
CAMERA_TEMP_CHUNK: Final[str] = "/dev/c"
CAMERA_TEMP_FILES: Final[tuple[str, ...]] = (
    CAMERA_TEMP_SCRIPT,
    CAMERA_TEMP_STAGE,
    CAMERA_TEMP_STDOUT,
    CAMERA_TEMP_STDERR,
    CAMERA_TEMP_EXIT,
    CAMERA_TEMP_STDIN,
    CAMERA_TEMP_CHUNK,
)

CAMERA_BACKUP_UCAM: Final[str] = f"{EXP_BACKUP_DIR}/ft270_ucam_config.ini"
CAMERA_BACKUP_DATA: Final[str] = f"{EXP_BACKUP_DIR}/ft270_config.ini"
CAMERA_BACKUP_SYSCONFIG: Final[str] = f"{EXP_BACKUP_DIR}/ft270_sysconfig"

HID_HEAD_VERSION: Final[int] = ord("V")
HID_HEAD_FILE: Final[int] = ord("F")
HID_HEAD_COMMAND: Final[int] = ord("C")

HID_OP_FILE_INFO: Final[int] = ord("i")
HID_OP_FILE_DATA: Final[int] = ord("d")
HID_OP_FILE_MD5: Final[int] = ord("m")
HID_OP_COMMAND: Final[int] = ord("C")

HID_VERSION_TYPE_SOC: Final[int] = 1
HID_FILE_OPEN: Final[int] = 1
HID_FILE_CLOSE: Final[int] = 2

STATUS_ACK: Final[int] = 8
STATUS_NAK: Final[int] = 9
STATUS_ERROR: Final[int] = 10
STATUS_NAMES: Final[dict[int, str]] = {
    0: "NULL",
    1: "START",
    2: "ING",
    3: "END",
    4: "WAIT",
    5: "BUSY",
    6: "CANCELED",
    7: "FINISH",
    8: "ACK",
    9: "NAK",
    10: "ERROR",
    11: "NOT_EXECUTABLE",
}

UVC_QUERY_SET_CUR: Final[int] = 0x01
UVC_QUERY_GET_CUR: Final[int] = 0x81
UVC_QUERY_GET_MIN: Final[int] = 0x82
UVC_QUERY_GET_MAX: Final[int] = 0x83
UVC_QUERY_GET_RES: Final[int] = 0x84
UVC_QUERY_GET_LEN: Final[int] = 0x85
UVC_QUERY_GET_INFO: Final[int] = 0x86
UVC_QUERY_GET_DEF: Final[int] = 0x87

UVC_REQUEST_TYPE_SET: Final[int] = 0x21
UVC_REQUEST_TYPE_GET: Final[int] = 0xA1

VIF_PROC_PATH: Final[str] = "/proc/mi_modules/mi_vif/mi_vif0"
