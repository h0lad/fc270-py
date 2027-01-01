from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from .errors import InvalidConfigError
from .safety import Permission, SafetyPolicy
from .uvc import UvcController


class MenuAction(StrEnum):

    UP = "up"
    DOWN = "down"
    LEFT = "left"
    RIGHT = "right"
    OK = "ok"
    BACK = "back"
    OPEN_CLOSE = "open_close"
    OPEN = "open"
    CLOSE = "close"


MENU_UNIT: Final[int] = 19
MENU_SELECTORS: Final[dict[str, int]] = {
    "up": 1,
    "down": 2,
    "left": 3,
    "right": 4,
    "ok": 5,
    "back": 6,
    "open_close": 7,
    "open": 8,
    "close": 9,
    "status": 10,
}
MENU_ACTION_NAMES: Final[tuple[str, ...]] = tuple(action.value for action in MenuAction)


@dataclass(frozen=True, slots=True)
class MenuState:

    raw: int

    @property
    def is_open(self) -> bool:
        return self.raw != 0


class MenuController:

    def __init__(
        self,
        uvc: UvcController,
        policy: SafetyPolicy,
        *,
        unit: int = MENU_UNIT,
    ) -> None:
        self.uvc = uvc
        self.policy = policy
        self.unit = int(unit)

    def status(self) -> MenuState:
        data = self.uvc.get_cur(self.unit, MENU_SELECTORS["status"], 1)
        return MenuState(raw=data[0])

    def press(self, action: str | MenuAction, value: int = 1) -> MenuState:
        try:
            normalized = MenuAction(action)
        except ValueError as exc:
            raise InvalidConfigError(f"unknown menu action {action!r}") from exc
        if value not in (0, 1):
            raise InvalidConfigError(f"menu action value must be 0 or 1, got {value!r}")
        self.policy.guard(
            Permission.CONFIG_WRITE,
            f"OSD menu action {normalized.value}",
        )
        self.uvc.set_cur(
            self.unit,
            MENU_SELECTORS[normalized.value],
            bytes([value]),
        )
        return self.status()

    def open(self) -> MenuState:
        return self.press(MenuAction.OPEN)

    def close(self) -> MenuState:
        return self.press(MenuAction.CLOSE)

    def toggle(self) -> MenuState:
        return self.press(MenuAction.OPEN_CLOSE)

    def up(self) -> MenuState:
        return self.press(MenuAction.UP)

    def down(self) -> MenuState:
        return self.press(MenuAction.DOWN)

    def left(self) -> MenuState:
        return self.press(MenuAction.LEFT)

    def right(self) -> MenuState:
        return self.press(MenuAction.RIGHT)

    def ok(self) -> MenuState:
        return self.press(MenuAction.OK)

    def back(self) -> MenuState:
        return self.press(MenuAction.BACK)

    def close_if_open(self) -> MenuState:
        state = self.status()
        if state.is_open:
            return self.close()
        return state
