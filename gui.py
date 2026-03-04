"""
Entry point for the DearPyGui desktop client.
Starts pyrelay (ClientManager + addClient threads + reconnect loop) in background threads,
then runs the DearPyGui app on the main thread.
"""

import os
import sys
import time
import threading
import json

# Project and pyrelay paths
_project_root = os.path.dirname(os.path.abspath(__file__))
_pyrelay_root = os.path.join(_project_root, "backend", "pyrelay-master")
sys.path.insert(0, _project_root)
sys.path.insert(0, _pyrelay_root)
os.chdir(_pyrelay_root)

# Load accounts (pyrelay cwd)
try:
    with open("Accounts.json", "r", encoding="utf-8") as f:
        accounts = json.load(f)
except IOError:
    print("Missing Accounts.json (expected in backend/pyrelay-master)")
    sys.exit(1)

# Load plugins and create client manager
from ClientManager import ClientManager
from PluginManager import loadPlugins
from Helpers.Equip import parseWeapons

loadPlugins()
client_man = ClientManager()
client_man.weapons = parseWeapons("Resources/equip.xml")
print("[pyrelay] Loaded {} weapons".format(len(client_man.weapons)))

# Start one daemon thread per account
for account in accounts:
    t = threading.Thread(target=client_man.addClient, args=(account,), daemon=True)
    t.start()

# Daemon thread: reconnect loop (so clients reconnect if they drop)
def _reconnect_loop():
    while True:
        if client_man.reconnectIfNeeded():
            break
        time.sleep(0.5)


threading.Thread(target=_reconnect_loop, daemon=True).start()

# Main thread: DearPyGui (must run on main thread)
from frontend_gui.app import run as app_run

app_run(_pyrelay_root, _pyrelay_root)
