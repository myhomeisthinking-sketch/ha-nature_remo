# Nature Remo for Home Assistant

[日本語](#日本語) | [English](#english)

---

# 日本語

Nature Remo(エアコン、本体センサー、スマートメーター)を Home Assistant から使うためのカスタムインテグレーションです。**Nature Remo Cloud API の呼び出し回数を減らすこと**を主眼に作られています。

## 由来

このプロジェクトは [hannoeru/hass-nature-remo](https://github.com/hannoeru/hass-nature-remo) から派生したものです。hannoeru/hass-nature-remo は、[yutoyazaki/hass-nature-remo](https://github.com/yutoyazaki/hass-nature-remo) を現在の Home Assistant に合わせて作り直したものです。

```
yutoyazaki/hass-nature-remo
  └─ hannoeru/hass-nature-remo   (モダナイズ版)
       └─ このリポジトリ          (Cloud API 呼び出し削減に特化した派生版)
```

ライセンスは MIT です。上記の作者の著作権表示は [LICENSE](LICENSE) に残しています。

## 目的

Nature Remo Cloud API には、**5 分あたり 30 回**という呼び出し制限があります。このインテグレーションは、その制限の中で安定して動かすために、API の呼び出しを減らし、利用者が制御できるようにしています。

- 取得する対象ごとに、取得間隔を別々に設定できます。
- 使わない機能は無効にして、その API を呼ばないようにできます。

## 元のバージョンとの互換性はありません

次の機能は、意図的に削除しました。元の `hass-nature-remo` からの置き換えとして、そのまま使えるわけではありません。

| 削除したもの | 理由 |
|---|---|
| `light`(照明) | 稼働確認が取れていないため |
| `media_player`(テレビ) | 稼働確認が取れていないため |
| `switch`(汎用の赤外線スイッチ) | 赤外線は各自で定義すると想定されるため |

- 削除した機能のエンティティは、起動時に Home Assistant のエンティティ登録から削除されます。それらを使っているオートメーションやダッシュボードは動かなくなります。
- 赤外線機器(照明、テレビなど)を Home Assistant から操作したい場合は、別の方法を使ってください。

## 元となったコードとの違い

元となったコード(このリポジトリの元にした時点のもの)との違いと、その理由です。

| 項目 | 元となったコード | このリポジトリ | 理由 |
|---|---|---|---|
| 取得間隔 | `/1/appliances` と `/1/devices` を、固定の 60 秒ごとに両方取得(5 分あたり約 10 回) | 取得の系統ごとに間隔を設定できる(初期値は家電情報 600 秒、本体センサー 60 秒。5 分あたり約 5.5 回) | Cloud API の呼び出し制限(5 分あたり 30 回)の中に収めるため |
| 本体センサー | 常に取得 | 使うかどうかを選べる。使わなければ `/1/devices` を呼ばない | 温度・湿度・照度を使わない人の呼び出しをなくすため |
| ECHONET Lite | 常に取得 | 使うかどうかを選べる。使う場合は家電情報の取得に相乗りする | 同じ `/1/appliances` に含まれる値なので、専用の取得は不要。呼び出しを増やさないため |
| `light` / `media_player` | あり | 削除 | 稼働確認が取れていないため |
| `switch` | あり | 削除 | 赤外線は各自で定義すると想定されるため |
| オプション画面 | なし(取得間隔は固定) | 更新間隔と、本体センサー・ECHONET Lite の利用を画面から設定できる。再読み込みなしで反映し、変更していない取得先は呼ばない | 呼び出しを利用者が制御できるようにするため。設定を変えるたびに API を呼ばないため |
| エアコンの温度の定義 | `temperature_unit` / `current_temperature` / `target_temperature` | `native_temperature_unit` / `native_current_temperature` / `native_target_temperature` | 旧名は Home Assistant 2027.11 で使えなくなる(警告が出る)ため |
| トークンの入力 | 通常の入力欄 | 伏せ字の入力欄。前後の空白・改行を取り除く | 画面からの盗み見と、貼り付け時の混入による認証エラーを防ぐため |
| API の想定外の応答 | そのまま処理 | 取得失敗として扱う。ECHONET Lite の不正な値は読み飛ばす | 1 つの不正な値で、センサー全体が登録できなくなるのを防ぐため |
| ソースの構成 | `__init__.py` に集約 | `api` / `const` / `coordinator` / `entity` / `options` に分割 | 保守しやすくするため |
| 対応する Home Assistant | 2026.10.4 以降 | 2026.12.1 以降 | 最新の仕様に合わせるため |

## 機能

### エアコン(`climate`)

- 運転モード: 自動、冷房、除湿、暖房、送風、オフ
- 設定温度、風量、風向の変更
- アイコンは運転モードに連動します(冷房は雪の結晶、暖房は炎、除湿、送風、自動、オフなど)
- モードごとに、前回の設定温度を記憶します
- 初期の設定温度(冷房・暖房)は、導入時に指定できます(初期値は冷房 28 ℃、暖房 20 ℃)
- 現在の室温は、本体センサー(`/1/devices`)を有効にしているときに表示します

### センサー(`sensor`)

| センサー | 内容 | 取得元 |
|---|---|---|
| 温度、湿度、照度 | Nature Remo 本体のセンサー | 本体センサー(`/1/devices`) |
| 瞬時電力、積算電力量(買電・売電) | Nature Remo E / E lite の ECHONET Lite スマートメーター | 家電情報(`/1/appliances`) |

## Cloud API の呼び出しを制御する仕組み

取得は、次の 2 系統に分かれています。

| 取得 | 対象 | API | 更新間隔(初期値) | 範囲 | 無効化 |
|---|---|---|---|---|---|
| 家電情報 | エアコン、ECHONET Lite | `/1/appliances` | 600 秒 | 60〜3600 秒 | できない |
| 本体センサー | 温度・湿度・照度、エアコンの現在温度 | `/1/devices` | 60 秒 | 60〜3600 秒 | できる |

- **家電情報(エアコン、ECHONET Lite)の更新間隔を設定できます。**
- **本体センサーを使うかどうかを選べます。** 使う場合は、更新間隔を設定できます。
- **ECHONET Lite を使うかどうかを選べます。** 使う場合は、家電情報の更新間隔に相乗りします。専用の更新間隔はなく、エアコンと同じ 1 回の取得で更新されるため、API の呼び出しは増えません。電力を細かく見たいときは、家電情報の更新間隔を短くします。

### 呼び出し回数の目安

初期値のまま使うと、定期的な取得は 5 分あたり次の回数です。

| 取得 | 5 分あたりの回数 |
|---|---|
| 家電情報(600 秒ごと) | 0.5 回 |
| 本体センサー(60 秒ごと) | 5 回 |
| 合計 | 約 5.5 回 |

最短の 60 秒に設定すると、1 系統あたり 5 分に 5 回です。2 系統とも最短でも合計 10 回で、エアコン操作の分を含めても、制限の 30 回には余裕があります。この制限は Nature アカウント(メールアドレス)ごとに数えられます。複数の Nature Remo を持っている場合や、同じアカウントの他のアプリ・連携(別のトークンを含む)がある場合は、それらの分も合わせて 30 回に収まるように調整してください。

### 動作のルール

- **エアコンを操作したとき**: 操作の結果として返ってきた設定値で状態を更新します。
- **Home Assistant の外で行った操作**: Nature Remo アプリや音声アシスタントなど、クラウドの状態が変わる操作は、次の定期取得で反映されます。エアコン本体付属のリモコンの操作は、Nature Remo が検知できないため、どの方法でも反映されません。
- **本体センサーを無効にしたとき**: `/1/devices` へは一切アクセスしません。温度・湿度・照度のセンサーを削除し、エアコンの現在温度も更新しません。目標温度、運転モードなど、`/1/appliances` から取れる情報は引き続き使えます。
- **ECHONET Lite を無効にしたとき**: スマートメーターのセンサーを削除します。
- **API の呼び出し制限(HTTP 429)に達したとき**: 再試行せず、API が返す再開時刻(`X-Rate-Limit-Reset`)まで、すべてのリクエスト(取得もエアコンの操作も)を止めます。このヘッダーが無い、または使えない値のときは 5 分間止めます(最長 1 時間)。止めている間は、取得と操作が失敗し、エンティティは「利用不可」になることがあります。再開時刻を過ぎると自動で再開します。この停止状態は、起動時の再試行や再読み込みをまたいで保持されます。429 以外では、取得(GET)だけを、接続断・タイムアウト(1 回 30 秒)・5xx のとき、最初の 1 回を含めて最大 3 回まで試行します。操作(POST)は再試行しません。
- **設定を変更したとき**: 再読み込みは不要で、すぐ反映されます。変更していない取得先には、API を呼びません。

## 必要なもの

- Home Assistant 2026.12.1 以降
- Nature Remo のアクセストークン([https://home.nature.global](https://home.nature.global) で発行できます)

## インストール

### Marketplace(カスタムリポジトリ)

1. Marketplace を開き、右上のメニューから「カスタムリポジトリ」を選びます。
2. リポジトリに `https://github.com/myhomeisthinking-sketch/ha-nature_remo` を、種類に「Integration」を指定して追加します。
3. 「Nature Remo」をダウンロードして、Home Assistant を再起動します。

### 手動

1. [Releases](https://github.com/myhomeisthinking-sketch/ha-nature_remo/releases) から `ha-nature_remo.zip` をダウンロードします。
2. 中身を、Home Assistant の `config/custom_components/nature_remo/` に展開します。
3. Home Assistant を再起動します。

## 設定

### 画面から

1. 「設定」>「デバイスとサービス」>「インテグレーションを追加」から「Nature Remo」を選びます。
2. アクセストークン(入力は伏せ字で表示されます)と、冷房・暖房の初期の設定温度を入力します。

トークンが無効になったときは、再認証の画面が表示されます。

### YAML から取り込む

`configuration.yaml` に書くと、初回だけ画面での設定に取り込まれます。取り込んだあとの設定変更は、画面で行います。

```yaml
nature_remo:
  access_token: !secret nature_remo_access_token
  cool_temperature: 28   # 省略可(初期値 28)
  heat_temperature: 20   # 省略可(初期値 20)
```

### 更新間隔などの設定(オプション)

「設定」>「デバイスとサービス」>「Nature Remo」>「設定」から変更します。

| 項目 | 初期値 | 範囲 |
|---|---|---|
| 家電情報の更新間隔(エアコン、ECHONET Lite) | 600 秒 | 60〜3600 秒 |
| ECHONET Lite を利用する | 有効 | |
| 本体センサーを利用する | 有効 | |
| 本体センサーの更新間隔 | 60 秒 | 60〜3600 秒(オプション画面の1画面目で設定。本体センサーを利用しないときは使われません) |

本体センサーを無効にしている間も、保存済みの更新間隔は保持されます。

## その他

配布にあたり、`brand/icon.png` は、権利上の懸念があるため、独自のものに差し替えています。
以前のアイコンがよい方は、導入後に上書きすれば、従来の表示に戻ります。

## トラブルシューティング

- **エンティティが「利用不可」になる / 接続できない**: アクセストークンが有効か確認してください。Cloud API の呼び出し制限に達している可能性もあるので、更新間隔を長くするか、使わない機能(本体センサーなど)を無効にしてください。
- **エアコン本体のリモコンで操作した内容が反映されない**: Nature Remo が検知できないため、仕様です。
- **室温が表示されない**: 本体センサーが無効になっています。オプションで有効にしてください。
- **電力の更新が遅い**: ECHONET Lite は家電情報の更新間隔で更新されます。その間隔を短くしてください。

## セキュリティ

脆弱性の報告方法は [SECURITY.md](SECURITY.md) を参照してください。

## ライセンス

[MIT License](LICENSE)

---

# English

A custom Home Assistant integration for Nature Remo (air conditioners, built-in sensors and smart meters). Its main goal is to **reduce calls to the Nature Remo Cloud API**.

## Origin

This project is derived from [hannoeru/hass-nature-remo](https://github.com/hannoeru/hass-nature-remo), which is itself a modernized version of [yutoyazaki/hass-nature-remo](https://github.com/yutoyazaki/hass-nature-remo).

```
yutoyazaki/hass-nature-remo
  └─ hannoeru/hass-nature-remo   (modernized version)
       └─ this repository         (fork focused on reducing Cloud API calls)
```

It is released under the MIT license. The copyright notices of the original authors are kept in [LICENSE](LICENSE).

## Purpose

The Nature Remo Cloud API has a rate limit of **30 calls per 5 minutes**. This integration reduces API calls and lets you control them, so it stays reliable within that limit.

- The polling interval can be set separately for each kind of data.
- Features you do not use can be turned off so that their API is never called.

## Not compatible with the original

The following were removed on purpose. This is not a drop-in replacement for the original `hass-nature-remo`.

| Removed | Reason |
|---|---|
| `light` | Not verified to work on real devices |
| `media_player` (TV) | Not verified to work on real devices |
| `switch` (generic IR switch) | IR is expected to be defined by each user |

- Entities of the removed platforms are deleted from the entity registry at startup. Automations and dashboards that use them will stop working.
- To control IR appliances such as lights and TVs from Home Assistant, use another method.

## Differences from the original code

How this repository differs from the original code (as it was when this fork was made), and why.

| Item | Original code | This repository | Reason |
|---|---|---|---|
| Polling | Fetches both `/1/appliances` and `/1/devices` every fixed 60 s (about 10 calls per 5 minutes) | Interval is configurable per poll (defaults: appliances 600 s, built-in sensors 60 s; about 5.5 calls per 5 minutes) | To stay within the Cloud API limit (30 calls per 5 minutes) |
| Built-in sensors | Always fetched | Optional. When off, `/1/devices` is never called | Removes the calls for people who do not use temperature, humidity or illuminance |
| ECHONET Lite | Always fetched | Optional. When on, it rides on the appliance fetch | The values are in the same `/1/appliances` payload, so no separate fetch is needed and no calls are added |
| `light` / `media_player` | Present | Removed | Not verified to work on real devices |
| `switch` | Present | Removed | IR is expected to be defined by each user |
| Options screen | None (fixed polling) | Intervals and the use of built-in sensors / ECHONET Lite can be set in the UI. Applied without a reload; unchanged polls are not called | Lets users control the calls, and avoids API calls every time an option changes |
| Air conditioner temperature definitions | `temperature_unit` / `current_temperature` / `target_temperature` | `native_temperature_unit` / `native_current_temperature` / `native_target_temperature` | The old names stop working in Home Assistant 2027.11 (a warning is logged) |
| Token input | Plain text field | Masked field; surrounding whitespace and newlines are removed | Prevents shoulder surfing and authentication errors caused by pasted whitespace |
| Unexpected API responses | Processed as is | Treated as a failed poll; invalid ECHONET Lite values are skipped | One bad value must not stop all sensors from being set up |
| Source layout | Everything in `__init__.py` | Split into `api` / `const` / `coordinator` / `entity` / `options` | Easier to maintain |
| Supported Home Assistant | 2026.10.4 or later | 2026.12.1 or later | Follows the latest platform |

## Features

### Air conditioner (`climate`)

- HVAC modes: auto, cool, dry, heat, fan only, off
- Target temperature, fan mode and swing mode
- The icon follows the HVAC mode (snowflake for cool, flame for heat, and so on)
- Remembers the previous target temperature for each mode
- Default target temperatures (cooling / heating) can be set at setup (defaults: 28 °C / 20 °C)
- The current room temperature is shown while the built-in sensors (`/1/devices`) are enabled

### Sensors (`sensor`)

| Sensor | Content | Source |
|---|---|---|
| Temperature, humidity, illuminance | Nature Remo built-in sensors | Built-in sensors (`/1/devices`) |
| Instantaneous power, cumulative energy (consumed / returned) | ECHONET Lite smart meter of Nature Remo E / E lite | Appliances (`/1/appliances`) |

## How Cloud API calls are controlled

Fetching is split into two independent polls.

| Poll | Covers | API | Interval (default) | Range | Can be disabled |
|---|---|---|---|---|---|
| Appliances | Air conditioners, ECHONET Lite | `/1/appliances` | 600 s | 60–3600 s | No |
| Built-in sensors | Temperature, humidity, illuminance, the air conditioner's current temperature | `/1/devices` | 60 s | 60–3600 s | Yes |

- **The appliance update interval (air conditioners, ECHONET Lite) is configurable.**
- **Using the built-in sensors is optional**, and their update interval is configurable when they are used.
- **Using ECHONET Lite is optional**, and when used it rides on the appliance update interval. It has no interval of its own: one fetch updates both, so it adds no API calls. To read power more often, shorten the appliance interval.

### Estimated call volume

With the defaults, regular polling makes the following number of calls per 5 minutes.

| Poll | Calls per 5 minutes |
|---|---|
| Appliances (every 600 s) | 0.5 |
| Built-in sensors (every 60 s) | 5 |
| Total | about 5.5 |

At the shortest interval (60 s) each poll makes 5 calls per 5 minutes, so 10 in total with both at the minimum. That leaves room under the limit of 30, even with air-conditioner commands. The limit is counted per Nature account (email address). If you own several Nature Remo devices, or other apps and integrations use the same account (even with different tokens), adjust the intervals so that everything together stays within 30.

### Behavior

- **When you operate the air conditioner**: the state is updated from the settings returned by the command itself.
- **Changes made outside Home Assistant**: operations that change the cloud state (the Nature Remo app, voice assistants, schedules) appear at the next poll. Operations with the air conditioner's own remote cannot be detected by Nature Remo and are never reflected.
- **When the built-in sensors are disabled**: `/1/devices` is never requested. The temperature, humidity and illuminance sensors are removed, and the air conditioner's current temperature is not updated. Information from `/1/appliances` (target temperature, mode and so on) keeps working.
- **When ECHONET Lite is disabled**: the smart meter sensors are removed.
- **When the API rate limit (HTTP 429) is reached**: nothing is retried, and all requests (fetches and air-conditioner commands alike) are paused until the reset time the API reports (`X-Rate-Limit-Reset`). If that header is missing or unusable, the pause is 5 minutes (at most 1 hour). During the pause fetches and commands fail and entities may become unavailable. Requests resume automatically after the reset time. The pause is kept across setup retries and reloads. For other failures, only fetches (GET) are retried, on a dropped connection, a timeout (30 s each) or 5xx, up to 3 attempts including the first. Commands (POST) are never retried.
- **When you change options**: they apply immediately without a reload. APIs of unchanged items are not called.

## Requirements

- Home Assistant 2026.12.1 or later
- A Nature Remo access token (create one at [https://home.nature.global](https://home.nature.global))

## Installation

### Marketplace (custom repository)

1. Open Marketplace and choose "Custom repositories" from the top-right menu.
2. Add `https://github.com/myhomeisthinking-sketch/ha-nature_remo` with the type "Integration".
3. Download "Nature Remo" and restart Home Assistant.

### Manual

1. Download `ha-nature_remo.zip` from [Releases](https://github.com/myhomeisthinking-sketch/ha-nature_remo/releases).
2. Extract it into `config/custom_components/nature_remo/` of Home Assistant.
3. Restart Home Assistant.

## Setup

### From the UI

1. Go to "Settings" > "Devices & services" > "Add integration" and choose "Nature Remo".
2. Enter the access token (the field is masked) and the default cooling and heating target temperatures.

If the token is rejected later, a reauthentication prompt appears.

### Import from YAML

Settings in `configuration.yaml` are imported into the UI configuration once. Change settings in the UI afterwards.

```yaml
nature_remo:
  access_token: !secret nature_remo_access_token
  cool_temperature: 28   # optional (default 28)
  heat_temperature: 20   # optional (default 20)
```

### Options (intervals and switches)

Open "Settings" > "Devices & services" > "Nature Remo" > "Configure".

| Option | Default | Range |
|---|---|---|
| Appliance update interval (air conditioners, ECHONET Lite) | 600 s | 60–3600 s |
| Use ECHONET Lite | On | |
| Use built-in sensors | On | |
| Built-in sensor update interval | 60 s | 60–3600 s (set on the first options screen; unused while the sensors are off) |

The stored sensor interval is kept while the built-in sensors are disabled.

## Other

For distribution, `brand/icon.png` has been replaced with an original image due to rights concerns.
If you prefer the previous icon, overwrite it after installation to restore the original appearance.

## Troubleshooting

- **Entities become unavailable / cannot connect**: check that the access token is valid. You may also have hit the Cloud API limit; lengthen the intervals or disable features you do not use (such as the built-in sensors).
- **Operations made with the air conditioner's own remote are not reflected**: by design, because Nature Remo cannot detect them.
- **The room temperature is not shown**: the built-in sensors are disabled. Enable them in the options.
- **Power updates slowly**: ECHONET Lite updates at the appliance interval. Shorten that interval.

## Security

See [SECURITY.md](SECURITY.md) for how to report a vulnerability.

## License

[MIT License](LICENSE)
