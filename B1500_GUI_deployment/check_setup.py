# B1500 Memristor Control GUI — Roman Koval, 2026
# SPDX-License-Identifier: GPL-3.0-only
# See LICENSE and KEYSIGHT-LINKING-EXCEPTION.md at repository root.
# Academic citation request: please cite the following thesis whenever this
# software, its algorithms or its output are used in academic publications:
# Koval, R. (2026). Memristor-based Precision Voltage Generation for
# Spin-qubit Biasing at 4 K. MSc thesis, Delft University of Technology.
# https://resolver.tudelft.nl/uuid:84fefa8f-f239-4450-9e0b-2b1721b5753e
# See CITATION.cff. This request is not an additional licence restriction.
# Distributed without warranty; see the GNU GPL v3.

from __future__ import annotations

import ctypes
import importlib
import importlib.util
import platform
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent

REQUIRED_LOCAL_MODULES = [
    "HRSMU_backend_v4_3",
    "WGFMU_backend_v4_2",
    "WGFMU_debug_backend_v1_5",
    "WGFMU_endurance_backend_v1_5",
    "TIA_backend_v2_6",
]
REQUIRED_PACKAGES = ["numpy", "pandas", "scipy", "matplotlib", "pyvisa"]


def ok(msg: str) -> None:
    print(f"[ OK ] {msg}")


def warn(msg: str) -> None:
    print(f"[WARN] {msg}")


def fail(msg: str) -> None:
    print(f"[FAIL] {msg}")


def main() -> int:
    failures = 0
    print("B1500 GUI environment check")
    print("=" * 60)
    print(f"OS: {platform.platform()}")
    print(f"Python: {sys.version.split()[0]} ({struct.calcsize('P') * 8}-bit)")
    print(f"Folder: {ROOT}")
    print()

    if sys.version_info >= (3, 9):
        ok("Python is new enough (3.9+ syntax supported).")
    else:
        fail("Python 3.9+ is required. Python 3.11/3.12 64-bit is recommended.")
        failures += 1

    if platform.system() == "Windows":
        ok("Windows detected (required for WGFMU ctypes.WinDLL control).")
    else:
        fail("WGFMU functions require Windows.")
        failures += 1

    print("\nPython packages:")
    for name in REQUIRED_PACKAGES:
        try:
            mod = importlib.import_module(name)
            ver = getattr(mod, "__version__", "installed")
            ok(f"{name}: {ver}")
        except Exception as exc:
            fail(f"{name}: {exc}")
            failures += 1

    try:
        import tkinter  # noqa: F401
        ok("tkinter/Tcl-Tk is available.")
    except Exception as exc:
        fail(f"tkinter/Tcl-Tk unavailable: {exc}")
        failures += 1

    print("\nLocal program modules:")
    sys.path.insert(0, str(ROOT))
    for name in REQUIRED_LOCAL_MODULES:
        try:
            importlib.import_module(name)
            ok(f"{name}.py imports correctly")
        except Exception as exc:
            fail(f"{name}.py import failed: {exc}")
            failures += 1

    print("\nVISA layer:")
    try:
        import pyvisa
        rm = pyvisa.ResourceManager()
        try:
            ok(f"VISA backend loaded: {rm.visalib}")
            try:
                resources = rm.list_resources()
                print("       VISA resources:", resources if resources else "none detected")
            except Exception as exc:
                warn(f"VISA loaded, but resource enumeration failed: {exc}")
        finally:
            rm.close()
    except Exception as exc:
        fail("PyVISA cannot load a VISA implementation. Install Keysight IO Libraries Suite "
             f"(or another compatible VISA runtime). Detail: {exc}")
        failures += 1

    print("\nWGFMU DLL:")
    if platform.system() == "Windows":
        try:
            ctypes.WinDLL("wgfmu.dll")
            ok("wgfmu.dll can be loaded by name.")
        except Exception as exc:
            fail("wgfmu.dll is not loadable by name. Install the Keysight B1530A WGFMU "
                 "Instrument Library. The current UI often passes dll_path=None, so the DLL "
                 f"must be on the Windows DLL search path. Detail: {exc}")
            failures += 1

    print("\nApplication import:")
    ui_path = ROOT / "UI_v6.15_REDUCED.py"
    try:
        if not ui_path.is_file():
            raise FileNotFoundError(f"Expected UI file not found: {ui_path}")
        # The filename intentionally contains a dot (UI_v6.15_REDUCED.py), so it cannot be
        # checked with importlib.import_module("UI_v6.15_REDUCED"). Load it directly
        # from its filesystem path under a temporary module name instead.
        spec = importlib.util.spec_from_file_location("b1500_ui_check", ui_path)
        if spec is None or spec.loader is None:
            raise ImportError(f"Could not create an import spec for {ui_path.name}")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        ok(f"{ui_path.name} loads successfully by file path.")
    except Exception as exc:
        fail(f"UI file load failed: {exc}")
        failures += 1

    print("\n" + "=" * 60)
    if failures:
        print(f"RESULT: {failures} required check(s) failed.")
        return 1
    print("RESULT: required software checks passed.")
    print("Hardware connectivity still depends on the B1500A/GPIB setup and configured address.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
