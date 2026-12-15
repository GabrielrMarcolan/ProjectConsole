"""12.x phones: the PC-side service for the Android app. Keep this module light (no aiohttp)."""
try:
    from .. import channel
except ImportError:
    import channel

API_LEVEL = 11                  # 11: bug sweep, DISCORD, attack shapes, live campaign (stage 7c), 10: GM map and campaign (stage 7b-3), 9: GM battle (stage 7b-2), 8: GM people / economy (stage 7b-1), 7: documents (stage 7a), 6: tactical battle (stage 6), 5: map / operation / squads (stage 5), 4: arsenal / inventory / research (stage 4), 3: fichas (stage 3),
                                # 2: chat (stage 2); a stage-1 phone (1) keeps working
MIN_API = 1
SERVICE_PORT = 5470 if channel.is_dev() else 5460
# The game systems the phone app has screens for (spec section 2: no D&D 5e on the phone while
# it is a work in progress on the PC). Any other game is "system_unsupported" for phones.
PHONE_SYSTEMS = ("motus",)
