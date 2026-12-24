"""Put the bundled mbedTLS headers on CPPPATH.

Arduino-ESP32 ships mbedTLS inside the framework (v2) or inside the separate
``framework-arduinoespressif32-libs`` package (v3), but neither directory is
on the compiler include path. This script finds every directory that directly
contains ``mbedtls/ecdsa.h`` and appends it.
"""
from __future__ import annotations

from pathlib import Path

Import("env")

platform = env.PioPlatform()
package_names = ("framework-arduinoespressif32", "framework-arduinoespressif32-libs")

added = set()
for package_name in package_names:
    package_dir = platform.get_package_dir(package_name)
    if not package_dir or not Path(package_dir).is_dir():
        continue
    for header in Path(package_dir).rglob("mbedtls/ecdsa.h"):
        include_dir = header.parent.parent
        if include_dir.is_dir():
            added.add(str(include_dir))

for directory in sorted(added):
    if directory not in env.get("CPPPATH", []):
        env.Append(CPPPATH=[directory])
print("mbedtls include dirs:", ", ".join(sorted(added)) or "none found")
