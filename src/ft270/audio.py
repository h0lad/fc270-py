from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .config import ConfigManager
from .constants import (
    AUDIO_RATES,
    UNVERIFIED_AUDIO_RATE_MAX,
    UNVERIFIED_AUDIO_RATE_MIN,
)
from .errors import InvalidConfigError
from .safety import Permission

_DIRECTION_RE = re.compile(r"^(Capture|Playback):?$", re.IGNORECASE)
_INTERFACE_RE = re.compile(r"Interface\s+(\d+)", re.IGNORECASE)
_INTERSECTION_RE = re.compile(r"Altset\s+(\d+)", re.IGNORECASE)
_FORMAT_RE = re.compile(r"Format:\s*(\S+)", re.IGNORECASE)
_CHANNELS_RE = re.compile(r"Channels:\s*(\d+)", re.IGNORECASE)
_ENDPOINT_RE = re.compile(r"Endpoint:\s*(0x[0-9a-fA-F]+).*?\b(IN|OUT)\b", re.IGNORECASE)
_RATES_RE = re.compile(r"Rates:\s*(.+)", re.IGNORECASE)
_BITS_RE = re.compile(r"Bits:\s*(\d+)", re.IGNORECASE)
_INTERVAL_RE = re.compile(r"Data packet interval:\s*(\d+)", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class AlsaStreamInfo:

    direction: str
    interface: int | None
    altset: int | None
    format: str | None
    channels: int | None
    endpoint: str | None
    endpoint_direction: str | None
    rates: tuple[int, ...]
    bits: int | None
    interval_us: int | None


@dataclass(frozen=True, slots=True)
class AudioState:

    configured_rate: str | None
    descriptor_rates: tuple[int, ...]
    descriptor_channels: int | None
    descriptor_bits: int | None
    host_streams: tuple[AlsaStreamInfo, ...]


def parse_alsa_stream0(text: str) -> tuple[AlsaStreamInfo, ...]:
    streams: list[AlsaStreamInfo] = []
    direction = ""
    interface: int | None = None
    altset: int | None = None
    format_name: str | None = None
    channels: int | None = None
    endpoint: str | None = None
    endpoint_direction: str | None = None
    rates: list[int] = []
    bits: int | None = None
    interval: int | None = None
    active = False

    def flush() -> None:
        nonlocal interface, altset, format_name, channels, endpoint
        nonlocal endpoint_direction, rates, bits, interval, active
        if active:
            streams.append(
                AlsaStreamInfo(
                    direction=direction,
                    interface=interface,
                    altset=altset,
                    format=format_name,
                    channels=channels,
                    endpoint=endpoint,
                    endpoint_direction=endpoint_direction,
                    rates=tuple(rates),
                    bits=bits,
                    interval_us=interval,
                )
            )
        interface = None
        altset = None
        format_name = None
        channels = None
        endpoint = None
        endpoint_direction = None
        rates = []
        bits = None
        interval = None
        active = False

    for line in text.splitlines():
        stripped = line.strip()
        direction_match = _DIRECTION_RE.match(stripped)
        if direction_match:
            flush()
            direction = direction_match.group(1).lower()
            continue
        if not direction:
            continue
        interface_match = _INTERFACE_RE.search(stripped)
        if interface_match:
            flush()
            direction = direction
            active = False
            interface = int(interface_match.group(1))
            continue
        altset_match = _INTERSECTION_RE.search(stripped)
        if altset_match:
            if active:
                flush()
                direction = direction
            active = True
            altset = int(altset_match.group(1))
            continue
        if not active:
            continue
        format_match = _FORMAT_RE.search(stripped)
        if format_match:
            format_name = format_match.group(1)
            continue
        channels_match = _CHANNELS_RE.search(stripped)
        if channels_match:
            channels = int(channels_match.group(1))
            continue
        endpoint_match = _ENDPOINT_RE.search(stripped)
        if endpoint_match:
            endpoint = endpoint_match.group(1)
            endpoint_direction = endpoint_match.group(2).upper()
            continue
        rates_match = _RATES_RE.search(stripped)
        if rates_match:
            for token in rates_match.group(1).split():
                if token.isdigit():
                    rates.append(int(token))
            continue
        bits_match = _BITS_RE.search(stripped)
        if bits_match:
            bits = int(bits_match.group(1))
            continue
        interval_match = _INTERVAL_RE.search(stripped)
        if interval_match:
            interval = int(interval_match.group(1))
            continue
    flush()
    return tuple(streams)


class AudioManager:

    def __init__(self, config: ConfigManager) -> None:
        self.config = config

    def validate_rate(self, rate: int | str, *, allow_unverified: bool = False) -> int:
        try:
            value = int(rate)
        except (TypeError, ValueError) as exc:
            raise InvalidConfigError(f"invalid audio sample rate {rate!r}") from exc
        if value in AUDIO_RATES:
            return value
        if allow_unverified:
            if UNVERIFIED_AUDIO_RATE_MIN <= value <= UNVERIFIED_AUDIO_RATE_MAX:
                return value
            raise InvalidConfigError(
                f"unverified audio rate {value} outside supported range "
                f"{UNVERIFIED_AUDIO_RATE_MIN} to {UNVERIFIED_AUDIO_RATE_MAX}"
            )
        supported = ", ".join(str(item) for item in AUDIO_RATES)
        raise InvalidConfigError(
            f"audio rate {value} is not validated on FC270-4K, supported rates: {supported}"
        )

    def state(
        self,
        *,
        descriptor_rates: tuple[int, ...] = (),
        descriptor_channels: int | None = None,
        descriptor_bits: int | None = None,
        host_stream_text: str | None = None,
    ) -> AudioState:
        status = self.config.read_status()
        host = parse_alsa_stream0(host_stream_text) if host_stream_text is not None else ()
        return AudioState(
            configured_rate=status.audio_sample_rate,
            descriptor_rates=descriptor_rates,
            descriptor_channels=descriptor_channels,
            descriptor_bits=descriptor_bits,
            host_streams=host,
        )

    def set_sample_rate(
        self,
        rate: int | str,
        *,
        allow_unverified: bool = False,
        apply: bool = False,
        reboot: bool = False,
        local_backup_dir: str | Path | None = None,
    ) -> object:
        value = self.validate_rate(rate, allow_unverified=allow_unverified)
        if apply and value not in AUDIO_RATES:
            self.config.policy.guard(
                Permission.EXPERIMENTAL,
                f"unverified audio sample rate {value}",
            )
        return self.config.set_feature(
            "audio_sample_rate",
            value,
            apply=apply,
            reboot=reboot,
            local_backup_dir=local_backup_dir,
        )
