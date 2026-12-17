"""Mode and effect selects for virtual curtain groups."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import HelloFairyCoordinator
from .group_state import ensure_group_state, group_parent, set_mode

GROUP_MODES = ("picture", "color", "sound")
GROUP_EFFECTS = ("still", "up", "down", "left", "right", "blink", "breathe")
GROUP_MUSIC_STYLES = ("energy", "rhythm", "rolling", "spectrum")
EFFECT_TO_WIRE = {name: index for index, name in enumerate(GROUP_EFFECTS)}
WIRE_TO_EFFECT = {index: name for name, index in EFFECT_TO_WIRE.items()}
MUSIC_STYLE_TO_WIRE = {name: index + 1 for index, name in enumerate(GROUP_MUSIC_STYLES)}
WIRE_TO_MUSIC_STYLE = {index: name for name, index in MUSIC_STYLE_TO_WIRE.items()}


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up selects for virtual groups and individual curtains."""
    if config_entry.data.get("entry_type") == "group":
        async_add_entities(
            [
                HelloFairyGroupSelect(
                    hass, config_entry, "operating_mode", GROUP_MODES, "mdi:palette"
                ),
                HelloFairyGroupSelect(
                    hass, config_entry, "effect", GROUP_EFFECTS, "mdi:arrow-up-down"
                ),
                HelloFairyGroupSelect(
                    hass, config_entry, "music_style", GROUP_MUSIC_STYLES, "mdi:music"
                ),
            ]
        )
        return
    if config_entry.runtime_data.is_string:
        return
    async_add_entities(
        [
            HelloFairyCurtainSelect(hass, config_entry, "operating_mode", GROUP_MODES),
            HelloFairyCurtainSelect(hass, config_entry, "effect", GROUP_EFFECTS),
            HelloFairyCurtainSelect(hass, config_entry, "music_style", GROUP_MUSIC_STYLES),
        ]
    )


class HelloFairyGroupSelect(SelectEntity):
    """Select entity backed by last-requested group state."""

    _attr_has_entity_name = True

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: ConfigEntry,
        control: str,
        options: tuple[str, ...],
        icon: str,
    ) -> None:
        self.hass = hass
        self._entry = config_entry
        self._control = control
        self._attr_translation_key = control
        self._attr_options = list(options)
        self._attr_icon = icon
        self._attr_unique_id = f"group_{config_entry.entry_id}_{control}"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, config_entry.unique_id)},
            "name": config_entry.data.get(CONF_NAME, "Curtain group"),
            "manufacturer": "Hello Fairy",
            "model": "Virtual curtain group",
        }

    @property
    def current_option(self) -> str | None:
        state = ensure_group_state(self.hass, self._entry.entry_id)
        if self._control == "effect":
            return WIRE_TO_EFFECT.get(state["direction"])
        if self._control == "music_style":
            return WIRE_TO_MUSIC_STYLE.get(state["music_style"])
        return state["mode"].lower()

    async def async_select_option(self, option: str) -> None:
        if option not in self._attr_options:
            raise ValueError(f"Unsupported option: {option}")
        state = ensure_group_state(self.hass, self._entry.entry_id)
        if self._control == "effect":
            await self.hass.services.async_call(
                DOMAIN,
                "curtain_group_picture",
                {
                    "addresses": self._entry.data["members"],
                    "primary": state["primary"],
                    "variant": state["variant"],
                    "speed": state["speed"],
                    "direction": EFFECT_TO_WIRE[option],
                    "brightness": state["brightness"],
                },
                blocking=True,
            )
            state["direction"] = EFFECT_TO_WIRE[option]
            set_mode(self.hass, self._entry.entry_id, "Picture")
        elif self._control == "music_style":
            await self.hass.services.async_call(
                DOMAIN,
                "curtain_group_mode",
                {
                    "addresses": self._entry.data["members"],
                    "mode": "Sound",
                    "music_mode": MUSIC_STYLE_TO_WIRE[option],
                    "music_sensitivity": state["music_sensitivity"],
                    "brightness": state["music_brightness"],
                    "hue": state["music_hue"],
                    "saturation": state["music_saturation"],
                    "auto_color": state["auto_color"],
                },
                blocking=True,
            )
            state["music_style"] = MUSIC_STYLE_TO_WIRE[option]
            set_mode(self.hass, self._entry.entry_id, "Sound")
        else:
            data = {
                "addresses": self._entry.data["members"],
                "mode": option.capitalize(),
                "primary": state["primary"],
                "variant": state["variant"],
                "speed": state["speed"],
                "direction": state["direction"],
                "brightness": state["music_brightness"]
                if option == "sound"
                else state["brightness"],
                "hue": state["music_hue"] if option == "sound" else state["hue"],
                "saturation": state["music_saturation"]
                if option == "sound"
                else state["saturation"],
                "value": state["value"],
                "music_mode": state["music_style"],
                "music_sensitivity": state["music_sensitivity"],
                "auto_color": state["auto_color"],
            }
            await self.hass.services.async_call(DOMAIN, "curtain_group_mode", data, blocking=True)
            state["mode"] = option.capitalize()
        self.async_write_ha_state()


class HelloFairyCurtainSelect(SelectEntity):
    """Mode, effect and music-style select for one curtain."""

    _attr_has_entity_name = True

    def __init__(
        self,
        hass: HomeAssistant,
        config_entry: ConfigEntry,
        control: str,
        options: tuple[str, ...],
    ) -> None:
        self.hass = hass
        self._entry = config_entry
        self._control = control
        self.coordinator: HelloFairyCoordinator = config_entry.runtime_data.coordinator
        self._attr_translation_key = control
        self._attr_options = list(options)
        self._attr_icon = {
            "operating_mode": "mdi:palette",
            "effect": "mdi:arrow-up-down",
            "music_style": "mdi:music",
        }[control]
        self._attr_unique_id = f"{config_entry.data['address']}_{control}"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, config_entry.data["address"])},
            **(
                {"via_device_id": group_parent(hass, config_entry.data["address"])}
                if group_parent(hass, config_entry.data["address"])
                else {}
            ),
            "name": config_entry.data.get(CONF_NAME, "Hello Fairy"),
            "manufacturer": "Hello Fairy",
        }

    @property
    def current_option(self) -> str | None:
        state = ensure_group_state(self.hass, self._entry.entry_id)
        if self._control == "effect":
            return WIRE_TO_EFFECT.get(state["direction"])
        if self._control == "music_style":
            return WIRE_TO_MUSIC_STYLE.get(state["music_style"])
        return state["mode"].lower()

    async def async_select_option(self, option: str) -> None:
        if option not in self._attr_options:
            raise ValueError(f"Unsupported option: {option}")
        state = ensure_group_state(self.hass, self._entry.entry_id)
        if self._control == "effect":
            await self.coordinator.set_picture_direction(EFFECT_TO_WIRE[option])
            state["direction"] = EFFECT_TO_WIRE[option]
            set_mode(self.hass, self._entry.entry_id, "Picture")
        elif self._control == "music_style":
            await self.coordinator.set_curtain_music(
                MUSIC_STYLE_TO_WIRE[option],
                state["music_sensitivity"],
                state["music_brightness"],
                state["music_hue"],
                state["music_saturation"],
                state["auto_color"],
            )
            state["music_style"] = MUSIC_STYLE_TO_WIRE[option]
            set_mode(self.hass, self._entry.entry_id, "Sound")
        elif option == "picture":
            await self.coordinator.set_builtin_picture(
                state["primary"],
                state["variant"],
                state["speed"],
                state["direction"],
                state["brightness"],
            )
        elif option == "color":
            await self.coordinator.set_color_hsv(state["hue"], state["saturation"], state["value"])
        else:
            await self.coordinator.set_curtain_music(
                state["music_style"],
                state["music_sensitivity"],
                state["music_brightness"],
                state["music_hue"],
                state["music_saturation"],
                state["auto_color"],
            )
        state["mode"] = option.capitalize()
        self.async_write_ha_state()
