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
import math
import platform
import time
from dataclasses import dataclass
from typing import Optional, Tuple


WGFMU_NO_ERROR = 0
WGFMU_OPERATION_MODE_DC = 2000
WGFMU_OPERATION_MODE_FASTIV = 2001
WGFMU_FORCE_VOLTAGE_RANGE_AUTO = 3000


@dataclass
class Params:
    address: str = "GPIB0::17::INSTR"
    dll_path: Optional[str] = None
    force_channel: int = 101
    common_channel: int = 102
    edge_time_s: float = 1e-4


class WGFMUDebug:
    """Small stateless WGFMU debug helper.

    Each public function opens a WGFMU session, performs the requested debug action,
    returns all requested outputs to 0 V, initializes the WGFMU channels, and closes
    the session.  This avoids keeping a hidden WGFMU session alive when the Debug tab
    is exited.
    """

    def __init__(self, p: Params):
        self.p = p
        if platform.system() != "Windows":
            raise RuntimeError("wgfmu.dll control requires Windows.")
        dll_name = p.dll_path if p.dll_path else "wgfmu.dll"
        self.dll = ctypes.WinDLL(dll_name)
        self._session_opened = False
        self._connected_channels = []
        self._bind_api()

    def _bind_api(self) -> None:
        c_int_p = ctypes.POINTER(ctypes.c_int)
        self.dll.WGFMU_openSession.argtypes = [ctypes.c_char_p]
        self.dll.WGFMU_openSession.restype = ctypes.c_int
        self.dll.WGFMU_closeSession.argtypes = []
        self.dll.WGFMU_closeSession.restype = ctypes.c_int
        self.dll.WGFMU_initialize.argtypes = []
        self.dll.WGFMU_initialize.restype = ctypes.c_int
        self.dll.WGFMU_setTimeout.argtypes = [ctypes.c_double]
        self.dll.WGFMU_setTimeout.restype = ctypes.c_int
        self.dll.WGFMU_getErrorSummarySize.argtypes = [c_int_p]
        self.dll.WGFMU_getErrorSummarySize.restype = ctypes.c_int
        self.dll.WGFMU_getErrorSummary.argtypes = [ctypes.c_char_p, c_int_p]
        self.dll.WGFMU_getErrorSummary.restype = ctypes.c_int
        self.dll.WGFMU_clear.argtypes = []
        self.dll.WGFMU_clear.restype = ctypes.c_int
        self.dll.WGFMU_setOperationMode.argtypes = [ctypes.c_int, ctypes.c_int]
        self.dll.WGFMU_setOperationMode.restype = ctypes.c_int
        self.dll.WGFMU_setForceVoltageRange.argtypes = [ctypes.c_int, ctypes.c_int]
        self.dll.WGFMU_setForceVoltageRange.restype = ctypes.c_int
        self.dll.WGFMU_connect.argtypes = [ctypes.c_int]
        self.dll.WGFMU_connect.restype = ctypes.c_int
        self.dll.WGFMU_disconnect.argtypes = [ctypes.c_int]
        self.dll.WGFMU_disconnect.restype = ctypes.c_int
        self.dll.WGFMU_dcforceVoltage.argtypes = [ctypes.c_int, ctypes.c_double]
        self.dll.WGFMU_dcforceVoltage.restype = ctypes.c_int
        self.dll.WGFMU_createPattern.argtypes = [ctypes.c_char_p, ctypes.c_double]
        self.dll.WGFMU_createPattern.restype = ctypes.c_int
        self.dll.WGFMU_addVector.argtypes = [ctypes.c_char_p, ctypes.c_double, ctypes.c_double]
        self.dll.WGFMU_addVector.restype = ctypes.c_int
        self.dll.WGFMU_addSequence.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_double]
        self.dll.WGFMU_addSequence.restype = ctypes.c_int
        self.dll.WGFMU_update.argtypes = []
        self.dll.WGFMU_update.restype = ctypes.c_int
        self.dll.WGFMU_execute.argtypes = []
        self.dll.WGFMU_execute.restype = ctypes.c_int
        self.dll.WGFMU_waitUntilCompleted.argtypes = []
        self.dll.WGFMU_waitUntilCompleted.restype = ctypes.c_int

    @staticmethod
    def _b(s: str) -> bytes:
        return s.encode("ascii")

    def error_summary(self) -> str:
        try:
            size = ctypes.c_int(0)
            self.dll.WGFMU_getErrorSummarySize(ctypes.byref(size))
            if size.value > 0:
                buf = ctypes.create_string_buffer(size.value + 1)
                n = ctypes.c_int(size.value + 1)
                self.dll.WGFMU_getErrorSummary(buf, ctypes.byref(n))
                return buf.value.decode(errors="ignore")
        except Exception:
            pass
        return ""

    def check(self, code: int, what: str) -> None:
        if code != WGFMU_NO_ERROR:
            raise RuntimeError(f"{what} failed, code={code}, detail={self.error_summary()}")

    def open(self) -> None:
        self.check(self.dll.WGFMU_openSession(self._b(self.p.address)), "WGFMU_openSession")
        self._session_opened = True
        self.check(self.dll.WGFMU_setTimeout(30.0), "WGFMU_setTimeout")
        self.check(self.dll.WGFMU_initialize(), "WGFMU_initialize")

    def finish(self) -> None:
        if not self._session_opened:
            return
        for ch in list(dict.fromkeys(self._connected_channels)):
            try:
                self.dll.WGFMU_disconnect(int(ch))
            except Exception:
                pass
        try:
            self.dll.WGFMU_clear()
        except Exception:
            pass
        try:
            self.dll.WGFMU_initialize()
        except Exception:
            pass
        try:
            self.dll.WGFMU_closeSession()
        except Exception:
            pass
        self._session_opened = False
        self._connected_channels = []

    def _dc_prepare_channel(self, channel: int) -> None:
        self.check(self.dll.WGFMU_setOperationMode(channel, WGFMU_OPERATION_MODE_DC), f"WGFMU_setOperationMode DC {channel}")
        self.check(self.dll.WGFMU_setForceVoltageRange(channel, WGFMU_FORCE_VOLTAGE_RANGE_AUTO), f"WGFMU_setForceVoltageRange {channel}")
        self.check(self.dll.WGFMU_connect(channel), f"WGFMU_connect {channel}")
        if int(channel) not in self._connected_channels:
            self._connected_channels.append(int(channel))

    def dc_force_then_close(self, channel: int, voltage_v: float, hold_s: float = 0.25) -> None:
        if not math.isfinite(float(voltage_v)):
            raise ValueError("DC voltage must be finite")
        self.open()
        try:
            self._dc_prepare_channel(int(channel))
            self.check(self.dll.WGFMU_dcforceVoltage(int(channel), ctypes.c_double(float(voltage_v))), f"WGFMU_dcforceVoltage {channel}")
            time.sleep(max(0.0, float(hold_s)))
            self.check(self.dll.WGFMU_dcforceVoltage(int(channel), ctypes.c_double(0.0)), f"WGFMU_dcforceVoltage zero {channel}")
            time.sleep(0.05)
        finally:
            self.finish()

    def ground_then_close(self, channels: Tuple[int, ...]) -> None:
        channels = tuple(dict.fromkeys(int(c) for c in channels))
        self.open()
        try:
            for ch in channels:
                self._dc_prepare_channel(ch)
                self.check(self.dll.WGFMU_dcforceVoltage(ch, ctypes.c_double(0.0)), f"WGFMU_dcforceVoltage zero {ch}")
            time.sleep(0.05)
        finally:
            self.finish()

    def pulses_then_close(self, channel: int, n_pulses: int, magnitude_v: float, period_s: float, width_s: float, edge_time_s: float) -> None:
        channel = int(channel)
        n_pulses = int(n_pulses)
        if n_pulses < 1:
            raise ValueError("N pulses must be >= 1")
        magnitude_v = float(magnitude_v)
        period_s = float(period_s)
        width_s = float(width_s)
        edge_time_s = float(edge_time_s)
        if not all(math.isfinite(x) for x in (magnitude_v, period_s, width_s, edge_time_s)):
            raise ValueError("Pulse values must be finite")
        if width_s <= 0 or edge_time_s <= 0:
            raise ValueError("Pulse width and edge time must be > 0")
        min_period = 2 * edge_time_s + width_s
        if period_s < min_period:
            raise ValueError(f"Period must be >= 2*edge_time + width = {min_period:g} s")

        self.open()
        try:
            self.check(self.dll.WGFMU_clear(), "WGFMU_clear")
            self.check(self.dll.WGFMU_setOperationMode(channel, WGFMU_OPERATION_MODE_FASTIV), f"WGFMU_setOperationMode FASTIV {channel}")
            self.check(self.dll.WGFMU_setForceVoltageRange(channel, WGFMU_FORCE_VOLTAGE_RANGE_AUTO), f"WGFMU_setForceVoltageRange {channel}")
            pat = "debug_pulse"
            self.check(self.dll.WGFMU_createPattern(self._b(pat), ctypes.c_double(0.0)), "WGFMU_createPattern debug pulse")
            for _ in range(n_pulses):
                self.check(self.dll.WGFMU_addVector(self._b(pat), ctypes.c_double(edge_time_s), ctypes.c_double(magnitude_v)), "WGFMU_addVector pulse rise")
                self.check(self.dll.WGFMU_addVector(self._b(pat), ctypes.c_double(width_s), ctypes.c_double(magnitude_v)), "WGFMU_addVector pulse width")
                self.check(self.dll.WGFMU_addVector(self._b(pat), ctypes.c_double(edge_time_s), ctypes.c_double(0.0)), "WGFMU_addVector pulse fall")
                rest_s = period_s - width_s - 2 * edge_time_s
                if rest_s > 0:
                    self.check(self.dll.WGFMU_addVector(self._b(pat), ctypes.c_double(rest_s), ctypes.c_double(0.0)), "WGFMU_addVector pulse rest")
            self.check(self.dll.WGFMU_addVector(self._b(pat), ctypes.c_double(max(2e-3, edge_time_s)), ctypes.c_double(0.0)), "WGFMU_addVector final zero")
            self.check(self.dll.WGFMU_addSequence(channel, self._b(pat), ctypes.c_double(1.0)), "WGFMU_addSequence debug pulse")
            self.check(self.dll.WGFMU_connect(channel), f"WGFMU_connect {channel}")
            if int(channel) not in self._connected_channels:
                self._connected_channels.append(int(channel))
            self.check(self.dll.WGFMU_update(), "WGFMU_update debug pulse")
            self.check(self.dll.WGFMU_execute(), "WGFMU_execute debug pulse")
            self.check(self.dll.WGFMU_waitUntilCompleted(), "WGFMU_waitUntilCompleted debug pulse")
        finally:
            self.finish()


def dc_force_then_close(p: Params, channel: int, voltage_v: float, hold_s: float = 0.25) -> None:
    WGFMUDebug(p).dc_force_then_close(channel, voltage_v, hold_s)


def ground_then_close(p: Params, channels: Tuple[int, ...]) -> None:
    WGFMUDebug(p).ground_then_close(channels)


def pulses_then_close(p: Params, channel: int, n_pulses: int, magnitude_v: float, period_s: float, width_s: float, edge_time_s: float) -> None:
    WGFMUDebug(p).pulses_then_close(channel, n_pulses, magnitude_v, period_s, width_s, edge_time_s)
