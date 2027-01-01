from __future__ import annotations

import argparse
import hashlib
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from .client import FC270
from .config import ApplyResult, ConfigPlan
from .constants import PID, VID
from .errors import FC270Error
from .features import (
    DANGEROUS_FEATURES,
    FEATURES,
    HIDDEN_FEATURES,
    HIDDEN_XU_CONTROL_NAMES,
    XU_CATALOG,
)
from .menu import MENU_ACTION_NAMES
from .proxy import (
    HELPER_REMOTE_PATH,
    UdpProxyServer,
    parse_proxy_mapping,
)
from .runtime import DEFAULT_MODULES
from .safety import SafetyPolicy


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ft270",
        description="Safety first remote control for the FS.com FC270-4K webcam",
    )
    parser.add_argument("--vid", type=lambda text: int(text, 0), default=VID)
    parser.add_argument("--pid", type=lambda text: int(text, 0), default=PID)
    parser.add_argument("--allow-writes", action="store_true", help="allow config writes")
    parser.add_argument("--allow-shell", action="store_true", help="allow remote shell commands")
    parser.add_argument("--allow-reboot", action="store_true", help="allow camera reboot")
    parser.add_argument("--allow-experimental", action="store_true", help="allow experimental features")
    parser.add_argument("--allow-dangerous", action="store_true", help="allow dangerous features")
    parser.add_argument("--allow-network", action="store_true", help="allow network exposing features")
    parser.add_argument("--yes", action="store_true", help="confirm guarded operations")

    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("info", help="show USB and HID descriptors")
    subparsers.add_parser("version", help="query firmware version over HID")
    subparsers.add_parser("status", help="show all registered feature values")
    subparsers.add_parser("features", help="list hidden and dangerous features")

    read_parser = subparsers.add_parser("read", help="read a camera file over HID")
    read_parser.add_argument("path")
    read_parser.add_argument("-o", "--output")

    write_parser = subparsers.add_parser("write", help="write a camera file via remote shell")
    write_parser.add_argument("path")
    write_parser.add_argument("data")

    shell_parser = subparsers.add_parser("shell", help="run a command or open a remote shell")
    shell_parser.add_argument("shell_command", nargs="*")

    config_parser = subparsers.add_parser("config", help="plan, apply or restore config")
    config_parser.add_argument(
        "action",
        choices=("status", "plan", "set", "restore"),
    )
    config_parser.add_argument("name", nargs="?")
    config_parser.add_argument("value", nargs="?")
    config_parser.add_argument("--apply", action="store_true")
    config_parser.add_argument("--reboot", action="store_true")
    config_parser.add_argument("--backup-dir")

    vif_parser = subparsers.add_parser("raw-vif", help="inspect or dump raw Bayer frames")
    vif_parser.add_argument("--info", action="store_true")
    vif_parser.add_argument("--list", action="store_true")
    vif_parser.add_argument("--dump", action="store_true")
    vif_parser.add_argument("--clean", action="store_true")
    vif_parser.add_argument("--dev", type=int, default=0)
    vif_parser.add_argument("--port", type=int, default=0)
    vif_parser.add_argument("--chunk-size", type=int, default=512 * 1024)
    vif_parser.add_argument("--wait", type=float, default=2.0)
    vif_parser.add_argument("--keep", action="store_true")
    vif_parser.add_argument("--no-md5-check", action="store_true")
    vif_parser.add_argument("-o", "--output")

    audio_parser = subparsers.add_parser("audio", help="inspect or set audio sample rate")
    audio_parser.add_argument("action", choices=("state", "set-rate"))
    audio_parser.add_argument("rate", nargs="?")
    audio_parser.add_argument("--allow-unverified", action="store_true")
    audio_parser.add_argument("--apply", action="store_true")
    audio_parser.add_argument("--reboot", action="store_true")
    audio_parser.add_argument("--backup-dir")

    runtime_parser = subparsers.add_parser("runtime", help="inspect runtime state and module parameters")
    runtime_parser.add_argument("action", choices=("files", "modules", "system"))
    runtime_parser.add_argument("module", nargs="?")

    proxy_parser = subparsers.add_parser("proxy", help="UDP protocol proxy over USB HID")
    proxy_parser.add_argument(
        "action", choices=("install", "status", "remove", "request", "serve")
    )
    proxy_parser.add_argument("--port", type=int)
    proxy_parser.add_argument("--bind-port", type=int, default=0)
    proxy_parser.add_argument("--timeout", type=int, default=500)
    proxy_parser.add_argument("--hex")
    proxy_parser.add_argument("--text")
    proxy_parser.add_argument("--listen", default="127.0.0.1")
    proxy_parser.add_argument("--map", action="append", default=[])

    menu_parser = subparsers.add_parser("menu", help="control the on-screen display menu")
    menu_parser.add_argument("action", choices=("status", *MENU_ACTION_NAMES))
    menu_parser.add_argument("--value", type=int, default=1)

    xu_parser = subparsers.add_parser("xu", help="query vendor UVC extension units")
    xu_parser.add_argument("action", choices=("list", "get", "set", "probe"))
    xu_parser.add_argument("unit", nargs="?", type=int)
    xu_parser.add_argument("selector", nargs="?", type=int)
    xu_parser.add_argument("value", nargs="?")
    xu_parser.add_argument("--size", type=int, default=1)
    xu_parser.add_argument("--probe-size", type=int, default=64)
    xu_parser.add_argument("--query", default="get_cur")

    mtd_parser = subparsers.add_parser("dump-mtd", help="read MTD block devices over HID")
    mtd_parser.add_argument("-o", "--output-dir", default="mtd-dump")
    mtd_parser.add_argument("--max-size", type=int)

    return parser


def policy_from_args(args: argparse.Namespace) -> SafetyPolicy:
    confirm: Callable[[str], bool] | None = None
    if args.yes:
        confirm = lambda _prompt: True
    return SafetyPolicy(
        allow_config_writes=args.allow_writes,
        allow_shell=args.allow_shell,
        allow_reboot=args.allow_reboot,
        allow_experimental=args.allow_experimental,
        allow_dangerous=args.allow_dangerous,
        allow_network=args.allow_network,
        require_confirmation=True,
        confirm=confirm,
    )


def _print_plan(plan: ConfigPlan | ApplyResult) -> None:
    if isinstance(plan, ApplyResult):
        print(f"applied={plan.applied} verified={plan.verified} rebooted={plan.rebooted}")
        if plan.local_backup is not None:
            print(f"local backup: {plan.local_backup}")
        print("camera backups: " + ", ".join(plan.camera_backup))
    else:
        print(plan.summary())


def _command_features() -> int:
    print("Registered features:")
    for name, definition in FEATURES.items():
        print(f"  {name:24s} {definition.risk.value:12s} {definition.title}")
    print("\nHidden features:")
    for name, description in HIDDEN_FEATURES.items():
        print(f"  {name:20s} {description}")
    print("\nDangerous features:")
    for name, description in DANGEROUS_FEATURES.items():
        print(f"  {name:20s} {description}")
    print("\nExtension units:")
    for guid, entry in XU_CATALOG.items():
        print(f"  {guid} {entry['role']} controls={entry['controls']}")
    print("\nHidden XU controls:")
    print("  " + ", ".join(HIDDEN_XU_CONTROL_NAMES))
    return 0


def _command_info(client: Any) -> int:
    device = client.device_descriptor()
    descriptor = client.descriptors()
    layout = client.hid_report_layout()
    print(f"device {device.id_vendor:04x}:{device.id_product:04x} bcdUSB {device.bcd_usb_text}")
    print(f"bcdDevice {device.bcd_device_text} configurations {device.num_configurations}")
    print(f"bcdUVC {descriptor.bcd_uvc} total length {descriptor.total_length}")
    print(
        "audio channels "
        f"{descriptor.audio_channels} bits {descriptor.audio_bits} "
        f"rates {list(descriptor.audio_rates)}"
    )
    print("formats " + ", ".join(descriptor.format_names()))
    for interface in descriptor.interfaces:
        if interface.alternate == 0:
            print(
                f"interface {interface.number} class 0x{interface.class_code:02x} "
                f"subclass 0x{interface.subclass:02x} endpoints {interface.num_endpoints}"
            )
    for xu in descriptor.xus:
        print(f"XU unit {xu.unit_id} {xu.guid} controls {xu.num_controls}")
    print(f"HID report length {layout.max_length} report ids {layout.report_ids_used}")
    return 0


def _command_shell(client: Any, args: argparse.Namespace, input_fn: Callable[[str], str]) -> int:
    command = " ".join(args.shell_command)
    if not command:
        return client.shell.interactive(input_fn=input_fn)
    result = client.shell.run(command)
    if result.stdout:
        print(result.stdout, end="" if result.stdout.endswith("\n") else "\n")
    if result.stderr:
        print(result.stderr, end="" if result.stderr.endswith("\n") else "\n")
    return int(result.exit_code)


def _command_config(client: Any, args: argparse.Namespace) -> int:
    config = client.config
    if args.action == "status":
        status = config.read_status()
        for name in sorted(status.values):
            print(f"{name} = {status.values[name]}")
        return 0
    if args.action == "restore":
        if not args.apply:
            print(config.plan_restore().summary())
            return 0
        config.restore_backup(reboot=args.reboot)
        print("restore complete")
        return 0
    if args.name is None or args.value is None:
        raise FC270Error(f"config {args.action} requires NAME VALUE")
    backup_dir = args.backup_dir if args.backup_dir is not None else None
    if args.action == "plan":
        plan = config.plan({args.name: args.value})
        print(plan.summary())
        return 0
    result = config.set_feature(
        args.name,
        args.value,
        apply=args.apply,
        reboot=args.reboot,
        local_backup_dir=backup_dir,
    )
    if isinstance(result, ApplyResult):
        _print_plan(result)
    else:
        print(result.summary())
        if not args.apply:
            print("dry run only. Add --apply to write settings.")
    return 0


def _command_raw_vif(client: Any, args: argparse.Namespace) -> int:
    dumper = client.vif
    if args.info or not any((args.info, args.list, args.dump, args.clean)):
        info = dumper.info()
        print(info.text, end="" if info.text.endswith("\n") else "\n")
    if args.list:
        for path in dumper.list_dumps():
            print(path)
    if args.clean:
        removed = dumper.clean_latest()
        print(f"removed={removed}")
    if args.dump:
        result = dumper.dump(
            args.output,
            dev=args.dev,
            port=args.port,
            wait=args.wait,
            chunk_size=args.chunk_size,
            keep=args.keep,
            verify_md5=not args.no_md5_check,
        )
        print(
            f"dumped {result.size} bytes from {result.camera_path} "
            f"md5={result.md5} output={result.output_path}"
        )
    return 0


def _command_audio(client: Any, args: argparse.Namespace) -> int:
    if args.action == "state":
        descriptors = client.descriptors()
        state = client.audio.state(
            descriptor_rates=descriptors.audio_rates,
            descriptor_channels=descriptors.audio_channels,
            descriptor_bits=descriptors.audio_bits,
        )
        print(f"configured rate: {state.configured_rate}")
        print(f"descriptor rates: {list(state.descriptor_rates)}")
        print(
            f"descriptor channels: {state.descriptor_channels} "
            f"bits: {state.descriptor_bits}"
        )
        return 0
    if args.rate is None:
        raise FC270Error("audio set-rate requires RATE")
    result = client.audio.set_sample_rate(
        args.rate,
        allow_unverified=args.allow_unverified,
        apply=args.apply,
        reboot=args.reboot,
        local_backup_dir=args.backup_dir,
    )
    if isinstance(result, ApplyResult):
        _print_plan(result)
    else:
        print(result.summary())
        if not args.apply:
            print("dry run only. Add --apply to write settings.")
    return 0


def _command_runtime(client: Any, args: argparse.Namespace) -> int:
    if args.action == "modules":
        if args.module:
            groups = {args.module: client.runtime.module_parameters(args.module)}
        else:
            groups = client.runtime.all_module_parameters(DEFAULT_MODULES)
        for module in sorted(groups):
            for key, value in sorted(groups[module].items()):
                print(f"{module}.{key}={value}")
        return 0
    if args.action == "system":
        for name, text in sorted(client.runtime.system_files().items()):
            print(f"=== {name}")
            print(text if text.endswith("\n") else text + "\n", end="")
        return 0
    state = client.runtime.state_files()
    for path in sorted(state):
        blob = state[path]
        print(f"{path} {len(blob)} md5={hashlib.md5(blob).hexdigest()}")
    return 0


def _command_proxy(client: Any, args: argparse.Namespace) -> int:
    tunnel = client.proxy
    if args.action == "install":
        uploaded = tunnel.install()
        print(f"uploaded={str(uploaded).lower()} path={HELPER_REMOTE_PATH}")
        return 0
    if args.action == "status":
        state = tunnel.status()
        print(
            f"installed={str(state.installed).lower()} "
            f"local_md5={state.local_md5} remote_md5={state.remote_md5}"
        )
        return 0
    if args.action == "remove":
        removed = tunnel.remove()
        print(f"removed={str(removed).lower()}")
        return 0
    if args.action == "request":
        if args.port is None:
            raise FC270Error("proxy request requires --port")
        if args.hex is not None and args.text is not None:
            raise FC270Error("use either --hex or --text, not both")
        if args.hex is not None:
            payload = bytes.fromhex(args.hex)
        else:
            payload = (args.text or "").encode("utf-8")
        reply = tunnel.request(
            args.port,
            payload,
            bind_port=args.bind_port,
            timeout_ms=args.timeout,
        )
        if reply is None:
            print("TIMEOUT")
        else:
            print(f"OK {reply.source_port} {reply.data.hex()}")
        return 0
    mappings = [parse_proxy_mapping(item) for item in args.map]
    server = UdpProxyServer(
        tunnel,
        mappings,
        timeout_ms=args.timeout,
        listen_host=args.listen,
    )
    try:
        handled = server.serve_forever()
    except KeyboardInterrupt:
        handled = server.handled
    print(f"packets={handled}")
    return 0


def _command_menu(client: Any, args: argparse.Namespace) -> int:
    if args.action == "status":
        state = client.menu.status()
    else:
        state = client.menu.press(args.action, args.value)
    print(f"open={str(state.is_open).lower()} raw=0x{state.raw:02x}")
    return 0


def _command_xu(client: Any, args: argparse.Namespace) -> int:
    if args.action == "list":
        for info in client.descriptors().xus:
            print(f"unit {info.unit_id} {info.guid} controls={info.num_controls}")
        return 0
    if args.action == "probe":
        unit_ids = (args.unit,) if args.unit is not None else None
        for item in client.uvc.discover_xus(
            unit_ids=unit_ids,
            max_size=args.probe_size,
        ):
            fields = [
                f"unit={item.unit}",
                f"selector={item.selector}",
                f"info={item.info.hex() if item.info is not None else None}",
                f"length={item.length}",
                f"cur={item.cur.hex() if item.cur is not None else None}",
                f"default={item.default.hex() if item.default is not None else None}",
                f"min={item.minimum.hex() if item.minimum is not None else None}",
                f"max={item.maximum.hex() if item.maximum is not None else None}",
                f"res={item.resolution.hex() if item.resolution is not None else None}",
                f"truncated={item.truncated}",
            ]
            if item.errors:
                fields.append("errors=" + ",".join(sorted(item.errors)))
            print(" ".join(fields))
        return 0
    if args.unit is None or args.selector is None:
        raise FC270Error("xu get and set require UNIT SELECTOR")
    if args.action == "get":
        data = client.uvc.query_named(
            args.query,
            args.unit,
            args.selector,
            args.size,
        ).data
        print(data.hex())
        return 0
    if args.value is None:
        raise FC270Error("xu set requires UNIT SELECTOR HEX")
    payload = bytes.fromhex(args.value)
    sent = client.uvc.set_cur(args.unit, args.selector, payload)
    print(f"wrote {sent} bytes")
    return 0


def dispatch(
    args: argparse.Namespace,
    client: Any,
    input_fn: Callable[[str], str] = input,
) -> int:
    if args.command == "features":
        return _command_features()
    if args.command == "info":
        return _command_info(client)
    if args.command == "version":
        print(client.version())
        return 0
    if args.command == "status":
        status = client.config.read_status()
        for name in sorted(status.values):
            print(f"{name} = {status.values[name]}")
        return 0
    if args.command == "read":
        blob = client.read_file(args.path)
        if args.output:
            Path(args.output).write_bytes(blob)
            print(f"wrote {len(blob)} bytes to {args.output}")
        else:
            print(blob.decode("utf-8", "replace"), end="")
        return 0
    if args.command == "write":
        client.write_file(args.path, args.data)
        print(f"wrote {len(args.data.encode('utf-8'))} bytes to {args.path}")
        return 0
    if args.command == "shell":
        return _command_shell(client, args, input_fn)
    if args.command == "config":
        return _command_config(client, args)
    if args.command == "raw-vif":
        return _command_raw_vif(client, args)
    if args.command == "audio":
        return _command_audio(client, args)
    if args.command == "runtime":
        return _command_runtime(client, args)
    if args.command == "menu":
        return _command_menu(client, args)
    if args.command == "proxy":
        return _command_proxy(client, args)
    if args.command == "xu":
        return _command_xu(client, args)
    if args.command == "dump-mtd":
        paths = client.files.dump_mtd(
            args.output_dir,
            max_size=args.max_size,
        )
        for path in paths:
            print(path)
        return 0
    raise FC270Error(f"unknown command {args.command!r}")


def main(
    argv: Sequence[str] | None = None,
    *,
    client_factory: Callable[..., Any] = FC270.open,
    input_fn: Callable[[str], str] = input,
) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    policy = policy_from_args(args)
    client = None
    try:
        if args.command == "features":
            return _command_features()
        client = client_factory(policy=policy, vid=args.vid, pid=args.pid)
        return dispatch(args, client, input_fn=input_fn)
    except (FC270Error, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    finally:
        if client is not None:
            close = getattr(client, "close", None)
            if close is not None:
                close()
