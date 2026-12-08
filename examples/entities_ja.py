# 筆者（Bey.jp）の実際の設定（日本語ラベル）。使うときは entities.py にコピーして書き換える。
# The author's real setup with Japanese labels. To use it, copy it to entities.py and edit.

# タッチパネルに並べるボタンの定義。
# 上から順に並び、panel.py が 3列xN行のグリッドとして描画する。
# action の書式は HA REST API の POST /api/services/<domain>/<service> にそのまま渡す。
#
# 出典: automations.yaml の smc_pad_event 連動先(SMC-PADと同一の操作対象)。
# ただし MIDI ノブによる連続値のブライトネス/速度調整(smc_pad_knob_*)は
# タップ操作に馴染まないため対象外とし、単発トグル/シーン適用のみを収録した。
#
# PAGES は「1ページ = セル数(COLS*ROWS)と同じ要素数のリスト」の集まり。
# インデックス = row*COLS + col で並べる。空欄セルにしたい場所には None を入れる。
# ページ送りボタンには domain/service/entity_id の代わりに "nav": "next"/"prev" を持たせる
# (touch_daemon.py: handle_nav_button() が処理し、HAへは何も送らずページ切り替えのみ行う)。
#
# 2026-09-25: ダブルタップ対応を試したが実機でうまく検知できず撤回。
# 代わりに2ページ制にして「天上 通常」を2ページ目へ移動した。

# 2026-11-08: 3ページ構成に整理。
#   1ページ目 = 照明・電球・シーリングファン・植物風・鍵・全照明(アイコン付き。2026-11-09 全消灯から入れ替え)
#   2ページ目 = シーリングファンライト(上半分=和室 scene.wa_*、下半分=洋室 scene.yo_*)
#   2ページ目の空欄 = 温室Hot・植物ライト
#   3ページ目 = LEDパネル 96x16 の表示切替 + セサミボット2・首振り・BTスピーカー・3Dプリンター
#              + 5段目に Keybow・LEDテープ(2026-11-09)
# 停止中の扇風機(fan.xiaomi_p43_7dfc_fan)とLEDパネル17x7(サービス停止中)は外した。

def _scene(label, entity_id, **extra):
    return {"label": label, "domain": "scene", "service": "turn_on",
            "entity_id": entity_id, **extra}


def _led96(label, option):
    return {"label": "96x16\n" + label, "domain": "select", "service": "select_option",
            "entity_id": "select.ledhaneru_biao_shi_moto", "data": {"option": option}}


PAGE1 = [
    # 2026-11-08: 1ページ目だけ icon(MDI名)を持たせ、アイコン+1行ラベルで描く。
    # アイコンはHAのメインダッシュボードと同じもの(カード側で未指定のものは
    # HAの既定アイコン: light=mdi:lightbulb、fan=mdi:fan、lock=状態で切替)。
    # --- 1段目 ---
    {"label": "デスク", "icon": "mdi:desk", "domain": "switch", "service": "toggle",
     "entity_id": "switch.chuangmi_m3_28ac_switch"},
    {"label": "床 Stand", "icon": "mdi:lightbulb", "domain": "light", "service": "toggle",
     "entity_id": "light.floor_lamp_0a2a"},
    {"label": "Gateway", "icon": "mdi:lightbulb", "domain": "light", "service": "toggle",
     "entity_id": "light.lumi_gateway_v3_light"},

    # --- 2〜3段目: 電球 ---
    {"label": "トイレ", "icon": "mdi:lightbulb", "domain": "light", "service": "toggle",
     "entity_id": "light.toilet_bulb"},
    {"label": "洗面", "icon": "mdi:lightbulb", "domain": "light", "service": "toggle",
     "entity_id": "light.washroom_bulb"},
    {"label": "廊下", "icon": "mdi:lightbulb", "domain": "light", "service": "toggle",
     "entity_id": "light.smart_bulb_light"},

    {"label": "キッチン", "icon": "mdi:lightbulb", "domain": "light", "service": "toggle",
     "entity_id": "light.0xbc026efffeb1f0c5"},
    {"label": "Office", "icon": "mdi:lightbulb", "domain": "light", "service": "toggle",
     "entity_id": "light.philips_bulb_0888_light"},
    {"label": "Kindle ライト", "icon": "mdi:tablet-dashboard", "domain": "switch",
     "service": "toggle", "entity_id": "switch.kindle30light"},

    # --- 4〜5段目: シーリングファンライト(2ページ目にもある) ---
    _scene("洋ダーク", "scene.yo_light_dark", icon="mdi:brightness-6"),
    _scene("和ダーク", "scene.wa_light_dark", icon="mdi:brightness-6"),
    _scene("和トグル", "scene.wa_light_toggle", icon="mdi:ceiling-light-multiple-outline"),

    _scene("洋ファン", "scene.yo_fan", icon="mdi:ceiling-fan"),
    _scene("和ファン", "scene.wa_fan", icon="mdi:ceiling-fan"),
    # 植物棚に当てているサーキュレーター(fan.zhimi_fa1_f5db_fan)の電源。
    # 首振りボタンは3ページ目。
    {"label": "植物風", "icon": "mdi:fan", "domain": "fan", "service": "toggle",
     "entity_id": "fan.zhimi_fa1_f5db_fan"},

    # --- 6段目: 全消灯 / 鍵 / 次へ ---
    # 全照明 = script.all_toggle(全消灯⇔全点灯。~/HA/ALL_OFF.md)。2026-11-09 に全消灯から入れ替え。
    # 表示(塗りつぶし)は input_boolean.all_power(state_entity。panel.py が見る)。
    {"label": "全照明", "icon": "mdi:lightbulb-group", "domain": "script", "service": "turn_on",
     "entity_id": "script.all_toggle", "state_entity": "input_boolean.all_power"},
    # 鍵のアイコンは panel.py が状態で mdi:lock / mdi:lock-open-variant を切り替える
    {"label": "セサミ 鍵", "icon": "mdi:lock", "domain": "lock", "service": "toggle",
     "entity_id": "lock.sesami_5_pro"},
    {"label": "次へ", "icon": "mdi:arrow-right-bold", "nav": "next"},
]

PAGE2 = [
    # --- 1〜3段目: 和室シーリングファンライト ---
    # 風量シーンは「既に電源が入っている」前提のコマンドで、電源そのものは
    # 制御できない(2026-09-20実機検証)。電源は「和ファン電源」で別途トグルする。
    # fan_speed を持つボタンは touch_daemon.py で input_select.fan_scene_helper も
    # 更新する(表示上の記録用)。
    _scene("和ライト\nトグル", "scene.wa_light_toggle"),
    _scene("和ライト\n通常", "scene.wa_light_normal"),
    _scene("和ライト\nダーク", "scene.wa_light_dark"),

    _scene("和ファン\n電源", "scene.wa_fan"),
    _scene("和ファン\n弱", "scene.wa_fan_low", fan_speed="Weak"),
    _scene("和ファン\n中", "scene.wa_fan_mid", fan_speed="Medium"),

    _scene("和ファン\n強", "scene.wa_fan_high", fan_speed="Strong"),
    {"label": "温室\nHot", "domain": "switch", "service": "toggle",
     "entity_id": "switch.smart_plug_switch_1"},
    _scene("和\n全オフ", "scene.wa_all_off"),

    # --- 4〜5段目: 洋室シーリングファンライト ---
    _scene("洋ライト\n通常", "scene.yo_light_normal"),
    _scene("洋ライト\nダーク", "scene.yo_light_dark"),
    _scene("洋ライト\nオフ", "scene.yo_light_off"),

    _scene("洋\nファン", "scene.yo_fan"),
    {"label": "植物\nライト", "domain": "switch", "service": "toggle",
     "entity_id": "switch.tapo_plug1"},
    _scene("洋\n全オフ", "scene.yo_all_off"),

    # --- 6段目 ---
    {"label": "←\n戻る", "nav": "prev"},
    None,
    {"label": "→\n次へ", "nav": "next"},
]

PAGE3 = [
    # --- LEDパネル 96x16 (select.ledhaneru_biao_shi_moto) の表示切替 ---
    _led96("自動", "自動"),
    _led96("週間天気", "週間天気"),
    _led96("今日の天気", "今日の天気"),

    _led96("株価", "株価"),
    _led96("アプリ", "アプリ"),
    None,

    # 1ページ目に入らなかったもの
    {"label": "セサミ\nボット2", "domain": "light", "service": "toggle",
     "entity_id": "light.sesami_hotuto_2"},
    # サーキュレーター(1ページ目「植物風」)の首振り。
    # ON:上下+左右フル首振り / OFF:上向き80°で完全固定、のプリセット+トグル。
    # touch_daemon.py: call_circulator_vswing() 参照。
    {"label": "首振り\n⇔80°固定", "domain": "switch", "service": "toggle",
     "entity_id": "switch.zhimi_fa1_f5db_vertical_swing",
     "circulator_vswing": {
         "vertical_angle_entity": "number.zhimi_fa1_f5db_vertical_angle",
         "vertical_angle": 80,
         "horizontal_swing_entity": "switch.zhimi_fa1_f5db_horizontal_swing",
     }},
    {"label": "Bluetooth\nスピーカー", "domain": "switch", "service": "toggle",
     "entity_id": "switch.plug_lumi_158d000128a61d_ch0_lumi_158d000128a61d"},

    {"label": "3D\nプリンター", "domain": "switch", "service": "toggle",
     "entity_id": "switch.tapo_plug2"},
    None, None,

    # 2026-11-09 追加。左端の全照明は1ページ目の全消灯と入れ替えたので空欄。
    None,
    {"label": "Keybow", "domain": "input_boolean", "service": "toggle",
     "entity_id": "input_boolean.keybow_backlight"},
    {"label": "LED\nテープ", "domain": "switch", "service": "toggle",
     "entity_id": "switch.led_tape"},

    {"label": "←\n戻る", "nav": "prev"},
    None,
    None,
]
PAGES = [PAGE1, PAGE2, PAGE3]

# 状態表示用(ON/OFF の塗りつぶし判定)に state を取得する際、
# scene.* はステートレスなので常に「未選択(枠のみ)」として描画する。
STATEFUL_DOMAINS = {"light", "switch", "fan", "lock", "input_boolean"}
