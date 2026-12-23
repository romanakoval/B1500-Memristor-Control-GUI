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

import csv
import ctypes
import math
import platform
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Optional, Tuple


WGFMU_NO_ERROR = 0
WGFMU_OPERATION_MODE_FASTIV = 2001
WGFMU_FORCE_VOLTAGE_RANGE_AUTO = 3000
WGFMU_MEASURE_MODE_CURRENT = 4001
WGFMU_MEASURE_CURRENT_RANGE_10MA = 6005
WGFMU_MEASURE_ENABLED_DISABLE = 7000
WGFMU_MEASURE_ENABLED_ENABLE = 7001
WGFMU_MEASURE_EVENT_DATA_AVERAGED = 12000


@dataclass
class EnduranceParams:
    address: str = "GPIB0::17::INSTR"
    dll_path: Optional[str] = None
    force_channel: Optional[int] = 101
    common_channel: Optional[int] = 102

    n_cycles: int = 10                 # one cycle = SET pulse/read + RESET pulse/read
    time_between_pulses_s: float = 0.0

    set_pulse_width_s: float = 200e-9
    set_pulse_magnitude_V: float = 0.3
    reset_pulse_width_s: float = 200e-9
    reset_pulse_magnitude_V: float = -0.3

    Vread_V: float = 0.2
    edge_time_s: float = 1e-6
    read_settle_s: float = 1e-3
    averaging_time_s: float = 100e-6
    sample_period_s: float = 0.01
    N_read_samples: int = 1
    update_every: int = 1

    csv_path: str = "WGFMU_endurance.csv"


class WGFMUEndurance:
    def __init__(self, p: EnduranceParams):
        self.p = p
        if platform.system() != "Windows":
            raise RuntimeError("wgfmu.dll control requires Windows.")
        dll_name = p.dll_path if p.dll_path else "wgfmu.dll"
        self.dll = ctypes.WinDLL(dll_name)
        self._session_opened = False
        self._bind_api()

    @staticmethod
    def _b(s: str) -> bytes:
        return s.encode("ascii")

    def _bind_api(self) -> None:
        c_int_p = ctypes.POINTER(ctypes.c_int)
        c_double_p = ctypes.POINTER(ctypes.c_double)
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
        self.dll.WGFMU_setMeasureMode.argtypes = [ctypes.c_int, ctypes.c_int]
        self.dll.WGFMU_setMeasureMode.restype = ctypes.c_int
        self.dll.WGFMU_setMeasureCurrentRange.argtypes = [ctypes.c_int, ctypes.c_int]
        self.dll.WGFMU_setMeasureCurrentRange.restype = ctypes.c_int
        self.dll.WGFMU_setMeasureEnabled.argtypes = [ctypes.c_int, ctypes.c_int]
        self.dll.WGFMU_setMeasureEnabled.restype = ctypes.c_int
        self.dll.WGFMU_connect.argtypes = [ctypes.c_int]
        self.dll.WGFMU_connect.restype = ctypes.c_int
        self.dll.WGFMU_disconnect.argtypes = [ctypes.c_int]
        self.dll.WGFMU_disconnect.restype = ctypes.c_int
        self.dll.WGFMU_createPattern.argtypes = [ctypes.c_char_p, ctypes.c_double]
        self.dll.WGFMU_createPattern.restype = ctypes.c_int
        self.dll.WGFMU_addVector.argtypes = [ctypes.c_char_p, ctypes.c_double, ctypes.c_double]
        self.dll.WGFMU_addVector.restype = ctypes.c_int
        self.dll.WGFMU_setMeasureEvent.argtypes = [
            ctypes.c_char_p, ctypes.c_char_p, ctypes.c_double, ctypes.c_int,
            ctypes.c_double, ctypes.c_double, ctypes.c_int,
        ]
        self.dll.WGFMU_setMeasureEvent.restype = ctypes.c_int
        self.dll.WGFMU_addSequence.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_double]
        self.dll.WGFMU_addSequence.restype = ctypes.c_int
        self.dll.WGFMU_update.argtypes = []
        self.dll.WGFMU_update.restype = ctypes.c_int
        self.dll.WGFMU_execute.argtypes = []
        self.dll.WGFMU_execute.restype = ctypes.c_int
        self.dll.WGFMU_waitUntilCompleted.argtypes = []
        self.dll.WGFMU_waitUntilCompleted.restype = ctypes.c_int
        self.dll.WGFMU_getMeasureValueSize.argtypes = [ctypes.c_int, c_int_p, c_int_p]
        self.dll.WGFMU_getMeasureValueSize.restype = ctypes.c_int
        self.dll.WGFMU_getMeasureValues.argtypes = [ctypes.c_int, ctypes.c_int, c_int_p, c_double_p, c_double_p]
        self.dll.WGFMU_getMeasureValues.restype = ctypes.c_int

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

    def setup_channel(self, channel: int, measure_enabled: bool) -> None:
        self.check(self.dll.WGFMU_setOperationMode(channel, WGFMU_OPERATION_MODE_FASTIV), f"WGFMU_setOperationMode {channel}")
        self.check(self.dll.WGFMU_setForceVoltageRange(channel, WGFMU_FORCE_VOLTAGE_RANGE_AUTO), f"WGFMU_setForceVoltageRange {channel}")
        self.check(self.dll.WGFMU_setMeasureMode(channel, WGFMU_MEASURE_MODE_CURRENT), f"WGFMU_setMeasureMode {channel}")
        self.check(self.dll.WGFMU_setMeasureCurrentRange(channel, WGFMU_MEASURE_CURRENT_RANGE_10MA), f"WGFMU_setMeasureCurrentRange 10mA {channel}")
        self.check(self.dll.WGFMU_setMeasureEnabled(channel, WGFMU_MEASURE_ENABLED_ENABLE if measure_enabled else WGFMU_MEASURE_ENABLED_DISABLE), f"WGFMU_setMeasureEnabled {channel}")

    def connect(self, channel: int) -> None:
        self.check(self.dll.WGFMU_connect(channel), f"WGFMU_connect {channel}")

    def safe_zero_outputs(self, force_channel: int, common_channel: Optional[int] = None, duration_s: float = 2e-3) -> None:
        try:
            self.dll.WGFMU_clear()
            fp = "endurance_safe_zero_force"
            cp = "endurance_safe_zero_common"
            self.check(self.dll.WGFMU_createPattern(self._b(fp), ctypes.c_double(0.0)), "WGFMU_createPattern safe force")
            self.check(self.dll.WGFMU_addVector(self._b(fp), ctypes.c_double(duration_s), ctypes.c_double(0.0)), "WGFMU_addVector safe force")
            self.check(self.dll.WGFMU_addSequence(force_channel, self._b(fp), ctypes.c_double(1.0)), "WGFMU_addSequence safe force")
            if common_channel is not None:
                self.check(self.dll.WGFMU_createPattern(self._b(cp), ctypes.c_double(0.0)), "WGFMU_createPattern safe common")
                self.check(self.dll.WGFMU_addVector(self._b(cp), ctypes.c_double(duration_s), ctypes.c_double(0.0)), "WGFMU_addVector safe common")
                self.check(self.dll.WGFMU_addSequence(common_channel, self._b(cp), ctypes.c_double(1.0)), "WGFMU_addSequence safe common")
            self.check(self.dll.WGFMU_update(), "WGFMU_update safe zero")
            self.check(self.dll.WGFMU_execute(), "WGFMU_execute safe zero")
            self.check(self.dll.WGFMU_waitUntilCompleted(), "WGFMU_waitUntilCompleted safe zero")
            self.dll.WGFMU_clear()
        except Exception:
            pass

    def finish_connected_session(self, *channels) -> None:
        if not getattr(self, "_session_opened", False):
            return
        seen = []
        for ch in channels:
            if ch is None:
                continue
            try:
                ci = int(ch)
            except Exception:
                continue
            if ci not in seen:
                seen.append(ci)
        for ch in seen:
            try:
                self.dll.WGFMU_disconnect(ch)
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

    def _read_measure_values(self, force_channel: int) -> Tuple[List[float], List[float]]:
        measured_size = ctypes.c_int(0)
        total_size = ctypes.c_int(0)
        self.check(self.dll.WGFMU_getMeasureValueSize(force_channel, ctypes.byref(measured_size), ctypes.byref(total_size)), "WGFMU_getMeasureValueSize")
        n_meas = measured_size.value
        if n_meas <= 0:
            return [], []
        n = ctypes.c_int(n_meas)
        times = (ctypes.c_double * n_meas)()
        values = (ctypes.c_double * n_meas)()
        self.check(self.dll.WGFMU_getMeasureValues(force_channel, ctypes.c_int(0), ctypes.byref(n), times, values), "WGFMU_getMeasureValues")
        return [times[i] for i in range(n.value)], [values[i] for i in range(n.value)]

    def run_cycle_chunk(
        self,
        force_channel: int,
        common_channel: Optional[int],
        start_cycle: int,
        n_cycles: int,
        p: EnduranceParams,
    ) -> dict:
        """Execute a block of complete SET/read/RESET/read cycles in one WGFMU run.

        A single WGFMU_update/execute/wait/readback transaction is used for the
        entire block. This removes the dominant per-pulse communication overhead.
        """
        self.check(self.dll.WGFMU_clear(), "WGFMU_clear")
        force_pat = f"endurance_chunk_{start_cycle}_force"
        common_pat = f"endurance_chunk_{start_cycle}_common"
        self.check(self.dll.WGFMU_createPattern(self._b(force_pat), ctypes.c_double(0.0)), "WGFMU_createPattern force")

        t_acc = 0.0
        waveform_cycle_x: List[float] = [float(start_cycle - 1)]
        waveform_voltage_v: List[float] = [0.0]
        waveform_modes: List[str] = []
        operation_records: List[dict] = []

        def add_vec(duration: float, voltage: float, mode: str, cycle_x_end: float) -> None:
            nonlocal t_acc
            if duration <= 0:
                return
            self.check(
                self.dll.WGFMU_addVector(
                    self._b(force_pat), ctypes.c_double(duration), ctypes.c_double(float(voltage))
                ),
                f"WGFMU_addVector {mode}",
            )
            t_acc += float(duration)
            waveform_cycle_x.append(float(cycle_x_end))
            waveform_voltage_v.append(float(voltage))
            waveform_modes.append(mode)

        read_duration_s = (
            p.read_settle_s
            + max(0, p.N_read_samples - 1) * p.sample_period_s
            + p.averaging_time_s
        )

        for local_idx in range(n_cycles):
            cycle = start_cycle + local_idx
            base = float(cycle - 1)
            for operation, pulse_v, pulse_width_s, x0, x1 in (
                ("SET", p.set_pulse_magnitude_V, p.set_pulse_width_s, base, base + 0.5),
                ("RESET", p.reset_pulse_magnitude_V, p.reset_pulse_width_s, base + 0.5, base + 1.0),
            ):
                # Pulse occupies the first part of each half-cycle; read occupies the second.
                pulse_end_x = x0 + 0.18
                read_start_x = x0 + 0.24
                read_end_x = x1 - 0.04

                if abs(pulse_v) > 0 and pulse_width_s > 0:
                    add_vec(p.edge_time_s, pulse_v, operation, x0 + 0.04)
                    add_vec(pulse_width_s, pulse_v, operation, pulse_end_x)
                    add_vec(p.edge_time_s, 0.0, operation, x0 + 0.22)

                add_vec(p.edge_time_s, p.Vread_V, "read", read_start_x)
                first_measure_time_s = t_acc + p.read_settle_s
                event_name = f"endurance_c{cycle}_{operation.lower()}_iread"
                self.check(
                    self.dll.WGFMU_setMeasureEvent(
                        self._b(force_pat),
                        self._b(event_name),
                        ctypes.c_double(first_measure_time_s),
                        ctypes.c_int(p.N_read_samples),
                        ctypes.c_double(p.sample_period_s),
                        ctypes.c_double(p.averaging_time_s),
                        ctypes.c_int(WGFMU_MEASURE_EVENT_DATA_AVERAGED),
                    ),
                    f"WGFMU_setMeasureEvent cycle {cycle} {operation}",
                )
                add_vec(read_duration_s, p.Vread_V, "read", read_end_x)
                add_vec(p.edge_time_s, 0.0, "read", x1 - 0.02)
                if p.time_between_pulses_s > 0:
                    add_vec(p.time_between_pulses_s, 0.0, "zero", x1)

                operation_records.append({
                    "cycle": cycle,
                    "operation": operation,
                    "pulse_magnitude_V": float(pulse_v),
                    "measurement_time_s": float(first_measure_time_s),
                    "cycle_position": float(x1 if operation == "RESET" else base + 0.5),
                })

        add_vec(max(2e-3, p.edge_time_s), 0.0, "zero", float(start_cycle + n_cycles - 1))
        total_time_s = t_acc

        if common_channel is not None:
            self.check(self.dll.WGFMU_createPattern(self._b(common_pat), ctypes.c_double(0.0)), "WGFMU_createPattern common")
            self.check(self.dll.WGFMU_addVector(self._b(common_pat), ctypes.c_double(total_time_s), ctypes.c_double(0.0)), "WGFMU_addVector common")

        self.check(self.dll.WGFMU_addSequence(force_channel, self._b(force_pat), ctypes.c_double(1.0)), "WGFMU_addSequence force")
        if common_channel is not None:
            self.check(self.dll.WGFMU_addSequence(common_channel, self._b(common_pat), ctypes.c_double(1.0)), "WGFMU_addSequence common")

        self.check(self.dll.WGFMU_update(), "WGFMU_update chunk")
        self.check(self.dll.WGFMU_execute(), "WGFMU_execute chunk")
        self.check(self.dll.WGFMU_waitUntilCompleted(), "WGFMU_waitUntilCompleted chunk")
        meas_times, currents = self._read_measure_values(force_channel)

        expected = len(operation_records) * p.N_read_samples
        if len(currents) < expected:
            raise RuntimeError(
                f"Endurance chunk returned {len(currents)} current samples; expected {expected}."
            )

        for idx, rec in enumerate(operation_records):
            lo = idx * p.N_read_samples
            hi = lo + p.N_read_samples
            samples = [float(v) for v in currents[lo:hi] if math.isfinite(float(v))]
            Imean = sum(samples) / len(samples) if samples else math.nan
            R = math.inf if Imean == 0 else (abs(p.Vread_V / Imean) if math.isfinite(Imean) else math.nan)
            rec["I_mean_A"] = Imean
            rec["R_ohm"] = R
            rec["raw_currents_A"] = list(currents[lo:hi])
            rec["raw_measure_times_s"] = list(meas_times[lo:hi])

        return {
            "records": operation_records,
            "duration_s": total_time_s,
            "waveform_cycle_x": waveform_cycle_x,
            "waveform_voltage_v": waveform_voltage_v,
            "waveform_modes": waveform_modes,
        }


def _format_ohms(r: float) -> str:
    try:
        rf = float(r)
    except Exception:
        return "nan Ω"
    if not math.isfinite(rf):
        return "inf Ω"
    if abs(rf) >= 1e9:
        return f"{rf / 1e9:.3g} GΩ"
    if abs(rf) >= 1e6:
        return f"{rf / 1e6:.3g} MΩ"
    if abs(rf) >= 1e3:
        return f"{rf / 1e3:.3g} kΩ"
    return f"{rf:.3g} Ω"




def endurance_summary(records: List[dict]) -> dict:
    """Return mean R after SET, mean R after RESET, and ON/OFF ratio.

    In memristor endurance plots this reports the usual resistance-state ratio
    R_OFF/R_ON, implemented as mean(R after RESET) / mean(R after SET).
    The inverse SET/RESET ratio is also returned for completeness.
    """
    set_vals: List[float] = []
    reset_vals: List[float] = []
    for rec in records or []:
        try:
            r = float(rec.get("R_ohm", math.nan))
        except Exception:
            continue
        if not (math.isfinite(r) and r > 0):
            continue
        op = str(rec.get("operation", "")).upper()
        if op == "SET":
            set_vals.append(r)
        elif op == "RESET":
            reset_vals.append(r)
    mean_set = sum(set_vals) / len(set_vals) if set_vals else math.nan
    mean_reset = sum(reset_vals) / len(reset_vals) if reset_vals else math.nan
    off_on = math.nan
    set_reset = math.nan
    if math.isfinite(mean_set) and mean_set > 0 and math.isfinite(mean_reset) and mean_reset > 0:
        off_on = mean_reset / mean_set
        set_reset = mean_set / mean_reset
    return {
        "mean_set_ohm": mean_set,
        "mean_reset_ohm": mean_reset,
        "on_off_ratio": off_on,
        "set_reset_ratio": set_reset,
        "n_set": len(set_vals),
        "n_reset": len(reset_vals),
    }


def unique_path(path: str | Path) -> Path:
    """Return a non-existing path by appending _001, _002, ... if needed."""
    path = Path(path)
    if not path.exists():
        return path
    parent = path.parent
    stem = path.stem
    suffix = path.suffix
    idx = 1
    while True:
        candidate = parent / f"{stem}_{idx:03d}{suffix}"
        if not candidate.exists():
            return candidate
        idx += 1


def save_endurance_csv(path: str | Path, p: EnduranceParams, records: List[dict]) -> Path:
    """Save endurance data without overwriting an existing file."""
    out = unique_path(Path(path))
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["# measurement", "WGFMU Endurance"])
        w.writerow(["# Vread_V", f"{p.Vread_V:.12g}"])
        w.writerow(["# force_channel", p.force_channel])
        w.writerow(["# common_channel", p.common_channel if p.common_channel is not None else ""])
        w.writerow(["# set_pulse_magnitude_V", f"{p.set_pulse_magnitude_V:.12g}"])
        w.writerow(["# reset_pulse_magnitude_V", f"{p.reset_pulse_magnitude_V:.12g}"])
        w.writerow(["# set_pulse_width_s", f"{p.set_pulse_width_s:.12g}"])
        w.writerow(["# reset_pulse_width_s", f"{p.reset_pulse_width_s:.12g}"])
        w.writerow(["# time_between_pulses_s", f"{p.time_between_pulses_s:.12g}"])
        summary = endurance_summary(records)
        w.writerow(["# mean_R_after_SET_ohm", f"{float(summary.get('mean_set_ohm', math.nan)):.12g}"])
        w.writerow(["# mean_R_after_RESET_ohm", f"{float(summary.get('mean_reset_ohm', math.nan)):.12g}"])
        w.writerow(["# ON_OFF_ratio_RRESET_over_RSET", f"{float(summary.get('on_off_ratio', math.nan)):.12g}"])
        w.writerow(["loop", "cycle", "operation", "pulse_magnitude_V", "R_ohm", "I_mean_A"])
        for rec in records:
            w.writerow([
                int(rec.get("loop", 1)),
                int(rec.get("cycle", 0)),
                rec.get("operation", ""),
                f"{float(rec.get('pulse_magnitude_V', math.nan)):.12g}",
                f"{float(rec.get('R_ohm', math.nan)):.12g}",
                f"{float(rec.get('I_mean_A', math.nan)):.12g}",
            ])
    return out


def run_endurance(
    p: EnduranceParams,
    stop_event=None,
    progress_callback: Optional[Callable[[float, str], None]] = None,
    live_callback: Optional[Callable[[dict], None]] = None,
    log_callback: Optional[Callable[[str], None]] = None,
) -> dict:
    if p.force_channel is None:
        raise ValueError("WGFMU force channel is required for endurance.")
    if p.n_cycles < 1:
        raise ValueError("Number of SET/RESET cycles must be >= 1.")
    if p.update_every < 1:
        raise ValueError("Cycles per execution block must be >= 1.")
    if p.N_read_samples < 1:
        raise ValueError("N read samples must be >= 1.")
    if p.sample_period_s <= 0 or p.averaging_time_s <= 0 or p.edge_time_s < 0 or p.read_settle_s < 0:
        raise ValueError("WGFMU timing values must be positive/non-negative.")

    force_ch = int(p.force_channel)
    common_ch = None if p.common_channel is None else int(p.common_channel)
    w = WGFMUEndurance(p)
    records: List[dict] = []
    pulse_cycle_x: List[float] = []
    pulse_voltage_v: List[float] = []
    pulse_modes: List[str] = []
    interrupted = False
    cycles_done = 0
    block_size = min(int(p.update_every), int(p.n_cycles))

    def publish() -> None:
        if live_callback is None:
            return
        summary = endurance_summary(records)
        live_callback({
            "pulse_cycle_x": list(pulse_cycle_x),
            "pulse_voltage_v": list(pulse_voltage_v),
            "pulse_modes": list(pulse_modes),
            "resistance_cycles": [float(r["cycle"]) for r in records],
            "resistance_values_ohm": [float(r["R_ohm"]) for r in records],
            "resistance_ops": [str(r["operation"]) for r in records],
            "records": [dict(r) for r in records],
            "mean_set_ohm": summary["mean_set_ohm"],
            "mean_reset_ohm": summary["mean_reset_ohm"],
            "on_off_ratio": summary["on_off_ratio"],
            "set_reset_ratio": summary["set_reset_ratio"],
            "Vread_V": p.Vread_V,
        })

    try:
        if progress_callback:
            progress_callback(0.0, "Endurance: opening WGFMU session")
        if log_callback:
            log_callback("Endurance: opening WGFMU session")
        w.open()
        w.setup_channel(force_ch, measure_enabled=True)
        w.connect(force_ch)
        if common_ch is not None:
            w.setup_channel(common_ch, measure_enabled=False)
            w.connect(common_ch)
        if log_callback:
            log_callback(
                f"WGFMU endurance started: {p.n_cycles} cycles in blocks of up to {block_size} cycles; data remain in memory until Save Data is pressed."
            )

        next_cycle = 1
        while next_cycle <= p.n_cycles:
            if stop_event is not None and stop_event.is_set():
                interrupted = True
                break
            n_this = min(block_size, p.n_cycles - next_cycle + 1)
            if log_callback:
                log_callback(
                    f"Endurance executing cycles {next_cycle}–{next_cycle + n_this - 1} of {p.n_cycles} in one WGFMU block."
                )
            chunk = w.run_cycle_chunk(force_ch, common_ch, next_cycle, n_this, p)
            start_idx = 0 if not pulse_cycle_x else 1
            pulse_cycle_x.extend(chunk["waveform_cycle_x"][start_idx:])
            pulse_voltage_v.extend(chunk["waveform_voltage_v"][start_idx:])
            pulse_modes.extend(chunk["waveform_modes"])
            records.extend(chunk["records"])
            cycles_done += n_this
            next_cycle += n_this

            if log_callback:
                for rec in chunk["records"]:
                    log_callback(
                        f"Endurance cycle {rec['cycle']}/{p.n_cycles}: R after {rec['operation']} = {_format_ohms(rec['R_ohm'])}"
                    )
            if progress_callback:
                progress_callback(
                    100.0 * cycles_done / p.n_cycles,
                    f"Endurance running — {cycles_done}/{p.n_cycles} cycles",
                )
            publish()

        if stop_event is not None and stop_event.is_set() and cycles_done < p.n_cycles:
            interrupted = True
        if progress_callback:
            progress_callback(
                100.0 * cycles_done / p.n_cycles,
                "Endurance interrupted — partial data are in memory"
                if interrupted
                else "Endurance complete — data are in memory",
            )
        publish()
    finally:
        try:
            w.safe_zero_outputs(force_ch, common_ch, duration_s=max(2e-3, p.edge_time_s))
        except Exception:
            pass
        try:
            w.finish_connected_session(force_ch, common_ch)
        except Exception:
            pass

    summary = endurance_summary(records)
    return {
        "pulse_cycle_x": pulse_cycle_x,
        "pulse_voltage_v": pulse_voltage_v,
        "pulse_modes": pulse_modes,
        "resistance_cycles": [float(r["cycle"]) for r in records],
        "resistance_values_ohm": [float(r["R_ohm"]) for r in records],
        "resistance_ops": [str(r["operation"]) for r in records],
        "records": records,
        "mean_set_ohm": summary["mean_set_ohm"],
        "mean_reset_ohm": summary["mean_reset_ohm"],
        "on_off_ratio": summary["on_off_ratio"],
        "set_reset_ratio": summary["set_reset_ratio"],
        "interrupted": interrupted,
        "Vread_V": p.Vread_V,
    }
