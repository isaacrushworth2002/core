"""Support for select entities."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, override

from aioamazondevices.structures import (
    AmazonDevice,
    AmazonDropInStatus,
    AmazonSpeakerGroup,
)

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .coordinator import (
    AmazonConfigEntry,
    AmazonDevicesCoordinator,
    alexa_api_call,
    room_unique_id,
)
from .entity import AmazonEntity, AmazonServiceEntity

PARALLEL_UPDATES = 1


@dataclass(frozen=True, kw_only=True)
class AmazonSelectEntityDescription(SelectEntityDescription):
    """Alexa Devices select entity description."""

    method: str
    is_available_fn: Callable[[AmazonDevice], bool] = lambda device: True


SELECTS: Final = (
    AmazonSelectEntityDescription(
        key="dropin",
        translation_key="dropin",
        entity_category=EntityCategory.CONFIG,
        method="set_dropin_status",
        # API values: "All", "Home", "Off"
        options=[status.value.lower() for status in AmazonDropInStatus],
        is_available_fn=lambda device: (
            device.communication_settings.get("dropin") is not None
        ),
    ),
)

SERVICE_SELECTS: Final = (
    AmazonSelectEntityDescription(
        key="default_device",
        translation_key="default_device",
        entity_category=EntityCategory.CONFIG,
        method="set_default_device",
    ),
)

ROOM_SELECT: Final = SelectEntityDescription(
    key="preferred_speakers",
    translation_key="room_preferred_speakers",
    entity_category=EntityCategory.CONFIG,
)

OPTION_NONE: Final = "none"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AmazonConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up select entities based on a config entry."""
    coordinator = entry.runtime_data

    known_devices: set[str] = set()

    def _check_device() -> None:
        current_devices = set(coordinator.data)
        known_devices.intersection_update(current_devices)
        new_devices = current_devices - known_devices
        if new_devices:
            known_devices.update(new_devices)
            async_add_entities(
                [
                    AmazonSelectEntity(coordinator, serial_num, select_desc)
                    for select_desc in SELECTS
                    for serial_num in new_devices
                    if select_desc.is_available_fn(coordinator.data[serial_num])
                ]
            )

    _check_device()
    entry.async_on_unload(coordinator.async_add_listener(_check_device))

    known_rooms: set[str] = set()

    def _check_rooms() -> None:
        current_rooms = set(coordinator.rooms)
        known_rooms.intersection_update(current_rooms)
        if new_rooms := current_rooms - known_rooms:
            known_rooms.update(new_rooms)
            async_add_entities(
                AmazonRoomSelectEntity(coordinator, room_id) for room_id in new_rooms
            )

    _check_rooms()
    entry.async_on_unload(coordinator.async_add_listener(_check_rooms))

    # Service entities
    async_add_entities(
        [
            AmazonSelectServiceEntity(coordinator, select_desc)
            for select_desc in SERVICE_SELECTS
        ]
    )


class AmazonSelectEntity(AmazonEntity, SelectEntity):
    """Representation of a select entity."""

    entity_description: AmazonSelectEntityDescription

    @property
    @override
    def options(self) -> list[str]:
        """Return a list of available options."""
        if TYPE_CHECKING:
            assert self.entity_description.options is not None

        return self.entity_description.options

    @property
    def _device(self) -> AmazonDevice:
        """Return the device."""
        return self.coordinator.data[self._serial_num]

    @override
    async def async_added_to_hass(self) -> None:
        """Restore last known option."""
        await super().async_added_to_hass()
        self._attr_current_option = self._device.communication_settings[
            self.entity_description.key
        ].lower()

    @override
    async def async_select_option(self, option: str) -> None:
        """Change the selected option."""
        method = getattr(self.coordinator.api, self.entity_description.method)

        if TYPE_CHECKING:
            assert method is not None

        async with alexa_api_call(self.coordinator):
            await method(self.device, AmazonDropInStatus(option.capitalize()))

        self._attr_current_option = option
        self.async_write_ha_state()


class AmazonSelectServiceEntity(AmazonServiceEntity, SelectEntity):
    """Representation of a service select entity."""

    entity_description: AmazonSelectEntityDescription

    @property
    @override
    def options(self) -> list[str]:
        """Return a list of available options."""
        return [device.account_name for device in self.coordinator.data.values()]

    @override
    async def async_added_to_hass(self) -> None:
        """Load current option from the API."""
        await super().async_added_to_hass()
        default = await self.coordinator.api.get_default_device()
        self._attr_current_option = default.account_name

    @override
    async def async_select_option(self, option: str) -> None:
        """Change the selected option."""
        for device in self.coordinator.data.values():
            if device.account_name == option:
                await self.coordinator.api.set_default_device(device)
                self._attr_current_option = option
                self.async_write_ha_state()
                return
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="select_option_not_found",
            translation_placeholders={"option": option},
        )


class AmazonRoomSelectEntity(AmazonServiceEntity, SelectEntity):
    """Representation of the preferred speakers of a room."""

    def __init__(self, coordinator: AmazonDevicesCoordinator, room_id: str) -> None:
        """Initialize the entity."""
        super().__init__(coordinator, ROOM_SELECT)
        self._room_id = room_id
        self._attr_unique_id = room_unique_id(coordinator, room_id)
        self._attr_translation_placeholders = {"room": coordinator.rooms[room_id].name}

    @property
    @override
    def available(self) -> bool:
        """Return True if entity is available."""
        return super().available and self._room_id in self.coordinator.rooms

    @property
    def _groups_by_option(self) -> dict[str, AmazonSpeakerGroup]:
        """Return the speaker groups by option, numbering duplicate names."""
        seen = {OPTION_NONE}
        groups: dict[str, AmazonSpeakerGroup] = {}
        for group in self.coordinator.speaker_groups.values():
            option = group.name
            count = 1
            while option in seen:
                count += 1
                option = f"{group.name} ({count})"
            seen.add(option)
            groups[option] = group
        return groups

    @property
    @override
    def options(self) -> list[str]:
        """Return a list of available options."""
        return [OPTION_NONE, *self._groups_by_option]

    @property
    @override
    def current_option(self) -> str | None:
        """Return the speaker group set as preferred speakers."""
        group_id = self.coordinator.rooms[self._room_id].audio_default_group_id
        if group_id is None:
            return OPTION_NONE
        for option, group in self._groups_by_option.items():
            if group.id == group_id:
                return option
        return None

    @override
    async def async_select_option(self, option: str) -> None:
        """Change the preferred speakers."""
        group = None
        if option != OPTION_NONE:
            group = self._groups_by_option.get(option)
            if group is None:
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="select_option_not_found",
                    translation_placeholders={"option": option},
                )

        async with alexa_api_call(self.coordinator):
            await self.coordinator.api.set_room_audio_default(
                self.coordinator.rooms[self._room_id], group
            )

        await self.coordinator.async_refresh()
