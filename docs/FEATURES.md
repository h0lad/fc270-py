# Features

`features.py` contains the registry. `FeatureRegistry` maps names to storage location, risk level, read/write handling and validation.

## Storage families

- `/customer/ucam_config.ini` and `/data/config.ini`: config pairs.
- `/data/sysconfig`: image and system key-value settings.
- `/config/sysconfig`: read-only or guarded system defaults.

## Categories

- Transport and stream: H.265, UVC 1.5, Stream 2, bulk endpoint, audio sample rate.
- USB and identity: serial, strings, DFU, RNDIS, USB modes, HID modes.
- UVC controls: camera terminal and processing unit enables, per-stream formats, resolutions, frame rates.
- Audio: enable, mode, mute, algorithm enable.
- Image: exposure, shutter, gain, brightness, contrast, sharpness, WDR, DRC, 2D/3D NR, LDC, FOV, WB, gamma, style, autofocus.
- Hidden capabilities: XU catalog, OSD menu, runtime telemetry, UDP proxy, raw VIF dump, AI tracking and legacy upgrade paths.

## Usage

```python
from ft270 import FC270, SafetyPolicy

with FC270.open(policy=SafetyPolicy.read_only()) as camera:
    status = camera.config.read_status()
    print(status.h265, status.uvc15, status.stream2, status.bulk)
    print(camera.hidden_features())
```

Apply changes only through `config.plan` and `config.apply_changes` with backup and readback verification. Invalid enum values raise `InvalidConfigError`. 

Marked unsafe or forbidden features remain blocked regardless of policy.
