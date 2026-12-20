from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.helpers.device_registry import DeviceInfo
from .const import DOMAIN

class BridgeEntity(CoordinatorEntity):
    _attr_has_entity_name = True
    def __init__(self, entry, key):
        super().__init__(entry.runtime_data.coordinator)
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN,entry.entry_id)},name=entry.title,manufacturer="go-e",model="OCPP Bridge (preview)")
