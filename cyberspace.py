#!/usr/bin/env python3
"""Cyberspace for the Cardputer Zero: see cs.py (reader), more.py (chat, C-Mail, guilds,
settings...) and ui.py (the HDMI and panel screens)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ui

if __name__ == "__main__":
    ui.main()
