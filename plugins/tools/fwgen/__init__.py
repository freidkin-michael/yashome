"""The yashGen firmware builder: a Settings page that opens it (the front door proxies yashgen.<domain> to it) and picks the
computer it runs on (plug-in computers, role yashgen)."""

PLUGIN = {"name": "yashGen", "version": "1.0.0", "icon": "chip",
          "title": "yashGen",
          "description": ("The yashGen firmware builder: a device described in its editor becomes ESPHome "
                          "firmware. Settings -> yashGen opens it and picks the computer it runs on."),
          "menu_group": "service",
          "menu_order": 40,
          "menu_title": "Firmware builder",
          "menu_expl": "Open the yashGen firmware builder"}
