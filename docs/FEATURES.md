# Features

`features.py` contains the feature registry. `FeatureRegistry` maps each feature name to its storage location, risk level, read and write handlers and validation rules. Keeping this information in one place lets the CLI and the Python API expose the camera's configuration without duplicating checks.

## Storage families

Settings are stored in a few different files on the camera:

- `/customer/ucam_config.ini` and `/data/config.ini` hold ordinary INI settings grouped into sections.
- `/data/sysconfig` stores image and system values as simple key-value pairs.
- `/config/sysconfig` holds system defaults that are read-only or guarded.

## Categories

The registry covers the following groups of settings:

- Transport and streaming: H.265, UVC 1.5, Stream 2, bulk endpoints and the audio sample rate.
- USB and identity: serial number, USB strings, DFU, RNDIS, USB modes and HID modes.
- UVC controls: camera terminal and processing unit enables, along with per-stream formats, resolutions and frame rates.
- Audio: enable, mode, mute and algorithm enable.
- Image: exposure, shutter, gain, brightness, contrast, sharpness, WDR, DRC, 2D and 3D noise reduction, lens distortion correction, field of view, white balance, gamma, style and autofocus.
- Hidden capabilities: the extension-unit catalog, OSD menu, runtime telemetry, UDP proxy, raw VIF dump, AI tracking and legacy upgrade paths.

## Usage

```python
from ft270 import FC270, SafetyPolicy

with FC270.open(policy=SafetyPolicy.read_only()) as camera:
    status = camera.config.read_status()
    print(status.h265, status.uvc15, status.stream2, status.bulk)
    print(camera.hidden_features())
```

Changes should go through `config.plan` and `config.apply_changes` so the library can create a camera-side backup and verify the result. Invalid enum values raise `InvalidConfigError` before anything is written. Features marked unsafe or forbidden stay blocked no matter which policy is used.
