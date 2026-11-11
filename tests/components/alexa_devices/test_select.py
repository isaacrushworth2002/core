"""Tests for the Alexa Devices select platform."""

from copy import deepcopy
from dataclasses import replace
from unittest.mock import AsyncMock, Mock, patch

from aioamazondevices.exceptions import CannotConnect
from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import (
    MockConfigEntry,
    async_fire_time_changed,
    snapshot_platform,
)
from syrupy.assertion import SnapshotAssertion

from homeassistant.components.alexa_devices.coordinator import SCAN_INTERVAL
from homeassistant.components.alexa_devices.select import (
    SERVICE_SELECTS,
    AmazonRoomSelectEntity,
    AmazonSelectServiceEntity,
)
from homeassistant.components.select import (
    ATTR_OPTIONS,
    DOMAIN as SELECT_DOMAIN,
    SERVICE_SELECT_OPTION,
)
from homeassistant.const import (
    ATTR_ENTITY_ID,
    ATTR_OPTION,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    Platform,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er

from . import assert_device_removed_and_readded, setup_integration
from .const import (
    TEST_DEVICE_1,
    TEST_DEVICE_1_SN,
    TEST_DEVICE_2,
    TEST_DEVICE_2_SN,
    TEST_ROOM_ID,
    TEST_ROOMS,
    TEST_SPEAKER_GROUP_ID,
    TEST_SPEAKER_GROUPS,
)

ENTITY_ID = "select.echo_test_drop_in"
ENTITY_ID_2 = "select.fake_email_gmail_com_default_device"
ENTITY_ID_ROOM = "select.fake_email_gmail_com_kitchen_preferred_speakers"


@pytest.mark.usefixtures("entity_registry_enabled_by_default")
async def test_all_entities(
    hass: HomeAssistant,
    snapshot: SnapshotAssertion,
    mock_amazon_devices_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
) -> None:
    """Test all entities."""
    with patch("homeassistant.components.alexa_devices.PLATFORMS", [Platform.SELECT]):
        await setup_integration(hass, mock_config_entry)

    await snapshot_platform(hass, entity_registry, snapshot, mock_config_entry.entry_id)


async def test_select_dropin_option(
    hass: HomeAssistant,
    mock_amazon_devices_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test selecting a drop-in option."""
    await setup_integration(hass, mock_config_entry)

    assert (state := hass.states.get(ENTITY_ID))
    assert state.state == "all"

    await hass.services.async_call(
        SELECT_DOMAIN,
        SERVICE_SELECT_OPTION,
        {ATTR_ENTITY_ID: ENTITY_ID, ATTR_OPTION: "home"},
        blocking=True,
    )

    assert mock_amazon_devices_client.set_dropin_status.call_count == 1

    assert (state := hass.states.get(ENTITY_ID))
    assert state.state == "home"

    device_data = deepcopy(TEST_DEVICE_1)
    device_data.communication_settings = {
        "announcements": "ON",
        "communications": "ON",
        "dropin": "Off",
    }
    mock_amazon_devices_client.get_devices_data.return_value = {
        TEST_DEVICE_1_SN: device_data
    }

    await hass.services.async_call(
        SELECT_DOMAIN,
        SERVICE_SELECT_OPTION,
        {ATTR_ENTITY_ID: ENTITY_ID, ATTR_OPTION: "off"},
        blocking=True,
    )

    assert mock_amazon_devices_client.set_dropin_status.call_count == 2
    assert (state := hass.states.get(ENTITY_ID))
    assert state.state == "off"


async def test_offline_device(
    hass: HomeAssistant,
    mock_amazon_devices_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test offline device handling."""
    mock_amazon_devices_client.get_devices_data.return_value[
        TEST_DEVICE_1_SN
    ].online = False

    await setup_integration(hass, mock_config_entry)

    assert (state := hass.states.get(ENTITY_ID))
    assert state.state == STATE_UNAVAILABLE


async def test_device_removed_and_readded(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    mock_amazon_devices_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test entities are recreated when a device is removed and re-added."""
    await assert_device_removed_and_readded(
        hass,
        freezer,
        mock_amazon_devices_client,
        mock_config_entry,
        entity_id=ENTITY_ID,
        devices_with={TEST_DEVICE_1_SN: TEST_DEVICE_1},
        devices_without={},
    )


async def test_service_select_option(
    hass: HomeAssistant,
    caplog: pytest.LogCaptureFixture,
    mock_amazon_devices_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test selecting a device option."""
    mock_amazon_devices_client.get_devices_data.return_value = {
        TEST_DEVICE_1_SN: deepcopy(TEST_DEVICE_1),
        TEST_DEVICE_2_SN: deepcopy(TEST_DEVICE_2),
    }

    await setup_integration(hass, mock_config_entry)

    # A single account-wide entity is created regardless of the number of devices
    assert "does not generate unique IDs" not in caplog.text

    assert (state := hass.states.get(ENTITY_ID_2))
    assert state.state == TEST_DEVICE_1.account_name

    await hass.services.async_call(
        SELECT_DOMAIN,
        SERVICE_SELECT_OPTION,
        {ATTR_ENTITY_ID: ENTITY_ID_2, ATTR_OPTION: TEST_DEVICE_2.account_name},
        blocking=True,
    )

    assert (state := hass.states.get(ENTITY_ID_2))
    assert state.state == TEST_DEVICE_2.account_name
    mock_amazon_devices_client.set_default_device.assert_awaited_once_with(
        mock_amazon_devices_client.get_devices_data.return_value[TEST_DEVICE_2_SN]
    )


async def test_service_select_option_state_persists_after_coordinator_update(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    mock_amazon_devices_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test that selected option does not revert after a coordinator refresh."""
    mock_amazon_devices_client.get_devices_data.return_value = {
        TEST_DEVICE_1_SN: deepcopy(TEST_DEVICE_1),
        TEST_DEVICE_2_SN: deepcopy(TEST_DEVICE_2),
    }

    await setup_integration(hass, mock_config_entry)

    await hass.services.async_call(
        SELECT_DOMAIN,
        SERVICE_SELECT_OPTION,
        {ATTR_ENTITY_ID: ENTITY_ID_2, ATTR_OPTION: TEST_DEVICE_2.account_name},
        blocking=True,
    )

    assert (state := hass.states.get(ENTITY_ID_2))
    assert state.state == TEST_DEVICE_2.account_name

    freezer.tick(SCAN_INTERVAL)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()

    assert (state := hass.states.get(ENTITY_ID_2))
    assert state.state == TEST_DEVICE_2.account_name


async def test_service_select_option_not_found(
    hass: HomeAssistant,
    mock_amazon_devices_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test that selecting an unknown device raises ServiceValidationError."""
    await setup_integration(hass, mock_config_entry)

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            SELECT_DOMAIN,
            SERVICE_SELECT_OPTION,
            {ATTR_ENTITY_ID: ENTITY_ID_2, ATTR_OPTION: "Nonexistent Device"},
            blocking=True,
        )


async def test_service_select_entity_invalid_option_raises_home_assistant_error() -> (
    None
):
    """Test invalid option handling in the entity method."""
    coordinator = Mock(
        config_entry=Mock(unique_id="amzn1.account.fake_user_id"),
        data={TEST_DEVICE_1_SN: deepcopy(TEST_DEVICE_1)},
    )
    entity = AmazonSelectServiceEntity(coordinator, SERVICE_SELECTS[0])

    with pytest.raises(HomeAssistantError) as excinfo:
        await entity.async_select_option("Nonexistent Device")

    assert excinfo.value.translation_key == "select_option_not_found"
    assert excinfo.value.translation_placeholders == {"option": "Nonexistent Device"}


async def test_service_select_option_loaded_from_library(
    hass: HomeAssistant,
    mock_amazon_devices_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test that the current option is loaded from the library on startup."""
    mock_amazon_devices_client.get_devices_data.return_value = {
        TEST_DEVICE_1_SN: deepcopy(TEST_DEVICE_1),
        TEST_DEVICE_2_SN: deepcopy(TEST_DEVICE_2),
    }
    mock_amazon_devices_client.get_default_device.return_value = deepcopy(TEST_DEVICE_2)

    await setup_integration(hass, mock_config_entry)

    assert (state := hass.states.get(ENTITY_ID_2))
    assert state.state == TEST_DEVICE_2.account_name


async def test_room_select_option(
    hass: HomeAssistant,
    mock_amazon_devices_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test setting the preferred speakers of a room."""
    await setup_integration(hass, mock_config_entry)

    assert (state := hass.states.get(ENTITY_ID_ROOM))
    assert state.state == "none"
    assert state.attributes[ATTR_OPTIONS] == ["none", "Party Time", "Everywhere"]

    mock_amazon_devices_client.get_rooms.return_value = [
        replace(TEST_ROOMS[0], audio_default_group_id=TEST_SPEAKER_GROUP_ID)
    ]
    await hass.services.async_call(
        SELECT_DOMAIN,
        SERVICE_SELECT_OPTION,
        {ATTR_ENTITY_ID: ENTITY_ID_ROOM, ATTR_OPTION: "Party Time"},
        blocking=True,
    )

    mock_amazon_devices_client.set_room_audio_default.assert_awaited_once_with(
        TEST_ROOMS[0], TEST_SPEAKER_GROUPS[0]
    )
    assert (state := hass.states.get(ENTITY_ID_ROOM))
    assert state.state == "Party Time"

    mock_amazon_devices_client.get_rooms.return_value = [deepcopy(TEST_ROOMS[0])]
    await hass.services.async_call(
        SELECT_DOMAIN,
        SERVICE_SELECT_OPTION,
        {ATTR_ENTITY_ID: ENTITY_ID_ROOM, ATTR_OPTION: "none"},
        blocking=True,
    )

    mock_amazon_devices_client.set_room_audio_default.assert_awaited_with(
        replace(TEST_ROOMS[0], audio_default_group_id=TEST_SPEAKER_GROUP_ID), None
    )
    assert (state := hass.states.get(ENTITY_ID_ROOM))
    assert state.state == "none"


async def test_room_select_unknown_group(
    hass: HomeAssistant,
    mock_amazon_devices_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test a room with preferred speakers that are not a known group."""
    mock_amazon_devices_client.get_rooms.return_value = [
        replace(TEST_ROOMS[0], audio_default_group_id="unknown-group-id")
    ]

    await setup_integration(hass, mock_config_entry)

    assert (state := hass.states.get(ENTITY_ID_ROOM))
    assert state.state == STATE_UNKNOWN


async def test_room_select_option_not_found(
    hass: HomeAssistant,
    mock_amazon_devices_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test selecting a group that was removed since the last update."""
    await setup_integration(hass, mock_config_entry)
    coordinator = mock_config_entry.runtime_data
    entity = AmazonRoomSelectEntity(coordinator, TEST_ROOM_ID)

    with pytest.raises(HomeAssistantError) as excinfo:
        await entity.async_select_option("Gone")

    assert excinfo.value.translation_key == "select_option_not_found"
    mock_amazon_devices_client.set_room_audio_default.assert_not_awaited()


async def test_room_select_api_error(
    hass: HomeAssistant,
    mock_amazon_devices_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test an API error while setting the preferred speakers."""
    mock_amazon_devices_client.set_room_audio_default.side_effect = CannotConnect

    await setup_integration(hass, mock_config_entry)

    with pytest.raises(HomeAssistantError) as excinfo:
        await hass.services.async_call(
            SELECT_DOMAIN,
            SERVICE_SELECT_OPTION,
            {ATTR_ENTITY_ID: ENTITY_ID_ROOM, ATTR_OPTION: "Party Time"},
            blocking=True,
        )

    assert excinfo.value.translation_key == "cannot_connect_with_error"


async def test_room_added_and_removed(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    entity_registry: er.EntityRegistry,
    mock_amazon_devices_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test room entities follow the rooms of the account."""
    mock_amazon_devices_client.get_rooms.return_value = []
    await setup_integration(hass, mock_config_entry)
    assert hass.states.get(ENTITY_ID_ROOM) is None

    mock_amazon_devices_client.get_rooms.return_value = deepcopy(TEST_ROOMS)
    freezer.tick(SCAN_INTERVAL)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get(ENTITY_ID_ROOM)

    mock_amazon_devices_client.get_rooms.return_value = []
    freezer.tick(SCAN_INTERVAL)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get(ENTITY_ID_ROOM) is None
    assert entity_registry.async_get(ENTITY_ID_ROOM) is None


async def test_room_fetch_failure_keeps_previous_data(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    entity_registry: er.EntityRegistry,
    mock_amazon_devices_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test a failing rooms fetch does not affect devices or room entities."""
    await setup_integration(hass, mock_config_entry)

    mock_amazon_devices_client.get_speaker_groups.side_effect = CannotConnect
    mock_amazon_devices_client.get_rooms.side_effect = CannotConnect
    freezer.tick(SCAN_INTERVAL)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()

    assert (state := hass.states.get(ENTITY_ID_ROOM))
    assert state.state == "none"
    assert entity_registry.async_get(ENTITY_ID_ROOM)
    assert (state := hass.states.get(ENTITY_ID_2))
    assert state.state != STATE_UNAVAILABLE


async def test_room_select_duplicate_group_names(
    hass: HomeAssistant,
    mock_amazon_devices_client: AsyncMock,
    mock_config_entry: MockConfigEntry,
) -> None:
    """Test groups sharing a name, or named like the none option, stay selectable."""
    groups = [
        replace(TEST_SPEAKER_GROUPS[0], id="group-a", name="Kitchen"),
        replace(TEST_SPEAKER_GROUPS[0], id="group-b", name="Kitchen"),
        replace(TEST_SPEAKER_GROUPS[0], id="group-c", name="none"),
    ]
    mock_amazon_devices_client.get_speaker_groups.return_value = groups
    mock_amazon_devices_client.get_rooms.return_value = [
        replace(TEST_ROOMS[0], audio_default_group_id="group-b")
    ]

    await setup_integration(hass, mock_config_entry)

    assert (state := hass.states.get(ENTITY_ID_ROOM))
    assert state.attributes[ATTR_OPTIONS] == [
        "none",
        "Kitchen",
        "Kitchen (2)",
        "none (2)",
    ]
    assert state.state == "Kitchen (2)"

    await hass.services.async_call(
        SELECT_DOMAIN,
        SERVICE_SELECT_OPTION,
        {ATTR_ENTITY_ID: ENTITY_ID_ROOM, ATTR_OPTION: "none (2)"},
        blocking=True,
    )
    mock_amazon_devices_client.set_room_audio_default.assert_awaited_once_with(
        mock_amazon_devices_client.get_rooms.return_value[0], groups[2]
    )
