#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import threading
import time
import traceback
from dataclasses import asdict
from pathlib import Path
from typing import Any

from ft270.client import FC270
from ft270.constants import (
    DATA_CONFIG_PATH,
    SYSCONFIG_PATH,
    UCAM_CONFIG_PATH,
)
from ft270.safety import SafetyPolicy

ROOT = Path("/home/had/Downloads/webcam/live_test_backups")
SERIAL_PORT = "/dev/ttyUSB0"
CONFIG_PATHS = {
    "ucam": UCAM_CONFIG_PATH,
    "data": DATA_CONFIG_PATH,
    "sysconfig": SYSCONFIG_PATH,
}


def md5(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()


class Checks:
    def __init__(self) -> None:
        self.results: dict[str, Any] = {}

    def check(self, name: str, condition: bool, detail: object = "") -> None:
        self.results[name] = {"ok": bool(condition), "detail": str(detail)}
        marker = "PASS" if condition else "FAIL"
        print(f"[{marker}] {name}" + (f" {detail}" if detail != "" else ""))
        if not condition:
            raise AssertionError(f"{name}: {detail}")


class SerialMonitor(threading.Thread):

    def __init__(self, path: Path) -> None:
        super().__init__(daemon=True)
        self.path = path
        self.stop_event = threading.Event()
        self.log = bytearray()
        self.uboot_seen = False
        self.prompt_seen = False
        self.boot_sent = False
        self.login_seen = False
        self.error: str | None = None
        try:
            import serial

            self._serial_mod: Any = serial
        except Exception as exc:
            self._serial_mod = None
            self.error = f"pyserial unavailable: {exc}"

    def run(self) -> None:
        if self._serial_mod is None:
            return
        try:
            port = self._serial_mod.Serial(SERIAL_PORT, 115200, timeout=0.03)
            port.reset_input_buffer()
            start = time.time()
            last_tickle = 0.0
            read_sent = False
            read_marker_pos = 0
            last_flush = 0.0
            while not self.stop_event.is_set():
                data = port.read(4096)
                if data:
                    self.log.extend(data)
                text = self.log.decode("latin1", "replace")
                if not self.uboot_seen and "U-Boot 2015.01" in text:
                    self.uboot_seen = True


                if not self.prompt_seen:
                    if "SigmaStar #" in text:
                        self.prompt_seen = True
                        read_marker_pos = len(text)
                        port.write(b"nand read.e 0x22000000 KERNEL 0x500000\r\n")
                        port.flush()
                        read_sent = True
                    elif time.time() - last_tickle > 0.03 and time.time() - start < 30.0:
                        port.write(b"\r")
                        port.flush()
                        last_tickle = time.time()
                elif read_sent and not self.boot_sent:
                    tail = text[read_marker_pos:]
                    if "bytes read: OK" in tail:
                        port.write(b"bootm 0x22000000\r\n")
                        port.flush()
                        self.boot_sent = True
                if "login:" in text:
                    self.login_seen = True
                now = time.time()
                if data and now - last_flush > 0.2:
                    self.path.write_bytes(bytes(self.log))
                    last_flush = now
                if self.boot_sent and self.login_seen:
                    time.sleep(0.5)
                    break
            port.close()
        except Exception as exc:
            self.error = f"{type(exc).__name__}: {exc}"
        finally:
            self.path.write_bytes(bytes(self.log))
    def wait(self, timeout: float = 90.0) -> None:
        self.join(timeout)


def read_usb_devnum() -> int | None:
    path = Path("/sys/bus/usb/devices/1-1.3/devnum")
    try:
        return int(path.read_text().strip())
    except (OSError, ValueError):
        return None


def reset_pyusb_backend() -> None:
    try:
        import usb.backend.libusb1 as libusb1

        backend = libusb1.get_backend()
        if backend is not None:
            finalize = getattr(backend, "_finalize_object", None)
            if callable(finalize):
                finalize()
            try:
                backend.ctx = None
            except Exception:
                pass
        libusb1._lib_object = None
    except Exception:
        pass


def wait_for_camera(old_devnum: int | None, timeout: float = 300.0) -> FC270:
    deadline = time.time() + timeout
    last_error: Exception | None = None
    reset_backend = False
    while time.time() < deadline:
        current = read_usb_devnum()
        if current is not None and current != old_devnum:
            if not reset_backend:
                reset_pyusb_backend()
                reset_backend = True
            client = None
            opened = False
            try:
                client = FC270.open(
                    policy=SafetyPolicy(allow_shell=True, allow_config_writes=True, allow_reboot=True, confirm=lambda _: True)
                )
                if client.version() == "SOC:V9.0.37":
                    opened = True
                    return client
                last_error = RuntimeError("unexpected camera version")
            except Exception as exc:
                last_error = exc
            finally:
                if client is not None and not opened:
                    try:
                        client.close()
                    except Exception:
                        pass
        time.sleep(0.5)
    raise RuntimeError(f"camera did not re-enumerate/reopen: {last_error}")


def restore_from_safety_backup(client: FC270, cam_backup: str, baseline: dict[str, bytes], checks: Checks) -> None:
    for label, remote_name in (("ucam", "ucam.ini"), ("data", "config.ini"), ("sysconfig", "sysconfig")):
        source = f"{cam_backup}/{remote_name}"
        result = client.shell.run(
            f"cp {source} {CONFIG_PATHS[label]} && sync",
            check=True,
        )
        checks.check(f"safety_restore_{label}", result.exit_code == 0, result.exit_code)
    for label, path in CONFIG_PATHS.items():
        got = client.read_file(path)
        checks.check(f"safety_restore_bytes_{label}", got == baseline[label], md5(got))


def run_non_reboot_phase(checks: Checks, root: Path) -> tuple[dict[str, bytes], str]:
    policy = SafetyPolicy(
        allow_config_writes=True,
        allow_shell=True,
        allow_reboot=True,
        require_confirmation=True,
        confirm=lambda _prompt: True,
    )
    baseline: dict[str, bytes] = {}
    cam_backup = f"/data/exp_backup/ft270_live_{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}"
    with FC270.open(policy=policy) as client:
        checks.check("version", client.version() == "SOC:V9.0.37", client.version())
        descriptor = client.descriptors(refresh=True)
        checks.check("descriptor_bcd_uvc", descriptor.bcd_uvc == 0x0110, hex(descriptor.bcd_uvc or 0))
        checks.check(
            "descriptor_formats",
            descriptor.format_names() == ("YUY2", "H264", "H265"),
            descriptor.format_names(),
        )
        checks.check(
            "descriptor_audio",
            descriptor.audio_rates == (48000,)
            and descriptor.audio_channels == 2
            and descriptor.audio_bits == 16,
            (descriptor.audio_rates, descriptor.audio_channels, descriptor.audio_bits),
        )
        layout = client.hid_report_layout()
        checks.check(
            "hid_layout",
            layout.max_length == 2048 and not layout.report_ids_used,
            layout,
        )
        device = asdict(client.device_descriptor(refresh=True))
        checks.check(
            "device_descriptor",
            device["id_vendor"] == 0x2E7E
            and device["id_product"] == 0x0877
            and device["num_configurations"] == 1,
            device,
        )
        for label, path in CONFIG_PATHS.items():
            blob = client.read_file(path)
            baseline[label] = blob
            (root / f"{label}.orig").write_bytes(blob)
            checks.check(f"baseline_{label}", len(blob) > 0, md5(blob))
        checks.check(
            "probe_missing",
            client.files.probe("/data/no_such_file_xyz").status_text.startswith("10"),
        )
        checks.check(
            "probe_size",
            client.files.probe(DATA_CONFIG_PATH).size == len(baseline["data"]),
        )
        checks.check("procfs_empty_via_hid", client.files.read("/proc/mtd") == b"")
        mtd = client.files.list_mtd()
        checks.check(
            "list_mtd_fallback",
            len(mtd) == 11 and mtd[0].name == "IPL0" and mtd[10].name == "UBI",
            [(item.number, item.name) for item in mtd],
        )
        first64 = client.read_file("/dev/mtdblock0", max_size=64, truncate=True)
        checks.check("mtd_read_64", len(first64) == 64, len(first64))
        result = client.shell.run("id")
        checks.check("shell_id", result.exit_code == 0 and "uid=0(root)" in result.stdout, result.stdout.strip())
        result = client.shell.run("echo OUT; echo ERR >&2; exit 7")
        checks.check(
            "shell_capture_exit",
            result.exit_code == 7 and result.stdout.strip() == "OUT" and result.stderr.strip() == "ERR",
            (result.exit_code, result.stdout, result.stderr),
        )
        result = client.shell.run("cat", stdin="hello-stdin")
        checks.check(
            "shell_stdin",
            result.exit_code == 0 and result.stdout == "hello-stdin",
            (result.exit_code, result.stdout),
        )
        checks.check(
            "shell_md5sum",
            client.shell.md5sum(DATA_CONFIG_PATH) == md5(baseline["data"]),
        )
        remote_tmp = "/tmp/ft270_live_upload.txt"
        payload = ("upload test " + os.urandom(8).hex() + "\nsecond line\n").encode()
        client.write_file(remote_tmp, payload)
        checks.check("write_file_roundtrip", client.read_file(remote_tmp) == payload)
        checks.check("write_file_md5", client.shell.md5sum(remote_tmp) == md5(payload))
        client.shell.run(f"rm -f {remote_tmp}", check=True)

        cmd = (
            f"mkdir -p {cam_backup} && "
            f"cp {UCAM_CONFIG_PATH} {cam_backup}/ucam.ini && "
            f"cp {DATA_CONFIG_PATH} {cam_backup}/config.ini && "
            f"cp {SYSCONFIG_PATH} {cam_backup}/sysconfig && sync"
        )
        client.shell.run(cmd, check=True)
        (root / "camera_backup_path.txt").write_text(cam_backup + "\n")
        for label, remote_name in (("ucam", "ucam.ini"), ("data", "config.ini"), ("sysconfig", "sysconfig")):
            checks.check(
                f"camera_safety_backup_{label}",
                client.shell.md5sum(f"{cam_backup}/{remote_name}") == md5(baseline[label]),
            )

        uvc_values: dict[str, str] = {}
        try:
            for label, fn in (
                ("xu12_cur", lambda: client.uvc.get_cur(12, 1, 1).hex()),
                ("xu12_info", lambda: client.uvc.get_info(12, 1).hex()),
                ("xu15_cur", lambda: client.uvc.get_cur(15, 2, 1).hex()),
                ("standard_brightness", lambda: client.uvc.get_cur(1, 2, 2).hex()),
                ("standard_brightness_def", lambda: client.uvc.get_def(1, 2, 2).hex()),
            ):
                uvc_values[label] = fn()
            checks.check("uvc_reads", len(uvc_values) == 5, uvc_values)
        finally:
            checks.check(
                "uvc_driver_restored",
                os.path.realpath("/sys/bus/usb/devices/1-1.3:1.0/driver").endswith("/uvcvideo"),
            )
        try:
            changes = {
                "brightness": "6",
                "image_style_default": "2",
                "audio_enable": "0",
                "antiflicker": "0",
                "audio_sample_rate": "16000",
            }
            plan = client.config.plan(changes)
            checks.check("plan_expected_refs", len(plan.expected) == 6, len(plan.expected))
            local_backup_dir = root / "local_backups"
            local_backup_dir.mkdir(exist_ok=True)
            applied = client.config.apply_changes(changes, local_backup_dir=local_backup_dir)
            checks.check("apply_verified", applied.applied and applied.verified and not applied.rebooted)
            checks.check("camera_fixed_backup_created", len(applied.camera_backup) == 3)
            for remote, label in zip(applied.camera_backup, ("ucam", "data", "sysconfig")):
                checks.check(
                    f"camera_fixed_backup_{label}",
                    client.shell.md5sum(remote) == md5(baseline[label]),
                )
            checks.check(
                "local_backup_exists",
                applied.local_backup is not None and Path(applied.local_backup).is_dir(),
                applied.local_backup,
            )
            assert applied.local_backup is not None
            for name, label in (
                ("ucam_config.ini", "ucam"),
                ("config.ini", "data"),
                ("sysconfig", "sysconfig"),
            ):
                checks.check(
                    f"local_backup_{label}",
                    (Path(applied.local_backup) / name).read_bytes() == baseline[label],
                )
            after = {label: client.read_file(path) for label, path in CONFIG_PATHS.items()}
            for label in ("ucam", "data", "sysconfig"):
                checks.check(f"applied_diff_{label}", after[label] != baseline[label])
            status = client.config.read_status()
            checks.check(
                "applied_status",
                status.get("brightness") == "6"
                and status.get("image_style_default") == "2"
                and status.get("audio_enable") == "0"
                and status.get("antiflicker") == "0"
                and status.get("audio_sample_rate") == "16000",
                {key: status.get(key) for key in ("brightness", "image_style_default", "audio_enable", "antiflicker", "audio_sample_rate")},
            )
            checks.check("still_live_after_apply", client.version() == "SOC:V9.0.37")
            restore_plan = client.config.restore_backup(reboot=False)
            checks.check("restore_plan_sources", len(restore_plan.sources) == 3)
            for label, path in CONFIG_PATHS.items():
                checks.check(f"restored_{label}", client.read_file(path) == baseline[label])
            audio_plan = client.audio.set_sample_rate(16000, apply=False)
            checks.check("audio_plan", audio_plan.changes == {"audio_sample_rate": "16000"})
            audio_applied = client.audio.set_sample_rate(
                16000, apply=True, local_backup_dir=local_backup_dir
            )
            checks.check("audio_apply_verified", audio_applied.applied and audio_applied.verified)
            checks.check("audio_applied_status", client.config.read_status().audio_sample_rate == "16000")
            client.config.restore_backup(reboot=False)
            for label, path in CONFIG_PATHS.items():
                checks.check(f"audio_restored_{label}", client.read_file(path) == baseline[label])
            audio_state = client.audio.state(
                descriptor_rates=descriptor.audio_rates,
                descriptor_channels=descriptor.audio_channels,
                descriptor_bits=descriptor.audio_bits,
            )
            checks.check(
                "audio_state_baseline",
                audio_state.configured_rate == "48000"
                and audio_state.descriptor_rates == (48000,)
                and audio_state.descriptor_channels == 2
                and audio_state.descriptor_bits == 16,
                audio_state,
            )
            try:
                client.config.plan({"brightness": "24"})
                checks.check("invalid_sysconfig_enum_rejected", False, "did not raise")
            except Exception as exc:
                checks.check(
                    "invalid_sysconfig_enum_rejected",
                    type(exc).__name__ == "InvalidConfigError",
                    type(exc).__name__,
                )
            module_params = client.runtime.module_parameters("g_webcam")
            checks.check(
                "runtime_g_webcam_params",
                len(module_params) > 20
                and module_params.get("g_hid_enable") == "1"
                and module_params.get("g_uvc_enable") == "1"
                and module_params.get("ManufacturerStrings") == "0",
                len(module_params),
            )
            uvc_params = client.runtime.module_parameters("usb_f_uvc")
            checks.check(
                "runtime_usb_f_uvc_params",
                uvc_params.get("bulk_streaming_ep") == "Y"
                and uvc_params.get("bulk_max_size") == "65536",
                uvc_params,
            )
            state_files = client.runtime.state_files()
            checks.check(
                "runtime_state_files",
                "/dev/vhd_color.dat" in state_files
                and "/dev/vhd_eptz_para.dat" in state_files
                and "/dev/vhd_autofocus_mode.dat" in state_files
                and "/data/eptzposition.dat" in state_files
                and all(state_files[path] for path in state_files),
                sorted(state_files),
            )
            snapshot = client.runtime.snapshot(("g_webcam", "usb_f_uvc"))
            checks.check(
                "runtime_snapshot",
                len(snapshot.modules) == 2 and snapshot.files == state_files,
                (sorted(snapshot.modules), len(snapshot.files)),
            )
            try:
                client.runtime.module_parameters("bad/name")
                checks.check("invalid_module_name_rejected", False, "did not raise")
            except Exception as exc:
                checks.check(
                    "invalid_module_name_rejected",
                    type(exc).__name__ == "InvalidConfigError",
                    type(exc).__name__,
                )
            menu_status = client.menu.status()
            checks.check(
                "osd_menu_status_read_only",
                hasattr(menu_status, "is_open") and not menu_status.is_open,
                menu_status,
            )
            menu_open = client.menu.open()
            checks.check("osd_menu_open", menu_open.is_open, menu_open)
            menu_down = client.menu.down()
            checks.check("osd_menu_down", menu_down.is_open, menu_down)
            menu_up = client.menu.up()
            checks.check("osd_menu_up", menu_up.is_open, menu_up)
            menu_closed = client.menu.close_if_open()
            checks.check("osd_menu_close", not menu_closed.is_open, menu_closed)
            blocked = (
                "trigger_dfu_mode",
                "trigger_ufu_mode",
                "trigger_zte_upgrade",
                "trigger_xu_upgrade",
                "flash_firmware",
                "write_mtd",
                "erase_mtd",
                "write_uboot_env",
                "set_net_upgrade_flag",
                "trigger_hid_update",
                "run_uboot_dfu",
                "run_uboot_ufu",
                "update_ubi",
                "write_nand",
            )
            for method in blocked:
                try:
                    getattr(client, method)()
                    checks.check(f"blocked_{method}", False, "did not raise")
                except Exception as exc:
                    checks.check(
                        f"blocked_{method}",
                        type(exc).__name__ == "DangerousFeatureBlockedError",
                        type(exc).__name__,
                    )
        except Exception:
            traceback.print_exc()
            try:
                restore_from_safety_backup(client, cam_backup, baseline, checks)
            except Exception:
                traceback.print_exc()
            raise
        finally:

            try:
                for label, path in CONFIG_PATHS.items():
                    got = client.read_file(path)
                    if got != baseline[label]:
                        restore_from_safety_backup(client, cam_backup, baseline, checks)
                        break
                for label, path in CONFIG_PATHS.items():
                    checks.check(
                        f"final_baseline_{label}",
                        client.read_file(path) == baseline[label],
                    )
            except Exception:
                traceback.print_exc()
                raise
        checks.check("baseline_still_live", client.version() == "SOC:V9.0.37")
    return baseline, cam_backup


def run_cli_smoke(checks: Checks) -> None:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
    for argv in (
        ["-m", "ft270", "version"],
        ["-m", "ft270", "info"],
        ["-m", "ft270", "audio", "state"],
        ["-m", "ft270", "--allow-shell", "shell", "id"],
        ["-m", "ft270", "xu", "list"],
        ["-m", "ft270", "xu", "get", "12", "1", "--size", "1"],
        ["-m", "ft270", "runtime", "files"],
        ["-m", "ft270", "--allow-shell", "runtime", "modules", "g_webcam"],
        ["-m", "ft270", "menu", "status"],
    ):
        proc = subprocess.run(
            [sys.executable, *argv],
            env=env,
            text=True,
            capture_output=True,
            timeout=30,
        )
        checks.check(
            "cli_" + "_".join(argv[2:]),
            proc.returncode == 0,
            (proc.returncode, proc.stdout[-120:], proc.stderr[-120:]),
        )


def run_vif_dump_phase(client_state: dict[str, bytes], root: Path, checks: Checks) -> None:
    policy = SafetyPolicy(allow_shell=True)
    with FC270.open(policy=policy) as client:
        info = client.vif.info()
        checks.check("vif_info_text", "mi_vif" in info.text.lower(), len(info.text))
        before = client.vif.list_dumps()
        out = root / "vif_bayer.raw"
        dumped = client.vif.dump(out, wait=2.0, chunk_size=512 * 1024, keep=False, verify_md5=True)
        checks.check("vif_dump_size", dumped.size > 0 and out.stat().st_size == dumped.size, dumped.size)
        checks.check("vif_dump_md5", md5(out.read_bytes()) == dumped.md5, dumped.md5)
        checks.check("vif_dump_cleaned", client.vif.list_dumps() == before)


def run_reboot_phase(checks: Checks, root: Path, baseline: dict[str, bytes], cam_backup: str) -> None:
    monitor = SerialMonitor(root / "serial_boot.log")
    policy = SafetyPolicy(
        allow_config_writes=True,
        allow_shell=True,
        allow_reboot=True,
        require_confirmation=True,
        confirm=lambda _prompt: True,
    )
    old_devnum = read_usb_devnum()
    with FC270.open(policy=policy) as client:

        client.config.apply_changes(
            {"brightness": "6"},
            local_backup_dir=root / "local_backups",
        )
        checks.check("reboot_pre_restore_applied", client.config.read_status().get("brightness") == "6")
        monitor.start()
        time.sleep(0.2)
        client.config.restore_backup(reboot=True)
    monitor.wait(90.0)
    checks.check("serial_monitor_no_error", monitor.error is None, monitor.error)
    checks.check("serial_uboot_banner", monitor.uboot_seen, len(monitor.log))
    checks.check("serial_uboot_prompt", monitor.prompt_seen)
    checks.check("serial_uboot_boot_sent", monitor.boot_sent)
    checks.check("serial_login_prompt", monitor.login_seen, len(monitor.log))
    restored = wait_for_camera(old_devnum, 300.0)
    try:
        checks.check("reboot_version", restored.version() == "SOC:V9.0.37", restored.version())
        descriptor = restored.descriptors(refresh=True)
        checks.check("reboot_bcd_uvc", descriptor.bcd_uvc == 0x0110, hex(descriptor.bcd_uvc or 0))
        checks.check("reboot_audio_rates", descriptor.audio_rates == (48000,), descriptor.audio_rates)
        for label, path in CONFIG_PATHS.items():
            checks.check(f"reboot_baseline_{label}", restored.read_file(path) == baseline[label])
        status = restored.config.read_status()
        checks.check(
            "reboot_status",
            status.h265 is True
            and status.uvc15 is True
            and status.stream2 is False
            and status.bulk is True
            and status.audio_sample_rate == "48000"
            and status.get("brightness") == "7",
            {
                "h265": status.h265,
                "uvc15": status.uvc15,
                "stream2": status.stream2,
                "bulk": status.bulk,
                "audio_sample_rate": status.audio_sample_rate,
                "brightness": status.get("brightness"),
            },
        )
        checks.check(
            "reboot_uvcvideo_bound",
            os.path.realpath("/sys/bus/usb/devices/1-1.3:1.0/driver").endswith("/uvcvideo"),
        )
        host_stream = Path("/proc/asound/card2/stream0")
        if host_stream.exists():
            from ft270.audio import parse_alsa_stream0

            streams = parse_alsa_stream0(host_stream.read_text())
            capture = [stream for stream in streams if stream.direction == "capture" and stream.altset == 1]
            rates = capture[0].rates if capture else ()
            checks.check("reboot_host_alsa_48k", rates == (48000,), rates)
        else:
            checks.check("reboot_host_alsa_absent", True, "no /proc/asound/card2/stream0")
    finally:
        restored.close()


def run_proxy_phase(checks: Checks, root: Path) -> None:
    with FC270.open(policy=SafetyPolicy(allow_shell=True)) as client:
        uploaded = client.proxy.install()
        checks.check("proxy_install", client.proxy.status().installed, uploaded)
        started = client.shell.run(
            "(/tmp/ft270_udp_helper serve 45678 5000 6869 > /tmp/ft270_echo.out 2>&1 &); echo started",
            check=True,
        )
        checks.check("proxy_echo_server_started", started.stdout.strip() == "started")
        time.sleep(0.2)
        reply = client.proxy.request(45678, b"proxy-test", timeout_ms=1000)
        checks.check(
            "proxy_echo_reply",
            reply is not None
            and reply.source_port == 45678
            and reply.data == b"hi",
            reply,
        )
        server_log = client.shell.run("cat /tmp/ft270_echo.out 2>/dev/null").stdout
        checks.check(
            "proxy_echo_server_log",
            b"proxy-test".hex() in server_log,
            server_log,
        )
        timeout_reply = client.proxy.request(45679, b"x", timeout_ms=200)
        checks.check("proxy_timeout", timeout_reply is None)
        client.shell.run("rm -f /tmp/ft270_echo.out", check=True)
        checks.check("proxy_remove", client.proxy.remove())
        checks.check("proxy_removed_status", not client.proxy.status().installed)


def run_protocol_phase(checks: Checks, root: Path, baseline: dict[str, bytes]) -> None:
    baseline_by_path = {
        CONFIG_PATHS[label]: blob for label, blob in baseline.items()
    }
    with FC270.open(policy=SafetyPolicy(allow_shell=True)) as client:
        baseline_hashes = {
            path: md5(blob) for path, blob in baseline_by_path.items()
        }
        eptz_before = client.read_file("/dev/vhd_eptz_para.dat")
        pos_before = client.read_file("/data/eptzposition.dat")
        client.proxy.install()
        try:
            pan = client.proxy.visca(bytes.fromhex("01060103030303"), timeout_ms=400)
            checks.check(
                "visca_pan_tilt_stop",
                pan is not None
                and pan.raw in (bytes.fromhex("9041ff"), bytes.fromhex("9042ff")),
                pan,
            )
            zoom = client.proxy.visca(bytes.fromhex("01040700"), timeout_ms=400)
            checks.check(
                "visca_zoom_stop",
                zoom is not None
                and zoom.raw in (bytes.fromhex("9041ff"), bytes.fromhex("9042ff")),
                zoom,
            )
            inquiry = client.proxy.visca(bytes.fromhex("090400"), timeout_ms=400)
            checks.check(
                "visca_unsupported_inquiry",
                inquiry is not None
                and inquiry.raw == bytes.fromhex("906002ff")
                and inquiry.is_error
                and inquiry.error_code == 2,
                inquiry,
            )
            port11888 = client.proxy.request(
                11888, bytes.fromhex("81090400ff"), timeout_ms=300, install=False
            )
            checks.check("visca_11888_no_reply", port11888 is None, port11888)
            version = client.shell.run(
                "LD_LIBRARY_PATH=/data_ext/autoframe/lib /data_ext/autoframe/vhd_autoframe version"
            )
            checks.check(
                "autoframe_version",
                version.exit_code == 0 and "1.0.6" in version.stdout,
                version.stdout.strip(),
            )
            started = client.shell.run(
                "((/data_ext/autofocus/autofocus >/tmp/af_probe.out 2>&1 & "
                "echo $! >/tmp/af.pid); sleep 0.3; "
                "grep -q '1A85' /proc/net/udp && echo bound; echo started)",
                check=True,
            )
            checks.check("autofocus_bound_6789", "bound" in started.stdout, started.stdout)
            af_version = client.read_file("/dev/af_version_file")
            checks.check(
                "autofocus_version_file",
                af_version == b"AF: [0.0.02]",
                af_version,
            )
            af_pos = client.read_file("/dev/sm_af_zoom_focus_value")
            checks.check("autofocus_position_file", len(af_pos) == 17, af_pos.hex())
            reject = client.proxy.request(
                6789,
                b"w\x0e" + b"\x00" * 18,
                bind_port=7000,
                timeout_ms=300,
                install=False,
            )
            checks.check("autofocus_reject_no_reply", reject is None, reject)
        finally:
            client.shell.run(
                "if [ -f /tmp/af.pid ]; then kill $(cat /tmp/af.pid) 2>/dev/null; fi; "
                "sleep 0.1; rm -f /tmp/af.pid /tmp/af_probe.out /tmp/ft270_* "
                "/dev/af_version_file /dev/sm_af_zoom_focus_value",
                check=False,
            )
            client.proxy.remove()
        leftover = client.shell.run(
            "ps w | grep -E 'autofocus|vhd_autoframe|vhd_person_track' | grep -v grep || echo none"
        )
        checks.check("no_ai_process_left", leftover.stdout.strip() == "none", leftover.stdout)
        for path, expected in baseline_hashes.items():
            checks.check(
                "protocol_baseline_" + path.rsplit("/", 1)[-1],
                md5(client.read_file(path)) == expected,
            )
        checks.check(
            "protocol_eptz_unchanged",
            client.read_file("/dev/vhd_eptz_para.dat") == eptz_before
            and client.read_file("/data/eptzposition.dat") == pos_before,
        )
        checks.check("protocol_helper_removed", not client.proxy.status().installed)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--reboot", action="store_true")
    parser.add_argument("--vif-dump", action="store_true")
    parser.add_argument("--skip-main", action="store_true")
    parser.add_argument("--proxy", action="store_true")
    parser.add_argument("--protocols", action="store_true")
    args = parser.parse_args()
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    root = ROOT / stamp
    root.mkdir(parents=True, exist_ok=True)
    checks = Checks()
    if args.skip_main:
        with FC270.open(policy=SafetyPolicy(allow_shell=True)) as baseline_client:
            baseline = {
                label: baseline_client.read_file(path)
                for label, path in CONFIG_PATHS.items()
            }
        for label, blob in baseline.items():
            (root / f"{label}.orig").write_bytes(blob)
        cam_backup = "/data/exp_backup/existing"
    else:
        baseline, cam_backup = run_non_reboot_phase(checks, root)
        run_cli_smoke(checks)
        if args.vif_dump:
            run_vif_dump_phase(baseline, root, checks)
    if args.proxy:
        run_proxy_phase(checks, root)
    if args.protocols:
        run_protocol_phase(checks, root, baseline)
    if args.reboot:
        run_reboot_phase(checks, root, baseline, cam_backup)
    (root / "validation_results.json").write_text(
        json.dumps(checks.results, indent=2, default=str)
    )
    print(f"ALL VALIDATION CHECKS PASSED ({len(checks.results)} checks)")
    print(f"artifacts: {root}")
    print(f"camera safety backup: {cam_backup}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
