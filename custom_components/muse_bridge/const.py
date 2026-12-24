"""Constants for the Muse Bridge integration."""

DOMAIN = "muse_bridge"

CONF_HOUSE_NAME = "house_name"
CONF_WEBHOOK_URL = "webhook_url"
CONF_BRIDGE_TOKEN = "bridge_token"
CONF_WATCHED_ENTITIES = "watched_entities"
CONF_PEOPLE = "people"
CONF_FORWARD_ALERTS = "forward_alerts"
CONF_MUSE_EMAIL = "muse_email"
CONF_EMAIL_NOTIFY_ENTITY = "email_notify_entity"

DEFAULT_HOUSE_NAME = "Home"

EVENT_ALERT = "muse_bridge_alert"
EVENT_ASK = "muse_bridge_ask"
EVENT_STATE = "muse_bridge_state"

SERVICE_ASK = "ask"
SERVICE_SEND_ALERT = "send_alert"
SERVICE_HOUSE_SUMMARY = "house_summary"

ATTR_MESSAGE = "message"
ATTR_TITLE = "title"
ATTR_PRIORITY = "priority"
ATTR_SOURCE = "source"

PLATFORMS = ["sensor", "binary_sensor", "notify", "conversation"]
