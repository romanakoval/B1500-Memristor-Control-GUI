# B1500 Memristor Control GUI

![Version 6.15 REDUCED](https://img.shields.io/badge/version-6.15__REDUCED-red) ![Platform Windows](https://img.shields.io/badge/platform-Windows%2010%2F11-blue) ![Licence GPL v3](https://img.shields.io/badge/licence-GPL--3.0-blue)

Python-based instrument control for automated characterisation and open- and closed-loop programming of resistive random-access memory (ReRAM) devices using the **Keysight B1500A Semiconductor Device Analyzer**.

Developed by **Roman Koval** during MSc research in the Quantum Integration Technology (QIT) group (Ishihara Lab), Department of Quantum and Computer Engineering (QCE), Delft University of Technology (TU Delft) and QuTech, the Netherlands.

**[Full illustrated user manual (PDF, V8 Redacted)](docs/User_Manual.pdf)** · **[Installation](#installation)** · **[Measurement modes](#measurement-modes)** · **[How to cite](#citation)**

> **Academic use:** Please cite [Koval's MSc thesis (2026)](https://resolver.tudelft.nl/uuid:84fefa8f-f239-4450-9e0b-2b1721b5753e) whenever this software or results obtained using it are used in academic publications. See [Citation](#citation) for the full reference.

![ISPP interface](docs/images/ispp_panel.png)

*V6.15_REDUCED. Screenshot values are illustrative, not recommended starting settings.*

## Contents

- [Features](#features)
- [Hardware and software requirements](#hardware-and-software-requirements)
- [Installation](#installation)
- [Instrument connection and first measurement](#instrument-connection-and-first-measurement)
- [Measurement modes](#measurement-modes)
- [Data export and analysis](#data-export-and-analysis)
- [Repository structure](#repository-structure)
- [Troubleshooting](#troubleshooting)
- [Citation](#citation)
- [Licence and contributions](#licence-and-contributions)

## Features

| Main page | Capabilities |
| --- | --- |
| **HRSMU Ramps** | Individual FORM, SET and RESET voltage sweeps; SET–RESET and FORM–RESET cycling; single resistance reads; resistance versus time (R–t); live I–V and resistance plots. |
| **WGFMU Pulsed** | Two-stage fixed-increment ISPP; single or sequential resistance targets; optional post-target R–t; fixed-pulse endurance; standalone R–t; DC and pulse diagnostics. |
| **Other** | Independent HRSMU DC bias and square-wave generation (P1), two-level control (P2), voltage monitoring (OUT1) using TTV or MM10. |

Common features include configurable instrument channels, live plots, measurement logs, CSV export, figure saving and persistent user settings. The GUI is intended as an alternative to manual EasyEXPERT workflows for the supported measurements; it is not a general replacement for all B1500A functionality.

## Hardware and software requirements

| Component | Requirement |
| --- | --- |
| Computer | Windows 10/11, 64-bit CPython 3.11–3.13 recommended; Tkinter/Tcl-Tk included. |
| Instrument | Keysight B1500A mainframe with the modules required for the selected operation. |
| Communication | Supported USB-to-GPIB interface (e.g. Keysight 82357B); compatible cable and drivers. |
| HRSMU ramps and R–t | B1517A high-resolution source/monitor unit(s); a second HRSMU for driven common in the illustrated topology, or a separately verified reference. |
| WGFMU pulsed modes | B1530A waveform generator/fast measurement unit with B1531A remote-sense and switch units (RSUs) and approved interconnects. |
| Other tools | Three HRSMUs for all three independent functions; external circuitry as required. |
| Device fixture | Compatible triaxial cabling, probes or sample holder, verified return/reference and appropriate external protection. |

![Two-terminal device, switched force/common connections and laboratory probe setup](docs/images/measurement_setup.png)

*Example laboratory arrangement from the manual. Channel numbering depends on installed modules and actual cabling; verify it rather than copying the illustration.*

Install these vendor components separately from Keysight:

- [Keysight IO Libraries Suite](https://www.keysight.com/find/iosuite) — provides the VISA runtime and Connection Expert.
- [Keysight B1530A WGFMU product and support](https://www.keysight.com/find/B1530A) — obtain the WGFMU Instrument Library and Sample Programs for the installed hardware. The application requires `wgfmu.dll` to be loadable by name for calls using default DLL lookup. Match DLL and Python architecture.

The repository does not distribute proprietary vendor drivers or DLLs. Install both libraries for the supported complete application. Python dependencies are listed in [`requirements.txt`](B1500_GUI_deployment/requirements.txt): NumPy, pandas, SciPy, Matplotlib, Pillow and PyVISA. PyVISA is an interface to VISA, not a substitute for the vendor runtime.

## Installation

Download the repository using **Code → Download ZIP** on GitHub (or clone it using Git), extract to a writable local folder, then open `B1500_GUI_deployment`. Keep all Python modules and the four diagram PNG assets together. Install the vendor components before running the checks.

### Option A — Windows batch files

1. Run `setup_windows.bat`. It finds a suitable 64-bit Python interpreter, creates `.venv`, installs the requirements and runs the environment checker.
2. Run `check_setup.bat` if diagnostics are needed. Resolve any `[FAIL]` messages before operating the instrument.
3. Run `run_ui.bat` to launch the GUI using the local environment.

These scripts do not install Keysight software. The setup script accepts Python 3.9 or later, but dependency compatibility may limit older versions; use the recommended versions above.

### Option B — Manual installation (without batch files)

Open Windows Command Prompt in `B1500_GUI_deployment` and execute:

```bat
python -m venv .venv
.venv\Scripts\activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python check_setup.py
python "UI_v6.15_REDUCED.py"
```

Alternatively, invoke `.venv\Scripts\python.exe` directly instead of activating the environment. The application version is **V6.15_REDUCED**. Run it as a file, not as a dotted Python module.

The setup checker verifies Python imports, Tkinter, VISA availability, DLL loading and application import. It does not validate safe electrical operation. A missing connected resource requires separate troubleshooting even if software checks pass.

## Instrument connection and first measurement

> [!WARNING]
> This application controls real electrical outputs. Establish safe voltage, current, energy and temperature limits for the DUT independently. WGFMU **has no programmable HRSMU-style current compliance**. Use appropriate external protection. Tab switching and cooperative interruption are not guaranteed hardware safety mechanisms. The application can initiate instrument connection/setup on startup or page entry; verify cabling and channel assignments first.

1. Connect the B1500A to the PC, power it on and open Keysight Connection Expert. Find the full VISA resource string (for example `GPIB0::17::INSTR`), and verify instrument identity with no active measurement.
2. Close competing instrument sessions. In the original laboratory setup, EasyEXPERT had to remain at its launch pop-up rather than be fully launched for VISA access.
3. Launch the GUI. Review the VISA address, force/common channels and read bias on the relevant page. Verify the channel assignments against the physical instrument, not just the defaults. The original setup used HRSMU channels 2/3 and WGFMU channels 101/102 as example assignments.
4. Establish appropriate current compliance for HRSMU, and confirm the DUT polarity, contact and reference with a protected fixture or known load. Connect and use **Single** for a validated low-disturbance resistance read on HRSMU or WGFMU.
5. Set the intended measurement parameters and a dedicated output directory. Start with a short validated run; inspect the log and plots before increasing the acquisition size.
6. Save the result. Stop active operations before changing pages; request zero/disconnect and independently verify the instrument state before rewiring.

### Common controls and parameter profiles

| Control | Purpose |
| --- | --- |
| VISA address | Full VISA resource string. |
| Force ch / Common ch | Force drives and measures the DUT; specified common is driven to 0 V, not protective earth. Leave common blank only with a verified external return and a supported operation. |
| Read voltage / Icomp read | Non-disturbing read bias; HRSMU read current compliance only. |
| GND / GND float | Request zero output, or zero and disconnect force channel; verify actual hardware state. |
| Connect / Disconnect | Establish or close instrument session; dots are last-known software state. |
| Single | One resistance estimate from read voltage/current; on Other it uses HRSMU settings. |
| Device ID / File name / Directory | Sample identity, output basename and location. |
| Save parameters | Save named JSON anywhere or save startup defaults (`b1500_gui_user_defaults.json`). |
| Load parameters | Load a named JSON without replacing startup defaults. Missing fields retain current values. |
| Reset to default | Confirm restoration of previously saved startup defaults. |
| Hide diagram / Unhide diagram | Independent visibility; saved with parameter profiles. |
| Expand / Save log | Open live expanded log; export current-session text to a selected `.txt` path. |
| Plotting | Points, line or both; does not change acquisition. |

Hover over the small question marks for contextual help. In annotated screenshots, dark dashed outlines identify selected tabs or points of attention; green outlines identify start controls and red outlines identify stop controls. Review all settings before energising the DUT.

## Measurement modes

### HRSMU Ramps — quasi-static characterisation

FORM establishes an initial conductive switching path where necessary; SET lowers the resistance and RESET increases it. Each operation has independent signed stop voltage, voltage increment and current compliance. Current is measured at discrete voltage steps and resistance checks are taken around the operation. For the original bipolar devices, SET was positive and RESET negative; verify the convention for your own DUT.

<p align="center">
  <img src="docs/images/ramp_principle.png" width="80%" alt="Stepped ramps and corresponding I–V characteristic">
</p>

<p align="center">
  <img src="docs/images/hrsmu_overview.png" width="100%" alt="HRSMU ramps">
</p>

| Parameter | Meaning |
| --- | --- |
| FORM/SET/RESET stop voltage | Signed sweep endpoint, V. |
| Current compliance | Independent ramp current limit, A. |
| Voltage step | Discrete positive voltage increment, V. |
| +1 V / +2 V | Increase FORM stop entry without executing a sweep. |
| Number of cycles | Requested count of complete SET–RESET or FORM–RESET cycles. |

The switching-voltage markers are indicative estimates, not calibrated switching measurements. The ramp backend may fill remaining planned points after compliance with synthetic current plateaux; those points are not independent measurements. This matters when analysing the exported I–V curves.

#### Cycle-to-cycle characterisation

Configure SET and RESET (or FORM and RESET), enter the number of cycles and start cycling. Live plots show overlaid I–V curves and resistance states; the displayed ON/OFF ratio is mean HRS divided by mean LRS. Safe interruption is cooperative at cycle boundaries. Save the retained result after completion or interruption.

<p align="center"><img src="docs/images/hrsmu_cycling.png" alt="Cycling controls, overlapping SET–RESET sweeps and resistance statistics" width="700"></p>

### WGFMU Pulsed — ISPP

Incremental step pulse programming uses resistance readback after programming pulses to approach selected resistance targets. The available implementation uses two fixed voltage increments, coarse and fine. Select a single target, comma-separated list or linear/logarithmic range in ohms (including endpoints; check preview). Positive SET decreases resistance and negative RESET increases resistance for the original device polarity.

<p align="center">
    <img src="docs/images/ispp_flowchart.png" alt="Coarse/fine ISPP decision flow" width="50%">
</p>

The absolute fractional error is `abs(R - Rtarget) / Rtarget`. Outside the coarse tolerance band use the coarse increment; inside it use the fine increment. Within the fine tolerance the target is accepted. If the measured resistance leaves the coarse band, coarse programming resumes. The amplitude limit and maximum attempts bound the search, not electrical current.

<p align="center">
    <img src="docs/images/pulse_sequence.png" alt="Write-read pulse sequence and timing" width="60%">
</p>

| Setting | Function |
| --- | --- |
| Targets / Min. / Max. / points | Single, manual or generated resistance sequence in Ω. |
| Log spacing / Linear spacing | Distribution of generated levels. |
| Max. cycles | Maximum programming attempts per target. |
| Read settle (`t_settle`) | Delay at read bias before acquisition, s. |
| Edge time (`t_edge`) | Rise/fall duration, s. |
| Averaging time (`t_avg`) | Integration duration per current read, s. |
| Sample period (`t_sample`) | Separation between read events, s. |
| Read samples (`N_read`) | Number of current readings averaged for resistance estimation. |
| Pulse mag. initial / limit | Initial and maximum absolute write amplitude, V. |
| Pulse width (`t_pulse`) | Write plateau duration, s, excluding edges. |
| Coarse tolerance / step | Fractional error boundary and fixed coarse voltage increment. |
| Fine tolerance / step | Final acceptance threshold and fixed fine increment; 0.01 = 1%. |
| Run R-t after each reached R target | Optional post-target acquisition using R-t settings. |

Read plateau duration is `t_settle + (N_read − 1) × t_sample + t_avg`; edges and overhead add time. Resistance is estimated using mean current. Start with validated device-safe settings, inspect the target preview, press **Start ISPP**, monitor error and resistance, and use **Interrupt safely** if necessary. A target may fail to converge. No programmable WGFMU current compliance is available; use independent protection.

![Synthetic three-panel ISPP output](Post-measurement%20Analysis/examples/exported_example_figures/ispp/ispp_multiple_targets.png)

*Synthetic multi-target ISPP example plotted using `Plot_ISPP.m` from the Post-measurement Analysis package: error, programming voltage and resistance progression. Not experimental data or a guaranteed convergence result.*

Background reading: [Alibart et al., Nanotechnology 23, 075201 (2012)](https://doi.org/10.1088/0957-4484/23/7/075201) and [Pérez et al., Electronics 10, 1084 (2021)](https://doi.org/10.3390/electronics10091084).

### PG-ISPP — coming soon

![Publication status](https://img.shields.io/badge/EDTM%202027-Coming%20soon-b42332)

> [!IMPORTANT]
> **Accepted at EDTM 2027 — publication expected March 2027.** The completed, peer-reviewed research demonstrates faster convergence and reduced sensitivity to switching variability, while retaining or improving programming accuracy. The technical formulation, implementation and associated programming results are withheld until publication. The repository and full manual will be updated following publication. The red tab is a publication notice only; no unpublished control backend is provided here.

### WGFMU Pulsed — endurance

Endurance applies fixed SET and RESET pulses instead of adaptive targeting. A cycle consists of SET, resistance read, RESET and resistance read. Configure the pulse amplitudes, widths and read timing, validate a small run, then choose the number of cycles and update block size.

| Setting | Purpose |
| --- | --- |
| N cycles / M loops | Cycles per run and maximum repetitions. |
| Time between pulses | Configured delay between write pulses. |
| SET/RESET width and magnitude | Plateau duration (s), signed voltage (V). |
| Read settle, edge, averaging, sample period, read samples | Same read timing concepts as ISPP. |
| Update every N cycles | Execution block size; larger blocks delay updates and interruption. |
| Auto save / Skip Plot | Save completed loops; suppress live plots. |
| Loop stop condition / min. ON/OFF | Stop before next loop if mean HRS/LRS is below threshold or invalid. |

Looping, auto-save, plot suppression and an optional minimum ON/OFF stop condition support longer experiments. Interruption occurs between execution blocks; the loop stop condition is not an emergency protection limit.



### Resistance versus time (R–t)

Both HRSMU and WGFMU modes support resistance-time acquisition at a selected read bias. Set the number of samples, nominal interval and plot refresh cadence. WGFMU can additionally acquire R–t after reached ISPP targets. Samples is the requested number of readings, Interval (s) is their nominal separation and Refresh plot points controls display cadence only. These measurements support stability, relaxation and noise analysis. Inspect actual timestamps and gaps before spectral analysis; the requested interval is not a bandwidth specification.


### WGFMU Debug

DC and pulse diagnostics allow a selected WGFMU channel to be checked using a protected test load and oscilloscope. Enter the amplitude, duration or pulse count/period/width/edge settings and verify the resulting waveform externally. Channel selects the diagnostic output; DC V and Hold specify signed voltage and duration; N, Period, Magnitude, Width and Edge specify pulse count, start-to-start interval, signed amplitude, plateau duration and each transition duration. Diagnostic operations are one-shot and return to zero/cleanup; do not assume persistent DC output after session closure.


### Other — general-purpose HRSMU tools

Originally developed for a memristor-based transimpedance-amplifier voltage-source experiment, these functions can be used independently of that circuit:

- **P1:** configurable DC voltage and software-driven square-wave bias.
- **P2:** configurable HI/LO voltage levels for two-state control.
- **OUT1:** voltage monitoring using repeated host-controlled TTV spot readings or finite instrument-timed MM10 acquisition, with selectable voltage range and ADC type.


| Control | Purpose |
| --- | --- |
| P1 / OUT1 / P2 HRSMU channel | Physical channel assignments for each independent function. |
| Icomp HRSMU / Settle HRSMU | Current compliance (A) and settling delay (s). |
| P1 voltage / Refresh / GND | Apply the specified DC voltage or request zero. |
| Square high / low / Width (half-period) | Two voltage levels and nominal dwell time at each level. |
| Start square / Stop square | Start or request termination of host-driven alternating bias. |
| HI / LO voltage and buttons | Configure and apply the two P2 levels. |
| Sampling (TTV) | Host-controlled spot reads; sample interval and plot cadence. |
| Continuous (MM10) | Finite instrument-timed acquisition; duration, sample interval and calculated point count. |
| V compliance / voltage range / ADC type | OUT1 measurement limits, range and acquisition mode. |
| Stop / Save / Zero / Disconnect | Terminate monitoring, export retained voltage data, or request zero and disconnection. |

Confirm distinct channel assignments, permissible circuit voltages and grounding. The global Single button is not the OUT1 read control; use the OUT1 monitoring panel instead. Host-driven square-wave timing is subject to communication overhead. Stop monitoring and bias before zero/disconnect and verify the hardware state.

Historical screenshots retain institutional branding; the distributed application has no standalone logo assets.

## Data export and analysis

Use **Save Data** for the latest retained measurement, **Save Figures** for active Matplotlib plots and **Merge Forms** to concatenate saved forming sweeps containing `form` (case-insensitive) in their filename. Back up files before merging; deletion of originals is optional and irreversible. ISPP also generates data automatically; consult the log for actual file paths. Use unique filenames: standalone WGFMU R–t can overwrite existing files.

| Measurement | Main CSV fields |
| --- | --- |
| HRSMU ramp/cycling | `V,I` after comment metadata; no cycle identifiers in the two-column export. |
| HRSMU and WGFMU R–t | `time_s,I_A,R_ohm,Vread` |
| ISPP combined programming/read | `t,pulse_magnitude,pulse_type,R,err_frac` plus associated settings and optional post-target data. |
| WGFMU endurance | `loop,cycle,operation,pulse_magnitude_V,R_ohm,I_mean_A` |
| Other OUT1 | `time_s,V_out_V` |

For reproducible research, record the actual hardware/channel configuration, device identity, temperature, read bias, programming parameters, acquisition timing, software version and run outcome. Preserve the original exports.

The separate [Post-measurement Analysis](Post-measurement%20Analysis/README.md) directory in the main repository provides MATLAB scripts with experimental cycling and R–t examples, and a synthetic ISPP targeting example. It has its own instructions and MIT licence and is not required for GUI operation.

## Repository structure

```text
B1500-Memristor-Control-GUI/
├── README.md, LICENSE, CITATION.cff, NOTICE.md
├── CONTRIBUTING.md, KEYSIGHT-LINKING-EXCEPTION.md
├── B1500_GUI_deployment/
│   ├── UI_v6.15_REDUCED.py
│   ├── HRSMU_backend_v4_3.py
│   ├── WGFMU_backend_v4_2.py
│   ├── WGFMU_debug_backend_v1_5.py
│   ├── WGFMU_endurance_backend_v1_5.py
│   ├── TIA_backend_v2_6.py
│   ├── check_setup.py, requirements.txt
│   ├── setup_windows.bat, check_setup.bat, run_ui.bat
│   └── four PNG diagram assets
├── docs/
│   ├── User_Manual.pdf
│   └── images/
└── Post-measurement Analysis/
    ├── Plot_C2C.m, Plot_R_t.m, Plot_ISPP.m
    ├── README.md, USAGE.md, LICENSE, CITATION.cff
    ├── helpers/
    └── examples/
```

The MATLAB package contains real cycling and R-t examples and an independently generated synthetic ISPP CSV. No original experimental targeting history is distributed.

## Troubleshooting

| Symptom | Action |
| --- | --- |
| Python not detected | Check `py --list`, `where python` and `python --version`; use a supported 64-bit interpreter. |
| Missing local imports | Restore all five backend modules alongside the UI, with original filenames. |
| VISA runtime unavailable | Install or repair Keysight IO Libraries Suite, then rerun the checker. |
| Resource not found / timeout | Verify instrument power, GPIB interface, Connection Expert, VISA address and competing sessions. |
| DLL error 126 / 193 | Check vendor DLL installation, dependencies, search path and architecture compatibility. |
| Unexpected resistance or failed convergence | Check contacts, reference, read bias, polarity, timing, resistance window, noise and coarse/fine step settings. Do not blindly increase voltage or compliance. |
| Slow interruption | Allow active calls or execution blocks to finish; use the laboratory emergency procedure for unsafe conditions. |
| Missing or overwritten output | Verify directory, filename and log; save retained data before starting another run. |

Report reproducible issues through GitHub Issues with the software version, OS/Python version, installed modules and relevant logs (remove private data and local identifiers). Hardware operation of the release has not been independently revalidated; see the manual for known operational limitations.

## Citation

**Please cite the following work in academic articles, theses and conference publications whenever you use this software, its algorithms or results obtained using it:**

> Koval, R. (2026). *Memristor-based Precision Voltage Generation for Spin-qubit Biasing at 4 K*. Master's thesis, Delft University of Technology. [TU Delft Repository](https://resolver.tudelft.nl/uuid:84fefa8f-f239-4450-9e0b-2b1721b5753e).

```bibtex
@mastersthesis{koval2026memristor,
  author = {Koval, Roman},
  title  = {Memristor-based Precision Voltage Generation for Spin-qubit Biasing at 4 K},
  school = {Delft University of Technology},
  year   = {2026},
  url    = {https://resolver.tudelft.nl/uuid:84fefa8f-f239-4450-9e0b-2b1721b5753e}
}
```

The repository record is available even while thesis full-text access is restricted. Please also identify the GUI version or Git commit used for reproducibility. GitHub's **Cite this repository** feature reads [`CITATION.cff`](CITATION.cff). The academic citation request is not an additional restriction on the GPL permissions.

## Licence and contributions

Copyright © 2026 Roman Koval. The Python application is licensed under [GNU GPL version 3](LICENSE), with the [Keysight linking permission](KEYSIGHT-LINKING-EXCEPTION.md) under GPL section 7. Distributed modified versions must comply with the applicable GPL source-distribution obligations; private modifications need not be published. Proprietary vendor libraries are obtained separately and remain subject to their own terms. The independently usable MATLAB analysis package retains its MIT licence.

See [NOTICE.md](NOTICE.md) for attribution and scope and [CONTRIBUTING.md](CONTRIBUTING.md) for contribution guidelines. Historical screenshots and the manual show the original research affiliation and branding; institutional names and third-party marks do not imply endorsement. Standalone institutional logo assets are not distributed. The software is provided without warranty; users are responsible for validating operation and protecting their instruments and devices.
