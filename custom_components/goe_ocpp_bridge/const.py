"""Integration constants."""
DOMAIN = "goe_ocpp_bridge"
PLATFORMS = ["sensor", "binary_sensor", "switch"]
DEFAULTS = {
    "test_mode": True,
    "allow_remote_start": False,
    "allow_remote_stop": False,
    "api_version": "auto",
    "connector_id": 1,
    "basic_auth_user": "",
    "basic_auth_password": "",
    "poll_interval": 30,
    "timeout": 5,
    "meter_values_mode": "disabled",
    "meter_values_energy_only": False,
    "meter_values_integer_wh": False,
}
