"""Opt-in external display entities; no additional DTEK polling."""

from homeassistant.components.sensor import SensorEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.helpers.restore_state import RestoreEntity, RestoredExtraData

from .account_schedule import AccountScheduleEntity, SELECTED_STATUSES
from .helpers import build_device_info, build_entity_unique_id, suggested_entity_id
from .schedule_display import display_data
from .display_changes import DisplayChanges


class DisplaySensor(RestoreEntity):
    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_entity_registry_enabled_default = False
    _attr_icon = "mdi:monitor-dashboard"
    _unrecorded_attributes = frozenset({"days"})

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._changes = DisplayChanges()

    async def async_added_to_hass(self):
        if (saved := await self.async_get_last_extra_data()) is not None:
            self._changes.restore(saved.as_dict())
        await super().async_added_to_hass()

    @property
    def extra_restore_state_data(self):
        # Restore comparison history only; live readiness always comes from DTEK.
        return RestoredExtraData(self._changes.record)

    @property
    def available(self):
        # Explicit missing/error states clear previous rows in consumer templates.
        return True

    @property
    def native_value(self):
        return self.display["status"]

    @property
    def extra_state_attributes(self):
        data = self._changes.apply(self.display, self.display_binding)
        return {key: value for key, value in data.items() if key != "status"}


class DTEKDisplaySensor(DisplaySensor, CoordinatorEntity, SensorEntity):
    _attr_translation_key = "schedule_display"

    def __init__(self, coordinator, entry):
        super().__init__(coordinator)
        self.display_binding = entry.entry_id
        self._attr_unique_id = build_entity_unique_id(entry, "schedule_display")
        self.entity_id = suggested_entity_id(entry, "sensor", "schedule_display")
        self._attr_device_info = build_device_info(entry)

    @property
    def display(self):
        return display_data(self.coordinator)


class AccountDisplaySensor(DisplaySensor, AccountScheduleEntity, SensorEntity):
    def __init__(self, entry, number):
        super().__init__(entry, number, "account_schedule_display")

    @property
    def display_binding(self):
        address = self.selected[0]
        return address.entry_id if address else None

    @property
    def display(self):
        _, coordinator, groups, status = self.selected
        selected = groups if status in SELECTED_STATUSES else ()
        return display_data(coordinator, selected, personal=True, selection_status=status)
