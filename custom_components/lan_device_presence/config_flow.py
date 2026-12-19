"""Config flow and options flow for LAN Device Presence."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from .const import (
    CONF_CONSIDER_HOME,
    CONF_DEVICE_NAME,
    CONF_DEVICE_TYPE,
    CONF_IP_ADDRESS,
    CONF_SCAN_INTERVAL,
    DEFAULT_CONSIDER_HOME,
    DEFAULT_DEVICE_TYPE,
    DEFAULT_SCAN_INTERVAL,
    DEVICE_TYPES,
    DOMAIN,
    MAX_CONSIDER_HOME,
    MAX_SCAN_INTERVAL,
    MIN_CONSIDER_HOME,
    MIN_SCAN_INTERVAL,
)
from .probe import validate_ipv4

_DEVICE_TYPE_SELECTOR = SelectSelector(
    SelectSelectorConfig(
        options=list(DEVICE_TYPES),
        mode=SelectSelectorMode.DROPDOWN,
        translation_key=CONF_DEVICE_TYPE,
    )
)


class LanDevicePresenceConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for LAN Device Presence."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the initial step."""
        errors: dict[str, str] = {}

        if user_input is not None:
            name = user_input[CONF_DEVICE_NAME].strip()
            raw_ip = user_input[CONF_IP_ADDRESS]

            if not name:
                errors[CONF_DEVICE_NAME] = "invalid_name"
            else:
                try:
                    ip_address = validate_ipv4(raw_ip)
                except ValueError:
                    errors[CONF_IP_ADDRESS] = "invalid_ip"
                else:
                    await self.async_set_unique_id(ip_address)
                    self._abort_if_unique_id_configured()

                    return self.async_create_entry(
                        title=name,
                        data={
                            CONF_DEVICE_NAME: name,
                            CONF_IP_ADDRESS: ip_address,
                            CONF_DEVICE_TYPE: user_input.get(
                                CONF_DEVICE_TYPE, DEFAULT_DEVICE_TYPE
                            ),
                            CONF_SCAN_INTERVAL: int(user_input[CONF_SCAN_INTERVAL]),
                            CONF_CONSIDER_HOME: int(user_input[CONF_CONSIDER_HOME]),
                        },
                    )

        schema = vol.Schema(
            {
                vol.Required(
                    CONF_DEVICE_NAME,
                    default=(user_input or {}).get(CONF_DEVICE_NAME, ""),
                ): str,
                vol.Required(
                    CONF_IP_ADDRESS,
                    default=(user_input or {}).get(CONF_IP_ADDRESS, ""),
                ): str,
                vol.Required(
                    CONF_DEVICE_TYPE,
                    default=(user_input or {}).get(
                        CONF_DEVICE_TYPE, DEFAULT_DEVICE_TYPE
                    ),
                ): _DEVICE_TYPE_SELECTOR,
                vol.Required(
                    CONF_SCAN_INTERVAL,
                    default=(user_input or {}).get(
                        CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL
                    ),
                ): vol.All(
                    vol.Coerce(int),
                    vol.Range(min=MIN_SCAN_INTERVAL, max=MAX_SCAN_INTERVAL),
                ),
                vol.Required(
                    CONF_CONSIDER_HOME,
                    default=(user_input or {}).get(
                        CONF_CONSIDER_HOME, DEFAULT_CONSIDER_HOME
                    ),
                ): vol.All(
                    vol.Coerce(int),
                    vol.Range(min=MIN_CONSIDER_HOME, max=MAX_CONSIDER_HOME),
                ),
            }
        )

        return self.async_show_form(
            step_id="user",
            data_schema=schema,
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options flow handler."""
        return LanDevicePresenceOptionsFlow()


class LanDevicePresenceOptionsFlow(OptionsFlow):
    """Handle options for LAN Device Presence."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manage the integration options."""
        errors: dict[str, str] = {}

        current_ip = self.config_entry.options.get(
            CONF_IP_ADDRESS, self.config_entry.data[CONF_IP_ADDRESS]
        )
        current_device_type = self.config_entry.options.get(
            CONF_DEVICE_TYPE,
            self.config_entry.data.get(CONF_DEVICE_TYPE, DEFAULT_DEVICE_TYPE),
        )
        current_scan = self.config_entry.options.get(
            CONF_SCAN_INTERVAL,
            self.config_entry.data.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
        )
        current_consider_home = self.config_entry.options.get(
            CONF_CONSIDER_HOME,
            self.config_entry.data.get(CONF_CONSIDER_HOME, DEFAULT_CONSIDER_HOME),
        )

        if user_input is not None:
            try:
                new_ip = validate_ipv4(user_input[CONF_IP_ADDRESS])
            except ValueError:
                errors[CONF_IP_ADDRESS] = "invalid_ip"
            else:
                # Ensure no other entry is already tracking this IP
                duplicate = any(
                    entry.entry_id != self.config_entry.entry_id
                    and (
                        entry.options.get(CONF_IP_ADDRESS, entry.data.get(CONF_IP_ADDRESS))
                        == new_ip
                    )
                    for entry in self.hass.config_entries.async_entries(DOMAIN)
                )
                if duplicate:
                    errors[CONF_IP_ADDRESS] = "already_configured"
                else:
                    if new_ip != self.config_entry.unique_id:
                        self.hass.config_entries.async_update_entry(
                            self.config_entry,
                            unique_id=new_ip,
                        )
                    return self.async_create_entry(
                        title="",
                        data={
                            CONF_IP_ADDRESS: new_ip,
                            CONF_DEVICE_TYPE: user_input.get(
                                CONF_DEVICE_TYPE, current_device_type
                            ),
                            CONF_SCAN_INTERVAL: int(user_input[CONF_SCAN_INTERVAL]),
                            CONF_CONSIDER_HOME: int(user_input[CONF_CONSIDER_HOME]),
                        },
                    )

        schema = vol.Schema(
            {
                vol.Required(
                    CONF_IP_ADDRESS,
                    default=(user_input or {}).get(CONF_IP_ADDRESS, current_ip),
                ): str,
                vol.Required(
                    CONF_DEVICE_TYPE,
                    default=(user_input or {}).get(
                        CONF_DEVICE_TYPE, current_device_type
                    ),
                ): _DEVICE_TYPE_SELECTOR,
                vol.Required(
                    CONF_SCAN_INTERVAL,
                    default=(user_input or {}).get(CONF_SCAN_INTERVAL, current_scan),
                ): vol.All(
                    vol.Coerce(int),
                    vol.Range(min=MIN_SCAN_INTERVAL, max=MAX_SCAN_INTERVAL),
                ),
                vol.Required(
                    CONF_CONSIDER_HOME,
                    default=(user_input or {}).get(
                        CONF_CONSIDER_HOME, current_consider_home
                    ),
                ): vol.All(
                    vol.Coerce(int),
                    vol.Range(min=MIN_CONSIDER_HOME, max=MAX_CONSIDER_HOME),
                ),
            }
        )

        return self.async_show_form(
            step_id="init",
            data_schema=schema,
            errors=errors,
        )
