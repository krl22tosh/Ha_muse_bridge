# Changelog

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
