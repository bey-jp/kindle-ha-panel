#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Image generation + transfer for the Kindle (Paperwhite 4) touch switch panel.

Builds a PANEL_WIDTH x PANEL_HEIGHT grid image from the buttons in entities.py,
sends it to the Kindle over SSH (password auth) / SFTP, and shows it with eips.

The design is inspired by the monitor screens in the anime "Knights of Sidonia"
(black background, light gray diagonal hatching, + ticks on the grid, hazard stripes).
Buttons are separated only by the grid lines with + ticks; individual buttons
have no borders. The font is the extra-bold Noto Sans CJK JP Black
(on Debian / Raspberry Pi OS: the fonts-noto-cjk-extra package). It covers Latin letters too.

Also called from touch_daemon.py to redraw after a tap toggles something.
Hit-testing (touch_daemon.py) depends on the grid rows/columns defined here,
so if you change COLS/ROWS or the layout, update the GRID settings in touch_daemon.py too.
"""

import time
import requests
from PIL import Image, ImageDraw, ImageFont
import paramiko

import config
from entities import PAGES, STATEFUL_DOMAINS
from lang import M

WIDTH, HEIGHT = config.PANEL_WIDTH, config.PANEL_HEIGHT
COLS, ROWS = 3, 6  # must match the number of items per page (18)

# Current page number (0-based). Changed from touch_daemon.py's nav button handling
# via set_page()/next_page()/prev_page().
CURRENT_PAGE = 0


def get_buttons():
    return PAGES[CURRENT_PAGE]


def set_page(index):
    global CURRENT_PAGE
    CURRENT_PAGE = index % len(PAGES)


def go_page(delta):
    set_page(CURRENT_PAGE + delta)

FONT_PATH = "/usr/share/fonts/opentype/noto/NotoSansCJK-Black.ttc"

# For icons (the same Material Design Icons as HA; the @mdi/font 7.4.47 webfont).
# "icon": "mdi:xxx" in entities.py is turned into a character using the code point table below.
# To use a new icon, add the value of .mdi-xxx::before from materialdesignicons.css.
import os
ICON_FONT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                              "fonts", "materialdesignicons-webfont.ttf")
MDI_CODEPOINTS = {
    "mdi:desk": 0xF1239,
    "mdi:lightbulb": 0xF0335,
    "mdi:tablet-dashboard": 0xF0ECE,
    "mdi:brightness-6": 0xF00DF,
    "mdi:ceiling-light-multiple-outline": 0xF18DE,
    "mdi:ceiling-fan": 0xF1797,
    "mdi:fan": 0xF0210,
    "mdi:power": 0xF0425,
    "mdi:lightbulb-group": 0xF1253,
    "mdi:lock": 0xF033E,
    "mdi:lock-open-variant": 0xF0FC6,
    "mdi:arrow-right-bold": 0xF0734,
}

STATE_ON_VALUES = {
    "light": "on",
    "switch": "on",
    "fan": "on",
    "lock": "locked",
    "input_boolean": "on",
}

HEADERS = {
    "Authorization": f"Bearer {config.HA_TOKEN}",
    "Content-Type": "application/json",
}

REMOTE_IMAGE = "/mnt/us/documents/kindle30_switch.png"

# The flIntensity value last actually sent. Sending lipc-set-prop unconditionally on every
# refresh() caused switch.kindle30light to follow along and toggle unintentionally,
# so it's only sent when the value changes
# (2026-09-25).
_last_backlight_value = None

# Buttons that get the "construction site hazard stripes" (a sci-fi monitor style warning)
# Default: every lock. Set HAZARD_ENTITY_IDS in config.py to choose specific entities.
HAZARD_ENTITY_IDS = getattr(config, "HAZARD_ENTITY_IDS", None)

# The Kindle's own front light (via MQTT). While it's OFF, a black background is invisible,
# so the whole panel is inverted to a white background (2026-09-25).
# Set BACKLIGHT_ENTITY_ID in config.py if your front light switch has a different name.
BACKLIGHT_ENTITY_ID = getattr(config, "BACKLIGHT_ENTITY_ID", "switch.kindle30light")

BLACK, WHITE = 0, 255


def _font(size):
    return ImageFont.truetype(FONT_PATH, size)


def _icon_font(size):
    return ImageFont.truetype(ICON_FONT_PATH, size)


def resolve_icon(btn, state):
    """Return the icon name to draw on the button (None if none). Locks switch by state, like HA."""
    icon = btn.get("icon")
    if icon and btn.get("domain") == "lock" and state == "unlocked":
        icon = "mdi:lock-open-variant"
    return icon if icon in MDI_CODEPOINTS else None


def draw_icon_and_label(draw, box, icon, label, text_color):
    """Draw an icon on top and a label below, centered in box (x0,y0,x1,y1)."""
    bx0, by0, bx1, by1 = box
    bw, bh = bx1 - bx0, by1 - by0
    cx = (bx0 + bx1) // 2
    gap = 4
    icon_size = min(int(bh * 0.52), 120)
    ifont = _icon_font(icon_size)
    glyph = chr(MDI_CODEPOINTS[icon])
    ib = draw.textbbox((0, 0), glyph, font=ifont)
    ih = ib[3] - ib[1]

    lines = label.split("\n")
    font, line_h = fit_font(draw, lines, bw - 20, bh - ih - gap, max_size=54)
    total_h = ih + gap + line_h * len(lines)
    y = by0 + (bh - total_h) // 2
    draw.text((cx - (ib[2] - ib[0]) // 2 - ib[0], y - ib[1]), glyph,
              font=ifont, fill=text_color)
    draw_label(draw, lines, cx, y + ih + gap, font, line_h, text_color)


def fetch_state(entity_id):
    """Get the current state from HA. Returns None on failure (treated as OFF)."""
    try:
        r = requests.get(
            f"{config.HA_URL}/api/states/{entity_id}", headers=HEADERS, timeout=3
        )
        if r.status_code == 200:
            return r.json().get("state")
    except Exception as e:
        print(M(f"[WARN] failed to get state {entity_id}: {e}", f"[WARN] state取得失敗 {entity_id}: {e}"))
    return None


def cell_bounds(index):
    """Return the grid cell (x0,y0,x1,y1) for a button index. Shared with touch_daemon.py's hit-testing."""
    cell_w = WIDTH // COLS
    cell_h = HEIGHT // ROWS
    col = index % COLS
    row = index // COLS
    x0 = col * cell_w
    y0 = row * cell_h
    return x0, y0, x0 + cell_w, y0 + cell_h


def button_at(x, y):
    """Return the button index for a tap at (x,y). None if outside."""
    cell_w = WIDTH // COLS
    cell_h = HEIGHT // ROWS
    if not (0 <= x < WIDTH and 0 <= y < HEIGHT):
        return None
    col = x // cell_w
    row = y // cell_h
    index = row * COLS + col
    buttons = get_buttons()
    if 0 <= index < len(buttons) and buttons[index] is not None:
        return index
    return None


# ==========================================
# Decorations (sci-fi monitor style: black background + light gray hatching, hazard stripes, + grid)
# All diagonals run top-right -> bottom-left (drawn as plain diagonals, then mirrored)
# ==========================================

def _diag_tile(w, h, spacing, fill, line_width, bg):
    """Make a top-left -> bottom-right diagonal tile, then mirror it to top-right -> bottom-left."""
    tile = Image.new("L", (w, h), color=bg)
    d = ImageDraw.Draw(tile)
    for c in range(-h, w, spacing):
        d.line([(c, 0), (c + h, h)], fill=fill, width=line_width)
    return tile.transpose(Image.FLIP_LEFT_RIGHT)


def _hatch_tile(w, h, spacing=20, line_width=2, bg=BLACK):
    """Light gray diagonal tile. So the lines show on both black and white backgrounds,
    the gray level depends on the background (black -> lighter gray, white -> darker gray).
    """
    fill = 95 if bg == BLACK else 200
    return _diag_tile(w, h, spacing, fill, line_width, bg)


def _hazard_tile(w, h, spacing=26, stripe_width=13, black=BLACK, white=WHITE):
    """Thick black-and-white diagonal tile like construction hazard tape."""
    return _diag_tile(w, h, spacing, black, stripe_width, white)


def draw_background_hatch(img, bg=BLACK):
    tile = _hatch_tile(WIDTH, HEIGHT, bg=bg)
    img.paste(tile, (0, 0))


def draw_plus_grid(draw, line_color=WHITE):
    """Draw the cell borders and small + ticks where they cross.
    Buttons are separated only by these grid lines (no borders per button).
    """
    cell_w = WIDTH // COLS
    cell_h = HEIGHT // ROWS

    for col in range(1, COLS):
        x = col * cell_w
        draw.line([(x, 0), (x, HEIGHT)], fill=line_color, width=1)
    for row in range(1, ROWS):
        y = row * cell_h
        draw.line([(0, y), (WIDTH, y)], fill=line_color, width=1)

    tick = 7
    for col in range(1, COLS):
        for row in range(1, ROWS):
            x, y = col * cell_w, row * cell_h
            draw.line([(x - tick, y), (x + tick, y)], fill=line_color, width=2)
            draw.line([(x, y - tick), (x, y + tick)], fill=line_color, width=2)

    # outer frame (the monitor's edge)
    draw.rectangle([0, 0, WIDTH - 1, HEIGHT - 1], outline=line_color, width=4)


def fit_font(draw, lines, max_text_width, max_total_height, max_size=72, min_size=22):
    """Find the largest font size, the same for every line, that fits the given width and height."""
    size = max_size
    while size > min_size:
        font = _font(size)
        line_h = size + 16
        total_h = line_h * len(lines)
        widest = max(
            draw.textbbox((0, 0), line, font=font)[2] for line in lines
        )
        if widest <= max_text_width and total_h <= max_total_height:
            return font, line_h
        size -= 2
    return _font(min_size), min_size + 16


TEXT_Y_OFFSET = 2  # text looks a bit high, so shift everything down about 2 px


def draw_label(draw, lines, cx, top_y, font, line_h, text_color):
    """Draw the label as is, without a frame (each line centered)."""
    y = top_y
    for line in lines:
        bbox = draw.textbbox((0, 0), line, font=font)
        tw = bbox[2] - bbox[0]
        draw.text(
            (cx - tw // 2, y - bbox[1] + TEXT_Y_OFFSET), line, font=font, fill=text_color
        )
        y += line_h


def draw_hazard_button(img, draw, cell, btn, is_on, icon=None):
    """Design for the lock button: the outer ring keeps the hazard stripes, only the inner box inverts for ON/OFF.
    OFF = black text on white, ON = white text on black (same as normal buttons).
    """
    hz = _hazard_tile(cell[2] - cell[0], cell[3] - cell[1])
    img.paste(hz, (cell[0], cell[1]))

    # inner box sits at least one stripe pitch inside, so at least one full stripe shows
    inset = 32
    inner = [cell[0] + inset, cell[1] + inset, cell[2] - inset, cell[3] - inset]
    iw, ih = inner[2] - inner[0], inner[3] - inner[1]

    if is_on:
        tile = _hatch_tile(iw, ih, bg=BLACK)
        img.paste(tile, (inner[0], inner[1]))
        text_color = WHITE
    else:
        tile = _hatch_tile(iw, ih, bg=WHITE)
        img.paste(tile, (inner[0], inner[1]))
        text_color = BLACK

    if icon:
        pad = 6
        draw_icon_and_label(draw, [inner[0] + pad, inner[1] + pad, inner[2] - pad, inner[3] - pad],
                            icon, btn["label"], text_color)
        return

    lines = btn["label"].split("\n")
    max_text_w = (inner[2] - inner[0]) - 20
    max_total_h = (inner[3] - inner[1]) - 20
    font, line_h = fit_font(draw, lines, max_text_w, max_total_h)

    cx = (cell[0] + cell[2]) // 2
    total_h = line_h * len(lines)
    top_y = (inner[1] + inner[3] - total_h) // 2
    draw_label(draw, lines, cx, top_y, font, line_h, text_color)


def build_image(backlight_on=True):
    # While the front light is OFF, black is invisible, so the page background (empty cells and
    # grid lines) switches between black and white with the front light. Each button's
    # ON/OFF look (black on white = OFF, white on black = ON) is always drawn in absolute colors,
    # whatever the background (it used to blend ON into the background, so inverting the background
    # inverted the ON/OFF look too. Fixed 2026-09-25).
    page_bg = BLACK if backlight_on else WHITE
    grid_color = WHITE if backlight_on else BLACK

    img = Image.new("L", (WIDTH, HEIGHT), color=page_bg)
    draw_background_hatch(img, bg=page_bg)
    draw = ImageDraw.Draw(img)
    draw_plus_grid(draw, line_color=grid_color)

    for i, btn in enumerate(get_buttons()):
        x0, y0, x1, y1 = cell_bounds(i)

        if btn is None:
            # empty cell: always white (with light gray hatching), whatever the theme
            pad = 10
            cell = [x0 + pad, y0 + pad, x1 - pad, y1 - pad]
            tile = _hatch_tile(cell[2] - cell[0], cell[3] - cell[1], bg=WHITE)
            img.paste(tile, (cell[0], cell[1]))
            continue
        pad = 10
        cell = [x0 + pad, y0 + pad, x1 - pad, y1 - pad]
        cx = (x0 + x1) // 2

        # page buttons (nav) have no HA state, so they're always drawn OFF
        is_on = False
        state = None
        if "nav" not in btn:
            if btn["domain"] == "select" and "data" in btn:
                # highlight only the button matching the currently selected option
                state = fetch_state(btn["entity_id"])
                is_on = state == btn["data"].get("option")
            elif "state_entity" in btn:
                # buttons whose action target (a script, etc.) differs from the entity shown (e.g. toggle all)
                state = fetch_state(btn["state_entity"])
                is_on = state == STATE_ON_VALUES.get(btn["state_entity"].split(".")[0])
            elif btn["domain"] in STATEFUL_DOMAINS:
                state = fetch_state(btn["entity_id"])
                is_on = state == STATE_ON_VALUES.get(btn["domain"])

            if (btn["entity_id"] in HAZARD_ENTITY_IDS if HAZARD_ENTITY_IDS is not None
                    else btn["entity_id"].startswith("lock.")):
                draw_hazard_button(img, draw, cell, btn, is_on,
                                   icon=resolve_icon(btn, state))
                continue

        # OFF: black text on white (with light gray hatching)
        # ON : white text on black (with light gray hatching)
        # always drawn in these absolute colors, whatever the page background (page_bg).
        cell_w, cell_h = cell[2] - cell[0], cell[3] - cell[1]
        cell_bg = BLACK if is_on else WHITE
        text_color = WHITE if is_on else BLACK
        tile = _hatch_tile(cell_w, cell_h, bg=cell_bg)
        img.paste(tile, (cell[0], cell[1]))

        icon = resolve_icon(btn, state)
        if icon:
            draw_icon_and_label(draw, [cell[0] + 8, cell[1] + 8, cell[2] - 8, cell[3] - 8],
                                icon, btn["label"], text_color)
            continue

        label = btn["label"]
        lines = label.split("\n")
        box_width = (cell[2] - cell[0]) - 16
        max_total_height = (cell[3] - cell[1]) - 16
        font, line_h = fit_font(draw, lines, box_width - 20, max_total_height)

        total_h = line_h * len(lines)
        top_y = y0 + (y1 - y0 - total_h) // 2
        draw_label(draw, lines, cx, top_y, font, line_h, text_color)

    return img


def push_to_kindle(img, backlight_on=True):
    local_image = "/tmp/kindle30_switch.png"
    img.save(local_image, "PNG")

    ssh = paramiko.SSHClient()
    ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        ssh.connect(
            config.KINDLE_IP,
            username=config.KINDLE_USER,
            password=config.KINDLE_PASSWORD,
            timeout=15,
        )

        # keep powerd running so touch keeps working; only prevent the screensaver
        _, stdout, _ = ssh.exec_command(
            "lipc-set-prop -i com.lab126.powerd preventScreenSaver 1"
        )
        stdout.read()

        # the statusbar (the Kindle's own clock/battery) shows up on top of the panel,
        # so stop it. It doesn't affect touch.
        _, stdout, _ = ssh.exec_command("initctl stop statusbar")
        stdout.read()

        # If the Kindle's own UI (framework = the KPPMainApp home screen) runs in the background,
        # taps on the panel also reach the home screen, which redraws over the panel
        # (bug where "Next" showed the Kindle home page, 2026-11-08).
        # Touch is read directly from /dev/input/event2, so framework isn't needed.
        # Stop it only if it's running (it comes back after a Kindle reboot, so check every time).
        # To go back to the stock UI, run `initctl start framework` on the Kindle.
        _, stdout, _ = ssh.exec_command(
            "initctl status framework | grep -q running && initctl stop framework; true"
        )
        stdout.read()

        sftp = ssh.open_sftp()
        sftp.put(local_image, REMOTE_IMAGE)
        sftp.close()

        _, stdout, _ = ssh.exec_command(f"eips -c ; sleep 1 ; eips -f -g {REMOTE_IMAGE}")
        stdout.read()

        # set the front light to match switch.kindle30light (MQTT).
        # don't send if the value is unchanged (sending unconditionally made
        # switch.kindle30light toggle along on every other button press).
        global _last_backlight_value
        backlight_value = 12 if backlight_on else 0
        if backlight_value != _last_backlight_value:
            _, stdout, _ = ssh.exec_command(
                f"lipc-set-prop -i com.lab126.powerd flIntensity {backlight_value}"
            )
            stdout.read()
            _last_backlight_value = backlight_value

        print(M("Kindle switch panel updated.", "Kindle30 スイッチパネルの更新が完了しました。"))
    finally:
        ssh.close()


def refresh():
    backlight_on = fetch_state(BACKLIGHT_ENTITY_ID) != "off"
    img = build_image(backlight_on)
    push_to_kindle(img, backlight_on)


if __name__ == "__main__":
    refresh()
