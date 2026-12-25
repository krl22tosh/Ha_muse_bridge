# Muse Bridge for Home Assistant

A custom Home Assistant integration that connects your house to **Muse**
(your personal agent) — and, through Muse, to your **Meta glasses**, where
Muse already runs. Built in layers, all three use cases from day one:

1. **Voice control through Muse/glasses** — a Home Assistant conversation
   agent (Assist pipeline) that answers house questions from live state and
   forwards everything else across the bridge; plus an inbound webhook so
   the Muse side can ask for a summary or call a service.
2. **House alerts reaching you** — a `notify` entity and a
   `muse_bridge.send_alert` service that email alerts to Muse's mailbox
   (the **email road**, v0.2.0 — free, see below), POST them across the
   bridge webhook, and fire a `muse_bridge_alert` event you can automate on.
3. **Muse knowing the house** — watched entities + `person` entities feed a
   house-summary sensor ("Karl is home; 3 lights on; 5 watched things
   active.") and state-change forwarding, so Muse can reason about who's
   home, the aquarium, routines — whatever you watch.

## Free tier first 💸🚫

**The core install and test path is completely free.** Explicitly:

- ✅ Works with a **free-tier Muse account** — no paid Muse plan required.
- ✅ Works with **self-hosted Home Assistant** (Docker/Ubuntu, Raspberry Pi,
  whatever you run) — **no Nabu Casa Cloud subscription required**.
- ✅ **No paid API keys**, no paid accounts, no trials that expire.
- ✅ HACS is free; manual install (copying a folder) is free too.
- ⚠️ *Optional* extras that **could** involve paid services, only if you
  choose them, and never required for layer 1:
  - Exposing Home Assistant to the internet for the inbound webhook from
    outside your LAN. Free options exist (your own reverse proxy, Tailscale,
    Cloudflare Tunnel free tier); Nabu Casa Cloud is one paid option among
    several, not a requirement.
  - Pointing the outbound bridge webhook at a paid automation service.
    Any free webhook receiver (or none at all — see local-only mode) works.

## Honest architecture (read this)

There is **no public Muse API** today, and Meta glasses have no public
third-party API either. So this integration does not pretend otherwise.
The "bridge" is a documented seam with two real, standard mechanisms:

```
  Meta glasses ── Muse (already runs there) ── bridge ── Home Assistant
                                                   │
        outbound: HA POSTs alerts/questions ───────┤  to a webhook URL
                                                   │  you configure
        inbound:  Muse side POSTs commands ───────┘  to HA's webhook
                                                        endpoint + token
```

- **Outbound (HA → Muse):** set a *bridge webhook URL* in the config flow.
  Alerts, questions, and watched state changes are POSTed there as JSON
  (`{"type": "alert"|"ask"|"state", ...}`) with an optional
  `Authorization: Bearer <bridge token>` header. If the receiver replies
  with JSON containing `speech`, `message`, or `text`, the conversation
  agent speaks it back.
- **Inbound (Muse → HA):** the integration registers a Home Assistant
  webhook. Its ID is shown in the summary sensor's attributes
  (`inbound_webhook_id`). POST to
  `http://<your-ha>:8123/api/webhook/<inbound_webhook_id>` with your bridge
  token and one of:
  - `{"action": "summary", "token": "..."}` → house summary JSON
  - `{"action": "alert", "title": "...", "message": "...", "token": "..."}`
  - `{"action": "call_service", "domain": "light", "service": "turn_off",
     "data": {"entity_id": "light.kitchen"}, "token": "..."}`
- **Local-only mode:** leave the outbound webhook URL blank and everything
  still works inside HA — summary sensor, conversation agent house
  questions, notify entity, services, and events. This is the free,
  zero-setup way to test layer 1 today. When a real Muse endpoint exists
  (or you stand up your own free receiver), paste its URL in and the same
  payloads flow across.

Keep the inbound webhook URL and bridge token secret: together they can
call services in your house. The token is auto-generated if you leave it
blank; find/change it later under the integration's **Configure** options.

## The email road (house → Muse, free) 📧

The simplest real road from your house to Muse: **email**. Muse has its
own mailbox; your house emails alerts to it, and Muse reads them and
relays what matters to you (glasses/chat).

- **Free:** uses Home Assistant's built-in **SMTP** integration with your
  own mailbox (e.g. Gmail + an app password). No paid plan, no Nabu Casa,
  no API keys. This integration stores **no SMTP credentials** — it calls
  the notify entity the SMTP integration creates.
- **Honest limit:** email is **one-way, house → Muse alerts only**. It
  cannot control the house. Voice control of the house *through* Muse
  still needs the webhook/Tailscale road (below) — that's a later layer.

### Set it up

1. **Add SMTP in HA:** Settings → Devices & services → **Add integration →
   SMTP**. Server `smtp.gmail.com`, port `587`, encryption STARTTLS,
   username your Gmail address, password a Gmail **app password**
   (myaccount.google.com → Security → App passwords; requires 2-Step
   Verification — free, and you never share it with anyone, including
   Muse). Set the recipient to **your Muse mailbox address**.
   This creates a notify entity (e.g. `notify.smtp`).
2. **Configure Muse Bridge:** Settings → Devices & services → Muse
   Bridge → **Configure**. Enter **Muse's email address** (your Muse
   mailbox) and pick the **SMTP notify entity** from the dropdown.
   (Don't pick the bridge's own `notify.<house>_muse` entity — that's
   the thing doing the sending.)
3. **Test:** Developer tools → Actions → `muse_bridge.send_alert` with a
   test title/message. The response shows `email: {configured: true,
   sent: true}` and Muse should receive an email with subject
   `[Muse Bridge][NORMAL] <title> — <house>`, including the house summary
   at send time. Ask Muse if it arrived.

Alerts from the `notify.<house>_muse` entity and `muse_bridge.send_alert`
both take the email road when configured; the webhook road keeps working
unchanged alongside it. With neither configured, everything stays
local-only and the log says so plainly.

### Example automations (email road)

```yaml
automation:
  - alias: "Aquarium alert to Muse (email)"
    trigger:
      - platform: numeric_state
        entity_id: sensor.aquarium_temperature
        above: 82
    action:
      - action: muse_bridge.send_alert
        data:
          title: "Aquarium"
          message: "Tank is {{ states('sensor.aquarium_temperature') }}° — check the heater."
          priority: high
          source: aquarium_automation

  - alias: "Water leak to Muse (email)"
    trigger:
      - platform: state
        entity_id: binary_sensor.water_leak
        to: "on"
    action:
      - action: muse_bridge.send_alert
        data:
          title: "Water leak"
          message: "Leak sensor triggered at {{ now().strftime('%H:%M') }}."
          priority: urgent
          source: leak_automation

  - alias: "Front door / someone home to Muse (email)"
    trigger:
      - platform: state
        entity_id: person.you
        to: "home"
    action:
      - action: muse_bridge.send_alert
        data:
          title: "Someone home"
          message: "{{ trigger.to_state.name }} just got home."
          priority: low
          source: presence_automation
```

### Built-in email alert rules (v0.3.0)

No automations needed: the bridge itself watches these entities and
emails Muse (same email road as `send_alert`) when they go bad. All
seven rules default **ON** with the entity ids below prefilled; each can
be disabled or repointed under **Configure**, and existing installs
upgrade with the defaults applied automatically.

| Rule | Default entity | Fires when | Priority | Cooldown |
|---|---|---|---|---|
| Front door | `binary_sensor.front_door_contact` | opened while no tracked person is `home` (alerts regardless if no people are tracked) | high | 5 min |
| Doorbell | `binary_sensor.door_bell_doorbell` | pressed (`off` → `on`) | high | 5 min |
| Backdoor battery | `sensor.backdoor_battery` | drops to ≤ 5% | high | 6 h |
| Doorbell battery | `sensor.door_bell_battery` | drops to ≤ 20% | normal | 6 h |
| Aquarium temperature | `sensor.aquarium_glowrium_water_temperature` | outside the configured range (default 70–84 °F, editable in Configure) | high | 6 h |
| Aquarium filter | `switch.aquariumfilter` + `binary_sensor.aquarium_fluval_reachable` | filter switched off **or** unreachable | high | 6 h |
| Raspberry Pi power | `binary_sensor.rpi_power_status` | power problem (`off` → `on`), sustained — see below | high | 6 h |

Anti-spam: rules fire only on the transition into the bad state.
Battery/temperature rules re-arm when the value returns to normal, and
the cooldown caps repeats either way. `unavailable`/`unknown` readings
never alert.

**Startup behavior:** a state that is already bad when Home Assistant
(re)starts does **not** email — the rule is seeded silently and re-arms
on recovery, then alerts on the next crossing. So a battery already at
1% on upgrade day won't mail until it recovers and drops again. No
surprise mail on restart.

**Pi power grace + debounce (v0.3.1):** the Pi power rule does not
email instantly. A power problem must still be present after both a
10-minute grace period from bridge setup and a 3-minute persistence
debounce; recovering first cancels the pending alert. This suppresses
the transient under-voltage flip seen during HA startup on
2026-12-24, while a sustained real under-voltage still alerts, just
minutes later. Door/doorbell rules stay instant.

Alert emails say what happened, the entity, old → new value, house
name, and time, with subject `[Muse Bridge][HIGH] <rule> — <house>`.

## Install

### HACS (recommended, free)

1. HACS → ⋮ (top right) → **Custom repositories**.
2. Add `https://github.com/krl22tosh/Ha_muse_bridge`, category
   **Integration**.
3. Find **Muse Bridge** in HACS → **Download**.
4. Restart Home Assistant.
5. **Settings → Devices & services → Add integration → Muse Bridge**.

### Manual

Copy `custom_components/muse_bridge/` into your HA `config/custom_components/`
folder, restart HA, then add the integration as in step 5 above.

## Configure

- **House name** — label for sensors (e.g. `Home`).
- **Bridge webhook URL** — optional; blank = local-only mode.
- **Bridge token** — optional; auto-generated if blank.
- **People** — `person.*` entities for who's-home awareness.
- **Watched entities** — anything Muse should know about (aquarium
  sensors, door, lights, dog-related helpers…). Their changes update the
  summary and, if enabled, forward across the bridge.
- **Forward watched state changes** — on/off for outbound state POSTs.
- **Muse's email address** — your Muse mailbox (email road; no default,
  each owner's is their own).
- **Email notify entity** — the notify entity from HA's SMTP integration.
  Both set = alerts are emailed to Muse.
- **Email alert rules (v0.3.0)** — per-rule toggle + entity selector for
  the seven built-in rules above, plus aquarium temperature min/max.
  Defaults are on; turn off or repoint any rule here.

## Test it (5 minutes, free, local-only)

1. After setup, check **Developer tools → States** for
   `sensor.<house>_house_summary` — it should read like a sentence, with
   people/lights detail in attributes. Toggle a watched light and watch
   it change.
2. **Developer tools → Actions** → run `muse_bridge.house_summary`
   (returns the summary as response data), then `muse_bridge.send_alert`
   with a test message, and `muse_bridge.ask` with a question. With no
   webhook configured, `delivered` will be `false` — that's expected in
   local-only mode; the `muse_bridge_alert` / `muse_bridge_ask` events
   still fire (check **Developer tools → Events**).
3. Try the notify entity: action `notify.send_message` targeting the
   Muse notify entity.
4. Voice: **Settings → Voice assistants** → add an assistant using the
   **Muse Bridge** conversation agent, then ask Assist *"Who's home?"*
   or *"House status?"*. Other questions get forwarded across the bridge
   (or a polite "no webhook configured" until you set one).
5. Inbound webhook (from your LAN, free):
   ```bash
   curl -X POST http://<your-ha>:8123/api/webhook/<inbound_webhook_id> \
     -H 'Content-Type: application/json' \
     -d '{"action":"summary","token":"<your bridge token>"}'
   ```
   You should get the house summary JSON back.
6. Outbound webhook: point the config at any free webhook receiver
   (e.g. a local `nc -l`, a Home Assistant webhook automation on another
   instance, or a free request-inspector) and repeat step 2 — payloads
   should arrive as documented above.

Example automation — aquarium alert to Muse/glasses:

```yaml
automation:
  - alias: "Aquarium temp alert to Muse"
    trigger:
      - platform: numeric_state
        entity_id: sensor.aquarium_temperature
        above: 82
    action:
      - action: muse_bridge.send_alert
        data:
          title: "Aquarium"
          message: "Tank is {{ states('sensor.aquarium_temperature') }}° — check the heater."
          priority: high
          source: aquarium_automation
```

## Entities & services

| Thing | What it does |
|---|---|
| `sensor.<house>_house_summary` | One-sentence summary + detail attributes |
| `sensor.<house>_last_muse_alert` | Most recent alert sent |
| `binary_sensor.<house>_muse_bridge_connected` | Outbound delivery status, webhook and/or email (`unknown` in local-only mode) |
| `notify.<house>_muse` | Send alerts via the standard notify action |
| `muse_bridge.ask` | Ask Muse a question (house state attached) |
| `muse_bridge.send_alert` | Send an alert to Muse/glasses |
| `muse_bridge.house_summary` | Return the summary (response service) |
| Conversation agent | Assist pipeline agent: house Q&A + bridge forwarding |
| Events | `muse_bridge_alert`, `muse_bridge_ask`, `muse_bridge_state` |

## Roadmap / next layers

- A real Muse endpoint when one exists (swap the webhook URL, done).
- Richer conversation intents (direct light/switch control by voice).
- Routine awareness (Raven's walks, lunch packing) as watched helpers.
- Per-person alert routing and quiet hours.

## About this project

Human-led, AI-assisted, built and tested at home. Karl directs and tests;
the code is written with AI assistance on budget hardware (Ubuntu Server +
Docker). Issues and test reports welcome — especially "it broke on my HA
version" with logs.

## License

MIT
