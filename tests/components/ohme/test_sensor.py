"""Tests for sensors."""

from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

from freezegun.api import FrozenDateTimeFactory
from ohme import ApiException, ChargeSlot
import pytest
from pytest_homeassistant.common import (
    MockConfigEntry,
    async_fire_time_changed,
    snapshot_platform,
)
from syrupy.assertion import SnapshotAssertion

from homeassistant.const import STATE_UNAVAILABLE, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from . import setup_integration


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_sensors(
    hass: HomeAssistant,
    entity_registry: er.EntityRegistry,
    snapshot: SnapshotAssertion,
    mock_config_entry: MockConfigEntry,
    mock_client: MagicMock,
) -> None:
    """Test the Ohme sensors."""
    with patch("homeassistant.components.ohme.PLATFORMS", [Platform.SENSOR]):
        await setup_integration(hass, mock_config_entry)

    await snapshot_platform(hass, entity_registry, snapshot, mock_config_entry.entry_id)


async def test_sensors_unavailable(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    mock_config_entry: MockConfigEntry,
    mock_client: MagicMock,
) -> None:
    """Test that sensors show as unavailable after a coordinator failure."""
    await setup_integration(hass, mock_config_entry)

    state = hass.states.get("sensor.ohme_home_pro_status")
    assert state.state == "charging"

    mock_client.async_get_charge_session.side_effect = ApiException
    freezer.tick(timedelta(seconds=60))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)

    state = hass.states.get("sensor.ohme_home_pro_status")
    assert state.state == STATE_UNAVAILABLE

    mock_client.async_get_charge_session.side_effect = None
    freezer.tick(timedelta(seconds=60))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)

    state = hass.states.get("sensor.ohme_home_pro_status")
    assert state.state == "charging"


def _slots(start: str, count: int) -> list[ChargeSlot]:
    """Return ten minute charge slots, one every half hour."""
    first = datetime.fromisoformat(start)
    return [
        ChargeSlot(
            first + timedelta(minutes=30 * i),
            first + timedelta(minutes=30 * i + 10),
            1.0,
        )
        for i in range(count)
    ]


async def test_slot_list_short(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    mock_config_entry: MockConfigEntry,
    mock_client: MagicMock,
) -> None:
    """Test that a slot list within the limit is shown in full."""
    freezer.move_to("2024-12-30T19:45:00+00:00")
    mock_client.slots = _slots("2024-12-30T19:00:00+00:00", 3)

    await setup_integration(hass, mock_config_entry)

    state = hass.states.get("sensor.ohme_home_pro_charge_slots")
    assert state.state == "19:00-19:10, 19:30-19:40, 20:00-20:10"


async def test_slot_list_drops_past_slots(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    mock_config_entry: MockConfigEntry,
    mock_client: MagicMock,
) -> None:
    """Test that ended slots are dropped first when the list is too long."""
    freezer.move_to("2024-12-30T21:05:00+00:00")
    slots = _slots("2024-12-30T19:00:00+00:00", 22)
    mock_client.slots = slots

    await setup_integration(hass, mock_config_entry)

    state = hass.states.get("sensor.ohme_home_pro_charge_slots")
    assert state.state == ", ".join(str(slot) for slot in slots[4:])


@pytest.mark.parametrize(
    ("slots", "expected"),
    [
        (["a" * 126, "b" * 127], "a" * 126 + ", " + "b" * 127),
        (["a" * 252, "bb"], "a" * 252 + "..."),
        (["a" * 251, "b" * 10], "a" * 251 + "..."),
        (["a" * 300], "a" * 252 + "..."),
    ],
    ids=["exactly_255", "256", "separator_at_251", "no_separator"],
)
async def test_slot_list_truncated(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    mock_config_entry: MockConfigEntry,
    mock_client: MagicMock,
    slots: list[str],
    expected: str,
) -> None:
    """Test that a slot list still too long is cut to fit the state."""
    freezer.move_to("2024-12-30T03:00:00+00:00")
    mock_client.slots = []
    for text in slots:
        slot = MagicMock(end=datetime.fromisoformat("2024-12-30T04:30:00+00:00"))
        slot.__str__.return_value = text
        mock_client.slots.append(slot)

    await setup_integration(hass, mock_config_entry)

    state = hass.states.get("sensor.ohme_home_pro_charge_slots")
    assert state.state == expected
