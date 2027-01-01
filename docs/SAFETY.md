# Safety

Default policy is read-only. `SafetyPolicy` gates every mutation.

## Permissions

| Flag | Allows |
|---|---|
| `allow_config_writes` | INI and key-value config changes, UVC and menu writes |
| `allow_shell` | Remote shell, file uploads, runtime shell reads, UDP proxy |
| `allow_reboot` | Camera reboot |
| `allow_experimental` | H.265, UVC 1.5, Stream 2, bulk, audio sample rate changes |
| `allow_dangerous` | Hidden HID, USB serial, USB storage, RNDIS, OSD/tracking flags |
| `allow_network` | RNDIS and network exposure |
| `allow_flash` | Reserved, firmware paths remain permanently blocked |

Experimental, dangerous, network and flash actions need confirmation. Missing confirmation raises `ConfirmationRequiredError`. 

Denied confirmation raises `ConfirmationDeniedError`.

## Risk levels

`safe`, `caution`, `experimental`, `dangerous`, `forbidden`.

## Unsafe combinations

Rejected during planning and before writes against the projected state:

- `uvc15` + `stream2`: breaks USB enumeration on FC270-4K.
- `h265` + `uvc15` + `stream2` + `bulk`: boot loop.
- `h265` + `stream2`: untested risky descriptor combination.
- `stream2` + `bulk`: untested risky USB combination.
- `sfb_hid_mode` + `hid_custom_enable`: conflicting HID gadget resources.

## Permanently blocked

Firmware update, DFU/UFU mode, ZTE HID upgrade, XU upgrade, MTD/UBI/NAND write or erase, U-Boot environment write, `net_upgrade_flag`, raw HID upload and class D serial write.

If you want to play around with this stuff: you will know how to remove it.

## Backups and verification

Config writes require camera-side backup and readback verification. Use `config plan` before `config apply`. Backup files use the `EXP_BACKUP_DIR` paths in `constants.py`.

## Shell and proxy

Shell access is root. Commands are limited to 31 characters and staged through scripts. Uploads and the UDP proxy require `allow_shell`. 

Temporary files belong under `/tmp` or `/dev`. 

## Recovery

Keep a baseline backup. 

U-Boot recovery over UART: interrupt boot -> then `nand read.e 0x22000000 KERNEL 0x500000` and `bootm 0x22000000`.
