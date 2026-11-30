# Notify Hub – one notification service for Home Assistant

Automations send a message with just a **topic** and a **priority**. Who gets it, and on which device, is decided in the **Notify Hub** panel in the sidebar: recipients (people) → their devices (phone, watch, PC, TV, Telegram…) → per-device rules.

New phone? Change it in one place and every automation keeps working.

![Recipients](docs/recipients.png)

> The panel UI is currently in Czech. English localization is planned.

## Features

- **Recipients** linked to `person.*` entities, so routing can depend on who is home.
- **Devices** per recipient: any `notify.*` service or notify entity, each with a minimum priority, a condition (always / home / away / entity is on), quiet hours and per-topic opt-out.
- **Topics** with a routing matrix (always / home only / away only / never per recipient), a default priority, quiet-hours behaviour and throttling.
- **Priorities** `low` / `normal` / `high` / `critical`, translated to each platform (iOS interruption level, Android notification channel). Critical messages always get through.
- **Quiet hours** with a persistent queue: deferred messages are delivered when quiet hours end, even across restarts.
- **Delivery history** showing, for every device, whether the message was delivered, deferred or skipped, and why.
- **Mute switch** per recipient, usable from dashboards and automations (e.g. "sleep mode").

## Installation

**HACS:** HACS → three dots → *Custom repositories* → URL of this repository, category *Integration* → install → restart Home Assistant.

**Manual:** copy `custom_components/notify_hub` into `/config/custom_components/` and restart Home Assistant.

Then go to *Settings → Devices & services → Add integration → Notify Hub*. A **Notify Hub** panel appears in the sidebar (admins only). On first start, a recipient is created for every `person.*` in Home Assistant, so you only need to add their devices.

Requires Home Assistant 2025.6 or newer.

## Usage in automations

```yaml
action: notify_hub.send
data:
  topic: fuel                   # topic ID from the panel
  title: "Fuel dropped: 41.90 CZK"
  message: "Tank ONO Kralupy (4.2 km)"
  # optional:
  priority: high                # low | normal | high | critical – overrides the topic
  to: [alex]                    # only these recipients (overrides "never" in the matrix)
  tag: fuel                     # a new message replaces the old one; throttling is per tag
  data:                         # passed to the companion app (actions, url, image…)
    clickAction: /lovelace/fuel
```

The action returns a response (`response_variable`) with the result for every device. Unknown topics are delivered like the built-in *General* topic, so a typo never silently drops a message.

Wherever the UI lets you pick a notify entity, you can also choose **`notify.domov`**, which sends through the hub as the *General* topic.

## Configuration in the panel

### Recipients and devices

Each recipient has a row with presence, devices, active topics, the last message and a mute switch. Open a recipient to manage their devices and send a test message to any of them.

![Recipient detail](docs/recipient-detail.png)

![Device rules](docs/device-dialog.png)

### Topics

The routing matrix decides who gets which topic. Changes are saved immediately, and every topic has a button that sends a test message through the full routing.

![Topics](docs/topics.png)

### History

Every message, with the outcome and the reason for each device. This is where you look when someone asks "why didn't I get that?".

![History](docs/history.png)

## How routing works

1. The **topic** selects recipients: *always / home only / away only / never* (based on `person.*`).
2. A **muted recipient** receives nothing except critical messages.
3. Each **device** checks its minimum priority, its condition (always / home / away / entity on), quiet hours and disabled topics.
4. During quiet hours, the topic decides whether the message is **deferred until quiet hours end**, dropped, or sent anyway.
5. **Throttling**: at most one message per topic per N minutes, counted separately for each `tag`.
6. **Critical** priority always gets through: mute, quiet hours and throttling are ignored.

Priority is translated per device platform:

| | low | normal | high | critical |
|---|---|---|---|---|
| Android | channel "Notify Hub – nízká" | channel "Notify Hub" | channel "Notify Hub – vysoká", `priority: high`, `ttl: 0` | `channel: alarm_stream` |
| iOS | `passive` | `active` | `time-sensitive` | `critical` + sound |
| Other | text only | | | |

You can fine-tune the Android channels (sound, vibration) in the companion app settings.

## Entities

| Entity | |
|---|---|
| `notify.domov` | send through the hub (General topic) |
| `switch.notify_hub_ztlumit_<recipient>` | mute a recipient |
| `sensor.notify_hub_posledni_zprava` | time of the last message; attributes: title, topic, devices it was sent to |
| `sensor.notify_hub_odlozene_zpravy` | number of messages waiting for quiet hours to end |

A `notify_hub_sent` event is fired for every message.

## Development

```bash
python3 -m pytest tests/test_router.py          # routing logic, no Home Assistant needed
pip install pytest-homeassistant-custom-component
python3 -m pytest                                # including integration tests against Home Assistant
```

## License

MIT
