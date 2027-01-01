from __future__ import annotations

import pytest

from ft270.errors import InvalidConfigError, ReadOnlyModeError
from ft270.menu import (
    MENU_ACTION_NAMES,
    MENU_SELECTORS,
    MENU_UNIT,
    MenuAction,
    MenuController,
    MenuState,
)
from ft270.safety import SafetyPolicy


class FakeUvc:
    def __init__(self, status: int = 0, status_after_set: int | None = None) -> None:
        self.status = status
        self.status_after_set = status_after_set
        self.get_calls: list[tuple[int, int, int]] = []
        self.set_calls: list[tuple[int, int, bytes]] = []

    def get_cur(self, unit: int, selector: int, size: int) -> bytes:
        self.get_calls.append((unit, selector, size))
        return bytes([self.status])

    def set_cur(self, unit: int, selector: int, payload: bytes) -> int:
        self.set_calls.append((unit, selector, bytes(payload)))
        if self.status_after_set is not None:
            self.status = self.status_after_set
        return len(payload)


def test_menu_constants_and_state() -> None:
    assert MENU_UNIT == 19
    assert MENU_SELECTORS == {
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
    assert MENU_ACTION_NAMES == (
        "up",
        "down",
        "left",
        "right",
        "ok",
        "back",
        "open_close",
        "open",
        "close",
    )
    assert tuple(action.value for action in MenuAction) == MENU_ACTION_NAMES
    assert MenuState(0).is_open is False
    assert MenuState(1).is_open is True
    assert MenuState(0x03) == MenuState(3)


def test_status_reads_selector_with_default_read_only_policy() -> None:
    uvc = FakeUvc(status=1)
    controller = MenuController(uvc, SafetyPolicy())
    state = controller.status()
    assert state == MenuState(raw=1)
    assert state.is_open is True
    assert uvc.get_calls == [(MENU_UNIT, 10, 1)]
    assert uvc.set_calls == []


@pytest.mark.parametrize("value", [0, 1])
@pytest.mark.parametrize("action", MENU_ACTION_NAMES)
def test_press_with_string_action_writes_selector_and_returns_status(
    action: str,
    value: int,
) -> None:
    uvc = FakeUvc(status=0, status_after_set=value)
    controller = MenuController(uvc, SafetyPolicy.config_writer())
    state = controller.press(action, value)
    assert uvc.set_calls == [(MENU_UNIT, MENU_SELECTORS[action], bytes([value]))]
    assert uvc.get_calls == [(MENU_UNIT, 10, 1)]
    assert state == MenuState(raw=value)


@pytest.mark.parametrize("action", list(MenuAction))
def test_press_with_enum_action(action: MenuAction) -> None:
    uvc = FakeUvc(status=0, status_after_set=1)
    controller = MenuController(uvc, SafetyPolicy.config_writer())
    state = controller.press(action)
    assert uvc.set_calls == [(MENU_UNIT, MENU_SELECTORS[action.value], b"\x01")]
    assert state == MenuState(raw=1)


@pytest.mark.parametrize("action", ["bogus", "STATUS", "", "menu"])
def test_press_rejects_unknown_action(action: str) -> None:
    uvc = FakeUvc()
    controller = MenuController(uvc, SafetyPolicy.config_writer())
    with pytest.raises(InvalidConfigError, match="unknown menu action"):
        controller.press(action)
    assert uvc.set_calls == []
    assert uvc.get_calls == []


@pytest.mark.parametrize("value", [-1, 2, 255, "1", None, []])
def test_press_rejects_invalid_value(value: object) -> None:
    uvc = FakeUvc()
    controller = MenuController(uvc, SafetyPolicy.config_writer())
    with pytest.raises(InvalidConfigError, match="menu action value must be 0 or 1"):
        controller.press(MenuAction.OPEN, value)
    assert uvc.set_calls == []
    assert uvc.get_calls == []


def test_default_policy_blocks_press_and_config_writer_allows() -> None:
    uvc = FakeUvc(status=0, status_after_set=1)
    blocked = MenuController(uvc, SafetyPolicy())
    with pytest.raises(ReadOnlyModeError):
        blocked.press(MenuAction.OPEN)
    assert uvc.set_calls == []
    assert uvc.get_calls == []

    allowed = MenuController(uvc, SafetyPolicy(allow_config_writes=True))
    assert allowed.press("open") == MenuState(raw=1)
    assert uvc.set_calls == [(MENU_UNIT, MENU_SELECTORS["open"], b"\x01")]
    assert uvc.get_calls == [(MENU_UNIT, 10, 1)]


@pytest.mark.parametrize(
    ("method", "action"),
    [
        ("open", "open"),
        ("close", "close"),
        ("toggle", "open_close"),
        ("up", "up"),
        ("down", "down"),
        ("left", "left"),
        ("right", "right"),
        ("ok", "ok"),
        ("back", "back"),
    ],
)
def test_convenience_methods_send_expected_selector(method: str, action: str) -> None:
    uvc = FakeUvc(status=0, status_after_set=1)
    controller = MenuController(uvc, SafetyPolicy(allow_config_writes=True))
    result = getattr(controller, method)()
    assert result == MenuState(raw=1)
    assert uvc.set_calls == [(MENU_UNIT, MENU_SELECTORS[action], b"\x01")]
    assert uvc.get_calls == [(MENU_UNIT, 10, 1)]


def test_close_if_open_closes_only_when_open() -> None:
    uvc = FakeUvc(status=1, status_after_set=0)
    controller = MenuController(uvc, SafetyPolicy(allow_config_writes=True))
    assert controller.close_if_open() == MenuState(raw=0)
    assert uvc.set_calls == [(MENU_UNIT, MENU_SELECTORS["close"], b"\x01")]
    assert uvc.get_calls == [(MENU_UNIT, 10, 1), (MENU_UNIT, 10, 1)]

    closed_uvc = FakeUvc(status=0)
    closed = MenuController(closed_uvc, SafetyPolicy())
    assert closed.close_if_open() == MenuState(raw=0)
    assert closed_uvc.set_calls == []
    assert closed_uvc.get_calls == [(MENU_UNIT, 10, 1)]


def test_custom_unit_is_passed_through() -> None:
    uvc = FakeUvc(status=0, status_after_set=0)
    controller = MenuController(
        uvc,
        SafetyPolicy(allow_config_writes=True),
        unit="23",
    )
    assert controller.unit == 23
    assert controller.status() == MenuState(raw=0)
    assert controller.press(MenuAction.DOWN, 0) == MenuState(raw=0)
    assert uvc.get_calls == [(23, 10, 1), (23, 10, 1)]
    assert uvc.set_calls == [(23, MENU_SELECTORS["down"], b"\x00")]
