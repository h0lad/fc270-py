from __future__ import annotations

import runpy
from pathlib import Path
from types import SimpleNamespace

import pytest

import ft270.cli as cli
import ft270.cli as cli_module
from ft270.config import ApplyResult, ConfigPlan, RestorePlan
from ft270.errors import FC270Error, InvalidConfigError, ReadOnlyModeError
from ft270.menu import MENU_ACTION_NAMES
from ft270.proxy import (
    HELPER_REMOTE_PATH,
    ProxyHelperStatus,
    ProxyMapping,
    UdpReply,
)
from ft270.raw_vif import RawDumpResult, VifInfo
from ft270.safety import SafetyPolicy
from ft270.uvc import XuControlInfo


class FakeConfig:
    def __init__(self) -> None:
        self.set_result: object = ConfigPlan({}, {}, {}, frozenset())
        self.set_calls: list[tuple[object, ...]] = []
        self.plan_calls: list[dict[str, object]] = []
        self.restore_calls: list[bool] = []
        self.status_calls = 0

    def read_status(self) -> SimpleNamespace:
        self.status_calls += 1
        return SimpleNamespace(values={"beta": "2", "alpha": "1"})

    def plan(self, changes: dict[str, object]) -> SimpleNamespace:
        self.plan_calls.append(changes)
        return SimpleNamespace(summary=lambda: f"plan:{changes}")

    def plan_restore(self) -> RestorePlan:
        return RestorePlan(sources=("s1",), targets=("t1",))

    def restore_backup(self, *, reboot: bool = False) -> RestorePlan:
        self.restore_calls.append(reboot)
        return RestorePlan(sources=("s1",), targets=("t1",))

    def set_feature(
        self,
        name: str,
        value: object,
        *,
        apply: bool = False,
        reboot: bool = False,
        local_backup_dir: object | None = None,
    ) -> object:
        self.set_calls.append((name, value, apply, reboot, local_backup_dir))
        return self.set_result


class FakeFiles:
    def __init__(self) -> None:
        self.read_calls: list[tuple[str, dict[str, object]]] = []
        self.dump_calls: list[tuple[str, object]] = []
        self.dump_paths: tuple[str, ...] = ("/tmp/mtd0.bin", "/tmp/mtd1.bin")
        self.read_data = b"hello\xff"

    def read(self, path: str, **kwargs: object) -> bytes:
        self.read_calls.append((path, kwargs))
        return self.read_data

    def dump_mtd(self, output_dir: str, *, max_size: int | None) -> tuple[str, ...]:
        self.dump_calls.append((output_dir, max_size))
        return self.dump_paths


class FakeShell:
    def __init__(self) -> None:
        self.results: list[SimpleNamespace] = []
        self.run_calls: list[str] = []
        self.interactive_result = 4
        self.interactive_args: list[object] = []

    def run(self, command: str) -> SimpleNamespace:
        self.run_calls.append(command)
        return self.results.pop(0)

    def interactive(self, *, input_fn: object) -> int:
        self.interactive_args.append(input_fn)
        return self.interactive_result


class FakeVif:
    def __init__(self) -> None:
        self.info_text = "VIF info\n"
        self.paths: tuple[str, ...] = ("/tmp/a.raw", "/tmp/b.raw")
        self.clean_result = True
        self.clean_calls = 0
        self.dump_calls: list[dict[str, object]] = []
        self.dump_result = RawDumpResult(
            camera_path="/tmp/a.raw",
            size=123,
            md5="abc",
            output_path=Path("/tmp/out.raw"),
            data=b"data",
        )

    def info(self) -> VifInfo:
        return VifInfo(
            text=self.info_text,
            fields={},
            bayer_id=None,
            hdr_type=None,
            width=None,
            height=None,
        )

    def list_dumps(self) -> tuple[str, ...]:
        return self.paths

    def clean_latest(self) -> bool:
        self.clean_calls += 1
        return self.clean_result

    def dump(self, output: object | None, **kwargs: object) -> RawDumpResult:
        call = {"output": output, **kwargs}
        self.dump_calls.append(call)
        return self.dump_result


class FakeAudio:
    def __init__(self) -> None:
        self.set_result: object = ConfigPlan({}, {}, {}, frozenset())
        self.set_calls: list[tuple[object, ...]] = []
        self.state_calls = 0

    def state(
        self,
        *,
        descriptor_rates: tuple[int, ...] = (),
        descriptor_channels: int | None = None,
        descriptor_bits: int | None = None,
    ) -> SimpleNamespace:
        self.state_calls += 1
        return SimpleNamespace(
            configured_rate="16000",
            descriptor_rates=descriptor_rates,
            descriptor_channels=descriptor_channels,
            descriptor_bits=descriptor_bits,
        )

    def set_sample_rate(
        self,
        rate: str,
        *,
        allow_unverified: bool,
        apply: bool,
        reboot: bool,
        local_backup_dir: object | None,
    ) -> object:
        self.set_calls.append(
            (rate, allow_unverified, apply, reboot, local_backup_dir)
        )
        return self.set_result


class FakeUvc:
    def __init__(self) -> None:
        self.query_calls: list[tuple[object, ...]] = []
        self.set_calls: list[tuple[object, ...]] = []
        self.discover_calls: list[dict[str, object]] = []
        self.probe_result: tuple[XuControlInfo, ...] = ()
        self.query_result = SimpleNamespace(data=b"\x01\xab")
        self.set_result = 2

    def discover_xus(
        self,
        *,
        unit_ids: tuple[int, ...] | None = None,
        max_size: int = 64,
    ) -> tuple[XuControlInfo, ...]:
        self.discover_calls.append({"unit_ids": unit_ids, "max_size": max_size})
        return self.probe_result

    def query_named(
        self,
        query: str,
        unit: int,
        selector: int,
        size: int,
    ) -> SimpleNamespace:
        self.query_calls.append((query, unit, selector, size))
        return self.query_result

    def set_cur(self, unit: int, selector: int, payload: bytes) -> int:
        self.set_calls.append((unit, selector, payload))
        return self.set_result


class FakeMenu:
    def __init__(self, raw: int = 0) -> None:
        self.raw = raw
        self.status_calls = 0
        self.press_calls: list[tuple[str, int]] = []
        self.error: Exception | None = None

    def status(self) -> SimpleNamespace:
        self.status_calls += 1
        if self.error is not None:
            raise self.error
        return SimpleNamespace(raw=self.raw, is_open=self.raw != 0)

    def press(self, action: str, value: int = 1) -> SimpleNamespace:
        self.press_calls.append((action, value))
        if self.error is not None:
            raise self.error
        self.raw = value
        return SimpleNamespace(raw=self.raw, is_open=self.raw != 0)


class FakeRuntime:
    def __init__(self) -> None:
        self.modules = {
            "g_webcam": {"video": "1", "audio": "0"},
            "usb_f_uvc": {"streams": "2"},
        }
        self.all_modules: dict[str, dict[str, str]] = {
            "usb_f_uvc": {"streams": "2"},
            "g_webcam": {"video": "1", "audio": "0"},
        }
        self.system: dict[str, str] = {
            "mi_sys": "sys without newline",
            "usb_camera": "camera online\n",
        }
        self.module_calls: list[str] = []
        self.all_calls: list[tuple[str, ...]] = []
        self.system_calls = 0
        self.files = {"/dev/vhd_color.dat": b"abc"}

    def module_parameters(self, module: str) -> dict[str, str]:
        self.module_calls.append(module)
        return self.modules.get(module, {})

    def all_module_parameters(
        self, modules: tuple[str, ...]
    ) -> dict[str, dict[str, str]]:
        self.all_calls.append(modules)
        return self.all_modules

    def system_files(self) -> dict[str, str]:
        self.system_calls += 1
        return self.system

    def state_files(self) -> dict[str, bytes]:
        return self.files


class FakeProxy:
    def __init__(self) -> None:
        self.install_result = True
        self.status_result = ProxyHelperStatus(
            remote_path=HELPER_REMOTE_PATH,
            local_md5="abcdef",
            remote_md5="abcdef",
            installed=True,
        )
        self.remove_result = True
        self.reply: UdpReply | None = UdpReply(source_port=7000, data=b"\x01\xab")
        self.install_calls = 0
        self.status_calls = 0
        self.remove_calls = 0
        self.request_calls: list[tuple[object, ...]] = []
        self.error: Exception | None = None

    def install(self) -> bool:
        self.install_calls += 1
        if self.error is not None:
            raise self.error
        return self.install_result

    def status(self) -> ProxyHelperStatus:
        self.status_calls += 1
        if self.error is not None:
            raise self.error
        return self.status_result

    def remove(self) -> bool:
        self.remove_calls += 1
        if self.error is not None:
            raise self.error
        return self.remove_result

    def request(
        self,
        camera_port: int,
        payload: bytes,
        *,
        bind_port: int = 0,
        timeout_ms: int = 500,
    ) -> UdpReply | None:
        self.request_calls.append((camera_port, payload, bind_port, timeout_ms))
        if self.error is not None:
            raise self.error
        return self.reply


class FakeProxyServer:
    instances: list[tuple[object, object, dict[str, object]]] = []
    interrupt = False
    handled = 3

    def __init__(self, tunnel: object, mappings: object, **kwargs: object) -> None:
        self.tunnel = tunnel
        self.mappings = tuple(mappings)
        self.options = kwargs
        self.handled = 0
        FakeProxyServer.instances.append((tunnel, self.mappings, kwargs))

    def serve_forever(self) -> int:
        if FakeProxyServer.interrupt:
            self.handled = 2
            raise KeyboardInterrupt
        return FakeProxyServer.handled


class FakeClient:
    def __init__(self) -> None:
        self.config = FakeConfig()
        self.runtime = FakeRuntime()
        self.files = FakeFiles()
        self.shell = FakeShell()
        self.vif = FakeVif()
        self.audio = FakeAudio()
        self.uvc = FakeUvc()
        self.menu = FakeMenu()
        self.proxy = FakeProxy()
        self.write_calls: list[tuple[str, object]] = []
        self.read_calls: list[tuple[str, dict[str, object]]] = []
        self.read_data = b"hello\xff"
        self.closed = 0
        self.version_text = "1.2.3"
        self.descriptor = SimpleNamespace(
            bcd_uvc=0x150,
            total_length=100,
            audio_channels=2,
            audio_bits=16,
            audio_rates=(16000, 48000),
            format_names=lambda: ("H265", "YUY2"),
            interfaces=(
                SimpleNamespace(
                    number=0,
                    alternate=0,
                    class_code=0x0E,
                    subclass=1,
                    num_endpoints=1,
                ),
                SimpleNamespace(
                    number=0,
                    alternate=1,
                    class_code=0x0E,
                    subclass=1,
                    num_endpoints=0,
                ),
            ),
            xus=(
                SimpleNamespace(unit_id=12, guid="{GUID}", num_controls=7),
            ),
        )
        self.device = SimpleNamespace(
            id_vendor=0x2E7E,
            id_product=0x0877,
            bcd_usb_text="2.10",
            bcd_device_text="144.37",
            num_configurations=1,
        )
        self.layout = SimpleNamespace(max_length=64, report_ids_used=True)

    def version(self) -> str:
        return self.version_text

    def device_descriptor(self) -> SimpleNamespace:
        return self.device

    def descriptors(self) -> SimpleNamespace:
        return self.descriptor

    def hid_report_layout(self) -> SimpleNamespace:
        return self.layout

    def read_file(self, path: str, **kwargs: object) -> bytes:
        self.read_calls.append((path, kwargs))
        return self.read_data

    def write_file(self, path: str, data: object) -> str:
        self.write_calls.append((path, data))
        return path

    def close(self) -> None:
        self.closed += 1


def make_plan_result(
    *,
    local_backup: str | None = None,
    rebooted: bool = False,
) -> ApplyResult:
    plan = ConfigPlan(
        changes={"h265": "1"},
        expected={},
        projected={},
        requires=frozenset(),
    )
    return ApplyResult(
        plan=plan,
        applied=True,
        verified=True,
        rebooted=rebooted,
        camera_backup=("ucam", "data", "sysconfig"),
        local_backup=local_backup,
    )


def test_build_parser_accepts_all_commands_and_options() -> None:
    parser = cli.build_parser()
    args = parser.parse_args(
        [
            "--vid",
            "0x2e7e",
            "--pid",
            "0x0877",
            "--allow-writes",
            "--allow-shell",
            "--allow-reboot",
            "--allow-experimental",
            "--allow-dangerous",
            "--allow-network",
            "--yes",
            "write",
            "/data/x",
            "hello",
        ]
    )
    assert args.vid == 0x2E7E
    assert args.pid == 0x0877
    assert args.allow_writes is True
    assert args.allow_shell is True
    assert args.allow_reboot is True
    assert args.allow_experimental is True
    assert args.allow_dangerous is True
    assert args.allow_network is True
    assert args.yes is True
    assert args.command == "write"
    assert args.path == "/data/x"
    assert args.data == "hello"

    commands = [
        ["info"],
        ["version"],
        ["status"],
        ["features"],
        ["read", "/data/a", "-o", "/tmp/out"],
        ["config", "status"],
        ["config", "plan", "h265", "1"],
        ["config", "set", "h265", "1", "--apply", "--reboot", "--backup-dir", "/tmp/b"],
        ["config", "restore", "--apply", "--reboot"],
        ["raw-vif"],
        [
            "raw-vif",
            "--info",
            "--list",
            "--dump",
            "--clean",
            "--dev",
            "1",
            "--port",
            "2",
            "--chunk-size",
            "1024",
            "--wait",
            "0.5",
            "--keep",
            "--no-md5-check",
            "-o",
            "/tmp/raw",
        ],
        ["audio", "state"],
        ["proxy", "install"],
        ["proxy", "status"],
        [
            "proxy",
            "request",
            "--port",
            "6789",
            "--bind-port",
            "7000",
            "--timeout",
            "250",
            "--hex",
            "aabb",
        ],
        ["proxy", "request", "--port", "6789", "--text", "hello"],
        [
            "proxy",
            "serve",
            "--listen",
            "127.0.0.1",
            "--timeout",
            "300",
            "--map",
            "9000:11888",
            "--map",
            "9001:6789:7000",
        ],
        ["menu", "status"],
        ["menu", "open"],
        ["menu", "close", "--value", "0"],
        ["runtime", "files"],
        ["runtime", "modules"],
        ["runtime", "modules", "g_webcam"],
        ["runtime", "system"],
        ["shell"],
        ["shell", "cat", "/proc/mtd"],
        ["audio", "set-rate", "48000", "--allow-unverified", "--apply", "--reboot", "--backup-dir", "/tmp/b"],
        ["xu", "list"],
        ["xu", "probe"],
        ["xu", "probe", "12"],
        ["xu", "probe", "12", "--probe-size", "8"],
        ["xu", "get", "12", "2", "--size", "4", "--query", "get_max"],
        ["xu", "set", "12", "2", "aabb"],
        ["dump-mtd", "-o", "/tmp/mtd", "--max-size", "10"],
    ]
    for argv in commands:
        parsed = parser.parse_args(argv)
        assert parsed.command == argv[0]

    probe_defaults = parser.parse_args(["xu", "probe"])
    assert probe_defaults.unit is None
    assert probe_defaults.probe_size == 64
    probe_explicit = parser.parse_args(["xu", "probe", "12", "--probe-size", "8"])
    assert probe_explicit.unit == 12
    assert probe_explicit.probe_size == 8

    menu_status = parser.parse_args(["menu", "status"])
    assert menu_status.action == "status"
    assert menu_status.value == 1
    menu_press = parser.parse_args(["menu", "open_close", "--value", "0"])
    assert menu_press.action == "open_close"
    assert menu_press.value == 0
    for action in MENU_ACTION_NAMES:
        assert parser.parse_args(["menu", action]).action == action

    proxy_defaults = parser.parse_args(["proxy", "status"])
    assert proxy_defaults.port is None
    assert proxy_defaults.bind_port == 0
    assert proxy_defaults.timeout == 500
    assert proxy_defaults.hex is None
    assert proxy_defaults.text is None
    assert proxy_defaults.listen == "127.0.0.1"
    assert proxy_defaults.map == []
    proxy_serve = parser.parse_args(
        [
            "proxy",
            "serve",
            "--listen",
            "0.0.0.0",
            "--timeout",
            "100",
            "--map",
            "9000:11888",
            "--map",
            "9001:6789:7000",
        ]
    )
    assert proxy_serve.listen == "0.0.0.0"
    assert proxy_serve.timeout == 100
    assert proxy_serve.map == ["9000:11888", "9001:6789:7000"]
    with pytest.raises(SystemExit):
        parser.parse_args(["proxy", "bogus"])


def test_policy_from_args_flags_and_confirmation() -> None:
    parser = cli.build_parser()
    args = parser.parse_args(["--allow-writes", "--allow-shell", "--yes", "info"])
    policy = cli.policy_from_args(args)
    assert isinstance(policy, SafetyPolicy)
    assert policy.allow_config_writes is True
    assert policy.allow_shell is True
    assert policy.require_confirmation is True
    assert policy.confirm is not None
    assert policy.confirm("prompt") is True

    plain = cli.policy_from_args(parser.parse_args(["info"]))
    assert plain.confirm is None
    assert plain.allow_shell is False
    assert plain.allow_reboot is False


def test_features_command_does_not_open_client(capsys: pytest.CaptureFixture[str]) -> None:
    opened: list[object] = []

    def factory(**kwargs: object) -> object:
        opened.append(kwargs)
        raise AssertionError("factory must not be called")

    code = cli.main(["features"], client_factory=factory)
    out = capsys.readouterr().out
    assert code == 0
    assert opened == []
    assert "Registered features:" in out
    assert "Hidden features:" in out
    assert "Dangerous features:" in out
    assert "Extension units:" in out
    assert "Hidden XU controls:" in out


def test_dispatch_features_command_returns_zero(
    capsys: pytest.CaptureFixture[str],
) -> None:
    args = cli.build_parser().parse_args(["features"])
    assert cli.dispatch(args, FakeClient()) == 0
    assert "Registered features:" in capsys.readouterr().out


def test_command_info_outputs_descriptor_data(
    capsys: pytest.CaptureFixture[str],
) -> None:
    client = FakeClient()
    code = cli.dispatch(cli.build_parser().parse_args(["info"]), client)
    out = capsys.readouterr().out
    assert code == 0
    assert "device 2e7e:0877 bcdUSB 2.10" in out
    assert "bcdDevice 144.37 configurations 1" in out
    assert "bcdUVC 336 total length 100" in out
    assert "audio channels 2 bits 16 rates [16000, 48000]" in out
    assert "formats H265, YUY2" in out
    assert "interface 0 class 0x0e subclass 0x01 endpoints 1" in out
    assert "interface 0 class 0x0e subclass 0x01 endpoints 0" not in out
    assert "XU unit 12 {GUID} controls 7" in out
    assert "HID report length 64 report ids True" in out


def test_command_info_handles_no_interfaces_or_xus(
    capsys: pytest.CaptureFixture[str],
) -> None:
    client = FakeClient()
    client.descriptor.interfaces = ()
    client.descriptor.xus = ()
    client.descriptor.format_names = lambda: ()
    args = cli.build_parser().parse_args(["info"])
    assert cli.dispatch(args, client) == 0
    assert "formats \n" in capsys.readouterr().out


def test_version_status_read_write_commands(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    parser = cli.build_parser()
    client = FakeClient()
    assert cli.dispatch(parser.parse_args(["version"]), client) == 0
    assert capsys.readouterr().out == "1.2.3\n"

    assert cli.dispatch(parser.parse_args(["status"]), client) == 0
    out = capsys.readouterr().out
    assert out == "alpha = 1\nbeta = 2\n"

    output = tmp_path / "read.bin"
    read_args = parser.parse_args(["read", "/data/a", "-o", str(output)])
    assert cli.dispatch(read_args, client) == 0
    assert output.read_bytes() == b"hello\xff"
    assert capsys.readouterr().out == "wrote 6 bytes to " + str(output) + "\n"

    read_args = parser.parse_args(["read", "/data/a"])
    assert cli.dispatch(read_args, client) == 0
    assert capsys.readouterr().out == "hello\ufffd"
    assert client.read_calls[-1] == ("/data/a", {})

    write_args = parser.parse_args(["write", "/data/w", "héllo"])
    assert cli.dispatch(write_args, client) == 0
    assert capsys.readouterr().out == "wrote 6 bytes to /data/w\n"
    assert client.write_calls == [("/data/w", "héllo")]


def test_shell_command_non_interactive_output_variants(
    capsys: pytest.CaptureFixture[str],
) -> None:
    client = FakeClient()
    client.shell.results = [
        SimpleNamespace(stdout="out\n", stderr="err", exit_code=0),
        SimpleNamespace(stdout="out2", stderr="err2\n", exit_code=3),
        SimpleNamespace(stdout="", stderr="", exit_code=5),
    ]
    args = SimpleNamespace(shell_command=["ls", "-l"])
    assert cli._command_shell(client, args, input) == 0
    assert client.shell.run_calls[-1] == "ls -l"
    assert capsys.readouterr().out == "out\nerr\n"

    assert cli._command_shell(client, args, input) == 3
    assert capsys.readouterr().out == "out2\nerr2\n"

    assert cli._command_shell(client, args, input) == 5
    assert capsys.readouterr().out == ""


def test_shell_command_interactive(
    capsys: pytest.CaptureFixture[str],
) -> None:
    client = FakeClient()
    args = SimpleNamespace(shell_command=[])
    seen: list[object] = []

    def fake_input(prompt: str) -> str:
        seen.append(prompt)
        return "exit"

    assert cli._command_shell(client, args, fake_input) == 4
    assert client.shell.interactive_args == [fake_input]
    assert seen == []
    assert capsys.readouterr().out == ""


def test_dispatch_shell_delegates_to_command_shell(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[object] = []

    def fake_shell(client: object, args: object, input_fn: object) -> int:
        calls.append((client, args, input_fn))
        return 9

    monkeypatch.setattr(cli, "_command_shell", fake_shell)
    client = FakeClient()
    args = SimpleNamespace(command="shell")
    assert cli.dispatch(args, client, input_fn=len) == 9
    assert calls == [(client, args, len)]


def test_shell_positional_command_dispatch(
    capsys: pytest.CaptureFixture[str],
) -> None:
    parser = cli.build_parser()
    client = FakeClient()
    client.shell.results = [SimpleNamespace(stdout="ok\n", stderr="", exit_code=0)]
    assert cli.dispatch(parser.parse_args(["shell", "cat", "/proc/mtd"]), client) == 0
    assert client.shell.run_calls == ["cat /proc/mtd"]
    assert capsys.readouterr().out == "ok\n"

    args = parser.parse_args(["shell"])
    assert cli.dispatch(args, client, input_fn=lambda prompt: "exit") == 4
    assert len(client.shell.interactive_args) == 1


def test_config_status_plan_set_and_restore(
    capsys: pytest.CaptureFixture[str],
) -> None:
    parser = cli.build_parser()
    client = FakeClient()
    assert cli.dispatch(parser.parse_args(["config", "status"]), client) == 0
    assert capsys.readouterr().out == "alpha = 1\nbeta = 2\n"

    assert cli.dispatch(
        parser.parse_args(["config", "plan", "h265", "1"]), client
    ) == 0
    out = capsys.readouterr().out
    assert out == "plan:{'h265': '1'}\n"
    assert client.config.plan_calls == [{"h265": "1"}]

    client.config.set_result = ConfigPlan(
        changes={"h265": "1"}, expected={}, projected={}, requires=frozenset()
    )
    assert cli.dispatch(
        parser.parse_args(["config", "set", "h265", "1"]), client
    ) == 0
    out = capsys.readouterr().out
    assert out.startswith("h265 -> 1\n")
    assert "dry run only. Add --apply to write settings.\n" in out
    assert client.config.set_calls[-1] == ("h265", "1", False, False, None)

    client.config.set_result = make_plan_result(local_backup=None)
    assert cli.dispatch(
        parser.parse_args(
            [
                "config",
                "set",
                "h265",
                "1",
                "--apply",
                "--reboot",
                "--backup-dir",
                "/tmp/bak",
            ]
        ),
        client,
    ) == 0
    out = capsys.readouterr().out
    assert out == (
        "applied=True verified=True rebooted=False\n"
        "camera backups: ucam, data, sysconfig\n"
    )
    assert client.config.set_calls[-1] == ("h265", "1", True, True, "/tmp/bak")

    client.config.set_result = ConfigPlan(
        changes={"h265": "1"}, expected={}, projected={}, requires=frozenset()
    )
    assert cli.dispatch(
        parser.parse_args(["config", "set", "h265", "1", "--apply"]), client
    ) == 0
    out = capsys.readouterr().out
    assert out == "h265 -> 1\n"
    assert "dry run only" not in out

    assert cli.dispatch(parser.parse_args(["config", "restore"]), client) == 0
    assert capsys.readouterr().out == "s1 -> t1\n"
    assert client.config.restore_calls == []

    assert cli.dispatch(
        parser.parse_args(["config", "restore", "--apply", "--reboot"]), client
    ) == 0
    assert capsys.readouterr().out == "restore complete\n"
    assert client.config.restore_calls == [True]


@pytest.mark.parametrize(
    "argv",
    [
        ["config", "set"],
        ["config", "set", "h265"],
        ["config", "plan"],
        ["config", "plan", "h265"],
    ],
)
def test_config_missing_name_or_value_errors(
    argv: list[str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    parser = cli.build_parser()
    args = parser.parse_args(argv)
    with pytest.raises(FC270Error, match="requires NAME VALUE"):
        cli.dispatch(args, FakeClient())


def test_print_plan_with_local_backup_and_config_plan(
    capsys: pytest.CaptureFixture[str],
) -> None:
    result = make_plan_result(local_backup="/tmp/backup", rebooted=True)
    cli._print_plan(result)
    out = capsys.readouterr().out
    assert out == (
        "applied=True verified=True rebooted=True\n"
        "local backup: /tmp/backup\n"
        "camera backups: ucam, data, sysconfig\n"
    )
    plan = ConfigPlan(
        changes={"h265": "1"},
        expected={},
        projected={},
        requires=frozenset(),
    )
    cli._print_plan(plan)
    assert capsys.readouterr().out == "h265 -> 1\n"


def test_raw_vif_info_default_and_explicit(
    capsys: pytest.CaptureFixture[str],
) -> None:
    parser = cli.build_parser()
    client = FakeClient()
    client.vif.info_text = "line1\n"
    assert cli.dispatch(parser.parse_args(["raw-vif"]), client) == 0
    assert capsys.readouterr().out == "line1\n"

    client.vif.info_text = "line2"
    assert cli.dispatch(parser.parse_args(["raw-vif", "--info"]), client) == 0
    assert capsys.readouterr().out == "line2\n"

    client.vif.info_text = "line3\n"
    args = parser.parse_args(["raw-vif", "--list"])
    assert cli.dispatch(args, client) == 0
    assert capsys.readouterr().out == "/tmp/a.raw\n/tmp/b.raw\n"


def test_raw_vif_clean_and_dump_options(
    capsys: pytest.CaptureFixture[str],
) -> None:
    parser = cli.build_parser()
    client = FakeClient()
    args = parser.parse_args(["raw-vif", "--clean"])
    assert cli.dispatch(args, client) == 0
    assert capsys.readouterr().out == "removed=True\n"
    assert client.vif.clean_calls == 1

    client.vif.clean_result = False
    args = parser.parse_args(["raw-vif", "--clean"])
    assert cli.dispatch(args, client) == 0
    assert capsys.readouterr().out == "removed=False\n"

    args = parser.parse_args(
        [
            "raw-vif",
            "--dump",
            "--dev",
            "1",
            "--port",
            "2",
            "--chunk-size",
            "4096",
            "--wait",
            "0.25",
            "--keep",
            "--no-md5-check",
            "-o",
            "/tmp/out.raw",
        ]
    )
    assert cli.dispatch(args, client) == 0
    out = capsys.readouterr().out
    assert out == (
        "dumped 123 bytes from /tmp/a.raw "
        "md5=abc output=/tmp/out.raw\n"
    )
    assert client.vif.dump_calls[-1] == {
        "output": "/tmp/out.raw",
        "dev": 1,
        "port": 2,
        "wait": 0.25,
        "chunk_size": 4096,
        "keep": True,
        "verify_md5": False,
    }

    args = parser.parse_args(["raw-vif", "--dump"])
    assert cli.dispatch(args, client) == 0
    capsys.readouterr()
    assert client.vif.dump_calls[-1]["verify_md5"] is True
    assert client.vif.dump_calls[-1]["output"] is None


def test_audio_state_set_rate_errors_and_results(
    capsys: pytest.CaptureFixture[str],
) -> None:
    parser = cli.build_parser()
    client = FakeClient()
    assert cli.dispatch(parser.parse_args(["audio", "state"]), client) == 0
    assert capsys.readouterr().out == (
        "configured rate: 16000\n"
        "descriptor rates: [16000, 48000]\n"
        "descriptor channels: 2 bits: 16\n"
    )

    client.audio.set_result = ConfigPlan(
        changes={"audio_sample_rate": "48000"},
        expected={},
        projected={},
        requires=frozenset(),
    )
    args = parser.parse_args(["audio", "set-rate", "48000"])
    assert cli.dispatch(args, client) == 0
    out = capsys.readouterr().out
    assert "audio_sample_rate -> 48000\n" in out
    assert "dry run only. Add --apply to write settings.\n" in out
    assert client.audio.set_calls[-1] == ("48000", False, False, False, None)

    client.audio.set_result = make_plan_result(local_backup=None)
    args = parser.parse_args(
        [
            "audio",
            "set-rate",
            "48000",
            "--allow-unverified",
            "--apply",
            "--reboot",
            "--backup-dir",
            "/tmp/aud",
        ]
    )
    assert cli.dispatch(args, client) == 0
    out = capsys.readouterr().out
    assert "applied=True verified=True rebooted=False\n" in out
    assert client.audio.set_calls[-1] == (
        "48000",
        True,
        True,
        True,
        "/tmp/aud",
    )

    client.audio.set_result = ConfigPlan(
        changes={"audio_sample_rate": "48000"},
        expected={},
        projected={},
        requires=frozenset(),
    )
    args = parser.parse_args(["audio", "set-rate", "48000", "--apply"])
    assert cli.dispatch(args, client) == 0
    out = capsys.readouterr().out
    assert out == "audio_sample_rate -> 48000\n"
    assert "dry run only" not in out

    with pytest.raises(FC270Error, match="requires RATE"):
        cli.dispatch(parser.parse_args(["audio", "set-rate"]), client)


def test_xu_list_get_set_and_errors(
    capsys: pytest.CaptureFixture[str],
) -> None:
    parser = cli.build_parser()
    client = FakeClient()
    assert cli.dispatch(parser.parse_args(["xu", "list"]), client) == 0
    assert capsys.readouterr().out == "unit 12 {GUID} controls=7\n"

    args = parser.parse_args(
        ["xu", "get", "12", "2", "--size", "4", "--query", "get_max"]
    )
    assert cli.dispatch(args, client) == 0
    assert capsys.readouterr().out == "01ab\n"
    assert client.uvc.query_calls == [("get_max", 12, 2, 4)]

    args = parser.parse_args(["xu", "set", "12", "2", "aabb"])
    assert cli.dispatch(args, client) == 0
    assert capsys.readouterr().out == "wrote 2 bytes\n"
    assert client.uvc.set_calls == [(12, 2, b"\xaa\xbb")]

    with pytest.raises(FC270Error, match="require UNIT SELECTOR"):
        cli.dispatch(parser.parse_args(["xu", "get"]), client)
    with pytest.raises(FC270Error, match="require UNIT SELECTOR"):
        cli.dispatch(parser.parse_args(["xu", "get", "12"]), client)
    with pytest.raises(FC270Error, match="require UNIT SELECTOR"):
        cli.dispatch(parser.parse_args(["xu", "set", "12"]), client)
    with pytest.raises(FC270Error, match="requires UNIT SELECTOR HEX"):
        cli.dispatch(parser.parse_args(["xu", "set", "12", "2"]), client)


def test_runtime_modules_system_and_files_dispatch(
    capsys: pytest.CaptureFixture[str],
) -> None:
    parser = cli.build_parser()
    client = FakeClient()
    from ft270.runtime import DEFAULT_MODULES

    assert cli.dispatch(parser.parse_args(["runtime", "modules"]), client) == 0
    assert capsys.readouterr().out == (
        "g_webcam.audio=0\ng_webcam.video=1\nusb_f_uvc.streams=2\n"
    )
    assert client.runtime.all_calls == [DEFAULT_MODULES]
    assert client.runtime.module_calls == []

    assert cli.dispatch(
        parser.parse_args(["runtime", "modules", "usb_f_uvc"]), client
    ) == 0
    assert capsys.readouterr().out == "usb_f_uvc.streams=2\n"
    assert client.runtime.module_calls == ["usb_f_uvc"]
    assert client.runtime.all_calls == [DEFAULT_MODULES]

    assert cli.dispatch(parser.parse_args(["runtime", "system"]), client) == 0
    assert capsys.readouterr().out == (
        "=== mi_sys\nsys without newline\n"
        "=== usb_camera\ncamera online\n"
    )
    assert client.runtime.system_calls == 1

    import hashlib

    assert cli.dispatch(parser.parse_args(["runtime", "files"]), client) == 0
    assert capsys.readouterr().out == (
        f"/dev/vhd_color.dat 3 md5={hashlib.md5(b'abc').hexdigest()}\n"
    )


def test_xu_probe_dispatch(
    capsys: pytest.CaptureFixture[str],
) -> None:
    parser = cli.build_parser()
    client = FakeClient()
    client.uvc.probe_result = (
        XuControlInfo(
            unit=12,
            selector=1,
            info=b"\x03",
            length=2,
            cur=b"\x01\x02",
            default=b"\x03\x04",
            minimum=b"\x05\x06",
            maximum=b"\x07\x08",
            resolution=b"\x09\x0a",
            truncated=False,
            errors={},
        ),
        XuControlInfo(
            unit=13,
            selector=2,
            info=None,
            length=100,
            cur=None,
            default=None,
            minimum=None,
            maximum=None,
            resolution=None,
            truncated=True,
            errors={"res": "failed", "cur": "failed"},
        ),
    )

    assert cli.dispatch(parser.parse_args(["xu", "probe"]), client) == 0
    assert client.uvc.discover_calls == [{"unit_ids": None, "max_size": 64}]
    assert capsys.readouterr().out == (
        "unit=12 selector=1 info=03 length=2 cur=0102 default=0304 "
        "min=0506 max=0708 res=090a truncated=False\n"
        "unit=13 selector=2 info=None length=100 cur=None default=None "
        "min=None max=None res=None truncated=True errors=cur,res\n"
    )

    assert cli.dispatch(
        parser.parse_args(["xu", "probe", "12", "--probe-size", "8"]), client
    ) == 0
    assert client.uvc.discover_calls[-1] == {"unit_ids": (12,), "max_size": 8}
    assert capsys.readouterr().out.startswith("unit=12 selector=1")


def test_runtime_errors_return_exit_status_one(
    capsys: pytest.CaptureFixture[str],
) -> None:
    from ft270.runtime import DEFAULT_MODULES

    client = FakeClient()
    assert cli.main(
        ["runtime", "modules"],
        client_factory=lambda **kwargs: client,
    ) == 0
    assert client.runtime.all_calls == [DEFAULT_MODULES]
    capsys.readouterr()

    client = FakeClient()
    client.runtime.module_parameters = lambda module: (_ for _ in ()).throw(
        FC270Error(f"shell failed for {module}")
    )
    assert cli.main(
        ["runtime", "modules", "bad!name"],
        client_factory=lambda **kwargs: client,
    ) == 1
    assert "error: shell failed for bad!name\n" == capsys.readouterr().err
    assert client.closed == 1

    with pytest.raises(SystemExit):
        cli.main(["runtime", "bogus"], client_factory=lambda **kwargs: client)


def test_dump_mtd_command(capsys: pytest.CaptureFixture[str]) -> None:
    parser = cli.build_parser()
    client = FakeClient()
    args = parser.parse_args(
        ["dump-mtd", "-o", "/tmp/mtd", "--max-size", "256"]
    )
    assert cli.dispatch(args, client) == 0
    out = capsys.readouterr().out
    assert out == "/tmp/mtd0.bin\n/tmp/mtd1.bin\n"
    assert client.files.dump_calls == [("/tmp/mtd", 256)]

    args = parser.parse_args(["dump-mtd"])
    assert cli.dispatch(args, client) == 0
    capsys.readouterr()
    assert client.files.dump_calls[-1] == ("mtd-dump", None)


def test_menu_status_and_press_dispatch(
    capsys: pytest.CaptureFixture[str],
) -> None:
    parser = cli.build_parser()
    client = FakeClient()
    client.menu = FakeMenu(raw=1)

    assert cli.dispatch(parser.parse_args(["menu", "status"]), client) == 0
    assert capsys.readouterr().out == "open=true raw=0x01\n"
    assert client.menu.status_calls == 1
    assert client.menu.press_calls == []

    assert cli.dispatch(parser.parse_args(["menu", "down"]), client) == 0
    assert capsys.readouterr().out == "open=true raw=0x01\n"
    assert client.menu.press_calls == [("down", 1)]

    client.menu = FakeMenu()
    assert cli.dispatch(
        parser.parse_args(["menu", "close", "--value", "0"]), client
    ) == 0
    assert capsys.readouterr().out == "open=false raw=0x00\n"
    assert client.menu.press_calls == [("close", 0)]
    assert client.menu.status_calls == 0


def test_menu_command_errors(
    capsys: pytest.CaptureFixture[str],
) -> None:
    parser = cli.build_parser()
    client = FakeClient()
    client.menu.error = InvalidConfigError("unknown menu action 'bogus'")
    with pytest.raises(InvalidConfigError, match="unknown menu action"):
        cli.dispatch(parser.parse_args(["menu", "up"]), client)

    code = cli.main(
        ["menu", "up"], client_factory=lambda **kwargs: client
    )
    assert code == 1
    assert capsys.readouterr().err == "error: unknown menu action 'bogus'\n"
    assert client.closed == 1

    denied = FakeClient()
    denied.menu.error = ReadOnlyModeError("config writes are not allowed")
    assert cli.main(
        ["--allow-writes", "menu", "open"],
        client_factory=lambda **kwargs: denied,
    ) == 1
    assert "config writes are not allowed" in capsys.readouterr().err

    with pytest.raises(SystemExit) as excinfo:
        cli.main(["menu", "bogus"])
    assert excinfo.value.code == 2


def test_dispatch_unknown_command_raises() -> None:
    args = SimpleNamespace(command="bogus")
    with pytest.raises(FC270Error, match="unknown command 'bogus'"):
        cli.dispatch(args, FakeClient())


def test_main_success_closes_client_and_passes_policy(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    client = FakeClient()
    factory_calls: list[dict[str, object]] = []

    def factory(**kwargs: object) -> FakeClient:
        factory_calls.append(kwargs)
        return client

    code = cli.main(
        ["--vid", "0x10", "--pid", "0x20", "--allow-shell", "--yes", "version"],
        client_factory=factory,
    )
    assert code == 0
    assert capsys.readouterr().out == "1.2.3\n"
    assert client.closed == 1
    call = factory_calls[0]
    assert call["vid"] == 0x10
    assert call["pid"] == 0x20
    policy = call["policy"]
    assert isinstance(policy, SafetyPolicy)
    assert policy.allow_shell is True
    assert policy.confirm is not None


def test_main_uses_sys_argv_when_argv_is_none(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli.sys, "argv", ["ft270", "features"])
    assert cli.main() == 0
    assert "Registered features:" in capsys.readouterr().out


def test_main_client_without_close(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake = SimpleNamespace(version=lambda: "v9")
    code = cli.main(["version"], client_factory=lambda **kwargs: fake)
    assert code == 0
    assert capsys.readouterr().out == "v9\n"


@pytest.mark.parametrize(
    "exc",
    [FC270Error("bad"), OSError("io"), ValueError("value")],
)
def test_main_catches_errors_and_closes_client(
    exc: Exception,
    capsys: pytest.CaptureFixture[str],
) -> None:
    client = FakeClient()

    def factory(**kwargs: object) -> FakeClient:
        return client

    original = client.version

    def fail_version() -> str:
        raise exc

    client.version = fail_version
    code = cli.main(["version"], client_factory=factory)
    captured = capsys.readouterr()
    assert code == 1
    assert captured.out == ""
    assert captured.err == f"error: {exc}\n"
    assert client.closed == 1
    assert original() == "1.2.3"


def test_main_factory_error_has_no_client_to_close(
    capsys: pytest.CaptureFixture[str],
) -> None:
    calls: list[object] = []

    def factory(**kwargs: object) -> object:
        calls.append(kwargs)
        raise FC270Error("no device")

    assert cli.main(["info"], client_factory=factory) == 1
    captured = capsys.readouterr()
    assert captured.err == "error: no device\n"
    assert len(calls) == 1


def test_main_invalid_arguments_exit(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["--not-a-flag", "info"])
    assert excinfo.value.code == 2
    captured = capsys.readouterr()
    assert "usage:" in captured.err

    with pytest.raises(SystemExit) as excinfo:
        cli.main([])
    assert excinfo.value.code == 2

    with pytest.raises(SystemExit) as excinfo:
        cli.main(["config", "bogus"])
    assert excinfo.value.code == 2


def test_main_invalid_numeric_vid_exits(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["--vid", "not-a-number", "info"])
    assert excinfo.value.code == 2
    assert "invalid" in capsys.readouterr().err


def test_main_invalid_xu_hex_reports_error(
    capsys: pytest.CaptureFixture[str],
) -> None:
    client = FakeClient()
    code = cli.main(
        ["xu", "set", "12", "2", "zz"], client_factory=lambda **kwargs: client
    )
    assert code == 1
    captured = capsys.readouterr()
    assert captured.err.startswith("error: ")
    assert client.closed == 1


def test_dunder_main_invokes_cli_main(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli_module, "main", lambda: 7)
    with pytest.raises(SystemExit) as excinfo:
        runpy.run_module("ft270.__main__", run_name="__main__")
    assert excinfo.value.code == 7


def test_dunder_main_features_end_to_end(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli_module.sys, "argv", ["ft270", "features"])
    with pytest.raises(SystemExit) as excinfo:
        runpy.run_module("ft270.__main__", run_name="__main__")
    assert excinfo.value.code == 0
    assert "Registered features:" in capsys.readouterr().out


def test_proxy_install_status_and_remove_dispatch(
    capsys: pytest.CaptureFixture[str],
) -> None:
    parser = cli.build_parser()
    client = FakeClient()

    assert cli.dispatch(parser.parse_args(["proxy", "install"]), client) == 0
    assert capsys.readouterr().out == f"uploaded=true path={HELPER_REMOTE_PATH}\n"
    assert client.proxy.install_calls == 1

    client.proxy.install_result = False
    assert cli.dispatch(parser.parse_args(["proxy", "install"]), client) == 0
    assert capsys.readouterr().out == f"uploaded=false path={HELPER_REMOTE_PATH}\n"

    assert cli.dispatch(parser.parse_args(["proxy", "status"]), client) == 0
    assert capsys.readouterr().out == "installed=true local_md5=abcdef remote_md5=abcdef\n"
    assert client.proxy.status_calls == 1

    client.proxy.status_result = ProxyHelperStatus(
        remote_path=HELPER_REMOTE_PATH,
        local_md5="abcdef",
        remote_md5=None,
        installed=False,
    )
    assert cli.dispatch(parser.parse_args(["proxy", "status"]), client) == 0
    assert capsys.readouterr().out == "installed=false local_md5=abcdef remote_md5=None\n"

    assert cli.dispatch(parser.parse_args(["proxy", "remove"]), client) == 0
    assert capsys.readouterr().out == "removed=true\n"
    assert client.proxy.remove_calls == 1

    client.proxy.remove_result = False
    assert cli.dispatch(parser.parse_args(["proxy", "remove"]), client) == 0
    assert capsys.readouterr().out == "removed=false\n"


def test_proxy_request_dispatch_options_and_outputs(
    capsys: pytest.CaptureFixture[str],
) -> None:
    parser = cli.build_parser()
    client = FakeClient()

    args = parser.parse_args(
        [
            "proxy",
            "request",
            "--port",
            "6789",
            "--bind-port",
            "7000",
            "--timeout",
            "250",
            "--hex",
            "aabb",
        ]
    )
    assert cli.dispatch(args, client) == 0
    assert capsys.readouterr().out == "OK 7000 01ab\n"
    assert client.proxy.request_calls == [(6789, b"\xaa\xbb", 7000, 250)]

    client.proxy.reply = None
    args = parser.parse_args(["proxy", "request", "--port", "11888", "--text", "hi"])
    assert cli.dispatch(args, client) == 0
    assert capsys.readouterr().out == "TIMEOUT\n"
    assert client.proxy.request_calls[-1] == (11888, b"hi", 0, 500)

    args = parser.parse_args(["proxy", "request", "--port", "11888"])
    assert cli.dispatch(args, client) == 0
    assert capsys.readouterr().out == "TIMEOUT\n"
    assert client.proxy.request_calls[-1] == (11888, b"", 0, 500)


def test_proxy_request_errors(capsys: pytest.CaptureFixture[str]) -> None:
    parser = cli.build_parser()
    client = FakeClient()

    with pytest.raises(FC270Error, match="requires --port"):
        cli.dispatch(parser.parse_args(["proxy", "request"]), client)
    with pytest.raises(FC270Error, match="either --hex or --text"):
        cli.dispatch(
            parser.parse_args(
                ["proxy", "request", "--port", "6789", "--hex", "aa", "--text", "x"]
            ),
            client,
        )
    assert cli.main(
        ["proxy", "request", "--port", "6789", "--hex", "zz"],
        client_factory=lambda **kwargs: client,
    ) == 1
    assert capsys.readouterr().err.startswith("error: ")
    assert client.closed == 1


def test_proxy_serve_dispatch_and_interrupt(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    parser = cli.build_parser()
    client = FakeClient()
    FakeProxyServer.instances.clear()
    FakeProxyServer.interrupt = False
    FakeProxyServer.handled = 3
    monkeypatch.setattr(cli, "UdpProxyServer", FakeProxyServer)

    args = parser.parse_args(
        [
            "proxy",
            "serve",
            "--listen",
            "0.0.0.0",
            "--timeout",
            "300",
            "--map",
            "9000:11888",
            "--map",
            "9001:6789:7000",
        ]
    )
    assert cli.dispatch(args, client) == 0
    assert capsys.readouterr().out == "packets=3\n"
    tunnel, mappings, options = FakeProxyServer.instances[-1]
    assert tunnel is client.proxy
    assert mappings == (
        ProxyMapping(9000, 11888, 0),
        ProxyMapping(9001, 6789, 7000),
    )
    assert options == {"timeout_ms": 300, "listen_host": "0.0.0.0"}

    FakeProxyServer.interrupt = True
    assert cli.dispatch(parser.parse_args(["proxy", "serve"]), client) == 0
    assert capsys.readouterr().out == "packets=2\n"
    assert FakeProxyServer.instances[-1][1] == ()

    assert cli.main(
        ["proxy", "serve", "--map", "invalid"],
        client_factory=lambda **kwargs: client,
    ) == 1
    assert "expected host:camera" in capsys.readouterr().err

    FakeProxyServer.interrupt = False


def test_proxy_command_safety_errors(
    capsys: pytest.CaptureFixture[str],
) -> None:
    from ft270.errors import ReadOnlyModeError

    client = FakeClient()
    client.proxy.error = ReadOnlyModeError("shell is disabled")
    assert cli.main(
        ["proxy", "status"], client_factory=lambda **kwargs: client
    ) == 1
    assert "shell is disabled" in capsys.readouterr().err
    assert client.closed == 1
