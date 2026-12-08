#!/usr/bin/env python3
"""Kindle front light MQTT bridge

The backend of the HA MQTT switch (e.g. switch.kindle30light). Subscribes to command_topic,
sets flIntensity on the Kindle over SSH, and writes the result back to state_topic with retain
(optimistic: false on the HA side).

An earlier version let an SSH exception in on_connect kill paho's network thread,
after which the switch stopped working, so every SSH failure is now logged and swallowed.
"""
import logging
import time

import paho.mqtt.client as mqtt
import paramiko

import config
from lang import M

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("kindle30_backlight")
logging.getLogger("paramiko").setLevel(logging.WARNING)

SET_TOPIC = "kindle/backlight/set"
STATE_TOPIC = "kindle/backlight/state"
ON_VALUE = 12  # match the "on" value in panel.py (0-24)


def kindle_ssh(command):
    """Run a command on the Kindle and return (stdout, stderr). None if the connection fails."""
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
        log.error(M("SSH to the Kindle (%s) failed: %s", "Kindle30(%s) へのSSH失敗: %s"), config.KINDLE_IP, e)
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
        log.error(M("failed to read flIntensity: out=%r err=%r", "flIntensity の取得に失敗: out=%r err=%r"), out, err)
        return None


def set_backlight(on):
    value = ON_VALUE if on else 0
    res = kindle_ssh(f"lipc-set-prop -i com.lab126.powerd flIntensity {value}")
    if res is None:
        return False
    _, err = res
    if err:
        log.error(M("failed to set flIntensity: %s", "flIntensity の設定に失敗: %s"), err)
        return False
    log.info(M("front light set to %s (flIntensity=%d)", "バックライトを %s に設定 (flIntensity=%d)"), "ON" if on else "OFF", value)
    return True


def on_connect(client, userdata, flags, rc):
    try:
        if rc != 0:
            log.error(M("MQTT connection failed rc=%s", "MQTT接続失敗 rc=%s"), rc)
            return
        log.info(M("MQTT connected", "MQTT接続成功"))
        client.subscribe(SET_TOPIC)
        current = get_backlight()
        if current is not None:
            payload = "ON" if current > 0 else "OFF"
            client.publish(STATE_TOPIC, payload, retain=True)
            log.info(M("published the front light state at startup: %s (flIntensity=%d)", "起動時のバックライト状態を反映: %s (flIntensity=%d)"), payload, current)
    except Exception:
        log.exception(M("exception in on_connect", "on_connect で例外"))


def on_message(client, userdata, msg):
    try:
        payload = msg.payload.decode(errors="replace").strip().upper()
        if payload not in ("ON", "OFF"):
            log.warning(M("unknown payload: %r", "不明なペイロード: %r"), payload)
            return
        if set_backlight(payload == "ON"):
            client.publish(STATE_TOPIC, payload, retain=True)
    except Exception:
        log.exception(M("exception in on_message", "on_message で例外"))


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
            log.error(M("can't connect to the MQTT broker: %s. Retrying in 10 s", "MQTTブローカーに接続できません: %s。10秒後に再試行します"), e)
            time.sleep(10)
    client.loop_forever(retry_first_connection=True)


if __name__ == "__main__":
    main()
