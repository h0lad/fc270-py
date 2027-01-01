# Protocol

## HID transport

The camera exposes its control protocol on interface 2 as a vendor HID interface. Every exchange uses a single 2048-byte Feature report and there is no report ID. The host sends a request with an EP0 `SET_REPORT` transfer using `bmRequestType 0x21`, `bRequest 0x09`, `wValue 0x0300` and `wIndex 2`. Replies come back through an EP0 `GET_REPORT` transfer using `bmRequestType 0xA1`, `bRequest 0x01`, `wValue 0x0300` and `wIndex 2`.

The report layout is fixed:

| Offset | Size | Field |
|---:|---:|---|
| 0 | 2 | CRC-16/XMODEM over bytes 2..2047, little endian |
| 2 | 1 | class |
| 3 | 1 | operation or subtype |
| 4 | 4 | report length, normally 2048 |
| 8 | 16 | operation fields |
| 24 | - | path, digest or data |

The CRC uses polynomial `0x1021` with initial value `0x0000`. It does not reflect the input or apply a final XOR, so the string `123456789` checks as `0x31c3`.

Status values appear in different places depending on the request class. Value `7` means finished, `8` is ACK, `9` is NAK and `10` is an error. Class C responses carry the status at offset `0x0C`. `F/i` and `F/m` use offset `0x0D`, while `F/d` uses offset `0x11`.

## Classes

The first byte after the header selects a message class, and the next byte gives the operation within that class. The classes used by this library are:

- `V` requests the firmware version. Byte 2 is `V`, byte 3 is `0`, and byte 8 is type `1` for the SoC. The response stores its text length at offset 9 and the UTF-8 string starts at offset 13.
- `C` sends a command token at offset 12. The token is limited to 31 characters, and the `to sys:(...)` prefix executes it through the camera's root shell.
- `F/i` opens or closes a file. Byte 12 selects the operation, with `1` opening the path at offset 24 and `2` closing the handle. The file size is returned at offset 8 and the status at offset 13.
- `F/d` reads file data. Offset 8 holds the starting position and offset 20 holds the requested size. The returned bytes begin at offset 24 and contain at most `report_len - 24` bytes.
- `F/m` asks for the MD5 digest of an open file. Offset 8 contains the size, offset 13 the status and offset 14 the digest length. The 16-byte digest begins at offset 24.
- `F/M`, `F/I` and `F/D` start, describe and send upload data. They are destructive and blocked by the safety layer.
- `D` writes a serial number. It is also destructive and blocked.

Sending a class the firmware does not recognise leaves the HID channel unusable until the camera reboots. Paths are interpreted relative to `/dev`, so the file `/data/config.ini` is addressed as `../data/config.ini`.

## USB and UVC

The device reports vendor ID `0x2e7e` and product ID `0x0877`. Interfaces 0 and 1 carry video, interface 2 is the HID control channel, interface 3 is audio control and interface 4 is audio streaming. `descriptors.py` parses the configuration descriptor and exposes the video formats, frame rates, extension units and audio format.

UVC extension-unit requests are sent as class control transfers on interface 0. Unit 19, with GUID `{661DCD8C-ADB0-B344-8CB4-D335115FC18C}`, drives the graphical OSD virtual remote.

## UDP proxy

Some camera services only listen on the camera's own UDP ports. `proxy.py` connects to them by installing `/tmp/ft270_udp_helper` on the camera and running it through the HID command channel. The helper supports two commands:

```text
request <remote_port> <bind_port> <timeout_ms> <hex>
serve <port> <timeout_ms> [hex-reply]
```

`request` sends the payload to `127.0.0.1` on the chosen port and waits for a reply. `serve` binds a local port, prints the first packet it receives and optionally sends a reply. Both commands print `OK <src_port> <hex>` or `TIMEOUT` in the usual case, with `ERR ...` reported for socket errors.

Known camera ports are autofocus on `6789` with replies to `7000`, VISCA on `1259`, autofocus notifications on `11888`, autoframe on `12888` and `13888`, and person tracking on `11666` and `11920`.

## Library codecs

`protocol.py` contains pure packet builders and parsers for the `V`, `C`, `F/i`, `F/d`, `F/m`, `F/M`, `F/I`, `F/D` and `D` classes. `proxy.py` also provides frame helpers for autofocus and VISCA traffic, while `uvc.py` handles extension-unit reads, writes and probing as well as the OSD menu actions.
