# ft270-py

Python 3.14 library and CLI for the FS.com FC270-4K webcam (`2e7e:0877`, ValueHD JX1702US, O46, SOC 9.0.37).

## Install

```bash
cd ft270-py
python3.14 -m pip install -e '.[test]'
```

## Python API

```python
from ft270 import FC270, SafetyPolicy

with FC270.open(policy=SafetyPolicy.read_only()) as camera:
    print(camera.version())
    print(camera.descriptors(refresh=True).formats)
    print(camera.config.read_status().h265)
    print(camera.hid_status().status_text)
    print(camera.file_md5("/customer/ucam_config.ini").hex())
```

Writes require explicit policy permissions:

```python
policy = SafetyPolicy(
    allow_config_writes=True,
    allow_shell=True,
    allow_reboot=True,
    confirm=lambda prompt: True,
)

with FC270.open(policy=policy) as camera:
    camera.config.apply_changes({"brightness": "7"}, reboot=False)
    print(camera.shell.run("uname -a", check=True).stdout)
```

Main attributes and methods: `version()`, `descriptors()`, `config`, `files`, `shell`, `audio`, `uvc`, `menu`, `runtime`, `vif`, `proxy`, `hidden_features()`, `dangerous_features()`, `xu_catalog()`, `hid_status()`, `file_md5()`.

## CLI

```text
ft270 [--vid VID] [--pid PID]
      [--allow-writes] [--allow-shell] [--allow-reboot]
      [--allow-experimental] [--allow-dangerous] [--allow-network] [--yes]
      <command> [args]
```

Common commands, ordered by typical use.

Read-only inspection:

```bash
ft270 version
ft270 info
ft270 status
ft270 features
ft270 read /customer/ucam_config.ini
ft270 config plan brightness 7
ft270 audio state
ft270 runtime files
ft270 runtime modules g_webcam
ft270 raw-vif --info
ft270 xu list
ft270 xu probe 23 --probe-size 64
ft270 menu status
```

Configuration changes with backup and readback:

```bash
ft270 --allow-writes config set brightness 7 --apply
ft270 --allow-writes config restore
```

Shell and runtime inspection:

```bash
ft270 --allow-shell shell "uname -a"
ft270 --allow-shell runtime system
```

Media, proxy and diagnostics:

```bash
ft270 raw-vif --dump -o raw.raw
ft270 --allow-shell proxy install
ft270 --allow-shell proxy request --port 1259 --hex 8101060103030303ff
ft270 --allow-writes menu ok
ft270 dump-mtd -o mtd-dump
```

Configuration subcommands: `status`, `plan`, `set`, `restore`. Use `--apply` and `--reboot` where supported.

## Enable H.265

Preview the change:

```bash
ft270 config plan h265 1
```

Apply the change with backup and reboot:

```bash
ft270 --allow-experimental --allow-writes --allow-reboot --yes config set h265 1 --apply --reboot
```

Verify the active state and advertised formats:

```bash
ft270 status | grep '^h265'
ft270 info
```

Disable H.265 again:

```bash
ft270 --allow-experimental --allow-writes --allow-reboot --yes config set h265 0 --apply --reboot
```

## Tests

```bash
pytest -q
pytest -q --cov=ft270 --cov-branch --cov-fail-under=100
```

## Reference

- [docs/PROTOCOL.md](docs/PROTOCOL.md): HID frames, file operations, proxy, XU.
- [docs/FEATURES.md](docs/FEATURES.md): feature registry and key families.
- Repo root: `HID_PROTOCOL.md`, `AUDIO_DSP.md`, `LICENSE_KEY_API.md`, `BINARY_ANALYSIS.md`, `BINARY_FINDINGS.md`, `RAW_SENSOR_DUMP.md`, `BRIEFING.md`.

## License

AGPLv3
