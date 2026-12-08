# Buttons on the touch panel.
# panel.py draws each page as a 3-column x 6-row grid (18 cells), left to right, top to bottom.
# domain / service / entity_id are passed to HA's REST API: POST /api/services/<domain>/<service>.
#
# PAGES is a list of pages; each page is a list with exactly COLS*ROWS (18) items.
# Index = row*COLS + col. Use None for an empty cell.
# Page buttons have "nav": "next" / "prev" instead of domain/service/entity_id
# (handled by handle_nav_button() in touch_daemon.py: nothing is sent to HA, the page just changes).
#
# Keys:
#   label         text on the button ("\n" for two lines)
#   icon          "mdi:<name>" -> icon + one-line label. Without it, text only.
#                 Icons must be listed in MDI_CODEPOINTS in panel.py.
#   data          extra service data (e.g. {"option": "..."} for select_option)
#   state_entity  show the ON/OFF state of a different entity
# A lock with service "toggle" locks or unlocks depending on its state (HA has no lock.toggle).
#
# For a real-world example (with Japanese labels), see examples/entities_ja.py.


def _scene(label, entity_id, **extra):
    return {"label": label, "domain": "scene", "service": "turn_on",
            "entity_id": entity_id, **extra}


def _light(label, entity_id, icon="mdi:lightbulb"):
    return {"label": label, "icon": icon, "domain": "light", "service": "toggle",
            "entity_id": entity_id}


PAGE1 = [
    # --- row 1 ---
    {"label": "Desk", "icon": "mdi:desk", "domain": "switch", "service": "toggle",
     "entity_id": "switch.desk_lamp"},
    _light("Floor", "light.floor_lamp"),
    _light("Living", "light.living"),

    # --- rows 2-3 ---
    _light("Toilet", "light.toilet"),
    _light("Bath", "light.bathroom"),
    _light("Hallway", "light.hallway"),

    _light("Kitchen", "light.kitchen"),
    _light("Bedroom", "light.bedroom"),
    {"label": "Kindle light", "icon": "mdi:tablet-dashboard", "domain": "switch",
     "service": "toggle", "entity_id": "switch.kindle30light"},

    # --- rows 4-5 ---
    _scene("Dim", "scene.living_dim", icon="mdi:brightness-6"),
    _scene("Bright", "scene.living_bright", icon="mdi:ceiling-light-multiple-outline"),
    {"label": "Fan", "icon": "mdi:fan", "domain": "fan", "service": "toggle",
     "entity_id": "fan.living_fan"},

    _scene("Ceiling fan", "scene.ceiling_fan", icon="mdi:ceiling-fan"),
    {"label": "TV", "icon": "mdi:power", "domain": "switch", "service": "toggle",
     "entity_id": "switch.tv_plug"},
    None,

    # --- row 6: all lights / lock / next ---
    # script for the action, input_boolean for the ON/OFF display
    {"label": "All lights", "icon": "mdi:lightbulb-group", "domain": "script", "service": "turn_on",
     "entity_id": "script.all_toggle", "state_entity": "input_boolean.all_power"},
    # panel.py switches the lock icon between mdi:lock and mdi:lock-open-variant by state
    {"label": "Lock", "icon": "mdi:lock", "domain": "lock", "service": "toggle",
     "entity_id": "lock.front_door"},
    {"label": "Next", "icon": "mdi:arrow-right-bold", "nav": "next"},
]

PAGE2 = [
    # text-only buttons (no icon); "\n" splits the label into two lines
    _scene("Movie\nnight", "scene.movie_night"),
    _scene("Good\nnight", "scene.good_night"),
    _scene("Good\nmorning", "scene.good_morning"),

    {"label": "Heater", "domain": "switch", "service": "toggle",
     "entity_id": "switch.heater_plug"},
    {"label": "Plant\nlight", "domain": "switch", "service": "toggle",
     "entity_id": "switch.plant_light"},
    {"label": "3D\nprinter", "domain": "switch", "service": "toggle",
     "entity_id": "switch.printer_plug"},

    # a select entity: the button matching the current option is highlighted
    {"label": "LED\nclock", "domain": "select", "service": "select_option",
     "entity_id": "select.led_panel_mode", "data": {"option": "Clock"}},
    {"label": "LED\nweather", "domain": "select", "service": "select_option",
     "entity_id": "select.led_panel_mode", "data": {"option": "Weather"}},
    {"label": "LED\nstocks", "domain": "select", "service": "select_option",
     "entity_id": "select.led_panel_mode", "data": {"option": "Stocks"}},

    None, None, None,
    None, None, None,

    {"label": "←\nBack", "nav": "prev"},
    None,
    None,
]
PAGES = [PAGE1, PAGE2]

# When fetching states for the ON/OFF display, scene.* is stateless,
# so it's always drawn as "not selected".
STATEFUL_DOMAINS = {"light", "switch", "fan", "lock", "input_boolean"}
