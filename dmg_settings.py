"""dmgbuild settings for the Spotify Downloader installer.

Used by build.sh:
    dmgbuild -s dmg_settings.py "Spotify Downloader" "Spotify Downloader.dmg"
"""
import os

application = "dist/Spotify Downloader.app"
appname = "Spotify Downloader"

# Volume layout
format = "UDZO"
size = None  # auto-size

files = [application]
symlinks = {"Applications": "/Applications"}

# Window appearance
window_rect = ((200, 200), (640, 360))
icon_size = 110
text_size = 12

icon_locations = {
    f"{appname}.app": (160, 170),
    "Applications": (480, 170),
}

# Built-in arrow background
background = "builtin-arrow"

# Show item info, hide toolbar/sidebar/path bar
show_status_bar = False
show_tab_view = False
show_toolbar = False
show_pathbar = False
show_sidebar = False
sidebar_width = 0

# Default view
default_view = "icon-view"
