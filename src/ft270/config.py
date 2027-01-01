from __future__ import annotations

import datetime
import shlex
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from .constants import (
    CAMERA_BACKUP_DATA,
    CAMERA_BACKUP_SYSCONFIG,
    CAMERA_BACKUP_UCAM,
    CAMERA_TEMP_SCRIPT,
    DATA_CONFIG_PATH,
    SYSCONFIG_PATH,
    UCAM_CONFIG_PATH,
)
from .errors import (
    BackupError,
    DangerousFeatureBlockedError,
    FC270Error,
    InvalidConfigError,
    VerificationError,
)
from .features import (
    FEATURES,
    ConfigFile,
    ConfigRef,
    FeatureKind,
    feature_expected_values,
    parse_bool_value,
)
from .files import RemoteFileSystem
from .ini import IniDocument, KeyValueDocument
from .safety import Permission, RiskLevel, SafetyPolicy
from .shell import RemoteShell


@dataclass(slots=True)
class ConfigDocuments:

    ucam: IniDocument
    data: IniDocument
    sysconfig: KeyValueDocument

    def get(self, ref: ConfigRef) -> str | None:
        if ref.file is ConfigFile.UCAM:
            return self.ucam.get(ref.section or "", ref.key)
        if ref.file is ConfigFile.DATA:
            return self.data.get(ref.section or "", ref.key)
        return self.sysconfig.get(ref.key)


@dataclass(frozen=True, slots=True)
class FeatureStatus:

    values: dict[str, str | None]

    def get(self, name: str) -> str | None:
        return self.values.get(name)

    def enabled(self, name: str) -> bool | None:
        value = self.values.get(name)
        if value == "1":
            return True
        if value == "0":
            return False
        return None

    @property
    def h265(self) -> bool | None:
        return self.enabled("h265")

    @property
    def uvc15(self) -> bool | None:
        return self.enabled("uvc15")

    @property
    def stream2(self) -> bool | None:
        return self.enabled("stream2")

    @property
    def bulk(self) -> bool | None:
        return self.enabled("bulk")

    @property
    def audio_sample_rate(self) -> str | None:
        return self.values.get("audio_sample_rate")

    def as_dict(self) -> dict[str, str | None]:
        return dict(self.values)


@dataclass(frozen=True, slots=True)
class ConfigPlan:

    changes: dict[str, str]
    expected: dict[ConfigRef, str]
    projected: dict[str, bool]
    requires: frozenset[Permission]

    def summary(self) -> str:
        lines = [f"{name} -> {value}" for name, value in self.changes.items()]
        for ref, value in self.expected.items():
            section = f"[{ref.section}]." if ref.section else ""
            lines.append(f"  {ref.file.value}:{section}{ref.key} = {value}")
        return "\n".join(lines)


@dataclass(frozen=True, slots=True)
class ApplyResult:

    plan: ConfigPlan
    applied: bool
    verified: bool
    rebooted: bool
    camera_backup: tuple[str, ...]
    local_backup: str | None


@dataclass(frozen=True, slots=True)
class RestorePlan:

    sources: tuple[str, ...]
    targets: tuple[str, ...]

    def summary(self) -> str:
        return "\n".join(
            f"{source} -> {target}"
            for source, target in zip(self.sources, self.targets, strict=True)
        )


def _build_config_script(expected: Mapping[ConfigRef, str]) -> str:
    lines = [
        "#!/bin/sh",
        "UC=/customer/ucam_config.ini",
        "DC=/data/config.ini",
        "SC=/data/sysconfig",
        "BK=/data/exp_backup",
        'mkdir -p "$BK"',
        f'cp "$UC" {shlex.quote(CAMERA_BACKUP_UCAM)}',
        f'cp "$DC" {shlex.quote(CAMERA_BACKUP_DATA)}',
        f'cp "$SC" {shlex.quote(CAMERA_BACKUP_SYSCONFIG)}',
        "setini() {",
        '  f=$1',
        '  s=$2',
        '  k=$3',
        '  v=$4',
        "  awk -v s=\"$s\" -v k=\"$k\" -v v=\"$v\" '",
        "    BEGIN { sec=0; done=0 }",
        "    $0 == \"[\" s \"]\" { sec=1; print; next }",
        "    /^\\[/ {",
        "      if (sec && !done) { print k \" = \" v; done=1 }",
        "      sec=0",
        "      print",
        "      next",
        "    }",
        "    sec && $0 ~ (\"^[ \\t]*\" k \"[ \\t]*=\") { print k \" = \" v; done=1; next }",
        "    { print }",
        "    END { if (sec && !done) print k \" = \" v }",
        "  ' \"$f\" > \"$f.tmp\" && mv \"$f.tmp\" \"$f\"",
        "}",
        "setkv() {",
        "  f=$1",
        "  k=$2",
        "  v=$3",
        "  awk -v k=\"$k\" -v v=\"$v\" '",
        "    BEGIN { done=0 }",
        "    $0 ~ (\"^[ \\t]*\" k \"[ \\t]*=\") { print k \"=\" v; done=1; next }",
        "    { print }",
        "    END { if (!done) print k \"=\" v }",
        "  ' \"$f\" > \"$f.tmp\" && mv \"$f.tmp\" \"$f\"",
        "}",
    ]
    for ref, value in expected.items():
        target = {
            ConfigFile.UCAM: '"$UC"',
            ConfigFile.DATA: '"$DC"',
            ConfigFile.SYSCONFIG: '"$SC"',
        }[ref.file]
        if ref.file is ConfigFile.SYSCONFIG:
            lines.append(
                f"setkv {target} {shlex.quote(ref.key)} {shlex.quote(value)}"
            )
        else:
            lines.append(
                f"setini {target} {shlex.quote(ref.section or '')} "
                f"{shlex.quote(ref.key)} {shlex.quote(value)}"
            )
    lines.append("sync")
    return "\n".join(lines) + "\n"


def _build_restore_script() -> str:
    return "\n".join(
        [
            "#!/bin/sh",
            f"cp {shlex.quote(CAMERA_BACKUP_UCAM)} {shlex.quote(UCAM_CONFIG_PATH)}",
            f"cp {shlex.quote(CAMERA_BACKUP_DATA)} {shlex.quote(DATA_CONFIG_PATH)}",
            f"cp {shlex.quote(CAMERA_BACKUP_SYSCONFIG)} {shlex.quote(SYSCONFIG_PATH)}",
            "sync",
        ]
    ) + "\n"


class ConfigManager:

    def __init__(
        self,
        files: RemoteFileSystem,
        shell: RemoteShell,
        policy: SafetyPolicy,
    ) -> None:
        self.files = files
        self.shell = shell
        self.policy = policy

    def read_documents(self) -> ConfigDocuments:
        ucam_text = self.files.read_text(UCAM_CONFIG_PATH)
        data_text = self.files.read_text(DATA_CONFIG_PATH)
        sysconfig_text = self.files.read_text(SYSCONFIG_PATH)
        return ConfigDocuments(
            ucam=IniDocument.parse(ucam_text),
            data=IniDocument.parse(data_text),
            sysconfig=KeyValueDocument.parse(sysconfig_text),
        )

    def status(self, documents: ConfigDocuments | None = None) -> FeatureStatus:
        docs = documents if documents is not None else self.read_documents()
        values: dict[str, str | None] = {}
        for name, definition in FEATURES.items():
            if definition.kind is FeatureKind.BOOLEAN:
                states: list[str] = []
                missing = False
                for bool_ref in definition.bool_refs:
                    raw = docs.get(bool_ref.ref)
                    if raw is None:
                        missing = True
                        states.append("")
                    elif raw == bool_ref.on:
                        states.append("1")
                    elif raw == bool_ref.off:
                        states.append("0")
                    else:
                        states.append(raw)
                if missing:
                    values[name] = None
                elif all(state == "1" for state in states):
                    values[name] = "1"
                elif all(state == "0" for state in states):
                    values[name] = "0"
                else:
                    values[name] = "mixed"
            else:
                ref = definition.refs[0]
                values[name] = docs.get(ref)
        return FeatureStatus(values=values)

    def read_status(self) -> FeatureStatus:
        return self.status()

    def _resolve_changes(
        self,
        documents: ConfigDocuments,
        changes: Mapping[str, object],
    ) -> ConfigPlan:
        if not changes:
            raise InvalidConfigError("no configuration changes requested")
        normalized: dict[str, str] = {}
        expected: dict[ConfigRef, str] = {}
        requires: set[Permission] = {Permission.CONFIG_WRITE}
        for name, value in changes.items():
            definition = FEATURES.get(name)
            if definition is None:
                raise InvalidConfigError(f"unknown feature {name!r}")
            if definition.risk is RiskLevel.FORBIDDEN:
                raise DangerousFeatureBlockedError(
                    f"feature {name!r} is permanently blocked: {definition.description}"
                )
            norm, entries = feature_expected_values(name, value)
            normalized[name] = norm
            if definition.risk is RiskLevel.DANGEROUS:
                requires.add(Permission.DANGEROUS)
                if name == "usb_rndis_enable":
                    requires.add(Permission.NETWORK)
            elif definition.risk is RiskLevel.EXPERIMENTAL:
                requires.add(Permission.EXPERIMENTAL)
            for ref, expected_value in entries.items():
                previous = expected.get(ref)
                if previous is not None and previous != expected_value:
                    raise InvalidConfigError(
                        f"conflicting values for {ref.file.value}:{ref.key}"
                    )
                expected[ref] = expected_value
        status = self.status(documents)
        projected: dict[str, bool] = {}
        for name, definition in FEATURES.items():
            if definition.kind is FeatureKind.BOOLEAN:
                projected[name] = status.enabled(name) is True
        for name, value in normalized.items():
            definition = FEATURES[name]
            if definition.kind is FeatureKind.BOOLEAN:
                projected[name] = parse_bool_value(value)
        self.policy.validate_combination(projected)
        return ConfigPlan(
            changes=normalized,
            expected=expected,
            projected=projected,
            requires=frozenset(requires),
        )

    def plan(self, changes: Mapping[str, object]) -> ConfigPlan:
        documents = self.read_documents()
        return self._resolve_changes(documents, changes)

    def _run_script(self, script: str) -> None:
        self.shell.upload_script(script, CAMERA_TEMP_SCRIPT)
        try:
            self.shell._execute_script_unchecked(CAMERA_TEMP_SCRIPT)
        finally:
            self.shell.cleanup()

    def _local_backup(
        self,
        directory: str | Path,
        documents_text: tuple[str, str, str],
    ) -> str:
        stamp = datetime.datetime.now(datetime.UTC).strftime("%Y%m%dT%H%M%SZ")
        target = Path(directory) / stamp
        target.mkdir(parents=True, exist_ok=True)
        names = ("ucam_config.ini", "config.ini", "sysconfig")
        for name, text in zip(names, documents_text, strict=True):
            (target / name).write_text(text)
        return str(target)

    def _guard_plan(self, plan: ConfigPlan, *, reboot: bool) -> None:
        self.policy.require_config_write("camera configuration apply")
        for name in plan.changes:
            definition = FEATURES[name]
            self.policy.guard_risk(
                definition.risk,
                f"change feature {name} to {plan.changes[name]}",
            )
            if name == "usb_rndis_enable" and plan.changes[name] == "1":
                self.policy.guard(
                    Permission.NETWORK,
                    "RNDIS exposes an unauthenticated telnet root shell",
                )
        if reboot:
            self.policy.guard(Permission.REBOOT, "reboot after configuration apply")

    def apply_changes(
        self,
        changes: Mapping[str, object],
        *,
        reboot: bool = False,
        local_backup_dir: str | Path | None = None,
    ) -> ApplyResult:
        plan = self.plan(changes)
        self._guard_plan(plan, reboot=reboot)
        documents = self.read_documents()
        raw_texts = (
            documents.ucam.render(),
            documents.data.render(),
            documents.sysconfig.render(),
        )
        local_backup = None
        if local_backup_dir is not None:
            local_backup = self._local_backup(local_backup_dir, raw_texts)
        apply_script = _build_config_script(plan.expected)
        self._run_script(apply_script)
        after = self.read_documents()
        mismatches = [
            f"{ref.file.value}:{ref.key} expected {value!r} got {after.get(ref)!r}"
            for ref, value in plan.expected.items()
            if after.get(ref) != value
        ]
        if mismatches:
            try:
                self._run_script(_build_restore_script())
            except FC270Error as exc:
                raise VerificationError(
                    "config verification failed and backup restore failed: "
                    + " and ".join(mismatches)
                ) from exc
            raise VerificationError(
                "config verification failed, backup restored: " + " and ".join(mismatches)
            )
        rebooted = False
        if reboot:
            try:
                self.shell._send_camera_command("reboot")
            except (FC270Error, OSError):
                pass
            rebooted = True
        return ApplyResult(
            plan=plan,
            applied=True,
            verified=True,
            rebooted=rebooted,
            camera_backup=(
                CAMERA_BACKUP_UCAM,
                CAMERA_BACKUP_DATA,
                CAMERA_BACKUP_SYSCONFIG,
            ),
            local_backup=local_backup,
        )

    def set_feature(
        self,
        name: str,
        value: object,
        *,
        apply: bool = False,
        reboot: bool = False,
        local_backup_dir: str | Path | None = None,
    ) -> ConfigPlan | ApplyResult:
        changes = {name: value}
        if not apply:
            return self.plan(changes)
        return self.apply_changes(
            changes,
            reboot=reboot,
            local_backup_dir=local_backup_dir,
        )

    def set_features(
        self,
        changes: Mapping[str, object],
        *,
        apply: bool = False,
        reboot: bool = False,
        local_backup_dir: str | Path | None = None,
    ) -> ConfigPlan | ApplyResult:
        if not apply:
            return self.plan(changes)
        return self.apply_changes(
            changes,
            reboot=reboot,
            local_backup_dir=local_backup_dir,
        )

    def plan_restore(self) -> RestorePlan:
        sources = (
            CAMERA_BACKUP_UCAM,
            CAMERA_BACKUP_DATA,
            CAMERA_BACKUP_SYSCONFIG,
        )
        for source in sources:
            parsed = self.files.probe(source)
            if not parsed.ok:
                raise BackupError(
                    f"camera backup {source} is missing or unreadable: {parsed.status_text}"
                )
        return RestorePlan(
            sources=sources,
            targets=(UCAM_CONFIG_PATH, DATA_CONFIG_PATH, SYSCONFIG_PATH),
        )

    def restore_backup(self, *, reboot: bool = False) -> RestorePlan:
        plan = self.plan_restore()
        self.policy.require_config_write("restore camera configuration backup")
        if reboot:
            self.policy.guard(Permission.REBOOT, "reboot after restoring backup")
        self._run_script(_build_restore_script())
        documents = self.read_documents()
        if not documents.ucam.sections() or not documents.data.sections():
            raise VerificationError("restored configuration documents are empty")
        if reboot:
            try:
                self.shell._send_camera_command("reboot")
            except (FC270Error, OSError):
                pass
        return plan
