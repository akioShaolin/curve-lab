# curve-lab

A small Python CLI for making dense, irregularly timed series easier to read.
It grew out of plotting electrical meter logs: first the CLI learned dates and
time suffixes, then it had to export decimals that Brazilian Excel would not
mistake for thousands separators.

[Project story and interactive demo — Galeria -2048](https://www.galeria-2048.com.br/projetos/curve-lab/) ·
[Grid Export Lab](https://www.galeria-2048.com.br/projetos/grid-export-lab/)

## Run

Python 3.11+ and its standard library are sufficient. Clone the repository or
download these files, then run from the root. Examples are synthetic.

```powershell
py -3.13 suavizar_curva.py examples/synthetic.csv output.csv --y-column power_W --interval 5min --interp --window 3 --excel
```

```sh
python3 suavizar_curva.py examples/synthetic.json output.json --collection samples --x-column timestamp --y-column power_W --interval 300 --window 3
```

| Option | Behavior |
| --- | --- |
| `input output` | Paths with the same extension: CSV to CSV or JSON to JSON. Use a different output path. |
| `--x-column`, `--y-column` | Time and value columns. X defaults to the first input column; Y is required. |
| `--interval` | Positive interval, such as `60.0s`, `5min`, `1h`, or seconds without a suffix. Resolution is 1 µs. |
| `--interp` | Linear interpolation; otherwise use the closest sample, choosing the earlier one in exact ties. |
| `--window` | Positive odd centered-window size; default 5. |
| `--date-format` | `auto`, `iso`, `br`, `excel` (1900 calendar, serial ≥ 61), or an explicit Python strptime format. Auto handles ISO and Brazilian strings, including fractional seconds. |
| `--timezone` | Supply `Z` or a fixed offset such as `--timezone=-03:00` for naive input dates. Aware dates become UTC; all-naive input stays without a zone. Mixed input without this option is rejected. |
| `--max-gap` | Do not fill a span between two observations when its duration exceeds this threshold, and do not average across that span. Off by default to reproduce the historical calculation. |
| `--duplicate-policy` | Last valid value wins by default; `first` and `error` are alternatives. |
| `--collection` | Name of the record-list key in a JSON object. Required when multiple list keys are present. |
| `--input-delimiter`, `--input-decimal` | Explicit CSV delimiter (comma or semicolon), and input decimal separator (dot by default; also applies to numeric text/Excel serials). Grouping separators are not accepted. |
| `--delimiter`, `--decimal`, `--excel` | Output CSV separator and decimal sign. Defaults: input delimiter and decimal dot. `--excel` sets semicolon, decimal comma and UTF-8 BOM unless separators are explicitly overridden. |
| `--precision` | Round only at export, to 0–15 decimal places; default writes the computed values without extra rounding. |

## Input and output

CSV needs a header with unique columns; quoted fields, multiline cells and
UTF-8 BOM are supported. For JSON, provide a list of row objects or an object
with such a list under a key. On object output, other keys are kept as supplied.
The records themselves are replaced by the time column and the two output
columns. X is written in ISO notation, including its fractional seconds when
present and a `Z` suffix for UTC-aware values.

The legacy suffix `_original` means **re-sampled before smoothing**. It can be a
measured point, a copy from another instant, or an interpolation. It does not
mean raw data. `_suavizado` is the moving average. CSV represents missing
values as empty fields; JSON uses numbers and nulls, not localized numeric
strings, NaN or infinity. Missing Y observations are counted and skipped.
Malformed dates/numbers, missing selected fields and fewer than two distinct valid
instants are errors. CSV rows may omit unselected trailing fields; this is
reported rather than silently filling selected input fields. The command reports missing and duplicate counts on
stderr, plus the resampling policy and the output count.

## Method and boundaries

Sort and deduplicate, then construct a grid at `t0 + k × interval`, stopping
at the last valid observation. Evaluate it using either linear interpolation
or the nearest measurement. A monotonic scan keeps this step linear in input
plus output length after sorting. Apply the equal-weight centered moving average
to the resampled series, dividing by the valid observation count at its edges.
With `--max-gap`, points inside an excluded span are null and windows do not
borrow observations across the gap. The CLI limits grid size and window work.

The average uses future samples, so this is offline post-processing, not a
causal controller. Long gaps, decimation before filtering (aliasing), samples
with uneven original spacing, and hidden extrema limit interpretation. Neither
peak values nor the integral (energy, for a power trace) are guaranteed to be
preserved. Keep the original data for protection, compliance and energy checks.

The later Grid Export Lab logger retained a mean, minimum and maximum per
period. That is a different operation from this tool: it groups observations
into intervals rather than evaluating a regular grid and smoothing it. It can
be drawn as a range band or min–max whisker with a mean marker, not as an OHLC
candlestick without first and last values.

## Tests and historical compatibility

```sh
python3 -m unittest discover -s tests -v
```

The `history/` copy preserves the original time-based CLI. It is not the
recommended executable. The historical three-series comparison used linear
interpolation every five minutes followed by a centered three-point mean.
To repeat it with an authorized private source on your machine, select the
appropriate Y column and use those parameters without rounding or a gap limit.
For the historical semicolon CSV with comma decimals, pass
`--input-delimiter ";" --input-decimal ","`.
Operational logs and spreadsheets are not part of this repository. The
historical timestamps may be formatted differently from the current ISO output.

## License

The code is MIT-licensed. The license does not grant rights to operational
logs, images or datasets outside this repository.
