"""Подключить периодическую обработку фотобанка на Mac mini."""

import os
import plistlib
import subprocess
from pathlib import Path

LABEL = "com.abhazbereg.catalog-crm-media"
worker = Path(__file__).with_name("run-catalog-crm-media.sh").resolve()
home = Path.home()
logs = home / "Library" / "Logs" / "Abhazbereg"
logs.mkdir(parents=True, exist_ok=True)
plist = home / "Library" / "LaunchAgents" / f"{LABEL}.plist"
target = f"gui/{os.getuid()}"
subprocess.run(["launchctl", "bootout", f"{target}/{LABEL}"], capture_output=True)
with plist.open("wb") as file:
    plistlib.dump({
        "Label": LABEL,
        "ProgramArguments": ["/bin/bash", str(worker), "--apply"],
        "RunAtLoad": True,
        "StartInterval": 300,
        "StandardOutPath": str(logs / "catalog-crm-media.log"),
        "StandardErrorPath": str(logs / "catalog-crm-media.err"),
    }, file)
subprocess.run(["launchctl", "bootstrap", target, str(plist)], check=True)
