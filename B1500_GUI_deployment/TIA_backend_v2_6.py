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

import math
import re
import time
from dataclasses import dataclass
from typing import Iterable, List, Optional, Tuple

import pyvisa


def parse_first_float(text: str) -> float:
    matches = re.findall(r"[-+]?\d+(?:\.\d*)?(?:[Ee][-+]?\d+)?", text or "")
    if not matches:
        return math.nan
    return float(matches[-1])


def parse_all_floats(text: str) -> List[float]:
    out: List[float] = []
    for token in re.findall(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][-+]?\d+)?", text or ""):
        try:
            out.append(float(token))
        except Exception:
            pass
    return out


# HRSMU voltage measurement range codes from B1500 Programming Guide Table 4-2.
# For HRSMU, 0.2 V ranges are NOT supported.
HRSMU_VOLTAGE_RANGE_AUTO = 0
HRSMU_VOLTAGE_RANGE_AUTO_LIMITED = HRSMU_VOLTAGE_RANGE_AUTO  # compatibility alias

# Human-readable labels used by the GUI -> B1500 range code.
# Positive codes are limited-auto lower limits; negative codes are fixed ranges.
HRSMU_VOLTAGE_RANGE_OPTIONS = {
    "Auto ranging": 0,
    "0.5 V limited auto": 5,
    "2 V limited auto": 20,
    "5 V limited auto": 50,
    "20 V limited auto": 200,
    "40 V limited auto": 400,
    "100 V limited auto": 1000,
    "Fixed ±0.5 V": -5,
    "Fixed ±2 V": -20,
    "Fixed ±5 V": -50,
    "Fixed ±20 V": -200,
    "Fixed ±40 V": -400,
    "Fixed ±100 V": -1000,
}
HRSMU_VOLTAGE_RANGE_LABELS = list(HRSMU_VOLTAGE_RANGE_OPTIONS.keys())


def hrsmu_voltage_range_code_from_label(label: str) -> int:
    """Return B1500 HRSMU voltage-measurement range code for a GUI label."""
    text = (label or "").strip()
    if not text:
        return HRSMU_VOLTAGE_RANGE_AUTO
    if text in HRSMU_VOLTAGE_RANGE_OPTIONS:
        return int(HRSMU_VOLTAGE_RANGE_OPTIONS[text])
    # Allow a raw integer only as a last-resort advanced/manual fallback.
    try:
        return int(float(text))
    except Exception as exc:
        raise ValueError(f"Unknown HRSMU voltage range selection: {label!r}") from exc


def hrsmu_voltage_range_label_from_code(code: int) -> str:
    """Return a readable label for a B1500 HRSMU voltage range code."""
    ci = int(code)
    for label, val in HRSMU_VOLTAGE_RANGE_OPTIONS.items():
        if int(val) == ci:
            return label
    return f"range code {ci}"



@dataclass
class TIAParams:
    address: str = "GPIB0::17::INSTR"
    p0_channel: int = 5
    out_channel: int = 3
    ls1_channel: int = 4
    p0_voltage_V: float = 0.0
    hi_voltage_V: float = 2.0
    lo_voltage_V: float = 0.0
    icomp_A: float = 1e-3
    settle_s: float = 0.01

    # Kept as compatibility aliases for older UI code/backends.
    @property
    def on_voltage_V(self) -> float:
        return self.hi_voltage_V

    @property
    def off_voltage_V(self) -> float:
        return self.lo_voltage_V


class TIABackend:
    """Small B1500 HRSMU helper for the TIA tab.

    Channel roles:
      - P0: HRSMU force a constant DC voltage, updated by refresh/GND.
      - OUT: HRSMU voltage monitor channel.
      - L(S1): HRSMU force either HI/program voltage or LO/loop voltage.
    """

    def __init__(self, params: TIAParams):
        self.params = params
        self.rm = None
        self.inst = None
        self.p0_applied_voltage_V: Optional[float] = None
        self.ls1_applied_voltage_V: Optional[float] = None
        self.ls1_state: Optional[str] = None

    def open(self) -> None:
        if self.inst is not None:
            return
        self.rm = pyvisa.ResourceManager()
        self.inst = self.rm.open_resource(self.params.address)
        self.inst.timeout = 30_000
        self.inst.write_termination = "\n"
        self.inst.read_termination = "\n"
        self.write("FMT 1,1")
        self.write("AIT 1,1")
        self.connect_channels()

    def close(self) -> None:
        try:
            if self.inst is not None:
                self.inst.close()
        finally:
            self.inst = None
            if self.rm is not None:
                self.rm.close()
                self.rm = None

    def write(self, cmd: str) -> None:
        if self.inst is None:
            raise RuntimeError("TIA backend is not open")
        self.inst.write(cmd)

    def query(self, cmd: str) -> str:
        if self.inst is None:
            raise RuntimeError("TIA backend is not open")
        return self.inst.query(cmd).strip()

    def _channels(self) -> list[int]:
        channels: list[int] = []
        for ch in (self.params.p0_channel, self.params.out_channel, self.params.ls1_channel):
            try:
                ci = int(ch)
            except Exception:
                continue
            if ci not in channels:
                channels.append(ci)
        return channels

    def connect_channels(self) -> None:
        channels = self._channels()
        if channels:
            self.write("CN " + ",".join(str(ch) for ch in channels))

    def disconnect_channels(self) -> None:
        channels = self._channels()
        try:
            if channels:
                self.write("CL " + ",".join(str(ch) for ch in channels))
        except Exception:
            pass

    def force_voltage(self, channel: int, voltage_V: float, icomp_A: Optional[float] = None) -> None:
        icomp = abs(float(self.params.icomp_A if icomp_A is None else icomp_A))
        self.write(f"DV {int(channel)},0,{float(voltage_V):.12g},{icomp:.12g},0")

    def force_current_zero(self, channel: int, v_compliance_V: float) -> None:
        self.write(f"DI {int(channel)},0,0,{abs(float(v_compliance_V)):.12g}")

    def set_p0_voltage(self, voltage_V: float) -> float:
        self.force_voltage(self.params.p0_channel, voltage_V)
        time.sleep(max(0.0, self.params.settle_s))
        self.p0_applied_voltage_V = float(voltage_V)
        return self.p0_applied_voltage_V

    def ground_p0(self) -> float:
        return self.set_p0_voltage(0.0)

    def set_ls1_voltage(self, voltage_V: float, state: str) -> float:
        self.force_voltage(self.params.ls1_channel, voltage_V)
        time.sleep(max(0.0, self.params.settle_s))
        self.ls1_applied_voltage_V = float(voltage_V)
        self.ls1_state = state
        return self.ls1_applied_voltage_V

    def set_ls1_hi(self) -> float:
        return self.set_ls1_voltage(self.params.hi_voltage_V, "HI")

    def set_ls1_lo(self) -> float:
        return self.set_ls1_voltage(self.params.lo_voltage_V, "LO")

    # Compatibility aliases for older UI code.
    def set_ls1_on(self) -> float:
        return self.set_ls1_hi()

    def set_ls1_off(self) -> float:
        return self.set_ls1_lo()

    def measure_out_voltage(self, voltage_range_code: int = 0, v_compliance_V: float = 10.0) -> float:
        """One passive-ish HRSMU OUT voltage spot read.

        OUT is configured as a 0 A current source with voltage compliance, then
        voltage is measured. This is closer to a high-impedance monitor than
        forcing 0 V, but it is still an SMU output path, not an ideal DMM input.
        """
        ch = int(self.params.out_channel)
        self.force_current_zero(ch, v_compliance_V)
        time.sleep(max(0.0, self.params.settle_s))
        return parse_first_float(self.query(f"TV {ch},{int(voltage_range_code)}"))

    def zero_all(self, channels: Optional[Iterable[int]] = None) -> None:
        # Zero P0 and L(S1). For OUT, use 0 A monitor mode rather than forcing 0 V.
        selected = list(channels) if channels is not None else [self.params.p0_channel, self.params.ls1_channel]
        for ch in selected:
            try:
                self.force_voltage(int(ch), 0.0)
            except Exception:
                pass
        try:
            self.force_current_zero(int(self.params.out_channel), 10.0)
        except Exception:
            pass
        time.sleep(max(0.0, self.params.settle_s))
        self.p0_applied_voltage_V = 0.0
        self.ls1_applied_voltage_V = 0.0
        self.ls1_state = None


@dataclass
class HRSMUVoltageMonitorParams:
    address: str = "GPIB0::17::INSTR"
    out_channel: int = 3
    v_compliance_V: float = 10.0
    # B1500 HRSMU voltage measurement range code.
    # 0 = auto ranging; positive values = limited-auto lower limits;
    # negative values = fixed ranges. Supported HRSMU labels are in
    # HRSMU_VOLTAGE_RANGE_OPTIONS above.
    voltage_range_code: int = HRSMU_VOLTAGE_RANGE_AUTO
    settle_s: float = 0.0
    # ADC selector used by AAD/AIT:
    #   0 = Fast
    #   1 = High resolution, medium/default
    #   2 = High resolution, slow
    integration_adc: int = 1
    integration_time: float = 1.0


class HRSMUVoltageMonitor:
    """HRSMU OUT voltage monitor.

    The OUT channel is connected and configured as a 0 A current source with
    voltage compliance. Voltage is then read with TTV/TV or MM10 sampling.
    """

    def __init__(self, params: HRSMUVoltageMonitorParams):
        self.params = params
        self.rm = None
        self.inst = None

    def open(self) -> None:
        if self.inst is not None:
            return
        self.rm = pyvisa.ResourceManager()
        self.inst = self.rm.open_resource(self.params.address)
        self.inst.timeout = 30_000
        self.inst.write_termination = "\n"
        self.inst.read_termination = "\n"
        self.write("FMT 1,1")
        try:
            self.write("TSC 1")
            self.write("TSR")
        except Exception:
            pass
        self._apply_adc_settings()
        self.write(f"CN {int(self.params.out_channel)}")
        self.force_zero_current()
        if self.params.settle_s > 0:
            time.sleep(max(0.0, self.params.settle_s))

    def close(self, disconnect: bool = True) -> None:
        try:
            if self.inst is not None and disconnect:
                try:
                    self.write(f"CL {int(self.params.out_channel)}")
                except Exception:
                    pass
        finally:
            try:
                if self.inst is not None:
                    self.inst.close()
            finally:
                self.inst = None
                if self.rm is not None:
                    self.rm.close()
                    self.rm = None

    def write(self, cmd: str) -> None:
        if self.inst is None:
            raise RuntimeError("HRSMUVoltageMonitor is not open")
        self.inst.write(cmd)

    def query(self, cmd: str) -> str:
        if self.inst is None:
            raise RuntimeError("HRSMUVoltageMonitor is not open")
        return self.inst.query(cmd).strip()

    @staticmethod
    def adc_label(adc_type: int) -> str:
        adc = int(adc_type)
        if adc == 0:
            return "Fast (0)"
        if adc == 2:
            return "High res. slow (2)"
        return "High res. medium (1)"

    @staticmethod
    def default_integration_time_for_adc(adc_type: int) -> float:
        """Internal integration setting used when the GUI exposes only ADC type.

        The GUI no longer asks the user for raw AIT values.  Keep the numeric
        setting conservative and let the ADC selection primarily define the
        speed/noise trade-off.
        """
        adc = int(adc_type)
        if adc == 0:
            return 1.0
        if adc == 2:
            return 1.0
        return 1.0

    def _apply_adc_settings(self) -> None:
        ch = int(self.params.out_channel)
        adc = int(self.params.integration_adc)
        try:
            self.write(f"AAD {ch},{adc}")
        except Exception:
            pass
        try:
            self.write(f"AIT {adc},{float(self.params.integration_time):.12g}")
        except Exception:
            pass

    def force_zero_current(self) -> None:
        self.write(f"DI {int(self.params.out_channel)},0,0,{abs(float(self.params.v_compliance_V)):.12g}")

    def read_ttv(self) -> Tuple[float, float]:
        """Return (timestamp_s, voltage_V) from TTV if available."""
        ch = int(self.params.out_channel)
        rng = int(self.params.voltage_range_code)
        self.force_zero_current()
        raw = self.query(f"TTV {ch},{rng}")
        nums = parse_all_floats(raw)
        if len(nums) >= 2:
            return float(nums[-2]), float(nums[-1])
        if len(nums) == 1:
            return math.nan, float(nums[-1])
        return math.nan, math.nan

    def read_tv(self) -> float:
        ch = int(self.params.out_channel)
        rng = int(self.params.voltage_range_code)
        self.force_zero_current()
        return parse_first_float(self.query(f"TV {ch},{rng}"))

    def mm10_sample_voltage(self, duration_s: float, sample_interval_s: float) -> Tuple[List[float], List[float]]:
        """Acquire one finite MM10 voltage sampling chunk.

        The channel remains in 0 A current-force mode with voltage compliance.
        The returned time axis is parsed from the instrument if possible;
        otherwise nominal k*sample_interval_s is used.
        """
        duration_s = max(0.0, float(duration_s))
        interval = max(1e-4, float(sample_interval_s))
        n_samples = max(1, int(math.floor(duration_s / interval)) + 1)
        ch = int(self.params.out_channel)
        rng = int(self.params.voltage_range_code)

        old_timeout = getattr(self.inst, "timeout", None)
        try:
            if self.inst is not None:
                self.inst.timeout = int(max(30000, min(2_147_000_000, (duration_s + 10.0) * 1000)))
            self.write("FMT 1,1")
            try:
                self.write("TSC 1")
                self.write("TSR")
            except Exception:
                pass
            self._apply_adc_settings()
            self.write(f"RV {ch},{rng}")
            self.write(f"CMM {ch},2")
            self.write(f"MM 10,{ch}")
            self.write("ML 1")
            try:
                self.write("MSC 1,0")
            except Exception:
                pass
            self.force_zero_current()
            self.write(f"MT 0,{interval:.12g},{n_samples},0")
            raw = self.query("XE")
        finally:
            if old_timeout is not None and self.inst is not None:
                try:
                    self.inst.timeout = old_timeout
                except Exception:
                    pass

        nums = parse_all_floats(raw)
        if not nums:
            return [], []

        # Accept index,time,voltage triples.
        if len(nums) >= 3 * min(n_samples, 2):
            triples = nums[: 3 * min(n_samples, len(nums) // 3)]
            maybe_idx = triples[0::3]
            maybe_t = triples[1::3]
            maybe_v = triples[2::3]
            idx_like = sum(
                1 for val in maybe_idx[: min(10, len(maybe_idx))]
                if math.isfinite(val) and abs(val - round(val)) < 1e-9
            )
            if idx_like >= max(1, min(3, len(maybe_idx))):
                n = min(n_samples, len(maybe_t), len(maybe_v))
                return [float(x) for x in maybe_t[:n]], [float(x) for x in maybe_v[:n]]

        # Accept time,voltage pairs.
        if len(nums) >= 2 * min(n_samples, 2):
            pairs = nums[: 2 * min(n_samples, len(nums) // 2)]
            maybe_t = pairs[0::2]
            maybe_v = pairs[1::2]
            monotonic_t = all(maybe_t[k] >= maybe_t[k - 1] for k in range(1, min(10, len(maybe_t))))
            if monotonic_t:
                n = min(n_samples, len(maybe_t), len(maybe_v))
                return [float(x) for x in maybe_t[:n]], [float(x) for x in maybe_v[:n]]

        # Fallback: voltage-only values.
        vals = [float(x) for x in nums[:n_samples]]
        return [idx * interval for idx in range(len(vals))], vals


@dataclass
class HRSMUSquareWaveParams:
    """Parameters for a software-timed HRSMU square-wave output.

    This is NOT a hardware-timed waveform generator.  The timing is produced by
    repeated B1500 DV commands from Python, so it is suitable for slow TIA tests
    but not for precise high-speed pulse generation.
    """
    address: str = "GPIB0::17::INSTR"
    p0_channel: int = 5
    high_voltage_V: float = 1.0
    low_voltage_V: float = 0.0
    width_s: float = 0.5
    icomp_A: float = 1e-3
    start_high: bool = True
    return_to_zero_on_stop: bool = True


class HRSMUSquareWaveRunner:
    """Software-timed HRSMU square-wave helper for the TIA P0 channel.

    A separate PyVISA session is opened for the square-wave output.  The caller
    may pass a command_lock; the runner takes the lock only while writing each
    DV command so another HRSMU monitor thread can interleave OUT reads between
    square-wave state changes.
    """

    def __init__(self, params: HRSMUSquareWaveParams):
        self.params = params
        self.rm = None
        self.inst = None

    def open(self) -> None:
        if self.inst is not None:
            return
        self.rm = pyvisa.ResourceManager()
        self.inst = self.rm.open_resource(self.params.address)
        self.inst.timeout = 30_000
        self.inst.write_termination = "\n"
        self.inst.read_termination = "\n"
        self.write("FMT 1,1")
        self.write(f"CN {int(self.params.p0_channel)}")

    def close(self) -> None:
        try:
            if self.inst is not None:
                self.inst.close()
        finally:
            self.inst = None
            if self.rm is not None:
                self.rm.close()
                self.rm = None

    def write(self, cmd: str) -> None:
        if self.inst is None:
            raise RuntimeError("HRSMUSquareWaveRunner is not open")
        self.inst.write(cmd)

    def force_voltage(self, voltage_V: float) -> None:
        ch = int(self.params.p0_channel)
        icomp = abs(float(self.params.icomp_A))
        self.write(f"DV {ch},0,{float(voltage_V):.12g},{icomp:.12g},0")

    @staticmethod
    def _sleep_interruptible(stop_event, duration_s: float) -> None:
        end = time.perf_counter() + max(0.0, float(duration_s))
        while time.perf_counter() < end:
            if stop_event is not None and stop_event.is_set():
                return
            time.sleep(min(0.02, max(0.0, end - time.perf_counter())))

    def run_until_stopped(self, stop_event, command_lock=None, log_callback=None) -> None:
        width = max(0.0, float(self.params.width_s))
        if width <= 0:
            raise ValueError("Square-wave width must be > 0 s.")
        high = float(self.params.high_voltage_V)
        low = float(self.params.low_voltage_V)
        state_high = bool(self.params.start_high)

        def locked_force(v: float) -> None:
            if command_lock is None:
                self.force_voltage(v)
            else:
                with command_lock:
                    self.force_voltage(v)

        self.open()
        try:
            if log_callback is not None:
                try:
                    log_callback(
                        f"HRSMU P0 square wave started on channel {self.params.p0_channel}: "
                        f"high={high:+.6g} V, low={low:+.6g} V, width={width:g} s."
                    )
                except Exception:
                    pass
            while stop_event is None or not stop_event.is_set():
                v = high if state_high else low
                locked_force(v)
                self._sleep_interruptible(stop_event, width)
                state_high = not state_high
            # Stop request: leave channel in a safe deterministic state.
            final_v = 0.0 if bool(self.params.return_to_zero_on_stop) else low
            locked_force(final_v)
            if log_callback is not None:
                try:
                    log_callback(f"HRSMU P0 square wave stopped; channel {self.params.p0_channel} set to {final_v:+.6g} V.")
                except Exception:
                    pass
        finally:
            self.close()

