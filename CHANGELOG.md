# Changelog

## 0.3.2 — Connected stale-unknown fix + live aquarium defaults

- Connected binary sensor (and Last Muse Alert sensor) now rewrite
  their HA state the moment a delivery result lands. Live evidence
  2026-12-24: after the v0.3.1 restart a manual test email sent
  successfully at 16:03 PST but Connected stayed `unknown`; it only
  flipped on after a later restart + another delivery. Root cause:
  `is_on` returns `None` until a delivery result exists, and nothing
  triggered `async_write_ha_state` when the result was recorded.
  Entities now register an update callback on the bridge (pure
  `UpdateNotifier` registry, unit-tested; unregistered on unload,
  callback failures cannot break alert delivery). Semantics kept:
  configured-but-nothing-sent-yet still reads `unknown`; the first
  send/failure now updates it immediately.
- Aquarium rule defaults repointed to Karl's live entities, verified
  2026-12-24: temperature
  `sensor.aquarium_glowrium_water_temperature` (76.82 °F), filter
  `switch.aquariumfilter` (on), reachable
  `binary_sensor.aquarium_fluval_reachable` (on). The old defaults
  (`sensor.aquarium_temperature_2`, `switch.aquarium_filter_power`,
  `binary_sensor.fluval_filter_reachable`) no longer exist in his
  registry (dead template/package entities), so those rules could
  never fire and their Configure selectors showed "Unknown entity
  selected". Selector definitions verified as plain domain filters;
  pointing at existing ids is expected to resolve the display.
  Saved options are not overwritten on upgrade — defaults apply to
  fresh installs and entries that never saved these options.
- Webhook behavior unchanged.

## 0.3.1 — Pi startup alert + selector labels

- Pi power rule: startup grace + persistence debounce. Live evidence
  2026-12-24: on the v0.3.0 restart `binary_sensor.rpi_power_status`
  flipped `off` → `on` during startup and emailed a HIGH alert, then
  recovered (transient under-voltage while booting, or a seeding
  race). Now a Pi power problem must still be present after both a
  10-minute grace period from bridge setup and a 3-minute debounce
  before it emails; recovering first cancels the pending alert. A
  sustained real under-voltage still alerts, minutes later, and
  re-arms on recovery. Door/doorbell rules stay instant; all other
  rules' triggers/cooldowns unchanged.
- Configure entity selectors use the modern `filter=` form with the
  domain as a list and no device-class filter, fixing "Unknown
  entity selected" shown above the correct stored ids for the
  aquarium temperature / filter power / filter reachable selectors.
  Stored entity ids are unchanged.
- Verified battery rule labels already match their thresholds
  (backdoor ≤ 5%, doorbell ≤ 20%) in strings/translations/README.

## 0.3.0 — Built-in email alert rules

- Seven bridge-native alert rules email Muse through the existing
  email road — no HA automations needed: front door opened while
  nobody is home, doorbell press, backdoor camera battery ≤ 5%,
  doorbell battery ≤ 20%, aquarium temperature outside a configurable
  range (default 70–84 °F), aquarium filter off/unreachable, and
  Raspberry Pi power problem. Entity ids verified live in Karl's house
  2026-12-24 and prefilled as defaults; every rule defaults ON and can
  be disabled or repointed in Configure. Existing entries upgrade
  cleanly (missing options = defaults).
- Anti-spam: transition-only firing, threshold/range rules re-arm on
  recovery, per-rule cooldowns (5 min door/doorbell, 6 h the rest),
  `unavailable`/`unknown` ignored. Already-bad states at startup are
  seeded silently and do not email until recovery + next crossing.
- Pure rule logic in `alerts.py` with unit tests
  (`tests/test_alerts.py`); `send_alert`, notify entity, conversation
  entity, house summary, and webhook forwarding unchanged.

## 0.2.1 — Email target fix + conversation entity

- Fix: bridge email alerts failed with `not a valid option at 'target'`.
  The `notify.send_message` service data no longer carries a `target`
  option — the recipient is already baked into the SMTP integration's
  notify entity, which is selected via the service call's entity target.
  Verified live 2026-12-24: a direct `notify.send_message` to the SMTP
  notify entity delivered to Muse's mailbox, while the bridge's call
  with `target` in the data was rejected. Regression test added.
- The conversation agent is now exposed as a proper conversation entity
  (conversation platform) instead of registering an agent without an
  entity, which HA warned stops working in 2026.2. Same local house
  Q&A + bridge forwarding behavior.

## 0.2.0 — The email road (house → Muse)

- Alerts (`muse_bridge.send_alert` and the `notify.<house>_muse` entity)
  can now be **emailed to Muse's mailbox** through an existing Home
  Assistant notify entity — use the one created by HA's built-in **SMTP**
  integration (free; e.g. Gmail + app password). This integration stores
  no SMTP credentials.
- New config/options fields: **Muse's email address** (no default —
  each owner's mailbox is their own) and **email notify entity**
  (dropdown of `notify.*` entities). Half-configured setups log a clear
  warning and stay local-only; picking the bridge's own notify entity is
  refused with a log warning (loop guard).
- Structured email: subject `[Muse Bridge][PRIORITY] Title — House`,
  body with message, priority, source, timestamp, and the house summary
  at send time. `send_alert` response now reports `webhook` and `email`
  delivery separately (`delivered`/`reply` unchanged for compatibility).
- Connected binary sensor now reflects webhook **and/or** email delivery.
- README: email-road setup steps + aquarium / water-leak / someone-home
  example automations. HACS/manifest URLs corrected to the actual repo
  name (`Ha_muse_bridge`).
- Honest limit: email is one-way (house → Muse alerts). Voice control
  of the house through Muse still needs the webhook/Tailscale road.
- Tests: email formatting/validation unit tests added; existing summary
  tests unchanged and passing.

## 0.1.0 — Initial release

- Conversation agent (Assist) with local house Q&A + bridge forwarding.
- Notify entity + `send_alert` / `ask` / `house_summary` services.
- House-summary + last-alert sensors, connected binary sensor.
- Inbound token-checked webhook; outbound bridge webhook (optional,
  local-only by default). Free-tier first: no paid plan required.
