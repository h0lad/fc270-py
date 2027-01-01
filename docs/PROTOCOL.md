# Protocol

## HID transport

Interface 2, vendor HID, one 2048-byte Feature report, no report ID.

- Host to device: EP0 `SET_REPORT`, `bmRequestType 0x21`, `bRequest 0x09`, `wValue 0x0300`, `wIndex 2`.
- Device to host: EP0 `GET_REPORT`, `bmRequestType 0xA1`, `bRequest 0x01`, `wValue 0x0300`, `wIndex 2`.

Frame layout:

| Offset | Size | Field |
|---:|---:|---|
| 0 | 2 | CRC-16/XMODEM over bytes 2..2047, little endian |
| 2 | 1 | class |
| 3 | 1 | operation or subtype |
| 4 | 4 | report length, normally 2048 |
| 8 | 16 | operation fields |
| 24 | - | path, digest or data |

CRC: poly `0x1021`, init `0x0000`, no reflection, no final XOR, check `123456789` gives `0x31c3`.

Status bytes: `7` FINISH, `8` ACK, `9` NAK, `10` ERROR. Class C status at `0x0C`, `F/i` and `F/m` at `0x0D`, `F/d` at `0x11`.

## Classes

- `V` version: byte 2 `V`, byte 3 `0`, byte 8 type `1` for SoC. Response length at offset 9, UTF-8 at offset 13.
- `C` command token at offset 12, max 31 chars. `to sys:(...)` runs root shell.
- `F/i` file open/close: byte 12 `1` open with path at 24, `2` close. Size at offset 8, status at 13.
- `F/d` file read: offset 8 start, offset 20 size. Data at 24, max `report_len - 24`.
- `F/m` file MD5: offset 8 size, status 13, digest length 14, 16 raw digest bytes at 24.
- `F/M`, `F/I`, `F/D`: upload start, upload info, upload data. Destructive, blocked.
- `D`: serial number write. Destructive, blocked.
- Unknown classes block the HID channel until reboot.

Paths are relative to `/dev`, so `/data/config.ini` is sent as `../data/config.ini`.

## USB/UVC

- Vendor ID `0x2e7e`, product `0x0877`.
- Video interfaces 0 and 1, HID interface 2, audio control 3, audio streaming 4.
- UVC config descriptors parsed by `descriptors.py`: formats, rates, XUs, audio format.
- XU control: UVC class requests over interface 0. Unit 19 GUID `{661DCD8C-ADB0-B344-8CB4-D335115FC18C}` is the OSD virtual remote.

## UDP proxy

`proxy.py` uploads `/tmp/ft270_udp_helper` and tunnels UDP over the HID command channel.

Helper commands:

```text
request <remote_port> <bind_port> <timeout_ms> <hex>
serve <port> <timeout_ms> [hex-reply]
```

Reply lines: `OK <src_port> <hex>`, `TIMEOUT`, or `ERR ...`.

Camera ports: autofocus `6789` reply `7000`, VISCA `1259`, autofocus notify `11888`, autoframe `12888`/`13888`, person track `11666`/`11920`.

## Library codecs

`protocol.py` provides pure builders and parsers for `V`, `C`, `F/i`, `F/d`, `F/m`, `F/M`, `F/I`, `F/D` and `D`. `proxy.py` provides autofocus and VISCA frame helpers. 

`uvc.py` provides XU get/set/probe and OSD menu actions.
