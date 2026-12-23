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

import copy
import csv
import json
import math
import queue
import re
import threading
import time
import traceback
from pathlib import Path
from typing import Callable, List, Optional, Tuple

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import tkinter as tk
from mpl_toolkits.axes_grid1.inset_locator import inset_axes
from tkinter import filedialog, messagebox, ttk

import importlib
import pyvisa

from HRSMU_backend_v4_3 import (
    B1500,
    MeasurementRunner,
    Params,
    add_extraction_attrs,
    detect_first_two_hrsmus,
    ensure_suffix,
    extract_from_df,
    format_ohms,
    form_file_sort_key,
    read_vi_file_for_merge,
    resistance_from_vi,
    save_vi_csv,
    unique_path,
)


wgfmu_backend = importlib.import_module("WGFMU_backend_v4_2")
debug_backend = importlib.import_module("WGFMU_debug_backend_v1_5")
endurance_backend = importlib.import_module("WGFMU_endurance_backend_v1_5")
tia_backend = importlib.import_module("TIA_backend_v2_6")


class PlotManager:
    def __init__(self, get_plot_mode: Callable[[], str]) -> None:
        self.iv_fig = None
        self.iv_ax = None
        self.r_fig = None
        self.r_ax = None
        self.single_fig = None
        self.single_ax = None
        self.rt_fig = None
        self.rt_ax = None
        self.wgfmu_fig = None
        self.wgfmu_axes = None
        self.wgfmu_rt_fig = None
        self.wgfmu_rt_ax = None
        self.wgfmu_endurance_fig = None
        self.wgfmu_endurance_axes = None
        self.get_plot_mode = get_plot_mode
        plt.ion()

    def active_figures(self) -> List[Tuple[str, plt.Figure]]:
        figs: List[Tuple[str, plt.Figure]] = []
        if self.iv_fig is not None and plt.fignum_exists(self.iv_fig.number):
            figs.append(("iv_cycles", self.iv_fig))
        if self.r_fig is not None and plt.fignum_exists(self.r_fig.number):
            figs.append(("read_resistance", self.r_fig))
        if self.single_fig is not None and plt.fignum_exists(self.single_fig.number):
            figs.append(("single_operation", self.single_fig))
        if self.rt_fig is not None and plt.fignum_exists(self.rt_fig.number):
            figs.append(("rt_resistance", self.rt_fig))
        if self.wgfmu_fig is not None and plt.fignum_exists(self.wgfmu_fig.number):
            figs.append(("wgfmu_targeting", self.wgfmu_fig))
        if self.wgfmu_rt_fig is not None and plt.fignum_exists(self.wgfmu_rt_fig.number):
            figs.append(("wgfmu_post_target_rt", self.wgfmu_rt_fig))
        if self.wgfmu_endurance_fig is not None and plt.fignum_exists(self.wgfmu_endurance_fig.number):
            figs.append(("wgfmu_endurance", self.wgfmu_endurance_fig))
        return figs

    def _style(self) -> Tuple[str, str]:
        mode = self.get_plot_mode()
        if mode == "points":
            return ".", "None"
        if mode == "line":
            return "None", "-"
        return ".", "-"

    def _plot_iv_lines(self, ax, df: pd.DataFrame, add_linear_inset: bool = False) -> None:
        phase_colors = {
            "form": "tab:olive", "form_return": "tab:brown",
            "set": "tab:blue", "set_return": "tab:cyan", "reset": "tab:red", "reset_return": "tab:orange",
            "after_form": "tab:pink", "before_form": "tab:gray",
            "after_set": "tab:green", "after_reset": "tab:purple", "before_set": "tab:gray", "before_reset": "tab:gray",
        }
        marker, linestyle = self._style()
        plot_df = df[np.isfinite(df["V_force"]) & np.isfinite(df["I_abs"]) & (df["I_abs"] > 0)].copy()
        used_labels = set()
        for phase in ["form", "form_return", "set", "set_return", "reset", "reset_return"]:
            g = plot_df[plot_df["phase"] == phase]
            if not g.empty:
                # Plot each cycle separately so lines do not connect between cycles.
                groups = g.groupby("cycle") if "cycle" in g.columns else [(None, g)]
                for _cycle, cg in groups:
                    cg = cg.sort_values("point_index") if "point_index" in cg.columns else cg
                    label = phase if phase not in used_labels else None
                    ax.semilogy(
                        cg["V_force"],
                        cg["I_abs"],
                        marker=marker,
                        linestyle=linestyle,
                        color=phase_colors[phase],
                        label=label,
                    )
                    used_labels.add(phase)
        # Read-resistance points are intentionally not plotted on I-V figures.
        ax.set_xlabel("Voltage (V)")
        ax.set_ylabel("|Current| (A)")
        ax.grid(True, which="both")
        ax.legend()
        if add_linear_inset and not plot_df.empty:
            axins = inset_axes(ax, width="42%", height="42%", loc="lower right")
            for phase in ["form", "form_return", "set", "set_return", "reset", "reset_return"]:
                g = plot_df[(plot_df["phase"] == phase) & (plot_df["measured"] == 1)]
                if not g.empty:
                    axins.plot(g["V_force"], g["I_abs"], marker=marker, linestyle=linestyle, color=phase_colors[phase])
            axins.set_xlabel("V", fontsize=8)
            axins.set_ylabel("|I|", fontsize=8)
            axins.set_title("linear I-V", fontsize=8)
            axins.tick_params(axis="both", labelsize=7)
            axins.grid(True)

    def _add_switching_marker(self, ax, value: float, label: str, color: str, y: float = 0.90) -> None:
        """Draw a dashed vertical switching-voltage marker with an annotation."""
        if value is None or not math.isfinite(float(value)):
            return
        value = float(value)
        ax.axvline(value, linestyle="--", linewidth=1.4, color=color, label=label)
        ax.text(
            value,
            y,
            f" {label} = {value:.3g} V",
            transform=ax.get_xaxis_transform(),
            rotation=90,
            va="top",
            ha="left",
            color=color,
            bbox=dict(boxstyle="round,pad=0.18", facecolor="white", alpha=0.80, edgecolor="none"),
        )

    def _add_single_operation_marker(self, ax, operation: str, df: pd.DataFrame) -> None:
        operation_u = operation.upper()
        extracted = df.attrs.get("switching_voltages", {}) if hasattr(df, "attrs") else {}
        if operation_u == "FORM":
            value = extracted.get("Vform", extract_from_df(df, "form"))
            self._add_switching_marker(ax, value, "Vform", "tab:olive")
        elif operation_u == "SET":
            value = extracted.get("Vset", extract_from_df(df, "set"))
            self._add_switching_marker(ax, value, "Vset", "tab:blue")
        elif operation_u == "RESET":
            value = extracted.get("Vreset", extract_from_df(df, "reset"))
            self._add_switching_marker(ax, value, "Vreset", "tab:red")
        ax.legend()

    def _add_latest_cycle_markers(self, ax, df: pd.DataFrame, cycle: int) -> None:
        extracted = df.attrs.get("switching_voltages", {}) if hasattr(df, "attrs") else {}
        per_cycle = extracted.get("per_cycle", []) if isinstance(extracted, dict) else []
        row = None
        for item in per_cycle:
            if int(item.get("cycle", -1)) == int(cycle):
                row = item
                break
        if row is None:
            row = {
                "Vset": extract_from_df(df, "set", cycle),
                "Vreset": extract_from_df(df, "reset", cycle),
            }
        self._add_switching_marker(ax, row.get("Vset", math.nan), "Vset", "tab:blue", y=0.93)
        self._add_switching_marker(ax, row.get("Vreset", math.nan), "Vreset", "tab:red", y=0.78)
        ax.legend()

    def update_cycle_plots(self, df: pd.DataFrame, cycle: int) -> None:
        phase_colors = {"after_set": "tab:green", "after_reset": "tab:purple"}
        if self.iv_fig is None or not plt.fignum_exists(self.iv_fig.number):
            self.iv_fig, self.iv_ax = plt.subplots(figsize=(8, 5))
        self.iv_ax.clear()
        self._plot_iv_lines(self.iv_ax, df, add_linear_inset=False)
        self._add_latest_cycle_markers(self.iv_ax, df, cycle)
        self.iv_ax.set_title(f"HRSMU SET/RESET I-V — cycle {cycle}")
        self.iv_fig.tight_layout()
        self.iv_fig.canvas.draw_idle()
        state_df = df[df["phase"].isin(["after_set", "after_reset"])].copy()
        if not state_df.empty:
            if self.r_fig is None or not plt.fignum_exists(self.r_fig.number):
                self.r_fig, self.r_ax = plt.subplots(figsize=(7, 5))
            self.r_ax.clear()
            mean_values = {}
            for state, g in state_df.groupby("phase"):
                r_values = np.array([resistance_from_vi(v, i) for v, i in zip(g["V_force"].to_numpy(), g["I_meas"].to_numpy())], dtype=float)
                finite_r = r_values[np.isfinite(r_values) & (r_values > 0)]
                if finite_r.size:
                    mean_values[state] = float(np.mean(finite_r))
                self.r_ax.semilogy(
                    g["cycle"],
                    r_values,
                    marker="o",
                    linestyle="None",
                    color=phase_colors.get(state),
                    label=state,
                )

            label_lines = []
            mean_lrs = mean_values.get("after_set")
            mean_hrs = mean_values.get("after_reset")
            if mean_hrs is not None:
                label_lines.append(f"mean HRS = {format_ohms(mean_hrs)}")
            if mean_lrs is not None:
                label_lines.append(f"mean LRS = {format_ohms(mean_lrs)}")
            if mean_hrs is not None and mean_lrs is not None and mean_lrs > 0:
                label_lines.append(f"ON/OFF = {mean_hrs / mean_lrs:.3g}")
            if label_lines:
                self.r_ax.text(
                    0.03,
                    0.97,
                    "\n".join(label_lines),
                    transform=self.r_ax.transAxes,
                    va="top",
                    ha="left",
                    bbox=dict(boxstyle="round", facecolor="white", alpha=0.85),
                )

            self.r_ax.set_xlabel("Cycle")
            self.r_ax.set_ylabel("Read Resistance at Vread (Ω)")
            self.r_ax.set_title("After SET and After RESET Read States")
            self.r_ax.grid(True, which="both")
            self.r_ax.legend()
            self.r_fig.tight_layout()
            self.r_fig.canvas.draw_idle()
        # Do not call plt.pause() inside Tk callbacks; it can schedule Tk after callbacks
        # that survive window destruction and cause Tcl "invalid command ...delayed_destroy" errors.

    def plot_single_operation(self, operation: str, df: pd.DataFrame, r_before: float, r_after: float) -> None:
        if self.single_fig is None or not plt.fignum_exists(self.single_fig.number):
            self.single_fig, self.single_ax = plt.subplots(figsize=(8, 5))
        self.single_ax.clear()
        self._plot_iv_lines(self.single_ax, df, add_linear_inset=(operation in {"SET", "RESET"}))
        self._add_single_operation_marker(self.single_ax, operation, df)
        self.single_ax.set_title(f"Single {operation} I-V")
        txt = f"R before {operation.lower()} @ Vread = {format_ohms(r_before)}\nR after {operation.lower()} @ Vread = {format_ohms(r_after)}"
        self.single_ax.text(0.03, 0.97, txt, transform=self.single_ax.transAxes, va="top", ha="left",
                            bbox=dict(boxstyle="round", facecolor="white", alpha=0.85))
        self.single_fig.tight_layout()
        self.single_fig.canvas.draw_idle()
        # Do not call plt.pause() inside Tk callbacks; it can schedule Tk after callbacks
        # that survive window destruction and cause Tcl "invalid command ...delayed_destroy" errors.


    def update_rt_plot(self, df: pd.DataFrame) -> None:
        if df is None or df.empty:
            return
        plot_df = df[np.isfinite(df["time_s"]) & np.isfinite(df["R_ohm"]) & (df["R_ohm"] > 0)].copy()
        if plot_df.empty:
            return
        if self.rt_fig is None or not plt.fignum_exists(self.rt_fig.number):
            self.rt_fig, self.rt_ax = plt.subplots(figsize=(8, 5))
        self.rt_ax.clear()
        marker, linestyle = self._style()
        self.rt_ax.semilogy(plot_df["time_s"], plot_df["R_ohm"], marker=marker, linestyle=linestyle)
        self.rt_ax.set_xlabel("Time (s)")
        self.rt_ax.set_ylabel("Resistance (Ω)")
        self.rt_ax.set_title("R-t at constant Vread")
        self.rt_ax.grid(True, which="both")
        self.rt_fig.tight_layout()
        self.rt_fig.canvas.draw_idle()
        # Do not call plt.pause() inside Tk callbacks; it can schedule Tk after callbacks
        # that survive window destruction and cause Tcl "invalid command ...delayed_destroy" errors.

    def update_wgfmu_targeting_plot(self, payload: dict) -> None:
        """Live 3-panel WGFMU plot: |error|, pulse voltage, and R timeline."""
        rtargets = payload.get("rtargets", []) or []
        tolerance_frac = float(payload.get("tolerance_frac", 0.01) or 0.01)
        t_r = payload.get("resistance_times_s", []) or []
        r_values = payload.get("resistance_values_ohm", []) or []
        r_phases = payload.get("resistance_phases", []) or []
        r_modes = payload.get("resistance_modes", []) or []
        t_p = payload.get("pulse_time_s", []) or []
        v_p = payload.get("pulse_voltage_v", []) or []
        pulse_modes = payload.get("pulse_modes", []) or []
        boundaries = payload.get("target_boundary_times_s", []) or []

        if self.wgfmu_fig is None or not plt.fignum_exists(self.wgfmu_fig.number):
            self.wgfmu_fig, self.wgfmu_axes = plt.subplots(3, 1, figsize=(11, 8), sharex=True)
        axes = self.wgfmu_axes
        for ax in axes:
            ax.clear()

        def target_for_time(t: float) -> Optional[float]:
            if not rtargets:
                return None
            idx = 0
            for k, edge in enumerate(boundaries):
                if t > edge:
                    idx = k + 1
            if idx >= len(rtargets):
                idx = len(rtargets) - 1
            return rtargets[idx]

        # Panel 1: absolute fractional error on logarithmic y-axis.
        err_t, err_y = [], []
        for t, r in zip(t_r, r_values):
            rtgt = target_for_time(float(t)) if math.isfinite(float(t)) else None
            if rtgt and math.isfinite(float(r)) and rtgt > 0:
                err_abs = abs((float(r) - float(rtgt)) / float(rtgt))
                if math.isfinite(err_abs) and err_abs > 0:
                    err_t.append(t)
                    err_y.append(err_abs)
        if err_t:
            axes[0].semilogy(err_t, err_y, marker="o", linestyle="None", markersize=3, label="|error|")
        if tolerance_frac > 0:
            axes[0].axhline(tolerance_frac, linestyle=":", linewidth=1.4, label=f"resolution = ±{100*tolerance_frac:.3g}%")
        axes[0].set_ylabel("|error| (frac)")
        axes[0].set_title("WGFMU Targeting: |Error|, Pulses, and R(t)")
        axes[0].grid(True, which="both")
        axes[0].legend(loc="best")

        # Panel 2: voltage pulses vs time, colored by pulse/read type
        mode_colors = {
            # Read-bias segments are green so they are visually separated from programming pulses.
            "read": "tab:green",
            "initial_read": "tab:green",
            "programming_read": "tab:green",
            "rt": "tab:green",
            "coarse": "tab:blue",
            "fine": "tab:red",
            "done": "tab:gray",
        }
        for i in range(max(0, len(t_p) - 1)):
            mode = pulse_modes[i] if i < len(pulse_modes) else "unknown"
            axes[1].plot(
                [t_p[i], t_p[i + 1]],
                [v_p[i], v_p[i + 1]],
                color=mode_colors.get(mode, "tab:gray"),
                linewidth=1.2,
            )
        for mode in sorted(set(pulse_modes)):
            axes[1].plot([], [], color=mode_colors.get(mode, "tab:gray"), label=mode)
        axes[1].set_ylabel("Voltage (V)")
        axes[1].grid(True)
        if pulse_modes:
            axes[1].legend(loc="best")

        # Panel 3: R over time, colored by pulse/read type
        plotted_labels = set()
        all_modes = r_modes if len(r_modes) == len(r_values) else r_phases
        for mode in ["read", "initial_read", "coarse", "fine", "rt", "programming_read"]:
            xs, ys = [], []
            for t, r, m in zip(t_r, r_values, all_modes):
                if m == mode and math.isfinite(float(t)) and math.isfinite(float(r)) and r > 0:
                    xs.append(t)
                    ys.append(r)
            if xs:
                label = "R-t after target" if mode == "rt" else mode
                axes[2].semilogy(
                    xs,
                    ys,
                    marker="." if mode == "rt" else "o",
                    linestyle="None",
                    markersize=3,
                    color=mode_colors.get(mode, "tab:blue"),
                    label=label if label not in plotted_labels else None,
                )
                plotted_labels.add(label)
        for rtgt in rtargets:
            axes[2].axhline(rtgt, linestyle=":", linewidth=1, label=f"Rtarget {rtgt:.3g} Ω")
        axes[2].set_xlabel("Time (s)")
        axes[2].set_ylabel("R (Ω)")
        axes[2].grid(True, which="both")
        if plotted_labels or rtargets:
            axes[2].legend(loc="best")

        for ax in axes:
            for x in boundaries:
                ax.axvline(x, color="k", linestyle="--", linewidth=1)

        self.wgfmu_fig.tight_layout()
        self.wgfmu_fig.canvas.draw_idle()
        # Do not call plt.pause() inside Tk callbacks; it can schedule Tk after callbacks
        # that survive window destruction and cause Tcl "invalid command ...delayed_destroy" errors.

    def update_wgfmu_full_rt_plot(self, payload: dict) -> None:
        """Separate full post-target R-t plot for ISPP targeting.

        The backend sends these updates only after the single WGFMU R-t
        acquisition has returned data to memory, so plotting here does not
        slow the actual R-t timing.
        """
        times_s = payload.get("times_s", []) or []
        resistances_ohm = payload.get("resistances_ohm", []) or []
        if not times_s or not resistances_ohm:
            return

        xs, ys = [], []
        for t, r in zip(times_s, resistances_ohm):
            try:
                tf = float(t)
                rf = float(r)
            except Exception:
                continue
            if math.isfinite(tf) and math.isfinite(rf) and rf > 0:
                xs.append(tf)
                ys.append(rf)
        if not xs:
            return

        if self.wgfmu_rt_fig is None or not plt.fignum_exists(self.wgfmu_rt_fig.number):
            self.wgfmu_rt_fig, self.wgfmu_rt_ax = plt.subplots(figsize=(8, 5))
        self.wgfmu_rt_ax.clear()
        marker, linestyle = self._style()
        self.wgfmu_rt_ax.semilogy(xs, ys, marker=marker, linestyle=linestyle)
        target_index = payload.get("target_index", "")
        rtarget = payload.get("rtarget_ohm", None)
        title = f"Full post-target R-t — target {target_index}"
        try:
            rtf = float(rtarget)
            if math.isfinite(rtf):
                title += f" ({format_ohms(rtf)})"
        except Exception:
            pass
        self.wgfmu_rt_ax.set_title(title)
        self.wgfmu_rt_ax.set_xlabel("Time after target reached (s)")
        self.wgfmu_rt_ax.set_ylabel("Resistance (Ω)")
        self.wgfmu_rt_ax.grid(True, which="both")
        self.wgfmu_rt_fig.tight_layout()
        self.wgfmu_rt_fig.canvas.draw_idle()
        # Do not call plt.pause() inside Tk callbacks; it can schedule Tk after callbacks
        # that survive window destruction and cause Tcl "invalid command ...delayed_destroy" errors.


    def update_wgfmu_endurance_plot(self, payload: dict) -> None:
        """Live WGFMU endurance plot versus cycle number."""
        x_p = payload.get("pulse_cycle_x", []) or []
        v_p = payload.get("pulse_voltage_v", []) or []
        pulse_modes = payload.get("pulse_modes", []) or []
        r_cycles = payload.get("resistance_cycles", []) or []
        r_values = payload.get("resistance_values_ohm", []) or []
        r_ops = payload.get("resistance_ops", []) or []

        if self.wgfmu_endurance_fig is None or not plt.fignum_exists(self.wgfmu_endurance_fig.number):
            self.wgfmu_endurance_fig, self.wgfmu_endurance_axes = plt.subplots(2, 1, figsize=(10, 7), sharex=True)
        axes = self.wgfmu_endurance_axes
        for ax in axes:
            ax.clear()

        color_map = {"SET": "red", "RESET": "black", "read": "green", "zero": "gray"}
        for i in range(max(0, len(x_p) - 1)):
            mode = pulse_modes[i] if i < len(pulse_modes) else "zero"
            axes[0].plot([x_p[i], x_p[i + 1]], [v_p[i], v_p[i + 1]], color=color_map.get(mode, "gray"), linewidth=1.2)
        for mode, label in (("SET", "SET pulse"), ("RESET", "RESET pulse"), ("read", "Vread")):
            axes[0].plot([], [], color=color_map[mode], label=label)
        axes[0].set_ylabel("Voltage (V)")
        axes[0].set_title("WGFMU endurance: one cycle = SET/read + RESET/read")
        axes[0].grid(True)
        axes[0].legend(loc="best")

        set_x, set_r, reset_x, reset_r = [], [], [], []
        for cyc, r, op in zip(r_cycles, r_values, r_ops):
            try:
                cf = float(cyc); rf = float(r)
            except Exception:
                continue
            if not (math.isfinite(cf) and math.isfinite(rf) and rf > 0):
                continue
            if str(op).upper() == "SET":
                set_x.append(cf); set_r.append(rf)
            elif str(op).upper() == "RESET":
                reset_x.append(cf); reset_r.append(rf)

        if set_x:
            axes[1].semilogy(set_x, set_r, marker="o", linestyle="None", color="red", label="R after SET")
        if reset_x:
            axes[1].semilogy(reset_x, reset_r, marker="o", linestyle="None", color="black", label="R after RESET")

        label_lines = []
        mean_set = math.nan
        mean_reset = math.nan
        if set_r:
            mean_set = float(np.mean(set_r))
            axes[1].axhline(mean_set, color="red", linestyle="--", linewidth=1.1, label="mean R after SET")
            label_lines.append(f"mean R after SET = {format_ohms(mean_set)}")
        if reset_r:
            mean_reset = float(np.mean(reset_r))
            axes[1].axhline(mean_reset, color="black", linestyle="--", linewidth=1.1, label="mean R after RESET")
            label_lines.append(f"mean R after RESET = {format_ohms(mean_reset)}")
        onoff_ratio = payload.get("on_off_ratio", math.nan)
        try:
            onoff_ratio = float(onoff_ratio)
        except Exception:
            onoff_ratio = math.nan
        if not (math.isfinite(onoff_ratio) and onoff_ratio > 0):
            if math.isfinite(mean_set) and mean_set > 0 and math.isfinite(mean_reset) and mean_reset > 0:
                onoff_ratio = mean_reset / mean_set
        if math.isfinite(onoff_ratio) and onoff_ratio > 0:
            label_lines.append(f"ON/OFF = {onoff_ratio:.3g}  (R_RESET/R_SET)")
        if label_lines:
            axes[1].text(
                0.03, 0.97, "\n".join(label_lines), transform=axes[1].transAxes,
                va="top", ha="left", bbox=dict(boxstyle="round", facecolor="white", alpha=0.85)
            )
        axes[1].set_xlabel("Cycle number")
        axes[1].set_ylabel("Resistance (Ω)")
        axes[1].grid(True, which="both")
        axes[1].legend(loc="best")
        self.wgfmu_endurance_fig.tight_layout()
        self.wgfmu_endurance_fig.canvas.draw_idle()

    def redraw_latest(self, latest_operation: Optional[str], latest_df: Optional[pd.DataFrame],
                      latest_r_before: Optional[float], latest_r_after: Optional[float]) -> None:
        if latest_df is None or latest_df.empty or latest_operation is None:
            return
        if latest_operation in {"FORM", "SET", "RESET"}:
            self.plot_single_operation(latest_operation, latest_df, latest_r_before or math.nan, latest_r_after or math.nan)
        elif latest_operation == "R_T":
            self.update_rt_plot(latest_df)
        else:
            cycle = int(latest_df["cycle"].max()) if "cycle" in latest_df else 1
            self.update_cycle_plots(latest_df, cycle)


class SetResetApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("B1500 Memristor Control GUI V6.15_REDUCED")
        # Keep the default window as tall as possible while still fitting on the monitor.
        # This makes the log visible without placing the bottom of the GUI below the screen.
        try:
            screen_h = int(self.winfo_screenheight())
            win_h = max(820, min(940, screen_h - 80))
        except Exception:
            win_h = 900
        self.geometry(f"1120x{win_h}")
        self.minsize(1020, min(820, win_h))
        self.msg_queue: queue.Queue = queue.Queue()
        self.worker: Optional[threading.Thread] = None
        self.latest_df: Optional[pd.DataFrame] = None
        self.latest_params: Optional[Params] = None
        self.latest_operation: Optional[str] = None
        self.latest_force_ch = None
        self.latest_common_ch = None
        self.latest_r_before: Optional[float] = None
        self.latest_r_after: Optional[float] = None
        self.b1500: Optional[B1500] = None
        self.connected_address: Optional[str] = None
        self.connected_force_ch: Optional[int] = None
        self.connected_common_ch: Optional[int] = None
        self.instrument_lock = threading.RLock()
        self.wgfmu_stop_event = threading.Event()
        self.hrsmu_cycle_stop_event = threading.Event()
        # Set True after any WGFMU DLL run. The next HRSMU operation performs
        # a full B1500 reset/recovery before reconnecting HRSMUs.
        self.wgfmu_used_since_hrsmu_reset = False
        self.last_wgfmu_address = "GPIB0::17::INSTR"
        self.last_wgfmu_force_ch = 101
        self.last_wgfmu_common_ch = 102
        self._auto_wgfmu_single_read_pending = False
        self._tab_handoff_in_progress = False
        self._last_main_tab_name = "HRSMU Ramps"
        # HRSMU-tab session refresh guard.  When the HRSMU tab is opened,
        # a fresh PyVISA/B1500 session is prepared once so setup() re-applies
        # the intended ADC/integration state before HRSMU measurements.
        self._hrsmu_tab_refresh_running = False
        self._hrsmu_tab_refresh_counter = 0
        self._build_variables()
        self._load_user_defaults_on_startup()
        self.plotter = PlotManager(self._get_plot_mode)
        self._build_ui()
        self._apply_user_defaults_side_effects()
        self._last_main_tab_name = self._active_tab_name()
        self._closing = False
        self._poll_after_id = None
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self._schedule_poll_queue()
        # The GUI opens on the HRSMU tab by default.  Prepare the first fresh
        # HRSMU session shortly after Tk has finished drawing the window.
        try:
            self.after(300, lambda: self._start_fresh_hrsmu_session_on_tab_open(reason="startup"))
        except Exception:
            pass

    def _build_variables(self) -> None:
        self.ramp_diagram_visible_var = tk.BooleanVar(value=True)
        self.ispp_pulses_visible_var = tk.BooleanVar(value=True)
        self.ispp_flowchart_visible_var = tk.BooleanVar(value=True)
        self.address_var = tk.StringVar(value="GPIB0::17::INSTR")
        self.force_ch_var = tk.StringVar(value="2")
        self.common_ch_var = tk.StringVar(value="3")
        self.vread_var = tk.StringVar(value="0.2")
        self.icomp_read_var = tk.StringVar(value="300e-6")
        self.hold_time_var = tk.StringVar(value="0")
        self.measure_delay_var = tk.StringVar(value="0")
        self.device_id_var = tk.StringVar(value="Device_01")
        self.file_name_var = tk.StringVar(value="C2C")
        self.directory_var = tk.StringVar(value=str(Path.cwd()))

        self.wgfmu_address_var = tk.StringVar(value="GPIB0::17::INSTR")
        # Physical WGFMU cabling default: channel 101 is force, channel 102 is common.
        self.wgfmu_force_ch_var = tk.StringVar(value="101")
        self.wgfmu_common_ch_var = tk.StringVar(value="102")
        self.wgfmu_vread_var = tk.StringVar(value="0.2")
        self.wgfmu_icomp_read_var = tk.StringVar(value="300e-6")
        self.wgfmu_hold_time_var = tk.StringVar(value="0")
        self.wgfmu_measure_delay_var = tk.StringVar(value="0")
        self.wgfmu_device_id_var = tk.StringVar(value="Device_01")
        self.wgfmu_file_name_var = tk.StringVar(value="WGFMU")
        self.wgfmu_directory_var = tk.StringVar(value=str(Path.cwd()))

        self.vform_stop_var = tk.StringVar(value="4.5")
        self.icc_form_var = tk.StringVar(value="1e-3")
        self.vstep_form_var = tk.StringVar(value="100e-3")
        self.vset_stop_var = tk.StringVar(value="1.5")
        self.icc_set_var = tk.StringVar(value="300e-6")
        self.vstep_set_var = tk.StringVar(value="20e-3")
        self.vreset_stop_var = tk.StringVar(value="-2")
        self.icc_reset_var = tk.StringVar(value="30e-3")
        self.vstep_reset_var = tk.StringVar(value="100e-3")
        self.n_cycles_var = tk.StringVar(value="1")
        self.rt_samples_var = tk.StringVar(value="40000")
        self.rt_interval_var = tk.StringVar(value="0.005")
        self.rt_plot_every_var = tk.StringVar(value="100")
        self.rt_estimate_var = tk.StringVar(value="200 s")

        # WGFMU targeting / pulse programming variables.
        # Rtargets_ohm can be a single value, a manually comma-separated list,
        # or an automatic log-spaced range between LRS/HRS that excludes LRS.
        self.wgfmu_target_mode_var = tk.StringVar(value="range")
        self.wgfmu_single_r_var = tk.StringVar(value="100000")
        self.wgfmu_manual_rs_var = tk.StringVar(value="50000,100000")
        self.wgfmu_lrs_var = tk.StringVar(value="10000")
        self.wgfmu_hrs_var = tk.StringVar(value="100000")
        self.wgfmu_n_target_points_var = tk.StringVar(value="5")
        self.wgfmu_targets_preview_var = tk.StringVar(value="")
        self.vp_initial_var = tk.StringVar(value="0.3")
        self.vcoarse_var = tk.StringVar(value="40e-3")
        self.vmed_var = tk.StringVar(value="5e-3")
        self.vfine_var = tk.StringVar(value="5e-3")
        self.ispp_spacing_var = tk.StringVar(value="log")
        self.ispp_log_spacing_var = tk.BooleanVar(value=True)
        self.ispp_linear_spacing_var = tk.BooleanVar(value=False)
        self.vp_abs_limit_var = tk.StringVar(value="4.95")
        self.fine_window_frac_var = tk.StringVar(value="0.05")
        self.tolerance_frac_var = tk.StringVar(value="0.01")
        self.med_to_fine_frac_var = tk.StringVar(value="0.1")
        self.target_ncycles_var = tk.StringVar(value="300")
        self.edge_time_var = tk.StringVar(value="1e-6")
        self.read_settle_var = tk.StringVar(value="1e-3")
        self.averaging_time_var = tk.StringVar(value="100e-6")
        self.sample_period_var = tk.StringVar(value="0.01")
        self.n_read_samples_var = tk.StringVar(value="1")
        self.read_icomp_var = tk.StringVar(value="300e-6")
        self.pulse_width_var = tk.StringVar(value="200e-9")
        self.pulse_hold_var = tk.StringVar(value="0")
        self.pulse_period_var = tk.StringVar(value="0")
        self.icomp_pulse_var = tk.StringVar(value="1e-3")
        self.wgfmu_dll_path_var = tk.StringVar(value="")

        self.wgfmu_rt_samples_var = tk.StringVar(value="40000")
        self.wgfmu_rt_interval_var = tk.StringVar(value="0.005")
        self.wgfmu_rt_plot_every_var = tk.StringVar(value="2000")
        self.wgfmu_rt_estimate_var = tk.StringVar(value="200 s")
        self.wgfmu_rt_after_r_target_var = tk.BooleanVar(value=False)
        self.wgfmu_endurance_cycles_var = tk.StringVar(value="10")
        self.wgfmu_endurance_time_between_var = tk.StringVar(value="0")
        self.wgfmu_endurance_set_width_var = tk.StringVar(value="200e-9")
        self.wgfmu_endurance_set_mag_var = tk.StringVar(value="0.3")
        self.wgfmu_endurance_reset_width_var = tk.StringVar(value="200e-9")
        self.wgfmu_endurance_reset_mag_var = tk.StringVar(value="-0.3")
        self.wgfmu_endurance_edge_var = tk.StringVar(value="1e-6")
        self.wgfmu_endurance_read_settle_var = tk.StringVar(value="1e-3")
        self.wgfmu_endurance_averaging_var = tk.StringVar(value="100e-6")
        self.wgfmu_endurance_sample_period_var = tk.StringVar(value="0.01")
        self.wgfmu_endurance_n_read_var = tk.StringVar(value="1")
        self.wgfmu_endurance_update_every_var = tk.StringVar(value="1")
        self.wgfmu_endurance_auto_save_var = tk.BooleanVar(value=False)
        self.wgfmu_endurance_skip_plot_var = tk.BooleanVar(value=False)
        self.wgfmu_endurance_loop_var = tk.BooleanVar(value=False)
        self.wgfmu_endurance_m_loops_var = tk.StringVar(value="1")
        self.wgfmu_endurance_loop_stop_var = tk.BooleanVar(value=False)
        self.wgfmu_endurance_min_onoff_var = tk.StringVar(value="10")
        self.wgfmu_endurance_start_button = None
        self.wgfmu_endurance_interrupt_button = None
        self.latest_endurance_params = None
        self.latest_endurance_records = []

        # WGFMU Debug subtab variables.
        self.wgfmu_debug_channel_var = tk.StringVar(value="101")
        self.wgfmu_debug_dc_var = tk.StringVar(value="0")
        self.wgfmu_debug_hold_var = tk.StringVar(value="0.25")
        self.wgfmu_debug_pulse_n_var = tk.StringVar(value="1")
        self.wgfmu_debug_pulse_period_var = tk.StringVar(value="1e-3")
        self.wgfmu_debug_pulse_mag_var = tk.StringVar(value="0.1")
        self.wgfmu_debug_pulse_width_var = tk.StringVar(value="100e-6")
        self.wgfmu_debug_pulse_edge_var = tk.StringVar(value="1e-6")

        self.status_var = tk.StringVar(value="Idle")
        self.single_r_var = tk.StringVar(value="R = --- Ω")
        self.plot_points_var = tk.BooleanVar(value=False)
        self.plot_line_var = tk.BooleanVar(value=True)
        self.plot_linepoints_var = tk.BooleanVar(value=False)

        # Manual connect/disconnect last-known-state indicators.
        # White means inactive/unknown, green means connected, red means disconnected.
        self.connect_indicator_var = tk.StringVar(value="●")
        self.disconnect_indicator_var = tk.StringVar(value="●")
        self.connect_indicator_color = "white"
        self.disconnect_indicator_color = "white"
        self._connection_indicator_labels = []

        # TIA tab / extra HRSMU channel controls.
        self.tia_address_var = tk.StringVar(value="GPIB0::17::INSTR")
        self.tia_p0_ch_var = tk.StringVar(value="5")
        self.tia_out_ch_var = tk.StringVar(value="3")
        self.tia_ls1_ch_var = tk.StringVar(value="4")
        self.tia_p0_voltage_var = tk.StringVar(value="0.0")
        self.tia_p0_applied_var = tk.StringVar(value="--- V")
        self.tia_on_voltage_var = tk.StringVar(value="2.0")
        self.tia_off_voltage_var = tk.StringVar(value="0.0")
        self.tia_icomp_var = tk.StringVar(value="1e-3")
        self.tia_settle_var = tk.StringVar(value="0.01")
        self.tia_out_voltage_var = tk.StringVar(value="--- V")
        self.tia_ls1_state_var = tk.StringVar(value="Idle")
        self.tia_out_plot_every_var = tk.StringVar(value="50")
        self.tia_out_sample_period_var = tk.StringVar(value="0.01")
        self.tia_out_averaging_time_var = tk.StringVar(value="100e-6")
        self.tia_out_ttv_interval_var = tk.StringVar(value="0.1")
        self.tia_out_ttv_plot_every_var = tk.StringVar(value="1")
        self.tia_out_vcomp_var = tk.StringVar(value="10")
        # OUT voltage range selection.  HRSMU-supported ranges are from
        # B1500 Programming Guide Table 4-2; HRSMU does not support 0.2 V range.
        self.tia_out_vrange_auto_var = tk.BooleanVar(value=True)
        self.tia_out_vrange_var = tk.StringVar(value="Fixed ±0.5 V")
        self.tia_out_vrange_status_var = tk.StringVar(value="Auto ranging")
        self.tia_out_vrange_combo = None
        self.tia_out_adc_type_var = tk.IntVar(value=1)
        self.tia_out_adc_fast_var = tk.BooleanVar(value=False)
        self.tia_out_adc_medium_var = tk.BooleanVar(value=True)
        self.tia_out_adc_slow_var = tk.BooleanVar(value=False)
        self.tia_out_mm10_duration_var = tk.StringVar(value="10")
        self.tia_out_mm10_interval_var = tk.StringVar(value="0.01")
        # Kept for compatibility with older helper code; no raw AIT entry is shown.
        self.tia_out_mm10_adc_var = tk.StringVar(value="1")
        self.tia_out_mm10_ait_var = tk.StringVar(value="1")
        self.tia_out_mm10_npoints_var = tk.StringVar(value="---")
        self.tia_out_voltage_var = tk.StringVar(value="--- V")
        self.tia_on_button = None
        self.tia_off_button = None
        self.tia_active_indicator_var = tk.StringVar(value="●")
        self.tia_active_indicator_color = "white"
        self.tia_active_indicator_labels = []
        self.tia_p0_active_voltage = 0.0
        self.tia_p0_square_high_var = tk.StringVar(value="1.0")
        self.tia_p0_square_low_var = tk.StringVar(value="0.0")
        self.tia_p0_square_width_var = tk.StringVar(value="0.5")
        self.tia_p0_square_status_var = tk.StringVar(value="Square: stopped")
        self.tia_p0_square_running = False
        self.tia_p0_square_stop_event = threading.Event()
        self.tia_p0_square_thread = None
        self.tia_p0_square_start_button = None
        self.tia_p0_square_stop_button = None
        self.tia_ls1_state = None
        self.tia_out_running = False
        self.tia_out_stop_event = threading.Event()
        self.tia_out_thread = None
        self.tia_out_times_s = []
        self.tia_out_voltages_v = []
        self.tia_out_fig = None
        self.tia_out_ax = None

    def _defaults_file_path(self) -> Path:
        """File used to persist GUI user-entry defaults between launches."""
        try:
            return Path(__file__).with_name("b1500_gui_user_defaults.json")
        except Exception:
            return Path.cwd() / "b1500_gui_user_defaults.json"

    def _vars_for_user_defaults(self) -> dict:
        """Return Tk variables that represent user-editable GUI settings.

        Runtime/status labels are intentionally excluded so the defaults file only
        stores fields the user would reasonably expect to persist between runs.
        """
        excluded_exact = {
            "hold_time_var",
            "measure_delay_var",
            "wgfmu_hold_time_var",
            "wgfmu_measure_delay_var",
            "wgfmu_icomp_read_var",
            "status_var",
            "single_r_var",
            "cycle_status_var",
            "progress_var",
            "connect_indicator_var",
            "disconnect_indicator_var",
            "save_check_var",
            "fig_check_var",
            "rt_estimate_var",
            "wgfmu_rt_estimate_var",
            "wgfmu_targets_preview_var",
            "tia_p0_applied_var",
            "tia_out_voltage_var",
            "tia_ls1_state_var",
            "tia_active_indicator_var",
            "tia_out_vrange_status_var",
            "tia_out_mm10_npoints_var",
        }
        excluded_suffixes = (
            "_indicator_var",
            "_status_var",
            "_estimate_var",
            "_applied_var",
        )
        out = {}
        for name, value in self.__dict__.items():
            if name in excluded_exact:
                continue
            if any(name.endswith(suf) for suf in excluded_suffixes):
                continue
            try:
                is_var = isinstance(value, tk.Variable)
            except Exception:
                is_var = False
            if is_var:
                out[name] = value
        return out

    def _save_parameters_dialog(self) -> None:
        """Choose whether to replace startup defaults or save a named profile."""
        dialog = tk.Toplevel(self)
        dialog.title("Save parameters")
        dialog.transient(self)
        dialog.resizable(False, False)
        panel = ttk.Frame(dialog, padding=14)
        panel.pack(fill="both", expand=True)
        ttk.Label(panel, text="Choose how to save the current parameters.").pack(anchor="w", pady=(0, 10))
        ttk.Label(panel, text="Save as default: used at startup and by Reset to default.\nSave as file: save a separate named JSON profile.", justify="left").pack(anchor="w", pady=(0, 12))
        buttons = ttk.Frame(panel)
        buttons.pack(fill="x")
        def choose(default):
            dialog.destroy()
            if default:
                self._save_user_defaults()
            else:
                self._save_named_parameters()
        ttk.Button(buttons, text="Save as default", command=lambda: choose(True)).pack(side="left", padx=(0, 6))
        ttk.Button(buttons, text="Save as file…", command=lambda: choose(False)).pack(side="left", padx=(0, 6))
        ttk.Button(buttons, text="Cancel", command=dialog.destroy).pack(side="right")
        dialog.bind("<Escape>", lambda event: dialog.destroy())
        dialog.update_idletasks()
        dialog.geometry(f"+{max(0, self.winfo_rootx() + (self.winfo_width() - dialog.winfo_reqwidth()) // 2)}+{max(0, self.winfo_rooty() + (self.winfo_height() - dialog.winfo_reqheight()) // 2)}")
        dialog.grab_set()

    def _save_named_parameters(self) -> None:
        path = filedialog.asksaveasfilename(parent=self, title="Save parameters", defaultextension=".json", filetypes=[("JSON parameters", "*.json"), ("All files", "*.*")], initialfile="parameters.json")
        if path:
            self._save_user_defaults(Path(path))

    def _save_user_defaults(self, path=None) -> None:
        """Save editable fields and diagram visibility to a JSON profile."""
        data = {
            "version": "V6.15_REDUCED",
            "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "values": {},
        }
        for name, var in sorted(self._vars_for_user_defaults().items()):
            try:
                data["values"][name] = var.get()
            except Exception:
                pass
        path = self._defaults_file_path() if path is None else Path(path)
        try:
            path.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
            self._append_log(f"Saved GUI parameters to {path}")
            messagebox.showinfo("Parameters saved", f"Saved current GUI parameters to:\n{path}", parent=self)
        except Exception as exc:
            self._append_log(f"Save parameters ERROR: {exc}")
            messagebox.showerror("Save parameters failed", str(exc), parent=self)

    def _load_named_parameters(self) -> None:
        path = filedialog.askopenfilename(parent=self, title="Load parameters", filetypes=[("JSON parameters", "*.json"), ("All files", "*.*")])
        if path:
            self._load_user_defaults_from_file(path=Path(path), show_messages=True)

    def _load_user_defaults_on_startup(self) -> None:
        """Load defaults silently during GUI startup, if the defaults file exists."""
        try:
            self._load_user_defaults_from_file(show_messages=False)
        except Exception:
            # Startup should never fail just because the defaults file is missing
            # or malformed.  The user can still use Save as default again.
            pass

    def _reset_user_defaults_from_file(self) -> None:
        """Reset GUI fields to values stored in the defaults JSON file."""
        if messagebox.askyesno("Reset to default", "Replace the current parameters with the saved defaults? Unsaved changes will be lost.", parent=self):
            self._load_user_defaults_from_file(show_messages=True)

    def _load_user_defaults_from_file(self, *, path=None, show_messages: bool = False) -> None:
        path = self._defaults_file_path() if path is None else Path(path)
        if not path.exists():
            msg = f"No defaults file found yet:\n{path}\n\nUse Save as default first."
            if show_messages:
                messagebox.showwarning("No defaults file", msg)
            return
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            values = raw.get("values", raw if isinstance(raw, dict) else {})
            if not isinstance(values, dict):
                raise ValueError("Defaults file does not contain a valid values dictionary.")
            vars_by_name = self._vars_for_user_defaults()
            applied = 0
            for name, val in values.items():
                var = vars_by_name.get(name)
                if var is None:
                    continue
                try:
                    var.set(val)
                    applied += 1
                except Exception:
                    # Some Tk variables are type-restricted. Try a safe string fallback.
                    try:
                        var.set(str(val))
                        applied += 1
                    except Exception:
                        pass
            self._apply_user_defaults_side_effects()
            if show_messages:
                self._append_log(f"Loaded GUI parameters from {path} ({applied} values applied).")
                messagebox.showinfo("Parameters loaded", f"Loaded GUI parameters from:\n{path}\n\nApplied {applied} values.", parent=self)
        except Exception as exc:
            if show_messages:
                self._append_log(f"Load defaults ERROR: {exc}")
                messagebox.showerror("Load defaults failed", str(exc))
            else:
                raise

    def _apply_user_defaults_side_effects(self) -> None:
        """Refresh derived labels/widgets after defaults are loaded."""
        for method_name in (
            "_update_rt_estimate",
            "_update_wgfmu_rt_estimate",
            "_update_wgfmu_target_mode_visibility",
            "_update_wgfmu_targets_preview",
            "_tia_update_vrange_controls",
            "_tia_update_mm10_npoints",
        ):
            try:
                method = getattr(self, method_name, None)
                if method is not None:
                    method()
            except Exception:
                pass
        try:
            self._set_ispp_spacing(self.ispp_spacing_var.get())
        except Exception:
            pass
        try:
            self._tia_select_adc_type(int(self.tia_out_adc_type_var.get()))
        except Exception:
            pass

    def _build_ui(self) -> None:
        brand = ttk.Frame(self)
        brand.pack(fill="x", padx=10, pady=(6, 0))
        self._add_branding(brand)

        style = ttk.Style(self)
        style.configure("Main.TNotebook.Tab", padding=[28, 2], font=("TkDefaultFont", 10, "bold"))
        style.configure("LowLevel.TNotebook.Tab", padding=[24, 1], font=("TkDefaultFont", 10, "bold"))
        style.configure("TLabelframe.Label", font=("TkDefaultFont", 10, "bold"))
        style.configure("SafeBlue.TButton", foreground="blue")
        style.map("SafeBlue.TButton", foreground=[("disabled", "gray"), ("!disabled", "blue")])
        style.configure("Disconnect.TButton", foreground="red")
        style.map("Disconnect.TButton", foreground=[("disabled", "gray"), ("!disabled", "red")])
        style.configure("Ground.TButton", foreground="green")
        style.map("Ground.TButton", foreground=[("disabled", "gray"), ("!disabled", "green")])

        self.main_notebook = ttk.Notebook(self, style="Main.TNotebook")
        self.main_notebook.pack(fill="x", padx=10, pady=8)
        self.hrsmu_tab = ttk.Frame(self.main_notebook)
        self.wgfmu_tab = ttk.Frame(self.main_notebook)
        self.tia_tab = ttk.Frame(self.main_notebook)
        self.main_notebook.add(self.hrsmu_tab, text="HRSMU Ramps")
        self.main_notebook.add(self.wgfmu_tab, text="WGFMU Pulsed")
        self.main_notebook.add(self.tia_tab, text="Other")

        self._build_hrsmu_tab(self.hrsmu_tab)
        self._build_wgfmu_tab(self.wgfmu_tab)
        self._build_tia_tab(self.tia_tab)
        # Safe handoff must occur before the selected tab actually changes.
        self.main_notebook.bind("<ButtonPress-1>", self._on_main_tab_button_press, add="+")
        self.main_notebook.bind("<<NotebookTabChanged>>", self._on_main_tab_changed)

        status = ttk.Frame(self)
        status.pack(fill="x", padx=10, pady=(8, 2))
        defaults_buttons = ttk.Frame(status)
        defaults_buttons.pack(side="right", padx=(8, 0))
        ttk.Button(defaults_buttons, text="Save parameters", command=self._save_parameters_dialog).pack(side="left", padx=(0, 4))
        ttk.Button(defaults_buttons, text="Load parameters", command=self._load_named_parameters).pack(side="left", padx=(0, 4))
        ttk.Button(defaults_buttons, text="Reset to default", command=self._reset_user_defaults_from_file).pack(side="left")
        ttk.Label(status, text="Status:").pack(side="left")
        ttk.Label(status, textvariable=self.status_var).pack(side="left", padx=6)
        self.progress_var = tk.DoubleVar(value=0.0)
        self.cycle_status_var = tk.StringVar(value="")
        ttk.Progressbar(status, variable=self.progress_var, maximum=100, length=150).pack(side="left", padx=12)

        self.single_btn = ttk.Button(status, text="Single", command=self._start_single_read)
        self.single_btn.pack(side="left", padx=(10, 1))
        self._help_marker(status, "Single: applies V_read and measures current to estimate R = |V_read/I|. HRSMU uses a short read pulse; WGFMU uses the configured read timing and averaged current. On Other, Single uses HRSMU settings.").pack(side="left", padx=(0, 3))

        self.single_r_label = ttk.Label(status, textvariable=self.single_r_var, width=22)
        self.single_r_label.pack(side="left", padx=(2, 0))

        ttk.Label(status, textvariable=self.cycle_status_var).pack(side="left", padx=6)


        log_frame = ttk.LabelFrame(self, text="Log")
        self._expanded_log_window = None
        self._expanded_log_text = None
        log_toolbar = ttk.Frame(log_frame)
        log_toolbar.pack(side="left", anchor="n", padx=(3, 5), pady=0)
        ttk.Style(self).configure("LogExpand.TButton", font=("TkDefaultFont", 8), padding=(4, 1))
        ttk.Button(log_toolbar, text="Expand", style="LogExpand.TButton",
                   command=self._expand_log).pack(side="top")
        log_frame.pack(fill="both", expand=True, padx=10, pady=(2, 10))
        self.log_text = tk.Text(log_frame, height=10, wrap="word")
        yscroll = ttk.Scrollbar(log_frame, orient="vertical", command=self.log_text.yview)
        self.log_text.configure(yscrollcommand=yscroll.set)
        self.log_text.pack(side="left", fill="both", expand=True)
        yscroll.pack(side="right", fill="y")

        footer = ttk.Frame(self)
        footer.pack(fill="x", padx=10, pady=(0, 14))

    def _sync_wgfmu_save_settings_from_hrsmu(self) -> None:
        """Copy shared save fields from HRSMU tab into WGFMU tab when WGFMU is selected."""
        try:
            self.wgfmu_device_id_var.set(self.device_id_var.get())
            self.wgfmu_directory_var.set(self.directory_var.get())
        except Exception:
            pass

    def _on_main_tab_button_press(self, event=None):
        """Run a safe electrical handoff before the user changes main tabs."""
        try:
            clicked_index = self.main_notebook.index(f"@{event.x},{event.y}")
            current_index = self.main_notebook.index(self.main_notebook.select())
        except Exception:
            return None
        if clicked_index == current_index:
            return None
        from_tab = self._active_tab_name()
        to_tab = "Other" if self.main_notebook.tabs()[clicked_index] == str(self.tia_tab) else self.main_notebook.tab(clicked_index, "text")
        try:
            self._safe_handoff_for_tab_change(from_tab=from_tab, to_tab=to_tab)
            # Prevent duplicate fallback handoff after ttk has completed the tab switch.
            self._last_main_tab_name = to_tab
        except Exception as exc:
            self._append_log(f"WARNING: safe tab handoff failed before switching {from_tab} → {to_tab}: {exc}")
        return None

    def _safe_handoff_for_tab_change(self, from_tab: str, to_tab: str) -> None:
        """Best-effort zero/disconnect of HRSMU/WGFMU paths before tab changes."""
        if self._tab_handoff_in_progress:
            return
        self._tab_handoff_in_progress = True
        try:
            active_measurement = bool(self.worker is not None and self.worker.is_alive())
            active_tia_square = bool(getattr(self, "tia_p0_square_running", False))
            if active_measurement:
                self.hrsmu_cycle_stop_event.set()
                self.wgfmu_stop_event.set()
            if active_tia_square:
                try:
                    self.tia_p0_square_stop_event.set()
                except Exception:
                    pass
            if active_measurement or active_tia_square:
                self._append_log(
                    f"Tab change requested during active measurement/output ({from_tab} → {to_tab}); "
                    "stop flags set before safe handoff."
                )
            self._append_log(f"Safe tab handoff before switching {from_tab} → {to_tab}: zeroing outputs and disconnecting channels.")
            self._safe_disconnect_b1500(show_message=False)
            # Do not mark WGFMU as "used" merely because the user visited/leaves
            # the WGFMU tab.  Setting this flag here caused the next HRSMU action
            # to run the old recovery path even when no WGFMU measurement was run.
            # The flag is still set by actual WGFMU runs.
        finally:
            self._tab_handoff_in_progress = False

    def _on_main_tab_changed(self, _event=None) -> None:
        try:
            new_tab = self._active_tab_name()
            old_tab = getattr(self, "_last_main_tab_name", new_tab)
            # Fallback safety path for keyboard/programmatic tab changes where
            # <ButtonPress-1> was not seen.
            if old_tab != new_tab and not self._tab_handoff_in_progress:
                try:
                    self._safe_handoff_for_tab_change(from_tab=old_tab, to_tab=new_tab)
                except Exception as exc:
                    self._append_log(f"WARNING: fallback safe tab handoff failed: {exc}")
            self._last_main_tab_name = new_tab
            if new_tab == "HRSMU Ramps":
                self._start_fresh_hrsmu_session_on_tab_open(reason=f"tab opened from {old_tab}")
                return
            if new_tab == "Other":
                self._tia_run("connect", lambda backend: self._append_log("Other connection checked. Channels connected."))
                return
            if new_tab == "WGFMU Pulsed":
                self._sync_wgfmu_save_settings_from_hrsmu()
                self._append_log("WGFMU tab selected. No automatic electrical measurement is run; press Single for a WGFMU single-R read.")
        except Exception as exc:
            try:
                self._append_log(f"Tab-change handling warning: {exc}")
            except Exception:
                pass

    def _build_instrument_settings(self, parent, address_var, force_var, common_var, vread_var, icomp_var, hold_var, delay_var, *, show_gnd_button: bool = True) -> None:
        top = ttk.LabelFrame(parent, text="Instrument / shared settings")
        top.pack(fill="x", padx=0, pady=(0, 8))
        self._entry(top, "VISA address", address_var, 0, 0, width=24, help_text='Full VISA resource address of the B1500A. Confirm it in Keysight Connection Expert.')
        self._entry(top, "Force ch", force_var, 0, 2, width=8, help_text='Select the actual force channel driving the DUT and measuring its current. Do not rely on automatic selection when blank: HRSMU and WGFMU use different channel IDs. Verify the physical mapping.')
        self._entry(top, "Common ch", common_var, 0, 4, width=8, help_text='A specified common channel is driven to 0 V during normal measurements (a driven reference, not protective earth). Leave this field empty, not 0, only if a verified external ground/return is already connected. Blank means no common channel is driven. Stop and disconnect before changing channel assignments.')
        self._entry(top, "Read voltage", vread_var, 1, 0, width=10, help_text="Voltage applied during resistance readout. Choose a non-disturbing bias with adequate current signal.", notation=("V", "read", "V", False))
        # Only HRSMU exposes read compliance; retained variables preserve backend signatures.
        if show_gnd_button:
            self._entry(top, "Icomp read (A)", icomp_var, 1, 2, width=12, help_text='HRSMU current compliance during resistance reads. Select a safe device-specific limit.')

        # HRSMU: keep both GND and GND float, stacked in one thin column.
        # WGFMU: show only GND float, because WGFMU GND already finishes by disconnecting.
        if show_gnd_button:
            ttk.Button(top, text="GND", width=9, command=self._manual_gnd_connected_channels, style="Ground.TButton").grid(row=0, column=8, sticky="ew", padx=(18, 4), pady=(4, 2))
            ttk.Button(top, text="GND float", width=9, command=self._manual_gnd_float_force_channel, style="Ground.TButton").grid(row=1, column=8, sticky="ew", padx=(18, 4), pady=(2, 4))
        else:
            ttk.Button(top, text="GND float", width=9, command=self._manual_gnd_float_force_channel, style="Ground.TButton").grid(row=0, column=8, rowspan=2, sticky="nsew", padx=(18, 4), pady=5)

        ttk.Button(top, text="Connect", command=self._manual_connect_b1500).grid(row=0, column=9, sticky="ew", padx=(4, 4), pady=5)
        connect_dot = ttk.Label(top, textvariable=self.connect_indicator_var, foreground=self.connect_indicator_color, font=("TkDefaultFont", 13, "bold"))
        connect_dot.grid(row=0, column=10, sticky="w", padx=(0, 8), pady=5)
        ttk.Button(top, text="Disconnect", command=self._manual_safe_disconnect_b1500, style="Disconnect.TButton").grid(row=1, column=9, sticky="ew", padx=(4, 4), pady=5)
        disconnect_dot = ttk.Label(top, textvariable=self.disconnect_indicator_var, foreground=self.disconnect_indicator_color, font=("TkDefaultFont", 13, "bold"))
        disconnect_dot.grid(row=1, column=10, sticky="w", padx=(0, 8), pady=5)
        self._connection_indicator_labels.extend([connect_dot, disconnect_dot])
        # Fit the supplied connection schematic to both instrument-setting rows.
        schematic = ttk.Frame(top, width=110, height=1)
        schematic.grid(row=0, column=6, rowspan=2, sticky="nsw", padx=(7, 0), pady=2)
        schematic.grid_propagate(False)
        self._fit_gui_image(schematic, "memristor_vertical.png")
        top.columnconfigure(7, weight=1)

    def _build_save_settings(self, parent, device_var, file_var, directory_var) -> None:
        save_frame = ttk.LabelFrame(parent, text="Save settings")
        save_frame.pack(fill="x", padx=0, pady=(0, 8))
        self._entry(save_frame, "Device ID", device_var, 0, 0, width=18)
        self._entry(save_frame, "File name", file_var, 0, 2, width=18,
                    help_text=("HRSMU: repeat any basename to save without overwriting (name.csv, name_001.csv, etc.). "
                               "For forming sweeps use form; Merge Forms combines at least two CSVs containing 'form' "
                               "(case-insensitive) from the HRSMU directory into MF.csv." if file_var is self.file_name_var else
                               "ISPP and endurance protect the main CSV against name collisions by adding _001, _002, etc. "
                               "Standalone WGFMU R-t overwrites the exact filename. Merge Forms uses the HRSMU directory; "
                               "save forming sweeps there using form as basename."))
        ttk.Label(save_frame, text="Directory").grid(row=1, column=0, sticky="w", padx=8, pady=5)
        ttk.Entry(save_frame, textvariable=directory_var, width=60).grid(row=1, column=1, columnspan=5, sticky="we", padx=8, pady=5)
        ttk.Button(save_frame, text="Browse directory", command=lambda v=directory_var: self._browse_directory_for(v)).grid(row=1, column=6, sticky="w", padx=8, pady=5)
        ttk.Button(save_frame, text="Save Data", command=self._save_data).grid(row=0, column=6, sticky="ew", padx=8, pady=5)
        if not hasattr(self, "save_check_var"):
            self.save_check_var = tk.StringVar(value="")
        ttk.Label(save_frame, textvariable=self.save_check_var, foreground="green", font=("TkDefaultFont", 14, "bold")).grid(row=0, column=7, sticky="w", padx=2, pady=5)
        ttk.Button(save_frame, text="Save Figures", command=self._save_figures).grid(row=0, column=8, sticky="ew", padx=8, pady=5)
        if not hasattr(self, "fig_check_var"):
            self.fig_check_var = tk.StringVar(value="")
        ttk.Label(save_frame, textvariable=self.fig_check_var, foreground="green", font=("TkDefaultFont", 14, "bold")).grid(row=0, column=9, sticky="w", padx=2, pady=5)
        merge_row = ttk.Frame(save_frame)
        merge_row.grid(row=1, column=8, sticky="ew", padx=8, pady=5)
        ttk.Button(merge_row, text="Merge Forms", command=self._merge_form_files).pack(side="left", fill="x", expand=True)
        self._help_marker(merge_row, "Merges at least two CSV files containing 'form' (case-insensitive) from the HRSMU save directory into MF.csv, overwriting any existing MF.csv. Offers to delete originals; back up first.").pack(side="left", padx=(2, 0))
        save_frame.columnconfigure(5, weight=1)

    def _build_wgfmu_rtargets_section(self, parent) -> None:
        container = ttk.Frame(parent)
        container.pack(fill="both", expand=True, padx=2, pady=2)

        target_frame = ttk.LabelFrame(container, text="R target generation / read timing")
        pulse_frame = ttk.LabelFrame(container, text="Pulse settings")
        tol_frame = ttk.LabelFrame(container, text="Coarse / fine ISPP")

        target_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 5), pady=2)
        pulse_frame.grid(row=0, column=1, sticky="nsew", padx=5, pady=2)
        tol_frame.grid(row=0, column=2, sticky="nsew", padx=(5, 0), pady=2)
        container.columnconfigure((0, 1, 2), weight=1)

        mode_row = ttk.Frame(target_frame)
        mode_row.grid(row=0, column=0, columnspan=4, sticky="w", padx=8, pady=(5, 2))
        ttk.Label(mode_row, text="Targets:").pack(side="left", padx=(0, 2))
        self._help_marker(mode_row, "Choose one resistance, a comma-separated list, or a generated linear/logarithmic range in ohms. Check the target preview before starting.").pack(side="left", padx=(0, 4))
        for value, text in (("single", "single"), ("manual", "manual Rs"), ("range", "range")):
            ttk.Radiobutton(
                mode_row,
                text=text,
                value=value,
                variable=self.wgfmu_target_mode_var,
                command=self._update_wgfmu_target_mode_visibility,
            ).pack(side="left", padx=(2, 8))

        self.wgfmu_single_frame = ttk.Frame(target_frame)
        self.wgfmu_single_frame.grid(row=1, column=0, columnspan=4, sticky="we", padx=8, pady=2)
        ttk.Label(self.wgfmu_single_frame, text="R (Ω)").grid(row=0, column=0, sticky="w")
        ttk.Entry(self.wgfmu_single_frame, textvariable=self.wgfmu_single_r_var, width=18).grid(row=1, column=0, sticky="w", pady=(1, 0))

        self.wgfmu_manual_frame = ttk.Frame(target_frame)
        self.wgfmu_manual_frame.grid(row=1, column=0, columnspan=4, sticky="we", padx=8, pady=2)
        ttk.Label(self.wgfmu_manual_frame, text="Rs comma separated (Ω)").grid(row=0, column=0, sticky="w")
        ttk.Entry(self.wgfmu_manual_frame, textvariable=self.wgfmu_manual_rs_var, width=34).grid(row=1, column=0, sticky="we", pady=(1, 0))
        self.wgfmu_manual_frame.columnconfigure(0, weight=1)

        self.wgfmu_range_frame = ttk.Frame(target_frame)
        self.wgfmu_range_frame.grid(row=1, column=0, columnspan=4, sticky="we", padx=8, pady=2)
        for col, label in enumerate(("Min. (Ω)", "Max. (Ω)", "points")):
            ttk.Label(self.wgfmu_range_frame, text=label).grid(row=0, column=col, sticky="w", padx=(0 if col == 0 else 6, 2))
        ttk.Entry(self.wgfmu_range_frame, textvariable=self.wgfmu_lrs_var, width=10).grid(row=1, column=0, sticky="w", padx=(0, 6))
        ttk.Entry(self.wgfmu_range_frame, textvariable=self.wgfmu_hrs_var, width=10).grid(row=1, column=1, sticky="w", padx=(0, 6))
        ttk.Entry(self.wgfmu_range_frame, textvariable=self.wgfmu_n_target_points_var, width=7).grid(row=1, column=2, sticky="w")
        spacing_row = ttk.Frame(self.wgfmu_range_frame)
        spacing_row.grid(row=2, column=0, columnspan=3, sticky="w")
        ttk.Radiobutton(spacing_row, text="Log spacing", variable=self.ispp_spacing_var, value="log").pack(side="left")
        ttk.Radiobutton(spacing_row, text="Linear spacing", variable=self.ispp_spacing_var, value="linear").pack(side="left")

        self._entry(target_frame, 'Max. cycles', self.target_ncycles_var, 2, 0, width=10, help_text='Maximum programming attempts per target; reaching this limit does not mean convergence.', notation=('N', 'max', '', False))
        self._entry(target_frame, 'Read settle', self.read_settle_var, 3, 0, width=10, help_text='Delay after reaching read bias before the first current measurement.', notation=('t', 'settle', 's', False))
        self._entry(target_frame, 'Edge time', self.edge_time_var, 5, 0, width=10, help_text='Programmed rise or fall duration of a waveform edge.', notation=('t', 'edge', 's', False))
        self._entry(target_frame, 'Averaging time', self.averaging_time_var, 6, 0, width=10, help_text='Integration duration of each read event.', notation=('t', 'avg', 's', False))
        self._entry(target_frame, 'Sample period', self.sample_period_var, 7, 0, width=10, help_text='Time between successive current read events; must accommodate integration time.', notation=('t', 'sample', 's', False))
        self._entry(target_frame, 'Read samples', self.n_read_samples_var, 8, 0, width=10, help_text='Number of read events used to estimate resistance from mean current.', notation=('N', 'read', '', False))

        ttk.Checkbutton(
            target_frame,
            text="Run R-t after each reached R target",
            variable=self.wgfmu_rt_after_r_target_var,
        ).grid(row=9, column=0, columnspan=2, sticky="w", padx=8, pady=5)

        ttk.Label(target_frame, text="Targets").grid(row=10, column=0, sticky="w", padx=8, pady=5)
        ttk.Label(target_frame, textvariable=self.wgfmu_targets_preview_var, wraplength=260).grid(row=10, column=1, sticky="w", padx=8, pady=5)

        button_row = ttk.Frame(target_frame)
        button_row.grid(row=11, column=0, columnspan=2, sticky="ew", padx=8, pady=(8, 10))
        button_row.columnconfigure((0, 1), weight=1)
        self.wgfmu_start_button = ttk.Button(button_row, text="Start ISPP", command=self._start_wgfmu_targeting)
        self.wgfmu_start_button.grid(row=0, column=0, sticky="ew", padx=(0, 4))
        self.wgfmu_interrupt_button = ttk.Button(button_row, text="Interrupt safely", command=self._interrupt_wgfmu_targeting, state="disabled", style="SafeBlue.TButton")
        self.wgfmu_interrupt_button.grid(row=0, column=1, sticky="ew", padx=(4, 0))

        self._entry(pulse_frame, 'Pulse mag. initial', self.vp_initial_var, 0, 0, width=10, help_text='Starting absolute programming pulse amplitude.', notation=('V', 'p,initial', 'V', True))
        self._entry(pulse_frame, 'Pulse mag. limit', self.vp_abs_limit_var, 1, 0, width=10, help_text='Maximum allowed absolute programming amplitude; not current protection.', notation=('V', 'p,limit', 'V', True))
        self._entry(pulse_frame, 'Pulse width', self.pulse_width_var, 2, 0, width=10, help_text='Duration at the programmed write voltage, excluding rise and fall edges.', notation=('t', 'pulse', 's', False))
        self._entry(tol_frame, 'Coarse tolerance', self.fine_window_frac_var, 0, 0, width=10, help_text='Absolute fractional resistance error threshold for switching to the fine voltage step.', notation=('ε', 'coarse', '', False))
        self._entry(tol_frame, 'Coarse step', self.vcoarse_var, 1, 0, width=10, help_text='Fixed voltage increment when outside the coarse tolerance band.', notation=('ΔV', 'coarse', 'V', False))
        self._entry(tol_frame, 'Fine tolerance', self.tolerance_frac_var, 2, 0, width=10, help_text='Final acceptance threshold for absolute fractional resistance error. 0.01 means 1%.', notation=('ε', 'fine', '', False))
        self._entry(tol_frame, 'Fine step', self.vfine_var, 3, 0, width=10, help_text='Fixed voltage increment inside the coarse band until the fine tolerance is reached.', notation=('ΔV', 'fine', 'V', False))
        ttk.Label(pulse_frame, text="WGFMU has no programmable current compliance. Use independently verified protection.", foreground="#a51d2d", wraplength=250).grid(row=3, column=0, columnspan=2, padx=8, pady=8)

        self._ispp_illustration(pulse_frame, "ispp_pulses.png", 4)
        self._ispp_illustration(tol_frame, "ispp_flowchart.png", 4)

        for var in (
            self.wgfmu_target_mode_var,
            self.wgfmu_single_r_var,
            self.wgfmu_manual_rs_var,
            self.wgfmu_lrs_var,
            self.wgfmu_hrs_var,
            self.wgfmu_n_target_points_var,
            self.ispp_spacing_var,
        ):
            var.trace_add("write", lambda *_: self._update_wgfmu_targets_preview())
        self._update_wgfmu_target_mode_visibility()

    def _build_publication_notice(self, parent):
        panel = tk.Frame(parent, bg="#fff4f4", highlightbackground="#a51d2d", highlightthickness=2)
        panel.pack(fill="both", expand=True, padx=12, pady=12)
        tk.Label(panel, text="RESEARCH PREVIEW  /  NOT YET AVAILABLE", bg="#fff4f4", fg="#a51d2d", font=("TkDefaultFont", 15, "bold")).pack(pady=(24, 12))
        tk.Label(panel, text="PG-ISPP  |  EDTM 2027", bg="#fff4f4", fg="#a51d2d", font=("TkDefaultFont", 20, "bold")).pack(pady=8)
        tk.Label(panel, text="This research is scheduled for first publication at EDTM 2027 (March 2027, anticipated).\nAfter publication, the GitHub repository will be updated with the complete technical formulation,\nsoftware implementation, example scripts and extended user manual.", bg="#fff4f4", fg="#751521", justify="center", wraplength=680, font=("TkDefaultFont", 11)).pack(padx=16, pady=(8, 24))

    def _set_ispp_spacing(self, mode: str) -> None:
        mode = "linear" if str(mode).lower().startswith("lin") else "log"
        self.ispp_spacing_var.set(mode)
        self.ispp_log_spacing_var.set(mode == "log")
        self.ispp_linear_spacing_var.set(mode == "linear")
        self._update_wgfmu_targets_preview()

    def _build_rt_section(self, parent, samples_var, interval_var, plot_every_var, estimate_var, start_command=None, after_r_target_var=None) -> None:
        rt_frame = ttk.LabelFrame(parent, text="R-t")
        rt_frame.pack(fill="both", expand=True, padx=2, pady=2)
        self._entry(rt_frame, "Samples", samples_var, 0, 0, width=12, help_text='Number of resistance samples requested for the R-t acquisition.')
        self._entry(rt_frame, "Interval (s)", interval_var, 1, 0, width=12, help_text='Requested time between resistance readings; actual timestamps may differ because of acquisition and host overhead.')
        self._entry(rt_frame, "Refresh plot points", plot_every_var, 2, 0, width=12, help_text='Number of acquired samples between live plot refreshes; not a measurement averaging setting.')
        ttk.Label(rt_frame, text="Estimate").grid(row=3, column=0, sticky="w", padx=8, pady=5)
        ttk.Label(rt_frame, textvariable=estimate_var).grid(row=3, column=1, sticky="w", padx=8, pady=5)
        if after_r_target_var is not None:
            ttk.Checkbutton(rt_frame, text="after R target", variable=after_r_target_var).grid(row=4, column=0, columnspan=2, sticky="w", padx=8, pady=5)
            button_row = 5
        else:
            button_row = 4
        if start_command is None:
            ttk.Button(rt_frame, text="Start", state="disabled").grid(row=button_row, column=0, columnspan=2, sticky="ew", padx=8, pady=12)
        else:
            group = ttk.Frame(rt_frame)
            group.grid(row=button_row, column=0, columnspan=2, sticky="ew", padx=8, pady=12)
            ttk.Button(group, text="Start", command=start_command).pack(side="left", fill="x", expand=True)
            self._help_marker(group, "Starts resistance versus time at the shared read voltage. Choose a non-disturbing bias and a finite acquisition length. Save the retained result promptly.").pack(side="left", padx=(2, 0))

    def _update_estimate_var(self, samples_var: tk.StringVar, interval_var: tk.StringVar, estimate_var: tk.StringVar) -> None:
        try:
            samples = int(samples_var.get())
            interval = float(interval_var.get())
            estimate_var.set(f"{samples * interval:.6g} s")
        except Exception:
            estimate_var.set("invalid")

    def _build_hrsmu_tab(self, parent) -> None:
        content = ttk.Frame(parent)
        content.pack(fill="both", expand=True, padx=0, pady=0)
        self._build_instrument_settings(content, self.address_var, self.force_ch_var, self.common_ch_var, self.vread_var, self.icomp_read_var, self.hold_time_var, self.measure_delay_var)
        self._build_save_settings(content, self.device_id_var, self.file_name_var, self.directory_var)
        middle = ttk.Frame(content)
        middle.pack(fill="x", padx=0, pady=2)
        mode_notebook = ttk.Notebook(middle, style="LowLevel.TNotebook")
        form_tab = ttk.Frame(mode_notebook)
        rt_tab = ttk.Frame(mode_notebook)
        mode_notebook.add(form_tab, text="FORM")
        mode_notebook.add(rt_tab, text="R-t")

        set_frame = ttk.LabelFrame(middle, text="SET")
        reset_frame = ttk.LabelFrame(middle, text="RESET")
        cycle_frame = ttk.LabelFrame(middle, text="SET-RESET cycling")
        plot_frame = ttk.LabelFrame(middle, text="Plotting")
        mode_notebook.grid(row=0, column=0, sticky="nsew", padx=(0, 5))
        set_frame.grid(row=0, column=1, sticky="nsew", padx=5)
        reset_frame.grid(row=0, column=2, sticky="nsew", padx=5)
        cycle_frame.grid(row=0, column=3, sticky="nsew", padx=5)
        plot_frame.grid(row=0, column=4, sticky="nsew", padx=(5, 0))
        middle.columnconfigure((0, 1, 2, 3, 4), weight=1)

        form_frame = ttk.LabelFrame(form_tab, text="FORM")
        form_frame.pack(fill="both", expand=True, padx=2, pady=2)
        self._entry(form_frame, 'Voltage stop', self.vform_stop_var, 0, 0, width=8, help_text='Signed endpoint of the FORM voltage sweep. Choose a device-safe limit.', notation=('V', 'FORM,stop', 'V', False), notation_before=True)
        ttk.Button(form_frame, text="+1 V", width=5, command=lambda: self._increment_vform(1.0)).grid(row=0, column=2, sticky="w", padx=2, pady=5)
        ttk.Button(form_frame, text="+2 V", width=5, command=lambda: self._increment_vform(2.0)).grid(row=0, column=3, sticky="w", padx=2, pady=5)
        self._entry(form_frame, 'Compliance', self.icc_form_var, 1, 0, width=8, help_text='Current compliance during the FORM ramp. A compliance hit can stop acquisition and produce synthetic plateau points in the export.', notation=('I', 'cc,FORM', 'A', False), notation_before=True)
        self._entry(form_frame, 'Voltage step', self.vstep_form_var, 2, 0, width=8, help_text='Positive voltage increment (ΔV) between discrete points of the FORM sweep. The staircase approximates a continuous ramp; smaller steps increase sampling density and acquisition time.', notation=('V', 'step', 'V', False), notation_before=True)
        ttk.Button(form_frame, text="FORM", command=lambda: self._start_measurement("form")).grid(row=3, column=0, columnspan=2, sticky="ew", padx=8, pady=12)

        self._build_rt_section(
            rt_tab,
            self.rt_samples_var,
            self.rt_interval_var,
            self.rt_plot_every_var,
            self.rt_estimate_var,
            start_command=self._start_rt_measurement,
        )
        for var in (self.rt_samples_var, self.rt_interval_var):
            var.trace_add("write", lambda *_: self._update_rt_estimate())
        self._update_rt_estimate()

        self._entry(set_frame, 'Voltage stop', self.vset_stop_var, 0, 0, width=8, help_text='Signed endpoint of the SET voltage sweep. Choose a device-safe limit.', notation=('V', 'SET,stop', 'V', False), notation_before=True)
        self._entry(set_frame, 'Compliance', self.icc_set_var, 1, 0, width=8, help_text='Current compliance during the SET ramp. A compliance hit can stop acquisition and produce synthetic plateau points in the export.', notation=('I', 'cc,SET', 'A', False), notation_before=True)
        self._entry(set_frame, 'Voltage step', self.vstep_set_var, 2, 0, width=8, help_text='Positive voltage increment (ΔV) between discrete points of the SET sweep. The staircase approximates a continuous ramp; smaller steps increase sampling density and acquisition time.', notation=('V', 'step', 'V', False), notation_before=True)
        ttk.Button(set_frame, text="SET", command=lambda: self._start_measurement("set")).grid(row=3, column=0, columnspan=2, sticky="ew", padx=8, pady=12)
        self._entry(reset_frame, 'Voltage stop', self.vreset_stop_var, 0, 0, width=8, help_text='Signed endpoint of the RESET voltage sweep. Choose a device-safe limit.', notation=('V', 'RESET,stop', 'V', False), notation_before=True)
        self._entry(reset_frame, 'Compliance', self.icc_reset_var, 1, 0, width=8, help_text='Current compliance during the RESET ramp. A compliance hit can stop acquisition and produce synthetic plateau points in the export.', notation=('I', 'cc,RESET', 'A', False), notation_before=True)
        self._entry(reset_frame, 'Voltage step', self.vstep_reset_var, 2, 0, width=8, help_text='Positive voltage increment (ΔV) between discrete points of the RESET sweep. The staircase approximates a continuous ramp; smaller steps increase sampling density and acquisition time.', notation=('V', 'step', 'V', False), notation_before=True)
        ttk.Button(reset_frame, text="RESET", command=lambda: self._start_measurement("reset")).grid(row=3, column=0, columnspan=2, sticky="ew", padx=8, pady=12)
        ttk.Label(cycle_frame, text="Uses SET and RESET parameters.").grid(row=0, column=0, columnspan=2, sticky="w", padx=8, pady=5)
        self._entry(cycle_frame, "Number of cycles", self.n_cycles_var, 1, 0, width=12, help_text='Number of complete SET–RESET or FORM–RESET cycles requested.')
        cycle_button_row = ttk.Frame(cycle_frame)
        cycle_button_row.grid(row=2, column=0, columnspan=2, sticky="ew", padx=8, pady=(12, 4))
        cycle_button_row.columnconfigure((0, 1), weight=1)
        self.cycle_start_button = ttk.Button(cycle_button_row, text="SET-RESET cycles", command=lambda: self._start_measurement("cycles"))
        self.cycle_start_button.grid(row=0, column=0, sticky="ew", padx=(0, 4))
        self.cycle_interrupt_button = ttk.Button(cycle_button_row, text="Interrupt safely", command=self._interrupt_set_reset_cycling, state="disabled", style="SafeBlue.TButton")
        self.cycle_interrupt_button.grid(row=0, column=1, sticky="ew", padx=(4, 0))

        form_reset_button_row = ttk.Frame(cycle_frame)
        form_reset_button_row.grid(row=3, column=0, columnspan=2, sticky="ew", padx=8, pady=(4, 12))
        form_reset_button_row.columnconfigure((0, 1), weight=1)
        self.form_reset_start_button = ttk.Button(form_reset_button_row, text="FORM-RESET", command=lambda: self._start_measurement("form_reset_cycles"))
        self.form_reset_start_button.grid(row=0, column=0, sticky="ew", padx=(0, 4))
        self.form_reset_interrupt_button = ttk.Button(form_reset_button_row, text="Interrupt safely", command=self._interrupt_form_reset_cycling, state="disabled", style="SafeBlue.TButton")
        self.form_reset_interrupt_button.grid(row=0, column=1, sticky="ew", padx=(4, 0))
        self._build_plotting_section(plot_frame)
        # The main notebook reserves the height of its tallest page. Use only the
        # spare HRSMU height, without increasing the notebook's requested size.
        ramp_space = ttk.Frame(content, height=1)
        ramp_space.pack(fill="both", expand=True, pady=(4, 0))
        ramp_space.pack_propagate(False)
        self._fit_gui_image(ramp_space, "ramp_transparent.png", center_widget=set_frame, toggleable=True)

    def _build_wgfmu_tab(self, parent) -> None:
        content = ttk.Frame(parent)
        content.pack(fill="x", padx=0, pady=0)
        self._build_instrument_settings(content, self.wgfmu_address_var, self.wgfmu_force_ch_var, self.wgfmu_common_ch_var, self.wgfmu_vread_var, self.wgfmu_icomp_read_var, self.wgfmu_hold_time_var, self.wgfmu_measure_delay_var, show_gnd_button=False)
        self._build_save_settings(content, self.wgfmu_device_id_var, self.wgfmu_file_name_var, self.wgfmu_directory_var)

        middle = ttk.Frame(content)
        middle.pack(fill="x", padx=0, pady=2)

        wgfmu_mode_notebook = ttk.Notebook(middle, style="LowLevel.TNotebook")
        self.wgfmu_mode_notebook = wgfmu_mode_notebook
        rtargets_tab = ttk.Frame(wgfmu_mode_notebook)
        publication_tab = ttk.Frame(wgfmu_mode_notebook)
        endurance_tab = ttk.Frame(wgfmu_mode_notebook)
        wgfmu_rt_tab = ttk.Frame(wgfmu_mode_notebook)
        debug_tab = ttk.Frame(wgfmu_mode_notebook)
        wgfmu_mode_notebook.add(rtargets_tab, text="ISPP")
        # ttk has no portable per-tab background option. A tinted image behind
        # the tab caption keeps native tab selection and keyboard navigation.
        from tkinter import font as tkfont
        tab_font = tkfont.Font(self, font=("TkDefaultFont", 10, "bold"))
        self._publication_tab_tint = tk.PhotoImage(
            master=self, width=tab_font.measure("PG-ISPP") + 32,
            height=tab_font.metrics("linespace") + 6)
        self._publication_tab_tint.put("#f4b9bf", to=(0, 0,
            self._publication_tab_tint.width(), self._publication_tab_tint.height()))
        wgfmu_mode_notebook.add(publication_tab, text="PG-ISPP",
                                image=self._publication_tab_tint, compound="center")
        wgfmu_mode_notebook.add(endurance_tab, text="Endurance")
        wgfmu_mode_notebook.add(wgfmu_rt_tab, text="R-t")
        wgfmu_mode_notebook.add(debug_tab, text="Debug")

        plot_frame = ttk.LabelFrame(middle, text="Plotting")
        wgfmu_mode_notebook.grid(row=0, column=0, sticky="nsew", padx=(0, 5))
        plot_frame.grid(row=0, column=1, sticky="nsew", padx=(5, 0))
        middle.columnconfigure(0, weight=4)
        middle.columnconfigure(1, weight=1)

        self._build_wgfmu_rtargets_section(rtargets_tab)
        self._build_publication_notice(publication_tab)
        wgfmu_mode_notebook.select(rtargets_tab)
        self._update_wgfmu_targets_preview()
        self._build_wgfmu_endurance_section(endurance_tab)
        self._build_wgfmu_debug_section(debug_tab)
        self._last_wgfmu_subtab_name = "ISPP"
        try:
            self.wgfmu_mode_notebook.bind("<<NotebookTabChanged>>", self._on_wgfmu_subtab_changed)
        except Exception:
            pass
        self._build_rt_section(
            wgfmu_rt_tab,
            self.wgfmu_rt_samples_var,
            self.wgfmu_rt_interval_var,
            self.wgfmu_rt_plot_every_var,
            self.wgfmu_rt_estimate_var,
            start_command=self._start_wgfmu_rt_measurement,
            after_r_target_var=None,
        )
        for var in (self.wgfmu_rt_samples_var, self.wgfmu_rt_interval_var):
            var.trace_add("write", lambda *_: self._update_estimate_var(self.wgfmu_rt_samples_var, self.wgfmu_rt_interval_var, self.wgfmu_rt_estimate_var))
        self._update_estimate_var(self.wgfmu_rt_samples_var, self.wgfmu_rt_interval_var, self.wgfmu_rt_estimate_var)
        self._build_plotting_section(plot_frame)


    def _build_wgfmu_endurance_section(self, parent) -> None:
        container = ttk.Frame(parent)
        container.pack(fill="both", expand=True, padx=2, pady=2)

        main_frame = ttk.LabelFrame(container, text="Endurance sequence")
        timing_frame = ttk.LabelFrame(container, text="Read / timing")
        main_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 5), pady=2)
        timing_frame.grid(row=0, column=1, sticky="nsew", padx=(5, 0), pady=2)
        container.columnconfigure((0, 1), weight=1)

        ttk.Label(main_frame, text="One cycle = SET pulse → read R → RESET pulse → read R").grid(row=0, column=0, columnspan=4, sticky="w", padx=8, pady=(6, 2))
        self._entry(main_frame, "N cycles", self.wgfmu_endurance_cycles_var, 1, 0, width=12, help_text='Number of SET/read/RESET/read cycles per run or loop.')
        self._entry(main_frame, "Time between pulses (s)", self.wgfmu_endurance_time_between_var, 2, 0, width=12, help_text='Configured delay between programming pulses; read waveforms and edges also contribute to timing.')
        self._entry(main_frame, "SET width (s)", self.wgfmu_endurance_set_width_var, 3, 0, width=12, help_text='Time at the SET pulse plateau, excluding edges.')
        self._entry(main_frame, "SET magnitude (V)", self.wgfmu_endurance_set_mag_var, 4, 0, width=12, help_text='Signed SET pulse voltage. Verify polarity and external protection; WGFMU has no programmable current compliance.')
        self._entry(main_frame, "RESET width (s)", self.wgfmu_endurance_reset_width_var, 5, 0, width=12, help_text='Time at the RESET pulse plateau, excluding edges.')
        self._entry(main_frame, "RESET magnitude (V)", self.wgfmu_endurance_reset_mag_var, 6, 0, width=12, help_text='Signed RESET pulse voltage. Verify polarity and external protection.')

        options_row = ttk.Frame(main_frame)
        options_row.grid(row=7, column=0, columnspan=4, sticky="w", padx=8, pady=(8, 2))
        ttk.Checkbutton(options_row, text="Auto save", variable=self.wgfmu_endurance_auto_save_var).pack(side="left", padx=(0, 12))
        ttk.Checkbutton(options_row, text="Skip Plot", variable=self.wgfmu_endurance_skip_plot_var).pack(side="left", padx=(0, 12))
        ttk.Checkbutton(options_row, text="Loop", variable=self.wgfmu_endurance_loop_var).pack(side="left", padx=(0, 6))
        ttk.Label(options_row, text="M loops").pack(side="left", padx=(0, 4))
        ttk.Entry(options_row, textvariable=self.wgfmu_endurance_m_loops_var, width=7).pack(side="left", padx=(0, 12))
        ttk.Checkbutton(options_row, text="Loop stop condition", variable=self.wgfmu_endurance_loop_stop_var).pack(side="left", padx=(0, 6))
        ttk.Label(options_row, text="min. ON/OFF").pack(side="left", padx=(0, 4))
        ttk.Entry(options_row, textvariable=self.wgfmu_endurance_min_onoff_var, width=8).pack(side="left")
        self._help_marker(options_row, "Auto save saves completed loop results; Skip Plot suppresses live plotting. Loop repeats up to M loops. The optional stop condition checks the ratio of mean RESET to mean SET resistance before another loop, not an emergency per-cycle limit.").pack(side="left", padx=(2, 0))

        button_row = ttk.Frame(main_frame)
        button_row.grid(row=8, column=0, columnspan=2, sticky="ew", padx=8, pady=(10, 10))
        button_row.columnconfigure((0, 1), weight=1)
        start_group = ttk.Frame(button_row)
        start_group.grid(row=0, column=0, sticky="ew", padx=(0, 4))
        self.wgfmu_endurance_start_button = ttk.Button(start_group, text="Start endurance", command=self._start_wgfmu_endurance)
        self.wgfmu_endurance_start_button.pack(side="left", fill="x", expand=True)
        self._help_marker(start_group, 'Starts fixed SET/read/RESET/read cycling using the configured block and loop settings.').pack(side="left", padx=(2, 0))
        self.wgfmu_endurance_interrupt_button = ttk.Button(button_row, text="Interrupt safely", command=self._interrupt_wgfmu_endurance, state="disabled", style="SafeBlue.TButton")
        self.wgfmu_endurance_interrupt_button.grid(row=0, column=1, sticky="ew", padx=(4, 0))

        self._entry(timing_frame, "Read settle (s)", self.wgfmu_endurance_read_settle_var, 0, 0, width=12, help_text='Delay at read bias before current acquisition.')
        self._entry(timing_frame, "Edge time (s)", self.wgfmu_endurance_edge_var, 1, 0, width=12, help_text='Duration of each programmed rising or falling voltage edge.')
        self._entry(timing_frame, "Averaging time (s)", self.wgfmu_endurance_averaging_var, 2, 0, width=12, help_text='Integration duration of each current read event.')
        self._entry(timing_frame, "Sample period (s)", self.wgfmu_endurance_sample_period_var, 3, 0, width=12, help_text='Separation between current read events; must accommodate integration time.')
        self._entry(timing_frame, "N read samples", self.wgfmu_endurance_n_read_var, 4, 0, width=12, help_text='Number of current read events used for each resistance estimate.')
        self._entry(timing_frame, "Update every N cycles", self.wgfmu_endurance_update_every_var, 5, 0, width=12, help_text='Cycles per execution/update block. Larger blocks reduce overhead but delay plot updates and safe interruption.')
        ttk.Label(
            timing_frame,
            text="Larger blocks reduce WGFMU communication overhead; live plot and safe interrupt update between blocks.",
            wraplength=320,
        ).grid(row=6, column=0, columnspan=4, sticky="w", padx=8, pady=(2, 8))

    def _build_wgfmu_debug_section(self, parent) -> None:
        container = ttk.Frame(parent)
        container.pack(fill="x", padx=8, pady=8)

        info = ttk.Label(
            container,
            text="WGFMU debug operations are one-shot: open session, apply requested waveform, return to 0 V, initialize, close session.",
            wraplength=650,
        )
        info.grid(row=0, column=0, columnspan=6, sticky="w", padx=4, pady=(0, 8))

        dc_frame = ttk.LabelFrame(container, text="DC debug")
        dc_frame.grid(row=1, column=0, columnspan=6, sticky="ew", padx=4, pady=4)
        self._entry(dc_frame, "Channel", self.wgfmu_debug_channel_var, 0, 0, width=8, help_text='WGFMU channel used for diagnostics, independent of the shared force channel.')
        self._entry(dc_frame, "DC V", self.wgfmu_debug_dc_var, 0, 2, width=12, help_text='Signed DC test voltage; use a protected load and verify the actual waveform.')
        self._entry(dc_frame, "Hold (s)", self.wgfmu_debug_hold_var, 0, 4, width=10, help_text='Duration of the DC output before cleanup and session closure.')
        ttk.Button(dc_frame, text="Refresh", command=self._start_wgfmu_debug_dc_refresh).grid(row=0, column=6, sticky="ew", padx=8, pady=5)
        ttk.Button(dc_frame, text="GND", command=self._start_wgfmu_debug_gnd).grid(row=0, column=7, sticky="ew", padx=8, pady=5)

        pulse_frame = ttk.LabelFrame(container, text="Pulse debug")
        pulse_frame.grid(row=2, column=0, columnspan=6, sticky="ew", padx=4, pady=8)
        self._entry(pulse_frame, "N", self.wgfmu_debug_pulse_n_var, 0, 0, width=8, help_text='Number of diagnostic pulses in the train.')
        self._entry(pulse_frame, "Period (s)", self.wgfmu_debug_pulse_period_var, 0, 2, width=12, help_text='Time between pulse starts; must be at least pulse width plus twice the edge time.')
        self._entry(pulse_frame, "Magnitude (V)", self.wgfmu_debug_pulse_mag_var, 1, 0, width=12, help_text='Signed amplitude of each diagnostic pulse.')
        self._entry(pulse_frame, "Width (s)", self.wgfmu_debug_pulse_width_var, 1, 2, width=12, help_text='Duration of the pulse plateau, excluding edges.')
        self._entry(pulse_frame, "Edge (s)", self.wgfmu_debug_pulse_edge_var, 1, 4, width=12, help_text='Duration of each rising and falling edge.')
        group = ttk.Frame(pulse_frame)
        group.grid(row=1, column=6, columnspan=2, sticky="ew", padx=8, pady=5)
        ttk.Button(group, text='Apply pulses', command=self._start_wgfmu_debug_pulses).pack(side="left", fill="x", expand=True)
        self._help_marker(group, 'Executes the diagnostic pulse train, then returns to zero and closes the session.').pack(side="left", padx=(2, 0))

        for i in range(8):
            dc_frame.columnconfigure(i, weight=1)
            pulse_frame.columnconfigure(i, weight=1)

    def _on_wgfmu_subtab_changed(self, _event=None) -> None:
        old = getattr(self, "_last_wgfmu_subtab_name", "ISPP")
        new = self._active_wgfmu_subtab_name()
        self._last_wgfmu_subtab_name = new
        try:
            self._update_wgfmu_targets_preview()
        except Exception:
            pass
        if old == "Debug" and new != "Debug":
            self._start_wgfmu_debug_gnd(reason="leaving Debug subtab")

    def _debug_params_from_ui(self) -> debug_backend.Params:
        return debug_backend.Params(
            address=self.wgfmu_address_var.get().strip(),
            dll_path=None,
            force_channel=self._optional_int_from(self.wgfmu_force_ch_var, 'WGFMU force channel') or 101,
            common_channel=self._optional_int_from(self.wgfmu_common_ch_var, 'WGFMU common channel'),
            edge_time_s=self._float_from(self.wgfmu_debug_pulse_edge_var, "debug edge time"),
        )

    def _start_wgfmu_debug_dc_refresh(self) -> None:
        if self.worker is not None and self.worker.is_alive():
            messagebox.showwarning("Measurement running", "A measurement/debug action is already running.")
            return
        try:
            p = self._debug_params_from_ui()
            channel = int(float(self.wgfmu_debug_channel_var.get()))
            voltage = self._float_from(self.wgfmu_debug_dc_var, "debug DC voltage")
            hold_s = self._float_from(self.wgfmu_debug_hold_var, "debug DC hold")
        except Exception as exc:
            messagebox.showerror("Invalid WGFMU debug input", str(exc))
            return
        self.last_wgfmu_address = p.address
        self.last_wgfmu_force_ch = int(p.force_channel)
        self.last_wgfmu_common_ch = int(p.common_channel)
        self.wgfmu_used_since_hrsmu_reset = True
        self.status_var.set("WGFMU debug DC")
        self._append_log(f"WGFMU Debug Refresh: channel {channel}, {voltage:+.6g} V for {hold_s:g} s, then 0 V/initialize/close.")
        try:
            self._prepare_before_wgfmu(
                p.address,
                h_force=int(self.force_ch_var.get() or 2),
                h_common=self._optional_int_from(self.common_ch_var, 'common channel'),
                w_force=int(p.force_channel),
                w_common=None if p.common_channel is None else int(p.common_channel),
            )
        except Exception as exc:
            self._append_log(f"WARNING: WGFMU debug preparation failed; continuing: {exc}")

        def wrapped() -> None:
            try:
                debug_backend.dc_force_then_close(p, channel=channel, voltage_v=voltage, hold_s=hold_s)
                self._thread_log("WGFMU Debug DC complete; session initialized and closed.")
                self._thread_progress(100, "WGFMU Debug DC complete")
            except Exception as exc:
                self._thread_publish("error", {"message": str(exc), "traceback": traceback.format_exc()})
        self.worker = threading.Thread(target=wrapped, daemon=True)
        self.worker.start()

    def _start_wgfmu_debug_gnd(self, reason: str = "manual GND") -> None:
        if self.worker is not None and self.worker.is_alive():
            self._append_log(f"WGFMU Debug GND skipped during active operation ({reason}).")
            return
        try:
            p = self._debug_params_from_ui()
            channels = tuple(dict.fromkeys(ch for ch in (p.force_channel, p.common_channel, int(float(self.wgfmu_debug_channel_var.get()))) if ch is not None))
        except Exception as exc:
            self._append_log(f"WGFMU Debug GND skipped due to invalid input: {exc}")
            return
        self.last_wgfmu_address = p.address
        self.last_wgfmu_force_ch = int(p.force_channel)
        self.last_wgfmu_common_ch = None if p.common_channel is None else int(p.common_channel)
        self.wgfmu_used_since_hrsmu_reset = True
        self.status_var.set("WGFMU debug GND")
        self._append_log(f"WGFMU Debug GND ({reason}): grounding channels {channels}, then initialize/close.")
        try:
            self._prepare_before_wgfmu(
                p.address,
                h_force=int(self.force_ch_var.get() or 2),
                h_common=self._optional_int_from(self.common_ch_var, 'common channel'),
                w_force=int(p.force_channel),
                w_common=None if p.common_channel is None else int(p.common_channel),
            )
        except Exception as exc:
            self._append_log(f"WARNING: WGFMU debug preparation failed; continuing: {exc}")

        def wrapped() -> None:
            try:
                debug_backend.ground_then_close(p, channels=channels)
                self._thread_log("WGFMU Debug GND complete; session initialized and closed.")
                self._thread_progress(100, "WGFMU Debug GND complete")
            except Exception as exc:
                self._thread_publish("error", {"message": str(exc), "traceback": traceback.format_exc()})
        self.worker = threading.Thread(target=wrapped, daemon=True)
        self.worker.start()

    def _start_wgfmu_debug_pulses(self) -> None:
        if self.worker is not None and self.worker.is_alive():
            messagebox.showwarning("Measurement running", "A measurement/debug action is already running.")
            return
        try:
            p = self._debug_params_from_ui()
            channel = int(float(self.wgfmu_debug_channel_var.get()))
            n = int(float(self.wgfmu_debug_pulse_n_var.get()))
            period = self._float_from(self.wgfmu_debug_pulse_period_var, "debug pulse period")
            mag = self._float_from(self.wgfmu_debug_pulse_mag_var, "debug pulse magnitude")
            width = self._float_from(self.wgfmu_debug_pulse_width_var, "debug pulse width")
            edge = self._float_from(self.wgfmu_debug_pulse_edge_var, "debug pulse edge time")
        except Exception as exc:
            messagebox.showerror("Invalid WGFMU debug input", str(exc))
            return
        self.last_wgfmu_address = p.address
        self.last_wgfmu_force_ch = int(p.force_channel)
        self.last_wgfmu_common_ch = int(p.common_channel)
        self.wgfmu_used_since_hrsmu_reset = True
        self.status_var.set("WGFMU debug pulses")
        self._append_log(f"WGFMU Debug pulses: channel {channel}, N={n}, V={mag:+.6g}, period={period:g}s, width={width:g}s, edge={edge:g}s; final 0 V/initialize/close.")
        try:
            self._prepare_before_wgfmu(
                p.address,
                h_force=int(self.force_ch_var.get() or 2),
                h_common=self._optional_int_from(self.common_ch_var, 'common channel'),
                w_force=int(p.force_channel),
                w_common=None if p.common_channel is None else int(p.common_channel),
            )
        except Exception as exc:
            self._append_log(f"WARNING: WGFMU debug preparation failed; continuing: {exc}")

        def wrapped() -> None:
            try:
                debug_backend.pulses_then_close(p, channel=channel, n_pulses=n, magnitude_v=mag, period_s=period, width_s=width, edge_time_s=edge)
                self._thread_log("WGFMU Debug pulses complete; session initialized and closed.")
                self._thread_progress(100, "WGFMU Debug pulses complete")
            except Exception as exc:
                self._thread_publish("error", {"message": str(exc), "traceback": traceback.format_exc()})
        self.worker = threading.Thread(target=wrapped, daemon=True)
        self.worker.start()

    def _build_plotting_section(self, plot_frame) -> None:
        ttk.Checkbutton(plot_frame, text="Points only", variable=self.plot_points_var, command=lambda: self._set_plot_mode("points")).grid(row=0, column=0, sticky="w", padx=8, pady=5)
        ttk.Checkbutton(plot_frame, text="Line only", variable=self.plot_line_var, command=lambda: self._set_plot_mode("line")).grid(row=1, column=0, sticky="w", padx=8, pady=5)
        ttk.Checkbutton(plot_frame, text="Line + points", variable=self.plot_linepoints_var, command=lambda: self._set_plot_mode("linepoints")).grid(row=2, column=0, sticky="w", padx=8, pady=5)

    def _build_tia_tab(self, parent) -> None:
        frame = ttk.Frame(parent)
        frame.pack(fill="both", expand=True, padx=10, pady=10)

        header = ttk.Frame(frame)
        header.pack(fill="x", pady=(0, 6))
        ttk.Label(header, text="Other active").pack(side="left")
        active_label = ttk.Label(
            header,
            textvariable=self.tia_active_indicator_var,
            foreground=self.tia_active_indicator_color,
            font=("TkDefaultFont", 16, "bold"),
        )
        active_label.pack(side="left", padx=(6, 0))
        self.tia_active_indicator_labels.append(active_label)

        instr = ttk.LabelFrame(frame, text="Other instrument / channel assignment")
        instr.pack(fill="x", pady=(0, 8))
        self._entry(instr, "VISA address", self.tia_address_var, 0, 0, width=24, help_text='VISA resource address of the B1500A used for the Other tools.')
        self._entry(instr, "P1 HRSMU channel", self.tia_p0_ch_var, 0, 2, width=8, help_text='HRSMU channel supplying the P1 DC or alternating bias.')
        self._entry(instr, "OUT1 HRSMU channel", self.tia_out_ch_var, 0, 4, width=8, help_text='HRSMU channel measuring OUT1 voltage. Use a distinct verified channel.')
        self._entry(instr, "P2 channel", self.tia_ls1_ch_var, 0, 6, width=8, help_text='HRSMU channel driving the two-level P2 signal.')
        self._entry(instr, "Icomp HRSMU (A)", self.tia_icomp_var, 1, 0, width=12, help_text='Current compliance for HRSMU voltage drive in Other.')
        self._entry(instr, "Settle HRSMU (s)", self.tia_settle_var, 1, 2, width=12, help_text='Settling delay used by HRSMU bias/control operations.')
        group = ttk.Frame(instr)
        group.grid(row=1, column=6, columnspan=2, sticky="ew", padx=8, pady=5)
        ttk.Button(group, text='Zero / Disconnect', command=self._tia_zero_disconnect).pack(side="left", fill="x", expand=True)
        self._help_marker(group, 'Requests zero output and disconnection of the Other channels. Independently verify the instrument state.').pack(side="left", padx=(2, 0))

        p0 = ttk.LabelFrame(frame, text="P1 DC bias")
        p0.pack(fill="x", pady=(0, 8))
        self._entry(p0, "P1 voltage (V)", self.tia_p0_voltage_var, 0, 0, width=14, help_text='Constant P1 voltage applied by Refresh.')
        ttk.Button(p0, text="Refresh", command=self._tia_refresh_p0).grid(row=0, column=2, sticky="ew", padx=8, pady=5)
        ttk.Button(p0, text="GND", command=self._tia_gnd_p0, style="Ground.TButton").grid(row=0, column=3, sticky="ew", padx=8, pady=5)
        ttk.Label(p0, text="Current applied voltage").grid(row=0, column=4, sticky="w", padx=8, pady=5)
        ttk.Label(p0, textvariable=self.tia_p0_applied_var, width=16).grid(row=0, column=5, sticky="w", padx=8, pady=5)

        ttk.Separator(p0, orient="horizontal").grid(row=1, column=0, columnspan=6, sticky="ew", padx=8, pady=(4, 6))
        self._entry(p0, "Square high (V)", self.tia_p0_square_high_var, 2, 0, width=12, help_text='High level of the host-driven alternating P1 bias.')
        self._entry(p0, "Square low (V)", self.tia_p0_square_low_var, 2, 2, width=12, help_text='Low level of the host-driven alternating P1 bias.')
        self._entry(p0, "Width / half-period (s)", self.tia_p0_square_width_var, 2, 4, width=12, help_text='Nominal dwell at each level; full nominal period is twice this value. Host overhead affects actual timing.')
        self.tia_p0_square_start_button = ttk.Button(p0, text="Start square", command=self._tia_start_p0_square)
        self.tia_p0_square_start_button.grid(row=3, column=0, columnspan=2, sticky="ew", padx=8, pady=5)
        self.tia_p0_square_stop_button = ttk.Button(p0, text="Stop square", command=self._tia_stop_p0_square, state="disabled")
        self.tia_p0_square_stop_button.grid(row=3, column=2, columnspan=2, sticky="ew", padx=8, pady=5)
        ttk.Label(p0, textvariable=self.tia_p0_square_status_var, width=28).grid(row=3, column=4, columnspan=2, sticky="w", padx=8, pady=5)

        ls1 = ttk.LabelFrame(frame, text="P2 HI/LO control")
        ls1.pack(fill="x", pady=(0, 8))
        self._entry(ls1, "HI voltage (V)", self.tia_on_voltage_var, 0, 0, width=14, help_text='P2 voltage applied by HI.')
        self._entry(ls1, "LO voltage (V)", self.tia_off_voltage_var, 0, 2, width=14, help_text='P2 voltage applied by LO.')
        self.tia_on_button = tk.Button(ls1, text="HI", width=12, command=self._tia_set_on)
        self.tia_on_button.grid(row=1, column=0, columnspan=2, sticky="ew", padx=8, pady=8)
        self.tia_off_button = tk.Button(ls1, text="LO", width=12, command=self._tia_set_off)
        self.tia_off_button.grid(row=1, column=2, columnspan=2, sticky="ew", padx=8, pady=8)
        ttk.Label(ls1, text="State").grid(row=1, column=4, sticky="w", padx=8, pady=5)
        ttk.Label(ls1, textvariable=self.tia_ls1_state_var, width=24).grid(row=1, column=5, sticky="w", padx=8, pady=5)

        out = ttk.LabelFrame(frame, text="OUT1 channel (HRSMU V monitor)")
        out.pack(fill="both", expand=True, pady=(0, 8))
        out_tabs = ttk.Notebook(out, style="LowLevel.TNotebook")
        out_tabs.pack(fill="x", expand=False, padx=6, pady=6)
        ttv_tab = ttk.Frame(out_tabs)
        mm10_tab = ttk.Frame(out_tabs)
        out_tabs.add(ttv_tab, text="Sampling (TTV)")
        out_tabs.add(mm10_tab, text="Continuous (MM10)")

        # Common OUT monitor settings for both methods.
        common = ttk.LabelFrame(out, text="OUT1 monitor common settings")
        common.pack(fill="x", padx=6, pady=(0, 6))
        self._entry(common, "V compliance (V)", self.tia_out_vcomp_var, 0, 0, width=10, help_text='Voltage compliance of the OUT1 measurement configuration; select a safe value for the circuit.')
        ttk.Checkbutton(
            common,
            text="Auto voltage range",
            variable=self.tia_out_vrange_auto_var,
            command=self._tia_update_vrange_controls,
        ).grid(row=0, column=2, sticky="w", padx=8, pady=5)
        range_label = ttk.Frame(common)
        range_label.grid(row=0, column=3, sticky="w", padx=8, pady=5)
        ttk.Label(range_label, text="Manual range").pack(side="left")
        self._help_marker(range_label, "Auto range selects a measurement range automatically. Manual range selects the configured fixed or limited-auto range; choose sufficient headroom for voltage excursions.").pack(side="left", padx=(2, 0))
        self.tia_out_vrange_combo = ttk.Combobox(
            common,
            textvariable=self.tia_out_vrange_var,
            values=list(getattr(tia_backend, "HRSMU_VOLTAGE_RANGE_LABELS", [
                "Auto ranging", "0.5 V limited auto", "2 V limited auto", "5 V limited auto",
                "20 V limited auto", "40 V limited auto", "100 V limited auto",
                "Fixed ±0.5 V", "Fixed ±2 V", "Fixed ±5 V",
                "Fixed ±20 V", "Fixed ±40 V", "Fixed ±100 V",
            ])),
            width=20,
            state="disabled",
        )
        self.tia_out_vrange_combo.grid(row=0, column=4, sticky="w", padx=8, pady=5)
        try:
            self.tia_out_vrange_combo.bind("<<ComboboxSelected>>", lambda _e: self._tia_update_vrange_controls())
        except Exception:
            pass
        ttk.Label(common, textvariable=self.tia_out_vrange_status_var, width=28).grid(row=0, column=5, sticky="w", padx=8, pady=5)
        ttk.Label(common, text="Last plotted V").grid(row=1, column=0, sticky="w", padx=8, pady=5)
        ttk.Label(common, textvariable=self.tia_out_voltage_var, width=18).grid(row=1, column=1, sticky="w", padx=8, pady=5)
        self._tia_update_vrange_controls()

        adc_frame = ttk.LabelFrame(out, text="OUT1 monitor ADC type")
        adc_frame.pack(fill="x", padx=6, pady=(0, 6))
        ttk.Checkbutton(adc_frame, text="Fast (0)", variable=self.tia_out_adc_fast_var, command=lambda: self._tia_select_adc_type(0)).grid(row=0, column=0, sticky="w", padx=8, pady=5)
        ttk.Checkbutton(adc_frame, text="High res. medium (1)", variable=self.tia_out_adc_medium_var, command=lambda: self._tia_select_adc_type(1)).grid(row=0, column=1, sticky="w", padx=8, pady=5)
        ttk.Checkbutton(adc_frame, text="High res. slow (2)", variable=self.tia_out_adc_slow_var, command=lambda: self._tia_select_adc_type(2)).grid(row=0, column=2, sticky="w", padx=8, pady=5)

        self._help_marker(adc_frame, "Select one ADC mode. High-resolution modes trade measurement speed for resolution; actual integration timing depends on the instrument settings.").grid(row=0, column=3, sticky="w", padx=2)

        # Sampling (TTV) subtab: interactive periodic spot reads.
        self._entry(ttv_tab, "Sample interval (s)", self.tia_out_ttv_interval_var, 0, 0, width=12, help_text='Requested interval between host-controlled voltage spot reads.')
        self._entry(ttv_tab, "Plot every N samples", self.tia_out_ttv_plot_every_var, 0, 2, width=10, help_text='Number of acquired samples between live plot refreshes.')
        group = ttk.Frame(ttv_tab)
        group.grid(row=1, column=0, sticky="ew", padx=8, pady=5)
        ttk.Button(group, text='Start Sampling', command=self._tia_start_out_ttv).pack(side="left", fill="x", expand=True)
        self._help_marker(group, 'Starts repeated host-controlled OUT1 voltage readings (TTV).').pack(side="left", padx=(2, 0))
        ttk.Button(ttv_tab, text="Stop", command=self._tia_stop_out_measurement).grid(row=1, column=1, sticky="ew", padx=8, pady=5)
        ttk.Button(ttv_tab, text="Save", command=self._tia_save_out_hrsmu).grid(row=1, column=2, sticky="ew", padx=8, pady=5)

        # Continuous (MM10) subtab: finite internally-timed sampling chunk.
        self._entry(mm10_tab, "Duration (s)", self.tia_out_mm10_duration_var, 0, 0, width=12, help_text='Requested duration of internally timed finite OUT1 acquisition.')
        self._entry(mm10_tab, "Sample interval (s)", self.tia_out_mm10_interval_var, 0, 2, width=12, help_text='Requested interval between internally timed voltage samples.')
        ttk.Label(mm10_tab, text="Calculated points").grid(row=1, column=0, sticky="w", padx=8, pady=5)
        ttk.Label(mm10_tab, textvariable=self.tia_out_mm10_npoints_var, width=12).grid(row=1, column=1, sticky="w", padx=8, pady=5)
        group = ttk.Frame(mm10_tab)
        group.grid(row=2, column=0, sticky="ew", padx=8, pady=5)
        ttk.Button(group, text='Start Continuous', command=self._tia_start_out_mm10).pack(side="left", fill="x", expand=True)
        self._help_marker(group, 'Starts finite internally timed OUT1 voltage acquisition (MM10).').pack(side="left", padx=(2, 0))
        ttk.Button(mm10_tab, text="Stop", command=self._tia_stop_out_measurement).grid(row=2, column=1, sticky="ew", padx=8, pady=5)
        ttk.Button(mm10_tab, text="Save", command=self._tia_save_out_hrsmu).grid(row=2, column=2, sticky="ew", padx=8, pady=5)
        for var in (self.tia_out_mm10_duration_var, self.tia_out_mm10_interval_var):
            var.trace_add("write", lambda *_: self._tia_update_mm10_points_label())
        self._tia_update_mm10_points_label()

        self._tia_update_lights(None)
        self._update_tia_active_indicator()

    def _tia_select_adc_type(self, adc_type: int) -> None:
        """Mutually exclusive ADC-type check boxes for TIA OUT monitoring."""
        try:
            adc = int(adc_type)
        except Exception:
            adc = 1
        if adc not in (0, 1, 2):
            adc = 1
        self.tia_out_adc_type_var.set(adc)
        self.tia_out_adc_fast_var.set(adc == 0)
        self.tia_out_adc_medium_var.set(adc == 1)
        self.tia_out_adc_slow_var.set(adc == 2)
        # Keep older string variables synchronized for any compatibility code.
        self.tia_out_mm10_adc_var.set(str(adc))
        self.tia_out_mm10_ait_var.set("1")

    def _tia_adc_type_label(self) -> str:
        try:
            adc = int(self.tia_out_adc_type_var.get())
        except Exception:
            adc = 1
        if adc == 0:
            return "Fast (0)"
        if adc == 2:
            return "High res. slow (2)"
        return "High res. medium (1)"

    def _tia_update_vrange_controls(self) -> None:
        """Enable/disable the manual OUT voltage-range dropdown and update label."""
        auto = bool(self.tia_out_vrange_auto_var.get())
        combo = getattr(self, "tia_out_vrange_combo", None)
        if combo is not None:
            try:
                combo.configure(state="disabled" if auto else "readonly")
            except Exception:
                pass
        if auto:
            self.tia_out_vrange_status_var.set("Auto ranging (code 0)")
        else:
            try:
                code = self._tia_out_voltage_range_code()
                self.tia_out_vrange_status_var.set(f"{self.tia_out_vrange_var.get()} (code {code})")
            except Exception:
                self.tia_out_vrange_status_var.set("Invalid manual range")

    def _tia_out_voltage_range_code(self) -> int:
        """Return the B1500 HRSMU voltage-range code selected in the TIA OUT GUI."""
        if bool(self.tia_out_vrange_auto_var.get()):
            return int(getattr(tia_backend, "HRSMU_VOLTAGE_RANGE_AUTO", 0))
        label = self.tia_out_vrange_var.get()
        if hasattr(tia_backend, "hrsmu_voltage_range_code_from_label"):
            return int(tia_backend.hrsmu_voltage_range_code_from_label(label))
        # Fallback mapping from Table 4-2 for HRSMU.
        fallback = {
            "Auto ranging": 0,
            "0.5 V limited auto": 5, "2 V limited auto": 20, "5 V limited auto": 50,
            "20 V limited auto": 200, "40 V limited auto": 400, "100 V limited auto": 1000,
            "Fixed ±0.5 V": -5, "Fixed ±2 V": -20, "Fixed ±5 V": -50,
            "Fixed ±20 V": -200, "Fixed ±40 V": -400, "Fixed ±100 V": -1000,
        }
        if label in fallback:
            return fallback[label]
        return int(float(label))

    def _tia_out_voltage_range_label(self) -> str:
        if bool(self.tia_out_vrange_auto_var.get()):
            return "Auto ranging"
        return str(self.tia_out_vrange_var.get())

    def _tia_params_from_ui(self):
        address = self.tia_address_var.get().strip()
        if not address:
            raise ValueError("Other VISA address cannot be empty")
        return tia_backend.TIAParams(
            address=address,
            p0_channel=int(self.tia_p0_ch_var.get() or 5),
            out_channel=int(self.tia_out_ch_var.get() or 3),
            ls1_channel=int(self.tia_ls1_ch_var.get() or 4),
            p0_voltage_V=float(self.tia_p0_voltage_var.get() or 0.0),
            hi_voltage_V=float(self.tia_on_voltage_var.get() or 0.0),
            lo_voltage_V=float(self.tia_off_voltage_var.get() or 0.0),
            icomp_A=abs(float(self.tia_icomp_var.get() or 1e-3)),
            settle_s=max(0.0, float(self.tia_settle_var.get() or 0.0)),
        )

    def _tia_run(self, action_name: str, func) -> None:
        if self.worker is not None and self.worker.is_alive():
            messagebox.showwarning("Measurement running", "Stop the running measurement before using Other controls.")
            return
        backend = None
        try:
            p = self._tia_params_from_ui()
            backend = tia_backend.TIABackend(p)
            with self.instrument_lock:
                backend.open()
                result = func(backend)
            self.status_var.set(f"Other {action_name} complete")
            return result
        except Exception as exc:
            self.status_var.set(f"Other {action_name} failed")
            self._append_log(f"Other {action_name} ERROR: {exc}")
            messagebox.showerror(f"Other {action_name} failed", str(exc))
            return None
        finally:
            if backend is not None:
                try:
                    backend.close()
                except Exception:
                    pass
            self._update_tia_active_indicator()

    def _update_tia_active_indicator(self) -> None:
        try:
            p0_active = abs(float(getattr(self, "tia_p0_active_voltage", 0.0))) > 1e-12
        except Exception:
            p0_active = False
        ls1_active = str(getattr(self, "tia_ls1_state", "") or "").upper() == "HI"
        out_active = bool(getattr(self, "tia_out_running", False))
        p0_square_active = bool(getattr(self, "tia_p0_square_running", False))
        active = p0_active or p0_square_active or ls1_active or out_active
        self.tia_active_indicator_color = "green" if active else "white"
        for label in getattr(self, "tia_active_indicator_labels", []):
            try:
                label.configure(foreground=self.tia_active_indicator_color)
            except Exception:
                pass
        try:
            self.main_notebook.tab(self.tia_tab, text=("Other ●" if active else "Other ○"))
        except Exception:
            pass

    def _tia_update_lights(self, active_state: Optional[str]) -> None:
        state = str(active_state or "").upper()
        if self.tia_on_button is not None:
            self.tia_on_button.configure(bg=("light green" if state == "HI" else "SystemButtonFace"), activebackground="light green")
        if self.tia_off_button is not None:
            self.tia_off_button.configure(bg=("orange" if state == "LO" else "SystemButtonFace"), activebackground="orange")

    def _tia_set_p0_square_buttons(self, running: bool) -> None:
        try:
            if self.tia_p0_square_start_button is not None:
                self.tia_p0_square_start_button.configure(state="disabled" if running else "normal")
            if self.tia_p0_square_stop_button is not None:
                self.tia_p0_square_stop_button.configure(state="normal" if running else "disabled")
        except Exception:
            pass

    def _tia_start_p0_square(self) -> None:
        if getattr(self, "tia_p0_square_thread", None) is not None and self.tia_p0_square_thread.is_alive():
            self._append_log("Other P1 square wave is already running.")
            return
        try:
            address = self.tia_address_var.get().strip()
            if not address:
                raise ValueError("Other VISA address cannot be empty")
            p = tia_backend.HRSMUSquareWaveParams(
                address=address,
                p0_channel=int(self.tia_p0_ch_var.get() or 5),
                high_voltage_V=float(self.tia_p0_square_high_var.get() or 0.0),
                low_voltage_V=float(self.tia_p0_square_low_var.get() or 0.0),
                width_s=max(0.0, float(self.tia_p0_square_width_var.get() or 0.0)),
                icomp_A=abs(float(self.tia_icomp_var.get() or 1e-3)),
                start_high=True,
                return_to_zero_on_stop=True,
            )
            if p.width_s <= 0:
                raise ValueError("Square-wave width / half-period must be > 0 s")
        except Exception as exc:
            messagebox.showerror("Other P1 square setup failed", str(exc))
            return

        self.tia_p0_square_stop_event.clear()
        self.tia_p0_square_running = True
        self.tia_p0_active_voltage = math.nan
        self.tia_p0_applied_var.set("square running")
        self.tia_p0_square_status_var.set("Square: running")
        self._tia_set_p0_square_buttons(True)
        self._update_tia_active_indicator()
        self.status_var.set("Other P1 HRSMU square wave running")
        self._append_log(
            f"Other P1 square wave requested on channel {p.p0_channel}: "
            f"high={p.high_voltage_V:+.6g} V, low={p.low_voltage_V:+.6g} V, "
            f"width/half-period={p.width_s:g} s. OUT1 TTV reads can run at the same time."
        )

        def worker() -> None:
            runner = None
            try:
                runner = tia_backend.HRSMUSquareWaveRunner(p)
                runner.run_until_stopped(
                    self.tia_p0_square_stop_event,
                    command_lock=self.instrument_lock,
                    log_callback=lambda msg: self.msg_queue.put(("log", {"message": msg})),
                )
            except Exception as exc:
                self.msg_queue.put(("tia_p0_square_error", {"message": str(exc), "traceback": traceback.format_exc()}))
            finally:
                self.msg_queue.put(("tia_p0_square_done", {"channel": p.p0_channel}))

        self.tia_p0_square_thread = threading.Thread(target=worker, daemon=True)
        self.tia_p0_square_thread.start()

    def _tia_stop_p0_square(self) -> None:
        try:
            self.tia_p0_square_stop_event.set()
        except Exception:
            pass
        self.tia_p0_square_status_var.set("Square: stopping")
        self.status_var.set("Other P1 square stop requested")
        self._append_log("Other P1 square stop requested; it will stop after the current half-period/command finishes and return P1 to 0 V.")

    def _tia_refresh_p0(self) -> None:
        if getattr(self, "tia_p0_square_running", False):
            self._tia_stop_p0_square()
            self._append_log("P1 DC refresh requested while square wave was running; stop requested first.")
        def do(backend):
            value = backend.set_p0_voltage(float(self.tia_p0_voltage_var.get() or 0.0))
            self.tia_p0_active_voltage = float(value)
            self.tia_p0_applied_var.set(f"{value:.6g} V")
            self._append_log(f"Other P1 channel {backend.params.p0_channel} set to {value:.6g} V.")
            return value
        self._tia_run("P1 refresh", do)

    def _tia_gnd_p0(self) -> None:
        if getattr(self, "tia_p0_square_running", False):
            self._tia_stop_p0_square()
            self._append_log("P1 GND requested while square wave was running; stop requested first.")
        self.tia_p0_voltage_var.set("0")
        def do(backend):
            value = backend.ground_p0()
            self.tia_p0_active_voltage = 0.0
            self.tia_p0_applied_var.set("0 V")
            self._append_log(f"Other P1 channel {backend.params.p0_channel} grounded to 0 V.")
            return value
        self._tia_run("P1 GND", do)

    def _tia_set_on(self) -> None:
        def do(backend):
            value = backend.set_ls1_hi()
            self.tia_ls1_state = "HI"
            self.tia_ls1_state_var.set(f"HI: {value:.6g} V")
            self._tia_update_lights("HI")
            self._append_log(f"Other P2 channel {backend.params.ls1_channel} HI, forced to {value:.6g} V.")
            return value
        self._tia_run("P2 HI", do)

    def _tia_set_off(self) -> None:
        def do(backend):
            value = backend.set_ls1_lo()
            self.tia_ls1_state = "LO"
            self.tia_ls1_state_var.set(f"LO: {value:.6g} V")
            self._tia_update_lights("LO")
            self._append_log(f"Other P2 channel {backend.params.ls1_channel} LO, forced to {value:.6g} V.")
            return value
        self._tia_run("P2 LO", do)

    def _tia_monitor_params_from_ui(self):
        address = self.tia_address_var.get().strip()
        if not address:
            raise ValueError("Other VISA address cannot be empty")
        try:
            adc_type = int(self.tia_out_adc_type_var.get())
        except Exception:
            adc_type = 1
        if adc_type not in (0, 1, 2):
            adc_type = 1
        range_code = self._tia_out_voltage_range_code()
        self._tia_update_vrange_controls()
        return tia_backend.HRSMUVoltageMonitorParams(
            address=address,
            out_channel=int(self.tia_out_ch_var.get() or 3),
            v_compliance_V=abs(float(self.tia_out_vcomp_var.get() or 10.0)),
            voltage_range_code=range_code,
            settle_s=max(0.0, float(self.tia_settle_var.get() or 0.0)),
            integration_adc=adc_type,
            integration_time=tia_backend.HRSMUVoltageMonitor.default_integration_time_for_adc(adc_type),
        )

    def _tia_update_mm10_points_label(self) -> None:
        try:
            duration_s = max(0.0, float(self.tia_out_mm10_duration_var.get() or 0.0))
            interval_s = max(1e-4, float(self.tia_out_mm10_interval_var.get() or 1e-3))
            n = max(1, int(math.floor(duration_s / interval_s)) + 1)
            self.tia_out_mm10_npoints_var.set(str(n))
        except Exception:
            self.tia_out_mm10_npoints_var.set("---")

    def _tia_start_out_ttv(self) -> None:
        if getattr(self, "tia_out_thread", None) is not None and self.tia_out_thread.is_alive():
            self._append_log("Other OUT1 HRSMU TTV measurement is already running.")
            return
        try:
            p = self._tia_monitor_params_from_ui()
            sample_interval_s = max(0.0, float(self.tia_out_ttv_interval_var.get() or 0.1))
            plot_every = max(1, int(float(self.tia_out_ttv_plot_every_var.get() or 1)))
        except Exception as exc:
            messagebox.showerror("Other OUT1 TTV setup failed", str(exc))
            return

        self.tia_out_stop_event.clear()
        self.tia_out_running = True
        self.tia_out_times_s = []
        self.tia_out_voltages_v = []
        self.tia_out_voltage_var.set("--- V")
        self._update_tia_active_indicator()
        self.status_var.set("Other OUT1 HRSMU Sampling (TTV) running")
        self._append_log(
            f"Other OUT1 HRSMU Sampling (TTV) started on channel {p.out_channel}; "
            f"interval={sample_interval_s:g} s, plot every {plot_every} samples, "
            f"ADC={self._tia_adc_type_label()}, V range={self._tia_out_voltage_range_label()} (code {p.voltage_range_code})."
        )

        def worker():
            monitor = None
            sample_index = 0
            pending_t, pending_v = [], []
            t0 = time.perf_counter()
            try:
                monitor = tia_backend.HRSMUVoltageMonitor(p)
                with self.instrument_lock:
                    monitor.open()
                while not self.tia_out_stop_event.is_set():
                    with self.instrument_lock:
                        t_inst, v = monitor.read_ttv()
                    t_nom = time.perf_counter() - t0
                    if not math.isfinite(float(t_inst)):
                        t_inst = t_nom
                    pending_t.append(float(t_inst))
                    pending_v.append(float(v))
                    sample_index += 1
                    if len(pending_t) >= plot_every:
                        self.msg_queue.put(("tia_out_update", {"times_s": pending_t, "voltages_v": pending_v, "channel": p.out_channel, "mode": "TTV"}))
                        pending_t, pending_v = [], []
                    if sample_interval_s > 0:
                        stop_until = time.perf_counter() + sample_interval_s
                        while time.perf_counter() < stop_until and not self.tia_out_stop_event.is_set():
                            time.sleep(min(0.02, max(0.0, stop_until - time.perf_counter())))
                if pending_t:
                    self.msg_queue.put(("tia_out_update", {"times_s": pending_t, "voltages_v": pending_v, "channel": p.out_channel, "mode": "TTV"}))
            except Exception as exc:
                self.msg_queue.put(("tia_out_error", {"message": str(exc), "traceback": traceback.format_exc(), "mode": "TTV"}))
            finally:
                if monitor is not None:
                    try:
                        with self.instrument_lock:
                            monitor.close(disconnect=True)
                    except Exception:
                        pass
                self.msg_queue.put(("tia_out_done", {"mode": "TTV"}))

        self.tia_out_thread = threading.Thread(target=worker, daemon=True)
        self.tia_out_thread.start()

    def _tia_start_out_mm10(self) -> None:
        if getattr(self, "tia_out_thread", None) is not None and self.tia_out_thread.is_alive():
            self._append_log("Other OUT1 HRSMU measurement is already running.")
            return
        try:
            p = self._tia_monitor_params_from_ui()
            duration_s = max(0.0, float(self.tia_out_mm10_duration_var.get() or 1.0))
            interval_s = max(1e-4, float(self.tia_out_mm10_interval_var.get() or 0.01))
            n = max(1, int(math.floor(duration_s / interval_s)) + 1)
            self.tia_out_mm10_npoints_var.set(str(n))
        except Exception as exc:
            messagebox.showerror("Other OUT1 MM10 setup failed", str(exc))
            return

        self.tia_out_stop_event.clear()
        self.tia_out_running = True
        self.tia_out_times_s = []
        self.tia_out_voltages_v = []
        self.tia_out_voltage_var.set("--- V")
        self._update_tia_active_indicator()
        self.status_var.set("Other OUT1 HRSMU Continuous (MM10) running")
        self._append_log(
            f"Other OUT1 HRSMU Continuous (MM10) started on channel {p.out_channel}; "
            f"duration={duration_s:g} s, interval={interval_s:g} s, points={n}, "
            f"ADC={self._tia_adc_type_label()}, V range={self._tia_out_voltage_range_label()} (code {p.voltage_range_code})."
        )

        def worker():
            monitor = None
            try:
                monitor = tia_backend.HRSMUVoltageMonitor(p)
                with self.instrument_lock:
                    monitor.open()
                    t, v = monitor.mm10_sample_voltage(duration_s=duration_s, sample_interval_s=interval_s)
                if not self.tia_out_stop_event.is_set():
                    self.msg_queue.put(("tia_out_update", {"times_s": t, "voltages_v": v, "channel": p.out_channel, "mode": "MM10"}))
            except Exception as exc:
                self.msg_queue.put(("tia_out_error", {"message": str(exc), "traceback": traceback.format_exc(), "mode": "MM10"}))
            finally:
                if monitor is not None:
                    try:
                        with self.instrument_lock:
                            monitor.close(disconnect=True)
                    except Exception:
                        pass
                self.msg_queue.put(("tia_out_done", {"mode": "MM10"}))

        self.tia_out_thread = threading.Thread(target=worker, daemon=True)
        self.tia_out_thread.start()

    def _tia_stop_out_measurement(self) -> None:
        self.tia_out_stop_event.set()
        self.status_var.set("Other OUT1 HRSMU stop requested")
        self._append_log("Other OUT1 HRSMU stop requested; waiting for the current read/chunk to finish.")

    # Compatibility wrapper for older button names.
    def _tia_stop_out_wgfmu(self) -> None:
        self._tia_stop_out_measurement()

    def _plot_tia_out_voltage(self) -> None:
        times = list(getattr(self, "tia_out_times_s", []) or [])
        voltages = list(getattr(self, "tia_out_voltages_v", []) or [])
        if not times or not voltages:
            return
        if self.tia_out_fig is None or not plt.fignum_exists(self.tia_out_fig.number):
            self.tia_out_fig, self.tia_out_ax = plt.subplots(figsize=(8, 5))
        ax = self.tia_out_ax
        ax.clear()
        ax.plot(times, voltages, marker=".", linestyle="-")
        ax.set_xlabel("Time (s)")
        ax.set_ylabel("OUT1 voltage (V)")
        ax.set_title("Other OUT1 channel (HRSMU): V-t")
        ax.grid(True)

        # Always show real voltage numbers on the y-axis; do not use +offset notation.
        try:
            ax.ticklabel_format(axis="y", style="plain", useOffset=False)
            formatter = ax.yaxis.get_major_formatter()
            if hasattr(formatter, "set_useOffset"):
                formatter.set_useOffset(False)
            if hasattr(formatter, "set_scientific"):
                formatter.set_scientific(False)
        except Exception:
            pass

        finite_v = []
        for val in voltages:
            try:
                vf = float(val)
                if math.isfinite(vf):
                    finite_v.append(vf)
            except Exception:
                pass

        last_v = voltages[-1]
        try:
            last_v_f = float(last_v)
        except Exception:
            last_v_f = math.nan
        self.tia_out_voltage_var.set(f"{last_v_f:.6g} V" if math.isfinite(last_v_f) else "nan V")

        if finite_v:
            mean_v = float(np.mean(finite_v))
            std_v = float(np.std(finite_v))
            n_v = len(finite_v)
            label = (
                f"last V = {last_v_f:.6g} V\n" if math.isfinite(last_v_f) else "last V = nan\n"
            ) + f"mean = {mean_v:.6g} V\nstd = {std_v:.6g} V\nN = {n_v}"
        else:
            label = "last V = nan\nmean = nan\nstd = nan\nN = 0"

        ax.text(
            0.98,
            0.97,
            label,
            transform=ax.transAxes,
            va="top",
            ha="right",
            bbox=dict(boxstyle="round", facecolor="white", alpha=0.85),
        )
        self.tia_out_fig.tight_layout()
        self.tia_out_fig.canvas.draw_idle()

    def _tia_save_out_hrsmu(self) -> None:
        if not getattr(self, "tia_out_times_s", None):
            messagebox.showinfo("No Other OUT1 data", "No Other OUT1 HRSMU V-t data are available to save yet.")
            return
        path = filedialog.asksaveasfilename(
            title="Save Other OUT1 HRSMU V-t CSV",
            defaultextension=".csv",
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            with open(path, "w", newline="") as f:
                writer = csv.writer(f)
                writer.writerow(["time_s", "V_out_V"])
                for t, v in zip(self.tia_out_times_s, self.tia_out_voltages_v):
                    writer.writerow([t, v])
            self._append_log(f"Other OUT1 HRSMU V-t saved: {path}")
            self.status_var.set("Other OUT1 HRSMU V-t saved")
        except Exception as exc:
            messagebox.showerror("Other OUT1 save failed", str(exc))
            self._append_log(f"Other OUT1 save ERROR: {exc}")

    # Compatibility wrapper for older button names.
    def _tia_save_out_wgfmu(self) -> None:
        self._tia_save_out_hrsmu()

    def _tia_read_out(self) -> None:
        self._tia_start_out_ttv()

    def _tia_zero_disconnect(self) -> None:
        self._tia_stop_out_measurement()
        self._tia_stop_p0_square()
        def do(backend):
            backend.zero_all()
            backend.disconnect_channels()
            self.tia_p0_voltage_var.set("0")
            self.tia_p0_active_voltage = 0.0
            self.tia_ls1_state = None
            self.tia_p0_applied_var.set("0 V")
            self.tia_ls1_state_var.set("Zeroed/disconnected")
            self._tia_update_lights(None)
            self._append_log("Other HRSMU channels zeroed and disconnected. OUT1 HRSMU stop flag set.")
        self._tia_run("zero/disconnect", do)

    def _help_marker(self, parent, text):
        # A small, non-modal hover-only annotation; never takes keyboard focus.
        marker = tk.Canvas(parent, width=13, height=13, highlightthickness=0,
                           bd=0, background=ttk.Style(self).lookup("TFrame", "background") or "#eeeeee")
        marker.create_oval(2, 2, 11, 11, outline="#80858b", width=1)
        marker.create_text(6.5, 6.5, text="?", font=("TkDefaultFont", 7), fill="#626971")
        state = {"tip": None}
        def hide(event=None):
            tip = state.pop("tip", None)
            if tip is not None:
                try:
                    tip.destroy()
                except tk.TclError:
                    pass
        def show(event=None):
            hide()
            tip = tk.Toplevel(marker)
            state["tip"] = tip
            tip.withdraw()
            tip.overrideredirect(True)
            tip.attributes("-topmost", True)
            tk.Label(tip, text=text, justify="left", anchor="w", wraplength=250,
                     font=("TkDefaultFont", 9), bg="#ffffee", fg="#303030",
                     relief="solid", borderwidth=1, padx=7, pady=5).pack()
            tip.update_idletasks()
            x = marker.winfo_rootx() + marker.winfo_width() + 6
            y = marker.winfo_rooty() + marker.winfo_height() + 3
            if x + tip.winfo_reqwidth() > marker.winfo_screenwidth():
                x = max(0, marker.winfo_rootx() - tip.winfo_reqwidth() - 6)
            if y + tip.winfo_reqheight() > marker.winfo_screenheight():
                y = max(0, marker.winfo_rooty() - tip.winfo_reqheight() - 3)
            tip.geometry(f"+{x}+{y}")
            tip.deiconify()
        marker.bind("<Enter>", show)
        marker.bind("<Leave>", hide)
        marker.bind("<Unmap>", hide)
        marker.bind("<Destroy>", hide)
        return marker

    def _fit_gui_image(self, parent, filename, center_widget=None, *, toggleable=False):
        """Fit transparent artwork into allocated space without requesting more."""
        from PIL import Image, ImageTk
        path = Path(__file__).with_name(filename)
        if not path.is_file():
            return
        source = Image.open(path).convert("RGBA")
        label = ttk.Label(parent, padding=0)
        state = {"size": None}
        visible = self.ramp_diagram_visible_var if toggleable else None
        toggle = None
        if toggleable:
            ttk.Style(self).configure("Diagram.TButton", font=("TkDefaultFont", 8), padding=(3, 1))
            toggle = ttk.Button(parent, text="Hide diagram", style="Diagram.TButton", width=15)

            def toggle_diagram():
                visible.set(not visible.get())

            toggle.configure(command=toggle_diagram)

        def redraw(event=None):
            w, h = parent.winfo_width(), parent.winfo_height()
            button_h = toggle.winfo_reqheight() + 3 if toggle is not None else 0
            if w <= 2 or h <= 2:
                label.place_forget()
                return
            if h <= button_h + 2:
                label.place_forget()
                if toggle is not None:
                    toggle.place(relx=1, rely=1, anchor="se")
                return
            h -= button_h
            if center_widget is not None:
                x = center_widget.winfo_rootx() - parent.winfo_rootx() + center_widget.winfo_width() / 2
                # Preserve exact alignment with the SET panel where space permits.
                available_width = max(1, 2 * min(x, w - x))
            else:
                available_width = w
            ratio = 0.9 * min(available_width / source.width, h / source.height)
            size = (max(1, int(source.width * ratio)), max(1, int(source.height * ratio)))
            if (visible is None or visible.get()) and size != state["size"]:
                label.image = ImageTk.PhotoImage(source.resize(size, Image.Resampling.LANCZOS), master=parent)
                label.configure(image=label.image)
                state["size"] = size
            if center_widget is None:
                x = size[0] / 2
            else:
                x = center_widget.winfo_rootx() - parent.winfo_rootx() + center_widget.winfo_width() / 2-50
                x = max(size[0] / 2, min(w - size[0] / 2, x))
            if visible is None or visible.get():
                label.place(x=int(x), y=int(h / 2), anchor="center")
            else:
                label.place_forget()
            if toggle is not None:
                right = min(w, max(toggle.winfo_reqwidth(), int(x + size[0] / 2)))
                bottom = min(parent.winfo_height(), int((h + size[1]) / 2) + button_h)
                toggle.place(x=right, y=bottom, anchor="se")
                toggle.lift()

        if visible is not None:
            def sync_visibility(*_):
                toggle.configure(text="Hide diagram" if visible.get() else "Unhide diagram")
                redraw()
            visible.trace_add("write", sync_visibility)
            sync_visibility()

        parent.bind("<Configure>", redraw, add="+")
        parent.bind("<Map>", redraw, add="+")
        if center_widget is not None:
            center_widget.bind("<Configure>", lambda event: parent.after_idle(redraw), add="+")

    def _ispp_illustration(self, parent, filename, row):
        path = Path(__file__).with_name(filename)
        if path.is_file():
            image = tk.PhotoImage(file=str(path))
            diagram = ttk.Frame(parent)
            diagram.grid(row=row, column=0, columnspan=2, padx=3, pady=(12, 3))
            label = ttk.Label(diagram, image=image)
            label.image = image
            label.grid(row=0, column=0, sticky="e")
            ttk.Style(self).configure("Diagram.TButton", font=("TkDefaultFont", 8), padding=(3, 1))
            visible = self.ispp_pulses_visible_var if filename == "ispp_pulses.png" else self.ispp_flowchart_visible_var

            def toggle_diagram():
                visible.set(not visible.get())

            def sync_visibility(*_):
                if visible.get():
                    label.grid()
                else:
                    label.grid_remove()
                toggle.configure(text="Hide diagram" if visible.get() else "Unhide diagram")

            toggle = ttk.Button(diagram, text="Hide diagram", style="Diagram.TButton", width=15, command=toggle_diagram)
            toggle.grid(row=1, column=0, sticky="e", pady=(2, 0))
            visible.trace_add("write", sync_visibility)
            sync_visibility()

    def _entry(self, parent, label: str, var: tk.StringVar, row: int, col: int, width: int = 12, *, help_text=None, notation=None, notation_before=False) -> None:
        if notation is not None:
            if not notation_before:
                ttk.Label(parent, text=label).grid(row=row, column=col, sticky="w", padx=(5, 2), pady=4)
            field = ttk.Frame(parent)
            field.grid(row=row, column=col + 1, sticky="w", padx=(3, 5), pady=4)
            if not notation_before:
                ttk.Entry(field, textvariable=var, width=width).pack(side="left")
            base, sub, unit, absolute = notation
            # Tk labels cannot render rich text. Use measured canvas text with a lowered, smaller subscript.
            from tkinter import font as tkfont
            normal = tkfont.nametofont("TkDefaultFont").copy()
            small = normal.copy()
            small.configure(size=max(6, round(abs(normal.cget("size")) * 0.75)))
            lead = ("|" if absolute else "") + base
            tail = ("|" if absolute else "") + (f" ({unit})" if unit else "")
            width_px = normal.measure(lead) + small.measure(sub) + normal.measure(tail) + 2
            height_px = normal.metrics("linespace") + 4
            symbol = tk.Canvas(parent if notation_before else field, width=width_px, height=height_px, highlightthickness=0, bd=0,
                               background=ttk.Style(self).lookup("TFrame", "background") or "#eeeeee")
            symbol._notation_fonts = (normal, small)
            y = height_px - 4
            x = 1
            symbol.create_text(x, y, text=lead, font=normal, anchor="sw")
            x += normal.measure(lead)
            symbol.create_text(x, y + 3, text=sub, font=small, anchor="sw")
            x += small.measure(sub)
            symbol.create_text(x, y, text=tail, font=normal, anchor="sw")
            if notation_before:
                symbol.grid(row=row, column=col, sticky="w", padx=(5, 2), pady=4)
                ttk.Entry(field, textvariable=var, width=width).pack(side="left")
            else:
                symbol.pack(side="left", padx=(4, 0))
            if help_text:
                self._help_marker(field, help_text).pack(side="left", padx=(2, 0))
            return
        if help_text:
            label_row = ttk.Frame(parent)
            label_row.grid(row=row, column=col, sticky="w", padx=(5, 2), pady=4)
            ttk.Label(label_row, text=label).pack(side="left")
            self._help_marker(label_row, help_text).pack(side="left", padx=(2, 0))
        else:
            ttk.Label(parent, text=label).grid(row=row, column=col, sticky="w", padx=8, pady=5)
        ttk.Entry(parent, textvariable=var, width=width).grid(row=row, column=col + 1, sticky="w", padx=5 if help_text else 8, pady=4 if help_text else 5)

    def _add_branding(self, parent) -> None:
        left = ttk.Frame(parent)
        left.pack(side="left", fill="x", expand=True)

        self.logo_images = []
        for filename, subsample in [
            ("png_TuDelft_logo_black_rgb.png", 4),
            ("qce_logo_150dpi.png", 5),
        ]:
            logo_path = Path(__file__).with_name(filename)
            if logo_path.exists():
                try:
                    img = tk.PhotoImage(file=str(logo_path))
                    if subsample > 1:
                        img = img.subsample(subsample, subsample)
                    self.logo_images.append(img)
                    ttk.Label(left, image=img).pack(side="left", padx=(0, 12))
                except Exception:
                    pass

        right = ttk.Frame(parent)
        right.pack(side="right", padx=8)
        ttk.Label(right, text=self._gui_version_label(), foreground="#b00020", font=("TkDefaultFont", 11, "bold")).pack(anchor="e")
        ttk.Label(right, text="by Roman Koval cc", font=("TkDefaultFont", 9, "bold")).pack(anchor="e", pady=(1, 0))

    def _gui_version_label(self) -> str:
        return "GUI V6.15_REDUCED"

    def _increment_vform(self, delta: float) -> None:
        try:
            value = float(self.vform_stop_var.get())
        except ValueError:
            value = 0.0
        self.vform_stop_var.set(f"{value + delta:.6g}")

    def _browse_directory_for(self, directory_var: tk.StringVar) -> None:
        path = filedialog.askdirectory(title="Select save directory")
        if path:
            directory_var.set(path)

    def _browse_directory(self) -> None:
        self._browse_directory_for(self.directory_var)

    def _set_plot_mode(self, mode: str) -> None:
        self.plot_points_var.set(mode == "points")
        self.plot_line_var.set(mode == "line")
        self.plot_linepoints_var.set(mode == "linepoints")
        self.plotter.redraw_latest(self.latest_operation, self.latest_df, self.latest_r_before, self.latest_r_after)

    def _get_plot_mode(self) -> str:
        if self.plot_points_var.get():
            return "points"
        if self.plot_line_var.get():
            return "line"
        return "linepoints"

    @staticmethod
    def _float_from(var: tk.StringVar, name: str) -> float:
        try:
            return float(var.get())
        except ValueError as exc:
            raise ValueError(f"Invalid numeric value for {name}: {var.get()!r}") from exc

    @staticmethod
    def _optional_int_from(var: tk.StringVar, name: str) -> Optional[int]:
        txt = var.get().strip()
        if txt == "":
            return None
        try:
            return int(txt)
        except ValueError as exc:
            raise ValueError(f"Invalid integer value for {name}: {txt!r}") from exc

    def _close_cached_b1500_for_fresh_hrsmu_locked(self, reason: str = "HRSMU tab opened") -> None:
        """Close the cached HRSMU PyVISA object so the next open is truly fresh.

        This is intentionally lighter than the global safe-disconnect path: it
        does not send *RST, and it only touches the cached HRSMU object/channels.
        The normal tab handoff already performs best-effort zero/disconnect when
        moving between tabs.  Here the goal is to guarantee that the HRSMU tab
        does not reuse a B1500 object whose ADC/AIT state may have been changed
        by another tab or earlier measurement.
        """
        if self.b1500 is None:
            self.connected_address = None
            self.connected_force_ch = None
            self.connected_common_ch = None
            return

        old_force = self.connected_force_ch
        old_common = self.connected_common_ch
        try:
            try:
                self.b1500.inst.write("AB")
            except Exception:
                pass
            channels = []
            for ch in (old_force, old_common):
                if ch is None:
                    continue
                try:
                    ci = int(ch)
                except Exception:
                    continue
                if ci not in channels:
                    channels.append(ci)
            if channels:
                try:
                    self.b1500.inst.write("CL " + ",".join(str(ch) for ch in channels))
                except Exception:
                    pass
            try:
                self.b1500.close()
            except Exception:
                pass
            self._thread_log(
                f"Closed cached HRSMU/B1500 PyVISA session for fresh HRSMU tab setup ({reason})."
            )
        finally:
            self.b1500 = None
            self.connected_address = None
            self.connected_force_ch = None
            self.connected_common_ch = None

    def _start_fresh_hrsmu_session_on_tab_open(self, reason: str = "HRSMU tab opened") -> None:
        """Prepare one fresh HRSMU session when the HRSMU tab becomes active.

        This is run once per HRSMU-tab activation, not before every operation.
        It closes any cached HRSMU/PyVISA object, then opens a new B1500 object
        and calls B1500.setup(), which applies FMT/AAD/AIT and connects/zeroes
        only the selected HRSMU channel(s).  Later HRSMU ramp/single operations
        can reuse that freshly prepared object until the user leaves the tab.
        """
        try:
            if self._active_tab_name() != "HRSMU Ramps":
                return
        except Exception:
            return
        if getattr(self, "_closing", False):
            return
        if self.worker is not None and self.worker.is_alive():
            self._append_log("HRSMU tab fresh-session setup skipped: measurement worker is already running.")
            return
        if bool(getattr(self, "tia_p0_square_running", False)):
            self._append_log("HRSMU tab fresh-session setup skipped: Other P1 square wave is still running.")
            return
        if bool(getattr(self, "_hrsmu_tab_refresh_running", False)):
            self._append_log("HRSMU tab fresh-session setup is already running.")
            return

        try:
            p = self._collect_params()
        except Exception as exc:
            self._append_log(f"HRSMU tab fresh-session setup skipped: invalid HRSMU settings: {exc}")
            return

        self._hrsmu_tab_refresh_running = True
        self._hrsmu_tab_refresh_counter += 1
        refresh_id = self._hrsmu_tab_refresh_counter
        self.status_var.set("Preparing fresh HRSMU session")
        self._append_log("Preparing fresh HRSMU/B1500 session for HRSMU tab; cached object will not be reused.")

        def worker() -> None:
            try:
                with self.instrument_lock:
                    self._close_cached_b1500_for_fresh_hrsmu_locked(reason)
                b1500, force_ch, common_ch = self._get_or_open_b1500(p)
                self.msg_queue.put(("hrsmu_tab_session_ready", {
                    "refresh_id": refresh_id,
                    "force_ch": force_ch,
                    "common_ch": common_ch,
                    "address": p.address,
                }))
            except Exception as exc:
                try:
                    self._invalidate_cached_b1500()
                except Exception:
                    pass
                self.msg_queue.put(("hrsmu_tab_session_error", {
                    "refresh_id": refresh_id,
                    "message": str(exc),
                    "traceback": traceback.format_exc(),
                }))
            finally:
                self._hrsmu_tab_refresh_running = False

    def _active_tab_name(self) -> str:
        if not hasattr(self, "main_notebook"):
            return "HRSMU Ramps"
        selected = self.main_notebook.select()
        if selected == str(self.tia_tab):
            return "Other"
        return self.main_notebook.tab(selected, "text")

    @staticmethod
    def _float_list_from(var: tk.StringVar, name: str) -> List[float]:
        raw = var.get().replace(";", ",")
        values = []
        for part in raw.split(","):
            txt = part.strip()
            if not txt:
                continue
            try:
                values.append(float(txt))
            except ValueError as exc:
                raise ValueError(f"Invalid numeric value in {name}: {txt!r}") from exc
        if not values:
            raise ValueError(f"{name} must contain at least one value")
        return values

    def _wgfmu_target_values_from_ui(self):
        mode = self.wgfmu_target_mode_var.get().strip().lower()
        if mode == "single":
            targets = [self._float_from(self.wgfmu_single_r_var, "R target")]
        elif mode == "manual":
            targets = self._float_list_from(self.wgfmu_manual_rs_var, "manual R targets")
        elif mode == "range":
            lo = self._float_from(self.wgfmu_lrs_var, "minimum R")
            hi = self._float_from(self.wgfmu_hrs_var, "maximum R")
            n = int(self.wgfmu_n_target_points_var.get())
            if not (math.isfinite(lo) and math.isfinite(hi) and 0 < lo <= hi and 1 <= n <= 10000):
                raise ValueError("Require 0 < minimum <= maximum and 1–10000 points")
            targets = list(np.linspace(lo, hi, n) if self.ispp_spacing_var.get() == "linear" else np.geomspace(lo, hi, n))
            targets = list(dict.fromkeys(float(r) for r in targets))
        else:
            raise ValueError("Unknown target mode")
        if not targets or any(not math.isfinite(r) or r <= 0 for r in targets):
            raise ValueError("Targets must be finite and positive")
        return min(targets), max(targets), len(targets), targets

    def _update_wgfmu_target_mode_visibility(self):
        mode = self.wgfmu_target_mode_var.get().strip().lower()
        for name in ("single", "manual", "range"):
            frame = getattr(self, f"wgfmu_{name}_frame", None)
            if frame is not None:
                frame.grid() if name == mode else frame.grid_remove()
        self._update_wgfmu_targets_preview()

    def _update_wgfmu_targets_preview(self):
        try:
            _, _, _, targets = self._wgfmu_target_values_from_ui()
            self.wgfmu_targets_preview_var.set(", ".join(f"{r:.8g}" for r in targets) + " Ω")
        except Exception as exc:
            self.wgfmu_targets_preview_var.set(f"invalid: {exc}")

    def _sync_wgfmu_lrs_hrs_from_set(self, r_before: float, r_after: float) -> None:
        """After an HRSMU SET, use read resistances as WGFMU target bounds.

        Convention requested for WGFMU tab:
            HRS = resistance before SET
            LRS = resistance after SET
        """
        if not (math.isfinite(r_before) and r_before > 0 and math.isfinite(r_after) and r_after > 0):
            self._append_log(
                "WGFMU LRS/HRS not updated after SET because one of the read resistances is invalid."
            )
            return

        self.wgfmu_hrs_var.set(f"{r_before:.12g}")
        self.wgfmu_lrs_var.set(f"{r_after:.12g}")
        self._update_wgfmu_targets_preview()
        self._append_log(
            "Updated WGFMU targets from HRSMU SET: "
            f"HRS(before SET)={format_ohms(r_before)}, LRS(after SET)={format_ohms(r_after)}"
        )

    def _active_wgfmu_subtab_name(self) -> str:
        try:
            return self.wgfmu_mode_notebook.tab(self.wgfmu_mode_notebook.select(), "text")
        except Exception:
            return "ISPP"

    def _wgfmu_params_from_ui(self) -> wgfmu_backend.Params:
        lrs, hrs, n_points, targets = self._wgfmu_target_values_from_ui()
        directory = Path(self.wgfmu_directory_var.get().strip() or str(Path.cwd()))
        directory.mkdir(parents=True, exist_ok=True)
        file_name = Path(self.wgfmu_file_name_var.get().strip() or "WGFMU").name
        csv_path = unique_path(ensure_suffix(directory / file_name, ".csv"))
        dll_path = None

        p = wgfmu_backend.Params(
            address=self.wgfmu_address_var.get().strip(),
            dll_path=dll_path,
            force_channel=self._optional_int_from(self.wgfmu_force_ch_var, "WGFMU force channel"),
            common_channel=self._optional_int_from(self.wgfmu_common_ch_var, "WGFMU common channel"),
            pulse_width_s=self._float_from(self.pulse_width_var, "pulse width"),
            pulse_hold_s=0.0,
            pulse_period_s=0.0,
            Icomp_pulse_A=abs(self._float_from(self.icomp_pulse_var, "Icomp pulse")),
            Vread_V=self._float_from(self.wgfmu_vread_var, "WGFMU Vread"),
            sample_period_s=self._float_from(self.sample_period_var, "sample period"),
            N_read_samples=int(float(self.n_read_samples_var.get())),
            read_Icomp_A=abs(self._float_from(self.read_icomp_var, "read Icomp")),
            rt_measure_duration_s=max(0.0, (int(self.wgfmu_rt_samples_var.get()) - 1) * self._float_from(self.wgfmu_rt_interval_var, "WGFMU R-t interval")),
            rt_sample_period_s=self._float_from(self.wgfmu_rt_interval_var, "WGFMU R-t interval"),
            rt_plot_every=max(1, int(float(self.wgfmu_rt_plot_every_var.get()))),
            Rtargets_ohm=targets,
            LRS_ohm=lrs,
            HRS_ohm=hrs,
            N_target_points=n_points,
            Vp_initial_abs_V=abs(self._float_from(self.vp_initial_var, "Vp initial abs")),
            Vcoarse_V=abs(self._float_from(self.vcoarse_var, "deltaVcoarse")),
            Vmed_V=abs(self._float_from(self.vmed_var, "deltaVmed")),
            Vfine_V=abs(self._float_from(self.vfine_var, "deltaVfine")),
            Vp_abs_limit_V=abs(self._float_from(self.vp_abs_limit_var, "Vp abs limit")),
            fine_window_frac=self._float_from(self.fine_window_frac_var, "fine window frac"),
            tolerance_frac=self._float_from(self.tolerance_frac_var, "tolerance frac"),
            med_to_fine_frac=self._float_from(self.med_to_fine_frac_var, "med to fine frac"),
            Ncycles=int(float(self.target_ncycles_var.get())),
            edge_time_s=self._float_from(self.edge_time_var, "edge time"),
            read_settle_s=self._float_from(self.read_settle_var, "read settle"),
            averaging_time_s=self._float_from(self.averaging_time_var, "averaging time"),
            csv_path=str(csv_path),
        )
        if not p.address:
            raise ValueError("WGFMU VISA address cannot be empty")
        if p.Ncycles < 1:
            raise ValueError("N max. cycles must be >= 1")
        if p.N_read_samples < 1:
            raise ValueError("N read samples must be >= 1")
        if p.sample_period_s <= 0:
            raise ValueError("Sample period must be > 0")
        if p.rt_sample_period_s <= 0:
            raise ValueError("WGFMU R-t interval must be > 0")
        return p

    def _params_from_ui(self, source: str = "active") -> Params:
        use_wgfmu = source == "wgfmu" or (source == "active" and self._active_tab_name() == "WGFMU Pulsed")
        if use_wgfmu:
            address_var = self.wgfmu_address_var
            force_var = self.wgfmu_force_ch_var
            common_var = self.wgfmu_common_ch_var
            vread_var = self.wgfmu_vread_var
            icomp_var = self.wgfmu_icomp_read_var
            hold_var = self.wgfmu_hold_time_var
            delay_var = self.wgfmu_measure_delay_var
            device_var = self.wgfmu_device_id_var
            file_var = self.wgfmu_file_name_var
            directory_var = self.wgfmu_directory_var
        else:
            address_var = self.address_var
            force_var = self.force_ch_var
            common_var = self.common_ch_var
            vread_var = self.vread_var
            icomp_var = self.icomp_read_var
            hold_var = self.hold_time_var
            delay_var = self.measure_delay_var
            device_var = self.device_id_var
            file_var = self.file_name_var
            directory_var = self.directory_var

        p = Params(
            address=address_var.get().strip(),
            force_channel=self._optional_int_from(force_var, "force channel"),
            common_channel=self._optional_int_from(common_var, "common channel"),
            Vread_V=self._float_from(vread_var, "Vread"),
            Icomp_read_A=abs(self._float_from(icomp_var, "Icomp read")),
            V_form_stop=self._float_from(self.vform_stop_var, "Vform stop"),
            Vstep_form=abs(self._float_from(self.vstep_form_var, "Vstep FORM")),
            Icomp_form_A=abs(self._float_from(self.icc_form_var, "Icc FORM")),
            V_set_stop=self._float_from(self.vset_stop_var, "Vset stop"),
            Vstep_set=abs(self._float_from(self.vstep_set_var, "Vstep SET")),
            Icomp_set_A=abs(self._float_from(self.icc_set_var, "Icc SET")),
            V_reset_stop=self._float_from(self.vreset_stop_var, "Vreset stop"),
            Vstep_reset=abs(self._float_from(self.vstep_reset_var, "Vstep RESET")),
            Icomp_reset_A=abs(self._float_from(self.icc_reset_var, "Icc RESET")),
            N_cycles=int(self.n_cycles_var.get()),
            hold_time_s=self._float_from(hold_var, "hold time"),
            measure_delay_s=self._float_from(delay_var, "measure delay"),
            device_id=device_var.get().strip(),
            file_name=file_var.get().strip() or "C2C",
            save_directory=directory_var.get().strip() or str(Path.cwd()),
            rt_samples=int(self.rt_samples_var.get()),
            rt_interval_s=self._float_from(self.rt_interval_var, "R-t interval"),
            rt_plot_every=int(self.rt_plot_every_var.get()),
            Rtargets_ohm=[10000.0],
            Vp_initial_abs_V=abs(self._float_from(self.vp_initial_var, "Vp initial abs")),
            Vcoarse_V=abs(self._float_from(self.vcoarse_var, "V coarse")),
            Vmed_V=abs(self._float_from(self.vmed_var, "V med")),
            Vfine_V=abs(self._float_from(self.vfine_var, "V fine")),
            fine_window_frac=self._float_from(self.fine_window_frac_var, "fine window frac"),
            tolerance_frac=self._float_from(self.tolerance_frac_var, "tolerance frac"),
            med_to_fine_frac=self._float_from(self.med_to_fine_frac_var, "med to fine frac"),
            target_Ncycles=int(self.target_ncycles_var.get()),
            edge_time_s=self._float_from(self.edge_time_var, "edge time"),
            read_settle_s=self._float_from(self.read_settle_var, "read settle"),
            averaging_time_s=self._float_from(self.averaging_time_var, "averaging time"),
            sample_period_s=self._float_from(self.sample_period_var, "sample period"),
            N_read_samples=int(self.n_read_samples_var.get()),
            read_Icomp_A=abs(self._float_from(self.read_icomp_var, "read Icomp")),
        )
        if p.N_cycles < 1:
            raise ValueError("Number of cycles must be >= 1")
        if p.rt_samples < 1:
            raise ValueError("R-t samples must be >= 1")
        if p.rt_interval_s <= 0:
            raise ValueError("R-t interval must be > 0")
        if p.rt_plot_every < 1:
            raise ValueError("R-t plot every N must be >= 1")
        if any(r <= 0 for r in p.Rtargets_ohm):
            raise ValueError("All R targets must be > 0")
        if p.target_Ncycles < 1:
            raise ValueError("Targeting Ncycles must be >= 1")
        if p.N_read_samples < 1:
            raise ValueError("N read samples must be >= 1")
        if p.sample_period_s <= 0:
            raise ValueError("Sample period must be > 0")
        if not p.address:
            raise ValueError("VISA address cannot be empty")
        if not p.device_id:
            raise ValueError("Device ID cannot be empty")
        if not p.file_name:
            raise ValueError("File name cannot be empty")
        if not p.save_directory:
            raise ValueError("Save directory cannot be empty")
        # HRSMU safety limit: do not allow any HRSMU force/read voltage outside ±20 V.
        for _name, _value in (
            ("Vread", p.Vread_V),
            ("Vform stop", p.V_form_stop),
            ("Vset stop", p.V_set_stop),
            ("Vreset stop", p.V_reset_stop),
        ):
            if not math.isfinite(float(_value)):
                raise ValueError(f"{_name} must be finite.")
            if float(_value) < -20.0 or float(_value) > 20.0:
                raise ValueError(f"{_name}={_value:g} V is outside the allowed HRSMU range (-20 V to +20 V).")
        return p

    def _invalidate_cached_b1500(self) -> None:
        """Drop the cached HRSMU PyVISA object without assuming instrument state."""
        if self.b1500 is not None:
            try:
                self.b1500.close()
            except Exception:
                pass
        self.b1500 = None
        self.connected_address = None
        self.connected_force_ch = None
        self.connected_common_ch = None

    def _set_connection_indicator(self, state: str) -> None:
        """Update last-known manual connection state indicators.

        Connected: only the Connect dot is green.
        Disconnected: only the Disconnect dot is red.
        Unknown/failed: both dots are white/inactive.
        """
        state_l = str(state).lower()
        if state_l == "connected":
            self.connect_indicator_color = "green"
            self.disconnect_indicator_color = "white"
        elif state_l == "disconnected":
            self.connect_indicator_color = "white"
            self.disconnect_indicator_color = "red"
        else:
            self.connect_indicator_color = "white"
            self.disconnect_indicator_color = "white"

        labels = getattr(self, "_connection_indicator_labels", [])
        for idx, label in enumerate(labels):
            try:
                label.configure(foreground=self.connect_indicator_color if idx % 2 == 0 else self.disconnect_indicator_color)
            except Exception:
                pass


    def _manual_gnd_float_force_channel(self) -> None:
        """Force the selected force/signal channel to 0 V briefly, then float it.

        HRSMU path: uses the cached B1500 connection, sends DV 0 V on the
        force/signal channel, waits briefly, then sends CL for only that force
        channel.  The common channel is intentionally not touched.

        WGFMU path: performs the equivalent short standalone WGFMU action on
        the force/signal channel only.  The debug backend connects the channel,
        drives 0 V, then disconnects/initializes/closes the WGFMU session.
        """
        if self.worker is not None and self.worker.is_alive():
            messagebox.showwarning("Measurement running", "Stop the running measurement before GND float.")
            return

        if self._active_tab_name() == "WGFMU Pulsed":
            try:
                force_ch = self._optional_int_from(self.wgfmu_force_ch_var, "WGFMU force channel") or 101
                p = debug_backend.Params(
                    address=self.wgfmu_address_var.get().strip(),
                    dll_path=None,
                    force_channel=int(force_ch),
                    common_channel=None,
                    edge_time_s=self._float_from(self.edge_time_var, "WGFMU edge time"),
                )
            except Exception as exc:
                messagebox.showerror("Invalid WGFMU GND float input", str(exc))
                return

            self.last_wgfmu_address = p.address
            self.last_wgfmu_force_ch = int(p.force_channel)
            self.last_wgfmu_common_ch = None
            self.wgfmu_used_since_hrsmu_reset = True
            self.status_var.set("WGFMU GND float")
            self._append_log(f"WGFMU GND float: force channel {int(p.force_channel)} will be driven to 0 V, then disconnected/floated.")
            try:
                self._prepare_before_wgfmu(
                    p.address,
                    h_force=int(self.force_ch_var.get() or 2),
                    h_common=self._optional_int_from(self.common_ch_var, 'common channel'),
                    w_force=int(p.force_channel),
                    w_common=None,
                )
            except Exception as exc:
                self._append_log(f"WARNING: WGFMU GND float preparation failed; continuing: {exc}")

            def wrapped_wgfmu_gnd_float() -> None:
                try:
                    debug_backend.ground_then_close(p, channels=(int(p.force_channel),))
                    self._thread_log(f"WGFMU GND float complete; channel {int(p.force_channel)} was driven to 0 V, then disconnected/floated.")
                    self._thread_progress(100, "WGFMU GND float complete")
                except Exception as exc:
                    self._thread_publish("error", {"message": str(exc), "traceback": traceback.format_exc()})

            self.worker = threading.Thread(target=wrapped_wgfmu_gnd_float, daemon=True)
            self.worker.start()
            return

        # HRSMU tab: only use the already-open cached B1500 object.
        try:
            force_ch = int(self.connected_force_ch) if self.connected_force_ch is not None else int(self.force_ch_var.get() or 2)
        except Exception as exc:
            messagebox.showerror("Invalid HRSMU GND float input", str(exc))
            return

        with self.instrument_lock:
            if self.b1500 is None:
                self._append_log("HRSMU GND float skipped: no active cached HRSMU connection. Press Connect first; GND float will not open/connect hidden channels.")
                messagebox.showwarning("No active HRSMU connection", "No active HRSMU connection is cached. Press Connect first, then GND float.")
                return
            try:
                self.status_var.set("HRSMU GND float")
                self._append_log(f"HRSMU GND float: forcing channel {force_ch} to 0 V, then opening/disconnecting only that force channel.")
                if hasattr(self.b1500, "ground_then_float_force"):
                    self.b1500.ground_then_float_force(force_ch, delay_s=0.05)
                else:
                    self.b1500.force_voltage(force_ch, 0.0, abs(float(self.icomp_read_var.get() or 300e-6)))
                    time.sleep(0.05)
                    self.b1500.write(f"CL {int(force_ch)}")
                self.connected_force_ch = None
                self.status_var.set("HRSMU GND float complete")
                self._append_log(f"HRSMU GND float complete; channel {force_ch} is no longer forced and should be floating/open at the SMU switch.")
                self._set_connection_indicator("disconnected")
            except Exception as exc:
                self.status_var.set("HRSMU GND float failed")
                self._append_log(f"HRSMU GND float ERROR: {exc}")
                messagebox.showerror("HRSMU GND float failed", str(exc))

    def _manual_gnd_connected_channels(self) -> None:
        """Ground the selected force/common pair, force channel first, then common.

        HRSMU path: uses the already-open/cached B1500 connection and sends only
        zero-volt DV commands.  It deliberately does not send CN/CL or open a new
        HRSMU connection, because the user asked to ground connected channels and
        we do not want a hidden connect transient.

        WGFMU path: opens a short WGFMU DLL session, connects force then common,
        applies 0 V to each channel in that order, initializes, and closes.
        """
        if self.worker is not None and self.worker.is_alive():
            messagebox.showwarning("Measurement running", "Stop the running measurement before GND.")
            return

        if self._active_tab_name() == "WGFMU Pulsed":
            try:
                p = debug_backend.Params(
                    address=self.wgfmu_address_var.get().strip(),
                    dll_path=None,
                    force_channel=self._optional_int_from(self.wgfmu_force_ch_var, "WGFMU force channel") or 101,
                    common_channel=self._optional_int_from(self.wgfmu_common_ch_var, "WGFMU common channel"),
                    edge_time_s=self._float_from(self.edge_time_var, "WGFMU edge time"),
                )
                channels = tuple(ch for ch in (p.force_channel, p.common_channel) if ch is not None)
            except Exception as exc:
                messagebox.showerror("Invalid WGFMU GND input", str(exc))
                return

            self.last_wgfmu_address = p.address
            self.last_wgfmu_force_ch = int(p.force_channel)
            self.last_wgfmu_common_ch = None if p.common_channel is None else int(p.common_channel)
            self.wgfmu_used_since_hrsmu_reset = True
            self.status_var.set("WGFMU GND")
            self._append_log("WGFMU GND: grounding valid selected WGFMU channel(s): " + ", ".join(str(ch) for ch in channels) + ".")
            try:
                self._prepare_before_wgfmu(
                    p.address,
                    h_force=int(self.force_ch_var.get() or 2),
                    h_common=self._optional_int_from(self.common_ch_var, 'common channel'),
                    w_force=int(p.force_channel),
                    w_common=None if p.common_channel is None else int(p.common_channel),
                )
            except Exception as exc:
                self._append_log(f"WARNING: WGFMU GND preparation failed; continuing: {exc}")

            def wrapped_wgfmu_gnd() -> None:
                try:
                    debug_backend.ground_then_close(p, channels=channels)
                    self._thread_log("WGFMU GND complete; force/common were driven to 0 V, then initialized and closed.")
                    self._thread_progress(100, "WGFMU GND complete")
                except Exception as exc:
                    self._thread_publish("error", {"message": str(exc), "traceback": traceback.format_exc()})

            self.worker = threading.Thread(target=wrapped_wgfmu_gnd, daemon=True)
            self.worker.start()
            return

        # HRSMU tab: only ground an already-connected cached B1500 object.
        try:
            force_ch = int(self.connected_force_ch) if self.connected_force_ch is not None else int(self.force_ch_var.get() or 2)
            common_ch = int(self.connected_common_ch) if self.connected_common_ch is not None else self._optional_int_from(self.common_ch_var, 'common channel')
        except Exception as exc:
            messagebox.showerror("Invalid HRSMU GND input", str(exc))
            return

        with self.instrument_lock:
            if self.b1500 is None:
                self._append_log("HRSMU GND skipped: no active cached HRSMU connection. Press Connect first; GND will not open/connect hidden channels.")
                messagebox.showwarning("No active HRSMU connection", "No active HRSMU connection is cached. Press Connect first, then GND.")
                return
            try:
                self.status_var.set("HRSMU GND")
                self._append_log(f"HRSMU GND: forcing valid channel(s) to 0 V: {force_ch}" + (f", {common_ch}" if common_ch is not None else "") + ".")
                if hasattr(self.b1500, "ground_force_then_common"):
                    self.b1500.ground_force_then_common(force_ch, common_ch, delay_s=0.05)
                else:
                    self.b1500.force_voltage(force_ch, 0.0, abs(float(self.icomp_read_var.get() or 300e-6)))
                    time.sleep(0.05)
                    if common_ch is not None:
                        self.b1500.force_voltage(common_ch, 0.0, abs(float(self.icomp_read_var.get() or 300e-6)))
                        time.sleep(0.05)
                self.status_var.set("HRSMU GND complete")
                self._append_log("HRSMU GND complete; valid selected HRSMU channel(s) remain connected at 0 V.")
                self._set_connection_indicator("connected")
            except Exception as exc:
                self.status_var.set("HRSMU GND failed")
                self._append_log(f"HRSMU GND ERROR: {exc}")
                messagebox.showerror("HRSMU GND failed", str(exc))

    def _manual_connect_b1500(self) -> None:
        """Open a safe B1500/WGFMU connection check and leave outputs at 0 V."""
        if self.worker is not None and self.worker.is_alive():
            messagebox.showwarning("Measurement running", "Stop the running measurement before manual connect.")
            return
        try:
            if self._active_tab_name() == "WGFMU Pulsed":
                backend = wgfmu_backend
                address = self.wgfmu_address_var.get().strip()
                force_ch = self._optional_int_from(self.wgfmu_force_ch_var, 'WGFMU force channel') or 101
                common_ch = self._optional_int_from(self.wgfmu_common_ch_var, 'WGFMU common channel')
                wg = None
                wg_session_opened = False
                try:
                    p = backend.Params(
                        address=address,
                        dll_path=None,
                        force_channel=force_ch,
                        common_channel=common_ch,
                        Vread_V=float(self.wgfmu_vread_var.get() or 0.0),
                        read_Icomp_A=abs(float(self.read_icomp_var.get() or self.wgfmu_icomp_read_var.get() or 1e-3)),
                    )
                    self._prepare_before_wgfmu(address, h_force=int(self.force_ch_var.get() or 2), h_common=self._optional_int_from(self.common_ch_var, 'common channel'), w_force=force_ch, w_common=common_ch)
                    wg = backend.WGFMU(p)
                    wg.open()
                    wg_session_opened = True
                    try:
                        wg.setup_channel(force_ch, True)
                        if common_ch is not None:
                            wg.setup_channel(common_ch, False)
                    except Exception:
                        pass
                    try:
                        wg.connect(force_ch)
                        if common_ch is not None:
                            wg.connect(common_ch)
                    except Exception:
                        pass
                    # Follow Keysight sample-style WGFMU connection: openSession/initialize,
                    # setup, WGFMU_connect(channelIds), then WGFMU_disconnect/clear/initialize/close
                    # inside the same open session. Do not use SCPI CN/CL for WGFMU.
                    self.last_wgfmu_address = address
                    self.last_wgfmu_force_ch = force_ch
                    self.last_wgfmu_common_ch = common_ch
                    self.status_var.set("WGFMU connection checked")
                    self._set_connection_indicator("connected")
                    self._append_log(f"Manual WGFMU connect/check complete at {address}, force={force_ch}, common={common_ch}. Valid outputs set to 0 V.")
                finally:
                    if wg is not None and wg_session_opened:
                        try:
                            wg.finish_connected_session(force_ch, common_ch)
                        except Exception:
                            pass
                return

            p = self._params_from_ui(source="hrsmu")
            b1500, force_ch, common_ch = self._get_or_open_b1500(p)
            try:
                b1500.force_explicit_zero(force_ch, common_ch, delay_s=0.002)
            except Exception:
                pass
            self.status_var.set("Connected to B1500")
            self._set_connection_indicator("connected")
            self._append_log(f"Manual HRSMU connect complete: B1500 at {p.address}, force={force_ch}, common={common_ch}. Valid outputs set to 0 V.")
        except Exception as exc:
            self.status_var.set("Connect failed")
            self._set_connection_indicator("unknown")
            self._append_log(f"CONNECT ERROR: {exc}")
            messagebox.showerror("Connect failed", str(exc))


    def _drain_b1500_error_queue(self, address: str, context: str = "", max_reads: int = 20) -> List[str]:
        """Read ERRX? until +0 so stale B1500 SCPI errors do not poison WGFMU_openSession.

        This is intentionally a PyVISA-only diagnostic/cleanup step. It does not send
        DV/CN/CL and therefore should not change output state. It only removes stale
        errors such as +200 generated by attempted DV commands while channel outputs
        were already OFF.
        """
        drained: List[str] = []
        if not address:
            return drained
        rm = None
        inst = None
        try:
            rm = pyvisa.ResourceManager()
            inst = rm.open_resource(address)
            inst.timeout = 5000
            inst.write_termination = "\n"
            inst.read_termination = "\n"
            for _ in range(max(1, int(max_reads))):
                try:
                    err = inst.query("ERRX?").strip()
                except Exception as exc:
                    drained.append(f"ERRX? failed: {exc}")
                    break
                if err:
                    drained.append(err)
                if err.startswith("+0") or "No Error" in err:
                    break
        except Exception as exc:
            drained.append(f"B1500 error-drain open failed: {exc}")
        finally:
            if inst is not None:
                try:
                    inst.close()
                except Exception:
                    pass
            if rm is not None:
                try:
                    rm.close()
                except Exception:
                    pass
        nonzero = [e for e in drained if e and not e.startswith("+0") and "No Error" not in e]
        if nonzero:
            label = f" during {context}" if context else ""
            self._append_log(f"Drained B1500 error queue{label}: " + " | ".join(nonzero[-6:]))
        return drained

    def _manual_safe_disconnect_b1500(self) -> None:
        if self.worker is not None and self.worker.is_alive():
            self.hrsmu_cycle_stop_event.set()
            self.wgfmu_stop_event.set()
            self._append_log("Safe disconnect requested while a measurement is running. Stop flags were set; disconnect will continue best-effort.")
        self._safe_disconnect_b1500(show_message=True)

    def _safe_disconnect_b1500(self, show_message: bool = False) -> None:
        """Best-effort safe output zero, WGFMU clear/disconnect, HRSMU CL, and session close."""
        errors: List[str] = []
        address = None
        h_force = h_common = None
        w_force = w_common = None

        try:
            address = self.wgfmu_address_var.get().strip() if self._active_tab_name() == "WGFMU Pulsed" else self.address_var.get().strip()
        except Exception:
            address = self.connected_address or self.last_wgfmu_address or "GPIB0::17::INSTR"

        try:
            h_force = int(self.force_ch_var.get() or 2)
            h_common = self._optional_int_from(self.common_ch_var, 'common channel')
        except Exception:
            h_force, h_common = self.connected_force_ch, self.connected_common_ch

        try:
            w_force = int(self.wgfmu_force_ch_var.get() or self.last_wgfmu_force_ch or 101)
            w_common = self._optional_int_from(self.wgfmu_common_ch_var, 'WGFMU common channel')
        except Exception:
            w_force, w_common = self.last_wgfmu_force_ch or 101, self.last_wgfmu_common_ch or 102

        with self.instrument_lock:
            if self.b1500 is not None:
                try:
                    force_ch = int(self.connected_force_ch) if self.connected_force_ch is not None else h_force
                    common_ch = int(self.connected_common_ch) if self.connected_common_ch is not None else h_common
                    self.b1500.force_explicit_zero(force_ch, common_ch, delay_s=0.01)
                    try:
                        self.b1500.disable(force_ch, common_ch)
                    except Exception:
                        pass
                    self._append_log(f"HRSMU channels forced to 0 V and disconnected: {force_ch}, {common_ch}.")
                except Exception as exc:
                    errors.append(f"cached HRSMU zero/CL failed: {exc}")
                try:
                    self.b1500.close()
                except Exception as exc:
                    errors.append(f"cached PyVISA close failed: {exc}")
                self.b1500 = None
                self.connected_address = None
                self.connected_force_ch = None
                self.connected_common_ch = None

        # Do not reopen WGFMU here.  WGFMU measurement/debug backends now end
        # their own waveforms at 0 V, call WGFMU_initialize(), and closeSession().
        # Tab handoff only performs PyVISA-side DV 0/CL cleanup below.
        if self.wgfmu_used_since_hrsmu_reset or self._active_tab_name() == "WGFMU Pulsed":
            self._append_log("WGFMU was used/active; UI safe disconnect will not reopen WGFMU. Proceeding with PyVISA-side DV 0/CL only.")

        # Final SCPI best-effort DV 0 / CL only on HRSMU channels.
        # WGFMU channels are controlled only through the WGFMU DLL, not SCPI CN/CL.
        if address:
            rm = None
            inst = None
            try:
                rm = pyvisa.ResourceManager()
                inst = rm.open_resource(address)
                inst.timeout = 10_000
                inst.write_termination = "\n"
                inst.read_termination = "\n"
                safe_icomp = max(abs(float(self.icomp_read_var.get() or 300e-6)), 1e-6)
                for ch in (h_force, h_common):
                    if ch is not None:
                        try:
                            inst.write(f"DV {int(ch)},0,0,{safe_icomp:.12g},0")
                        except Exception:
                            pass
                time.sleep(0.05)
                channels = []
                for ch in (h_force, h_common):
                    if ch is not None and int(ch) not in channels:
                        channels.append(int(ch))
                if channels:
                    inst.write("CL " + ",".join(str(ch) for ch in channels))
                    self._append_log("B1500 CL sent for HRSMU channels only: " + ", ".join(str(ch) for ch in channels))
                # Drain errors generated by best-effort DV/CL attempts so a later
                # WGFMU_openSession is not poisoned by stale +200 messages.
                drained_nonzero = []
                try:
                    for _ in range(20):
                        err = inst.query("ERRX?").strip()
                        if err and not err.startswith("+0") and "No Error" not in err:
                            drained_nonzero.append(err)
                        if err.startswith("+0") or "No Error" in err:
                            break
                except Exception:
                    pass
                if drained_nonzero:
                    self._append_log("Drained B1500 errors after safe disconnect: " + " | ".join(drained_nonzero[-6:]))
            except Exception as exc:
                errors.append(f"final B1500 SCPI disconnect failed: {exc}")
            finally:
                if inst is not None:
                    try:
                        inst.close()
                    except Exception:
                        pass
                if rm is not None:
                    try:
                        rm.close()
                    except Exception:
                        pass

        self.wgfmu_used_since_hrsmu_reset = False
        self.status_var.set("Disconnected safely")
        self._set_connection_indicator("disconnected")
        if errors:
            self._append_log("Safe disconnect completed with warnings:")
            for msg in errors:
                self._append_log("  " + msg)
        else:
            self._append_log("Safe disconnect complete.")
        if show_message:
            if errors:
                messagebox.showwarning("Safe disconnect completed with warnings", "\n".join(errors[-4:]))
            else:
                messagebox.showinfo("Safe disconnect", "B1500 outputs were zeroed and channels disconnected.")

    def _prepare_before_wgfmu(self, address: str, h_force: int = 2, h_common: int = 3, w_force: int = 101, w_common: int = 102) -> None:
        """Prepare for WGFMU without changing output switches by SCPI.

        Diagnostic testing showed that WGFMU_openSession works after PyVISA open/close,
        after HRSMU CL, and after HRSMU DV/CL only if the resulting +200 SCPI errors
        are drained. The old GUI handoff generated +200 by sending DV to HRSMU channels
        whose output switches were already OFF, then left those errors in the B1500
        queue. WGFMU_openSession reported those stale errors as a WGFMU failure.

        Therefore the WGFMU handoff now:
          1. closes any cached HRSMU/PyVISA object,
          2. sends no DV, CN, or CL commands,
          3. drains the B1500 ERRX? queue,
          4. lets the WGFMU DLL open/connect channels using WGFMU_openSession and
             WGFMU_connect exactly like the Keysight sample-program sequence.
        """
        errors: List[str] = []
        self._append_log("Preparing for WGFMU: closing cached HRSMU/PyVISA only; no SCPI DV/CN/CL before WGFMU_openSession.")
        with self.instrument_lock:
            if self.b1500 is not None:
                try:
                    self.b1500.close()
                    self._append_log("Cached HRSMU PyVISA resource closed before WGFMU.")
                except Exception as exc:
                    errors.append(f"cached PyVISA close before WGFMU failed: {exc}")
                self.b1500 = None
                self.connected_address = None
                self.connected_force_ch = None
                self.connected_common_ch = None

        # Remove stale B1500 SCPI errors before WGFMU_openSession.  This does not
        # alter output states; it only reads ERRX? until +0,\"No Error.\".
        try:
            self._drain_b1500_error_queue(address, context="WGFMU handoff")
        except Exception as exc:
            errors.append(f"B1500 error drain before WGFMU failed: {exc}")

        for msg in errors:
            self._append_log("WARNING: " + msg)
        time.sleep(0.3)

    def _recover_b1500_after_wgfmu_if_needed(self, p: Params) -> None:
        """Safe HRSMU-side cleanup after WGFMU without *RST or early CN.

        The previous recovery sequence used *RST and then connected HRSMU
        channels before explicitly forcing zero.  That can create an electrical
        transient when returning from the WGFMU tab to the HRSMU tab.  This
        replacement only clears/disconnects channels and leaves HRSMU CN to the
        actual measurement/read startup path.
        """
        if not self.wgfmu_used_since_hrsmu_reset:
            return

        address = p.address or self.last_wgfmu_address or "GPIB0::17::INSTR"
        h_force = int(p.force_channel) if p.force_channel is not None else int(self.force_ch_var.get() or 2)
        h_common = None if p.common_channel is None else int(p.common_channel)
        w_force = int(self.last_wgfmu_force_ch or 101)
        w_common = int(self.last_wgfmu_common_ch or 102)

        self._thread_log(
            "WGFMU was used since the last HRSMU setup; performing safe cleanup "
            f"without *RST/CN before HRSMU use at {address}."
        )
        self._invalidate_cached_b1500()

        rm = pyvisa.ResourceManager()
        inst = None
        errors: List[str] = []
        try:
            inst = rm.open_resource(address)
            inst.timeout = 10_000
            inst.write_termination = "\n"
            inst.read_termination = "\n"

            try:
                idn = inst.query("*IDN?").strip()
                self._thread_log(f"Safe cleanup connected to: {idn}")
            except Exception:
                pass

            # Clear status only; do not reset the mainframe.
            try:
                inst.write("*CLS")
            except Exception as exc:
                errors.append(f"*CLS failed: {exc}")

            # Do not send SCPI CL for the B1530A/WGFMU slot. WGFMU is cleaned up
            # only through WGFMU_disconnect/clear/initialize/closeSession in the WGFMU DLL.
            try:
                channels = [int(h_force)]
                if h_common is not None:
                    channels.append(int(h_common))
                inst.write("CL " + ",".join(str(ch) for ch in channels))
                time.sleep(0.05)
                self._thread_log("HRSMU channels disconnected during safe cleanup: " + ", ".join(str(ch) for ch in channels) + ".")
            except Exception as exc:
                errors.append(f"CL HRSMU channels failed: {exc}")

            # Basic data/ADC settings are safe and do not connect outputs.
            for cmd in ("FMT 1,1", "AIT 1,1"):
                try:
                    inst.write(cmd)
                except Exception as exc:
                    errors.append(f"{cmd} failed: {exc}")

            self.wgfmu_used_since_hrsmu_reset = False
            if errors:
                for msg in errors:
                    self._thread_log("WARNING: " + msg)
            self._thread_log("Safe cleanup after WGFMU complete; HRSMU channels will connect only when measurement starts.")
        finally:
            if inst is not None:
                try:
                    inst.close()
                except Exception:
                    pass
            try:
                rm.close()
            except Exception:
                pass

    def _get_or_open_b1500(self, p: Params):
        with self.instrument_lock:
            self._recover_b1500_after_wgfmu_if_needed(p)

            if self.b1500 is not None:
                try:
                    # Lightweight communication check. If it fails, reconnect below.
                    self.b1500.idn()
                    self._set_connection_indicator("connected")
                    return self.b1500, int(self.connected_force_ch), (None if self.connected_common_ch is None else int(self.connected_common_ch))
                except Exception as exc:
                    self._thread_log(f"Connection check failed; reconnecting: {exc}")
                    try:
                        self.b1500.close()
                    except Exception:
                        pass
                    self.b1500 = None
                    self.connected_address = None
                    self.connected_force_ch = None
                    self.connected_common_ch = None

            b1500 = B1500(p)
            self._thread_log(f"Connected to: {b1500.idn()}")

            if p.force_channel is None:
                force_ch, detected_common = detect_first_two_hrsmus(b1500.inst)
                common_ch = detected_common if p.common_channel is not None else None
            else:
                force_ch = int(p.force_channel)
                common_ch = None if p.common_channel is None else int(p.common_channel)

            if common_ch is None:
                self._thread_log(f"Using HRSMU: force={force_ch}; common is blank, so no common channel is driven.")
            else:
                self._thread_log(f"Using HRSMUs: force={force_ch}, common={common_ch}")
            b1500.setup(force_ch, common_ch)

            self.b1500 = b1500
            self.connected_address = p.address
            self.connected_force_ch = force_ch
            self.connected_common_ch = common_ch
            self._set_connection_indicator("connected")

            return b1500, force_ch, common_ch

    def _close_b1500_on_error(self) -> None:
        with self.instrument_lock:
            if self.b1500 is not None:
                try:
                    if self.connected_force_ch is not None:
                        self.b1500.force_explicit_zero(self.connected_force_ch, self.connected_common_ch, delay_s=0.002)
                except Exception:
                    pass
                try:
                    self.b1500.close()
                except Exception:
                    pass
            self.b1500 = None
            self.connected_address = None
            self.connected_force_ch = None
            self.connected_common_ch = None

    def _update_rt_estimate(self) -> None:
        self._update_estimate_var(self.rt_samples_var, self.rt_interval_var, self.rt_estimate_var)

    def _play_success_sound(self) -> None:
        """Play a short completion signal without raising if audio is unavailable."""
        try:
            self.bell()
        except Exception:
            pass
        try:
            import winsound
            winsound.MessageBeep(winsound.MB_OK)
        except Exception:
            pass

    def _interrupt_set_reset_cycling(self) -> None:
        if self.worker is not None and self.worker.is_alive():
            self.hrsmu_cycle_stop_event.set()
            self.status_var.set("SET-RESET interrupt requested — will stop after current cycle")
            self._append_log("SET-RESET safe interrupt requested. The current SET/RESET cycle will finish, then the instrument will be forced to 0 V.")
            try:
                self.cycle_interrupt_button.configure(state="disabled")
            except Exception:
                pass
        else:
            self._append_log("No SET-RESET cycling run is active.")

    def _interrupt_form_reset_cycling(self) -> None:
        if self.worker is not None and self.worker.is_alive():
            self.hrsmu_cycle_stop_event.set()
            self.status_var.set("FORM-RESET interrupt requested — will stop after current cycle")
            self._append_log("FORM-RESET safe interrupt requested. The current FORM/RESET cycle will finish, then the instrument will be forced to 0 V.")
            try:
                self.form_reset_interrupt_button.configure(state="disabled")
            except Exception:
                pass
        else:
            self._append_log("No FORM-RESET cycling run is active.")

    def _interrupt_wgfmu_targeting(self) -> None:
        if self.worker is not None and self.worker.is_alive():
            self.wgfmu_stop_event.set()
            self.status_var.set("WGFMU interrupt requested — waiting for safe stop")
            self._append_log("WGFMU safe interrupt requested. The backend will stop between WGFMU operations and then zero/clear/disconnect.")
            try:
                self.wgfmu_interrupt_button.configure(state="disabled")
            except Exception:
                pass
            try:
                if hasattr(self, "wgfmu_endurance_interrupt_button") and self.wgfmu_endurance_interrupt_button is not None:
                    self.wgfmu_endurance_interrupt_button.configure(state="disabled")
            except Exception:
                pass
        else:
            self._reset_wgfmu_run_ui_state(normal=True)
            self._append_log("No WGFMU targeting run is active.")


    def _interrupt_wgfmu_endurance(self) -> None:
        """Request a safe stop of the WGFMU Endurance worker.

        This uses the same WGFMU stop event as the other WGFMU runs, but gives
        Endurance-specific button/status/log handling.  The backend checks this
        event between execution blocks, then zeroes, clears, and disconnects.
        """
        if self.worker is not None and self.worker.is_alive():
            self.wgfmu_stop_event.set()
            self.status_var.set("WGFMU endurance interrupt requested — waiting for safe stop")
            self._append_log(
                "WGFMU endurance safe interrupt requested. The backend will stop between "
                "SET/read or RESET/read operations, then zero/clear/disconnect. Partial data will remain in memory."
            )
            try:
                if self.wgfmu_endurance_interrupt_button is not None:
                    self.wgfmu_endurance_interrupt_button.configure(state="disabled")
            except Exception:
                pass
            try:
                if hasattr(self, "wgfmu_interrupt_button"):
                    self.wgfmu_interrupt_button.configure(state="disabled")
            except Exception:
                pass
        else:
            self._reset_wgfmu_run_ui_state(normal=True)
            self._append_log("No WGFMU endurance run is active.")

    @staticmethod
    def _safe_csv_token(value: object) -> str:
        text = str(value).strip() or "value"
        return re.sub(r"[^A-Za-z0-9_.-]+", "_", text)

    @staticmethod
    def _pulse_step_amplitude_from_mode(params, step_mode: str, vp: float) -> float:
        mode = str(step_mode).strip().lower()
        if mode == "coarse":
            return float(params.Vcoarse_V)
        if mode == "med":
            return float(params.Vmed_V)
        if mode == "fine":
            return float(params.Vfine_V)
        if mode == "initial_read":
            return 0.0
        if mode == "rt":
            return float(params.Vread_V)
        return abs(float(vp)) if math.isfinite(float(vp)) else math.nan

    @staticmethod
    def _target_index_for_time(time_s: float, target_boundary_times_s: List[float], rtargets: List[float]) -> int:
        if not rtargets:
            return 1
        idx = 1
        for boundary in target_boundary_times_s:
            if time_s > boundary:
                idx += 1
        return max(1, min(idx, len(rtargets)))

    def _rewrite_wgfmu_measurement_csv_averaged(
        self,
        measurement_path: Path,
        params,
        target_boundary_times_s: List[float],
    ) -> Tuple[List[float], List[float], List[str], List[str]]:
        """Rewrite WGFMU R-target CSV to one averaged row per programming pulse.

        Final file format requested for R-targeting:
            t, pulse magnitude, R, err_frac

        R-t rows are intentionally not included here; post-target R-t data are
        saved by the R-t file policy in separate files when enabled.
        """
        try:
            raw = pd.read_csv(measurement_path, comment="#")
        except Exception:
            return [], [], [], []

        required = {"global_time_s", "target_index", "Rtarget_ohm", "phase", "cycle_index", "Vp", "I_A", "R_ohm", "step_mode", "direction"}
        if raw.empty or not required.issubset(set(raw.columns)):
            return [], [], [], []

        rows: List[dict] = []
        plot_times: List[float] = []
        plot_resistances: List[float] = []
        plot_phases: List[str] = []
        plot_modes: List[str] = []

        programming = raw[raw["phase"].astype(str) == "programming_read"].copy()
        if not programming.empty:
            group_cols = ["target_index", "Rtarget_ohm", "cycle_index", "Vp", "step_mode", "direction"]
            for keys, group in programming.groupby(group_cols, sort=True, dropna=False):
                target_index, rtarget, cycle_index, vp, step_mode, direction = keys
                currents = pd.to_numeric(group["I_A"], errors="coerce")
                finite_currents = currents[np.isfinite(currents)]
                if len(finite_currents):
                    i_mean = float(finite_currents.mean())
                    r_mean = math.inf if i_mean == 0 else abs(float(params.Vread_V) / i_mean)
                else:
                    r_mean = math.nan

                rtarget_f = float(rtarget)
                if math.isfinite(r_mean) and rtarget_f > 0:
                    err_frac = (r_mean - rtarget_f) / rtarget_f
                else:
                    err_frac = math.nan

                # Use the mean read timestamp for the averaged read point.
                t = float(pd.to_numeric(group["global_time_s"], errors="coerce").mean())
                # Keep the programming polarity in saved pulse magnitude.
                pulse_magnitude = float(vp) if math.isfinite(float(vp)) else math.nan

                pulse_type = "read" if str(step_mode) in {"initial_read", "read"} or abs(pulse_magnitude) == 0 else str(step_mode)
                rows.append({
                    "t": t,
                    "pulse_magnitude": pulse_magnitude,
                    "pulse_type": pulse_type,
                    "R": r_mean,
                    "err_frac": err_frac,
                })

                if math.isfinite(t) and math.isfinite(r_mean) and r_mean > 0:
                    plot_times.append(t)
                    plot_resistances.append(r_mean)
                    plot_phases.append("programming_read")
                    plot_modes.append(str(step_mode))

        rows = sorted(rows, key=lambda r: float("inf") if not math.isfinite(float(r["t"])) else float(r["t"]))
        with measurement_path.open("w", newline="") as f:
            f.write("# WGFMU R-targeting averaged data\n")
            f.write(f"# Device ID: {getattr(params, 'device_id', '')}\n")
            f.write(f"# Vread_V: {params.Vread_V}\n")
            f.write(f"# Rtargets_ohm: {';'.join(str(x) for x in params.Rtargets_ohm)}\n")
            for idx, rtarget in enumerate(params.Rtargets_ohm, start=1):
                f.write(f"# target_{idx}_R_ohm: {rtarget}\n")
            f.write("# Note: each data row is one programming pulse/read event; R is calculated from the mean Iread over all read samples for that event.\n")
            writer = csv.DictWriter(f, fieldnames=["t", "pulse_magnitude", "pulse_type", "R", "err_frac"])
            writer.writeheader()
            for row in rows:
                writer.writerow(row)

        return plot_times, plot_resistances, plot_phases, plot_modes

    def _write_wgfmu_averaged_error_csv(
        self,
        measurement_path: Path,
        times_s: List[float],
        resistances_ohm: List[float],
        phases: List[str],
        target_boundary_times_s: List[float],
        rtargets: List[float],
    ) -> Path:
        error_path = measurement_path.with_name(measurement_path.stem + "_error.csv")
        with error_path.open("w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["time_s", "R_ohm", "Rtarget_ohm", "error_frac", "error_percent"])
            for t, r, ph in zip(times_s, resistances_ohm, phases):
                if ph != "programming_read":
                    continue
                if not (math.isfinite(t) and math.isfinite(r) and r > 0):
                    continue
                target_idx = self._target_index_for_time(t, target_boundary_times_s, rtargets) - 1
                rtarget = rtargets[target_idx]
                error_frac = (r - rtarget) / rtarget
                writer.writerow([t, r, rtarget, error_frac, 100.0 * error_frac])
        return error_path

    def _install_wgfmu_rt_file_policy_for_backend(self, backend_module, params, run_rt_after_target: bool):
        original_rt_read = backend_module.WGFMU.rt_read
        original_write_rt_csv = backend_module.write_rt_csv
        device_token = self._safe_csv_token(getattr(params, "device_id", self.wgfmu_device_id_var.get()))

        def custom_write_rt_csv(
            measurement_path,
            target_index,
            rtarget_ohm,
            times_s,
            currents_A,
            resistances_ohm,
            Vread_V=None,
            **_kwargs,
        ):
            # Backend v2_12+/v3_12+ passes Vread_V as a keyword.  Keep this
            # UI-side filename policy compatible with that backend signature.
            try:
                vread_to_write = float(Vread_V) if Vread_V is not None else float(params.Vread_V)
            except Exception:
                vread_to_write = float(params.Vread_V)
            if not run_rt_after_target:
                return Path(measurement_path).with_name(f"{device_token}_{self._safe_csv_token(f'{rtarget_ohm:.6g}ohm')}_R-t_skipped.csv")
            rt_path = Path(measurement_path).with_name(
                f"{device_token}_{self._safe_csv_token(f'{rtarget_ohm:.6g}ohm')}.csv"
            )
            rt_path = unique_path(rt_path)
            with rt_path.open("w", newline="") as f:
                f.write("# WGFMU post-target R-t measurement\n")
                f.write(f"# Device ID: {getattr(params, 'device_id', '')}\n")
                f.write(f"# Rtarget_ohm: {rtarget_ohm}\n")
                f.write(f"# Vread_V: {vread_to_write}\n")
                writer = csv.writer(f)
                writer.writerow(["time_s", "I_A", "R_ohm", "Vread"])
                for t, i, r in zip(times_s, currents_A, resistances_ohm):
                    writer.writerow([t, i, r, vread_to_write])
            return rt_path

        backend_module.write_rt_csv = custom_write_rt_csv

        def restore() -> None:
            backend_module.WGFMU.rt_read = original_rt_read
            backend_module.write_rt_csv = original_write_rt_csv

        return restore

    def _start_wgfmu_targeting(self) -> None:
        if self.worker is not None and self.worker.is_alive():
            messagebox.showwarning("Measurement running", "A measurement is already running.")
            return

        if self._active_wgfmu_subtab_name() != "ISPP":
            return
        backend = wgfmu_backend
        try:
            p = self._wgfmu_params_from_ui()
            backend.validate_ispp(p)
        except Exception as exc:
            title = "Invalid ISPP input"
            messagebox.showerror(title, str(exc))
            return

        try:
            p.device_id = self.wgfmu_device_id_var.get().strip() or self.device_id_var.get().strip()
        except Exception:
            pass
        run_rt_after_target = bool(self.wgfmu_rt_after_r_target_var.get())

        self.wgfmu_stop_event.clear()
        self.last_wgfmu_address = p.address
        self.last_wgfmu_force_ch = int(p.force_channel) if p.force_channel is not None else 101
        self.last_wgfmu_common_ch = int(p.common_channel) if p.common_channel is not None else 102
        # Mark immediately. Even an interrupted/failed WGFMU run can leave the
        # mainframe in WGFMU state, so the next HRSMU action must recover first.
        self.wgfmu_used_since_hrsmu_reset = True
        try:
            self.wgfmu_start_button.configure(state="disabled")
            self.wgfmu_interrupt_button.configure(state="normal")
        except Exception:
            pass
        self.plotter.update_wgfmu_targeting_plot({
            "rtargets": list(p.Rtargets_ohm),
            "tolerance_frac": getattr(p, "tolerance_frac", 0.01),
            "pulse_time_s": [],
            "pulse_voltage_v": [],
            "pulse_modes": [],
            "resistance_times_s": [],
            "resistance_values_ohm": [],
            "resistance_phases": [],
            "resistance_modes": [],
            "target_boundary_times_s": [],
        })

        self._append_log("Releasing HRSMU PyVISA session before WGFMU run.")
        self._close_b1500_on_error()
        try:
            self._prepare_before_wgfmu(
                p.address,
                h_force=int(self.force_ch_var.get() or 2),
                h_common=self._optional_int_from(self.common_ch_var, 'common channel'),
                w_force=int(p.force_channel) if p.force_channel is not None else 101,
                w_common=None if p.common_channel is None else int(p.common_channel),
            )
        except Exception as exc:
            self._append_log(f"WARNING: WGFMU preparation failed; continuing: {exc}")

        label = "ISPP"
        self.status_var.set(f"{label} running")
        self.progress_var.set(0)
        self._append_log(f"{label} targets: {p.Rtargets_ohm}")
        self._append_log("WGFMU post-target full R-t: " + ("enabled" if run_rt_after_target else "disabled"))
        p.run_rt_after_target = run_rt_after_target

        def wrapped() -> None:
            restore_wgfmu_policy = self._install_wgfmu_rt_file_policy_for_backend(backend, p, run_rt_after_target)
            try:
                self._thread_progress(0, f"{label}: running")
                result = backend.run_with_params(
                    p,
                    stop_event=self.wgfmu_stop_event,
                    live_callback=lambda payload: self._thread_publish("wgfmu_live", {**payload, "tolerance_frac": getattr(p, "tolerance_frac", 0.01)}),
                    live_every_n=10,
                )
                (
                    params,
                    measurement_path,
                    pulse_time_s,
                    pulse_voltage_v,
                    pulse_modes,
                    resistance_times_s,
                    resistance_values_ohm,
                    resistance_phases,
                    resistance_modes,
                    target_boundary_times_s,
                ) = result

                (
                    averaged_times_s,
                    averaged_resistances_ohm,
                    averaged_phases,
                    averaged_modes,
                ) = self._rewrite_wgfmu_measurement_csv_averaged(
                    Path(measurement_path),
                    params,
                    target_boundary_times_s,
                )
                if averaged_times_s:
                    resistance_times_s = averaged_times_s
                    resistance_values_ohm = averaged_resistances_ohm
                    resistance_phases = averaged_phases
                    resistance_modes = averaged_modes

                self._thread_publish(
                    "wgfmu_complete",
                    {
                        "params": params,
                        "measurement_path": str(measurement_path),
                        "error_path": str(measurement_path),
                        "pulse_time_s": pulse_time_s,
                        "pulse_voltage_v": pulse_voltage_v,
                        "pulse_modes": pulse_modes,
                        "resistance_times_s": resistance_times_s,
                        "resistance_values_ohm": resistance_values_ohm,
                        "resistance_phases": resistance_phases,
                        "resistance_modes": resistance_modes,
                        "target_boundary_times_s": target_boundary_times_s,
                        "rtargets": params.Rtargets_ohm,
                        "tolerance_frac": getattr(params, "tolerance_frac", 0.01),
                    },
                )
                self._thread_progress(100, f"{label} complete")
            except Exception as exc:
                self._thread_publish("error", {"message": str(exc), "traceback": traceback.format_exc()})
            finally:
                restore_wgfmu_policy()

        self.worker = threading.Thread(target=wrapped, daemon=True)
        self.worker.start()



    def _start_auto_wgfmu_single_read(self) -> None:
        """Run a WGFMU-only single resistance read when Single is pressed on the WGFMU tab.

        This is deliberately WGFMU-only.  It does not call _params_from_ui("hrsmu"),
        _get_or_open_b1500() or any HRSMU measurement routine. It does call
        _prepare_before_wgfmu() to zero/CL HRSMU only before opening the WGFMU
        DLL session, then uses
        wgfmu_backend.run_single_read_with_params().
        """
        if self._active_tab_name() != "WGFMU Pulsed":
            return
        if self._auto_wgfmu_single_read_pending:
            return
        if self.worker is not None and self.worker.is_alive():
            self._append_log("WGFMU single read skipped: another measurement is running.")
            return

        try:
            p = self._wgfmu_params_from_ui()
        except Exception as exc:
            self._append_log(f"WGFMU single read skipped due to invalid WGFMU settings: {exc}")
            return

        self._auto_wgfmu_single_read_pending = True
        self.wgfmu_stop_event.clear()
        self.last_wgfmu_address = p.address
        self.last_wgfmu_force_ch = int(p.force_channel) if p.force_channel is not None else 101
        self.last_wgfmu_common_ch = int(p.common_channel) if p.common_channel is not None else 102
        self.wgfmu_used_since_hrsmu_reset = True
        self.single_r_var.set("R = WGFMU measuring...")
        self.status_var.set("WGFMU single read")
        self.progress_var.set(0)
        self._append_log(
            f"WGFMU single read: Vread={p.Vread_V:+.4g} V, "
            f"WGFMU force={self.last_wgfmu_force_ch}, common={self.last_wgfmu_common_ch}."
        )

        # Release any cached PyVISA object without applying a fresh HRSMU zero/CL
        # sequence.  The measurement below is purely WGFMU-based.
        with self.instrument_lock:
            if self.b1500 is not None:
                try:
                    self.b1500.close()
                except Exception:
                    pass
                self.b1500 = None
                self.connected_address = None
                self.connected_force_ch = None
                self.connected_common_ch = None

        try:
            self._prepare_before_wgfmu(
                p.address,
                h_force=int(self.force_ch_var.get() or 2),
                h_common=self._optional_int_from(self.common_ch_var, 'common channel'),
                w_force=int(p.force_channel) if p.force_channel is not None else 101,
                w_common=None if p.common_channel is None else int(p.common_channel),
            )
        except Exception as exc:
            self._append_log(f"WARNING: WGFMU single-read preparation failed; continuing: {exc}")

        def wrapped() -> None:
            try:
                self._thread_progress(0, "WGFMU single: opening session")
                params, force_ch, common_ch, current_A, resistance_ohm, raw_currents, raw_times = wgfmu_backend.run_single_read_with_params(
                    p,
                    stop_event=self.wgfmu_stop_event,
                )
                self._thread_publish(
                    "wgfmu_single_result",
                    {
                        "current_A": current_A,
                        "resistance_ohm": resistance_ohm,
                        "Vread_V": params.Vread_V,
                        "force_ch": force_ch,
                        "common_ch": common_ch,
                        "raw_currents": raw_currents,
                        "raw_times": raw_times,
                    },
                )
                self._thread_progress(100, "WGFMU single read complete")
            except Exception as exc:
                self._thread_publish("error", {"message": str(exc), "traceback": traceback.format_exc()})
            finally:
                self._auto_wgfmu_single_read_pending = False

        self.worker = threading.Thread(target=wrapped, daemon=True)
        self.worker.start()


    def _endurance_csv_path_from_ui(self, loop_index: Optional[int] = None) -> str:
        directory = Path(self.wgfmu_directory_var.get() or Path.cwd())
        device = self._safe_csv_token(self.wgfmu_device_id_var.get())
        name = self._safe_csv_token(self.wgfmu_file_name_var.get() or "WGFMU")
        if loop_index is None:
            filename = f"{device}_{name}_WGFMU_endurance.csv"
        else:
            filename = f"{device}_{name}_WGFMU_endurance_loop{int(loop_index):03d}.csv"
        # The backend save function also protects against overwriting.
        return str(directory / filename)

    def _wgfmu_endurance_params_from_ui(self):
        p = endurance_backend.EnduranceParams()
        p.address = self.wgfmu_address_var.get().strip() or "GPIB0::17::INSTR"
        dll_path = self.wgfmu_dll_path_var.get().strip()
        p.dll_path = dll_path or None
        p.force_channel = self._optional_int_from(self.wgfmu_force_ch_var, "WGFMU force channel")
        p.common_channel = self._optional_int_from(self.wgfmu_common_ch_var, "WGFMU common channel")
        p.Vread_V = self._float_from(self.wgfmu_vread_var, "WGFMU Vread")
        p.n_cycles = int(float(self.wgfmu_endurance_cycles_var.get()))
        p.time_between_pulses_s = self._float_from(self.wgfmu_endurance_time_between_var, "Endurance time between pulses")
        p.set_pulse_width_s = self._float_from(self.wgfmu_endurance_set_width_var, "Endurance SET width")
        p.set_pulse_magnitude_V = self._float_from(self.wgfmu_endurance_set_mag_var, "Endurance SET magnitude")
        p.reset_pulse_width_s = self._float_from(self.wgfmu_endurance_reset_width_var, "Endurance RESET width")
        p.reset_pulse_magnitude_V = self._float_from(self.wgfmu_endurance_reset_mag_var, "Endurance RESET magnitude")
        p.edge_time_s = self._float_from(self.wgfmu_endurance_edge_var, "Endurance edge time")
        p.read_settle_s = self._float_from(self.wgfmu_endurance_read_settle_var, "Endurance read settle")
        p.averaging_time_s = self._float_from(self.wgfmu_endurance_averaging_var, "Endurance averaging time")
        p.sample_period_s = self._float_from(self.wgfmu_endurance_sample_period_var, "Endurance sample period")
        p.N_read_samples = int(float(self.wgfmu_endurance_n_read_var.get()))
        p.update_every = int(float(self.wgfmu_endurance_update_every_var.get()))
        return p

    def _start_wgfmu_endurance(self) -> None:
        if self.worker is not None and self.worker.is_alive():
            messagebox.showwarning("Measurement running", "A measurement is already running.")
            return
        try:
            p = self._wgfmu_endurance_params_from_ui()
            if p.force_channel is None:
                raise ValueError("WGFMU force channel is required for endurance.")
            if p.n_cycles < 1:
                raise ValueError("Endurance N cycles must be >= 1")
            if p.update_every < 1:
                raise ValueError("Endurance update every N cycles must be >= 1")
            loop_enabled = bool(self.wgfmu_endurance_loop_var.get())
            m_loops = int(float(self.wgfmu_endurance_m_loops_var.get())) if loop_enabled else 1
            if m_loops < 1:
                raise ValueError("Endurance M loops must be >= 1")
            loop_stop_enabled = bool(self.wgfmu_endurance_loop_stop_var.get())
            min_onoff = self._float_from(self.wgfmu_endurance_min_onoff_var, "Endurance min. ON/OFF")
            if loop_stop_enabled and min_onoff <= 0:
                raise ValueError("Endurance min. ON/OFF must be > 0")
            auto_save = bool(self.wgfmu_endurance_auto_save_var.get()) or loop_enabled
            skip_plot = bool(self.wgfmu_endurance_skip_plot_var.get())
        except Exception as exc:
            messagebox.showerror("Invalid WGFMU endurance input", str(exc))
            return

        self.wgfmu_stop_event.clear()
        self.latest_endurance_params = p
        self.latest_endurance_records = []
        self.last_wgfmu_address = p.address
        self.last_wgfmu_force_ch = int(p.force_channel) if p.force_channel is not None else 101
        self.last_wgfmu_common_ch = int(p.common_channel) if p.common_channel is not None else 102
        self.wgfmu_used_since_hrsmu_reset = True
        self.save_check_var.set("")
        self.fig_check_var.set("")
        self.progress_var.set(0)
        self.status_var.set("WGFMU endurance running")
        try:
            self.wgfmu_endurance_start_button.configure(state="disabled")
            self.wgfmu_endurance_interrupt_button.configure(state="normal")
        except Exception:
            pass
        if skip_plot:
            try:
                fig = getattr(self.plotter, "wgfmu_endurance_fig", None)
                if fig is not None and plt.fignum_exists(fig.number):
                    plt.close(fig)
                self.plotter.wgfmu_endurance_fig = None
                self.plotter.wgfmu_endurance_axes = None
            except Exception:
                pass
        else:
            self.plotter.update_wgfmu_endurance_plot({
                "pulse_cycle_x": [], "pulse_voltage_v": [], "pulse_modes": [],
                "resistance_cycles": [], "resistance_values_ohm": [], "resistance_ops": [],
            })

        self._append_log("Releasing HRSMU PyVISA session before WGFMU endurance run.")
        self._close_b1500_on_error()
        try:
            self._prepare_before_wgfmu(
                p.address,
                h_force=int(self.force_ch_var.get() or 2),
                h_common=self._optional_int_from(self.common_ch_var, 'common channel'),
                w_force=int(p.force_channel) if p.force_channel is not None else 101,
                w_common=None if p.common_channel is None else int(p.common_channel),
            )
        except Exception as exc:
            self._append_log(f"WARNING: WGFMU endurance preparation failed; continuing: {exc}")

        def worker() -> None:
            all_records = []
            autosave_paths = []
            last_result = None
            interrupted = False
            try:
                for loop_idx in range(1, m_loops + 1):
                    if self.wgfmu_stop_event.is_set():
                        interrupted = True
                        break
                    self._thread_log(
                        f"WGFMU endurance loop {loop_idx}/{m_loops} started; "
                        f"{p.n_cycles} cycles per loop."
                    )

                    def live(payload, loop_index=loop_idx):
                        payload = dict(payload)
                        payload["loop_index"] = loop_index
                        payload["loop_total"] = m_loops
                        payload["skip_plot"] = skip_plot
                        self._thread_publish("wgfmu_endurance_live", payload)

                    result = endurance_backend.run_endurance(
                        p,
                        stop_event=self.wgfmu_stop_event,
                        progress_callback=lambda value, text, loop_index=loop_idx: self._thread_progress(
                            ((loop_index - 1) + max(0.0, min(100.0, float(value))) / 100.0) * 100.0 / m_loops,
                            f"Loop {loop_index}/{m_loops}: {text}",
                        ),
                        live_callback=None if skip_plot else live,
                        log_callback=self._thread_log,
                    )
                    last_result = dict(result)
                    last_result["loop_index"] = loop_idx
                    last_result["loop_total"] = m_loops
                    last_result["skip_plot"] = skip_plot
                    loop_records = []
                    for rec in result.get("records", []) or []:
                        rec2 = dict(rec)
                        rec2["loop"] = loop_idx
                        loop_records.append(rec2)
                    all_records.extend(loop_records)

                    loop_interrupted = bool(result.get("interrupted", False)) or self.wgfmu_stop_event.is_set()
                    if auto_save and loop_records and not loop_interrupted:
                        csv_path = endurance_backend.save_endurance_csv(
                            self._endurance_csv_path_from_ui(loop_idx if loop_enabled else None),
                            p,
                            loop_records,
                        )
                        autosave_paths.append(str(csv_path))
                        self._thread_log(f"WGFMU endurance loop {loop_idx}/{m_loops} auto-saved: {csv_path}")
                    if loop_stop_enabled and not loop_interrupted:
                        summary = endurance_backend.endurance_summary(loop_records)
                        onoff = float(summary.get("on_off_ratio", math.nan))
                        if math.isfinite(onoff):
                            self._thread_log(
                                f"WGFMU endurance loop {loop_idx}/{m_loops}: ON/OFF = {onoff:.6g} "
                                f"(minimum required {min_onoff:.6g})."
                            )
                        else:
                            self._thread_log(
                                f"WGFMU endurance loop {loop_idx}/{m_loops}: ON/OFF could not be calculated; "
                                "stopping by loop stop condition."
                            )
                        if (not math.isfinite(onoff)) or onoff < min_onoff:
                            self._thread_log(
                                f"WGFMU endurance loop stop condition failed after loop {loop_idx}: "
                                f"ON/OFF={onoff:.6g} < {min_onoff:.6g}. Stopping before next loop."
                            )
                            break
                    if loop_interrupted:
                        interrupted = True
                        break

                if last_result is None:
                    last_result = {
                        "pulse_cycle_x": [], "pulse_voltage_v": [], "pulse_modes": [],
                        "resistance_cycles": [], "resistance_values_ohm": [], "resistance_ops": [],
                        "records": [], "interrupted": True, "Vread_V": p.Vread_V,
                    }
                final_result = dict(last_result)
                final_result["records"] = all_records if all_records else list(last_result.get("records", []) or [])
                final_result["interrupted"] = interrupted or bool(last_result.get("interrupted", False))
                final_result["loop_enabled"] = loop_enabled
                final_result["loop_total"] = m_loops
                final_result["autosave_paths"] = autosave_paths
                final_result["auto_save"] = auto_save
                final_result["skip_plot"] = skip_plot
                final_result["loop_stop_condition"] = loop_stop_enabled
                final_result["min_onoff"] = min_onoff
                self._thread_publish("wgfmu_endurance_complete", final_result)
            except Exception:
                self._thread_publish("worker_error", {"message": traceback.format_exc().splitlines()[-1], "traceback": traceback.format_exc()})

        self.worker = threading.Thread(target=worker, daemon=True)
        self.worker.start()

    def _start_wgfmu_rt_measurement(self) -> None:
        if self.worker is not None and self.worker.is_alive():
            messagebox.showwarning("Measurement running", "A measurement is already running.")
            return

        try:
            p = self._wgfmu_params_from_ui()
            n_samples = int(float(self.wgfmu_rt_samples_var.get()))
            rt_interval_s = self._float_from(self.wgfmu_rt_interval_var, "WGFMU R-t interval")
            plot_every = int(float(self.wgfmu_rt_plot_every_var.get()))
            if n_samples < 1:
                raise ValueError("WGFMU R-t samples must be >= 1")
            if rt_interval_s <= 0:
                raise ValueError("WGFMU R-t interval must be > 0")
            if plot_every < 1:
                raise ValueError("WGFMU R-t refresh plot points must be >= 1")

            # WGFMU rt_read uses duration and interval to determine sample count:
            # n = floor(duration / interval) + 1.  Use (N-1)*interval to obtain N samples.
            p.rt_sample_period_s = rt_interval_s
            p.rt_measure_duration_s = max(0.0, (n_samples - 1) * rt_interval_s)
            p.rt_plot_every = plot_every
        except Exception as exc:
            messagebox.showerror("Invalid WGFMU R-t input", str(exc))
            return

        self.wgfmu_stop_event.clear()
        self.last_wgfmu_address = p.address
        self.last_wgfmu_force_ch = int(p.force_channel) if p.force_channel is not None else 101
        self.last_wgfmu_common_ch = int(p.common_channel) if p.common_channel is not None else 102
        self.wgfmu_used_since_hrsmu_reset = True
        self.save_check_var.set("")
        self.fig_check_var.set("")
        self.progress_var.set(0)
        self.status_var.set("WGFMU R-t running")
        self._append_log(
            f"WGFMU R-t: Vread={p.Vread_V:+.4g} V, samples={n_samples}, interval={p.rt_sample_period_s:g} s, "
            f"live refresh every {plot_every} samples"
        )

        self._append_log("Releasing HRSMU PyVISA session before WGFMU R-t run.")
        self._close_b1500_on_error()
        try:
            self._prepare_before_wgfmu(
                p.address,
                h_force=int(self.force_ch_var.get() or 2),
                h_common=self._optional_int_from(self.common_ch_var, 'common channel'),
                w_force=int(p.force_channel) if p.force_channel is not None else 101,
                w_common=None if p.common_channel is None else int(p.common_channel),
            )
        except Exception as exc:
            self._append_log(f"WARNING: WGFMU R-t preparation failed; continuing: {exc}")

        def rows_from_payload(payload: dict, params) -> pd.DataFrame:
            rows = []
            times_s = payload.get("time_s", []) or []
            currents_A = payload.get("current_A", []) or []
            resistances_ohm = payload.get("resistance_ohm", []) or []
            for idx, (t, i, r) in enumerate(zip(times_s, currents_A, resistances_ohm)):
                rows.append({
                    "cycle": 1,
                    "phase": "rt",
                    "point_index": idx,
                    "time_s": t,
                    "V_force": params.Vread_V,
                    "Vread": params.Vread_V,
                    "I_meas": i,
                    "I_abs": abs(i) if math.isfinite(i) else math.nan,
                    "R_ohm": r,
                    "Icomp_A": params.read_Icomp_A,
                    "compliance_hit": 0,
                    "measured": 1,
                })
            return pd.DataFrame(rows)

        def wrapped() -> None:
            final_payload = None

            def live_cb(payload: dict) -> None:
                nonlocal final_payload
                final_payload = payload
                df = rows_from_payload(payload, p)
                completed = int(payload.get("completed", len(df)) or len(df))
                total = int(payload.get("total", n_samples) or n_samples)
                self._thread_publish("rt_update", {
                    "operation": "WGFMU_R_T",
                    "df": df,
                    "force_ch": payload.get("force_ch"),
                    "common_ch": payload.get("common_ch"),
                    "completed": completed,
                    "total": total,
                })
                self._thread_progress(100.0 * completed / max(1, total), f"WGFMU R-t: {completed}/{total} samples")

            try:
                self._thread_progress(0, "WGFMU R-t: opening session")
                result = wgfmu_backend.run_rt_with_params(
                    p,
                    stop_event=self.wgfmu_stop_event,
                    live_callback=live_cb,
                )
                params, measurement_path, force_ch, common_ch, times_s, currents_A, resistances_ohm = result

                if final_payload is not None:
                    df = rows_from_payload(final_payload, params)
                else:
                    df = rows_from_payload({
                        "time_s": times_s,
                        "current_A": currents_A,
                        "resistance_ohm": resistances_ohm,
                    }, params)

                self._thread_publish("rt_complete", {
                    "operation": "WGFMU_R_T",
                    "df": df,
                    "force_ch": force_ch,
                    "common_ch": common_ch,
                    "elapsed": times_s[-1] if times_s else 0.0,
                    "measurement_path": str(measurement_path),
                })
                self._thread_progress(100, "WGFMU R-t complete")
            except Exception as exc:
                self._thread_publish("error", {"message": str(exc), "traceback": traceback.format_exc()})

        self.worker = threading.Thread(target=wrapped, daemon=True)
        self.worker.start()

    def _start_rt_measurement(self) -> None:
        if self.worker is not None and self.worker.is_alive():
            messagebox.showwarning("Measurement running", "A measurement is already running.")
            return
        try:
            p = self._params_from_ui("hrsmu")
        except Exception as exc:
            messagebox.showerror("Invalid input", str(exc))
            return

        self.save_check_var.set("")
        self.fig_check_var.set("")
        self.progress_var.set(0)
        self.cycle_status_var.set("")
        self.status_var.set("Running R-t")
        self._append_log(
            f"R-t sampling: continuous Vread={p.Vread_V:+.4g} V, "
            f"samples={p.rt_samples}, interval={p.rt_interval_s:g} s, "
            f"refresh={p.rt_plot_every} points"
        )

        def wrapped() -> None:
            b1500 = None
            force_ch = None
            common_ch = None
            try:
                self._thread_progress(0, "R-t: checking connection")
                b1500, force_ch, common_ch = self._get_or_open_b1500(p)
                runner = MeasurementRunner(
                    p, b1500, force_ch, common_ch,
                    self._thread_log, self._thread_publish, self._thread_progress,
                )
                runner.run_rt()
            except Exception as exc:
                self._close_b1500_on_error()
                self._thread_publish("error", {"message": str(exc), "traceback": traceback.format_exc()})
            finally:
                if b1500 is not None and force_ch is not None:
                    try:
                        b1500.force_explicit_zero(force_ch, common_ch, delay_s=0.002)
                    except Exception:
                        pass

        self.worker = threading.Thread(target=wrapped, daemon=True)
        self.worker.start()

    def _start_single_read(self) -> None:
        if self._active_tab_name() == "WGFMU Pulsed":
            self._start_auto_wgfmu_single_read()
            return
        if self.worker is not None and self.worker.is_alive():
            messagebox.showwarning("Measurement running", "A measurement is already running.")
            return

        try:
            p = self._params_from_ui("hrsmu")
        except Exception as exc:
            messagebox.showerror("Invalid input", str(exc))
            return

        self.single_r_var.set("R = measuring...")
        self.status_var.set("Running single read")
        self.progress_var.set(0)

        def wrapped() -> None:
            b1500 = None
            force_ch = None
            common_ch = None
            try:
                self._thread_progress(0, "Single read: checking connection")
                b1500, force_ch, common_ch = self._get_or_open_b1500(p)

                # Use the dedicated read compliance for Single R.
                single_icomp_A = p.Icomp_read_A
                single_pulse_s = 2e-3

                self._thread_progress(35, "Single read: short Vread pulse")
                if common_ch is not None:
                    b1500.force_voltage(common_ch, 0.0, single_icomp_A)
                b1500.force_voltage(force_ch, p.Vread_V, single_icomp_A)
                time.sleep(single_pulse_s)

                self._thread_progress(70, "Single read: measuring current")
                current_A = b1500.measure_current(force_ch)
                resistance_ohm = resistance_from_vi(p.Vread_V, current_A)

                self._thread_progress(90, "Single read: forcing zero")
                b1500.force_explicit_zero(force_ch, common_ch, delay_s=0.002)

                self._thread_publish(
                    "single_result",
                    {
                        "current_A": current_A,
                        "resistance_ohm": resistance_ohm,
                        "force_ch": force_ch,
                        "common_ch": common_ch,
                    },
                )
                self._thread_progress(100, "Single read complete")
            except Exception as exc:
                self._close_b1500_on_error()
                self._thread_publish("error", {"message": str(exc), "traceback": traceback.format_exc()})
            finally:
                if b1500 is not None and force_ch is not None:
                    try:
                        b1500.force_explicit_zero(force_ch, common_ch, delay_s=0.002)
                    except Exception:
                        pass

        self.worker = threading.Thread(target=wrapped, daemon=True)
        self.worker.start()

    def _start_measurement(self, mode: str) -> None:
        if self.worker is not None and self.worker.is_alive():
            messagebox.showwarning("Measurement running", "A measurement is already running.")
            return
        try:
            p = self._params_from_ui("hrsmu")
        except Exception as exc:
            messagebox.showerror("Invalid input", str(exc))
            return
        try:
            b1500, force_ch, common_ch = self._get_or_open_b1500(p)
        except Exception as exc:
            messagebox.showerror("Connection error", str(exc))
            self._append_log("CONNECTION ERROR: " + str(exc))
            return

        self.save_check_var.set("")
        self.fig_check_var.set("")
        self.progress_var.set(0)
        self.cycle_status_var.set("")
        self.hrsmu_cycle_stop_event.clear()

        if mode == "form":
            runner = MeasurementRunner(p, b1500, force_ch, common_ch, self._thread_log, self._thread_publish, self._thread_progress)
            target = runner.run_single_form
            self.status_var.set("Running FORM")
        elif mode == "set":
            runner = MeasurementRunner(p, b1500, force_ch, common_ch, self._thread_log, self._thread_publish, self._thread_progress)
            target = runner.run_single_set
            self.status_var.set("Running SET")
        elif mode == "reset":
            runner = MeasurementRunner(p, b1500, force_ch, common_ch, self._thread_log, self._thread_publish, self._thread_progress)
            target = runner.run_single_reset
            self.status_var.set("Running RESET")
        else:
            target = None
            if mode == "form_reset_cycles":
                self.status_var.set("Running FORM-RESET cycling")
                try:
                    self.form_reset_start_button.configure(state="disabled")
                    self.form_reset_interrupt_button.configure(state="normal")
                except Exception:
                    pass
            else:
                self.status_var.set("Running SET-RESET cycling")
                try:
                    self.cycle_start_button.configure(state="disabled")
                    self.cycle_interrupt_button.configure(state="normal")
                except Exception:
                    pass

        def wrapped() -> None:
            try:
                if mode not in {"cycles", "form_reset_cycles"}:
                    target()
                    self._thread_publish("done", {"mode": mode})
                    return

                requested_cycles = int(p.N_cycles)
                # Store exactly one latest dataframe per completed cycle.
                # The backend is run with N_cycles=1 repeatedly for safe interruption,
                # so its normal "measurement_complete" event would contain only the
                # last one-cycle dataframe.  Do not let that overwrite the cumulative
                # dataframe used by Save Data.
                accumulated_by_cycle: dict[int, pd.DataFrame] = {}
                interrupted = False

                for cycle_idx in range(1, requested_cycles + 1):
                    if self.hrsmu_cycle_stop_event.is_set():
                        interrupted = True
                        break

                    cycle_params = copy.deepcopy(p)
                    cycle_params.N_cycles = 1
                    form_reset_parts: dict[str, pd.DataFrame] = {}

                    def publish_combined_cycle(df: pd.DataFrame, payload: dict, cycle_idx: int = cycle_idx) -> None:
                        try:
                            add_extraction_attrs(df, "cycles")
                        except TypeError:
                            add_extraction_attrs(df)

                        accumulated_by_cycle[cycle_idx] = df
                        combined = pd.concat(
                            [accumulated_by_cycle[k] for k in sorted(accumulated_by_cycle)],
                            ignore_index=True,
                        )
                        try:
                            add_extraction_attrs(combined, "cycles")
                        except TypeError:
                            add_extraction_attrs(combined)

                        new_payload = dict(payload)
                        new_payload["df"] = combined
                        new_payload["cycle"] = cycle_idx
                        new_payload["total"] = requested_cycles
                        new_payload["operation"] = "FORM_RESET_CYCLES" if mode == "form_reset_cycles" else "SET_RESET_CYCLES"
                        self._thread_publish("plot_cycle", new_payload)

                    def cycle_publish(kind: str, payload: dict, cycle_idx: int = cycle_idx) -> None:
                        if kind == "cycle_status":
                            self._thread_publish("cycle_status", {"cycle": cycle_idx, "total": requested_cycles})
                            return

                        if mode == "cycles" and kind == "plot_cycle":
                            df = payload["df"].copy()
                            if "cycle" in df.columns:
                                df["cycle"] = cycle_idx
                            else:
                                df.insert(0, "cycle", cycle_idx)

                            # Keep one dataframe per cycle and concatenate vertically.
                            # If the backend publishes more than once for the same cycle,
                            # the latest version replaces the previous version instead
                            # of being duplicated in the saved file.
                            publish_combined_cycle(df, payload, cycle_idx)
                            return

                        if mode == "form_reset_cycles" and kind == "plot_single":
                            operation = str(payload.get("operation", "")).upper()
                            if operation in {"FORM", "RESET"}:
                                df = payload["df"].copy()
                                if "cycle" in df.columns:
                                    df["cycle"] = cycle_idx
                                else:
                                    df.insert(0, "cycle", cycle_idx)
                                form_reset_parts[operation] = df

                                if operation == "RESET":
                                    ordered_parts = [form_reset_parts[k] for k in ("FORM", "RESET") if k in form_reset_parts]
                                    if ordered_parts:
                                        cycle_df = pd.concat(ordered_parts, ignore_index=True)
                                        publish_combined_cycle(cycle_df, payload, cycle_idx)
                                return

                        if kind == "measurement_complete":
                            # Suppress backend single-operation/single-cycle completion dataframes;
                            # otherwise _poll_queue would store only the last operation or last cycle
                            # and Save Data would not write the cumulative multi-cycle dataframe.
                            return

                        self._thread_publish(kind, payload)

                    runner = MeasurementRunner(cycle_params, b1500, force_ch, common_ch, self._thread_log, cycle_publish, self._thread_progress)
                    if mode == "form_reset_cycles":
                        self._thread_publish("cycle_status", {"cycle": cycle_idx, "total": requested_cycles})
                        runner.run_single_form()
                        runner.run_single_reset()
                    else:
                        runner.run_set_reset_cycling()

                    if self.hrsmu_cycle_stop_event.is_set():
                        interrupted = True
                        break

                try:
                    b1500.force_explicit_zero(force_ch, common_ch, delay_s=0.002)
                except Exception:
                    pass

                self._thread_publish("done", {"mode": mode, "interrupted": interrupted})
            except Exception as exc:
                self._close_b1500_on_error()
                self._thread_publish("error", {"message": str(exc), "traceback": traceback.format_exc()})
            finally:
                if mode in {"cycles", "form_reset_cycles"}:
                    try:
                        b1500.force_explicit_zero(force_ch, common_ch, delay_s=0.002)
                    except Exception:
                        pass

        self.worker = threading.Thread(target=wrapped, daemon=True)
        self.worker.start()





    def _save_data(self) -> None:
        if self.latest_df is None or self.latest_df.empty or self.latest_params is None or self.latest_operation is None:
            messagebox.showwarning("No data", "No measurement data available to save.")
            return
        try:
            if self.latest_operation == "WGFMU_ENDURANCE":
                if self.latest_endurance_params is None or not self.latest_endurance_records:
                    raise ValueError("No WGFMU endurance data are available in memory.")
                csv_path = Path(self._endurance_csv_path_from_ui())
                csv_path = endurance_backend.save_endurance_csv(
                    csv_path, self.latest_endurance_params, self.latest_endurance_records
                )
            elif self.latest_operation == "WGFMU_R_T":
                # Standalone WGFMU R-t uses the WGFMU save fields and writes the
                # same simple R-t CSV structure as ISPP post-target R-t.
                directory = Path(self.wgfmu_directory_var.get().strip() or str(Path.cwd()))
                directory.mkdir(parents=True, exist_ok=True)
                filename = Path(self.wgfmu_file_name_var.get().strip() or "WGFMU").name
                csv_path = ensure_suffix(directory / filename, ".csv")  # exact requested name; overwrite if present

                with csv_path.open("w", newline="") as f:
                    writer = csv.writer(f)
                    writer.writerow(["time_s", "I_A", "R_ohm", "Vread"])
                    for _, row in self.latest_df.iterrows():
                        writer.writerow([
                            row.get("time_s", math.nan),
                            row.get("I_meas", math.nan),
                            row.get("R_ohm", math.nan),
                            row.get("Vread", row.get("V_force", math.nan)),
                        ])
            else:
                p = self._params_from_ui("hrsmu")
                latest_p = self.latest_params
                latest_p.device_id = p.device_id
                latest_p.file_name = p.file_name
                latest_p.save_directory = p.save_directory

                directory = Path(latest_p.save_directory)
                directory.mkdir(parents=True, exist_ok=True)

                filename = latest_p.file_name.strip() or "C2C"
                filename = Path(filename).name
                csv_path = unique_path(ensure_suffix(directory / filename, ".csv"))
                save_vi_csv(csv_path, self.latest_df, latest_p, self.latest_operation, self.latest_force_ch, self.latest_common_ch)

            self._append_log(f"Saved data: {csv_path}")
            self.save_check_var.set("✓")
        except Exception as exc:
            messagebox.showerror("Save error", str(exc))
            self._append_log("SAVE ERROR: " + str(exc))

    def _save_figures(self, auto: bool = False, base_override: Optional[str] = None) -> None:
        figures = self.plotter.active_figures()
        if not figures:
            if not auto:
                self._append_log("No figures available to save.")
            return
        try:
            if self._active_tab_name() == "WGFMU Pulsed":
                directory = Path(self.wgfmu_directory_var.get().strip() or str(Path.cwd()))
                file_name = self.wgfmu_file_name_var.get().strip() or "WGFMU"
            else:
                directory = Path(self.directory_var.get().strip() or str(Path.cwd()))
                file_name = self.file_name_var.get().strip() or "C2C"
            directory.mkdir(parents=True, exist_ok=True)

            if base_override is None:
                base_override = Path(file_name).name

            saved_paths = []
            for name, fig in figures:
                base_path = directory / f"{base_override}_{name}.png"
                path = unique_path(base_path)
                fig.savefig(path, dpi=300, bbox_inches="tight")
                saved_paths.append(path)

            for path in saved_paths:
                self._append_log(f"Saved figure: {path}")

            self.fig_check_var.set("✓")
        except Exception as exc:
            messagebox.showerror("Save figures error", str(exc))
            self._append_log("SAVE FIGURES ERROR: " + str(exc))

    def _merge_form_files(self) -> None:
        try:
            p = self._params_from_ui("hrsmu")
            directory = Path(p.save_directory)
            if not directory.is_dir():
                messagebox.showerror("Merge Forms Error", f"Directory does not exist:\n{directory}")
                return

            form_files = [
                f for f in directory.glob("*.csv")
                if "form" in f.name.lower() and f.name.lower() != "mf.csv"
            ]
            form_files = sorted(form_files, key=form_file_sort_key)

            if len(form_files) <= 1:
                messagebox.showerror(
                    "Merge Forms Error",
                    "Need at least two CSV files with 'form' in the filename to merge."
                )
                return

            merged_parts = []
            for f in form_files:
                merged_parts.append(read_vi_file_for_merge(f))

            merged = pd.concat(merged_parts, ignore_index=True)
            out_path = directory / "MF.csv"

            with out_path.open("w", newline="") as f:
                writer = csv.writer(f)
                writer.writerow(["V", "I"])
                for _, row in merged.iterrows():
                    writer.writerow([row["V"], row["I"]])

            self._append_log(f"Merged {len(form_files)} FORM files into: {out_path}")

            delete_originals = messagebox.askyesno(
                "Merge Forms Complete",
                f"Merged {len(form_files)} files into:\n{out_path}\n\n"
                "Delete the original files with 'form' in their name from this directory?"
            )

            if delete_originals:
                deleted = 0
                for f in form_files:
                    try:
                        if f.resolve() != out_path.resolve():
                            f.unlink()
                            deleted += 1
                    except Exception as exc:
                        self._append_log(f"Could not delete {f}: {exc}")
                self._append_log(f"Deleted {deleted} original FORM files after merge.")

        except Exception as exc:
            messagebox.showerror("Merge Forms Error", str(exc))
            self._append_log("MERGE FORMS ERROR: " + str(exc))

    def _thread_log(self, msg: str) -> None:
        self.msg_queue.put(("log", {"message": msg}))

    def _thread_publish(self, kind: str, payload: dict) -> None:
        # WGFMU live plot payloads can become very large during long ISPP runs.
        # Keep only the newest live-update packet in the Tk queue so old plot frames
        # cannot starve the final completion packet and leave buttons disabled.
        if kind in {"wgfmu_live", "wgfmu_endurance_live"}:
            try:
                with self.msg_queue.mutex:
                    self.msg_queue.queue = type(self.msg_queue.queue)(
                        item for item in self.msg_queue.queue if item[0] != kind
                    )
            except Exception:
                pass
        self.msg_queue.put((kind, payload))

    def _thread_progress(self, value: float, text: str) -> None:
        self.msg_queue.put(("progress", {"value": value, "text": text}))

    def _store_latest(self, operation: str, df: pd.DataFrame, force_ch, common_ch,
                      r_before: Optional[float] = None, r_after: Optional[float] = None) -> None:
        self.latest_df = df.copy()
        if str(operation).startswith("WGFMU"):
            self.latest_params = self._params_from_ui("wgfmu")
        else:
            self.latest_params = self._params_from_ui("hrsmu")
        self.latest_operation = operation
        self.latest_force_ch = force_ch
        self.latest_common_ch = common_ch
        self.latest_r_before = r_before
        self.latest_r_after = r_after

    def _reset_wgfmu_run_ui_state(self, normal: bool = True) -> None:
        """Return WGFMU/ISPP controls to idle state after completion/error.

        This is deliberately independent of Connect/Disconnect buttons. It only
        resets the run-control state so a finished backend cannot leave the UI
        stuck with Interrupt safely highlighted.
        """
        try:
            self.wgfmu_start_button.configure(state="normal")
            self.wgfmu_interrupt_button.configure(state="disabled")
        except Exception:
            pass
        try:
            if hasattr(self, "wgfmu_endurance_start_button") and self.wgfmu_endurance_start_button is not None:
                self.wgfmu_endurance_start_button.configure(state="normal")
                self.wgfmu_endurance_interrupt_button.configure(state="disabled")
        except Exception:
            pass
        try:
            self.wgfmu_stop_event.clear()
        except Exception:
            pass
        try:
            self.worker = None
        except Exception:
            pass

    def _schedule_poll_queue(self) -> None:
        """Schedule queue polling only while the Tk app still exists.

        Keeping the after id lets the close handler cancel it cleanly. This also
        avoids Tk/Matplotlib callbacks firing after the root has been destroyed.
        """
        if getattr(self, "_closing", False):
            return
        try:
            if not self.winfo_exists():
                return
            self._poll_after_id = self.after(100, self._poll_queue)
        except tk.TclError:
            self._poll_after_id = None

    def _cancel_all_tk_after_callbacks(self) -> None:
        """Best-effort cancellation of pending Tk callbacks before destroying root.

        Matplotlib's TkAgg backend can create internal callbacks named
        delayed_destroy. If the main Tk root is destroyed while one remains
        pending, Tcl prints errors such as
        'invalid command name "...delayed_destroy"'. On application shutdown it is
        safe to cancel every outstanding after callback.
        """
        try:
            after_ids = self.tk.call("after", "info")
        except tk.TclError:
            return
        if isinstance(after_ids, str):
            after_ids = after_ids.split()
        for after_id in list(after_ids):
            try:
                self.after_cancel(after_id)
            except Exception:
                pass

    def _poll_queue(self) -> None:
        if getattr(self, "_closing", False):
            return
        self._poll_after_id = None
        try:
            while True:
                kind, payload = self.msg_queue.get_nowait()
                if kind == "log":
                    self._append_log(payload["message"])
                elif kind == "progress":
                    self.progress_var.set(payload["value"])
                    self.status_var.set(payload["text"])
                elif kind == "cycle_status":
                    self.cycle_status_var.set(f"Cycle {payload['cycle']}/{payload['total']}")
                elif kind == "plot_cycle":
                    self._set_connection_indicator("connected")
                    cycle_operation = payload.get("operation", "SET_RESET_CYCLES")
                    self._store_latest(cycle_operation, payload["df"], payload["force_ch"], payload["common_ch"])
                    self.plotter.update_cycle_plots(payload["df"], payload["cycle"])
                    state_df = payload["df"][payload["df"]["phase"].isin(["after_set", "after_reset", "after_form"])]
                    if not state_df.empty:
                        last_state = state_df.iloc[-1]
                        self.single_r_var.set(f"R = {format_ohms(resistance_from_vi(last_state['V_force'], last_state['I_meas']))}")
                    self.status_var.set(f"Completed cycle {payload['cycle']} — data are in memory")
                elif kind == "plot_single":
                    self._set_connection_indicator("connected")
                    self._store_latest(payload["operation"], payload["df"], payload["force_ch"], payload["common_ch"],
                                       payload["r_before"], payload["r_after"])
                    self.plotter.plot_single_operation(payload["operation"], payload["df"], payload["r_before"], payload["r_after"])
                    if payload["operation"] == "SET":
                        self._sync_wgfmu_lrs_hrs_from_set(payload["r_before"], payload["r_after"])
                    if payload["operation"] in {"FORM", "SET", "RESET"}:
                        self.single_r_var.set(f"R = {format_ohms(payload['r_after'])}")
                    self.status_var.set(f"{payload['operation']} complete — data are in memory")
                elif kind == "measurement_complete":
                    self._store_latest(payload["operation"], payload["df"], payload["force_ch"], payload["common_ch"])
                    self.status_var.set("Measurement complete — data are in memory")
                elif kind == "single_result":
                    self._set_connection_indicator("connected")
                    r = payload["resistance_ohm"]
                    i = payload["current_A"]
                    self.single_r_var.set(f"R = {format_ohms(r)}")
                    self.status_var.set("Single read complete")
                    self._append_log(
                        f"Single read: I={i:+.4e} A, R={format_ohms(r)} "
                        f"(force={payload['force_ch']}, common={payload['common_ch']})"
                    )
                elif kind == "wgfmu_single_result":
                    self._set_connection_indicator("connected")
                    r = payload["resistance_ohm"]
                    i = payload["current_A"]
                    self.single_r_var.set(f"R = {format_ohms(r)}")
                    self.status_var.set("WGFMU single read complete")
                    self._append_log(
                        f"WGFMU single read: Vread={payload.get('Vread_V', math.nan):+.4g} V, "
                        f"I={i:+.4e} A, R={format_ohms(r)} "
                        f"(force={payload['force_ch']}, common={payload['common_ch']})"
                    )
                elif kind == "rt_update":
                    self._set_connection_indicator("connected")
                    rt_operation = payload.get("operation", "R_T")
                    self._store_latest(rt_operation, payload["df"], payload["force_ch"], payload["common_ch"])
                    self.plotter.update_rt_plot(payload["df"])
                    self.status_var.set(f"R-t running — {payload['completed']}/{payload['total']} samples")
                    if not payload["df"].empty:
                        last = payload["df"].iloc[-1]
                        self.single_r_var.set(f"R = {format_ohms(last['R_ohm'])}")
                elif kind == "rt_complete":
                    rt_operation = payload.get("operation", "R_T")
                    self._store_latest(rt_operation, payload["df"], payload["force_ch"], payload["common_ch"])
                    self.plotter.update_rt_plot(payload["df"])
                    self.status_var.set("R-t complete — data are in memory")
                    if payload.get("measurement_path"):
                        self._append_log(f"WGFMU R-t saved: {payload['measurement_path']}")
                    self._append_log("R-t complete. Data are in memory. Press Save Data to write the file.")
                elif kind == "wgfmu_live":
                    self._set_connection_indicator("connected")
                    if payload.get("rt_full_update"):
                        self.plotter.update_wgfmu_full_rt_plot(payload)
                        completed = payload.get("completed", 0)
                        total = payload.get("total", 0)
                        self.status_var.set(f"Post-target R-t running — plotted {completed}/{total} samples")
                        r_values = payload.get("resistances_ohm", []) or []
                        if r_values:
                            self.single_r_var.set(f"R = {format_ohms(r_values[-1])}")
                    else:
                        self.plotter.update_wgfmu_targeting_plot(payload)
                        if self.wgfmu_stop_event.is_set():
                            self.status_var.set("WGFMU interrupt requested — waiting for safe stop")
                        else:
                            self.status_var.set("WGFMU targeting running")
                elif kind == "wgfmu_complete":
                    was_interrupted = self.wgfmu_stop_event.is_set()
                    self._reset_wgfmu_run_ui_state(normal=not was_interrupted)
                    # Keep HRSMU handle invalidated after a WGFMU DLL session.
                    # The flag set at WGFMU start forces a full *RST recovery
                    # on the next HRSMU action before opening a fresh PyVISA session.
                    self.b1500 = None
                    self.connected_address = None
                    self.connected_force_ch = None
                    self.connected_common_ch = None
                    self.status_var.set("WGFMU targeting complete — files saved")
                    self._append_log(f"WGFMU combined data saved: {payload['measurement_path']}")
                    self._append_log(f"WGFMU error data saved: {payload['error_path']}")
                    df = pd.DataFrame({
                        "time_s": payload["resistance_times_s"],
                        "R_ohm": payload["resistance_values_ohm"],
                    })
                    self.latest_df = df
                    self.latest_operation = "WGFMU_TARGETS"
                    self.plotter.update_wgfmu_targeting_plot(payload)
                    if was_interrupted:
                        self.status_var.set("WGFMU targeting interrupted — partial files saved")
                        self._append_log("WGFMU targeting interrupted safely; partial files saved.")
                    else:
                        self._play_success_sound()
                elif kind == "wgfmu_endurance_live":
                    self._set_connection_indicator("connected")
                    if not bool(payload.get("skip_plot", False)):
                        self.plotter.update_wgfmu_endurance_plot(payload)
                    if self.wgfmu_stop_event.is_set():
                        self.status_var.set("WGFMU endurance interrupt requested — waiting for safe stop")
                    else:
                        n = len(payload.get("resistance_values_ohm", []) or [])
                        loop_idx = payload.get("loop_index", 1)
                        loop_total = payload.get("loop_total", 1)
                        self.status_var.set(f"WGFMU endurance running — loop {loop_idx}/{loop_total}, {n // 2} complete cycles")
                    r_values = payload.get("resistance_values_ohm", []) or []
                    if r_values:
                        self.single_r_var.set(f"R = {format_ohms(r_values[-1])}")
                elif kind == "wgfmu_endurance_complete":
                    was_interrupted = bool(payload.get("interrupted", False)) or self.wgfmu_stop_event.is_set()
                    self._reset_wgfmu_run_ui_state(normal=not was_interrupted)
                    self.b1500 = None
                    self.connected_address = None
                    self.connected_force_ch = None
                    self.connected_common_ch = None
                    if not bool(payload.get("skip_plot", False)):
                        self.plotter.update_wgfmu_endurance_plot(payload)
                    self.latest_endurance_records = list(payload.get("records", []) or [])
                    df = pd.DataFrame(self.latest_endurance_records) if self.latest_endurance_records else pd.DataFrame({
                        "cycle": payload.get("resistance_cycles", []),
                        "R_ohm": payload.get("resistance_values_ohm", []),
                        "operation": payload.get("resistance_ops", []),
                    })
                    self.latest_df = df
                    self.latest_params = self.latest_endurance_params
                    self.latest_operation = "WGFMU_ENDURANCE"
                    summary = endurance_backend.endurance_summary(self.latest_endurance_records)
                    onoff_ratio = summary.get("on_off_ratio", math.nan)
                    try:
                        onoff_ratio = float(onoff_ratio)
                    except Exception:
                        onoff_ratio = math.nan
                    if math.isfinite(onoff_ratio):
                        self._append_log(f"WGFMU endurance ON/OFF = {onoff_ratio:.6g} (R_RESET/R_SET).")
                    autosave_paths = payload.get("autosave_paths", []) or []
                    if autosave_paths:
                        self.status_var.set("WGFMU endurance complete — data auto-saved" if not was_interrupted else "WGFMU endurance interrupted — completed loops auto-saved")
                        for path in autosave_paths:
                            self._append_log(f"WGFMU endurance auto-saved: {path}")
                        self.save_check_var.set("✓")
                    else:
                        self.status_var.set("WGFMU endurance interrupted — partial data are in memory" if was_interrupted else "WGFMU endurance complete — data are in memory")
                        self._append_log("WGFMU endurance data are in memory. Press Save Data to write the CSV.")
                    if was_interrupted:
                        self._append_log("WGFMU endurance interrupted safely; partial data remain in memory.")
                    else:
                        self._play_success_sound()
                elif kind == "hrsmu_tab_session_ready":
                    self._set_connection_indicator("connected")
                    force_ch = payload.get("force_ch")
                    common_ch = payload.get("common_ch")
                    common_txt = "blank" if common_ch is None else str(common_ch)
                    self.status_var.set("Fresh HRSMU session ready")
                    self._append_log(
                        f"Fresh HRSMU session ready at {payload.get('address')}; "
                        f"force={force_ch}, common={common_txt}. ADC/AIT were applied by HRSMU setup."
                    )
                elif kind == "hrsmu_tab_session_error":
                    self._set_connection_indicator("unknown")
                    self.status_var.set("Fresh HRSMU session failed")
                    msg = payload.get("message", "Unknown HRSMU tab setup error")
                    tb = payload.get("traceback", "")
                    self._append_log(f"WARNING: fresh HRSMU session setup failed: {msg}")
                    if tb:
                        self._append_log(tb)
                elif kind == "worker_error":
                    self._reset_wgfmu_run_ui_state(normal=False)
                    self.status_var.set("Worker error — see log")
                    msg = payload.get("message", "Unknown worker error")
                    tb = payload.get("traceback", "")
                    self._append_log(f"ERROR: worker failed: {msg}")
                    if tb:
                        self._append_log(tb)
                    try:
                        messagebox.showerror("Worker error", msg)
                    except Exception:
                        pass
                elif kind == "tia_p0_square_done":
                    self.tia_p0_square_running = False
                    self.tia_p0_active_voltage = 0.0
                    self.tia_p0_applied_var.set("0 V")
                    self.tia_p0_square_status_var.set("Square: stopped")
                    self._tia_set_p0_square_buttons(False)
                    self._update_tia_active_indicator()
                    self.status_var.set("Other P1 square stopped")
                elif kind == "tia_p0_square_error":
                    self.tia_p0_square_running = False
                    self.tia_p0_square_status_var.set("Square: error")
                    self._tia_set_p0_square_buttons(False)
                    self._update_tia_active_indicator()
                    self.status_var.set("Other P1 square error")
                    self._append_log("Other P1 square ERROR: " + payload.get("message", ""))
                    self._append_log(payload.get("traceback", ""))
                    try:
                        messagebox.showerror("Other P1 square error", payload.get("message", ""))
                    except Exception:
                        pass
                elif kind == "tia_out_update":
                    new_t = payload.get("times_s", []) or []
                    new_v = payload.get("voltages_v", []) or []
                    self.tia_out_times_s.extend(new_t)
                    self.tia_out_voltages_v.extend(new_v)
                    self._plot_tia_out_voltage()
                    self.tia_out_running = True
                    self._update_tia_active_indicator()
                    self.status_var.set(f"Other OUT1 HRSMU V-t running — {len(self.tia_out_times_s)} samples")
                elif kind == "tia_out_done":
                    self.tia_out_running = False
                    self._update_tia_active_indicator()
                    self.status_var.set("Other OUT1 HRSMU V-t stopped — data are in memory")
                    self._append_log("Other OUT1 HRSMU V-t stopped. Press Save to write the CSV.")
                elif kind == "tia_out_error":
                    self.tia_out_running = False
                    self._update_tia_active_indicator()
                    self.status_var.set("Other OUT1 HRSMU V-t error")
                    self._append_log("Other OUT1 HRSMU ERROR: " + payload.get("message", ""))
                    self._append_log(payload.get("traceback", ""))
                    messagebox.showerror("Other OUT1 HRSMU error", payload.get("message", ""))
                elif kind == "done":
                    mode = payload.get("mode", "")
                    interrupted = bool(payload.get("interrupted", False))
                    try:
                        self.cycle_start_button.configure(state="normal")
                        self.cycle_interrupt_button.configure(state="disabled")
                    except Exception:
                        pass
                    try:
                        self.form_reset_start_button.configure(state="normal")
                        self.form_reset_interrupt_button.configure(state="disabled")
                    except Exception:
                        pass
                    self.progress_var.set(100)
                    if interrupted:
                        if mode == "form_reset_cycles":
                            self.status_var.set("FORM-RESET cycling interrupted safely")
                            self._append_log("FORM-RESET cycling interrupted safely after the current cycle.")
                        else:
                            self.status_var.set("SET-RESET cycling interrupted safely")
                            self._append_log("SET-RESET cycling interrupted safely after the current cycle.")
                    else:
                        self.status_var.set("Idle")
                        self._append_log("Done.")
                        if mode in {"set", "reset", "cycles", "form_reset_cycles"}:
                            self._play_success_sound()
                    self.hrsmu_cycle_stop_event.clear()
                elif kind == "error":
                    self._reset_wgfmu_run_ui_state(normal=False)
                    try:
                        self.cycle_start_button.configure(state="normal")
                        self.cycle_interrupt_button.configure(state="disabled")
                    except Exception:
                        pass
                    try:
                        self.form_reset_start_button.configure(state="normal")
                        self.form_reset_interrupt_button.configure(state="disabled")
                    except Exception:
                        pass
                    self.hrsmu_cycle_stop_event.clear()
                    self.b1500 = None
                    self.connected_address = None
                    self.connected_force_ch = None
                    self.connected_common_ch = None
                    self.status_var.set("Error")
                    self._append_log("ERROR: " + payload["message"])
                    self._append_log(payload["traceback"])
                    messagebox.showerror("Measurement error", payload["message"])
        except queue.Empty:
            pass
        except tk.TclError:
            return
        if not getattr(self, "_closing", False):
            self._schedule_poll_queue()

    def _expand_log(self) -> None:
        """Open a resizable, live view of the complete current-session log."""
        existing = self._expanded_log_window
        if existing is not None and existing.winfo_exists():
            existing.deiconify()
            existing.lift()
            return
        window = tk.Toplevel(self)
        window.title("B1500 — Full log")
        self._expanded_log_window = window
        window.geometry(f"{min(1200, max(400, self.winfo_screenwidth() - 80))}x{min(850, max(300, self.winfo_screenheight() - 100))}")
        window.minsize(360, 240)
        toolbar = ttk.Frame(window, padding=(8, 5))
        toolbar.pack(side="top", fill="x")
        ttk.Label(toolbar, text="Current-session log · live updates").pack(side="left")
        ttk.Button(toolbar, text="Close", command=self._close_expanded_log).pack(side="right")
        ttk.Button(toolbar, text="Save log", command=self._save_session_log).pack(side="right", padx=(0, 6))
        body = ttk.Frame(window, padding=(8, 0, 8, 8))
        body.pack(fill="both", expand=True)
        text = tk.Text(body, wrap="word", undo=False)
        scroll = ttk.Scrollbar(body, orient="vertical", command=text.yview)
        text.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        text.pack(side="left", fill="both", expand=True)
        text.insert("1.0", self.log_text.get("1.0", "end-1c"))
        text.configure(state="disabled")
        text.see("end")
        self._expanded_log_text = text
        window.protocol("WM_DELETE_WINDOW", self._close_expanded_log)
        window.bind("<Escape>", lambda event: self._close_expanded_log())
        # Maximise on Windows; leave a large resizable window on other platforms.
        try:
            window.state("zoomed")
        except tk.TclError:
            pass

    def _save_session_log(self) -> None:
        """Export the complete current-session log as UTF-8 plain text."""
        parent = self._expanded_log_window or self
        path = filedialog.asksaveasfilename(
            parent=parent, title="Save log", defaultextension=".txt",
            initialfile=time.strftime("B1500_log_%Y%m%d_%H%M%S.txt"),
            filetypes=[("Text files", "*.txt"), ("All files", "*.*")])
        if not path:
            return
        try:
            Path(path).write_text(self.log_text.get("1.0", "end-1c"), encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            messagebox.showerror("Save log failed", str(exc), parent=parent)
            return
        self._append_log(f"Session log saved: {path}")

    def _close_expanded_log(self) -> None:
        window = self._expanded_log_window
        self._expanded_log_text = None
        self._expanded_log_window = None
        if window is not None and window.winfo_exists():
            window.destroy()

    def _append_log(self, msg: str) -> None:
        timestamp = time.strftime("%H:%M:%S")
        line = f"[{timestamp}] {msg}\n"
        self.log_text.insert("end", line)
        self.log_text.see("end")
        expanded = getattr(self, "_expanded_log_text", None)
        if expanded is not None and expanded.winfo_exists():
            # Follow new entries only if already at the bottom, so reading older
            # messages is not interrupted by ongoing measurements.
            follow = expanded.yview()[1] >= 0.999
            expanded.configure(state="normal")
            expanded.insert("end", line)
            expanded.configure(state="disabled")
            if follow:
                expanded.see("end")


    def _on_close(self) -> None:
        if getattr(self, "_closing", False):
            return
        self._closing = True
        try:
            self.hrsmu_cycle_stop_event.set()
            self.wgfmu_stop_event.set()
            self.tia_out_stop_event.set()
            self.tia_p0_square_stop_event.set()
        except Exception:
            pass

        # Stop our queue poller and any already-scheduled Tk/Matplotlib callbacks
        # before the root window is destroyed. This prevents Tcl errors like
        # invalid command name "...delayed_destroy" during shutdown.
        try:
            if getattr(self, "_poll_after_id", None) is not None:
                self.after_cancel(self._poll_after_id)
                self._poll_after_id = None
        except Exception:
            pass
        self._cancel_all_tk_after_callbacks()

        try:
            self._safe_disconnect_b1500(show_message=False)
        except Exception:
            try:
                self._close_b1500_on_error()
            except Exception:
                pass

        # Close Matplotlib figures while Tk still exists, then cancel any callbacks
        # the backend scheduled while closing those figures.
        try:
            plt.close("all")
        except Exception:
            pass
        self._cancel_all_tk_after_callbacks()

        try:
            self.destroy()
        except tk.TclError:
            pass


if __name__ == "__main__":
    app = SetResetApp()
    app.mainloop()
