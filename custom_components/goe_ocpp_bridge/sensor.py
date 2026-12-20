from homeassistant.components.sensor import SensorEntity, SensorDeviceClass, SensorStateClass
from homeassistant.const import UnitOfPower, UnitOfEnergy, UnitOfElectricCurrent, UnitOfElectricPotential
from .entity import BridgeEntity

SENSORS = (
    ("power", "power_w", SensorDeviceClass.POWER, UnitOfPower.WATT, SensorStateClass.MEASUREMENT),
    ("energy", "energy_wh", SensorDeviceClass.ENERGY, UnitOfEnergy.WATT_HOUR, SensorStateClass.TOTAL_INCREASING),
    ("session_energy", "session_energy_wh", SensorDeviceClass.ENERGY, UnitOfEnergy.WATT_HOUR, None),
    ("current", "current_a", SensorDeviceClass.CURRENT, UnitOfElectricCurrent.AMPERE, SensorStateClass.MEASUREMENT),
    ("voltage", "voltage_v", SensorDeviceClass.VOLTAGE, UnitOfElectricPotential.VOLT, SensorStateClass.MEASUREMENT),
    ("status", None, None, None, None),
    ("api_version", None, None, None, None),
)

async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(BridgeSensor(entry,*description) for description in SENSORS)

class BridgeSensor(BridgeEntity, SensorEntity):
    def __init__(self,entry,key,field,device_class,unit,state_class):
        super().__init__(entry,key)
        self.key = key
        self.field = field
        self._attr_device_class = device_class
        self._attr_native_unit_of_measurement = unit
        self._attr_state_class = state_class

    @property
    def native_value(self):
        data = self.coordinator.data
        if self.key == "api_version":
            return data.api_version
        if data.charger is None:
            return None
        if self.key == "status":
            return data.charger.status.value
        return getattr(data.charger.meter, self.field)

    @property
    def available(self):
        return self.coordinator.data.charger is not None and self.native_value is not None
