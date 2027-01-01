from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .errors import FC270Error, InvalidConfigError
from .files import RemoteFileSystem
from .shell import RemoteShell

MODULE_NAME_RE = re.compile(r"^[A-Za-z0-9_]+$")
DEFAULT_MODULES: tuple[str, ...] = (
    "g_webcam",
    "usb_f_uvc",
    "usb_f_uvc_s2",
    "usb_f_uac1",
    "mi_vif",
    "mi_venc",
    "mi_disp",
    "mi_ai",
    "mi_ipu",
    "mi_ao",
    "drv_ms_cus_sc8235_MIPI",
)
RUNTIME_FILES: tuple[str, ...] = (
    "/dev/vhd_autofocus_mode.dat",
    "/dev/vhd_color.dat",
    "/dev/vhd_eptz_para.dat",
    "/dev/vhd_image.dat",
    "/dev/vhd_noise_reduction.dat",
    "/dev/vhd_exposure.dat",
    "/dev/vhd_video_format.dat",
    "/dev/vhd_af_is_running.dat",
    "/dev/vhd_venc_main.dat",
    "/dev/vhd_venc_sub.dat",
    "/dev/vhd_venc_third.dat",
    "/dev/vhd_venc_fourth.dat",
    "/dev/hdmi_mode",
    "/data/eptzposition.dat",
)
SAFE_SYSTEM_FILES: dict[str, str] = {
    "usb_camera": "/proc/usb_camera",
    "ir_addr": "/data/iraddr_file",
    "udp_sockets": "/proc/net/udp",
    "mi_sys": "/proc/mi_modules/mi_sys/mi_sys0",
    "mi_vif0": "/proc/mi_modules/mi_vif/mi_vif0",
}


@dataclass(frozen=True, slots=True)
class RuntimeSnapshot:

    files: dict[str, bytes]
    modules: dict[str, dict[str, str]]
    system: dict[str, str] = field(default_factory=dict)


class RuntimeInspector:

    def __init__(self, files: RemoteFileSystem, shell: RemoteShell) -> None:
        self.files = files
        self.shell = shell

    def module_parameters(self, module: str) -> dict[str, str]:
        if not MODULE_NAME_RE.match(module):
            raise InvalidConfigError(f"invalid kernel module name {module!r}")
        command = (
            f"for p in /sys/module/{module}/parameters/*; do "
            "if [ -f \"$p\" ]; then "
            "printf '%s=%s\\n' \"${p##*/}\" \"$(cat \"$p\" 2>/dev/null)\"; "
            "fi; done"
        )
        result = self.shell.run(command, check=True)
        parameters: dict[str, str] = {}
        for line in result.stdout.splitlines():
            if "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            if key:
                parameters[key] = value.strip()
        return parameters

    def all_module_parameters(
        self,
        modules: tuple[str, ...] = DEFAULT_MODULES,
    ) -> dict[str, dict[str, str]]:
        for module in modules:
            if not MODULE_NAME_RE.match(module):
                raise InvalidConfigError(f"invalid kernel module name {module!r}")
        if not modules:
            return {}
        command = (
            "for m in " + " ".join(modules) + "; do "
            "echo \"@@MODULE $m\"; "
            "for p in /sys/module/$m/parameters/*; do "
            "if [ -f \"$p\" ]; then "
            "printf '%s=%s\\n' \"${p##*/}\" \"$(cat \"$p\" 2>/dev/null)\"; "
            "fi; done; done"
        )
        result = self.shell.run(command, check=True)
        parsed: dict[str, dict[str, str]] = {module: {} for module in modules}
        current: str | None = None
        for line in result.stdout.splitlines():
            if line.startswith("@@MODULE "):
                candidate = line[len("@@MODULE "):].strip()
                current = candidate if candidate in parsed else None
                continue
            if current is None or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            if key:
                parsed[current][key] = value.strip()
        return parsed

    def system_files(self) -> dict[str, str]:
        cases = " ".join(
            f"{name}) cat {path};;" for name, path in SAFE_SYSTEM_FILES.items()
        )
        command = (
            "for n in " + " ".join(SAFE_SYSTEM_FILES) + "; do "
            "echo \"@@FILE:$n\"; "
            f"case $n in {cases} esac; done"
        )
        result = self.shell.run(command, check=True)
        found: dict[str, str] = {}
        for chunk in result.stdout.split("@@FILE:")[1:]:
            name, separator, content = chunk.partition("\n")
            name = name.strip()
            if separator and name in SAFE_SYSTEM_FILES and content:
                found[name] = content
        return found

    def state_files(self) -> dict[str, bytes]:
        found: dict[str, bytes] = {}
        for path in RUNTIME_FILES:
            try:
                if self.files.probe(path).ok:
                    found[path] = self.files.read(path)
            except (FC270Error, OSError):
                continue
        return found

    def snapshot(
        self,
        modules: tuple[str, ...] = DEFAULT_MODULES,
    ) -> RuntimeSnapshot:
        return RuntimeSnapshot(
            files=self.state_files(),
            modules=self.all_module_parameters(modules),
            system=self.system_files(),
        )
