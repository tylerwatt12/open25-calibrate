# Building and measurement details

This page is for developers and readers who want the measurement details.
For normal use, see the [README](../README.md).

## Validation

Version 0.10.0 passed 187 tests and 63 measurement subtests on Windows 11 x64.
Live reception was checked with an Airspy and P25 modem transmitters. Generic
and Blog RTL-SDR support has automated checks; physical RTL-SDR and XTS-specific
alignment have not been bench-qualified in this project.

The transmitter path accepts P25 signals and unmodulated carriers. General
analog-FM voice and other digital modes are not qualified alignment inputs.
The program does not communicate with RadioFoundry, Motorola tuning software,
FNE or the radio itself. It measures RF received by the SDR.

## Measurement details

- Reference columns show the SDR correction; positive raises the frequency axis.
- Transmitter columns show corrected error; positive means TX is high.
- **Last** is the latest valid capture; **Average** covers the last 90 seconds.
  Each table has a PPM/Hz selector. Reference units default to PPM, TX to Hz.
- Nearby references share one IQ capture, as do nearby transmitters. Both use
  the same bandwidth grouping and off-center tuning rules, recalculated with
  the current SDR correction. Each frequency is measured separately from that
  shared capture. A full reference sweep still contributes one correction and
  one stability estimate, regardless of how many groups it contains.
- The MSPS selector stores the existing integer-Hz `sample_rate` setting; Auto
  leaves it unset. Airspy choices are queried from the exact selected serial
  while stopped, without configuring or streaming the device. Auto uses the
  lowest advertised Airspy rate, or 2.4 MSPS on RTL-SDR. RTL choices stay in its
  supported rate ranges and retain valid custom rates from existing profiles.
  Rate changes are locked during reception. Unsupported saved choices remain
  visible and are rejected before Start instead of silently changing the file.
- **✓** means a used reference, or TX within **±100 Hz** with a stable SDR.
  **◇** marks an excluded reference. **↑/↓** show which way to change the
  RF frequency change to make using the radio’s alignment controls. Hover for the amount.
- Gray **○** means the SDR is still settling; TX range is not yet confirmed.
  **—** means no valid latest capture; held readings are gray with their age.
  Returning to reference checks does not erase the latest TX result.
- The blue **▶** marks frequencies being sampled. **Use/Adjust** tooltips explain
  each row; **Help → Symbols** provides a short legend. Receiver errors remain
  visible in the SDR status; hover for the error text.
- **View → Drift history** hides/shows the chart without clearing its data.
  File actions are in **File** (Ctrl+O, Ctrl+S, Ctrl+Shift+S); the title marks
  unsaved settings with `*`. Display-unit changes do not change calibration.
- The chart uses one shared Hz axis for corrected frequency error, with zero
  always visible. References are dashed, transmitters solid; colored line
  swatches beside table frequencies replace the chart legend. Reference table
  columns continue to show SDR correction, rather than corrected error.
  Both kinds of chart sample retain the correction used at capture; later
  correction updates never rewrite history. Failed captures and Stop leave gaps.
  Native GDI+ draws antialiased traces at subpixel positions; this smooths the
  rendered edges without averaging the data. The Hz axis is symmetric with
  rounded ticks and always includes the green ±100 Hz TX target band. Elapsed
  time has intermediate ticks. Table heights use native row/header metrics to
  leave more room for the chart, with Clear inside its compact header.
- SDR stability checks **25 Hz** peak-to-peak repeatability at the highest TX
  frequency, at least three sweeps spanning 45 seconds, and at least two controls.
  It is a continuing indicator, never a separate step or automatic stop.
- **Sync BER** is the bit-error percentage in detected 48-bit P25 sync words,
  weighted by the number of compared bits over 90 seconds. It excludes missed
  syncs and unknown payload bits, so it is not full-link/payload BER and can be
  optimistic on poor signals. Signals without detected P25 sync show `—`.

SDR correction is the outlier-filtered mean of the latest valid control readings,
with one vote per control. The displayed 90-second averages do not drive it.
Correction updates automatically after each reference sweep. It is applied
numerically to tuning and measurements:

`corrected_hz = raw_axis_hz * (1 + ppm / 1_000_000)`

All TX readings share this correction. Correlated TX movement can therefore come
from the SDR or reference-correction noise; it does not prove the transmitters
are drifting together.

The app does not program the SDR oscillator, EEPROM or live driver PPM. RTL-SDR
starts with driver correction zero to avoid applying correction twice. Settings
are saved only by Save; a measured PPM never silently replaces Start PPM.
Agreement between towers establishes repeatability, not independently verified
absolute accuracy. Radio adjustment steps may be coarser than the displayed
precision. Follow the radio’s own alignment procedure and retest after changes.

## Build and checks

### Continuous drift acquisition

Hi-res hold atomically latches the actual tuner center when clicked. A pending
hold prevents the next scan retune, including a request arriving between a UI
notification and the next capture. Table selection has no effect on tuning.
Entering hold keeps that exact center. The detail window's frequency dropdown
can then request another fitting reference/TX group through the same hold state.
The old stream stops before that explicit retune; stale requests cannot retune
after a newer selection or Resume scanning. Each switch resets detailed history
and readiness. Closing the detail window releases hold; no closed-chart hold
or frozen-view state remains. A separate
reader first filters/decimates the occupied band once when it fits a narrower
processing bandwidth, then mixes each in-band signal and applies stateful FIR decimation,
and retains one second of 48 kHz IQ per channel. Mixer phase, rational-resampler
phase and FIR state continue across native callback boundaries. Processing
uses the latest window instead of accumulating obsolete analysis work. A native
sample drop or queue overflow invalidates the stream and stops measurement.
Normal captures and hold share one complete-callback reader. Hold batches about
one refresh interval (about 100 ms) of IQ per filtering call. Airspy uses the same bounded native queue with
64 callback slots (about 0.42 s at 10 MSPS for the tested 65,536-sample blocks).
There are no additional acquisition queues or worker layers.

The estimator requests at most ten updates per second. P25 tracking reuses the
previous timing phase/filter branch, adjusted for the exact channel sample
position; it applies the existing sync-count, correlation, timing and error
gates to fresh IQ. CW tracking uses the existing carrier/concentration checks.
Tracking failure returns to full acquisition. Full searches repeat at least
once a second; unavailable signals are probed twice per second. These overlapping one-second windows are correlated observations.

Reference correction and the 90-second table/Sync BER aggregates use windows
at least one second apart, avoiding repeated counts of the same sync bits.
Only fresh in-band references participate, with one vote per frequency and at
least two usable references required to update correction during hold. Fewer
references freeze the correction and invalidate the confirmed TX adjustment
cue. Readiness starts a fresh 45-second assessment on entering or leaving hold.

The detailed plot snapshots every in-band reference and transmitter together,
using one shared time/Hz scale and the main tables' stable colors and dash styles.
A 0.5-second display average resets at gaps and never rewrites measured points.
The single-frequency picker, statistics and status/readout text were removed.
Chart geometry uses NumPy arrays and contiguous native float buffers instead of
Python per-point mapping/bucketing and ctypes object creation. Every bounded
history point and gap remains in the native trace. Unchanged control text and
list sizes no longer trigger redraws or layout. During hold, the session overview
refreshes at most twice/s; detailed plotting and measurement retain their fast
cadence. Native parent clipping avoids background overpainting. Both the
detail history (9,000 points/channel) and IQ buffers are bounded in RAM.

Use 64-bit Windows Python 3.13:

```powershell
python -m pip install -e . pytest pyinstaller
python -m pytest -q
.\tools\build-windows.ps1
```

The build fetches pinned official DLL archives, verifies SHA256, and creates
`dist\Open25SDRCalibrate-windows-x64.zip`. The EXE uses the Windows GUI subsystem;
no console is launched. The GUI uses User32, GDI and Comctl32 directly through
Python ctypes, retaining the existing NumPy/SciPy estimators. No Qt/Tk/Electron.
Only Windows is supported and CI builds/tests Windows only. Pure measurement
unit tests can also be exercised by developers without a Windows UI.

RTL-SDR uses the Blog driver for generic and Blog hardware, preserving its
V4 tuner support. Driver sources, versions and license notices ship under
`_internal\native\NOTICE.txt` and are pinned in `tools/fetch-native.py`.

Primary references: [Win32 ListView](https://learn.microsoft.com/en-us/windows/win32/controls/list-view-controls-overview),
[Airspy API](https://github.com/airspy/airspyone_host/blob/master/libairspy/src/airspy.h),
[RTL-SDR Blog API](https://github.com/rtlsdrblog/rtl-sdr-blog/blob/master/include/rtl-sdr.h),
and TIA-102.BAAA-B §§7.3/Table15 and8.2/Table20 for the existing P25 sync mapping.
This utility does not claim a complete transceiver conformance test.
