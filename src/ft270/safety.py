from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum

from .errors import (
    ConfirmationDeniedError,
    ConfirmationRequiredError,
    DangerousFeatureBlockedError,
    ReadOnlyModeError,
    UnsafeConfigurationError,
)


class Permission(StrEnum):

    CONFIG_WRITE = "config_write"
    SHELL = "shell"
    REBOOT = "reboot"
    EXPERIMENTAL = "experimental"
    DANGEROUS = "dangerous"
    NETWORK = "network"
    FLASH = "flash"


class RiskLevel(StrEnum):

    SAFE = "safe"
    CAUTION = "caution"
    EXPERIMENTAL = "experimental"
    DANGEROUS = "dangerous"
    FORBIDDEN = "forbidden"


@dataclass(frozen=True, slots=True)
class UnsafeCombination:

    features: frozenset[str]
    reason: str


UNSAFE_COMBINATIONS: tuple[UnsafeCombination, ...] = (
    UnsafeCombination(
        frozenset({"uvc15", "stream2"}),
        "UVC 1.5 together with Stream 2 broke USB enumeration on FC270-4K",
    ),
    UnsafeCombination(
        frozenset({"h265", "uvc15", "stream2", "bulk"}),
        "Combined H.265, UVC 1.5, Stream 2 and bulk endpoints caused a boot loop",
    ),
    UnsafeCombination(
        frozenset({"h265", "stream2"}),
        "H.265 together with Stream 2 is an untested risky descriptor combination",
    ),
    UnsafeCombination(
        frozenset({"stream2", "bulk"}),
        "Stream 2 together with bulk endpoints is an untested risky USB combination",
    ),
    UnsafeCombination(
        frozenset({"sfb_hid_mode", "hid_custom_enable"}),
        "SFB HID mode and the custom HID interface both claim HID gadget resources",
    ),
)


FORBIDDEN_OPERATIONS: dict[str, str] = {
    "dfu_mode": "DFU mode can overwrite boot partitions and is blocked permanently",
    "ufu_mode": "UFU upgrade mode can overwrite firmware and is blocked permanently",
    "zte_upgrade": "ZTE HID upgrade writes NAND and UBI and is blocked permanently",
    "xu_upgrade": "UVC XU upgrade rewrites firmware and is blocked permanently",
    "flash_firmware": "Firmware flashing is intentionally not implemented",
    "write_mtd": "Raw MTD writes can destroy the bootloader and are blocked permanently",
    "write_uboot_env": "Rewriting U-Boot environment can prevent boot and is blocked",
    "hid_update": "HID upgrade commands erase and rewrite NAND and UBI and are blocked",
    "net_upgrade_flag": "Setting the U-Boot network upgrade flag can replace firmware and is blocked",
    "ubi_update": "Direct UBI volume updates can destroy firmware and are blocked",
    "nand_write": "Raw NAND writes can destroy the bootloader and are blocked",
    "mtd_erase": "Erasing MTD partitions can destroy bootloaders and is blocked",
    "serial_write": "Writing the serial number through HID class D is blocked",
    "hid_upload": "Raw HID upload frames can overwrite firmware and are blocked",
}


@dataclass(frozen=True, slots=True)
class SafetyPolicy:

    allow_config_writes: bool = False
    allow_shell: bool = False
    allow_reboot: bool = False
    allow_experimental: bool = False
    allow_dangerous: bool = False
    allow_network: bool = False
    allow_flash: bool = False
    require_confirmation: bool = True
    confirm: Callable[[str], bool] | None = field(default=None, repr=False)

    @classmethod
    def read_only(cls) -> SafetyPolicy:
        return cls()

    @classmethod
    def config_writer(cls) -> SafetyPolicy:
        return cls(allow_config_writes=True)

    @classmethod
    def local_developer(
        cls,
        *,
        allow_experimental: bool = True,
        allow_dangerous: bool = False,
        allow_network: bool = False,
        allow_reboot: bool = True,
        allow_shell: bool = True,
        confirm: Callable[[str], bool] | None = None,
    ) -> SafetyPolicy:
        return cls(
            allow_config_writes=True,
            allow_shell=allow_shell,
            allow_reboot=allow_reboot,
            allow_experimental=allow_experimental,
            allow_dangerous=allow_dangerous,
            allow_network=allow_network,
            require_confirmation=True,
            confirm=confirm,
        )

    def _permission_enabled(self, permission: Permission) -> bool:
        mapping = {
            Permission.CONFIG_WRITE: self.allow_config_writes,
            Permission.SHELL: self.allow_shell,
            Permission.REBOOT: self.allow_reboot,
            Permission.EXPERIMENTAL: self.allow_experimental,
            Permission.DANGEROUS: self.allow_dangerous,
            Permission.NETWORK: self.allow_network,
            Permission.FLASH: self.allow_flash,
        }
        return mapping[permission]

    def _needs_confirmation(self, permission: Permission) -> bool:
        return permission in {
            Permission.EXPERIMENTAL,
            Permission.DANGEROUS,
            Permission.NETWORK,
            Permission.FLASH,
        }

    def guard(
        self,
        permission: Permission,
        description: str,
        *,
        force_confirm: bool = False,
    ) -> None:
        if not self._permission_enabled(permission):
            raise ReadOnlyModeError(
                f"{permission.value} is disabled by the safety policy: {description}"
            )
        if self.require_confirmation and (
            force_confirm or self._needs_confirmation(permission)
        ):
            if self.confirm is None:
                raise ConfirmationRequiredError(
                    f"confirmation callback required for {permission.value}: {description}"
                )
            if not self.confirm(description):
                raise ConfirmationDeniedError(
                    f"confirmation declined for {permission.value}: {description}"
                )

    def guard_risk(self, risk: RiskLevel, description: str) -> None:
        if risk is RiskLevel.FORBIDDEN:
            raise DangerousFeatureBlockedError(description)
        if risk is RiskLevel.DANGEROUS:
            self.guard(Permission.DANGEROUS, description)
        elif risk is RiskLevel.EXPERIMENTAL:
            self.guard(Permission.EXPERIMENTAL, description)
        elif risk is RiskLevel.CAUTION:
            self.guard(Permission.CONFIG_WRITE, description)

    def guard_forbidden(self, operation: str) -> None:
        reason = FORBIDDEN_OPERATIONS.get(operation, "operation is permanently blocked")
        raise DangerousFeatureBlockedError(f"{operation} is blocked: {reason}")

    def validate_combination(self, enabled: Mapping[str, bool] | Iterable[str]) -> None:
        if isinstance(enabled, Mapping):
            active = frozenset(name for name, value in enabled.items() if value)
        else:
            active = frozenset(enabled)
        for combination in UNSAFE_COMBINATIONS:
            if combination.features <= active:
                names = ", ".join(sorted(combination.features))
                raise UnsafeConfigurationError(
                    f"unsafe feature combination {{{names}}}: {combination.reason}"
                )

    def require_config_write(self, description: str = "camera configuration") -> None:
        self.guard(Permission.CONFIG_WRITE, description)
