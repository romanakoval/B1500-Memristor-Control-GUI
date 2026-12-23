# Usage guide

All quantities are in SI units unless otherwise stated. Input files are never deliberately reordered or rewritten by these scripts. Output files can overwrite previous analysis outputs; use a separate data directory for each experiment and back up your raw data. Select only the matching measurement type, not statistics/settings files or the combined targeting CSV when analysing R-t.

## 1. Cycle-to-cycle analysis — Plot_C2C

Run the script and select one or several HRSMU SET–RESET CSV files belonging to the same device, then select an optional electroforming CSV (including a merged FORM file) or cancel the second picker to omit forming. For unattended operation set `fileList` and `forming_filename` near the top; an empty forming filename still opens the optional picker. Current GUI CSV files use `V,I` columns with optional `#` metadata; the reader also accepts two-column numerical data. Preserve acquisition order. The script assumes positive SET and negative RESET with returns to approximately zero; it is not intended for arbitrary unipolar sweeps. FORM-only data are an optional supplement, not a replacement for the cycling input.

| Setting | Meaning / default |
| --- | --- |
| `extractRepresentativeIV` | true; export representative cycle |
| `useAllCycles` | true; analyse every detected cycle; otherwise use `startIdx` and `Ncycles` |
| `Nfit` | 8 points at each end of positive branch for log-log conduction slope |
| `Vwin_form`, `Vwin`, `Vwin_reset` | search windows [0.7,12], [0.3,5], [-5,-0.3] V; adjust to the actual sweeps |
| `Nq_form`, `Nq`, `Nq_reset` | 801 interpolation points; does not increase instrument resolution |
| `useLogRInterp*` | true; interpolate log resistance |
| `useMoreSmoothing` | false; optional median/mean smoothing with `movmeadianVal`, `movmeanVal` |
| `Vlow_LH`, `Vhigh_off`, `minPtsR` | 0.06 V, 0.3 V, 5 points; HRS/LRS averaging interval from Vlow_LH to Vset−Vhigh_off |
| `V0tol`, `VposMin`, `VnegMin` | 5 mV, 0.2 V, 0.2 V; cycle recognition thresholds |
| `useTitleAsName` | false; hide plot titles |
| `exportFiguresToCSV` | false; optional long-format figure data export |

Outputs: PNG figures (300 dpi) in the first selected file's directory; `D2D/Representative_I_V.csv` and `D2D/<device-folder>.csv` statistics; optional figure-data CSVs in per-input basename folders. Existing output names may be reused across multiple inputs. Device/batch/chip labels are derived from folder names, not from metadata. The representative curve is the cycle closest to the mean in log-current space among compatible-length cycles; equal-length cycles are assumed to share the voltage grid. Switching voltages are estimated using the minimum derivative of log resistance versus signed voltage on the appropriate outbound branch. Validate against raw sweeps, especially gradual RESET or sweeps with no clear transition. HRS/LRS estimates from sweep segments need not equal GUI spot reads. Synthetic compliance plateaux in GUI exports cannot be identified by the two-column reader.

## 2. Resistance-time analysis — Plot_R_t

Select one or several R-t CSVs, irrespective of filename. Use one trace per state for comparisons. Default `inputFormat = "new"` accepts `time_s` and `R_ohm` (also supported aliases); legacy `"old"` accepts V1, Time, I1 and optional R. The reader has positional fallbacks, so do not select other CSV types. Targets are extracted from filenames with explicit resistance units (e.g. `10000ohm.csv`), with metadata such as `# Rtarget_ohm: 10000` as a fallback. Standalone traces without a valid target can still be analysed.

| Setting | Meaning / default |
| --- | --- |
| `plotInKOhm` | false; display Ω, or kΩ when true |
| `targetTolerancePercent` | 5; visual tolerance, not automatically read from acquisition settings |
| `fitModel` | `linear_offset`; alternatives `constant_CV`, `power_law` |
| `useLogXDistribution` | true; logarithmically spaced histogram bins |
| `nHistBins` | 80; adjust for sample count |
| `normalizeHistogramCounts` | true; peak-normalised counts, not probability density |
| `excludeLevelsLowToHigh` | []; optional exclusion by mean resistance rank |
| `useDistributionXLimits`, `useRtYLimits` | false; optional limits are applied in displayed units, so adjust values if enabling kΩ |
| `exportStats`, `autoSaveFigures` | true; statistics CSV and figure export |
| `saveFigurePNG`, `saveFigureFIG` | true; PNG and editable MATLAB figures |

Outputs are written beside the first selected input: `resistance_statistics.csv` and `Figures_power_law/` or `Figures_constantCV_linearOffset/`. Invalid/nonpositive resistance points are excluded. Standard deviation is the total observed variation over the trace, including drift and relaxation. Fits are descriptive and unconstrained; inspect their validity. Arithmetic mean and ±1 sample standard deviation are used for the log-log target-accuracy plot. For noise comparisons use consistent acquisition durations and bandwidths. A fit requires at least two valid levels with positive standard deviation; more levels are preferable.

## 3. ISPP targeting analysis — Plot_ISPP

Select the combined ISPP CSV (not the individual R-t or settings files). Expected header: `t,pulse_magnitude,pulse_type,R,err_frac`. Optional metadata lines `# target_1_R_ohm,1000`, etc., produce horizontal resistance reference lines.

`exclude_read = false` retains read and R-t rows; set true to show programming rows only. `V_col_width`, `figureScale`, `baseFigureSize` and colour variables control appearance. The voltage and resistance limits are automatic. The 1% and 5% reference lines remain illustrative, not the actual configured tolerance. The horizontal index counts exported rows after filtering, not necessarily every physical pulse; interleaved reads and full post-target R-t data may not all be represented in the combined file. Read-class rows include initial reads as well as post-target reads. Error is `100*abs(err_frac)` in percent; zero cannot appear on a log axis. No energy or power estimate is calculated. The resistance panel includes target lines and tolerance bounds controlled by `toleranceFraction` (default 0.01). Font sizes and original-limit behaviour can be adjusted at the top of the script. `openPNGPreview = true` exports a temporary PNG and opens it externally as a workaround for native MATLAB display problems. Figures may also be saved with MATLAB's figure controls.

## Troubleshooting

- Undefined helper: keep `helpers/` adjacent to the main scripts; do not copy the main scripts alone.
- Missing file or no valid data: check the selected measurement type and header, and confirm numerical values are in SI units.
- No cycles: confirm the sweep returns to zero and adjust cycle-detection thresholds if appropriate.
- Unexpected switching voltage: inspect raw curves, extraction windows, smoothing and compliance points.
- No target accuracy plot: check the nominal resistance in the filename or target metadata in the R-t CSV. Standalone traces may not have it.
- Output not saved: check write permission in the selected data folder and MATLAB graphics support.
