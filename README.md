# Open25 Calibrate

**Check your radio’s transmit frequency with an SDR and a Windows PC.**

[![Donate via GitHub Sponsors](https://img.shields.io/badge/Donate-GitHub%20Sponsors-EA4AAA?style=for-the-badge&logo=githubsponsors&logoColor=white)](https://github.com/sponsors/tylerwatt12?metadata_project=open25-calibrate)
[![Donate via Ko-fi](https://img.shields.io/badge/Donate-Ko--fi-FF6433?style=for-the-badge&logo=kofi&logoColor=white)](https://ko-fi.com/kd8zmm)

Open25 Calibrate helps with frequency alignment for P25-capable radios and
transmitters. It shows how far your signal is above
or below the intended frequency. You make the adjustment using your radio’s
own calibration controls or tuning software.

![Open25 Calibrate with reference and transmitter tables and a shared frequency-error chart showing the green ±100 Hz target](docs/images/open25-calibrate.png)

*Application screenshot with example frequencies and simulated readings.*

## What you need

- A 64-bit Windows PC. Tested on Windows 11.
- An **Airspy One, R2 or Mini**, a **generic RTL-SDR**, or an **RTL-SDR Blog V3/V4**,
  with its Windows driver installed. Airspy HF+ is not supported.
- At least **two active P25 control channels** with known, reliable frequencies
  that you can receive clearly. Three or more are helpful.
- Your radio’s programmed transmit frequency.

Use an over-the-air pickup or a properly attenuated test connection.
**Do not connect a transmitter directly to the SDR input.**

## Download and open

1. Open [Releases](https://github.com/tylerwatt12/open25-calibrate/releases/latest).
2. Under **Assets**, download **Open25SDRCalibrate-windows-x64.zip**.
3. Right-click the ZIP and choose **Extract All**.
4. Open the extracted folder and double-click **Open25SDRCalibrate.exe**.

Keep the extracted folder together, including `_internal`. No Python installation
or command prompt is needed. Close other programs using the same SDR.

## Set up your frequencies

1. Select your **Receiver**. Click **Refresh** if you just plugged it in.
2. Leave **Start PPM** at `0` for your first run.
3. Under **Reference controls**, enter each known control-channel frequency and
   click **Add MHz**.
4. Under **Transmitters**, add your radio’s transmit frequency.
5. Choose **File → Save**, then click **Start**.

Enter MHz values such as `771.83125`, without units or names. Use your own local
reference frequencies. To delete a frequency, select its row and click **Remove**.
Stop reception before editing frequencies or receiver settings.

**MSPS** chooses how wide a range the SDR receives at once. **Auto** keeps the
receiver's default rate. To receive more nearby references together, click
**Stop**, choose a higher listed rate, then **Start**. Higher rates use more USB
and computer capacity. **File → Save** keeps your choice for next time.

Both tables run together. The app keeps checking the references while measuring
your radio. Nearby frequencies are listened to together, for both references
and transmitters. The SDR retunes when frequencies are too far apart.

## Check and adjust your radio

1. Allow about a minute or two for **✓ SDR stable**. If it still says
   **SDR settling**, leave it running while it checks for steady readings.
2. Transmit in **P25 mode**, or use an unmodulated test carrier.
3. Watch **Average** in the transmitter table, with the units set to **Hz**.
4. Make a small adjustment using your radio’s alignment controls, then transmit
   again and allow the average to respond.

**Example:** `+150 Hz` means your radio is transmitting 150 Hz too high: bring
its frequency down. A negative reading means it is too low.

The arrows show which way the **transmitted frequency** needs to move. Your
radio’s tuning controls may use different units or signs; follow its alignment procedure.

A green **✓** under **Adjust** means the reading is within the app’s **±100 Hz**
target and the SDR is stable. Follow your radio’s own alignment requirements.

For a handheld, hold or repeat your transmission for several seconds. The SDR
visits frequencies in a loop and can miss a short transmission. The blue **▶**
shows where it is listening.

## Read the screen

| Item | Meaning |
| --- | --- |
| **Last** | Latest valid reading. |
| **Average** | Average of valid readings from the last 90 seconds. |
| **Sync BER** | Errors in detected P25 sync bits; a quality clue, not a full BER test. |
| **✓** under **Use** | Reference included in the SDR correction. |
| **◇** | Reference excluded because it disagrees with the others. |
| **↑ / ↓** | Raise / lower the transmitted frequency. Hover for details. |
| Gray **○** | SDR still settling; transmitter range is not confirmed. |
| **—** | No valid latest capture. Older readings are gray and may show their age. |

**PPM** means parts per million, another way to express frequency error. Leave
references in PPM and transmitters in Hz if you prefer.

**SDR stable** means recent correction readings repeat within the app’s 25 Hz
limit, expressed at the highest transmitter frequency. Accuracy still depends
on your reference signals.

## Save your setup and view drift

**File → Save** stores your frequencies, gain and starting PPM in
`calibration.conf`. The default file loads next time. Use **Save as** and **Open**
for separate setups.

The bottom chart shows frequency error in **Hz**, after correcting the SDR.
Zero means on frequency; positive means too high, negative means too low.
References use dashed lines and your transmitters use solid lines, all on the
same scale. Match each line to the color swatch beside its frequency in the
tables. The green band marks the transmitter target of **−100 to +100 Hz**.
The reference table still shows the SDR correction amount.

**Clear** clears the chart; **View → Drift history** hides or shows it. History
stays in memory and is lost when you close the app.

## Watch detailed drift with Hi-res hold

1. While running, click **Hi-res hold** above the chart to lock the band the
   tuner is receiving **at that moment**. Selecting a table row does not retune it.
2. The separate chart shows **all listed reference and transmitter frequencies
   in that window together**. Dashed references and solid transmitters use the
   same colors as their table swatches. Unavailable signals leave gaps.
3. View the last **10 seconds**, **60 seconds** or **5 minutes**. **Fine Hz scale**
   reveals small movements; **Include ±100 Hz** shows the target boundaries.
4. Use the frequency-window dropdown to move to another reference or transmitter
   band while staying in hold. Switching windows starts a fresh detailed trace.
5. Click **Resume scanning** in the main window, or close the detailed chart,
   to return to scanning all your frequencies.

To hold the transmitter band, click while the blue **▶** markers are in the
transmitter table. Only frequencies inside the current SDR window can be
measured together. Use the dropdown to move between distant bands.

The thin traces show individual readings; bold traces show a **0.5-second average**.

Hold aims for up to **10 updates per second**. Each
reading uses a **one-second measurement window**, overlapping the previous one.
Faster refresh does not mean independent measurements or greater absolute
accuracy. The rate depends on the PC, sample rate, signal count and reception.
Quiet signals are checked up to twice per second. Missing signals leave gaps.

**Live references** means at least two usable references in the held band are
updating the correction. Otherwise **Correction held** keeps the last correction;
**Uncalibrated · Start PPM** means no measured correction is available. Held
correction cannot distinguish transmitter drift from SDR-clock drift, and the
app does not show a confirmed green adjustment cue in that state. Reference
checks resume when you return to scanning.

Detailed history stays in memory, retaining up to 9,000 windows per signal.
Starting another hold or changing windows clears the detail view; the main
session chart continues.

![Hi-res hold detail window showing all in-band reference and transmitter traces on a shared fine Hz scale](docs/images/hi-res-drift.png)

*Detailed chart with example frequencies and simulated readings.*

## If something is not working

- **No SDR listed:** close other SDR programs, check its Windows driver, then click **Refresh**.
- **No transmitter reading:** check the frequency and gain, then transmit again.
- **Always settling:** check that at least two references are active P25 controls and receiving clearly.

The app automatically corrects its measurements from the reference channels.
It does not reprogram the SDR or your radio. Two transmitter traces moving
together can reflect the shared SDR or correction, rather than both radios drifting.

## More information

[Building and measurement details](docs/BUILDING.md) ·
[Third-party notices](tools/native-NOTICE.txt)
