from homeassistant.components.binary_sensor import BinarySensorEntity, BinarySensorDeviceClass
from .entity import BridgeEntity

async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([BridgeConnection(entry, "ocpp_connected"),BridgeConnection(entry, "charger_connected")])

class BridgeConnection(BridgeEntity,BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    def __init__(self,entry,key):
        super().__init__(entry,key)
        self.key = key
    @property
    def is_on(self):
        data = self.coordinator.data
        return data.connected if self.key == "ocpp_connected" else data.charger is not None
