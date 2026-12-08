#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Daemon that keeps reading the Kindle (Paperwhite 4) touchscreen (/dev/input/event2, goodix-ts),
calls the Home Assistant service for the tapped button,
and redraws the panel image.

Measured on the real device: touch coordinates match the panel image (WIDTH x HEIGHT) pixel
coordinates directly, with no rotation, flipping or scaling
(other models may differ: tap the four corners to check).

Meant to be started by systemd: kindle30-switch.service.
"""

import socket
import struct
import threading
import time
import requests
import paramiko

import config
import panel
from lang import M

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

# debounce for repeated taps / chatter on the same button (seconds)
DEBOUNCE_SEC = 0.8

# State changes from other sources (web app, physical remotes, etc.) don't show on the panel,
# so fetch HA states and redraw the panel at this interval.
PERIODIC_REFRESH_SEC = 300  # 5 minutes
TOUCH_IDLE_PROBE_SEC = 120  # check the Kindle is alive after this many seconds without touch input
PROBE_TIMEOUT_SEC = 20

# If a redraw right after a tap and the periodic refresh run at the same time, they may both write
# the same local image file, so always call panel.refresh() through this lock.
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
        print(M(f"[ERROR] HA call failed {entity_id}: {e}", f"[ERROR] HA呼び出し失敗 {entity_id}: {e}"))


def call_fan_speed(btn):
    """Ceiling fan speed button.

    The speed scenes (low/med/high) assume the fan is already powered on;
    they can't control the power itself (found on the real device, 2026-09-20).
    The power is controlled from other places too (an IR remote via the Pi), so the state changes easily,
    and clever local ON/OFF guessing caused misfires, so it was dropped.
    Now it simply runs the same sequence every time
    (input_select -> scene -> input_boolean).
    The power itself is toggled with the fan power button (scene.wa_fan).
    """
    call_ha_service(
        "input_select", "select_option", "input_select.fan_scene_helper",
        {"option": btn["fan_speed"]},
    )
    call_ha_service("scene", "turn_on", btn["entity_id"])
    call_ha_service("input_boolean", "turn_on", "input_boolean.fan_state_helper")


def call_circulator_vswing(btn):
    """Circulator oscillation <-> fixed toggle button.

    ON  (vertical oscillation currently OFF): turn both vertical and horizontal
                                     oscillation on (full oscillation).
    OFF (vertical oscillation currently ON) : turn only vertical oscillation off and set the
                                     vertical angle to a fixed value (80°), pointing up at 80°.
                                     Horizontal oscillation keeps running.
    ON/OFF is decided from the current state of entity_id (the vertical oscillation switch).
    """
    cfg = btn["circulator_vswing"]
    vswing_state = panel.fetch_state(btn["entity_id"])

    if vswing_state == "on":
        # full oscillation -> fix only vertical at 80° (horizontal keeps going)
        call_ha_service("switch", "turn_off", btn["entity_id"])
        call_ha_service(
            "number", "set_value", cfg["vertical_angle_entity"],
            {"value": cfg["vertical_angle"]},
        )
        call_ha_service("switch", "turn_on", cfg["horizontal_swing_entity"])
    else:
        # vertical fixed -> oscillate vertically again (horizontal was already running)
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

    # the lock domain has no generic toggle service (only lock/unlock/open),
    # so look at the current state and call lock or unlock
    if domain == "lock" and service == "toggle":
        state = panel.fetch_state(btn["entity_id"])
        service = "unlock" if state == "locked" else "lock"

    call_ha_service(domain, service, btn["entity_id"], btn.get("data"))


def fire_button_action(btn, tag):
    print(f"[TAP] {tag} label={btn['label']!r} -> {btn['entity_id']}")
    call_service(btn)
    time.sleep(0.5)  # wait for HA to update the state
    try:
        safe_refresh()
    except Exception as e:
        print(M(f"[ERROR] panel redraw failed: {e}", f"[ERROR] パネル再描画失敗: {e}"))


def handle_nav_button(index, btn):
    """Page button. Sends nothing to HA; just switches the page and redraws."""
    delta = 1 if btn["nav"] == "next" else -1
    print(f"[TAP] button={index} nav={btn['nav']!r} label={btn['label']!r}")
    panel.go_page(delta)
    try:
        safe_refresh()
    except Exception as e:
        print(M(f"[ERROR] panel redraw failed: {e}", f"[ERROR] パネル再描画失敗: {e}"))


def handle_tap(x, y, last_fire):
    index = panel.button_at(x, y)
    if index is None:
        print(M(f"[WARN] tap outside the buttons: ({x},{y})", f"[WARN] 範囲外のタップ: ({x},{y})"))
        return last_fire

    btn = panel.get_buttons()[index]

    if "nav" in btn:
        handle_nav_button(index, btn)
        return last_fire

    now = time.time()
    if now - last_fire.get(index, 0) < DEBOUNCE_SEC:
        print(M(f"[SKIP] debounce: button={index}", f"[SKIP] デバウンス: button={index}"))
        return last_fire
    last_fire[index] = now

    fire_button_action(btn, f"button={index}")
    return last_fire


def periodic_refresh_loop():
    while True:
        time.sleep(PERIODIC_REFRESH_SEC)
        try:
            print(M("[INFO] periodic refresh (picks up changes made elsewhere)", "[INFO] 定期リフレッシュ(他経路での状態変化を反映)"))
            safe_refresh()
        except Exception as e:
            print(M(f"[ERROR] periodic refresh failed: {e}", f"[ERROR] 定期リフレッシュ失敗: {e}"))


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
        # Touches can be minutes or hours apart, so a recv() timeout doesn't trigger a reconnect
        # (it used to reconnect after a 60 s timeout, wrongly reconnecting whenever it sat idle).
        # But with no timeout at all, when the Kindle froze or rebooted the TCP connection stayed
        # half-open, recv() never returned, and taps didn't work even after the Kindle came back
        # (2026-11-16). So after a period with no input, run `true` on another channel to
        # check it's alive; if there's no answer, raise -> main() reconnects.
        chan.settimeout(TOUCH_IDLE_PROBE_SEC)

        print(M(f"[INFO] watching touch input on {config.KINDLE_IP}", f"[INFO] {config.KINDLE_IP} のタッチ監視を開始しました。"))

        buf = b""
        cur = {}
        last_fire = {}

        while True:
            try:
                chunk = chan.recv(4096)
            except socket.timeout:
                # no answer -> exception (SSHException / socket.timeout) breaks out and reconnects
                probe = ssh.get_transport().open_session(timeout=PROBE_TIMEOUT_SEC)
                probe.settimeout(PROBE_TIMEOUT_SEC)
                probe.exec_command("true")
                while probe.recv(1024):
                    pass
                probe.close()
                continue
            if not chunk:
                raise ConnectionError(M("touch stream disconnected", "タッチストリームが切断されました"))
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
    # show the panel once at startup with the current states
    try:
        safe_refresh()
    except Exception as e:
        print(M(f"[ERROR] first panel draw failed: {e}", f"[ERROR] 初回パネル表示に失敗: {e}"))

    threading.Thread(target=periodic_refresh_loop, daemon=True).start()

    while True:
        try:
            run_once()
        except Exception as e:
            print(M(f"[WARN] connection lost, reconnecting in 5 s: {e}", f"[WARN] 接続が切れました。5秒後に再接続します: {e}"))
            time.sleep(5)


if __name__ == "__main__":
    main()
