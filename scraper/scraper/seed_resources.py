from __future__ import annotations

import argparse
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from scraper.database import init_db, session_scope
from scraper.models import CareerResource


@dataclass(frozen=True)
class ResourceSeed:
    slug: str
    title: str
    summary: str
    category: str
    sort_order: int
    body: str
    published: bool = True


def estimate_read_time(body: str) -> int:
    words = len(body.split())
    return max(1, (words + 110) // 220)


RESOURCES: tuple[ResourceSeed, ...] = (
    ResourceSeed(
        slug="common-audio-engineering-interview-questions",
        title="Common Audio Engineering Interview Questions",
        summary=(
            "Signal chain basics, debugging prompts, what different audio tracks test, "
            "and useful questions to ask the team."
        ),
        category="interview-prep",
        sort_order=1,
        body="""\
## How audio interviews are structured

"Audio engineer" gets used for at least five completely different jobs. Before you start
studying, figure out which track the posting belongs to so you don't spend a week drilling room
modes for a real-time C++ role.

| Track | Typical screens | Core evaluation focus |
| --- | --- | --- |
| DSP & firmware | Math screen + C/MATLAB coding | Filters, fixed-point, latency, MIPS |
| Acoustics & transducers | Physics screen + lab review | Measurements, T/S, enclosures, rooms |
| Audio software & plugins | C++ live coding + architecture | Real-time safety, JUCE, state, UX |
| Live sound & AV | Signal-flow + bench test | Gain staging, RF, Dante, fault isolation |
| Game & studio audio | Reel review + implementation test | Wwise/FMOD, voice budgets, loudness |

Most technical loops follow the same rough shape: a 30-minute chat with the hiring manager, one
or two technical rounds (whiteboard, math, or live coding), and a walkthrough of a past project
where you explain the trade-offs you made.

## Signal chain basics every track gets asked

Even pure software teams will throw in a few analog and digital signal-chain questions to see if
you have an intuitive feel for real hardware and listeners.

### Decibel references and gain staging

Make sure you can keep absolute and relative decibel scales straight without guessing:

- **dBFS** (Full Scale): Digital level relative to the maximum unclipped sample (`0 dBFS`).
  Every valid PCM sample sits at or below `0 dBFS`.
- **dBu**: Analog voltage relative to `0.7746 Vrms` (derived from `1 mW` into `600 ohm`).
  Pro line level is `+4 dBu` (`1.228 Vrms`).
- **dBV**: Analog voltage relative to `1.0 Vrms`. Consumer line level is `-10 dBV`
  (`0.316 Vrms`), about `11.8 dB` quieter than `+4 dBu`.
- **dB SPL**: Acoustic pressure relative to `20 uPa` (roughly the threshold of human hearing
  at `1 kHz`).

A very common follow-up: *Why do you lose SNR if a mic preamp is set too low and you add `30 dB`
later in the chain?* Because every downstream stage (ADC, bus summing, line amp) adds its own
noise floor. Turning it up afterward boosts that downstream noise right along with your signal.
On the flip side, running the preamp too hot clips the converter before downstream headroom can
save you.

### Balanced lines, phantom power, and impedance

- **Balanced audio** sends signal on hot (`+`) and inverted polarity on cold (`-`) with matched
  source impedances. A differential receiver subtracts the two legs and rejects common-mode
  electromagnetic interference (measured by CMRR). The actual trick behind rejection is matched
  impedance on both legs; an active inverted signal just gives you extra headroom.
- **Phantom power (`+48 V`)** puts equal DC voltage on pins 2 and 3 relative to pin 1 (shield).
  Because it's common-mode, a properly wired dynamic mic ignores it. Hot-patching on a TT/TRS
  patchbay can still momentarily short pins together, though, which can wreck vintage ribbons
  or unprotected preamps.
- **Impedance bridging** is standard in modern audio: keep input impedance at least `10x`
  higher than output impedance (for example, a `150 ohm` mic into a `1.5-3 kohm` preamp) to
  maximize voltage transfer instead of power transfer.

### Sample rate, bit depth, and headroom

- **Bit depth** sets dynamic range (`~6.02 dB` per bit: `~96 dB` for 16-bit and `~144 dB`
  theoretical for 24-bit, though real ADCs top out around `120-128 dB` because of thermal
  noise).
- **Sample rate** sets the Nyquist limit (`fs / 2`) and gives anti-aliasing filters a wider
  transition band at `48 kHz` or `96 kHz` compared to `44.1 kHz`. Higher rates also cut buffer
  latency in milliseconds for the same sample block size.

## Debugging and trade-off prompts

Good interviewers care much more about how you debug a weird symptom than whether you memorized
textbook trivia. Practice talking through your hypothesis list out loud.

1. **"A user hears periodic clicks every few seconds in our audio app. Where do you look?"**
   Group the likely culprits cleanly: clock drift between unsynchronized devices (sample slips),
   audio thread priority inversion or lock contention (buffer underruns), unsmoothed parameter
   changes (discontinuities), or DC offset jumps on mute/bypass toggles.
2. **"Our Bluetooth speaker sounds muddy at low volume and harsh at max SPL. Why?"**
   Tie together psychoacoustics (Fletcher-Munson equal-loudness curves make us less sensitive to
   bass at quiet levels) and nonlinear transducer behavior at high excursion (`Bl(x)` motor
   asymmetry, suspension stiffness `Kms(x)`, port chuffing, and heavy limiter pumping).
3. **"Walk me through an audio bug or measurement anomaly you solved."**
   Keep it to four parts: what went wrong, how you isolated it (A/B capture, loopback, scope,
   or profiler), the root cause, and whatever test or check you added so it wouldn't come back.

> If you blank on an exact constant or derivation, start with the physical relationship and the
> units. Most interviewers won't ding you for a rough number, but guessing units or mixing up
> power (`10 log10`) and amplitude (`20 log10`) is hard to recover from.

## Good questions to ask the team

Save five minutes at the end to see how the engineering team works day to day:

- *How do you validate audio quality before a release: automated metrics, blind listening
  panels, or both?*
- *What measurement gear or simulation tools does the team use regularly (APx, Klippel,
  anechoic chamber, COMSOL, profiling harness)?*
- *How are real-time CPU, memory, and latency budgets tracked across firmware or plugin
  builds?*
- *Who handles taking an algorithm or transducer prototype from the lab bench to mass
  production?*

## Pre-interview checklist

- Re-read every project on your resume and make sure you can sketch the block diagram from
  memory.
- Brush up on quick unit math: `dB` power vs voltage, `lambda = c / f`,
  `buffer_ms = N / fs * 1000`, and filter slopes (`6 dB/oct = 20 dB/dec` per pole).
- Check your mic, headphones, and screen sharing beforehand. Clipping your Zoom mic during an
  audio engineering interview is an easy own-goal to avoid.
- Browse current listings on [ASoundJob](/jobs) to see which tools and standards employers are
  asking for right now.
""",
    ),
    ResourceSeed(
        slug="dsp-concepts-you-should-know",
        title="DSP Concepts You Should Know",
        summary=(
            "FIR vs IIR trade-offs, phase and group delay, FFT windowing, fixed-point "
            "math, sample-rate conversion, and real-time latency budgets."
        ),
        category="interview-prep",
        sort_order=2,
        body="""\
## Sampling, aliasing, and quantization

Discrete-time audio starts with the Nyquist-Shannon theorem: a band-limited signal with a
maximum frequency `f_max` can be reconstructed cleanly when sampled at `fs > 2 * f_max`. Any
energy above `fs / 2` folds back into the baseband at `|f - k * fs|`.

- **Anti-aliasing filters** sit before the ADC (analog low-pass) and inside oversampled
  converters (digital decimation filters). Running converters at `64x-256x` oversampling lets
  the analog front end use a gentle, low-order filter with minimal phase distortion.
- **Quantization error** for a full-scale sine wave in an `N`-bit uniform quantizer gives
  `SQNR = 6.02 * N + 1.76 dB`. At very low signal levels, quantization error correlates with
  the input and turns into audible harmonic distortion.
- **Dither** adds a tiny amount of uncorrelated noise (usually TPDF, 2 LSB peak-to-peak) before
  quantization to decorrelate that error from the signal. You pay a small broadband noise floor
  penalty in exchange for clean low-level decay. **Noise shaping** pushes quantization noise up
  into less sensitive high frequencies (`>12 kHz`).

## FIR vs IIR filters

Be ready to compare finite impulse response (FIR) and infinite impulse response (IIR) filters
from memory and pick the right one for a given product constraint.

| Property | FIR | IIR (e.g. Biquad) |
| --- | --- | --- |
| Difference equation | Feedforward only (`x[n-k]`) | Feedforward + feedback (`y[n-k]`) |
| Stability | Always BIBO stable | Poles must stay strictly inside unit circle |
| Phase response | Exact linear phase if symmetric | Nonlinear (minimum phase for standard EQs) |
| Latency / group delay | `(M - 1) / 2` samples (linear) | Low, frequency-dependent delay |
| Sharp cutoff cost | High tap count, higher CPU/memory | Low order (2-8 poles), very low CPU |
| Fixed-point sensitivity | Low coefficient sensitivity | High sensitivity near `z = 1` (low Hz) |

### Biquad topologies worth knowing

A second-order IIR section (biquad) has the transfer function:

```text
H(z) = (b0 + b1*z^-1 + b2*z^-2) / (1 + a1*z^-1 + a2*z^-2)
```

- **Direct Form I (DF1)** keeps separate input and output delay lines. In fixed-point DSP, it
  avoids large internal node gain before feedback scaling and handles modest coefficient
  modulation well.
- **Transposed Direct Form II (TDF2)** only needs two state variables and behaves better
  numerically in floating-point than standard DF2.
- **State Variable Filter (SVF / Topology-Preserving Transform)** stays stable under fast
  audio-rate cutoff modulation where DF1 and TDF2 biquads can blow up or click.

## Phase response and group delay

Magnitude plots only show half of what a filter does. Group delay is defined as:

```text
tau_g(omega) = -d(phi(omega)) / d(omega)
```

- **Linear-phase filters** delay every frequency equally (constant group delay), which preserves
  waveform shape and avoids phase smear in crossovers. The catch is that symmetric impulse
  responses cause **pre-ringing** before sharp transients and add a lot of latency at low
  frequencies.
- **Minimum-phase filters** put energy as early as possible in the impulse response, giving you
  the lowest possible latency and no pre-ringing. That makes them the default for live sound,
  ANC feedback paths, and most musical EQs.

## FFT, STFT, and windowing

An `N`-point DFT has bin spacing `Delta_f = fs / N`. Two traps come up constantly in interviews:

1. **Zero-padding does not increase true frequency resolution.** Appending zeros before an FFT
   interpolates the spectrum onto a finer grid, so it looks smoother, but telling two close
   sinusoids apart still depends on your actual time-window length `N / fs`.
2. **Spectral leakage** happens whenever a tone doesn't complete an exact integer number of
   cycles inside the FFT frame. A taper window trades main-lobe width (frequency resolution)
   against side-lobe attenuation (leakage suppression):

| Window | Main-lobe width | Peak side lobe | Common use |
| --- | --- | --- | --- |
| Rectangular | Narrowest | `-13 dB` | Synchronous coherent tests only |
| Hann | Moderate | `-31 dB` | General audio STFT, WOLA (`50-75%` overlap) |
| Hamming | Moderate | `-43 dB` | Speech analysis, narrowband detection |
| Blackman-Harris | Wide | `-92 dB` | THD+N and high-dynamic-range measurement |

For real-time spectral processing, know **STFT overlap-add (OLA / WOLA)**: meet the Constant
Overlap-Add (COLA) condition (for example, a Hann window with `50%` or `75%` hop) so unmodified
frames reconstruct cleanly, and zero-pad linear convolution to avoid time-domain circular
wrap-around artifacts.

## Fixed-point vs floating-point arithmetic

Consumer earbuds, hearing aids, and car amplifiers still lean heavily on fixed-point DSPs (or
hybrid MCUs) to save power.

- **Q-format (`Q15`, `Q31`)**: `Q15` stores values in `[-1.0, 1 - 2^-15]` inside `int16_t`.
  Multiplying two `Q15` numbers gives a `Q30` product in a `32`-bit accumulator, which you
  shift right by `15` (with rounding) and **saturate**. Never let it wrap around, because
  wrap-around turns a mild overload into a full-scale polarity inversion blast.
- **Guard bits**: DSP MAC accumulators (`40-bit` or `56-bit`) let intermediate sums exceed
  `1.0` cleanly before final scaling.
- **Floating-point pitfalls**: IEEE-754 `float32` gives `24` bits of mantissa precision and
  huge dynamic range, but watch out for **denormal numbers** (`~1e-38`) in decaying IIR tails
  and reverb feedback paths. Denormals can spike CPU `10x` if FTZ/DAZ hardware flags aren't
  enabled.

## Sample-rate conversion (SRC)

- **Rational ratio (`L / M`)**: Conceptually you upsample by `L`, low-pass filter at
  `min(pi/L, pi/M)`, then downsample by `M`. In practice, use a **polyphase FIR** bank so you
  don't waste cycles multiplying by inserted zeros or computing discarded samples.
- **Fractional delay & asynchronous SRC (ASRC)**: When two hardware clocks drift by `50 ppm`,
  the ratio `L/M` shifts slightly over time. Systems handle this with a PLL or drift estimator
  feeding a high-oversampling polyphase table with linear/cubic interpolation (or a Farrow
  structure).

## Real-time buffer latency math

Always break end-to-end round-trip latency into its actual pieces:

```text
Total latency = ADC group delay
              + Input buffer (N / fs)
              + Algorithm lookahead / FFT frame hop
              + Output buffer (N / fs)
              + DAC group delay
```

At `48 kHz` with a `128`-sample buffer, one buffer is `2.67 ms`. Double-buffering I/O plus
converter delays (`~1-2 ms`) puts basic round-trip latency near `7-8 ms`, which is fine for
live monitoring (target `<10 ms`). By comparison, Bluetooth A2DP codecs add `40-200 ms`.
""",
    ),
    ResourceSeed(
        slug="acoustics-fundamentals-for-interviews",
        title="Acoustics Fundamentals for Interviews",
        summary=(
            "Wave propagation, decibel summing, room modes, Sabine vs Eyring RT60, "
            "isolation vs absorption (STC/NRC), and Thiele-Small parameters."
        ),
        category="interview-prep",
        sort_order=3,
        body="""\
## Wave propagation and spatial behavior

In air at `20 C` (`68 F`), sound travels at `c ~ 343 m/s` (scaling roughly with `sqrt(T)` in
Kelvin). Wavelength is `lambda = c / f`:

- At `34 Hz`, `lambda ~ 10 m` (longer than most rooms, so sound behaves more like uniform
  pressure).
- At `1 kHz`, `lambda ~ 34 cm` (close to the size of a human head or loudspeaker baffle).
- At `10 kHz`, `lambda ~ 3.4 cm` (highly directional; small objects cast acoustic shadows).

### Propagation loss and fields

- **Point source (free field)**: Spherical spreading drops level by `-6 dB` per doubling of
  distance (inverse square law).
- **Line source (near field)**: Cylindrical spreading drops `-3 dB` per doubling of distance
  until the transition distance (proportional to array height squared times frequency), where
  it falls back to `-6 dB`.
- **Critical distance (`D_c`)**: The distance from a source where direct sound SPL equals the
  diffuse reverberant field SPL. Inside `D_c`, direct sound dominates. Past `D_c`, moving
  farther away barely drops overall level, which hurts speech intelligibility.

## Decibels, SPL, SWL, and summing

| Quantity | Reference | Formula | Notes |
| --- | --- | --- | --- |
| Sound Pressure (SPL) | `20 uPa` | `20 * log10(p / p0)` | Depends on room & distance |
| Sound Power (SWL / Lw) | `1 pW` | `10 * log10(W / W0)` | Intrinsic, room-independent |
| Sound Intensity Level (SIL) | `1 pW/m^2` | `10 * log10(I / I0)` | Power per unit area |

Have the summing rules down cold:

- **Two identical incoherent sources** (for example, two uncorrelated noise generators or
  musicians): `+3 dB` (`10 * log10(2)`).
- **Two identical coherent, in-phase sources** (for example, tightly coupled subwoofers playing
  the same mono signal where spacing `<< lambda`): `+6 dB` (`20 * log10(2)`).
- **Perceptual loudness**: `+10 dB` is roughly perceived as twice as loud (`10x` acoustic
  power, `3.16x` pressure amplitude).

## Room modes and the Schroeder frequency

A rectangular room of dimensions `L x W x H` supports standing waves at:

```text
f(nx, ny, nz) = (c / 2) * sqrt((nx / L)^2 + (ny / W)^2 + (nz / H)^2)
```

- **Axial modes** (one non-zero index) bounce between two parallel walls and carry the most
  energy.
- **Tangential modes** (two non-zero indices) involve four surfaces (`-3 dB` relative).
- **Oblique modes** (three non-zero indices) involve all six surfaces (`-6 dB` relative).

The **Schroeder frequency** marks the crossover between isolated room resonances and a dense,
statistically diffuse sound field:

```text
f_s ~ 2000 * sqrt(RT60 / V)   (V in m^3, RT60 in seconds)
```

In a typical `60 m^3` studio with `RT60 = 0.3 s`, `f_s ~ 140 Hz`. Below `f_s`, thin foam does
almost nothing because acoustic particle velocity is near zero right at rigid walls. You need
quarter-wavelength depth, resonant membrane/Helmholtz traps, or multi-subwoofer placement.

## Reverberation time and room metrics

`RT60` is the time it takes sound energy to decay by `60 dB` after a source stops.

- **Sabine equation**: `RT60 = 0.161 * V / A`, where `V` is room volume (`m^3`) and
  `A = sum(S_i * alpha_i)` is total absorption in metric sabins. Works well for live rooms with
  evenly distributed absorption where average absorption `alpha_bar < 0.2`.
- **Eyring equation**: `RT60 = 0.161 * V / (-S * ln(1 - alpha_bar))`. Use this for dead or
  heavily treated rooms (`alpha_bar >= 0.2`), because Sabine wrongly predicts non-zero `RT60`
  even when `alpha_bar = 1.0` (an anechoic chamber).
- **Early Decay Time (EDT)** measures the first `10 dB` of decay extrapolated to `60 dB` and
  matches perceived reverberance better than `T30`.
- **Clarity (`C50` for speech, `C80` for music)** compares early energy (`0-50 ms` or
  `0-80 ms`) to late energy in dB. **STI** (Speech Transmission Index, `0.0-1.0`) predicts
  speech intelligibility accounting for both reverberation and background noise.

## Isolation vs absorption: STC and NRC

People mix up sound absorption and sound isolation all the time, and acoustics interviewers
catch it immediately.

- **Absorption (`alpha`, `NRC`)** controls reflections *inside* a room. **NRC** (Noise
  Reduction Coefficient) averages absorption at `250, 500, 1000, 2000 Hz` rounded to the nearest
  `0.05`. Porous fiberglass has high NRC (`0.8-1.0`) and terrible isolation on its own.
- **Isolation (`TL`, `STC`, `Rw`)** stops sound from traveling *between* spaces. **STC** (Sound
  Transmission Class) fits transmission loss across `125 Hz - 4 kHz`.
- **Mass law**: Doubling partition surface mass or doubling frequency adds roughly `+6 dB` of
  transmission loss in the mass-controlled region.
- **Coincidence dip**: Happens when the bending wave speed in a panel matches the trace speed
  of incident air waves, causing a sharp drop in isolation around `1-4 kHz` for drywall or
  glass.
- **Decoupled double walls** beat mass law above the **mass-air-mass resonance** (`f_mam`),
  as long as you put absorption in the cavity and keep **flanking paths** (ducts, outlets,
  rigid studs, unsealed door perimeters) from short-circuiting the wall.

## Transducer and Thiele-Small basics

For loudspeaker, headphone, or MEMS hardware roles, know the standard lumped-element
Thiele-Small (T/S) parameters:

- **`Fs`**: Free-air resonant frequency (`1 / (2*pi*sqrt(Mms * Cms))`).
- **`Re` & `Le`**: Voice-coil DC resistance and inductance.
- **`Bl`**: Force factor (magnetic flux density times wire length in the gap). Higher `Bl`
  tightens electromagnetic damping.
- **`Qes`, `Qms`, `Qts`**: Electrical, mechanical, and total quality factor at resonance
  (`1/Qts = 1/Qes + 1/Qms`). Low `Qts` (`~0.3-0.4`) fits vented/bass-reflex enclosures; higher
  `Qts` (`~0.5-0.7`) fits sealed boxes.
- **`Vas`**: Equivalent compliance volume of air matching the driver's suspension compliance.
- **`Xmax`**: Linear excursion limit. Low-frequency acoustic output scales with displaced air
  volume (`Sd * Xmax`), which is why halving frequency takes `4x` the excursion for the same
  SPL.

Also expect questions on **baffle step** (`+6 dB` half-space reinforcement above the frequency
where wavelength shrinks below baffle width), **THD vs Rub & Buzz** (high-order harmonic
impulse distortion from mechanical defects caught on production lines), and how near-field
measurements splice to gated far-field measurements when you don't have an anechoic chamber.
""",
    ),
    ResourceSeed(
        slug="live-sound-practical-assessments",
        title="Live Sound Practical Assessments",
        summary=(
            "Gain staging, ringing out monitors, RF intermod coordination, Dante "
            "networking checks, and methodical fault-finding on the clock."
        ),
        category="interview-prep",
        sort_order=4,
        body="""\
## What to expect in a bench test

Production companies, venues, houses of worship, and touring shops rarely hire off a resume
alone. A practical test usually runs 20 to 45 minutes and takes one of three forms:

1. **Console build from scratch**: Patch a small band or corporate panel on an unfamiliar
   digital desk (DiGiCo, Yamaha CL/QL/Rivage, Allen & Heath dLive, Avid S6L, Midas/Behringer),
   route monitors, build DCAs and matrices, and pass clean audio.
2. **Fault-finding a sabotaged rig**: The assessor plants 3 to 5 realistic faults (muted DCA,
   flipped polarity, wrong Dante sample rate, unrouted matrix, pad engaged, missing `+48 V`,
   swapped XLR pin, or locked-out RF squelch) and watches how you track them down.
3. **System alignment or RF walkthrough**: Talk through how you time-align subs to mains, set
   delay fills, or coordinate 16 channels of wireless in a crowded urban UHF band.

> Assessors care way more about calm, methodical habits and safe speaker handling than whether
> you know every shortcut on their console. Never hot-plug phantom power into a live PA or
> unmute an unknown channel at `0 dB` with wedges wide open.

## Gain staging and signal flow

Keep a clear mental map of every gain block from capsule to amplifier:

```text
Mic/DI -> Preamp/Pad -> HPF -> Gate/Comp -> EQ -> Channel Fader -> Bus/DCA -> Matrix -> PA/Amp
```

- **Preamp trim first**: Use PFL metering to park nominal vocal and instrument peaks around
  `-18` to `-12 dBFS`. That leaves plenty of headroom for live dynamics without riding the
  noise floor. Don't make up for a starved preamp by slamming channel faders to `+10 dB`.
- **Fader resolution**: Keep working channels near `0 dB` (unity), where physical fader throw
  gives you the finest dB-per-millimeter control.
- **High-pass filters (HPF)**: Turn on HPFs early on vocals (`80-120 Hz`), guitars, overheads,
  and lectern mics to clear low-end rumble and stage bleed before it eats PA headroom or trips
  bus compressors.
- **Subgroups vs DCAs vs Matrices**:
  - **Subgroups** sum audio. Use them when you want shared processing (drum bus compression,
    vocal group EQ).
  - **DCAs (VCAs)** are remote level controls only. No audio passes through them, and pulling a
    DCA down also pulls post-fader FX sends proportionally.
  - **Matrices** mix outputs (L/R, mono sub, center fill) to feed physical zones (mains, front
    fills, delays, lobby, broadcast record) with independent delay and EQ.

## Monitor ringing and feedback control

Feedback happens when loop gain hits `>= 1` (`0 dB`) at a frequency whose round-trip phase is
`0` (or `360 * n`) degrees. Fix acoustics and placement before carving up EQ:

1. **Match mic polar pattern to wedge geometry**:
   - **Cardioid**: Maximum rejection at `180 deg` (put a single wedge directly behind the mic).
   - **Supercardioid / Hypercardioid**: Maximum rejection around `125-135 deg` (place paired
     wedges off-axis at `~125 deg` instead of dead center behind the rear lobe).
2. **Check polarity and comb filtering**: Make sure wedges in a pair are in polarity and spaced
   cleanly so vocal mics aren't sitting inside a harsh cancellation notch.
3. **Ring out with narrow notches**: Bring the wedge up gently to the edge of feedback, spot
   the ringing pitch (RTA or ear), and cut `3-6 dB` with a narrow parametric Q (`8-15`) instead
   of flattening an entire octave on a 31-band GEQ. Stop after 3 to 5 tight cuts. If you need
   12 cuts, move the mic, lower stage volume, or check PA bleed.

## RF frequency coordination

A wireless dropout mid-show is impossible to hide, so solid RF habits go a long way in live
audio interviews.

- **Know the spectrum**: Most pro wireless runs in UHF (`470-608 MHz` in the US, avoiding
  channel 37 radio astronomy at `608-614 MHz` and sold-off `600 MHz` blocks). Check local DTV
  channels first, then run a fresh on-site RF scan with all LED walls and dimmer racks powered
  on.
- **Intermodulation distortion (IMD)**: When multiple transmitters sit close together, receiver
  front ends mix them nonlinearly. The worst offenders are **third-order products**:
  - Two-transmitter: `2*f1 - f2` and `2*f2 - f1`
  - Three-transmitter: `f1 + f2 - f3` (and permutations)
  Use Shure Wireless Workbench or Sennheiser WSM to build intermod-free frequency sets with
  backup spares.
- **Antennas and cabling**: Keep clear line of sight between talent and directional LPDA
  ("paddle") antennas. Place receive antennas at least `1.5-2 m` away from IEM transmit
  antennas to avoid front-end desense. Know cable loss at `500 MHz`: long runs of thin RG-58
  lose a ton of signal, so use low-loss RG-8X or LMR-400 (`50 ohm` impedance, never `75 ohm`
  video coax for transmitters).

## Digital audio networking (Dante and MADI)

### Dante troubleshooting checklist

When Dante audio won't pass, run through these six checks in order:

1. **Link & redundancy mode**: Is Primary plugged into Primary (and Secondary isolated on its
   own VLAN/switch)? Never bridge Primary and Secondary into the same switch.
2. **Clock leader (PTPv1/v2)**: Confirm there is exactly one preferred leader and zero clock
   slip errors in Dante Controller.
3. **Sample rate & encoding**: All subscribed devices must match (`48 kHz` vs `96 kHz`).
4. **IP subnet alignment**: Devices on static IPs in different subnets show up in red and fail
   subscriptions.
5. **Switch settings**: Disable **EEE (Energy Efficient Ethernet / Green Ethernet)** because it
   causes intermittent dropouts. Enable IGMP snooping with a single querier for multicast
   flows, and set DSCP QoS (PTP clock highest priority, audio second).
6. **Subscriptions & transmit flows**: Check whether a device hit its unicast flow limit and
   needs a multicast flow for shared stagebox outputs.

### MADI and point-to-point links

MADI (AES10) carries `64` channels at `48 kHz` (`32` at `96 kHz` SMUX) over `75 ohm` BNC coax
or optical fiber. Because each MADI line is one-way, you need a dedicated word clock or return
fiber to lock both ends, and you should verify `56`-channel vs `64`-channel frame mode when
hooking up older consoles.

## Systematic fault-finding under pressure

When a bench test goes silent, use the **half-split method** instead of randomly poking menus:

1. Check the **midpoint** (channel meter or bus meter on the console).
2. If signal is there at the channel meter, the fault is **downstream** (mute group, DCA, bus
   assignment, matrix patch, amp standby, speaker cable).
3. If signal is missing at the channel meter, the fault is **upstream** (mic switch, cable,
   stagebox patch, phantom power, preamp gain, Dante subscription).
4. Talk through each check out loud. Saying *"I see meter at the preamp but nothing on the LR
   bus, so I'm checking bus assignment and mute groups next"* shows the assessor you have a
   real method even before you fix the fault.
""",
    ),
    ResourceSeed(
        slug="coding-for-audio-software-roles",
        title="Coding for Audio Software Roles",
        summary=(
            "Real-time audio thread rules, lock-free SPSC queues, parameter smoothing, "
            "SIMD and cache layout, JUCE plugin lifecycles, and live-coding drills."
        ),
        category="interview-prep",
        sort_order=5,
        body="""\
## The hard rules of the real-time audio thread

Desktop and embedded audio callbacks run on a high-priority thread with a hard deadline (for
example, `128` samples at `48 kHz` gives you `2.67 ms` to run the entire DAW graph). Miss a
single deadline and the user hears a glitch.

Inside `processBlock()` (or any audio render callback), **never do anything with unbounded
execution time**:

- **No heap allocations or deallocations**: No `new`, `delete`, `malloc`, `std::vector` growth,
  `std::string` construction, or capturing large lambdas inside `std::function`. Allocators take
  global locks and can trigger OS page faults.
- **No blocking locks**: No `std::mutex`, `std::condition_variable`, or spinlocks waiting on a
  lower-priority UI thread (priority inversion stalls the audio callback).
- **No I/O or syscalls**: No disk reads, logging (`printf`, `std::cout`), sockets, or UI
  repaints.
- **No Objective-C / Swift runtime messaging** on macOS/iOS audio callbacks (message dispatch
  and ARC retain/release can lock or allocate).
- **Pre-allocate everything in `prepareToPlay()`** (delay lines, FFT plans, scratch buffers,
  voice pools) using the host's `maximumBlockSize`.

## Lock-free communication between UI and audio threads

Three patterns cover almost all real-world audio plugin and engine synchronization:

1. **Single scalar values** (gain, cutoff, meter peak): `std::atomic<float>` with
   `std::memory_order_relaxed` when no dependent data travels with the value.
2. **Event/audio streaming** (MIDI, waveform scopes, preset commands): a **wait-free SPSC
   (Single-Producer, Single-Consumer) ring buffer** with power-of-two capacity and
   `acquire`/`release` semantics.
3. **Complex immutable structures** (impulse responses, wavetables, filter banks): build the
   new object on a background thread, publish a raw pointer atomically, and defer freeing the
   old object on a non-audio timer thread once the audio thread has moved on.

### Minimal real-time safe SPSC ring buffer (C++)

```cpp
template <typename T, size_t Capacity>
class SpscRingBuffer {
    static_assert((Capacity & (Capacity - 1)) == 0, "Capacity must be power of two");
    static constexpr size_t kMask = Capacity - 1;

public:
    bool push(const T& item) noexcept {
        const size_t w = writeIndex_.load(std::memory_order_relaxed);
        const size_t next = (w + 1) & kMask;
        if (next == readIndex_.load(std::memory_order_acquire)) {
            return false;
        }
        buffer_[w] = item;
        writeIndex_.store(next, std::memory_order_release);
        return true;
    }

    bool pop(T& out) noexcept {
        const size_t r = readIndex_.load(std::memory_order_relaxed);
        if (r == writeIndex_.load(std::memory_order_acquire)) {
            return false;
        }
        out = buffer_[r];
        readIndex_.store((r + 1) & kMask, std::memory_order_release);
        return true;
    }

private:
    alignas(64) std::atomic<size_t> writeIndex_{0};
    alignas(64) std::atomic<size_t> readIndex_{0};
    T buffer_[Capacity]{};
};
```

`alignas(64)` puts `writeIndex_` and `readIndex_` on separate CPU cache lines so cores don't
fight over the same cache line (**false sharing**).

## Parameter smoothing and zipper noise

Applying a step change in gain or filter cutoff right at block boundaries causes audible clicks
("zipper noise"). Smooth targets per sample with a linear ramp or a one-pole exponential
smoother:

```cpp
class OnePoleSmoother {
public:
    void prepare(double sampleRate, double timeConstantSeconds) noexcept {
        coeff_ = static_cast<float>(
            1.0 - std::exp(-1.0 / (sampleRate * timeConstantSeconds)));
    }

    void reset(float value) noexcept {
        current_ = value;
        target_ = value;
    }

    void setTarget(float target) noexcept { target_ = target; }

    float next() noexcept {
        current_ += coeff_ * (target_ - current_);
        return current_;
    }

private:
    float coeff_ = 1.0f;
    float current_ = 0.0f;
    float target_ = 0.0f;
};
```

For fast-changing EQ cutoffs, smooth in **log-frequency** (or recalculate filter coefficients
every 8-32 samples in a sub-block loop) so CPU cost stays flat while sweeps still sound clean.

## SIMD, cache locality, and denormals

- **Structure of Arrays (SoA) over Array of Structures (AoS)**: Store each audio channel in a
  contiguous `float*` array (non-interleaved) so compilers and SIMD intrinsics (NEON/AVX) can
  load 4 to 8 samples per register without shuffling.
- **Hoist branches out of inner loops**: Check bypass, mono/stereo mode, or smoothing-active
  flags once per block (or sub-block), not per sample.
- **Flush denormals to zero**: Put `juce::ScopedNoDenormals` (or set MXCSR `FTZ`/`DAZ` on x86
  and FPCR `FZ` on ARM64) at the top of `processBlock()`.

## JUCE and plugin architecture fundamentals

Even at companies with proprietary engines, JUCE concepts are the shared shorthand:

- **`prepareToPlay(sampleRate, maxBlockSize)`**: Allocate memory, reset filter state, compute
  sample-rate-dependent constants, and call `setLatencySamples()` if you use lookahead or FFTs.
- **`processBlock(buffer, midiMessages)`**: Process only `buffer.getNumSamples()` (hosts can
  pass smaller or odd block sizes than `maxBlockSize`, down to 1 sample during automation
  splits), and clear any extra output channels beyond input channels so you don't leak garbage
  noise.
- **`AudioProcessorValueTreeState` (APVTS)**: Cache raw `std::atomic<float>*` parameter
  pointers once in the constructor. Never look up parameters by string ID inside
  `processBlock`.
- **State serialization (`getStateInformation` / `setStateInformation`)**: Version your preset
  schema so older user sessions still load cleanly after you add parameters.
- **Latency & bypass**: Report accurate algorithmic latency to the host for Plugin Delay
  Compensation (PDC), and crossfade on bypass instead of hard-switching.

## Common live-coding interview exercises

Practice writing these in 30-45 minutes in C++17/20 without touching STL allocations in the hot
path:

1. **Circular delay line with fractional linear or Hermite interpolation** (handle wrap-around
   cleanly when `delaySamples` is non-integer and smoothed).
2. **Stereo peak/RMS compressor or lookahead limiter** (separate detector envelope from gain
   application; attack/release ballistics in dB or linear domain).
3. **Polyphonic MIDI voice allocator** (note-on/off, sustain pedal CC64, oldest/quietest voice
   stealing without clicks).
4. **Lock-free peak meter queue** pushing RMS/peak blocks from the audio thread to the UI at
   `30-60 Hz`.

Browse open C++ and plugin roles on [Audio Software Jobs](/jobs/audio-software-engineering).
""",
    ),
    ResourceSeed(
        slug="what-major-audio-companies-look-for",
        title="What Major Audio & Tech Companies Look For",
        summary=(
            "How hiring bars differ across Apple, Bose, Sonos, Harman, Shure, Dolby, "
            "silicon vendors, acoustic consultancies, and AI audio startups."
        ),
        category="interview-prep",
        sort_order=6,
        body="""\
## Why one resume rarely fits every audio employer

Different parts of the audio industry care about very different things. A portfolio that lands
interviews at an AI audio startup might fall flat at a transducer manufacturer, and a studio
mixing credit list won't get you past a silicon DSP screen. Aim your resume and talking points
at what the specific company builds.

| Tier | Employers | Primary bar | What gets noticed |
| --- | --- | --- | --- |
| Consumer tech | Apple, Bose, Sonos, Meta | Physics + production scale | Lab-to-factory ownership |
| Pro audio | Harman, Shure, QSC, Meyer | Reliability, standards | HW/FW rigor + live fluency |
| Silicon & IP | Dolby, Cirrus, Qualcomm, ADI | C, fixed-point, codecs | Cycle profiling, bring-up |
| Consulting | Arup, Kirkegaard, Salter | Room physics, modeling | Field data + clear writing |
| Plugins / AI | Ableton, iZotope, ElevenLabs | Real-time C++ / ML | Shipped tools, low latency |

## Consumer hardware giants (Apple, Bose, Sonos, Meta, Google)

Consumer audio teams ship millions of units. At that volume, a `0.5 dB` unit-to-unit variance,
`2 mW` of extra battery draw, or a `5 ms` ANC phase slip can turn into a recall-scale headache.

- **What they test**: Solid fundamentals (acoustics, linear systems, probability, C/C++, Python
  or MATLAB), plus cross-functional reasoning across mechanical enclosures, microphones,
  antennas, and DSP.
- **Measurement habits**: Be ready to explain how you design a repeatable test, spot
  measurement error, and tie objective plots (FR, THD, coherence, SNR) back to controlled
  listening tests (MUSHRA, ABX).
- **Production constraints**: Know that prototypes are only half the job. They like hearing you
  think about manufacturing tolerances, temperature drift, factory end-of-line calibration, and
  power/thermal limits.

## Pro audio and transducer leaders (Harman, Shure, Sennheiser, QSC)

Pro audio gear fails in front of thousands of people if a firmware bug hits during a broadcast
or arena tour.

- **What they test**: Practical analog and digital hardware fluency, RF or networking standards
  (AES67, Dante, SMPTE ST 2110), loudspeaker/microphone engineering, and defensive embedded
  code.
- **Hands-on gear experience**: Hiring managers like candidates who mix shows, measure rigs, or
  record with the gear, as long as you back that intuition with real engineering instead of
  studio folklore.

## Silicon, codec, and IP companies (Dolby, Cirrus Logic, Qualcomm, ADI)

These teams build the lower-level layers inside phones, cars, hearing aids, and cinema
decoders.

- **What they test**: Bare-metal C, fixed-point scaling, DSP architectures (Cadence HiFi,
  Qualcomm Hexagon, SHARC, ARM Cortex-M/NEON), memory/SRAM budgets, codec psychoacoustics
  (AAC, Opus, LC3, AC-4, Atmos), and bit-exact verification.
- **Good projects to show**: Profile an algorithm's cycle count and memory footprint, measure
  fixed-point SNR against a double-precision reference, or show STM32/ESP32/Teensy I2S DMA
  firmware with clean interrupt handling.

## Acoustic consultancies (Arup, Kirkegaard, Threshold, Salter)

Consultancies work on concert halls, recording studios, offices, transit hubs, and
environmental noise control.

- **What they test**: Architectural acoustics (RT60, NC/RC curves, STC/IIC, HVAC duct noise
  breakout), simulation tools (ODEON, EASE, CadnaA, Insul, COMSOL), and standards literacy
  (ISO 3382, ASTM E336, ANSI S12.60).
- **Clear writing**: Half the job is explaining acoustic trade-offs to architects and building
  owners who don't read waterfall plots. Short, clear writing samples carry a lot of weight.

## DAW/plugin makers and AI audio startups

### DAW and plugin companies (Ableton, Native Instruments, iZotope, Avid)

Expect tough C++ interviews, close attention to real-time safety, and strong opinions on musical
UX. One finished, bug-free open-source plugin with a responsive UI and CPU numbers beats five
half-baked experiments.

### AI and neural audio companies (ElevenLabs, Suno, Krisp, Descript)

These teams combine PyTorch/JAX research with real-time audio engineering:

- **What they test**: Speech and music representations (STFT, mel spectrograms, neural audio
  codecs like EnCodec/DAC), diffusion or autoregressive models, streaming chunk latency, and
  deployment optimization (ONNX Runtime, TensorRT, CoreML, quantization).
- **How they evaluate models**: Know objective metrics (PESQ, STOI, ViSQOL, SI-SDR, FAD) and
  where they break down. Good teams pair automated metrics with blind MOS or MUSHRA listening
  tests.

## How to research a team before applying

- Pull up the company in the [ASoundJob Company Directory](/companies) and read 3 to 5 of their
  open roles. The tools and standards that show up across multiple postings tell you their real
  stack.
- Skim their AES papers, IEEE ICASSP papers, patents, or engineering blog posts. Bringing up a
  specific paper or product architecture in an interview shows you actually did your homework.
""",
    ),
    ResourceSeed(
        slug="audio-engineering-portfolio-prep",
        title="Audio Engineering Portfolio & Demo Reel Preparation",
        summary=(
            "What hiring managers look for in a 2-3 minute scan: discipline-specific "
            "work samples, GitHub READMEs, measurement plots, and tight demo reels."
        ),
        category="career-guide",
        sort_order=7,
        body="""\
## How portfolios get reviewed

Before a phone screen, a hiring manager or lead engineer usually spends **two to three
minutes** scanning your link. They want to see if you can scope a problem, build something that
works, measure it honestly, and explain the trade-offs you ran into.

Two or three focused projects with good documentation will get you way further than a page full
of fifteen class assignments.

## What to show by discipline

| Discipline | Best things to include | Skip or trim |
| --- | --- | --- |
| DSP / SW | 2-3 CMake/JUCE repos, audio clips, CPU & FR plots | Unbuilt scripts, bare notebooks |
| Hardware | Schematics, PCB, SPICE/FEM, APx/Klippel/REW plots | Breadboard photos without data |
| Acoustics | Anonymized reports, IR/RT60/STI, model vs actual | Unlabeled maps, no conclusions |
| Game audio | 60-90s reel + 2-min Wwise/FMOD walkthrough | Slow intros, unmixed footage |
| Live / Studio | Exact-role credits, stage plots, input lists | Vague "live events" bullets |

### DSP and audio software

- **Make it easy to run**: Include a clean `CMakeLists.txt` (or clear build steps), unit tests
  checking filter responses or lock-free ring buffers, and a prebuilt binary or short web/audio
  demo so a busy reviewer doesn't have to compile JUCE just to hear it.
- **Document real-time details**: Spell out your thread boundaries, buffer allocation strategy,
  parameter smoothing, and measured CPU usage (for example, `0.8%` single core at `48 kHz`,
  `64` samples).
- **Include real plots alongside screenshots**: Overlay measured frequency/phase response
  against the theoretical target, or show harmonic distortion and aliasing before and after
  oversampling.

### Hardware, electroacoustics, and embedded

- Always list **measurement conditions** on every graph: mic model, distance (`1 m` vs
  near-field), drive voltage (`2.83 Vrms`), smoothing (`1/12` octave), and time-gate window. A
  pretty curve with unlabeled axes makes reviewers suspicious right away.
- Include at least one **failure-and-fix story**: a resonant enclosure peak, PCB ground-loop
  hum, or I2S clock jitter bug you caught on a scope and fixed in rev B.

### Acoustics and consulting

- Show the full loop from **model to measurement**: predicted `RT60` or transmission loss next
  to field measurements, plus a couple sentences on why they diverged (flanking path, unmodeled
  furniture, edge diffraction).
- Redact client names and sensitive floor plans if the work came from an internship or
  consulting job.

### Game audio and sound design

- **Put your best 15 seconds first**: Skip animated logos and title cards. Open with your
  strongest clip, keep the whole reel to **60-90 seconds**, and put clear captions on screen
  saying what you did (sound design, Foley, mixing, Wwise integration).
- **Add an implementation walkthrough**: Studios want technical sound designers who know RTPCs,
  voice limits, memory banks, attenuation curves, occlusion, and mix snapshots in addition to
  sound design.

### Live sound and studio production

- Be specific about your credit: **FOH Engineer**, **Monitor Engineer**, **A2 / RF Tech**,
  **System Tech**, or **Assistant Engineer**. Audio is a small world and inflated credits get
  caught fast.
- Include clean technical paperwork: an Advance packet, patch list, RF coordination sheet, or
  stage plot made in Vectorworks or OmniGraffle.

## How to structure a project write-up

Five short sections work well for almost any project page or GitHub README:

1. **Problem & constraints**: What you built and the target latency, CPU, SPL, or cost budget.
2. **Architecture**: One clean block diagram showing signal flow and control/thread boundaries.
3. **Key engineering decisions**: Why you picked a TPT SVF over a DF1 biquad, or a vented box
   over a sealed box, and what you gave up.
4. **Verification & measurements**: Plots, test vectors, listening A/B clips, or profiling
   numbers.
5. **What you'd change in v2**: Calling out your own trade-offs shows you genuinely understand
   the system.

## Mistakes to cut right away

- **Broken links or private repos** on your resume PDF. Test every URL in an incognito window.
- **Unmodified tutorial clones** listed as original projects (like a stock JUCE gain slider).
  If you started from a tutorial, add a real feature of your own and measure it.
- **Uncredited team projects**: Always say what *you* owned on group capstone work.
- **Buried contact or code links**: Put your GitHub, LinkedIn, and email right at the top of
  your portfolio page.

Want feedback from other engineers before you apply? Post a project link in the Young Audio
Professionals Discord on the [About page](/about).
""",
    ),
    ResourceSeed(
        slug="salary-negotiation-audio-engineers",
        title="Salary Negotiation & Career Paths in Audio",
        summary=(
            "Realistic US pay ranges across consumer tech, pro audio, acoustics, and "
            "live sound, plus career ladders, freelance math, and negotiation tips."
        ),
        category="career-guide",
        sort_order=8,
        body="""\
## Why "Audio Engineer" spans a 4x pay gap

Two people with the exact same job title can be in completely different pay markets. Audio
compensation tracks the **employer's business model** much more closely than how hard the work
is:

- **Consumer tech & AI startups** price roles against mainstream software and hardware
  engineering bands, with meaningful equity (RSUs or options) and annual bonuses on top of
  base.
- **Silicon & IP licensing** pay strong base salaries, performance bonuses, and steady RSU
  grants, usually with good long-term stability.
- **Pro audio manufacturers & game studios** tend to pay moderate-to-strong bases with smaller
  bonuses, trading peak cash for a strong domain culture and generally steadier hours than big
  tech.
- **Acoustics consultancies** follow architecture and engineering (AEC) ladders: solid base
  pay, billable-hour tracking, and larger bonuses once you reach associate or principal and
  bring in projects.
- **Live sound & studio engineering** lean heavily on day rates, tour retainers, overtime, and
  gear rentals rather than W-2 salaries.

## Reference US compensation bands

The ranges below are typical **US total annual compensation** (base + bonus + annualized
equity) for full-time roles. Bay Area, Seattle, and New York sit near the top of each band.
Nashville, Austin, Boston, and Midwest hubs usually run `10-25%` lower, and UK/EU cash bands
are typically `25-40%` lower with stronger statutory leave and healthcare.

| Sector | Intern (hourly) | Entry (0-2 yrs) | Mid (3-6 yrs) | Senior / Staff (7+ yrs) |
| --- | --- | --- | --- | --- |
| Consumer tech (DSP / SW / Acoustics) | `$35-60/hr` | `$125k-185k` | `$175k-260k` | `$250k-420k+` |
| Silicon & codec / IP | `$30-$50/hr` | `$105k-$145k` | `$140k-$200k` | `$195k-$300k+` |
| Pro audio hardware & DSP | `$22-$38/hr` | `$80k-$115k` | `$105k-$150k` | `$145k-$215k` |
| Audio plugins & DAW software | `$25-$42/hr` | `$85k-$125k` | `$115k-$165k` | `$155k-$235k` |
| Acoustics consulting | `$20-$32/hr` | `$70k-$92k` | `$90k-$125k` | `$125k-$190k+` |
| Game audio (sound / tech audio) | `$22-$38/hr` | `$70k-$105k` | `$95k-$140k` | `$135k-$210k` |
| Live sound / AV (W-2 staff) | `$18-$28/hr` | `$55k-$80k` | `$75k-$110k` | `$105k-$155k` |

You can check live postings with disclosed pay bands using the minimum salary slider on the
[ASoundJob job board](/jobs).

## Career ladders and freelance math

### Full-time tracks

- **Individual Contributor (IC)**: Intern -> Junior -> Engineer -> Senior -> Staff ->
  Principal/Fellow. Senior means owning ambiguous features end to end; Staff means setting
  technical direction across multiple teams or product generations.
- **Engineering Management**: Tech Lead -> Engineering Manager -> Director. Management is a
  different job, and plenty of Staff and Principal audio engineers out-earn first-line
  managers.

### Freelance live & studio day-rate reality

Independent engineers often underprice themselves because they compare a day rate to a W-2
salary divided by 260 working days. Factor in real overhead:

- **Utilization**: `140-180` billable days a year is healthy. The rest of your calendar goes to
  quoting, invoicing, gear maintenance, and slow months.
- **Self-employment taxes & benefits**: Add `25-35%` above the equivalent W-2 hourly rate to
  cover employer payroll tax, health insurance, retirement, and liability insurance.
- **Day length & gear**: Quote a clear `10`-hour day rate with `1.5x` overtime past 10 hours
  and `2x` past 12. Line-item your own console, RF rack, or mic package separately instead of
  throwing it in for free.

## How to handle an offer

Negotiating is normal for full-time engineering offers. If you stay polite and matter-of-fact,
it almost never puts an offer at risk.

1. **Wait to name a number until you know the scope**: If a recruiter asks for salary
   expectations on the first call, ask for the posted pay range for the level first. Many US
   states legally require them to share it.
2. **Look at the full package**: Compare base salary, target bonus (and what it actually paid
   out the last couple years), equity vesting (`4`-year vest, `1`-year cliff, public RSUs vs
   illiquid startup options), `401(k)` match, sign-on bonus, and relocation.
3. **Anchor your counter on market data and role scope**: Tie your ask to the responsibilities
   of the job and comparable pay bands, rather than personal expenses like rent or student
   loans.
4. **Get the full offer in writing** and ask for 3 to 5 business days to review it before
   giving an answer.

### Example counter-offer note

> "Thanks for sending the offer over. I'm really excited about joining the transducer team and
> working on the next generation of active monitors. Given the scope of owning both acoustic
> prototyping and DSP tuning, and the current market range for this level, I was hoping to land
> closer to `$138,000` base (or bridge the gap with a `$15,000` sign-on bonus). Is there any
> room to move closer to that?"

### What to negotiate when base salary is locked

Smaller pro audio shops and consultancies often have rigid base bands. Other levers that are
usually easier to move:

- A **sign-on bonus** (often comes from a different budget bucket and helps cover a forfeited
  bonus or moving costs).
- An **early 6-month compensation review** tied to written milestones.
- **Title alignment** (for example, Engineer II instead of I) so future merit raises start from
  a higher band.
- **Professional development budget** (AES/ASA membership, conference travel, JUCE/ADC passes,
  or a home lab/monitoring stipend).
- **Hybrid or remote flexibility** and extra PTO.

## Offer red flags vs green flags

- **Red flags**: Pushing an exploding 24-hour deadline, refusing to share startup option strike
  price and total diluted share count, or vague verbal promises like "we'll bump you after
  three months" with nothing in writing.
- **Green flags**: Clear leveling criteria, a written pay band, honest answers about on-call or
  travel expectations, and a hiring manager who encourages you to chat with a future teammate
  before signing.
""",
    ),
)


def seed_resources(session: Session) -> dict[str, int]:
    created = 0
    updated = 0
    unchanged = 0

    for item in RESOURCES:
        read_time = estimate_read_time(item.body)
        existing = session.execute(
            select(CareerResource).where(CareerResource.slug == item.slug)
        ).scalar_one_or_none()

        if existing is None:
            session.add(
                CareerResource(
                    title=item.title,
                    slug=item.slug,
                    summary=item.summary,
                    body=item.body,
                    category=item.category,
                    sort_order=item.sort_order,
                    read_time=read_time,
                    published=item.published,
                )
            )
            created += 1
        else:
            changed = (
                existing.title != item.title
                or existing.summary != item.summary
                or existing.body != item.body
                or existing.category != item.category
                or existing.sort_order != item.sort_order
                or existing.read_time != read_time
                or existing.published != item.published
            )
            if changed:
                existing.title = item.title
                existing.summary = item.summary
                existing.body = item.body
                existing.category = item.category
                existing.sort_order = item.sort_order
                existing.read_time = read_time
                existing.published = item.published
                updated += 1
            else:
                unchanged += 1

    session.flush()
    return {"created": created, "updated": updated, "unchanged": unchanged}


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Idempotently seed ASoundJob career resources and interview prep guides"
    )
    parser.parse_args()

    init_db()
    with session_scope() as session:
        stats = seed_resources(session)

    print(
        f"Seeded career resources: created={stats['created']} "
        f"updated={stats['updated']} unchanged={stats['unchanged']}"
    )


if __name__ == "__main__":
    main()
