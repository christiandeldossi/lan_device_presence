"""Device tracker platform for LAN Device Presence."""

from __future__ import annotations

from typing import Any

from homeassistant.components.device_tracker import ScannerEntity, SourceType
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import LanDevicePresenceConfigEntry
from .const import DOMAIN
from .coordinator import LanDevicePresenceCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LanDevicePresenceConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up LAN Device Presence device tracker from a config entry."""
    coordinator = entry.runtime_data
    async_add_entities([LanDevicePresenceTracker(coordinator, entry)])


class LanDevicePresenceTracker(
    CoordinatorEntity[LanDevicePresenceCoordinator], ScannerEntity
):
    """Representation of a tracked LAN device."""

    _attr_has_entity_name = True
    _attr_name = None
    _attr_source_type = SourceType.ROUTER
    # ScannerEntity defaults to disabled for router-based trackers to avoid
    # spamming entities; here every config entry is explicitly added by the user.
    _attr_entity_registry_enabled_default = True

    def __init__(
        self,
        coordinator: LanDevicePresenceCoordinator,
        entry: LanDevicePresenceConfigEntry,
    ) -> None:
        """Initialize the tracker entity."""
        super().__init__(coordinator)
        self._entry = entry
        # Use entry_id so changing the IP in OptionsFlow keeps entity_id and history intact.
        self._attr_unique_id = entry.entry_id
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=coordinator.device_name,
            manufacturer="LAN Device Presence",
            model="Local LAN Device Tracker",
        )

    @property
    def is_connected(self) -> bool:
        """Return True if the device is considered home."""
        if self.coordinator.data is None:
            return False
        return self.coordinator.data.is_home

    @property
    def ip_address(self) -> str:
        """Return the configured IPv4 address of the device."""
        return self.coordinator.ip_address

    @property
    def mac_address(self) -> str | None:
        """Return the MAC address observed in the local neighbor/ARP table."""
        if self.coordinator.data is None:
            return None
        return self.coordinator.data.mac_address

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return diagnostic attributes for troubleshooting presence."""
        state = self.coordinator.data
        attrs: dict[str, Any] = {
            "ip_address": self.coordinator.ip_address,
            "device_type": self.coordinator.device_type,
            "consider_home": self.coordinator.consider_home,
            "scan_interval": self.coordinator.scan_interval,
        }
        if state is not None:
            attrs.update(
                {
                    "raw_reachable": state.raw_reachable,
                    "detection_method": state.detection_method,
                    "nud_state": state.nud_state,
                    "last_seen": (
                        state.last_seen_utc.isoformat()
                        if state.last_seen_utc is not None
                        else None
                    ),
                    "seconds_since_seen": state.seconds_since_seen,
                }
            )
        return attrs
