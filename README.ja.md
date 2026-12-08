# Kindle HA Panel

[English](README.md) | **日本語**

脱獄した Kindle の e-ink 画面とタッチパネルを、Home Assistant のスイッチパネルにします。

- 3列×6段 = 18 ボタン × 複数ページ。タップで照明・家電・鍵を操作
- ON は黒地に白文字、OFF は白地に黒文字
- SF モニター風のデザイン（斜線ハッチ、+ 字のグリッド、鍵ボタンは警戒テープ）
- Kindle のフロントライトを HA のスイッチにする MQTT ブリッジ付き
- **Kindle 側には何もインストールしません。** 処理はすべて Raspberry Pi などのサーバー側の Python です

検証環境: Kindle Paperwhite 第10世代（PW4、1072x1448、タッチ goodix-ts）、Raspberry Pi 5、Home Assistant 2026.11

## 仕組み

```
[Kindle]  タッチ（/dev/input/event2）
   │  SSH で cat /dev/input/event2 を読み続ける
   ▼
[サーバー: touch_daemon.py]  タップ位置 → ボタン → HA の REST API でサービス呼び出し
   │
[panel.py]  HA から状態を取得 → パネル画像を作る → SFTP で送って eips で表示
   ▼
[Kindle の画面を書き換え]
```

## 必要なもの

- 脱獄済みで、SSH（USBNetLite など）で root ログインできる Kindle
  - 脱獄の手順は各ツールの配布元に従ってください。**ファームの自動更新で脱獄が外れることがある**ので、機内モードか更新停止をおすすめします。
- Python 3 が動くサーバー（Raspberry Pi など）
- `pip install -r requirements.txt`
- フォント: Noto Sans CJK JP Black（Raspberry Pi OS / Debian なら `sudo apt install fonts-noto-cjk-extra`）
- Home Assistant の長期アクセストークン

## セットアップ

1. `config.py.example` を `config.py` にコピーして、HA の URL・トークン、Kindle の IP・パスワードを書きます。
2. タッチデバイスを確認します: Kindle で `cat /proc/bus/input/devices`。PW4 は `/dev/input/event2`（goodix-ts）でした。
   機種が違う場合は、画面の四隅をタップして座標が画面のピクセルと一致するか確認してください（PW4 は補正不要でした）。
3. `entities.py` でボタンを設定します（下記）。同梱の `entities.py` は英語の例です。筆者の実際の設定（日本語ラベル）は `examples/entities_ja.py` にあるので、これを `entities.py` にコピーして書き換えると楽です。
4. 動作確認: `python3 touch_daemon.py`
5. 常駐させる: `systemd/kindle30-switch.service` のパスとユーザーを直して `/etc/systemd/system/` に置き、
   `sudo systemctl enable --now kindle30-switch`

## ボタンの設定（entities.py）

1 ページ = 18 個のリスト。左上から右へ、上から下へ並びます。空きマスは `None`。

```python
{"label": "洗面", "icon": "mdi:lightbulb", "domain": "light", "service": "toggle",
 "entity_id": "light.washroom"},
{"label": "全照明", "icon": "mdi:lightbulb-group", "domain": "script", "service": "turn_on",
 "entity_id": "script.all_toggle", "state_entity": "input_boolean.all_power"},
{"label": "次へ", "icon": "mdi:arrow-right-bold", "nav": "next"},
```

| キー | 意味 |
|---|---|
| `label` | 表示名（`\n` で 2 行） |
| `icon` | アイコン（`mdi:` 名）。書くとアイコン＋ラベル、書かないと文字だけ |
| `domain` / `service` / `entity_id` | 呼び出す HA のサービス |
| `data` | サービスに渡す追加データ（例 `select_option` の `{"option": "..."}`） |
| `state_entity` | ON/OFF の表示だけ別の entity を見る |
| `nav` | `"next"` / `"prev"` でページ送り |

アイコンを増やすときは `panel.py` の `MDI_CODEPOINTS` にコードポイントを追加します。
`lock` は状態を見て施錠/解錠を出し分けます（HA に lock.toggle が無いため）。

## 表示の言語

パネルに出る文字は `entities.py` の `label` そのままです（日本語でも英語でも OK。フォントの Noto Sans CJK JP は両方に対応）。
ターミナルやログのメッセージは、システムの言語設定が日本語（`LANG=ja_JP…`）なら日本語、それ以外は英語です。Raspberry Pi OS の初期設定（en_GB）では英語になるので、日本語にしたいときはコマンドの前に `LANG=ja_JP.UTF-8` を付けるか、systemd の service に `Environment="LANG=ja_JP.UTF-8"` を足します。

## フロントライト（任意）

`backlight_bridge.py` は MQTT の `kindle/backlight/set`（ON/OFF）を受けて Kindle のフロントライトを切り替え、
`kindle/backlight/state` に状態を返します。HA 側は MQTT スイッチとして登録します:

```yaml
mqtt:
  switch:
    - name: kindle30light
      command_topic: kindle/backlight/set
      state_topic: kindle/backlight/state
```

## ハマりどころ

- `initctl stop powerd` すると**タッチが効かなくなる**機種があります。スリープ防止は `lipc-set-prop -i com.lab126.powerd preventScreenSaver 1` を使っています。
- 純正 UI の時計やバッテリー表示が重なるので、表示のたびに `initctl stop statusbar` しています。
- e-ink なので、タップから表示が変わるまで数秒かかります。

## ライセンス

- このリポジトリのコード: MIT License（`LICENSE`）
- `fonts/materialdesignicons-webfont.ttf`（@mdi/font 7.4.47）: Pictogrammers（https://pictogrammers.com/docs/general/license/）
- 脱獄はメーカーの保証外です。自己責任でご利用ください。

紹介記事: https://bey.jp/
