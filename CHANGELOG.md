# Changelog

## Standalone edition

- Preserved the legacy two-column naming and default interpolation policy (nearest unless requested).
- Use exact integer-microsecond grids, locale-aware CSV, controlled JSON, explicit time-zone policy and a bounded linear resampling scan.
- Added optional gap exclusion, duplicate policy and rounded serialization. Historical reproduction leaves those optional transforms off.
- Reject nonfinite values and even windows; the old even-window behavior silently included an extra point.
- Keep the historical implementation separate from the current CLI; include synthetic examples and regression tests.
