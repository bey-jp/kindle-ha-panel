#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Kindle30(WP4)のタッチスクリーン(/dev/input/event2, goodix-ts)を常時読み取り、
タップされたボタンに対応する Home Assistant のサービスを呼び出して、
パネル画像を再描画する常駐デーモン。

タッチ座標は実機での実測により、回転・反転・スケーリングなしで
そのままパネル画像(WIDTH x HEIGHT)のピクセル座標と一致することを確認済み
(project/kindle/SPEC.md の「タッチ座標キャリブレーション」参照)。

systemd: kindle30-switch.service から起動する想定。
"""

import socket
import struct
import threading
import time
import requests
import paramiko

import config
import panel

EV_SYN = 0
EV_ABS = 3
ABS_MT_POSITION_X = 0x35
ABS_MT_POSITION_Y = 0x36
ABS_MT_TRACKING_ID = 0x39

EVENT_SIZE = 16  # struct input_event on armv7l 32bit: (sec,usec: 4+4) + type,code(2+2) + value(4)

HEADERS = {
    "Authorization": f"Bearer {config.HA_TOKEN}",
    "Content-Type": "application/json",
}

# 同じボタンの連打・チャタリング防止(秒)
DEBOUNCE_SEC = 0.8

# Kindle以外の経路(Webアプリ・物理リモコン等)で状態が変わってもパネル表示には
# 反映されないため、この間隔で定期的にHAの状態を取得してパネルを再描画する。
PERIODIC_REFRESH_SEC = 300  # 5分
TOUCH_IDLE_PROBE_SEC = 120  # タッチ無入力がこの秒数続いたらKindleの生存確認
PROBE_TIMEOUT_SEC = 20

# タップ直後の再描画と定期リフレッシュが同時に走ると、同じローカル画像ファイルへの
# 書き込みが競合する恐れがあるため、panel.refresh()の呼び出しは必ずこのロック経由にする。
refresh_lock = threading.Lock()


def safe_refresh():
    with refresh_lock:
        panel.refresh()


def call_ha_service(domain, service, entity_id, extra_data=None):
    url = f"{config.HA_URL}/api/services/{domain}/{service}"
    payload = {"entity_id": entity_id}
    if extra_data:
        payload.update(extra_data)
    try:
        r = requests.post(url, headers=HEADERS, json=payload, timeout=5)
        print(f"[HA] {entity_id} {domain}.{service} -> {r.status_code}")
    except Exception as e:
        print(f"[ERROR] HA呼び出し失敗 {entity_id}: {e}")


def call_fan_speed(btn):
    """シーリングファンの風量ボタン。

    風量シーン(弱/中/強)は「既に電源が入っている」前提のコマンドで、
    電源そのものは制御できないことが実機検証で分かった(2026-09-20)。
    電源はRaspi5からTuyaリモコンで操作しているため他経路でも状態が変わりやすく、
    ローカルでの賢いON/OFF自動判定はかえって誤動作を招くとして廃止し、
    automations.yaml の smc_pad_pad13/14/15 と同じ単純な操作列
    (input_select→scene→input_boolean)を毎回そのまま実行するだけにした。
    電源そのもののON/OFFは「天井ファン電源」ボタン(scene.wa_fan)で行う。
    """
    call_ha_service(
        "input_select", "select_option", "input_select.fan_scene_helper",
        {"option": btn["fan_speed"]},
    )
    call_ha_service("scene", "turn_on", btn["entity_id"])
    call_ha_service("input_boolean", "turn_on", "input_boolean.fan_state_helper")


def call_circulator_vswing(btn):
    """サーキュレーターの首振り⇔固定切り替えボタン。

    ON (現在の状態が上下首振りOFF): 上下・左右の首振りを両方ONにして
                                     フル首振りにする。
    OFF(現在の状態が上下首振りON) : 上下首振りだけOFFにし、上下角度を
                                     固定値(80°)にして上向き80°で固定。
                                     左右の首振りは止めずに回し続ける。
    ON/OFFの判定は entity_id(上下首振りswitch)の現在状態を見る。
    """
    cfg = btn["circulator_vswing"]
    vswing_state = panel.fetch_state(btn["entity_id"])

    if vswing_state == "on":
        # フル首振り中 → 上下だけ80°で固定する(左右は回したまま)
        call_ha_service("switch", "turn_off", btn["entity_id"])
        call_ha_service(
            "number", "set_value", cfg["vertical_angle_entity"],
            {"value": cfg["vertical_angle"]},
        )
        call_ha_service("switch", "turn_on", cfg["horizontal_swing_entity"])
    else:
        # 上下固定中 → 上下も首振りに戻す(左右は元々回っている)
        call_ha_service("switch", "turn_on", btn["entity_id"])
        call_ha_service("switch", "turn_on", cfg["horizontal_swing_entity"])


def call_service(btn):
    if "fan_speed" in btn:
        call_fan_speed(btn)
        return

    if "circulator_vswing" in btn:
        call_circulator_vswing(btn)
        return

    domain, service = btn["domain"], btn["service"]

    # lockドメインには汎用のtoggleサービスが存在しない(lock/unlock/openのみ)ため、
    # 現在の状態を見てlock/unlockのどちらを呼ぶか決める
    if domain == "lock" and service == "toggle":
        state = panel.fetch_state(btn["entity_id"])
        service = "unlock" if state == "locked" else "lock"

    call_ha_service(domain, service, btn["entity_id"], btn.get("data"))


def fire_button_action(btn, tag):
    print(f"[TAP] {tag} label={btn['label']!r} -> {btn['entity_id']}")
    call_service(btn)
    time.sleep(0.5)  # HA側の状態反映待ち
    try:
        safe_refresh()
    except Exception as e:
        print(f"[ERROR] パネル再描画失敗: {e}")


def handle_nav_button(index, btn):
    """ページ送りボタン。HAには何も送らず、ページを切り替えて再描画するだけ。"""
    delta = 1 if btn["nav"] == "next" else -1
    print(f"[TAP] button={index} nav={btn['nav']!r} label={btn['label']!r}")
    panel.go_page(delta)
    try:
        safe_refresh()
    except Exception as e:
        print(f"[ERROR] パネル再描画失敗: {e}")


def handle_tap(x, y, last_fire):
    index = panel.button_at(x, y)
    if index is None:
        print(f"[WARN] 範囲外のタップ: ({x},{y})")
        return last_fire

    btn = panel.get_buttons()[index]

    if "nav" in btn:
        handle_nav_button(index, btn)
        return last_fire

    now = time.time()
    if now - last_fire.get(index, 0) < DEBOUNCE_SEC:
        print(f"[SKIP] デバウンス: button={index}")
        return last_fire
    last_fire[index] = now

    fire_button_action(btn, f"button={index}")
    return last_fire


def periodic_refresh_loop():
    while True:
        time.sleep(PERIODIC_REFRESH_SEC)
        try:
            print("[INFO] 定期リフレッシュ(他経路での状態変化を反映)")
            safe_refresh()
        except Exception as e:
            print(f"[ERROR] 定期リフレッシュ失敗: {e}")


def run_once():
    ssh = paramiko.SSHClient()
    ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    ssh.connect(
        config.KINDLE_IP,
        username=config.KINDLE_USER,
        password=config.KINDLE_PASSWORD,
        timeout=15,
    )
    try:
        _, stdout, _ = ssh.exec_command(
            "lipc-set-prop -i com.lab126.powerd preventScreenSaver 1"
        )
        stdout.read()

        chan = ssh.get_transport().open_session()
        chan.exec_command(f"cat {config.TOUCH_DEVICE}")
        # タッチは数分〜数時間来ないこともあるため、recv()のタイムアウトで即再接続はしない
        # (以前60秒timeoutで再接続していたところ、無操作が続くたびに誤って再接続していた)。
        # ただしタイムアウト無しだと、Kindleがフリーズ・再起動したときにTCPが
        # 半開きのままrecv()が永久に戻らず、Kindle復帰後もタップが効かなかった
        # (2026-11-16)。そこで一定時間無入力なら別チャネルで `true` を実行して
        # 生存確認し、応答が無ければ例外→main()で再接続する。
        chan.settimeout(TOUCH_IDLE_PROBE_SEC)

        print(f"[INFO] {config.KINDLE_IP} のタッチ監視を開始しました。")

        buf = b""
        cur = {}
        last_fire = {}

        while True:
            try:
                chunk = chan.recv(4096)
            except socket.timeout:
                # 応答が無ければ例外(SSHException / socket.timeout)で抜けて再接続
                probe = ssh.get_transport().open_session(timeout=PROBE_TIMEOUT_SEC)
                probe.settimeout(PROBE_TIMEOUT_SEC)
                probe.exec_command("true")
                while probe.recv(1024):
                    pass
                probe.close()
                continue
            if not chunk:
                raise ConnectionError("タッチストリームが切断されました")
            buf += chunk

            while len(buf) >= EVENT_SIZE:
                raw, buf = buf[:EVENT_SIZE], buf[EVENT_SIZE:]
                sec, usec, etype, code, value = struct.unpack("<IIHHi", raw)

                if etype == EV_ABS and code == ABS_MT_TRACKING_ID:
                    if value == -1:
                        if "x" in cur and "y" in cur:
                            last_fire = handle_tap(cur["x"], cur["y"], last_fire)
                        cur = {}
                    else:
                        cur = {}
                elif etype == EV_ABS and code == ABS_MT_POSITION_X:
                    cur["x"] = value
                elif etype == EV_ABS and code == ABS_MT_POSITION_Y:
                    cur["y"] = value
    finally:
        ssh.close()


def main():
    # 起動時に一度、現在の状態でパネルを表示しておく
    try:
        safe_refresh()
    except Exception as e:
        print(f"[ERROR] 初回パネル表示に失敗: {e}")

    threading.Thread(target=periodic_refresh_loop, daemon=True).start()

    while True:
        try:
            run_once()
        except Exception as e:
            print(f"[WARN] 接続が切れました。5秒後に再接続します: {e}")
            time.sleep(5)


if __name__ == "__main__":
    main()
