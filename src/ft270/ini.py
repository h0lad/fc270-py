from __future__ import annotations

import re
from dataclasses import dataclass, field

from .errors import ConfigError

_SECTION_RE = re.compile(r"^\[([^\]]+)\]\s*$")


def _clean_value(value: object) -> str:
    if isinstance(value, bool):
        return "1" if value else "0"
    text = str(value).strip()
    if "\n" in text or "\r" in text:
        raise ConfigError("configuration values must be single line")
    return text


@dataclass(slots=True)
class IniDocument:

    lines: list[str] = field(default_factory=list)

    @classmethod
    def parse(cls, text: str) -> IniDocument:
        return cls(lines=text.splitlines())

    def render(self) -> str:
        if not self.lines:
            return ""
        return "\n".join(self.lines) + "\n"

    def _section_bounds(self, section: str) -> tuple[int, int] | None:
        start: int | None = None
        for index, line in enumerate(self.lines):
            match = _SECTION_RE.match(line.strip())
            if match:
                if start is not None:
                    return start, index
                if match.group(1) == section:
                    start = index
        if start is not None:
            return start, len(self.lines)
        return None

    def has_section(self, section: str) -> bool:
        return self._section_bounds(section) is not None

    def get(self, section: str, key: str, default: str | None = None) -> str | None:
        bounds = self._section_bounds(section)
        if bounds is None:
            return default
        start, end = bounds
        for line in self.lines[start + 1:end]:
            stripped = line.strip()
            if not stripped or stripped.startswith((";", "#")):
                continue
            if "=" not in line:
                continue
            found_key, value = line.split("=", 1)
            if found_key.strip() == key:
                return value.strip()
        return default

    def set(self, section: str, key: str, value: object) -> None:
        clean = _clean_value(value)
        bounds = self._section_bounds(section)
        if bounds is None:
            if self.lines and self.lines[-1].strip():
                self.lines.append("")
            self.lines.append(f"[{section}]")
            self.lines.append(f"{key} = {clean}")
            return
        start, end = bounds
        insertion = end
        for index in range(start + 1, end):
            line = self.lines[index]
            stripped = line.strip()
            if not stripped or stripped.startswith((";", "#")):
                continue
            if "=" not in line:
                continue
            found_key, _ = line.split("=", 1)
            if found_key.strip() == key:
                self.lines[index] = f"{key} = {clean}"
                return
        insertion = end
        while insertion > start + 1 and not self.lines[insertion - 1].strip():
            insertion -= 1
        self.lines.insert(insertion, f"{key} = {clean}")

    def remove(self, section: str, key: str) -> bool:
        bounds = self._section_bounds(section)
        if bounds is None:
            return False
        start, end = bounds
        for index in range(start + 1, end):
            line = self.lines[index]
            if "=" not in line or line.strip().startswith((";", "#")):
                continue
            found_key, _ = line.split("=", 1)
            if found_key.strip() == key:
                del self.lines[index]
                return True
        return False

    def sections(self) -> dict[str, dict[str, str]]:
        result: dict[str, dict[str, str]] = {}
        current: str | None = None
        for line in self.lines:
            match = _SECTION_RE.match(line.strip())
            if match:
                current = match.group(1)
                result.setdefault(current, {})
                continue
            if current is None:
                continue
            stripped = line.strip()
            if not stripped or stripped.startswith((";", "#")) or "=" not in line:
                continue
            key, value = line.split("=", 1)
            result[current][key.strip()] = value.strip()
        return result


@dataclass(slots=True)
class KeyValueDocument:

    lines: list[str] = field(default_factory=list)

    @classmethod
    def parse(cls, text: str) -> KeyValueDocument:
        return cls(lines=text.splitlines())

    def render(self) -> str:
        if not self.lines:
            return ""
        return "\n".join(self.lines) + "\n"

    def _key_of(self, line: str) -> tuple[str, str] | None:
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", ";")) or "=" not in line:
            return None
        key, value = line.split("=", 1)
        return key.strip(), value.strip()

    def get(self, key: str, default: str | None = None) -> str | None:
        for line in self.lines:
            pair = self._key_of(line)
            if pair is not None and pair[0] == key:
                return pair[1]
        return default

    def set(self, key: str, value: object) -> None:
        clean = _clean_value(value)
        for index, line in enumerate(self.lines):
            pair = self._key_of(line)
            if pair is not None and pair[0] == key:
                self.lines[index] = f"{key}={clean}"
                return
        self.lines.append(f"{key}={clean}")

    def remove(self, key: str) -> bool:
        for index, line in enumerate(self.lines):
            pair = self._key_of(line)
            if pair is not None and pair[0] == key:
                del self.lines[index]
                return True
        return False

    def items(self) -> dict[str, str]:
        result: dict[str, str] = {}
        for line in self.lines:
            pair = self._key_of(line)
            if pair is not None:
                result[pair[0]] = pair[1]
        return result


def parse_ini_dict(text: str) -> dict[str, dict[str, str]]:
    return IniDocument.parse(text).sections()
