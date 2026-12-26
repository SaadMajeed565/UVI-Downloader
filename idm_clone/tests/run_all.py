#!/usr/bin/env python3
"""Run every headless test module. No display and no pytest required."""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable
mods = sorted(
    f for f in os.listdir(HERE)
    if f.startswith("test_") and f.endswith(".py")
)

failed = []
for mod in mods:
    print(f"\n=== {mod} ===")
    proc = subprocess.run([PY, os.path.join(HERE, mod)], check=False)
    if proc.returncode != 0:
        failed.append(mod)

print()
if failed:
    print("FAILED: " + ", ".join(failed))
    sys.exit(1)
print(f"OK: {len(mods)} test module(s) passed")
