"""12.x phones: the PC-side service for the Android app. Keep this module light (no aiohttp)."""
try:
    from .. import channel
except ImportError:
    import channel

API_LEVEL = 1
MIN_API = 1
SERVICE_PORT = 5470 if channel.is_dev() else 5460
