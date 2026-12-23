# Example data

The cycling and resistance-time CSVs are real measurement exports supplied by Roman Koval. This package preserves the latest supplied CSV contents and filenames. The ISPP example is independently generated synthetic data, not experimental data. Copy the desired example directory to a writable working location before running the scripts, to keep the repository clean. The source archive was `10u10r7c - Copy.zip`; the experiments are dated 23 June 2026 where timestamps are present.

## Cycle-to-cycle (`Plot_C2C.m`)

Select `cycling/SET_RESET_60_cycles.csv` in the first picker and `cycling/FORM_merged.csv` in the optional forming picker. The first is a SET–RESET cycling export (8,701 numerical rows); the second is a merged forming export (230 numerical rows). The two files are from the same supplied device folder. The plots include I–V overlays, switching statistics, resistance distributions and a representative cycle. The forming file was saved after the cycling file according to archive timestamps; it is an accompanying forming measurement, not necessarily the initial forming of those exact cycles.

## Resistance-time (`Plot_R_t.m`)

Select all nine CSVs in `resistance_time/` together to demonstrate resistance-time traces, distributions and standard-deviation scaling. Each trace contains 40,000 samples. Use `inputFormat = "new"`. Filenames retain nominal resistance labels or programmed targets, not measured means. All nine filenames use nominal resistance in ohms; the script extracts this value first, with target metadata as a fallback. HRSMU and WGFMU traces are intentionally combined for this software demonstration; for quantitative noise comparisons verify equivalent acquisition conditions. These traces can drift and need not remain within the plotted tolerance band.

## ISPP targeting (`Plot_ISPP.m`)

Select `ispp/ISPP_multiple_targets.csv` alone. This fully synthetic example demonstrates three resistance targets (10, 30 and 80 kΩ), with a fixed 20 mV amplitude increment within each target sequence and a separately generated resistance trajectory. It is not a physical device simulation, measured data or a performance claim. The target metadata supplies reference lines. The original experimental programming history is not included.

## Provenance

| Included file | Original CSV |
| --- | --- |
| `cycling/SET_RESET_60_cycles.csv` | `60C2C.csv` |
| `cycling/FORM_merged.csv` | `MF.csv` |
| `resistance_time/600ohm.csv` | `600ohm.csv` |
| `resistance_time/1390ohm.csv` | `1390ohm.csv` |
| `resistance_time/3300ohm.csv` | `3300ohm.csv` |
| `resistance_time/7190ohm.csv` | `7190ohm.csv` |
| `resistance_time/17700ohm.csv` | `1770ohm.csv` |
| `resistance_time/30000ohm.csv` | `30000ohm.csv` |
| `resistance_time/13900ohm.csv` | `10u10r7c_13900ohm.csv` |
| `resistance_time/72000ohm.csv` | `10u10r7c_72000ohm.csv` |
| `resistance_time/100000ohm.csv` | `10u10r7c_100000ohm.csv` |
| `ispp/ISPP_multiple_targets.csv` | Independently generated synthetic example |

The supplied figure snapshots are stored in [exported_example_figures/](exported_example_figures/) and displayed in the [main README](../README.md). They are separate from the input data. No generated statistics, historical scripts or unrelated measurements are included. The raw files are intended for demonstration; public redistribution requires confirmation of the applicable research-data rights. The MIT software licence does not cover these experimental CSVs; see [the package README](../README.md).
