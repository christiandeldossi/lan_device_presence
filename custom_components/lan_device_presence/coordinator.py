"""DataUpdateCoordinator for LAN Device Presence."""

from __future__ import annotations

from datetime import timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .const import (
    CONF_CONSIDER_HOME,
    CONF_DEVICE_NAME,
    CONF_DEVICE_TYPE,
    CONF_IP_ADDRESS,
    CONF_SCAN_INTERVAL,
    DEFAULT_CONSIDER_HOME,
    DEFAULT_DEVICE_TYPE,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
)
from .probe import PresenceState, PresenceTracker, async_probe_device

_LOGGER = logging.getLogger(__name__)


class LanDevicePresenceCoordinator(DataUpdateCoordinator[PresenceState]):
    """Coordinator that periodically probes a single LAN device."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, config_entry: ConfigEntry) -> None:
        """Initialize the coordinator."""
        self.device_name: str = config_entry.data[CONF_DEVICE_NAME]
        self.ip_address: str = config_entry.options.get(
            CONF_IP_ADDRESS, config_entry.data[CONF_IP_ADDRESS]
        )
        self.device_type: str = config_entry.options.get(
            CONF_DEVICE_TYPE,
            config_entry.data.get(CONF_DEVICE_TYPE, DEFAULT_DEVICE_TYPE),
        )
        self.scan_interval: int = int(
            config_entry.options.get(
                CONF_SCAN_INTERVAL,
                config_entry.data.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL),
            )
        )
        self.consider_home: int = int(
            config_entry.options.get(
                CONF_CONSIDER_HOME,
                config_entry.data.get(CONF_CONSIDER_HOME, DEFAULT_CONSIDER_HOME),
            )
        )
        self._tracker = PresenceTracker(
            ip_address=self.ip_address,
            consider_home=self.consider_home,
        )

        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name=f"{DOMAIN}_{self.device_name}",
            update_interval=timedelta(seconds=self.scan_interval),
        )

    async def _async_update_data(self) -> PresenceState:
        """Run a LAN probe cycle and update presence state."""
        probe_result = await async_probe_device(
            self.ip_address,
            device_type=self.device_type,
        )
        state = self._tracker.update(probe_result)
        _LOGGER.debug(
            "Probe %s (%s, type=%s): is_home=%s raw_reachable=%s method=%s nud=%s mac=%s since_seen=%s",
            self.device_name,
            self.ip_address,
            self.device_type,
            state.is_home,
            state.raw_reachable,
            state.detection_method,
            state.nud_state,
            state.mac_address,
            state.seconds_since_seen,
        )
        return state
