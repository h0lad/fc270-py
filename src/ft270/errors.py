from __future__ import annotations


class FC270Error(Exception):
    pass


class DeviceNotFoundError(FC270Error):
    pass


class TransportError(FC270Error):
    pass


class PermissionDeniedError(FC270Error):
    pass


class ProtocolError(FC270Error):
    pass


class CrcError(ProtocolError):
    pass


class FileTransferError(FC270Error):
    pass


class FileTooLargeError(FileTransferError):
    pass


class ConfigError(FC270Error):
    pass


class InvalidConfigError(ConfigError):
    pass


class VerificationError(ConfigError):
    pass


class BackupError(ConfigError):
    pass


class SafetyError(FC270Error):
    pass


class ReadOnlyModeError(SafetyError):
    pass


class ConfirmationRequiredError(SafetyError):
    pass


class ConfirmationDeniedError(SafetyError):
    pass


class UnsafeConfigurationError(SafetyError):
    pass


class DangerousFeatureBlockedError(SafetyError):
    pass


class RemoteCommandError(FC270Error):

    def __init__(self, message: str, result: object | None = None) -> None:
        super().__init__(message)
        self.result = result


class UvcError(FC270Error):
    pass


class UnsupportedFeatureError(FC270Error):
    pass


class ProxyError(FC270Error):
    pass
