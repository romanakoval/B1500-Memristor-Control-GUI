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
import math
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Optional, Tuple

import numpy as np
import pandas as pd
import pyvisa


@dataclass
class Params:
    address: str = "GPIB0::17::INSTR"
    force_channel: Optional[int] = None
    common_channel: Optional[int] = None

    Vread_V: float = 0.2
    Icomp_read_A: float = 300e-6

    V_form_stop: float = 4.5
    Vstep_form: float = 20e-3
    Icomp_form_A: float = 1e-3

    V_set_stop: float = 1.5
    Vstep_set: float = 20e-3
    Icomp_set_A: float = 300e-6

    V_reset_stop: float = -2.0
    Vstep_reset: float = 40e-3
    Icomp_reset_A: float = 10e-3

    N_cycles: int = 1
    hold_time_s: float = 10e-3
    measure_delay_s: float = 1e-3

    device_id: str = "0b0c"
    file_name: str = "C2C"
    save_directory: str = "."

    rt_samples: int = 100
    rt_interval_s: float = 0.1
    rt_plot_every: int = 10

    # Targeting
    Rtargets_ohm: List[float] = field(default_factory=lambda: [10_000.0, 50_000.0, 80_000.0])
    Vp_initial_abs_V: float = 0.3
    Vcoarse_V: float = 40e-3
    Vmed_V: float = 5e-3
    Vfine_V: float = 5e-3
    fine_window_frac: float = 0.05
    tolerance_frac: float = 0.01
    med_to_fine_frac: float = 0.1

    # Max attempts per Rtarget, including initial Vp=0 read
    target_Ncycles: int = 300

    # WGFMU timing
    edge_time_s: float = 1e-4
    read_settle_s: float = 1e-3
    averaging_time_s: float = 100e-6
    sample_period_s: float = 0.01
    N_read_samples: int = 10
    read_Icomp_A: float = 1e-3



HRSMU_VOLTAGE_MIN_V = -20.0
HRSMU_VOLTAGE_MAX_V = 20.0


def validate_hrsmu_voltage_limits(p: Params) -> None:
    """Raise ValueError if any HRSMU force/read voltage request is outside ±20 V."""
    checks = [
        ("Vread", p.Vread_V),
        ("Vform stop", p.V_form_stop),
        ("Vset stop", p.V_set_stop),
        ("Vreset stop", p.V_reset_stop),
    ]
    for name, value in checks:
        if not math.isfinite(float(value)):
            raise ValueError(f"{name} must be finite.")
        if float(value) < HRSMU_VOLTAGE_MIN_V or float(value) > HRSMU_VOLTAGE_MAX_V:
            raise ValueError(
                f"{name}={value:g} V is outside the allowed HRSMU range "
                f"({HRSMU_VOLTAGE_MIN_V:g} V to +{HRSMU_VOLTAGE_MAX_V:g} V)."
            )

def build_ramp_values(v_start: float, v_stop: float, v_step: float) -> List[float]:
    if v_step <= 0:
        raise ValueError("v_step must be > 0")
    values: List[float] = []
    direction = 1 if v_stop >= v_start else -1
    step = direction * abs(v_step)
    v = v_start
    values.append(round(v, 12))
    while True:
        v_next = v + step
        if direction > 0 and v_next >= v_stop:
            values.append(round(v_stop, 12))
            break
        if direction < 0 and v_next <= v_stop:
            values.append(round(v_stop, 12))
            break
        values.append(round(v_next, 12))
        v = v_next
    return values


def resistance_from_vi(v: float, i: float) -> float:
    if i == 0 or not math.isfinite(i):
        return math.inf
    return abs(v / i)


def format_ohms(r: float) -> str:
    if not math.isfinite(r):
        return "inf Ω"
    if r >= 1e9:
        return f"{r / 1e9:.3g} GΩ"
    if r >= 1e6:
        return f"{r / 1e6:.3g} MΩ"
    if r >= 1e3:
        return f"{r / 1e3:.3g} kΩ"
    return f"{r:.3g} Ω"


def parse_first_float(text: str) -> float:
    matches = re.findall(r"[-+]?\d+(?:\.\d*)?(?:[Ee][-+]?\d+)?", text)
    if not matches:
        return math.nan
    return float(matches[-1])


def parse_all_floats(text: str) -> List[float]:
    """Return all numeric fields in a B1500 ASCII response.

    The B1500 ASCII format may include short status/header tokens before each
    value.  This parser intentionally extracts only numeric fields, so it works
    with both header-on and header-off formats.
    """
    out: List[float] = []
    for token in re.findall(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][-+]?\d+)?", text):
        try:
            out.append(float(token))
        except Exception:
            pass
    return out


def current_to_resistance(v: float, i: float) -> float:
    if i == 0 or not math.isfinite(i):
        return math.inf
    return abs(v / i)


def parse_unt_modules(response: str) -> List[str]:
    return [x.strip().split(",")[0].strip() for x in response.split(";") if x.strip()]


def detect_first_two_hrsmus(inst) -> Tuple[int, int]:
    resp = inst.query("UNT?").strip()
    modules = parse_unt_modules(resp)
    hrsmu_channels: List[int] = []
    for slot_index, module in enumerate(modules, start=1):
        if module.upper() == "B1517A":
            hrsmu_channels.append(slot_index)
    if len(hrsmu_channels) < 2:
        raise RuntimeError(f"Need at least two B1517A HRSMUs. UNT? returned: {resp}")
    return hrsmu_channels[0], hrsmu_channels[1]


def safe_filename_part(s: str) -> str:
    s = s.strip() or "C2C"
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", s)


def now_stamp() -> str:
    return time.strftime("%Y%m%d_%H%M%S")


def ensure_suffix(path: Path, suffix: str) -> Path:
    """Return path with suffix if user omitted it."""
    if path.suffix.lower() != suffix.lower():
        return path.with_suffix(suffix)
    return path


def unique_path(path: Path) -> Path:
    """Return path if unused, otherwise append _001, _002, ... before suffix."""
    if not path.exists():
        return path

    stem = path.stem
    suffix = path.suffix
    parent = path.parent

    idx = 1
    while True:
        candidate = parent / f"{stem}_{idx:03d}{suffix}"
        if not candidate.exists():
            return candidate
        idx += 1




# -----------------------------------------------------------------------------
# Switching-voltage extraction
# -----------------------------------------------------------------------------
# This mirrors the MATLAB extraction logic:
#   Vform/Vset  = voltage where d(log10(R))/dV is most negative on + sweep
#   Vreset      = voltage where d(log10(R))/dV is most positive on - sweep
# The extraction uses a dense interpolation grid and light smoothing before
# taking the derivative.

VWIN_FORM_DEFAULT = (0.7, 12.0)
VWIN_SET_DEFAULT = (0.3, 5.0)
VWIN_RESET_DEFAULT = (-5.0, -0.3)
NQ_SWITCH_DEFAULT = 801
USE_LOGR_INTERP_DEFAULT = True
USE_MORE_SMOOTHING_DEFAULT = False
MOVMEDIAN_VAL_DEFAULT = 20
MOVMEAN_VAL_DEFAULT = 11


def _moving_mean(x: np.ndarray, window: int) -> np.ndarray:
    x = np.asarray(x, dtype=float)
    window = max(1, int(window))
    if window <= 1 or x.size == 0:
        return x.copy()
    half = window // 2
    out = np.empty_like(x, dtype=float)
    for i in range(x.size):
        lo = max(0, i - half)
        hi = min(x.size, i + half + 1)
        out[i] = np.nanmean(x[lo:hi])
    return out


def _moving_median(x: np.ndarray, window: int) -> np.ndarray:
    x = np.asarray(x, dtype=float)
    window = max(1, int(window))
    if window <= 1 or x.size == 0:
        return x.copy()
    half = window // 2
    out = np.empty_like(x, dtype=float)
    for i in range(x.size):
        lo = max(0, i - half)
        hi = min(x.size, i + half + 1)
        out[i] = np.nanmedian(x[lo:hi])
    return out


def _pchip_or_linear_interp(x: np.ndarray, y: np.ndarray, xq: np.ndarray) -> np.ndarray:
    """Use SciPy PCHIP if available; otherwise fall back to linear interpolation."""
    try:
        from scipy.interpolate import PchipInterpolator  # type: ignore
        return np.asarray(PchipInterpolator(x, y, extrapolate=False)(xq), dtype=float)
    except Exception:
        return np.interp(xq, x, y)


def _unique_voltage_median_resistance(v: np.ndarray, r: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    order = np.argsort(v)
    v_sorted = v[order]
    r_sorted = r[order]
    v_unique = np.unique(v_sorted)
    r_unique = np.empty_like(v_unique, dtype=float)
    for idx, vv in enumerate(v_unique):
        r_unique[idx] = np.nanmedian(r_sorted[v_sorted == vv])
    return v_unique, r_unique


def extract_switching_voltage_interp_first(
    V: np.ndarray,
    I: np.ndarray,
    kind: str,
    vwin: Tuple[float, float],
    nq: int = NQ_SWITCH_DEFAULT,
    use_log_r_interp: bool = USE_LOGR_INTERP_DEFAULT,
    use_more_smoothing: bool = USE_MORE_SMOOTHING_DEFAULT,
    movmedian_val: int = MOVMEDIAN_VAL_DEFAULT,
    movmean_val: int = MOVMEAN_VAL_DEFAULT,
) -> Tuple[float, dict]:
    """
    Extract Vform, Vset, or Vreset using the same principle as the MATLAB code.

    kind:
        "form" or "set" -> positive up-sweep, argmin(dlog10(R)/dV)
        "reset"         -> negative sweep, argmax(dlog10(R)/dV)
    """
    kind_l = kind.lower()
    V = np.asarray(V, dtype=float).reshape(-1)
    I = np.asarray(I, dtype=float).reshape(-1)
    dbg = {
        "ok": False,
        "reason": "",
        "Vraw": V,
        "Iraw": I,
        "Vq": np.array([], dtype=float),
        "logRq": np.array([], dtype=float),
        "dlogRq": np.array([], dtype=float),
        "k": None,
    }

    m = np.isfinite(V) & np.isfinite(I) & (I != 0)
    V = V[m]
    I = I[m]
    if V.size < 8:
        dbg["reason"] = "Too few valid points"
        return math.nan, dbg

    dV = np.diff(V)
    if kind_l in {"form", "set"}:
        sweep_mask = np.r_[True, dV >= 0]
    elif kind_l == "reset":
        sweep_mask = np.r_[True, dV <= 0]
    else:
        raise ValueError(f"Unknown switching voltage kind: {kind!r}")

    Vs = V[sweep_mask]
    Is = I[sweep_mask]
    if Vs.size < 8:
        dbg["reason"] = "Selected sweep too short"
        return math.nan, dbg

    Rs = np.abs(Vs) / np.abs(Is)
    finite = np.isfinite(Vs) & np.isfinite(Rs) & (Rs > 0)
    Vs = Vs[finite]
    Rs = Rs[finite]
    if Vs.size < 8:
        dbg["reason"] = "Too few finite resistance points"
        return math.nan, dbg

    Vs, Rs = _unique_voltage_median_resistance(Vs, Rs)
    if Vs.size < 4:
        dbg["reason"] = "Too few unique voltage points"
        return math.nan, dbg

    if kind_l == "reset":
        vmin_excl = np.nanmin(Vs)
        win_data = (Vs >= vwin[0]) & (Vs <= vwin[1]) & (Vs > vmin_excl)
    else:
        win_data = (Vs >= vwin[0]) & (Vs <= vwin[1])

    if int(np.count_nonzero(win_data)) < 4:
        dbg["reason"] = "Not enough points inside voltage window"
        return math.nan, dbg

    if kind_l == "reset":
        vlo = max(vwin[0], float(np.nanmin(Vs[win_data])))
        vhi = min(vwin[1], float(np.nanmax(Vs[win_data])))
    else:
        vlo = max(vwin[0], float(np.nanmin(Vs)))
        vhi = min(vwin[1], float(np.nanmax(Vs)))

    if not (vhi > vlo):
        dbg["reason"] = "Invalid interpolation bounds"
        return math.nan, dbg

    Vq = np.linspace(vlo, vhi, int(nq))
    if use_log_r_interp:
        logR = np.log10(Rs)
        logRq = _pchip_or_linear_interp(Vs, logR, Vq)
    else:
        Rq = _pchip_or_linear_interp(Vs, Rs, Vq)
        logRq = np.log10(Rq)

    if not np.all(np.isfinite(logRq)):
        good = np.isfinite(logRq)
        if np.count_nonzero(good) < 4:
            dbg["reason"] = "Interpolation produced too few finite points"
            return math.nan, dbg
        logRq = np.interp(Vq, Vq[good], logRq[good])

    if use_more_smoothing:
        logRq_s = _moving_median(logRq, movmedian_val)
        logRq_s = _moving_mean(logRq_s, movmean_val)
        dlogRq = np.gradient(logRq_s, Vq)
        dlogRq = _moving_mean(dlogRq, 10)
    else:
        dlogRq = np.gradient(logRq, Vq)
        dlogRq = _moving_mean(dlogRq, 9)

    if kind_l in {"form", "set"}:
        k = int(np.nanargmin(dlogRq))
    else:
        k = int(np.nanargmax(dlogRq))

    vsw = float(Vq[k])
    dbg.update({"ok": True, "reason": "ok", "Vq": Vq, "logRq": logRq, "dlogRq": dlogRq, "k": k})
    return vsw, dbg


def extract_from_df(df: pd.DataFrame, kind: str, cycle: Optional[int] = None) -> float:
    """Convenience wrapper for extracting Vform/Vset/Vreset from measured ramp rows."""
    kind_l = kind.lower()
    if kind_l == "form":
        phases = ["form"]
        vwin = VWIN_FORM_DEFAULT
    elif kind_l == "set":
        phases = ["set"]
        vwin = VWIN_SET_DEFAULT
    elif kind_l == "reset":
        phases = ["reset"]
        vwin = VWIN_RESET_DEFAULT
    else:
        raise ValueError(f"Unsupported extraction kind: {kind}")

    g = df[df["phase"].isin(phases)].copy()
    if cycle is not None and "cycle" in g.columns:
        g = g[g["cycle"] == cycle]
    if "measured" in g.columns:
        g = g[g["measured"] == 1]
    if g.empty:
        return math.nan
    g = g.sort_values(["cycle", "point_index"] if "cycle" in g.columns else ["point_index"])
    value, _dbg = extract_switching_voltage_interp_first(
        g["V_force"].to_numpy(dtype=float),
        g["I_meas"].to_numpy(dtype=float),
        kind_l,
        vwin,
    )
    return value


def add_extraction_attrs(df: pd.DataFrame, operation: str, log: Optional[Callable[[str], None]] = None) -> pd.DataFrame:
    """Add extracted switching voltages to df.attrs without changing measured rows."""
    operation_u = operation.upper()
    extracted: dict = {}
    if df.empty or "phase" not in df.columns:
        df.attrs["switching_voltages"] = extracted
        return df

    if operation_u == "FORM":
        vf = extract_from_df(df, "form")
        extracted["Vform"] = vf
        if log:
            log(f"Extracted Vform = {vf:.6g} V" if math.isfinite(vf) else "Extracted Vform = n/a")
    elif operation_u == "SET":
        vs = extract_from_df(df, "set")
        extracted["Vset"] = vs
        if log:
            log(f"Extracted Vset = {vs:.6g} V" if math.isfinite(vs) else "Extracted Vset = n/a")
    elif operation_u == "RESET":
        vr = extract_from_df(df, "reset")
        extracted["Vreset"] = vr
        if log:
            log(f"Extracted Vreset = {vr:.6g} V" if math.isfinite(vr) else "Extracted Vreset = n/a")
    elif operation_u == "SET_RESET_CYCLES":
        cycles = sorted(int(c) for c in pd.unique(df.get("cycle", pd.Series(dtype=int))) if pd.notna(c))
        per_cycle = []
        for c in cycles:
            vs = extract_from_df(df, "set", c)
            vr = extract_from_df(df, "reset", c)
            per_cycle.append({"cycle": c, "Vset": vs, "Vreset": vr})
            if log:
                vs_txt = f"{vs:.6g} V" if math.isfinite(vs) else "n/a"
                vr_txt = f"{vr:.6g} V" if math.isfinite(vr) else "n/a"
                log(f"Cycle {c}: extracted Vset={vs_txt}, Vreset={vr_txt}")
        extracted["per_cycle"] = per_cycle
    df.attrs["switching_voltages"] = extracted
    return df


class B1500:
    def __init__(self, p: Params):
        self.p = p
        self.rm = pyvisa.ResourceManager()
        self.inst = self.rm.open_resource(p.address)
        self.inst.timeout = 30_000
        self.inst.write_termination = "\n"
        self.inst.read_termination = "\n"

    def close(self) -> None:
        try:
            self.inst.close()
        finally:
            self.rm.close()

    def write(self, cmd: str) -> None:
        self.inst.write(cmd)

    def query(self, cmd: str) -> str:
        return self.inst.query(cmd).strip()

    def idn(self) -> str:
        return self.query("*IDN?")

    def setup(self, force_ch: int, common_ch: Optional[int] = None) -> None:
        # Intentionally do not send *RST here.
        # If common_ch is None, only the force channel is connected/zeroed.
        # This supports single-ended measurements where the user leaves the
        # Common ch field blank and does not want the GUI to apply 0 V to a
        # common/return channel.
        #
        # Re-apply the HRSMU measurement format and ADC/integration state every
        # time a fresh B1500 object is created.  UI_v7_4 opens one fresh HRSMU
        # session on HRSMU-tab activation, so these settings are deterministic
        # before ramp/single-read measurements without reconfiguring before every
        # individual operation.
        try:
            self.write("AB")
        except Exception:
            pass
        try:
            self.write("*CLS")
        except Exception:
            pass
        self.write("FMT 1,1")
        # Explicitly select high-resolution/medium ADC behavior on the HRSMU
        # force/common channel(s), matching the previous AIT 1,1 behavior but
        # no longer relying on whatever AAD state the B1500 happened to keep.
        try:
            self.write(f"AAD {int(force_ch)},1")
            if common_ch is not None:
                self.write(f"AAD {int(common_ch)},1")
        except Exception:
            pass
        self.write("AIT 1,1")
        safe_icomp = max(
            abs(self.p.Icomp_read_A),
            min(abs(self.p.Icomp_form_A), abs(self.p.Icomp_set_A), abs(self.p.Icomp_reset_A)),
        )
        try:
            self.force_voltage(force_ch, 0.0, safe_icomp)
            if common_ch is not None:
                self.force_voltage(common_ch, 0.0, safe_icomp)
            time.sleep(0.05)
        except Exception:
            # Some B1500 states may reject DV while outputs are disconnected.
            # In that case, connect and immediately force zero below.
            pass
        channels = [int(force_ch)]
        if common_ch is not None and int(common_ch) not in channels:
            channels.append(int(common_ch))
        self.write("CN " + ",".join(str(ch) for ch in channels))
        time.sleep(0.05)
        self.force_explicit_zero(force_ch, common_ch, delay_s=0.05)

    def force_voltage(self, ch: int, voltage: float, icomp_A: float) -> None:
        self.write(f"DV {ch},0,{voltage:.12g},{abs(icomp_A):.12g},0")

    def measure_current(self, ch: int) -> float:
        return parse_first_float(self.query(f"TI {ch},0"))

    def _parse_sampling_response(self, response: str, requested_samples: int, interval_s: float, vread: float) -> pd.DataFrame:
        """Parse a B1500 MM10 sampling response into the standard R-t dataframe.

        The B1500 can return sampling data with index/time/value fields depending
        on FMT/TSC settings.  The parser accepts three common forms:
          index,time,current repeated; time,current repeated; current repeated.
        If only current data are recognized, nominal time = index*interval is used.
        """
        nums = parse_all_floats(response)
        if not nums:
            raise RuntimeError(f"No numeric data returned by B1500 sampling measurement. Raw response: {response!r}")

        n_req = max(1, int(requested_samples))
        times: List[float] = []
        currents: List[float] = []

        # Try index,time,current triples. Index values are usually 1,2,3,...
        if len(nums) >= 3 * min(n_req, 2):
            triples = nums[: 3 * min(n_req, len(nums) // 3)]
            maybe_idx = triples[0::3]
            maybe_t = triples[1::3]
            maybe_i = triples[2::3]
            idx_like = sum(1 for k, val in enumerate(maybe_idx[: min(10, len(maybe_idx))], start=1) if abs(val - round(val)) < 1e-9 and 0 <= val <= 10000000)
            t_like = sum(1 for val in maybe_t[: min(10, len(maybe_t))] if math.isfinite(val) and abs(val) < 1e7)
            if idx_like >= max(1, min(3, len(maybe_idx))) and t_like >= max(1, min(3, len(maybe_t))):
                times = [float(x) for x in maybe_t[:n_req]]
                currents = [float(x) for x in maybe_i[:n_req]]

        # Try time,current pairs.
        if not currents and len(nums) >= 2 * min(n_req, 2):
            pairs = nums[: 2 * min(n_req, len(nums) // 2)]
            maybe_t = pairs[0::2]
            maybe_i = pairs[1::2]
            monotonic_t = all(maybe_t[k] >= maybe_t[k - 1] for k in range(1, min(10, len(maybe_t))))
            if monotonic_t:
                times = [float(x) for x in maybe_t[:n_req]]
                currents = [float(x) for x in maybe_i[:n_req]]

        # Fallback: current-only data.
        if not currents:
            currents = [float(x) for x in nums[:n_req]]
            times = [idx * interval_s for idx in range(len(currents))]

        n = min(len(times), len(currents), n_req)
        rows = []
        for idx in range(n):
            i = currents[idx]
            t = times[idx]
            rows.append({
                "cycle": 1,
                "phase": "rt",
                "point_index": idx,
                "time_s": t,
                "V_force": vread,
                "Vread": vread,
                "I_meas": i,
                "I_abs": abs(i) if math.isfinite(i) else math.nan,
                "R_ohm": current_to_resistance(vread, i),
                "Icomp_A": self.p.Icomp_read_A,
                "compliance_hit": 0,
                "measured": 1,
            })
        return pd.DataFrame(rows)

    def _sampling_rt_chunk_continuous_vread(
        self,
        force_ch: int,
        common_ch: Optional[int],
        p: Params,
        chunk_samples: int,
        global_start_index: int,
    ) -> pd.DataFrame:
        """Acquire one internally timed MM10 R-t chunk at continuous Vread.

        Time in the returned dataframe is purely measurement-index time:
            time_s = global_point_index * p.rt_interval_s
        It deliberately does not include Python/GPIB/plotting time between chunks.
        """
        chunk_samples = int(chunk_samples)
        if chunk_samples < 1:
            raise ValueError("chunk_samples must be >= 1")
        interval = float(p.rt_interval_s)
        if not math.isfinite(interval) or interval < 1e-4:
            raise ValueError("B1500 sampling interval must be >= 100 us for MM10 sampling.")

        # CMM=1 requests current measurement on force_ch.  The force/common
        # channels are already held at Vread/0 V by run_sampling_rt_live_chunks.
        self.write(f"CMM {force_ch},1")
        self.write(f"MM 10,{force_ch}")
        self.write("ML 1")

        # Keep Vread continuous through the chunk by using Vread as both the
        # sampling source base and bias values.  Do not force 0 V between chunks.
        try:
            self.write("MSC 1,0")
        except Exception:
            pass
        self.write(f"MT 0,{interval:.12g},{chunk_samples},0")
        self.write(
            f"MV {force_ch},0,{p.Vread_V:.12g},{p.Vread_V:.12g},{abs(p.Icomp_read_A):.12g}"
        )

        response = self.query("XE")
        local_df = self._parse_sampling_response(response, chunk_samples, interval, p.Vread_V)
        rows = []
        for local_idx, row in local_df.reset_index(drop=True).iterrows():
            global_idx = int(global_start_index) + int(local_idx)
            i = float(row.get("I_meas", math.nan))
            rows.append({
                "cycle": 1,
                "phase": "rt",
                "point_index": global_idx,
                "time_s": global_idx * interval,
                "V_force": p.Vread_V,
                "Vread": p.Vread_V,
                "I_meas": i,
                "I_abs": abs(i) if math.isfinite(i) else math.nan,
                "R_ohm": current_to_resistance(p.Vread_V, i),
                "Icomp_A": p.Icomp_read_A,
                "compliance_hit": 0,
                "measured": 1,
            })
        return pd.DataFrame(rows)

    def sampling_rt_continuous_vread_live_chunks(
        self,
        force_ch: int,
        common_ch: Optional[int],
        p: Params,
        publish_chunk: Optional[Callable[[pd.DataFrame, int, int], None]] = None,
    ) -> pd.DataFrame:
        """Run HRSMU R-t as live internally timed MM10 chunks.

        Each chunk is acquired by the B1500 internally, then returned to Python.
        Plotting/publishing happens between chunks, but recorded time_s remains
        pure measurement time based only on sample index and rt_interval_s.

        The HRSMU force channel is held continuously at Vread from before the
        first chunk until after the final chunk; it is not zeroed between chunks.
        """
        n_total = int(p.rt_samples)
        if n_total < 1:
            raise ValueError("R-t samples must be >= 1")
        interval = float(p.rt_interval_s)
        if not math.isfinite(interval) or interval < 1e-4:
            raise ValueError("B1500 sampling interval must be >= 100 us for MM10 sampling.")
        chunk_size = max(1, int(p.rt_plot_every))

        old_timeout = getattr(self.inst, "timeout", None)
        expected_chunk_s = max(1.0, interval * max(1, chunk_size) + 5.0)
        self.inst.timeout = int(max(30000, min(2_147_000_000, expected_chunk_s * 1000)))

        all_chunks: List[pd.DataFrame] = []
        completed = 0
        try:
            self.write("FMT 1,1")
            try:
                self.write("TSC 1")
                self.write("TSR")
            except Exception:
                pass

            # Apply continuous DC read bias once and keep it on during all chunks.
            if common_ch is not None:
                self.force_voltage(common_ch, 0.0, p.Icomp_read_A)
            self.force_voltage(force_ch, p.Vread_V, p.Icomp_read_A)
            if p.measure_delay_s > 0:
                time.sleep(max(0.0, p.measure_delay_s))

            while completed < n_total:
                n_chunk = min(chunk_size, n_total - completed)
                df_chunk = self._sampling_rt_chunk_continuous_vread(
                    force_ch, common_ch, p, n_chunk, completed
                )
                all_chunks.append(df_chunk)
                completed += len(df_chunk)
                if publish_chunk is not None:
                    accumulated = pd.concat(all_chunks, ignore_index=True) if all_chunks else pd.DataFrame()
                    publish_chunk(accumulated, completed, n_total)
                if len(df_chunk) < n_chunk:
                    raise RuntimeError(
                        f"B1500 sampling returned only {len(df_chunk)} of {n_chunk} requested samples."
                    )

            return pd.concat(all_chunks, ignore_index=True) if all_chunks else pd.DataFrame()
        finally:
            try:
                self.force_explicit_zero(force_ch, common_ch, delay_s=max(0.002, p.hold_time_s))
            except Exception:
                pass
            if old_timeout is not None:
                try:
                    self.inst.timeout = old_timeout
                except Exception:
                    pass

    def sampling_rt_continuous_vread(self, force_ch: int, common_ch: Optional[int], p: Params) -> pd.DataFrame:
        """Compatibility wrapper: acquire all data as live chunks without publishing."""
        return self.sampling_rt_continuous_vread_live_chunks(force_ch, common_ch, p, None)

    def compliance_status(self) -> str:
        return self.query("LOP?")

    def channel_in_current_compliance(self, ch: int) -> bool:
        resp = self.compliance_status()
        codes = [x.strip() for x in resp.replace("LOP", "").split(",") if x.strip()]
        idx = ch - 1
        if idx < 0 or idx >= len(codes):
            return False
        return codes[idx] in {"12", "13"}

    def force_explicit_zero(self, force_ch: int, common_ch: Optional[int] = None, delay_s: Optional[float] = None) -> None:
        safe_icomp = max(abs(self.p.Icomp_read_A), min(abs(self.p.Icomp_form_A), abs(self.p.Icomp_set_A), abs(self.p.Icomp_reset_A)))
        if force_ch is not None:
            self.force_voltage(int(force_ch), 0.0, safe_icomp)
        if common_ch is not None:
            self.force_voltage(int(common_ch), 0.0, safe_icomp)
        time.sleep(self.p.hold_time_s if delay_s is None else delay_s)

    def ground_then_float_force(self, force_ch: int, delay_s: Optional[float] = None, icomp_A: Optional[float] = None) -> None:
        """Drive force_ch to 0 V briefly, then open only that channel switch.

        This is intended for the GUI "GND float" button.  It differs from
        force_explicit_zero(): after the zero-voltage settle time it sends
        CL <force_ch>, so the selected signal/force channel is no longer
        actively held at 0 V.  The common channel is intentionally untouched.
        """
        if force_ch is None:
            return
        safe_icomp = (
            abs(float(icomp_A))
            if icomp_A is not None
            else max(abs(self.p.Icomp_read_A), min(abs(self.p.Icomp_form_A), abs(self.p.Icomp_set_A), abs(self.p.Icomp_reset_A)))
        )
        ch = int(force_ch)
        self.force_voltage(ch, 0.0, safe_icomp)
        time.sleep(self.p.hold_time_s if delay_s is None else delay_s)
        self.write(f"CL {ch}")

    def disable(self, force_ch: int, common_ch: Optional[int] = None) -> None:
        channels = []
        if force_ch is not None:
            channels.append(int(force_ch))
        if common_ch is not None and int(common_ch) not in channels:
            channels.append(int(common_ch))
        if channels:
            self.write("CL " + ",".join(str(ch) for ch in channels))



def append_row(rows: List[dict], cycle: int, phase: str, point_index: int, v: float, i: float,
               icomp_A: float, compliance_hit: bool, measured: bool = True) -> None:
    rows.append({
        "cycle": cycle,
        "phase": phase,
        "point_index": point_index,
        "V_force": v,
        "I_meas": i,
        "I_abs": abs(i) if math.isfinite(i) else math.nan,
        "R_ohm": resistance_from_vi(v, i),
        "Icomp_A": icomp_A,
        "compliance_hit": int(compliance_hit),
        "measured": int(measured),
    })


def run_smu_ramp(b1500: B1500, force_ch: int, common_ch: Optional[int], p: Params, cycle: int, phase: str,
                 ramp: List[float], icomp_A: float, rows: List[dict], stop_on_compliance: bool,
                 fill_remaining_with_icomp: bool = True,
                 log: Optional[Callable[[str], None]] = None) -> Tuple[float, bool]:
    last_v = ramp[0] if ramp else 0.0
    compliance_hit = False
    if common_ch is not None:
        b1500.force_voltage(common_ch, 0.0, max(abs(p.Icomp_form_A), abs(p.Icomp_set_A), abs(p.Icomp_reset_A)))
    for idx, v in enumerate(ramp):
        b1500.force_voltage(force_ch, v, icomp_A)
        time.sleep(p.hold_time_s)
        time.sleep(p.measure_delay_s)
        i = b1500.measure_current(force_ch)
        hit = b1500.channel_in_current_compliance(force_ch) or (math.isfinite(i) and abs(i) >= abs(icomp_A))
        append_row(rows, cycle, phase, idx, v, i, icomp_A, hit, measured=True)
        last_v = v
        if hit:
            msg = f"{phase.upper()} compliance hit: cycle={cycle}, V={v:+.4f} V, I={i:+.4e} A, Icomp={icomp_A:.4e} A"
            log(msg) if log else print(msg)
            compliance_hit = True

            if fill_remaining_with_icomp:
                sign = 1.0 if i >= 0 else -1.0
                flat_i = sign * abs(icomp_A)
                # Fill the rest of the planned voltage points as compliance-current points.
                # They are intentionally saved/plotted like normal data points.
                for j in range(idx + 1, len(ramp)):
                    append_row(rows, cycle, phase, j, ramp[j], flat_i, icomp_A, True, measured=True)

            if stop_on_compliance:
                break
    return last_v, compliance_hit


def measure_read_state(b1500: B1500, force_ch: int, common_ch: Optional[int], p: Params, cycle: int, state: str,
                       rows: List[dict], log: Optional[Callable[[str], None]] = None) -> float:
    i = math.nan
    r = math.nan
    try:
        if common_ch is not None:
            b1500.force_voltage(common_ch, 0.0, p.Icomp_read_A)
        b1500.force_voltage(force_ch, p.Vread_V, p.Icomp_read_A)
        time.sleep(max(0.0, p.hold_time_s))
        time.sleep(max(0.0, p.measure_delay_s))
        i = b1500.measure_current(force_ch)
        r = resistance_from_vi(p.Vread_V, i)
        append_row(rows, cycle, state, 0, p.Vread_V, i, p.Icomp_read_A,
                   b1500.channel_in_current_compliance(force_ch), measured=True)
        msg = f"{state}: cycle={cycle}, Vread={p.Vread_V:+.4f} V, I={i:+.4e} A, R={r:.4e} Ω"
        log(msg) if log else print(msg)
        return r
    finally:
        # Always remove read bias immediately after the read-state measurement.
        b1500.force_explicit_zero(force_ch, common_ch, delay_s=max(0.002, p.hold_time_s))


def measurement_metadata_lines(p: Params, operation: str, force_ch, common_ch) -> List[str]:
    dt = time.strftime("%Y-%m-%d %H:%M:%S")
    return [
        f"# Operation: {operation}",
        f"# DateTime: {dt}",
        f"# Device ID: {p.device_id}",
        f"# VISA address: {p.address}",
        f"# Force channel HRSMU: {force_ch}",
        f"# Common channel HRSMU: {common_ch}",
        f"# Vread_V: {p.Vread_V}",
        f"# Icomp_read_A: {p.Icomp_read_A}",
        f"# V_form_stop: {p.V_form_stop}",
        f"# Vstep_form: {p.Vstep_form}",
        f"# Icomp_form_A: {p.Icomp_form_A}",
        f"# V_set_stop: {p.V_set_stop}",
        f"# Vstep_set: {p.Vstep_set}",
        f"# Icomp_set_A: {p.Icomp_set_A}",
        f"# V_reset_stop: {p.V_reset_stop}",
        f"# Vstep_reset: {p.Vstep_reset}",
        f"# Icomp_reset_A: {p.Icomp_reset_A}",
        f"# N_cycles: {p.N_cycles}",
        f"# hold_time_s: {p.hold_time_s}",
        f"# measure_delay_s: {p.measure_delay_s}",
        "# Note: Valid selected HRSMU channels are explicitly forced to 0 V after every operation/read; blank common channel is not driven.",
    ]


def save_vi_csv(path: Path, df: pd.DataFrame, p: Params, operation: str, force_ch, common_ch) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        for line in measurement_metadata_lines(p, operation, force_ch, common_ch):
            f.write(line + "\n")
        extracted = df.attrs.get("switching_voltages", {}) if hasattr(df, "attrs") else {}
        if extracted:
            if "Vform" in extracted:
                f.write(f"# Extracted Vform: {extracted['Vform']} V\n")
            if "Vset" in extracted:
                f.write(f"# Extracted Vset: {extracted['Vset']} V\n")
            if "Vreset" in extracted:
                f.write(f"# Extracted Vreset: {extracted['Vreset']} V\n")
            if "per_cycle" in extracted:
                for item in extracted["per_cycle"]:
                    f.write(
                        "# Extracted cycle "
                        f"{item.get('cycle')}: Vset={item.get('Vset')} V, "
                        f"Vreset={item.get('Vreset')} V\n"
                    )
        writer = csv.writer(f)
        if df.empty:
            writer.writerow(["V", "I"])
            return

        if operation.upper() in {"R_T", "RT"} or "time_s" in df.columns:
            writer.writerow(["time_s", "I_A", "R_ohm", "Vread"])
            for _, row in df.iterrows():
                vread = row.get("Vread", row.get("V_force", math.nan))
                writer.writerow([
                    row.get("time_s", math.nan),
                    row.get("I_meas", math.nan),
                    row.get("R_ohm", math.nan),
                    vread,
                ])
            return

        writer.writerow(["V", "I"])

        # Do not export Vread resistance-check points.
        # These points are kept in memory for plotting/labels, but not written to the V-I file.
        export_df = df.copy()
        if "phase" in export_df.columns:
            phase = export_df["phase"].astype(str).str.lower()
            is_read_state = phase.str.startswith("before_") | phase.str.startswith("after_")
            export_df = export_df[~is_read_state]

        for _, row in export_df.iterrows():
            writer.writerow([row.get("V_force", math.nan), row.get("I_meas", math.nan)])


def form_file_sort_key(path: Path) -> Tuple[int, str]:
    """
    Sort form files by their trailing sequential number.
    Examples:
        form.csv      -> 0
        form_001.csv  -> 1
        myform_12.csv -> 12
    Files without a trailing number are placed first.
    """
    m = re.search(r"(?:^|_)(\d+)$", path.stem)
    seq = int(m.group(1)) if m else 0
    return seq, path.name.lower()


def read_vi_file_for_merge(path: Path) -> pd.DataFrame:
    """
    Read a saved V-I CSV while ignoring metadata header lines beginning with '#'.
    Returns exactly columns V and I.
    """
    df = pd.read_csv(path, comment="#")
    if df.shape[1] < 2:
        raise ValueError(f"{path.name} does not contain at least two columns.")
    out = df.iloc[:, :2].copy()
    out.columns = ["V", "I"]
    return out



class MeasurementRunner:
    def __init__(
        self,
        p: Params,
        b1500: B1500,
        force_ch: int,
        common_ch: Optional[int],
        log: Callable[[str], None],
        publish: Callable[[str, dict], None],
        progress: Callable[[float, str], None],
    ):
        self.p = p
        self.b1500 = b1500
        self.force_ch = force_ch
        self.common_ch = common_ch
        self.log = log
        self.publish = publish
        self.progress = progress
        validate_hrsmu_voltage_limits(self.p)

    def _progress(self, value: float, text: str) -> None:
        self.progress(max(0.0, min(100.0, value)), text)

    def _connect(self) -> Tuple[B1500, int, int]:
        # Connection is owned by the GUI and kept open between operations.
        return self.b1500, self.force_ch, self.common_ch

    def run_rt(self) -> None:
        """Run R-t with B1500 MM10 sampling and publish chunks live.

        The B1500 internally times each chunk while HRSMU holds Vread
        continuously.  After every chunk, the accumulated in-memory dataframe is
        published for plotting.  The recorded time axis is pure measurement time
        (sample_index * interval), so Python/GPIB/plotting gaps between chunks
        are not included in time_s.
        """
        p = self.p
        t0 = time.perf_counter()
        b1500 = None
        force_ch = None
        common_ch = None
        latest_df = pd.DataFrame()
        try:
            self._progress(0, "R-t: setting up live B1500 sampling chunks")
            b1500, force_ch, common_ch = self._connect()
            every = max(1, int(p.rt_plot_every))
            self.log(
                f"R-t sampling chunks: continuous Vread={p.Vread_V:+.6g} V, "
                f"samples={p.rt_samples}, interval={p.rt_interval_s:g} s, chunk={every} samples"
            )

            def publish_chunk(df_accum: pd.DataFrame, completed: int, total: int) -> None:
                nonlocal latest_df
                latest_df = df_accum.copy()
                self.publish("rt_update", {
                    "operation": "R_T",
                    "df": latest_df,
                    "force_ch": force_ch,
                    "common_ch": common_ch,
                    "completed": int(completed),
                    "total": int(total),
                })
                self._progress(100.0 * int(completed) / max(1, int(total)), f"R-t: {completed}/{total} samples")

            df = b1500.sampling_rt_continuous_vread_live_chunks(
                force_ch, common_ch, p, publish_chunk=publish_chunk
            )
            latest_df = df.copy()

            self.publish("rt_complete", {
                "operation": "R_T",
                "df": latest_df,
                "force_ch": force_ch,
                "common_ch": common_ch,
                "elapsed": time.perf_counter() - t0,
            })
            self._progress(100, "R-t complete")
            self.log("R-t complete. Data are in memory. Press Save Data to write the file.")
        finally:
            if b1500 is not None and force_ch is not None:
                try:
                    b1500.force_explicit_zero(force_ch, common_ch)
                except Exception:
                    pass

    def run_single_form(self) -> None:
        p = self.p
        rows: List[dict] = []
        t0 = time.perf_counter()
        b1500 = None
        force_ch = None
        common_ch = None
        try:
            self._progress(0, "Connecting")
            b1500, force_ch, common_ch = self._connect()

            self._progress(10, "FORM: reading initial state")
            self.log("FORM: reading initial state")
            r_before = measure_read_state(b1500, force_ch, common_ch, p, 1, "before_form", rows, self.log)

            self._progress(20, "FORM: ramp up")
            self.log("FORM: ramp up")
            form_ramp = build_ramp_values(0.0, p.V_form_stop, p.Vstep_form)
            last_v, _ = run_smu_ramp(
                b1500, force_ch, common_ch, p, 1, "form", form_ramp, p.Icomp_form_A,
                rows, True, True, self.log
            )

            self._progress(65, "FORM: ramp down")
            self.log("FORM: ramp down")
            if last_v != 0.0:
                form_return = build_ramp_values(last_v, 0.0, p.Vstep_form)[1:]
                run_smu_ramp(
                    b1500, force_ch, common_ch, p, 1, "form_return", form_return, p.Icomp_form_A,
                    rows, False, False, self.log
                )

            b1500.force_explicit_zero(force_ch, common_ch)
            self._progress(90, "FORM: reading final state")
            self.log("FORM: reading final state")
            r_after = measure_read_state(b1500, force_ch, common_ch, p, 1, "after_form", rows, self.log)

            df = add_extraction_attrs(pd.DataFrame(rows), "FORM", self.log)
            self.publish("plot_single", {
                "operation": "FORM",
                "df": df,
                "r_before": r_before,
                "r_after": r_after,
                "force_ch": force_ch,
                "common_ch": common_ch,
                "elapsed": time.perf_counter() - t0,
            })
            self._progress(100, "FORM complete")
            self.log("FORM complete. Data are in memory. Press Save Data to write the file.")

        finally:
            if b1500 is not None and force_ch is not None:
                try:
                    b1500.force_explicit_zero(force_ch, common_ch)
                except Exception:
                    pass

    def run_single_set(self) -> None:
        p = self.p
        rows: List[dict] = []
        t0 = time.perf_counter()
        b1500 = None
        force_ch = None
        common_ch = None
        try:
            self._progress(0, "Connecting")
            b1500, force_ch, common_ch = self._connect()
            self._progress(10, "SET: reading initial state")
            self.log("SET: reading initial state")
            r_before = measure_read_state(b1500, force_ch, common_ch, p, 1, "before_set", rows, self.log)
            self._progress(20, "SET: ramp up")
            self.log("SET: ramp up")
            set_ramp = build_ramp_values(0.0, p.V_set_stop, p.Vstep_set)
            last_v, _ = run_smu_ramp(b1500, force_ch, common_ch, p, 1, "set", set_ramp, p.Icomp_set_A,
                                      rows, True, True, self.log)
            self._progress(65, "SET: ramp down")
            self.log("SET: ramp down")
            if last_v != 0.0:
                set_return = build_ramp_values(last_v, 0.0, p.Vstep_set)[1:]
                run_smu_ramp(b1500, force_ch, common_ch, p, 1, "set_return", set_return, p.Icomp_set_A,
                             rows, False, False, self.log)
            b1500.force_explicit_zero(force_ch, common_ch)
            self._progress(90, "SET: reading final state")
            self.log("SET: reading final state")
            r_after = measure_read_state(b1500, force_ch, common_ch, p, 1, "after_set", rows, self.log)
            df = add_extraction_attrs(pd.DataFrame(rows), "SET", self.log)
            self.publish("plot_single", {"operation": "SET", "df": df, "r_before": r_before,
                                         "r_after": r_after, "force_ch": force_ch, "common_ch": common_ch,
                                         "elapsed": time.perf_counter() - t0})
            self._progress(100, "SET complete")
            self.log("SET complete. Data are in memory. Press Save Data to write the file.")
        finally:
            if b1500 is not None and force_ch is not None:
                try:
                    b1500.force_explicit_zero(force_ch, common_ch)
                except Exception:
                    pass

    def run_single_reset(self) -> None:
        p = self.p
        rows: List[dict] = []
        t0 = time.perf_counter()
        b1500 = None
        force_ch = None
        common_ch = None
        try:
            self._progress(0, "Connecting")
            b1500, force_ch, common_ch = self._connect()
            self._progress(10, "RESET: reading initial state")
            self.log("RESET: reading initial state")
            r_before = measure_read_state(b1500, force_ch, common_ch, p, 1, "before_reset", rows, self.log)
            self._progress(20, "RESET: ramp up")
            self.log("RESET: ramp up")
            reset_ramp = build_ramp_values(0.0, p.V_reset_stop, p.Vstep_reset)
            last_v, _ = run_smu_ramp(b1500, force_ch, common_ch, p, 1, "reset", reset_ramp, p.Icomp_reset_A,
                                      rows, True, True, self.log)
            self._progress(65, "RESET: ramp down")
            self.log("RESET: ramp down")
            if last_v != 0.0:
                reset_return = build_ramp_values(last_v, 0.0, p.Vstep_reset)[1:]
                run_smu_ramp(b1500, force_ch, common_ch, p, 1, "reset_return", reset_return, p.Icomp_reset_A,
                             rows, False, False, self.log)
            b1500.force_explicit_zero(force_ch, common_ch)
            self._progress(90, "RESET: reading final state")
            self.log("RESET: reading final state")
            r_after = measure_read_state(b1500, force_ch, common_ch, p, 1, "after_reset", rows, self.log)
            df = add_extraction_attrs(pd.DataFrame(rows), "RESET", self.log)
            self.publish("plot_single", {"operation": "RESET", "df": df, "r_before": r_before,
                                         "r_after": r_after, "force_ch": force_ch, "common_ch": common_ch,
                                         "elapsed": time.perf_counter() - t0})
            self._progress(100, "RESET complete")
            self.log("RESET complete. Data are in memory. Press Save Data to write the file.")
        finally:
            if b1500 is not None and force_ch is not None:
                try:
                    b1500.force_explicit_zero(force_ch, common_ch)
                except Exception:
                    pass

    def run_set_reset_cycling(self) -> None:
        p = self.p
        rows: List[dict] = []
        t0 = time.perf_counter()
        b1500 = None
        force_ch = None
        common_ch = None
        try:
            self._progress(0, "Connecting")
            b1500, force_ch, common_ch = self._connect()
            set_ramp = build_ramp_values(0.0, p.V_set_stop, p.Vstep_set)
            reset_ramp = build_ramp_values(0.0, p.V_reset_stop, p.Vstep_reset)
            for cycle in range(1, p.N_cycles + 1):
                self._progress(100.0 * (cycle - 1) / p.N_cycles, f"Cycle {cycle}/{p.N_cycles}")
                self.publish("cycle_status", {"cycle": cycle, "total": p.N_cycles})
                self.log(f"Cycle {cycle}/{p.N_cycles}: SET ramp up")
                last_v, _ = run_smu_ramp(b1500, force_ch, common_ch, p, cycle, "set", set_ramp, p.Icomp_set_A,
                                          rows, True, True, self.log)
                self.log(f"Cycle {cycle}/{p.N_cycles}: SET ramp down")
                if last_v != 0.0:
                    set_return = build_ramp_values(last_v, 0.0, p.Vstep_set)[1:]
                    run_smu_ramp(b1500, force_ch, common_ch, p, cycle, "set_return", set_return, p.Icomp_set_A,
                                 rows, False, False, self.log)
                b1500.force_explicit_zero(force_ch, common_ch)
                self.log(f"Cycle {cycle}/{p.N_cycles}: after SET read")
                measure_read_state(b1500, force_ch, common_ch, p, cycle, "after_set", rows, self.log)

                self.log(f"Cycle {cycle}/{p.N_cycles}: RESET ramp up")
                last_v, _ = run_smu_ramp(b1500, force_ch, common_ch, p, cycle, "reset", reset_ramp, p.Icomp_reset_A,
                                          rows, True, True, self.log)
                self.log(f"Cycle {cycle}/{p.N_cycles}: RESET ramp down")
                if last_v != 0.0:
                    reset_return = build_ramp_values(last_v, 0.0, p.Vstep_reset)[1:]
                    run_smu_ramp(b1500, force_ch, common_ch, p, cycle, "reset_return", reset_return, p.Icomp_reset_A,
                                 rows, False, False, self.log)
                b1500.force_explicit_zero(force_ch, common_ch)
                self.log(f"Cycle {cycle}/{p.N_cycles}: after RESET read")
                measure_read_state(b1500, force_ch, common_ch, p, cycle, "after_reset", rows, self.log)

                self._progress(100.0 * cycle / p.N_cycles, f"Completed cycle {cycle}/{p.N_cycles}")
                df = add_extraction_attrs(pd.DataFrame(rows), "SET_RESET_CYCLES", self.log)
                self.publish("plot_cycle", {"cycle": cycle, "df": df,
                                            "force_ch": force_ch, "common_ch": common_ch,
                                            "elapsed": time.perf_counter() - t0})
            df = add_extraction_attrs(pd.DataFrame(rows), "SET_RESET_CYCLES", None)
            self.publish("measurement_complete", {"operation": "SET_RESET_CYCLES", "df": df,
                                                  "force_ch": force_ch, "common_ch": common_ch,
                                                  "elapsed": time.perf_counter() - t0})
            self.log("Cycling complete. Data are in memory. Press Save Data to write the file.")
        finally:
            if b1500 is not None and force_ch is not None:
                try:
                    b1500.force_explicit_zero(force_ch, common_ch)
                except Exception:
                    pass


