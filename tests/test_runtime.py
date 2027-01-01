from __future__ import annotations

import errno
from collections.abc import Callable
from types import SimpleNamespace

import pytest

from ft270.errors import FC270Error, InvalidConfigError
from ft270.runtime import (
    DEFAULT_MODULES,
    RUNTIME_FILES,
    SAFE_SYSTEM_FILES,
    RuntimeInspector,
    RuntimeSnapshot,
)


class FakeShell:
    def __init__(
        self,
        stdout: str = "",
        *,
        handler: Callable[[str], str] | None = None,
    ) -> None:
        self.stdout = stdout
        self.handler = handler
        self.calls: list[tuple[str, bool]] = []
        self.error: Exception | None = None

    def run(self, command: str, *, check: bool) -> SimpleNamespace:
        self.calls.append((command, check))
        if self.error is not None:
            raise self.error
        return SimpleNamespace(stdout=self.handler(command) if self.handler else self.stdout)


class FakeFiles:
    def __init__(
        self,
        data: dict[str, bytes] | None = None,
        *,
        fail_probe: set[str] | None = None,
        fail_read: set[str] | None = None,
    ) -> None:
        self.data = data or {}
        self.fail_probe = fail_probe or set()
        self.fail_read = fail_read or set()
        self.probed: list[str] = []
        self.read_calls: list[str] = []

    def probe(self, path: str) -> SimpleNamespace:
        self.probed.append(path)
        if path in self.fail_probe:
            raise FC270Error(f"cannot probe {path}")
        return SimpleNamespace(ok=path in self.data)

    def read(self, path: str) -> bytes:
        self.read_calls.append(path)
        if path in self.fail_read:
            raise OSError(errno.EIO, f"cannot read {path}")
        return self.data[path]


def expected_modules_command(modules: tuple[str, ...]) -> str:
    return (
        "for m in " + " ".join(modules) + "; do "
        'echo "@@MODULE $m"; '
        "for p in /sys/module/$m/parameters/*; do "
        'if [ -f "$p" ]; then '
        "printf '%s=%s\\n' \"${p##*/}\" \"$(cat \"$p\" 2>/dev/null)\"; "
        "fi; done; done"
    )


def expected_system_files_command() -> str:
    cases = " ".join(
        f"{name}) cat {path};;" for name, path in SAFE_SYSTEM_FILES.items()
    )
    return (
        "for n in " + " ".join(SAFE_SYSTEM_FILES) + "; do "
        'echo "@@FILE:$n"; '
        f"case $n in {cases} esac; done"
    )


def test_default_modules_and_safe_system_files() -> None:
    assert DEFAULT_MODULES == (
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
    assert SAFE_SYSTEM_FILES == {
        "usb_camera": "/proc/usb_camera",
        "ir_addr": "/data/iraddr_file",
        "udp_sockets": "/proc/net/udp",
        "mi_sys": "/proc/mi_modules/mi_sys/mi_sys0",
        "mi_vif0": "/proc/mi_modules/mi_vif/mi_vif0",
    }
    assert RuntimeSnapshot(files={}, modules={}).system == {}


def test_module_parameters_command_and_line_parsing() -> None:
    shell = FakeShell(
        "video=1\n"
        "no_equals\n"
        "=empty_key\n"
        "  audio  =  0  \n"
        "nested=with=equals\n"
        "\n"
    )
    inspector = RuntimeInspector(FakeFiles(), shell)
    assert inspector.module_parameters("g_webcam") == {
        "video": "1",
        "audio": "0",
        "nested": "with=equals",
    }
    assert shell.calls == [
        (
            'for p in /sys/module/g_webcam/parameters/*; do '
            'if [ -f "$p" ]; then '
            "printf '%s=%s\\n' \"${p##*/}\" \"$(cat \"$p\" 2>/dev/null)\"; "
            "fi; done",
            True,
        )
    ]
    assert inspector.module_parameters("usb_f_uvc") == {
        "video": "1",
        "audio": "0",
        "nested": "with=equals",
    }
    assert "usb_f_uvc" in shell.calls[-1][0]


@pytest.mark.parametrize(
    "module",
    ["", "g-webcam", "a/b", "../x", "mod;rm", "name\n!"],
)
def test_module_parameters_rejects_invalid_names(module: str) -> None:
    shell = FakeShell()
    inspector = RuntimeInspector(FakeFiles(), shell)
    with pytest.raises(InvalidConfigError, match="invalid kernel module name"):
        inspector.module_parameters(module)
    assert shell.calls == []


def test_all_module_parameters_command_and_line_parsing() -> None:
    shell = FakeShell(
        "noise before marker\n"
        "@@MODULE g_webcam\n"
        "video=1\n"
        "no_equals\n"
        "=empty_key\n"
        "  audio  =  0  \n"
        "nested=with=equals\n"
        "@@MODULE unknown_module\n"
        "ignored=value\n"
        "@@MODULE usb_f_uvc\n"
        "streams=2\n"
    )
    inspector = RuntimeInspector(FakeFiles(), shell)
    assert inspector.all_module_parameters(("g_webcam", "usb_f_uvc")) == {
        "g_webcam": {"video": "1", "audio": "0", "nested": "with=equals"},
        "usb_f_uvc": {"streams": "2"},
    }
    assert shell.calls == [
        (expected_modules_command(("g_webcam", "usb_f_uvc")), True)
    ]


@pytest.mark.parametrize("module", ["", "g-webcam", "a/b", "../x", "mod;rm"])
def test_all_module_parameters_rejects_invalid_names(module: str) -> None:
    shell = FakeShell()
    inspector = RuntimeInspector(FakeFiles(), shell)
    with pytest.raises(InvalidConfigError, match="invalid kernel module name"):
        inspector.all_module_parameters(("g_webcam", module))
    assert shell.calls == []


def test_all_module_parameters_empty_modules_skips_shell() -> None:
    shell = FakeShell()
    inspector = RuntimeInspector(FakeFiles(), shell)
    assert inspector.all_module_parameters(()) == {}
    assert shell.calls == []


def test_system_files_command_and_chunk_parsing() -> None:
    shell = FakeShell(
        "leading garbage\n"
        "@@FILE:usb_camera\n"
        "camera ok\n"
        "@@FILE:ir_addr\n"
        "@@FILE:unknown\n"
        "ignored content\n"
        "@@FILE:udp_sockets\n"
        "udp line 1\n"
        "udp line 2\n"
        "@@FILE:mi_sys"
    )
    inspector = RuntimeInspector(FakeFiles(), shell)
    assert inspector.system_files() == {
        "usb_camera": "camera ok\n",
        "udp_sockets": "udp line 1\nudp line 2\n",
    }
    assert shell.calls == [(expected_system_files_command(), True)]


def test_state_files_reads_existing_and_skips_missing_and_errors() -> None:
    existing = RUNTIME_FILES[0]
    probe_error = RUNTIME_FILES[1]
    read_error = RUNTIME_FILES[2]
    files = FakeFiles(
        data={existing: b"payload", read_error: b"never", "/ignored": b"ignored"},
        fail_probe={probe_error},
        fail_read={read_error},
    )
    inspector = RuntimeInspector(files, FakeShell())
    assert inspector.state_files() == {existing: b"payload"}
    assert files.probed == list(RUNTIME_FILES)
    assert files.read_calls == [existing, read_error]


def test_snapshot_default_and_custom_modules() -> None:
    def handler(command: str) -> str:
        if command.startswith("for m in "):
            names = command[len("for m in "):].split("; do ", 1)[0].split()
            return "".join(f"@@MODULE {name}\nparam=7\n" for name in names)
        if command == expected_system_files_command():
            return "@@FILE:usb_camera\ncamera online\n"
        raise AssertionError(command)

    shell = FakeShell(handler=handler)
    files = FakeFiles(data={RUNTIME_FILES[0]: b"abc"})
    inspector = RuntimeInspector(files, shell)

    snapshot = inspector.snapshot()
    assert isinstance(snapshot, RuntimeSnapshot)
    assert snapshot.files == {RUNTIME_FILES[0]: b"abc"}
    assert set(snapshot.modules) == set(DEFAULT_MODULES)
    assert all(values == {"param": "7"} for values in snapshot.modules.values())
    assert snapshot.system == {"usb_camera": "camera online\n"}
    assert shell.calls == [
        (expected_modules_command(DEFAULT_MODULES), True),
        (expected_system_files_command(), True),
    ]

    shell.calls.clear()
    custom = ("g_webcam", "usb_f_uvc")
    result = inspector.snapshot(modules=custom)
    assert set(result.modules) == set(custom)
    assert result.system == {"usb_camera": "camera online\n"}
    assert shell.calls == [
        (expected_modules_command(custom), True),
        (expected_system_files_command(), True),
    ]
