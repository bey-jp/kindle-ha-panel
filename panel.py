#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Kindle30(WP4) タッチスイッチパネルの画像生成 + 転送。

entities.py の BUTTONS 定義に従い PANEL_WIDTH x PANEL_HEIGHT のグリッド画像を作り、
SSH(パスワード認証)/SFTP で Kindle に送り、eips で表示する。

デザインはアニメ「シドニアの騎士」のモニター画面風
(黒背景・薄いグレーの斜線ハッチ・グリッドの+ティック・警戒斜線)に寄せている。
ボタン同士の区切りは「+」ティック付きのグリッド線のみが担い、ボタン単位の
個別の枠線は描かない。フォントは極太の Noto Sans CJK JP Black
(Debian/Raspberry Pi OS なら fonts-noto-cjk-extra パッケージ)。

touch_daemon.py から「タップ→トグル後の再描画」としても呼ばれる。
座標判定(touch_daemon.py)は本ファイルが決めるグリッドの行数・列数と対応しているため、
COLS/ROWSやレイアウトを変更したら touch_daemon.py 側の GRID 設定も合わせて変更すること。
"""

import time
import requests
from PIL import Image, ImageDraw, ImageFont
import paramiko

import config
from entities import PAGES, STATEFUL_DOMAINS

WIDTH, HEIGHT = config.PANEL_WIDTH, config.PANEL_HEIGHT
COLS, ROWS = 3, 6  # 各ページの要素数(18)と一致させること

# 現在表示中のページ番号(0始まり)。touch_daemon.pyのnavボタン処理から
# set_page()/next_page()/prev_page()経由で変更される。
CURRENT_PAGE = 0


def get_buttons():
    return PAGES[CURRENT_PAGE]


def set_page(index):
    global CURRENT_PAGE
    CURRENT_PAGE = index % len(PAGES)


def go_page(delta):
    set_page(CURRENT_PAGE + delta)

FONT_PATH = "/usr/share/fonts/opentype/noto/NotoSansCJK-Black.ttc"

# 1ページ目のアイコン用(HAと同じ Material Design Icons。@mdi/font 7.4.47 の webfont)。
# entities.py の "icon": "mdi:xxx" を下のコードポイント表で文字に変換して描く。
# 新しいアイコンを使うときは、materialdesignicons.css の .mdi-xxx::before の値を足すこと。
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

# 直近に実際へ送信したflIntensity値。他ボタン操作でのrefresh()のたびに毎回
# 無条件でlipc-set-propを送っていたところ、switch.kindle30light側と連動して
# 意図せずトグルしてしまう不具合があったため、値が変わる時だけ送るようにする
# (2026-09-25)。
_last_backlight_value = None

# 「工事現場の警戒斜線」を貼る特別扱いのボタン(SF モニター風の警告表示)
HAZARD_ENTITY_IDS = {"lock.sesami_5_pro"}

# Kindle30本体のバックライト(MQTT経由)。OFFの間は黒地だと何も見えなくなるため、
# パネル全体を白地に反転して表示する(2026-09-25)。
BACKLIGHT_ENTITY_ID = "switch.kindle30light"

BLACK, WHITE = 0, 255


def _font(size):
    return ImageFont.truetype(FONT_PATH, size)


def _icon_font(size):
    return ImageFont.truetype(ICON_FONT_PATH, size)


def resolve_icon(btn, state):
    """ボタンに描くアイコン名を返す(無ければNone)。鍵はHAと同じく状態で切り替える。"""
    icon = btn.get("icon")
    if icon and btn.get("domain") == "lock" and state == "unlocked":
        icon = "mdi:lock-open-variant"
    return icon if icon in MDI_CODEPOINTS else None


def draw_icon_and_label(draw, box, icon, label, text_color):
    """box(x0,y0,x1,y1)の中に、上にアイコン・下にラベルを中央揃えで描く。"""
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
    """HAから現在のstateを取得する。取得失敗時はNoneを返す(OFF扱い)。"""
    try:
        r = requests.get(
            f"{config.HA_URL}/api/states/{entity_id}", headers=HEADERS, timeout=3
        )
        if r.status_code == 200:
            return r.json().get("state")
    except Exception as e:
        print(f"[WARN] state取得失敗 {entity_id}: {e}")
    return None


def cell_bounds(index):
    """ボタンindexからグリッドのセル座標(x0,y0,x1,y1)を返す。touch_daemon.pyの座標判定と共通利用。"""
    cell_w = WIDTH // COLS
    cell_h = HEIGHT // ROWS
    col = index % COLS
    row = index // COLS
    x0 = col * cell_w
    y0 = row * cell_h
    return x0, y0, x0 + cell_w, y0 + cell_h


def button_at(x, y):
    """タップ座標(x,y)がどのボタンindexに属するかを返す。範囲外はNone。"""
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
# 装飾パーツ(SF モニター風: 黒背景+薄グレー斜線ハッチ・警戒斜線・+グリッド)
# 斜線は全て「右上→左下」方向(実装上は素直な斜線を作ってから左右反転させている)
# ==========================================

def _diag_tile(w, h, spacing, fill, line_width, bg):
    """左上→右下の斜線タイルを作り、左右反転して右上→左下に直す。"""
    tile = Image.new("L", (w, h), color=bg)
    d = ImageDraw.Draw(tile)
    for c in range(-h, w, spacing):
        d.line([(c, 0), (c + h, h)], fill=fill, width=line_width)
    return tile.transpose(Image.FLIP_LEFT_RIGHT)


def _hatch_tile(w, h, spacing=20, line_width=2, bg=BLACK):
    """薄いグレーの斜線タイル。背景が黒地/白地どちらでも斜線が見えるよう、
    背景色に応じてグレーの濃さを変える(黒地→やや明るいグレー、白地→やや暗いグレー)。
    """
    fill = 95 if bg == BLACK else 200
    return _diag_tile(w, h, spacing, fill, line_width, bg)


def _hazard_tile(w, h, spacing=26, stripe_width=13, black=BLACK, white=WHITE):
    """工事現場の警戒テープ風の太い黒白斜線タイル。"""
    return _diag_tile(w, h, spacing, black, stripe_width, white)


def draw_background_hatch(img, bg=BLACK):
    tile = _hatch_tile(WIDTH, HEIGHT, bg=bg)
    img.paste(tile, (0, 0))


def draw_plus_grid(draw, line_color=WHITE):
    """セルの境界線と、その交点に小さな「+」ティックを描く。
    ボタン同士の区切りはこのグリッド線のみが担う(ボタン単位の個別枠線は描かない)。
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

    # 外枠(モニターの縁)
    draw.rectangle([0, 0, WIDTH - 1, HEIGHT - 1], outline=line_color, width=4)


def fit_font(draw, lines, max_text_width, max_total_height, max_size=72, min_size=22):
    """全行が同じフォントサイズで、指定した幅・高さに収まる最大サイズを探す。"""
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


TEXT_Y_OFFSET = 2  # 文字が少し上に寄って見えるため、全体を2pxほど下にずらす


def draw_label(draw, lines, cx, top_y, font, line_h, text_color):
    """枠なしでラベルをそのまま描く(1行ずつ中央揃え)。"""
    y = top_y
    for line in lines:
        bbox = draw.textbbox((0, 0), line, font=font)
        tw = bbox[2] - bbox[0]
        draw.text(
            (cx - tw // 2, y - bbox[1] + TEXT_Y_OFFSET), line, font=font, fill=text_color
        )
        y += line_h


def draw_hazard_button(img, draw, cell, btn, is_on, icon=None):
    """セサミ鍵専用のデザイン: 外周は警戒斜線のまま、内側の矩形だけがON/OFFで白黒反転する。
    OFF=白地黒文字、ON=黒地白文字(通常ボタンと同じ反転ルール)。
    """
    hz = _hazard_tile(cell[2] - cell[0], cell[3] - cell[1])
    img.paste(hz, (cell[0], cell[1]))

    # 斜線が最低1周期分は見えるよう、内側矩形は縞の1ピッチ以上内側にとる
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
    # バックライトOFFの間は黒地だと何も見えないため、ページ全体の下地(空欄セルや
    # グリッド線)はバックライトに応じて白黒を切り替える。ただし各ボタンの
    # ON/OFF表示(白地黒文字=OFF、黒地白文字=ON)は下地の色に関係なく常に絶対値で
    # 描く(以前は「ONは背景に溶け込ませる」実装だったため、下地を反転すると
    # ON/OFFの見た目まで一緒に反転してしまっていた。2026-09-25修正)。
    page_bg = BLACK if backlight_on else WHITE
    grid_color = WHITE if backlight_on else BLACK

    img = Image.new("L", (WIDTH, HEIGHT), color=page_bg)
    draw_background_hatch(img, bg=page_bg)
    draw = ImageDraw.Draw(img)
    draw_plus_grid(draw, line_color=grid_color)

    for i, btn in enumerate(get_buttons()):
        x0, y0, x1, y1 = cell_bounds(i)

        if btn is None:
            # 空欄セル: 下地テーマに関わらず常に白地(薄いグレー斜線入り)にする
            pad = 10
            cell = [x0 + pad, y0 + pad, x1 - pad, y1 - pad]
            tile = _hatch_tile(cell[2] - cell[0], cell[3] - cell[1], bg=WHITE)
            img.paste(tile, (cell[0], cell[1]))
            continue
        pad = 10
        cell = [x0 + pad, y0 + pad, x1 - pad, y1 - pad]
        cx = (x0 + x1) // 2

        # ページ送りボタン(nav)はHAの状態を持たないので常にOFF表示のまま
        is_on = False
        state = None
        if "nav" not in btn:
            if btn["domain"] == "select" and "data" in btn:
                # 現在選択中のoption名と一致するボタンだけを強調表示する
                state = fetch_state(btn["entity_id"])
                is_on = state == btn["data"].get("option")
            elif "state_entity" in btn:
                # 操作先(scriptなど)と状態表示に使うエンティティが別のボタン(例: 全トグル)
                state = fetch_state(btn["state_entity"])
                is_on = state == STATE_ON_VALUES.get(btn["state_entity"].split(".")[0])
            elif btn["domain"] in STATEFUL_DOMAINS:
                state = fetch_state(btn["entity_id"])
                is_on = state == STATE_ON_VALUES.get(btn["domain"])

            if btn["entity_id"] in HAZARD_ENTITY_IDS:
                draw_hazard_button(img, draw, cell, btn, is_on,
                                   icon=resolve_icon(btn, state))
                continue

        # OFF: 白地(薄いグレー斜線入り)に黒文字
        # ON : 黒地(薄いグレー斜線入り)に白文字
        # ページ全体の下地色(page_bg)に関わらず、常にこの絶対色で描く。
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

        # タッチを生かすため powerd は落とさず、スクリーンセーバーだけ防止する
        _, stdout, _ = ssh.exec_command(
            "lipc-set-prop -i com.lab126.powerd preventScreenSaver 1"
        )
        stdout.read()

        # statusbar(Kindle純正の時計/バッテリー表示)がパネルの上に重なって
        # 出てくるため止める。タッチには影響しない。
        _, stdout, _ = ssh.exec_command("initctl stop statusbar")
        stdout.read()

        # Kindle純正UI(framework = ホーム画面 KPPMainApp)が裏で動いていると、
        # パネルへのタップがホーム画面にも届き、ホーム画面が再描画されてパネルを
        # 上書きしてしまう(「次へ」でKindleのトップページが出るバグ、2026-11-08)。
        # タッチは /dev/input/event2 を直接読んでいるので framework は不要。
        # 動いている時だけ止める(Kindle再起動で復活するため毎回確認する)。
        # 純正UIに戻すときは Kindle で `initctl start framework`。
        _, stdout, _ = ssh.exec_command(
            "initctl status framework | grep -q running && initctl stop framework; true"
        )
        stdout.read()

        sftp = ssh.open_sftp()
        sftp.put(local_image, REMOTE_IMAGE)
        sftp.close()

        _, stdout, _ = ssh.exec_command(f"eips -c ; sleep 1 ; eips -f -g {REMOTE_IMAGE}")
        stdout.read()

        # switch.kindle30light(MQTT)の状態に合わせてバックライトを設定する。
        # 値が前回と同じなら送らない(無条件送信だと他ボタン操作のたびに
        # switch.kindle30light側が連動してトグルしてしまう不具合があった)。
        global _last_backlight_value
        backlight_value = 12 if backlight_on else 0
        if backlight_value != _last_backlight_value:
            _, stdout, _ = ssh.exec_command(
                f"lipc-set-prop -i com.lab126.powerd flIntensity {backlight_value}"
            )
            stdout.read()
            _last_backlight_value = backlight_value

        print("Kindle30 スイッチパネルの更新が完了しました。")
    finally:
        ssh.close()


def refresh():
    backlight_on = fetch_state(BACKLIGHT_ENTITY_ID) != "off"
    img = build_image(backlight_on)
    push_to_kindle(img, backlight_on)


if __name__ == "__main__":
    refresh()
