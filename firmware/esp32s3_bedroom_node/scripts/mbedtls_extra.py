"""Put the bundled mbedTLS + PSA Crypto headers on CPPPATH.

Arduino-ESP32 ships these headers under the framework packages but does not
put every component include directory on the compiler path. The locations
also differ between the v2 and v3 framework layouts, so this script searches
the installed packages for the directories that actually contain the headers.
"""
from __future__ import annotations

from pathlib import Path

Import("env")

platform = env.PioPlatform()
build_mcu = env.BoardConfig().get("build.mcu", "esp32s3")
package_names = (
    "framework-arduinoespressif32",
    f"framework-arduinoespressif32-{build_mcu}-libs",
)

markers = (
    "mbedtls/build_info.h",
    "mbedtls/base64.h",
    "psa/crypto.h",
)

added = set()
for package_name in package_names:
    package_dir = platform.get_package_dir(package_name)
    if not package_dir or not Path(package_dir).is_dir():
        continue
    for marker in markers:
        for header in Path(package_dir).rglob(marker):
            include_dir = header.parent.parent
            if include_dir.is_dir():
                added.add(str(include_dir))

for directory in sorted(added):
    if directory not in env.get("CPPPATH", []):
        env.Append(CPPPATH=[directory])
print("mbedtls include dirs:", ", ".join(sorted(added)) or "none found")
