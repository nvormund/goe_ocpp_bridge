"""One admin-only sidebar panel shared by loaded bridge entries."""
from pathlib import Path
from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from .const import DOMAIN

PATH = "goe-ocpp-archive"
URL = "/goe_ocpp_bridge/archive-0.4.0.js"


async def setup_panel(hass):
    if "frontend" not in hass.config.components:
        return
    await hass.http.async_register_static_paths([
        StaticPathConfig(URL, str(Path(__file__).with_name("archive.js")), False)
    ])
    hass.data[DOMAIN] = set()


async def add_entry(hass, entry):
    entries = hass.data.get(DOMAIN)
    if entries is None:
        return
    if not entries:
        await panel_custom.async_register_panel(
            hass, frontend_url_path=PATH, webcomponent_name="goe-ocpp-archive",
            sidebar_title="OCPP-Archiv", sidebar_icon="mdi:archive-search-outline",
            module_url=URL, require_admin=True, embed_iframe=False,
        )
    entries.add(entry.entry_id)


def remove_entry(hass, entry):
    entries = hass.data.get(DOMAIN)
    if entries and entry.entry_id in entries:
        entries.remove(entry.entry_id)
        if not entries:
            frontend.async_remove_panel(hass, PATH)
