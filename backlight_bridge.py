#!/usr/bin/env python3
"""Kindle30 バックライト MQTT ブリッジ

HA の MQTT スイッチ switch.kindle30light(configuration.yaml の unique_id: desk_backlight_kindle)
の実体。command_topic を購読して Kindle30 へ SSH で flIntensity を設定し、
結果を state_topic へ retain で書き戻す(HA 側は optimistic: false)。

2026-11-06: GameSir-T4L-Lite/bridge/bridge.py に同居していたものを分離。
旧実装は on_connect 内の SSH 例外で paho のネットワークスレッドが落ち、
以後スイッチが効かなくなっていたため、SSH 失敗はすべてログに出して握る。
"""
import logging
import time

import paho.mqtt.client as mqtt
import paramiko

import config

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("kindle30_backlight")
logging.getLogger("paramiko").setLevel(logging.WARNING)

SET_TOPIC = "kindle/backlight/set"
STATE_TOPIC = "kindle/backlight/state"
ON_VALUE = 12  # panel.py の点灯時の値と揃える(0-24)


def kindle_ssh(command):
    """Kindle30 でコマンドを実行して (stdout, stderr) を返す。接続失敗時は None。"""
    ssh = paramiko.SSHClient()
    ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        ssh.connect(
            config.KINDLE_IP,
            username=config.KINDLE_USER,
            password=config.KINDLE_PASSWORD,
            timeout=10,
        )
        _, stdout, stderr = ssh.exec_command(command, timeout=15)
        return (
            stdout.read().decode(errors="replace").strip(),
            stderr.read().decode(errors="replace").strip(),
        )
    except Exception as e:
        log.error("Kindle30(%s) へのSSH失敗: %s", config.KINDLE_IP, e)
        return None
    finally:
        ssh.close()


def get_backlight():
    res = kindle_ssh("lipc-get-prop -i com.lab126.powerd flIntensity")
    if res is None:
        return None
    out, err = res
    try:
        return int(out)
    except ValueError:
        log.error("flIntensity の取得に失敗: out=%r err=%r", out, err)
        return None


def set_backlight(on):
    value = ON_VALUE if on else 0
    res = kindle_ssh(f"lipc-set-prop -i com.lab126.powerd flIntensity {value}")
    if res is None:
        return False
    _, err = res
    if err:
        log.error("flIntensity の設定に失敗: %s", err)
        return False
    log.info("バックライトを %s に設定 (flIntensity=%d)", "ON" if on else "OFF", value)
    return True


def on_connect(client, userdata, flags, rc):
    try:
        if rc != 0:
            log.error("MQTT接続失敗 rc=%s", rc)
            return
        log.info("MQTT接続成功")
        client.subscribe(SET_TOPIC)
        current = get_backlight()
        if current is not None:
            payload = "ON" if current > 0 else "OFF"
            client.publish(STATE_TOPIC, payload, retain=True)
            log.info("起動時のバックライト状態を反映: %s (flIntensity=%d)", payload, current)
    except Exception:
        log.exception("on_connect で例外")


def on_message(client, userdata, msg):
    try:
        payload = msg.payload.decode(errors="replace").strip().upper()
        if payload not in ("ON", "OFF"):
            log.warning("不明なペイロード: %r", payload)
            return
        if set_backlight(payload == "ON"):
            client.publish(STATE_TOPIC, payload, retain=True)
    except Exception:
        log.exception("on_message で例外")


def main():
    client = mqtt.Client(client_id="kindle30-backlight")
    client.username_pw_set(config.MQTT_USERNAME, config.MQTT_PASSWORD)
    client.on_connect = on_connect
    client.on_message = on_message
    client.reconnect_delay_set(min_delay=5, max_delay=60)
    while True:
        try:
            client.connect(config.MQTT_HOST, config.MQTT_PORT, keepalive=60)
            break
        except Exception as e:
            log.error("MQTTブローカーに接続できません: %s。10秒後に再試行します", e)
            time.sleep(10)
    client.loop_forever(retry_first_connection=True)


if __name__ == "__main__":
    main()
