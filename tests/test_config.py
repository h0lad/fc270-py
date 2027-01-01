from __future__ import annotations

import shlex
from pathlib import Path
from types import SimpleNamespace

import pytest

from ft270.config import (
    ApplyResult,
    ConfigDocuments,
    ConfigManager,
    ConfigPlan,
    FeatureStatus,
    RestorePlan,
    _build_config_script,
    _build_restore_script,
)
from ft270.constants import (
    CAMERA_BACKUP_DATA,
    CAMERA_BACKUP_SYSCONFIG,
    CAMERA_BACKUP_UCAM,
    DATA_CONFIG_PATH,
    SYSCONFIG_PATH,
    UCAM_CONFIG_PATH,
)
from ft270.errors import (
    BackupError,
    DangerousFeatureBlockedError,
    FileTransferError,
    InvalidConfigError,
    ProtocolError,
    ReadOnlyModeError,
    VerificationError,
)
from ft270.features import (
    FEATURES,
    ConfigFile,
    ConfigRef,
    FeatureKind,
    feature_expected_values,
)
from ft270.ini import IniDocument, KeyValueDocument
from ft270.safety import SafetyPolicy


def base_configs() -> dict[str, bytes]:
    ucam_sections = "\n".join(
        f"section_{index} = 0"
        for index in range(0)
    )
    ucam = (
        "[UCAM]\n"
        "uvc_s2_enable = 0\n"
        "uvc_c2_v150_enable = 0\n"
        "uvc_video_stream_max = 2\n"
        "s1_to_s2_entity_id_c1 = 0x0c\n"
        "s1_to_s2_entity_id_c2 = 0x0c\n"
        "[UAC]\nuac_samplepsec = 16000\n"
        "[UVC_C1_S1]\nuvc110_h265_enable = 0\n\n"
        "[UVC_C1_S2]\nuvc110_h265_enable = 0\n\n"
        "[UVC_C2_S1]\nuvc110_h265_enable = 0\n\n"
        "[UVC_C2_S2]\nuvc110_h265_enable = 0\n"
    )
    if ucam_sections:
        ucam += ucam_sections
    data = (
        "[Video]\n"
        "H265_Enable = 0\n"
        "UVC_V150_Enable = 0\n"
        "UVC_Stream2_Enable = 0\n"
        "UVC_BULK_EP_Enable = 0\n"
        "[Audio]\n"
        "Audio_Enable = 1\n"
        "Audio_Algorithm_Enable = 1\n"
        "Audio_Mode = MIC\n"
        "Mic_Mute = 0\n"
    )
    sysconfig = "brightness=5\nshutter=1\n"
    return {
        UCAM_CONFIG_PATH: ucam.encode(),
        DATA_CONFIG_PATH: data.encode(),
        SYSCONFIG_PATH: sysconfig.encode(),
    }


class FakeFiles:
    def __init__(self, files: dict[str, bytes]) -> None:
        self.files = files

    def read_text(self, path: str, **kwargs: object) -> str:
        if path not in self.files:
            raise FileTransferError(path)
        return self.files[path].decode()

    def probe(self, path: str) -> object:
        if path in self.files:
            return SimpleNamespace(ok=True, status_text="8 (ACK)")
        return SimpleNamespace(ok=False, status_text="10 (ERROR)")


class FakeConfigShell:
    def __init__(self, files: FakeFiles) -> None:
        self.files = files
        self.uploaded: list[str] = []
        self.executed: list[str] = []
        self.commands: list[str] = []
        self.cleanups = 0
        self.fail_upload = False
        self.fail_execute = False
        self.fail_predicate = None
        self.after_script = None
        self.reboot_error = False

    def upload_script(self, script: str, remote_path: str = "/dev/e") -> str:
        if self.fail_upload:
            raise ProtocolError("upload failed")
        self.uploaded.append(script)
        return remote_path

    def _execute_script_unchecked(self, remote_path: str = "/dev/e") -> None:
        if self.fail_execute:
            raise ProtocolError("execute failed")
        script = self.uploaded[-1]
        if self.fail_predicate is not None and self.fail_predicate(script):
            raise ProtocolError("script failed")
        self.executed.append(script)
        self._run(script)
        if self.after_script is not None:
            self.after_script(self, script)

    def _run(self, script: str) -> None:
        for raw in script.splitlines():
            line = raw.strip()
            if line.startswith("setini "):
                tokens = shlex.split(self._substitute_vars(line))
                _, path, section, key, value = tokens
                doc = IniDocument.parse(self.files.files[path].decode())
                doc.set(section, key, value)
                self.files.files[path] = doc.render().encode()
            elif line.startswith("setkv "):
                tokens = shlex.split(self._substitute_vars(line))
                _, path, key, value = tokens
                doc = KeyValueDocument.parse(self.files.files[path].decode())
                doc.set(key, value)
                self.files.files[path] = doc.render().encode()
            elif line.startswith("cp "):
                tokens = shlex.split(self._substitute_vars(line))
                source, target = tokens[1], tokens[2]
                if source in self.files.files:
                    self.files.files[target] = self.files.files[source]
                else:
                    self.files.files[target] = b""

    def _substitute_vars(self, line: str) -> str:
        return (
            line.replace('"$UC"', UCAM_CONFIG_PATH)
            .replace('"$DC"', DATA_CONFIG_PATH)
            .replace('"$SC"', SYSCONFIG_PATH)
        )

    def cleanup(self) -> None:
        self.cleanups += 1

    def _send_camera_command(self, command: str) -> bytearray:
        self.commands.append(command)
        if self.reboot_error:
            raise ProtocolError("reboot failed")
        return bytearray(2048)


def make_manager(
    policy: SafetyPolicy | None = None,
    files: dict[str, bytes] | None = None,
) -> tuple[ConfigManager, FakeFiles, FakeConfigShell]:
    fake_files = FakeFiles(files if files is not None else base_configs())
    shell = FakeConfigShell(fake_files)
    policy = policy if policy is not None else SafetyPolicy(
        allow_config_writes=True,
        allow_experimental=True,
        allow_dangerous=True,
        allow_network=True,
        allow_reboot=True,
        confirm=lambda _: True,
    )
    manager = ConfigManager(fake_files, shell, policy)
    return manager, fake_files, shell


def test_config_dataclasses_and_documents() -> None:
    docs = ConfigDocuments(
        ucam=IniDocument.parse("[A]\nk = v\n"),
        data=IniDocument.parse("[B]\nx = 1\n"),
        sysconfig=KeyValueDocument.parse("s=2\n"),
    )
    assert docs.get(ConfigRef(ConfigFile.UCAM, "A", "k")) == "v"
    assert docs.get(ConfigRef(ConfigFile.DATA, "B", "x")) == "1"
    assert docs.get(ConfigRef(ConfigFile.SYSCONFIG, None, "s")) == "2"
    status = FeatureStatus({"h265": "1", "uvc15": "0", "stream2": "mixed"})
    assert status.get("h265") == "1"
    assert status.get("missing") is None
    assert status.enabled("h265") is True
    assert status.enabled("uvc15") is False
    assert status.enabled("stream2") is None
    assert status.h265 is True
    assert status.uvc15 is False
    assert status.stream2 is None
    assert status.bulk is None
    assert status.audio_sample_rate is None
    assert status.as_dict()["h265"] == "1"
    ref1 = ConfigRef(ConfigFile.DATA, "Video", "H265_Enable")
    plan = ConfigPlan(
        changes={"h265": "1"},
        expected={ref1: "1", ConfigRef(ConfigFile.SYSCONFIG, None, "brightness"): "5"},
        projected={"h265": True},
        requires=frozenset(),
    )
    summary = plan.summary()
    assert "h265 -> 1" in summary
    assert "data:[Video].H265_Enable = 1" in summary
    assert "sysconfig:brightness = 5" in summary
    restore = RestorePlan(sources=("a", "b"), targets=("c", "d"))
    assert restore.summary() == "a -> c\nb -> d"


def test_read_documents_status_branches() -> None:
    manager, fake_files, _ = make_manager()
    docs = manager.read_documents()
    status = manager.status(docs)
    assert status.h265 is False
    assert status.uvc15 is False
    assert status.stream2 is None
    assert status.bulk is None
    assert status.audio_sample_rate == "16000"
    assert status.enabled("brightness") is None
    assert manager.read_status().values["h265"] == "0"

    ucam_text = fake_files.files[UCAM_CONFIG_PATH].decode()
    data_text = fake_files.files[DATA_CONFIG_PATH].decode()
    mixed_ucam = ucam_text.replace(
        "[UVC_C1_S1]\nuvc110_h265_enable = 0",
        "[UVC_C1_S1]\nuvc110_h265_enable = 1",
    )
    fake_files.files[UCAM_CONFIG_PATH] = mixed_ucam.encode()
    assert manager.read_status().values["h265"] == "mixed"
    fake_files.files[DATA_CONFIG_PATH] = data_text.replace(
        "H265_Enable = 0\n", ""
    ).encode()
    assert manager.read_status().h265 is None
    fake_files.files[UCAM_CONFIG_PATH] = ucam_text.encode()
    fake_files.files[DATA_CONFIG_PATH] = data_text.replace(
        "H265_Enable = 0", "H265_Enable = weird"
    ).encode()
    assert manager.read_status().values["h265"] == "mixed"
    fake_files.files[DATA_CONFIG_PATH] = data_text.encode()


    full_ucam = IniDocument()
    full_data = IniDocument()
    full_sys = KeyValueDocument()
    for name, definition in FEATURES.items():
        if definition.kind is FeatureKind.BOOLEAN:
            _, expected = feature_expected_values(name, True)
            for ref, value in expected.items():
                if ref.file is ConfigFile.UCAM:
                    full_ucam.set(ref.section or "", ref.key, value)
                elif ref.file is ConfigFile.DATA:
                    full_data.set(ref.section or "", ref.key, value)
                else:
                    full_sys.set(ref.key, value)
        else:
            for ref in definition.refs:
                value = "1"
                if definition.allowed:
                    value = definition.allowed[0]
                elif definition.kind is FeatureKind.STRING:
                    value = "MIC"
                if ref.file is ConfigFile.UCAM:
                    full_ucam.set(ref.section or "", ref.key, value)
                elif ref.file is ConfigFile.DATA:
                    full_data.set(ref.section or "", ref.key, value)
                else:
                    full_sys.set(ref.key, value)
    fake_files.files[UCAM_CONFIG_PATH] = full_ucam.render().encode()
    fake_files.files[DATA_CONFIG_PATH] = full_data.render().encode()
    fake_files.files[SYSCONFIG_PATH] = full_sys.render().encode()
    full_status = manager.read_status()
    assert full_status.h265 is True


def test_resolve_changes_validation_conflict_and_requirements(monkeypatch: pytest.MonkeyPatch) -> None:
    manager, fake_files, _ = make_manager()
    docs = manager.read_documents()
    with pytest.raises(InvalidConfigError):
        manager.plan({})
    with pytest.raises(InvalidConfigError):
        manager.plan({"does_not_exist": True})
    with pytest.raises(DangerousFeatureBlockedError):
        manager.plan({"dfu_enable": True})
    plan = manager.plan({"h265": "on"})
    assert plan.changes == {"h265": "1"}
    assert plan.requires == frozenset({"config_write", "experimental"})
    assert plan.projected["h265"] is True
    plan_rndis = manager.plan({"usb_rndis_enable": "1"})
    assert plan_rndis.requires == frozenset({"config_write", "dangerous", "network"})
    plan_speed = manager.plan({"usb_speed_max": "5"})
    assert plan_speed.requires == frozenset({"config_write", "dangerous"})

    fake_files.files[DATA_CONFIG_PATH] = fake_files.files[DATA_CONFIG_PATH].replace(
        b"UVC_V150_Enable = 0", b"UVC_V150_Enable = 1"
    )
    fake_files.files[UCAM_CONFIG_PATH] = fake_files.files[UCAM_CONFIG_PATH].replace(
        b"uvc_c2_v150_enable = 0", b"uvc_c2_v150_enable = 1"
    )
    with pytest.raises(Exception):
        manager.plan({"stream2": True})

    from ft270 import features as features_module

    ref = ConfigRef(ConfigFile.DATA, "Audio", "Audio_Enable")
    definition_a = features_module.FeatureDefinition(
        name="temp_a",
        title="a",
        description="a",
        risk=features_module.RiskLevel.CAUTION,
        kind=FeatureKind.STRING,
        refs=(ref,),
    )
    definition_b = features_module.FeatureDefinition(
        name="temp_b",
        title="b",
        description="b",
        risk=features_module.RiskLevel.CAUTION,
        kind=FeatureKind.STRING,
        refs=(ref,),
    )
    monkeypatch.setitem(FEATURES, "temp_a", definition_a)
    monkeypatch.setitem(FEATURES, "temp_b", definition_b)
    with pytest.raises(InvalidConfigError):
        manager._resolve_changes(docs, {"temp_a": "x", "temp_b": "y"})


def test_script_builders() -> None:
    refs = {
        ConfigRef(ConfigFile.UCAM, "UCAM", "uvc_s2_enable"): "0",
        ConfigRef(ConfigFile.DATA, "Video", "H265_Enable"): "1",
        ConfigRef(ConfigFile.SYSCONFIG, None, "brightness"): "5",
    }
    script = _build_config_script(refs)
    assert "setini \"$UC\" UCAM uvc_s2_enable 0" in script
    assert "setini \"$DC\" Video H265_Enable 1" in script
    assert "setkv \"$SC\" brightness 5" in script
    assert "cp \"$UC\" /data/exp_backup/ft270_ucam_config.ini" in script
    restore = _build_restore_script()
    assert f"cp {CAMERA_BACKUP_UCAM} {UCAM_CONFIG_PATH}" in restore
    assert f"cp {CAMERA_BACKUP_DATA} {DATA_CONFIG_PATH}" in restore
    assert f"cp {CAMERA_BACKUP_SYSCONFIG} {SYSCONFIG_PATH}" in restore


def test_guard_plan_and_run_script_edge_paths() -> None:
    manager, _, shell = make_manager(policy=SafetyPolicy.read_only())
    plan = ConfigPlan(
        changes={"brightness": "7"},
        expected={},
        projected={},
        requires=frozenset(),
    )
    with pytest.raises(ReadOnlyModeError):
        manager._guard_plan(plan, reboot=False)
    writer = make_manager(policy=SafetyPolicy(allow_config_writes=True))[0]
    with pytest.raises(Exception):
        writer._guard_plan(
            ConfigPlan(
                changes={"h265": "1"},
                expected={},
                projected={},
                requires=frozenset(),
            ),
            reboot=False,
        )
    no_network = make_manager(
        policy=SafetyPolicy(
            allow_config_writes=True,
            allow_dangerous=True,
            confirm=lambda _: True,
        )
    )[0]
    with pytest.raises(Exception):
        no_network._guard_plan(
            ConfigPlan(
                changes={"usb_rndis_enable": "1"},
                expected={},
                projected={},
                requires=frozenset(),
            ),
            reboot=False,
        )
    no_reboot = make_manager(policy=SafetyPolicy(allow_config_writes=True))[0]
    with pytest.raises(Exception):
        no_reboot._guard_plan(plan, reboot=True)

    manager_ok, _, shell_ok = make_manager()
    shell_ok.fail_execute = True
    with pytest.raises(ProtocolError):
        manager_ok._run_script("#!/bin/sh\n")
    assert shell_ok.cleanups >= 1
    shell_ok.fail_execute = False
    shell_ok.fail_upload = True
    with pytest.raises(ProtocolError):
        manager_ok._run_script("#!/bin/sh\n")
    assert shell_ok.cleanups >= 1


def test_apply_changes_success_backup_and_reboot(tmp_path: Path) -> None:
    manager, files, shell = make_manager()
    result = manager.apply_changes(
        {"h265": "on"},
        reboot=True,
        local_backup_dir=tmp_path / "local",
    )
    assert isinstance(result, ApplyResult)
    assert result.applied
    assert result.verified
    assert result.rebooted
    assert result.camera_backup == (
        CAMERA_BACKUP_UCAM,
        CAMERA_BACKUP_DATA,
        CAMERA_BACKUP_SYSCONFIG,
    )
    assert result.local_backup is not None
    local_dir = Path(result.local_backup)
    assert (local_dir / "ucam_config.ini").exists()
    assert (local_dir / "config.ini").exists()
    assert (local_dir / "sysconfig").exists()
    assert shell.commands[-1] == "reboot"
    assert files.files[CAMERA_BACKUP_UCAM]
    docs = manager.read_documents()
    assert docs.get(ConfigRef(ConfigFile.DATA, "Video", "H265_Enable")) == "1"
    assert docs.ucam.get("UVC_C1_S1", "uvc110_h265_enable") == "1"

    shell.reboot_error = True
    result2 = manager.set_feature("h265", "0", apply=True, reboot=True)
    assert isinstance(result2, ApplyResult)
    assert result2.rebooted is True
    assert result2.local_backup is None
    plan = manager.set_feature("h265", "1")
    assert isinstance(plan, ConfigPlan)
    plans = manager.set_features({"h265": "0"}, apply=True)
    assert isinstance(plans, ApplyResult)
    dry_multi = manager.set_features({"h265": "1"})
    assert isinstance(dry_multi, ConfigPlan)

    shell.reboot_error = False
    count_before = len(shell.commands)
    result3 = manager.apply_changes({"h265": "1"}, reboot=False)
    assert result3.rebooted is False
    assert len(shell.commands) == count_before


def test_apply_verification_failure_restores_and_restore_failure() -> None:
    manager, files, shell = make_manager()
    original = bytes(files.files[DATA_CONFIG_PATH])

    def corrupt(_shell: FakeConfigShell, _script: str) -> None:
        text = files.files[DATA_CONFIG_PATH].decode()
        files.files[DATA_CONFIG_PATH] = text.replace(
            "H265_Enable = 1", "H265_Enable = 0"
        ).encode()

    shell.after_script = corrupt
    with pytest.raises(VerificationError) as exc_info:
        manager.apply_changes({"h265": "1"})
    assert "backup restored" in str(exc_info.value)
    assert files.files[DATA_CONFIG_PATH] == original

    class RestoreFailShell(FakeConfigShell):
        pass

    manager2, files2, shell2 = make_manager()
    original2 = bytes(files2.files[DATA_CONFIG_PATH])

    def corrupt2(inner_shell: FakeConfigShell, script: str) -> None:
        if "rm -f /dev/e" in script or "H265" in script or "H265_Enable" in script:
            text = files2.files[DATA_CONFIG_PATH].decode()
            files2.files[DATA_CONFIG_PATH] = text.replace(
                "H265_Enable = 1", "H265_Enable = 0"
            ).encode()

    shell2.after_script = corrupt2
    shell2.fail_predicate = lambda script: script.startswith(
        "#!/bin/sh\ncp /data/exp_backup"
    )
    with pytest.raises(VerificationError) as exc2:
        manager2.apply_changes({"h265": "1"})
    assert "backup restore failed" in str(exc2.value)


def test_local_backup_and_plan_restore_and_restore_backup(tmp_path: Path) -> None:
    manager, files, shell = make_manager()
    result = manager.apply_changes({"h265": "1"}, local_backup_dir=tmp_path)
    assert result.local_backup is not None

    empty_manager, _, _ = make_manager()
    with pytest.raises(BackupError) as exc:
        empty_manager.plan_restore()
    assert "missing or unreadable" in str(exc.value)

    files.files[CAMERA_BACKUP_UCAM] = base_configs()[UCAM_CONFIG_PATH]
    files.files[CAMERA_BACKUP_DATA] = base_configs()[DATA_CONFIG_PATH]
    files.files[CAMERA_BACKUP_SYSCONFIG] = base_configs()[SYSCONFIG_PATH]
    plan = manager.plan_restore()
    assert plan.sources == (CAMERA_BACKUP_UCAM, CAMERA_BACKUP_DATA, CAMERA_BACKUP_SYSCONFIG)
    assert plan.targets == (UCAM_CONFIG_PATH, DATA_CONFIG_PATH, SYSCONFIG_PATH)
    restored = manager.restore_backup(reboot=False)
    assert restored == plan
    assert manager.read_documents().get(ConfigRef(ConfigFile.DATA, "Video", "H265_Enable")) == "0"
    manager.restore_backup(reboot=True)
    assert shell.commands[-1] == "reboot"
    shell.reboot_error = True
    manager.restore_backup(reboot=True)
    shell.reboot_error = False

    readonly_manager, _, _ = make_manager(policy=SafetyPolicy.read_only())
    with pytest.raises(Exception):
        readonly_manager.restore_backup()

    no_reboot_manager, _, _ = make_manager(policy=SafetyPolicy(allow_config_writes=True))
    with pytest.raises(Exception):
        no_reboot_manager.restore_backup(reboot=True)

    files.files[CAMERA_BACKUP_UCAM] = b"; empty\n"
    files.files[CAMERA_BACKUP_DATA] = b"; empty\n"
    with pytest.raises(VerificationError):
        manager.restore_backup()

    shell.cleanups = 0
