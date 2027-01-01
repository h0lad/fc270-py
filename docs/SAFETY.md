# Safety

The default policy is read-only. Every operation that can change the camera must pass through `SafetyPolicy`, so access is granted one capability at a time.

## Permissions

| Flag | Allows |
|---|---|
| `allow_config_writes` | INI and key-value config changes, UVC writes and menu writes |
| `allow_shell` | Remote shell commands, file uploads, runtime shell reads and the UDP proxy |
| `allow_reboot` | Rebooting the camera |
| `allow_experimental` | Changing H.265, UVC 1.5, Stream 2, bulk endpoint mode or audio sample rate |
| `allow_dangerous` | Hidden HID commands, USB serial, USB storage, RNDIS, OSD and tracking flags |
| `allow_network` | RNDIS and network exposure |
| `allow_flash` | Reserved, because firmware paths remain blocked permanently |

Actions in the experimental, dangerous, network and flash groups also require confirmation. If no confirmation callback is configured the library raises `ConfirmationRequiredError`. A callback that declines the action causes `ConfirmationDeniedError`.

## Risk levels

Each feature has one of five risk levels: `safe`, `caution`, `experimental`, `dangerous` or `forbidden`.

## Unsafe combinations

The library rejects these combinations while planning changes and again before writing, checking the configuration that would result after the change:

- `uvc15` together with `stream2` breaks USB enumeration on the FC270-4K.
- `h265`, `uvc15`, `stream2` and `bulk` together cause a boot loop.
- `h265` together with `stream2` is an untested descriptor combination and has not been proven safe.
- `stream2` together with `bulk` is an untested USB combination.
- `sfb_hid_mode` together with `hid_custom_enable` makes both settings compete for the same HID gadget resources.

## Permanently blocked

Some operations are refused regardless of policy because a mistake would overwrite firmware or boot data. These include firmware updates, DFU and UFU modes, ZTE HID upgrades, XU upgrades, MTD, UBI and NAND writes or erases, U-Boot environment changes, `net_upgrade_flag`, raw HID uploads and class D serial writes.

## Backups and verification

Configuration writes require a backup on the camera and a readback check after writing. Run `config plan` to inspect a change before using `config apply`. Backup files are placed in the `EXP_BACKUP_DIR` paths defined in `constants.py`.

## Shell and proxy

Remote shell access runs as root. Single commands are limited to 31 characters, so the library stages longer scripts in chunks. File uploads and the UDP proxy both require `allow_shell`. Temporary files should stay under `/tmp` or `/dev`.

## Recovery

Keep a known-good baseline backup before experimenting. If the camera stops booting normally, the UART console can be used to interrupt U-Boot before the kernel loads. From there, load the kernel with `nand read.e 0x22000000 KERNEL 0x500000` and boot it with `bootm 0x22000000`.
