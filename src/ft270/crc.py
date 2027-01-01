from __future__ import annotations


def _make_table() -> tuple[int, ...]:
    table: list[int] = []
    for index in range(256):
        value = index << 8
        for _ in range(8):
            if value & 0x8000:
                value = ((value << 1) ^ 0x1021) & 0xFFFF
            else:
                value = (value << 1) & 0xFFFF
        table.append(value)
    return tuple(table)


CRC_TABLE: tuple[int, ...] = _make_table()


def crc16_xmodem(data: bytes | bytearray | memoryview) -> int:
    crc = 0
    for byte in data:
        crc = ((crc << 8) & 0xFFFF) ^ CRC_TABLE[((crc >> 8) ^ byte) & 0xFF]
    return crc
