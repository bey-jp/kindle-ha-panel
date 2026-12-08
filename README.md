# Kindle HA Panel

**English** | [日本語](README.ja.md)

Turn a jailbroken Kindle's e-ink screen and touch panel into a Home Assistant switch panel.

![Panel (English labels)](images/panel_en.png)

- 3 columns × 6 rows = 18 buttons × multiple pages. Tap to control lights, appliances and locks
- ON is white text on black, OFF is black text on white
- Sci-fi monitor style design (diagonal hatching, a grid with + ticks, hazard tape on lock buttons)
- Comes with an MQTT bridge that turns the Kindle's front light into an HA switch
- **Nothing is installed on the Kindle.** Everything runs as Python on a server such as a Raspberry Pi

Tested with: Kindle Paperwhite 10th gen (PW4, 1072x1448, goodix-ts touch), Raspberry Pi 5, Home Assistant 2026.11

## How it works

```
[Kindle]  touch (/dev/input/event2)
   │  keeps reading cat /dev/input/event2 over SSH
   ▼
[server: touch_daemon.py]  tap position → button → call the service via HA's REST API
   │
[panel.py]  get states from HA → build the panel image → send it over SFTP and show it with eips
   ▼
[the Kindle's screen is redrawn]
```

## Requirements

- A jailbroken Kindle you can log in to as root over SSH (USBNetLite, etc.)
  - Follow each tool's own instructions to jailbreak. **Automatic firmware updates can remove the jailbreak**, so airplane mode or blocking updates is recommended.
- A server that runs Python 3 (a Raspberry Pi, etc.)
- `pip install -r requirements.txt`
- Font: Noto Sans CJK JP Black (on Raspberry Pi OS / Debian: `sudo apt install fonts-noto-cjk-extra`). It covers Latin letters too
- A Home Assistant long-lived access token

## Setup

1. Copy `config.py.example` to `config.py` and fill in HA's URL and token, and the Kindle's IP and password.
2. Check the touch device: on the Kindle, `cat /proc/bus/input/devices`. On the PW4 it was `/dev/input/event2` (goodix-ts).
   On other models, tap the four corners of the screen and check that the coordinates match the screen pixels (no correction was needed on the PW4).
3. Set up the buttons in `entities.py` (below).
4. Test: `python3 touch_daemon.py`
5. Run it permanently: fix the paths and user in `systemd/kindle30-switch.service`, put it in `/etc/systemd/system/`, then
   `sudo systemctl enable --now kindle30-switch`

## Buttons (entities.py)

One page = a list of 18 items, left to right, top to bottom. Use `None` for an empty cell.

```python
{"label": "Bath", "icon": "mdi:lightbulb", "domain": "light", "service": "toggle",
 "entity_id": "light.bathroom"},
{"label": "All lights", "icon": "mdi:lightbulb-group", "domain": "script", "service": "turn_on",
 "entity_id": "script.all_toggle", "state_entity": "input_boolean.all_power"},
{"label": "Next", "icon": "mdi:arrow-right-bold", "nav": "next"},
```

| Key | Meaning |
|---|---|
| `label` | Text on the button (`\n` for two lines) |
| `icon` | Icon (`mdi:` name). With it: icon + label. Without it: text only |
| `domain` / `service` / `entity_id` | The HA service to call |
| `data` | Extra data for the service (e.g. `{"option": "..."}` for `select_option`) |
| `state_entity` | Show the ON/OFF state of a different entity |
| `nav` | `"next"` / `"prev"` to change pages |

The included `entities.py` is an English example. The author's real setup (with Japanese labels) is in `examples/entities_ja.py`.

To add icons, add their code points to `MDI_CODEPOINTS` in `panel.py`.
For `lock`, it locks or unlocks depending on the state (HA has no lock.toggle). Lock buttons get hazard stripes (choose which with `HAZARD_ENTITY_IDS` in `config.py`).

## Messages

What appears on the panel is exactly the `label` text from `entities.py`.
Terminal and log messages are in English, or in Japanese when the system language is Japanese (`LANG=ja_JP...`).

## Front light (optional)

`backlight_bridge.py` listens on MQTT `kindle/backlight/set` (ON/OFF), switches the Kindle's front light,
and reports the state on `kindle/backlight/state`. On the HA side, add it as an MQTT switch:

```yaml
mqtt:
  switch:
    - name: kindle30light
      command_topic: kindle/backlight/set
      state_topic: kindle/backlight/state
```

While the front light is off, the panel switches to a white background so it stays readable.
If your switch has a different entity ID, set `BACKLIGHT_ENTITY_ID` in `config.py`.

## Gotchas

- On some models, `initctl stop powerd` **disables touch**. To stop sleeping, this uses `lipc-set-prop -i com.lab126.powerd preventScreenSaver 1` instead.
- The stock UI's clock and battery indicator draw over the panel, so it runs `initctl stop statusbar` every time it draws.
- The stock UI (framework) also receives taps and can redraw over the panel, so it's stopped while the panel is shown. To go back to the stock UI, run `initctl start framework` on the Kindle.
- It's e-ink, so it takes a few seconds from a tap until the screen changes.

## License

- Code in this repository: MIT License (`LICENSE`)
- `fonts/materialdesignicons-webfont.ttf` (@mdi/font 7.4.47): Pictogrammers (https://pictogrammers.com/docs/general/license/)
- Jailbreaking voids the manufacturer's warranty. Use at your own risk.

Blog (Japanese): https://bey.jp/
