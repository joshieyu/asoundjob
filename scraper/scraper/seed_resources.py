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
            "Signal chain fundamentals, debugging prompts, track-specific rounds, and "
            "high-signal questions to ask audio hiring teams."
        ),
        category="interview-prep",
        sort_order=1,
        body="""\
## How audio interviews are structured

"Audio engineer" covers at least five distinct jobs. Before preparing, map the role to its
primary discipline so you do not spend a week drilling room modes for a real-time C++ role.

| Track | Typical screens | Core evaluation focus |
| --- | --- | --- |
| DSP & firmware | Math screen + C/MATLAB coding | Filters, fixed-point, latency, MIPS |
| Acoustics & transducers | Physics screen + lab review | Measurements, T/S, enclosures, rooms |
| Audio software & plugins | C++ live coding + architecture | Real-time safety, JUCE, state, UX |
| Live sound & AV | Signal-flow + bench test | Gain staging, RF, Dante, fault isolation |
| Game & studio audio | Reel review + implementation test | Wwise/FMOD, voice budgets, loudness |

Most technical interviews share three phases: a 30-minute hiring manager screen, one or two
deep-dive technical rounds (often whiteboard or live code), and a system-design or portfolio
walkthrough where you defend engineering trade-offs from your past work.

## Signal chain fundamentals every track gets asked

Even software-heavy teams ask basic analog and digital signal-chain questions to check whether
you have intuition for real hardware and real listeners.

### Decibel references and gain staging

Know the difference between absolute and relative decibel scales without hesitation:

- **dBFS** (Full Scale): Digital level relative to maximum unclipped sample (`0 dBFS`). Every
  valid PCM sample sits at or below `0 dBFS`.
- **dBu**: Analog voltage relative to `0.7746 Vrms` (derived from `1 mW` into `600 ohm`).
  Professional line level is `+4 dBu` (`1.228 Vrms`).
- **dBV**: Analog voltage relative to `1.0 Vrms`. Consumer line level is `-10 dBV`
  (`0.316 Vrms`), roughly `11.8 dB` quieter than `+4 dBu`.
- **dB SPL**: Acoustic pressure relative to `20 uPa` (approximate threshold of human hearing
  at `1 kHz`).

A classic follow-up: *Why do you lose SNR if a mic preamp is set too low and you make up
`30 dB` later in the chain?* Because every downstream stage (ADC, bus summing, line amp)
contributes its own noise floor, and boosting after those stages raises both signal and
downstream noise together. Conversely, setting the preamp too hot clips the converter before
downstream headroom can help.

### Balanced lines, phantom power, and impedance

- **Balanced audio** transmits signal on hot (`+`) and inverted polarity on cold (`-`) with
  matched source impedances. A differential receiver subtracts the two, rejecting common-mode
  electromagnetic interference (measured by CMRR). Notice it is impedance matching between
  legs—not strictly having an active inverted leg—that makes rejection work.
- **Phantom power (`+48 V`)** applies DC equally to pins 2 and 3 relative to pin 1 (shield).
  Because the voltage is common-mode, a properly wired dynamic mic ignores it; however,
  hot-patching on a TT/TRS patchbay momentarily shorts pins and can damage vintage ribbons or
  unprotected preamps.
- **Impedance bridging** is standard in modern audio: keep input impedance at least `10x`
  higher than output impedance (for example, `150 ohm` mic into `1.5-3 kohm` preamp) to
  maximize voltage transfer rather than power transfer.

### Sample rate, bit depth, and headroom

- **Bit depth** sets dynamic range (`~6.02 dB` per bit: `~96 dB` for 16-bit, `~144 dB`
  theoretical for 24-bit, though real ADCs top out around `120-128 dB` due to thermal noise).
- **Sample rate** sets the Nyquist ceiling (`fs / 2`) and gives anti-aliasing filters a wider
  transition band at `48 kHz` or `96 kHz` compared to `44.1 kHz`. Higher rates also cut
  buffer latency in milliseconds for a fixed sample block size.

## Debugging and trade-off prompts

Strong interviewers prefer open-ended diagnostic scenarios over trivia. Practice narrating a
structured hypothesis tree out loud.

1. **"A user hears periodic clicks every few seconds in our audio app. Where do you look?"**
   Separate causes cleanly: clock drift between unsynchronized devices (sample slips), audio
   thread priority inversion or lock contention (buffer underruns), unsmoothed parameter
   changes (discontinuities), or DC offset jumps on mute/bypass transitions.
2. **"Our Bluetooth speaker sounds muddy at low volume and harsh at max SPL. Why?"**
   Connect psychoacoustics (Fletcher-Munson equal-loudness contours reducing bass sensitivity
   at quiet levels) with nonlinear transducer behavior at high excursion (Bl(x) motor
   asymmetry, suspension stiffness Kms(x), port chuffing, and aggressive limiter pumping).
3. **"Walk me through an audio bug or measurement anomaly you actually solved."**
   Use a tight four-part arc: symptom, how you isolated the variable (A/B capture, loopback,
   oscilloscope, or profiler), root cause, and the regression test or process fix you added.

> When you do not know an exact constant or derivation, state the physical relationship and
> units first. Interviewers forgive a rough number; they rarely forgive guessing units or
> confusing power (`10 log10`) with amplitude (`20 log10`).

## High-signal questions to ask your interviewer

Reserve five minutes to evaluate whether the team does rigorous engineering:

- *How do you validate audio quality before a release—objective automated metrics, blind
  listening panels, or both?*
- *What measurement hardware or simulation tools does the team use day to day (APx, Klippel,
  anechoic chamber, COMSOL, profiling harness)?*
- *How are real-time CPU, memory, and latency budgets tracked across firmware or plugin
  builds?*
- *Who owns taking an algorithm or transducer prototype from lab bench to mass production?*

## Pre-interview checklist

- Re-read your own resume projects and be ready to sketch every block diagram from memory.
- Drill unit conversions: `dB` power vs voltage, `lambda = c / f`, `buffer_ms = N / fs * 1000`,
  and octave/decade filter slopes (`6 dB/oct = 20 dB/dec` per pole).
- Test your mic, headphones, and screen-sharing setup beforehand—an audio candidate clipping
  their Zoom mic leaves an avoidable first impression.
- Browse live openings on [ASoundJob](/jobs) to match your prep to the exact tools employers
  are listing this month.
""",
    ),
    ResourceSeed(
        slug="dsp-concepts-you-should-know",
        title="DSP Concepts You Should Know",
        summary=(
            "FIR vs IIR trade-offs, phase and group delay, FFT windowing, fixed-point "
            "arithmetic, sample-rate conversion, and real-time latency budgets."
        ),
        category="interview-prep",
        sort_order=2,
        body="""\
## Sampling, aliasing, and quantization

Discrete-time audio starts with the Nyquist-Shannon theorem: a band-limited signal with
maximum frequency `f_max` can be reconstructed cleanly when sampled at `fs > 2 * f_max`. Any
energy above `fs / 2` folds back into the baseband at `|f - k * fs|`.

- **Anti-aliasing filters** live before the ADC (analog low-pass) and inside oversampled
  converters (digital decimation filters). Running converters at `64x-256x` oversampling lets
  the analog front end use a gentle, low-order filter with minimal phase distortion.
- **Quantization error** for a full-scale sine wave in an `N`-bit uniform quantizer yields
  `SQNR = 6.02 * N + 1.76 dB`. At very low signal levels, quantization error correlates with
  the input and produces audible harmonic distortion.
- **Dither** adds small uncorrelated noise (typically TPDF, 2 LSB peak-to-peak) before
  quantization to decorrelate error from the signal, trading a tiny increase in broadband
  noise floor for distortion-free low-level decay. **Noise shaping** pushes quantization noise
  energy into less sensitive upper frequencies (`>12 kHz`).

## FIR vs IIR filters

Expect to compare finite impulse response (FIR) and infinite impulse response (IIR) filters
from memory and justify which fits a given product constraint.

| Property | FIR | IIR (e.g. Biquad) |
| --- | --- | --- |
| Difference equation | Feedforward only (`x[n-k]`) | Feedforward + feedback (`y[n-k]`) |
| Stability | Always BIBO stable | Poles must stay strictly inside unit circle |
| Phase response | Exact linear phase if symmetric | Nonlinear (minimum phase for standard EQs) |
| Latency / group delay | `(M - 1) / 2` samples (linear) | Low, frequency-dependent delay |
| Sharp cutoff cost | High tap count, higher CPU/memory | Low order (2-8 poles), very low CPU |
| Fixed-point sensitivity | Low coefficient sensitivity | High sensitivity near `z = 1` (low Hz) |

### Biquad topologies worth knowing

A second-order IIR section (biquad) has transfer function:

```text
H(z) = (b0 + b1*z^-1 + b2*z^-2) / (1 + a1*z^-1 + a2*z^-2)
```

- **Direct Form I (DF1)** keeps separate input and output delay lines. In fixed-point DSP, it
  avoids large internal node gain before feedback scaling and handles modest coefficient
  modulation well.
- **Transposed Direct Form II (TDF2)** uses only two state variables and has better numerical
  behavior in floating-point than standard DF2.
- **State Variable Filter (SVF / Topology-Preserving Transform)** stays well-behaved under
  fast audio-rate cutoff modulation where DF1/TDF2 biquads can blow up or click.

## Phase response and group delay

Magnitude plots only tell half the story. Group delay is defined as:

```text
tau_g(omega) = -d(phi(omega)) / d(omega)
```

- **Linear-phase filters** delay every frequency equally (constant group delay), preserving
  waveform shape and avoiding phase smear in crossovers—but symmetric impulse responses create
  **pre-ringing** before sharp transients and add large latency at low frequencies.
- **Minimum-phase filters** pack energy as early as possible in the impulse response, giving
  the lowest possible latency and no pre-ringing, which makes them the default for live sound,
  ANC feedback paths, and musical EQs.

## FFT, STFT, and windowing

An `N`-point DFT has bin spacing `Delta_f = fs / N`. Two common interview traps:

1. **Zero-padding does not increase true frequency resolution.** Appending zeros before an FFT
   interpolates the spectrum smoothly (finer grid spacing), but resolving two close sinusoids
   still depends on the actual time-window length `N / fs`.
2. **Spectral leakage** happens whenever a tone does not complete an exact integer number of
   cycles inside the FFT frame. Applying a taper window trades main-lobe width (frequency
   resolution) against side-lobe attenuation (leakage suppression):

| Window | Main-lobe width | Peak side lobe | Common use |
| --- | --- | --- | --- |
| Rectangular | Narrowest | `-13 dB` | Synchronous coherent tests only |
| Hann | Moderate | `-31 dB` | General audio STFT, WOLA (`50-75%` overlap) |
| Hamming | Moderate | `-43 dB` | Speech analysis, narrowband detection |
| Blackman-Harris | Wide | `-92 dB` | THD+N and high-dynamic-range measurement |

For real-time spectral processing, explain **STFT overlap-add (OLA / WOLA)**: satisfy the
Constant Overlap-Add (COLA) condition (for example, Hann window with `50%` or `75%` hop) so
unmodified frames reconstruct cleanly, and zero-pad linear convolution to avoid time-domain
circular wrap-around artifacts.

## Fixed-point vs floating-point arithmetic

Consumer earbuds, hearing aids, and automotive amplifiers often run fixed-point DSPs (or
hybrid MCUs) for power efficiency.

- **Q-format (`Q15`, `Q31`)**: `Q15` stores values in `[-1.0, 1 - 2^-15]` inside `int16_t`.
  Multiplying two `Q15` values yields a `Q30` product in a `32`-bit accumulator, which must be
  shifted right by `15` (with rounding) and **saturated**—never wrapped, because wrap-around
  turns a mild overload into a full-scale polarity inversion blast.
- **Guard bits**: DSP MAC accumulators (e.g., `40-bit` or `56-bit`) let intermediate sums
  exceed `1.0` cleanly before final scaling.
- **Floating-point pitfalls**: IEEE-754 `float32` gives `24` bits of mantissa precision and
  huge dynamic range, but watch out for **denormal numbers** (`~1e-38`) in decaying IIR tails
  and reverb feedback paths, which can spike CPU `10x` unless FTZ/DAZ hardware flags are set.

## Sample-rate conversion (SRC)

- **Rational ratio (`L / M`)**: Conceptually upsample by `L`, low-pass filter at
  `min(pi/L, pi/M)`, then downsample by `M`. In practice, use a **polyphase FIR** bank so you
  never multiply by inserted zeros or compute discarded output samples.
- **Fractional delay & asynchronous SRC (ASRC)**: When two hardware clocks drift by `50 ppm`,
  ratio `L/M` varies slightly over time. Systems use a PLL/drift estimator feeding a
  high-oversampling polyphase table with linear/cubic interpolation (or Farrow structure).

## Real-time buffer latency math

Always break end-to-end round-trip latency into its real pieces:

```text
Total latency = ADC group delay
              + Input buffer (N / fs)
              + Algorithm lookahead / FFT frame hop
              + Output buffer (N / fs)
              + DAC group delay
```

At `48 kHz` with a `128`-sample buffer, one buffer is `2.67 ms`. Double-buffering I/O plus
converter delays (`~1-2 ms`) puts basic round-trip near `7-8 ms`—acceptable for live
monitoring (target `<10 ms`), while Bluetooth A2DP codecs add `40-200 ms`.
""",
    ),
    ResourceSeed(
        slug="acoustics-fundamentals-for-interviews",
        title="Acoustics Fundamentals for Interviews",
        summary=(
            "Wave propagation, decibel summing, room modes, RT60 Sabine vs Eyring, "
            "isolation vs absorption (STC/NRC), and Thiele-Small transducer parameters."
        ),
        category="interview-prep",
        sort_order=3,
        body="""\
## Wave propagation and spatial behavior

In air at `20 C` (`68 F`), sound speed is `c ~ 343 m/s` (scaling roughly with `sqrt(T)` in
Kelvin). Wavelength is `lambda = c / f`:

- At `34 Hz`, `lambda ~ 10 m` (longer than most rooms—sound behaves like uniform pressure).
- At `1 kHz`, `lambda ~ 34 cm` (comparable to a human head or loudspeaker baffle).
- At `10 kHz`, `lambda ~ 3.4 cm` (highly directional; small obstacles cast acoustic shadows).

### Propagation loss and fields

- **Point source (free field)**: Spherical spreading drops level by `-6 dB` per doubling of
  distance (inverse square law).
- **Line source (near field)**: Cylindrical spreading drops `-3 dB` per doubling of distance
  until the transition distance (proportional to array height squared times frequency), after
  which it falls back to `-6 dB`.
- **Critical distance (`D_c`)**: The distance from a source where direct sound SPL equals
  diffuse reverberant field SPL. Inside `D_c`, direct sound dominates; beyond `D_c`, moving
  farther away barely reduces overall level, which hurts speech intelligibility.

## Decibels, SPL, SWL, and summing

| Quantity | Reference | Formula | Notes |
| --- | --- | --- | --- |
| Sound Pressure (SPL) | `20 uPa` | `20 * log10(p / p0)` | Depends on room & distance |
| Sound Power (SWL / Lw) | `1 pW` | `10 * log10(W / W0)` | Intrinsic, room-independent |
| Sound Intensity Level (SIL) | `1 pW/m^2` | `10 * log10(I / I0)` | Power per unit area |

Know the summing rules cold:

- **Two identical incoherent sources** (e.g., two uncorrelated noise generators or musicians):
  `+3 dB` (`10 * log10(2)`).
- **Two identical coherent, in-phase sources** (e.g., tightly coupled subwoofers playing the
  same mono signal where spacing `<< lambda`): `+6 dB` (`20 * log10(2)`).
- **Perceptual loudness**: `+10 dB` is roughly perceived as twice as loud (`10x` acoustic
  power, `3.16x` pressure amplitude).

## Room modes and the Schroeder frequency

A rectangular room of dimensions `L x W x H` supports standing waves at frequencies:

```text
f(nx, ny, nz) = (c / 2) * sqrt((nx / L)^2 + (ny / W)^2 + (nz / H)^2)
```

- **Axial modes** (one non-zero index) bounce between two parallel walls and carry the most
  energy.
- **Tangential modes** (two non-zero indices) involve four surfaces (`-3 dB` relative).
- **Oblique modes** (three non-zero indices) involve all six surfaces (`-6 dB` relative).

The **Schroeder frequency** marks the transition between isolated room resonances and a dense,
statistically diffuse sound field:

```text
f_s ~ 2000 * sqrt(RT60 / V)   (V in m^3, RT60 in seconds)
```

In a typical `60 m^3` studio with `RT60 = 0.3 s`, `f_s ~ 140 Hz`. Below `f_s`, thin foam does
almost nothing because acoustic particle velocity is near zero at rigid boundaries—you need
quarter-wavelength depth, resonant membrane/Helmholtz traps, or multi-subwoofer placement.

## Reverberation time and room metrics

`RT60` is the time for sound energy to decay by `60 dB` after a source stops.

- **Sabine equation**: `RT60 = 0.161 * V / A`, where `V` is room volume (`m^3`) and
  `A = sum(S_i * alpha_i)` is total absorption in metric sabins. Accurate for live rooms with
  uniformly distributed absorption where average absorption `alpha_bar < 0.2`.
- **Eyring equation**: `RT60 = 0.161 * V / (-S * ln(1 - alpha_bar))`. Required for dead or
  heavily treated rooms (`alpha_bar >= 0.2`), because Sabine erroneously predicts non-zero
  `RT60` even when `alpha_bar = 1.0` (an anechoic chamber).
- **Early Decay Time (EDT)** measures the first `10 dB` of decay extrapolated to `60 dB` and
  correlates more closely with perceived reverberance than `T30`.
- **Clarity (`C50` for speech, `C80` for music)** compares early energy (`0-50 ms` or
  `0-80 ms`) to late energy in dB. **STI** (Speech Transmission Index, `0.0-1.0`) predicts
  speech intelligibility accounting for both reverberation and background noise.

## Isolation vs absorption: STC and NRC

One of the fastest ways to spot an amateur in an acoustics interview is confusing sound
absorption with sound isolation.

- **Absorption (`alpha`, `NRC`)** controls reflections *inside* a room. **NRC** (Noise
  Reduction Coefficient) averages absorption at `250, 500, 1000, 2000 Hz` rounded to the nearest
  `0.05`. Porous fiberglass has high NRC (`0.8-1.0`) and terrible isolation on its own.
- **Isolation (`TL`, `STC`, `Rw`)** stops sound traveling *between* spaces. **STC** (Sound
  Transmission Class) fits transmission loss across `125 Hz - 4 kHz`.
- **Mass law**: Doubling partition surface mass or doubling frequency adds roughly `+6 dB` of
  transmission loss in the mass-controlled region.
- **Coincidence dip**: Occurs when the bending wave speed in a panel matches the trace speed
  of incident air waves, causing a sharp drop in isolation around `1-4 kHz` for drywall/glass.
- **Decoupled double walls** beat mass law above the **mass-air-mass resonance** (`f_mam`),
  provided cavity absorption is installed and **flanking paths** (ducts, outlets, rigid studs,
  unsealed door perimeters) do not short-circuit the partition.

## Transducer and Thiele-Small basics

For loudspeaker, headphone, or MEMS hardware interviews, know the core lumped-element
Thiele-Small (T/S) parameters:

- **`Fs`**: Free-air resonant frequency (`1 / (2*pi*sqrt(Mms * Cms))`).
- **`Re` & `Le`**: Voice-coil DC resistance and inductance.
- **`Bl`**: Force factor (magnetic flux density times wire length in the gap). Higher `Bl`
  tightens electromagnetic damping.
- **`Qes`, `Qms`, `Qts`**: Electrical, mechanical, and total quality factor at resonance
  (`1/Qts = 1/Qes + 1/Qms`). Low `Qts` (`~0.3-0.4`) suits vented/bass-reflex enclosures;
  higher `Qts` (`~0.5-0.7`) suits sealed boxes.
- **`Vas`**: Equivalent compliance volume of air matching the driver's suspension compliance.
- **`Xmax`**: Linear excursion limit. Low-frequency acoustic output scales with displaced air
  volume (`Sd * Xmax`), which is why halving frequency requires `4x` excursion for constant
  SPL.

Also expect questions on **baffle step** (`+6 dB` half-space reinforcement above the frequency
where wavelength shrinks below baffle width), **THD vs Rub & Buzz** (high-order harmonic
impulse distortion from mechanical defects caught on production lines), and how near-field
measurements splice to gated far-field measurements when you lack an anechoic chamber.
""",
    ),
    ResourceSeed(
        slug="live-sound-practical-assessments",
        title="Live Sound Practical Assessments",
        summary=(
            "Gain staging, monitor ringing, RF intermodulation coordination, Dante "
            "networking checks, and systematic fault-finding under clock pressure."
        ),
        category="interview-prep",
        sort_order=4,
        body="""\
## What practical assessments actually test

Production companies, venues, houses of worship, and touring shops rarely hire off a resume
alone. A practical bench test usually lasts 20 to 45 minutes and takes one of three forms:

1. **Console build from scratch**: Patch a small band or corporate panel on an unfamiliar
   digital desk (DiGiCo, Yamaha CL/QL/Rivage, Allen & Heath dLive, Avid S6L, Midas/Behringer),
   route monitors, build DCAs and matrices, and pass clean audio.
2. **Fault-finding a sabotaged rig**: The assessor intentionally introduces 3 to 5 realistic
   faults (muted DCA, bad polarity, wrong Dante sample rate, unrouted matrix, pad engaged,
   missing `+48 V`, swapped XLR pin, or RF squelch locked out) and watches your troubleshooting
   method.
3. **System alignment or RF walkthrough**: Explain how you time-align subs to mains, set delay
   fills, or coordinate 16 channels of wireless in a crowded urban UHF band.

> Assessors care more about calm, methodical habits and safe speaker handling than whether you
> know every shortcut on their specific console model. Never hot-plug phantom power into a live
> PA or unmute an unknown channel at `0 dB` with monitors wide open.

## Gain staging and signal flow

Keep a clear mental map of every gain block from capsule to amplifier:

```text
Mic/DI -> Preamp/Pad -> HPF -> Gate/Comp -> EQ -> Channel Fader -> Bus/DCA -> Matrix -> PA/Amp
```

- **Preamp trim first**: Use PFL metering to set nominal vocal/instrument peaks around
  `-18` to `-12 dBFS` (leaving ample headroom for live dynamics without riding the noise floor).
  Do not compensate for a starved preamp by slamming channel faders to `+10 dB`.
- **Fader resolution**: Keep working channels near `0 dB` (unity) where physical fader throw
  gives the finest dB-per-millimeter control.
- **High-pass filters (HPF)**: Engage HPFs early on vocals (`80-120 Hz`), guitars, overheads,
  and lectern mics to clear low-end rumble and stage bleed before it eats PA headroom or
  triggers bus compressors.
- **Subgroups vs DCAs vs Matrices**:
  - **Subgroups** sum audio—use them when you want shared processing (drum bus compression,
    vocal group EQ).
  - **DCAs (VCAs)** are remote level controls only—no audio passes through them, and pulling a
    DCA down also pulls post-fader FX sends proportionally.
  - **Matrices** mix outputs (L/R, mono sub, center fill) to feed physical zones (mains, front
    fills, delays, lobby, broadcast record) with independent delay and EQ.

## Monitor ringing and feedback control

Feedback occurs when loop gain reaches `>= 1` (`0 dB`) at a frequency whose round-trip phase
is `0` (or `360 * n`) degrees. Fix acoustics and placement before carving EQ:

1. **Match mic polar pattern to wedge geometry**:
   - **Cardioid**: Maximum rejection at `180 deg` (place a single wedge directly behind mic).
   - **Supercardioid / Hypercardioid**: Maximum rejection around `125-135 deg` (place paired
     wedges off-axis at `~125 deg` rather than dead center behind the rear lobe!).
2. **Check polarity and comb filtering**: Verify wedges in a pair are in polarity and spaced
   cleanly so vocal mics do not sit inside a harsh cancellation notch.
3. **Ring out with narrow notches**: Bring the wedge up gently to threshold of feedback, spot
   the ringing pitch (RTA or ear), and cut `3-6 dB` with a narrow parametric Q (`8-15`) rather
   than flattening an entire octave on a 31-band GEQ. Stop after 3 to 5 surgical cuts—if you
   need 12 cuts, move the mic, lower stage volume, or check the PA bleed.

## RF frequency coordination

Wireless audio failure during a show is unrecoverable, so RF literacy sets candidates apart
immediately.

- **Know the spectrum**: Most pro wireless operates in UHF (`470-608 MHz` in the US, avoiding
  channel 37 radio astronomy `608-614 MHz` and sold-off `600 MHz` blocks). Check local DTV
  channels first, then perform a fresh on-site RF scan with all LED walls and dimmer racks
  powered on.
- **Intermodulation distortion (IMD)**: When multiple transmitters sit close together, receiver
  front ends mix them nonlinearly. The worst offenders are **third-order products**:
  - Two-transmitter: `2*f1 - f2` and `2*f2 - f1`
  - Three-transmitter: `f1 + f2 - f3` (and permutations)
  Use Shure Wireless Workbench or Sennheiser WSM to compute intermod-free frequency sets with
  backup spares.
- **Antennas and cabling**: Maintain clear line of sight between talent and directional LPDA
  ("paddle") antennas. Place receive antennas at least `1.5-2 m` away from IEM transmit
  antennas to avoid front-end desense. Know cable loss at `500 MHz`: long runs of thin RG-58
  lose huge signal; use low-loss RG-8X or LMR-400 (`50 ohm` impedance, never `75 ohm` video
  coax for transmitters).

## Digital audio networking (Dante and MADI)

### Dante troubleshooting checklist

When Dante audio will not pass, verify these six items in order:

1. **Link & redundancy mode**: Is Primary plugged into Primary (and Secondary isolated on its
   own VLAN/switch)? Never bridge Primary and Secondary into the same switch.
2. **Clock leader (PTPv1/v2)**: Confirm exactly one preferred leader and zero clock slip errors
   in Dante Controller.
3. **Sample rate & encoding**: All subscribed devices must match (`48 kHz` vs `96 kHz`).
4. **IP subnet alignment**: Devices on static IPs in different subnets show up in red and fail
   subscriptions.
5. **Switch settings**: Disable **EEE (Energy Efficient Ethernet / Green Ethernet)**—it causes
   intermittent dropouts! Enable IGMP snooping with a single querier for multicast flows, and
   configure DSCP QoS (PTP clock highest priority, audio second).
6. **Subscriptions & transmit flows**: Check whether a device hit its unicast flow limit and
   needs a multicast flow for shared stagebox outputs.

### MADI and point-to-point links

MADI (AES10) carries `64` channels at `48 kHz` (`32` at `96 kHz` SMUX) over `75 ohm` BNC coax
or optical fiber. Because MADI is unidirectional per line, remember you need a dedicated word
clock or return fiber to lock both ends, and verify `56`-channel vs `64`-channel frame mode
when connecting older consoles.

## Systematic fault-finding under pressure

When a bench test goes silent, apply the **half-split method** instead of randomly poking menus:

1. Check the **midpoint** (channel meter or bus meter on the console).
2. If signal is present at the channel meter, the fault is **downstream** (mute group, DCA,
   bus assignment, matrix patch, amp standby, speaker cable).
3. If signal is missing at the channel meter, the fault is **upstream** (mic switch, cable,
   stagebox patch, phantom power, preamp gain, Dante subscription).
4. Narrate each check calmly to the assessor. Saying *"I see meter at the preamp but nothing
   on the LR bus, so I am checking bus assignment and mute groups next"* proves engineering
   discipline even before you hit the button.
""",
    ),
    ResourceSeed(
        slug="coding-for-audio-software-roles",
        title="Coding for Audio Software Roles",
        summary=(
            "Real-time audio thread rules, lock-free SPSC queues, parameter smoothing, "
            "SIMD cache layout, JUCE plugin lifecycles, and common live-coding prompts."
        ),
        category="interview-prep",
        sort_order=5,
        body="""\
## The hard rules of the real-time audio thread

Desktop and embedded audio callbacks run on a high-priority thread with a hard deadline (for
example, `128` samples at `48 kHz` gives `2.67 ms` to run the entire DAW graph). Missing a
single deadline causes an audible glitch.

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

Three patterns cover 95% of real-world audio plugin and engine synchronization:

1. **Single scalar values** (gain, cutoff, meter peak): `std::atomic<float>` with
   `std::memory_order_relaxed` when no dependent data accompanies the value.
2. **Event/audio streaming** (MIDI, waveform scopes, preset commands): a **wait-free SPSC
   (Single-Producer, Single-Consumer) ring buffer** with power-of-two capacity and
   `acquire`/`release` semantics.
3. **Complex immutable structures** (impulse responses, wavetables, filter banks): build the
   new object on a background thread, publish a raw pointer atomically, and defer destruction
   of the old object on a non-audio timer thread once the audio thread has moved on.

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

Notice `alignas(64)` separates `writeIndex_` and `readIndex_` onto distinct CPU cache lines to
prevent **false sharing** between cores.

## Parameter smoothing and zipper noise

Applying a step change in gain or filter cutoff directly at block boundaries creates audible
clicks ("zipper noise"). Smooth targets per sample with a linear ramp or one-pole exponential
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
every 8-32 samples in a sub-block loop) so CPU cost stays flat while sweeps sound seamless.

## SIMD, cache locality, and denormals

- **Structure of Arrays (SoA) over Array of Structures (AoS)**: Store each audio channel in a
  contiguous `float*` array (non-interleaved) so compilers and SIMD intrinsics (NEON/AVX) load
  4 to 8 samples per register without shuffles.
- **Hoist branches out of inner loops**: Check bypass, mono/stereo mode, or smoothing-active
  flags once per block (or sub-block), not per sample.
- **Flush denormals to zero**: Always place `juce::ScopedNoDenormals` (or set MXCSR `FTZ`/`DAZ`
  on x86 and FPCR `FZ` on ARM64) at the top of `processBlock()`.

## JUCE and plugin architecture fundamentals

Even at companies using proprietary engines, JUCE concepts are the shared vocabulary:

- **`prepareToPlay(sampleRate, maxBlockSize)`**: Allocate memory, reset filter state, compute
  sample-rate-dependent constants, and call `setLatencySamples()` if using lookahead or FFTs.
- **`processBlock(buffer, midiMessages)`**: Process only `buffer.getNumSamples()` (hosts can
  pass smaller or odd block sizes than `maxBlockSize`, down to 1 sample during automation
  splits!), and clear any extra output channels beyond input channels to avoid garbage noise.
- **`AudioProcessorValueTreeState` (APVTS)**: Cache raw `std::atomic<float>*` parameter
  pointers once in the constructor; never look up parameters by string ID inside `processBlock`.
- **State serialization (`getStateInformation` / `setStateInformation`)**: Version your preset
  schema so older user sessions load cleanly after you add parameters.
- **Latency & bypass**: Report accurate algorithmic latency to the host for Plugin Delay
  Compensation (PDC), and crossfade cleanly on bypass instead of hard-switching.

## Common live-coding interview exercises

Practice implementing these cleanly in 30-45 minutes in C++17/20 without reaching for STL
allocations in the hot path:

1. **Circular delay line with fractional linear or Hermite interpolation** (handle wrap-around
   correctly when `delaySamples` is non-integer and smoothed).
2. **Stereo peak/RMS compressor or lookahead limiter** (separate detector envelope from gain
   application; attack/release ballistics in dB or linear domain).
3. **Polyphonic MIDI voice allocator** (note-on/off, sustain pedal CC64, oldest/quietest voice
   stealing without clicks).
4. **Lock-free peak meter queue** pushing RMS/peak blocks from audio thread to UI at `30-60 Hz`.

Explore current C++ and plugin roles on [Audio Software Jobs](/jobs/audio-software-engineering).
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
## Why one resume cannot fit every audio employer

The audio industry splits into distinct engineering cultures. A portfolio that excites an AI
audio startup can miss the mark at a transducer manufacturer, and a studio mixing credit list
will not pass a silicon DSP screen. Tailor your narrative to what each tier optimizes for.

| Tier | Employers | Primary bar | Standout signal |
| --- | --- | --- | --- |
| Consumer tech | Apple, Bose, Sonos, Meta | Physics + production scale | Lab-to-factory ownership |
| Pro audio | Harman, Shure, QSC, Meyer | Reliability, standards | HW/FW rigor + live fluency |
| Silicon & IP | Dolby, Cirrus, Qualcomm, ADI | C, fixed-point, codecs | Cycle profiling, bring-up |
| Consulting | Arup, Kirkegaard, Salter | Room physics, modeling | Field data + clear writing |
| Plugins / AI | Ableton, iZotope, ElevenLabs | Real-time C++ / ML | Shipped tools, low latency |

## Consumer hardware giants (Apple, Bose, Sonos, Meta, Google)

Consumer audio teams ship millions of units where a `0.5 dB` unit-to-unit variance, `2 mW` of
extra battery draw, or a `5 ms` ANC phase slip becomes a recall-scale problem.

- **What they test**: Deep fundamentals (acoustics, linear systems, probability, C/C++, Python
  or MATLAB), plus cross-functional reasoning across mechanical enclosures, microphones,
  antennas, and DSP.
- **Measurement-first mindset**: Be ready to explain how you design a repeatable experiment,
  isolate measurement error, and bridge objective plots (FR, THD, coherence, SNR) with
  controlled perceptual tests (MUSHRA, ABX).
- **Production constraints**: Show awareness of manufacturing tolerances, temperature drift,
  factory end-of-line calibration, and power/thermal limits.

## Pro audio and transducer leaders (Harman, Shure, Sennheiser, QSC)

Pro audio companies build tools that fail publicly if a single firmware bug hits during a live
broadcast or arena tour.

- **What they test**: Practical analog/digital hardware fluency, RF or networking standards
  (AES67, Dante, SMPTE ST 2110), loudspeaker/microphone engineering, and defensive embedded
  software design.
- **Domain empathy**: Hiring managers love candidates who actually mix shows, measure rigs, or
  record with the gear—provided you back that intuition with disciplined engineering rather
  than folklore.

## Silicon, codec, and IP companies (Dolby, Cirrus Logic, Qualcomm, ADI)

These teams own the foundational layers inside phones, cars, hearing aids, and cinema decoders.

- **What they test**: Bare-metal C, fixed-point scaling, DSP architectures (Cadence HiFi,
  Qualcomm Hexagon, SHARC, ARM Cortex-M/NEON), memory/SRAM budgets, codec psychoacoustics
  (AAC, Opus, LC3, AC-4, Atmos), and bit-exact verification.
- **How to stand out**: Profile an algorithm's cycle count and memory footprint, show fixed-point
  SNR measurements against a double-precision reference, or demonstrate STM32/ESP32/Teensy I2S
  DMA firmware with clean interrupt handling.

## Acoustic consultancies (Arup, Kirkegaard, Threshold, Salter)

Consultancies design concert halls, recording studios, offices, transit hubs, and environmental
noise mitigation.

- **What they test**: Architectural acoustics (RT60, NC/RC curves, STC/IIC, HVAC duct noise
  breakout), simulation tools (ODEON, EASE, CadnaA, Insul, COMSOL), and standards literacy
  (ISO 3382, ASTM E336, ANSI S12.60).
- **Communication counts heavily**: Half the job is explaining acoustic trade-offs to architects
  and building owners who do not read waterfall plots. Clear, concise writing samples carry
  major weight.

## DAW/plugin makers and AI audio startups

### DAW and plugin companies (Ableton, Native Instruments, iZotope, Avid)

Expect rigorous C++ interviews, real-time safety scrutiny, and strong opinions on musical UX.
Shipping a polished, bug-free open-source plugin with clean UI responsiveness and CPU profiling
beats five half-finished experiments.

### AI and neural audio companies (ElevenLabs, Suno, Krisp, Descript)

These teams sit at the intersection of PyTorch/JAX research and real-time audio engineering:

- **What they test**: Speech/music representations (STFT, mel spectrograms, neural audio codecs
  like EnCodec/DAC), diffusion or autoregressive architectures, streaming chunk latency, and
  deployment optimization (ONNX Runtime, TensorRT, CoreML, quantization).
- **Evaluation rigor**: Know both objective metrics (PESQ, STOI, ViSQOL, SI-SDR, FAD) and
  where they lie—strong teams pair automated metrics with blind MOS/MUSHRA listening tests.

## How to research a specific team before applying

- Check the company profile in the [ASoundJob Company Directory](/companies) and read 3 to 5 of
  their open listings—repeated tools and standards reveal their real stack.
- Read their published AES papers, IEEE ICASSP papers, patent filings, or engineering blog
  posts. Referencing a concrete paper or product architecture in your cover note or interview
  signals genuine preparation.
""",
    ),
    ResourceSeed(
        slug="audio-engineering-portfolio-prep",
        title="Audio Engineering Portfolio & Demo Reel Preparation",
        summary=(
            "What hiring managers actually look for in 2-3 minutes: track-specific "
            "artifacts, GitHub READMEs, measurement plots, and reels that convert."
        ),
        category="career-guide",
        sort_order=7,
        body="""\
## How hiring managers actually review portfolios

Before a phone screen, an engineering manager or lead usually spends **two to three minutes**
scanning your link. They are not looking for volume—they are checking whether you can define
an engineering problem, build something that works, measure it honestly, and explain the
trade-offs clearly.

Two to three focused, deeply documented projects outperform a cluttered page of fifteen class
assignments every time.

## What to show by discipline

| Discipline | Highest-signal artifacts | Skip or trim |
| --- | --- | --- |
| DSP / SW | 2-3 CMake/JUCE repos, audio clips, CPU & FR plots | Unbuilt scripts, bare notebooks |
| Hardware | Schematics, PCB, SPICE/FEM, APx/Klippel/REW plots | Breadboard photos without data |
| Acoustics | Anonymized reports, IR/RT60/STI, model vs actual | Unlabeled maps, no conclusions |
| Game audio | 60-90s reel + 2-min Wwise/FMOD walkthrough | Slow intros, unmixed footage |
| Live / Studio | Exact-role credits, stage plots, input lists | Vague "live events" bullets |

### DSP and audio software

- **Make it reproducible**: Include a clean `CMakeLists.txt` (or clear build steps), unit tests
  verifying filter responses or lock-free ring buffers, and a prebuilt binary or short web/audio
  demo so a busy reviewer does not have to compile JUCE just to hear your work.
- **Prove real-time competence**: Explicitly document thread boundaries, buffer allocation
  strategy, parameter smoothing, and measured CPU usage (e.g., `0.8%` single core at `48 kHz`,
  `64` samples).
- **Show plots, not just screenshots**: Overlay measured frequency/phase response against the
  theoretical target, or plot harmonic distortion and aliasing before and after oversampling.

### Hardware, electroacoustics, and embedded

- Always state **measurement conditions** on every graph: microphone model, distance (`1 m` vs
  near-field), drive voltage (`2.83 Vrms`), smoothing (`1/12` octave), and time-gate window. A
  pretty curve with unlabeled axes raises red flags immediately.
- Include one **failure-and-iteration story**: a resonant enclosure peak, PCB ground-loop hum,
  or I2S clock jitter bug you diagnosed with an oscilloscope and fixed in rev B.

### Acoustics and consulting

- Show a full loop from **modeling to measurement**: predicted `RT60` or transmission loss vs
  field measurement, plus a two-sentence explanation of why they diverged (flanking path,
  unmodeled furniture, edge diffraction).
- Redact client names and sensitive floor plans if derived from an internship or consulting
  engagement.

### Game audio and sound design

- **Lead with your best 15 seconds**: Skip animated logos and title cards. Put your strongest
  clip first, keep total runtime to **60-90 seconds**, and display crisp captions naming
  exactly what you created (sound design, Foley, mixing, Wwise integration).
- **Add an implementation walkthrough**: Studios hire technical sound designers who understand
  RTPCs, voice limits, memory banks, attenuation curves, occlusion, and mix snapshots—not just
  cool synth patches.

### Live sound and studio production

- Be ruthlessly specific about your credit: **FOH Engineer**, **Monitor Engineer**, **A2 / RF
  Tech**, **System Tech**, or **Assistant Engineer**. Inflated credits get exposed fast in a
  small industry.
- Include clean technical documentation samples: an Advance packet, patch list, RF coordination
  sheet, or stage plot built in Vectorworks/Omnigraffle.

## Anatomy of a high-signal project write-up

Structure every featured project page or GitHub README around five concise blocks:

1. **Problem & constraints**: What you built and the target latency, CPU, SPL, or cost budget.
2. **Architecture**: One clean block diagram showing signal flow and control/thread boundaries.
3. **Key engineering decisions**: Why you picked a TPT SVF over a DF1 biquad, or a vented box
   over a sealed box—and what you gave up.
4. **Verification & measurements**: Plots, test vectors, listening A/B clips, or profiling numbers.
5. **What you would change in v2**: Honest critique shows senior-level engineering judgment.

## Mistakes to cut immediately

- **Broken links or private repos** on your resume PDF—test every URL in an incognito browser.
- **Stock tutorial clones** presented as original work (for example, an unmodified JUCE gain
  slider tutorial). If you started from a tutorial, build a genuinely novel feature and measure
  it.
- **Uncredited team projects**: Always specify *your* exact contribution in group capstone
  projects.
- **Missing contact/code links**: Put your GitHub, LinkedIn, and email cleanly at the top of
  your portfolio page with zero clutter.

Want peer feedback before applying? Share a project write-up in the Young Audio Professionals
Discord linked on the [About page](/about).
""",
    ),
    ResourceSeed(
        slug="salary-negotiation-audio-engineers",
        title="Salary Negotiation & Career Paths in Audio",
        summary=(
            "Realistic US compensation bands across consumer tech, pro audio, acoustics, "
            "and live sound—plus career ladders and practical negotiation scripts."
        ),
        category="career-guide",
        sort_order=8,
        body="""\
## Why "Audio Engineer" spans a 4x pay gap

Two engineers with identical titles can sit in completely different compensation markets.
Audio pay follows the **business model of the employer**, not just how hard the work is:

- **Consumer tech & AI startups** price talent against mainstream software and hardware
  engineering bands, adding significant equity (RSUs or options) and annual bonuses.
- **Silicon & IP licensing** pay strong base salaries plus performance bonuses and steady RSU
  grants, with high long-term stability.
- **Pro audio manufacturers & game studios** generally pay moderate-to-strong bases with
  smaller bonuses, trading peak cash for deep domain culture and lower burnout than big tech.
- **Acoustics consultancies** follow architecture/engineering (AEC) consulting ladders: solid
  base pay, billable-hour tracking, and meaningful bonuses once you become an associate or
  principal who wins projects.
- **Live sound & studio engineering** rely heavily on day rates, tour retainers, overtime, and
  gear rentals rather than W-2 salaries.

## Reference US compensation bands

Ranges below reflect typical **US total annual compensation** (base + bonus + annualized
equity) for full-time roles. Bay Area, Seattle, and New York sit near the top of each band;
Nashville, Austin, Boston, and Midwest hubs typically sit `10-25%` lower; UK and EU cash bands
are generally `25-40%` lower with stronger statutory leave and healthcare.

| Sector | Intern (hourly) | Entry (0-2 yrs) | Mid (3-6 yrs) | Senior / Staff (7+ yrs) |
| --- | --- | --- | --- | --- |
| Consumer tech (DSP / SW / Acoustics) | `$35-60/hr` | `$125k-185k` | `$175k-260k` | `$250k-420k+` |
| Silicon & codec / IP | `$30-$50/hr` | `$105k-$145k` | `$140k-$200k` | `$195k-$300k+` |
| Pro audio hardware & DSP | `$22-$38/hr` | `$80k-$115k` | `$105k-$150k` | `$145k-$215k` |
| Audio plugins & DAW software | `$25-$42/hr` | `$85k-$125k` | `$115k-$165k` | `$155k-$235k` |
| Acoustics consulting | `$20-$32/hr` | `$70k-$92k` | `$90k-$125k` | `$125k-$190k+` |
| Game audio (sound / tech audio) | `$22-$38/hr` | `$70k-$105k` | `$95k-$140k` | `$135k-$210k` |
| Live sound / AV (W-2 staff) | `$18-$28/hr` | `$55k-$80k` | `$75k-$110k` | `$105k-$155k` |

Check live postings with disclosed pay bands using the minimum salary slider on the
[ASoundJob job board](/jobs).

## Career ladders and freelance math

### Full-time tracks

- **Individual Contributor (IC)**: Intern -> Junior -> Engineer -> Senior -> Staff ->
  Principal/Fellow. Senior means owning ambiguous features end to end; Staff means setting
  technical architecture across multiple teams or product generations.
- **Engineering Management**: Tech Lead -> Engineering Manager -> Director. Management is a
  career change, not a mandatory promotion—many audio Staff/Principal engineers out-earn
  first-line managers.

### Freelance live & studio day-rate reality

Independent engineers often underprice because they compare a day rate directly to a W-2
salary divided by 260 working days. Account for real overhead:

- **Utilization**: `140-180` billable days per year is healthy; the rest goes to quoting,
  invoicing, gear maintenance, and slow seasons.
- **Self-employment taxes & benefits**: Budget `25-35%` above equivalent W-2 hourly rate to
  cover employer payroll tax, health insurance, retirement, and liability insurance.
- **Day length & gear**: Quote a clear `10`-hour day rate with `1.5x` overtime past 10 hours
  and `2x` past 12, and line-item your own console, RF rack, or microphone package separately
  instead of bundling it for free.

## Practical negotiation playbook

Negotiation is expected for full-time engineering offers. Done calmly, it almost never puts an
offer at risk.

1. **Delay anchoring until you know the role scope**: When asked for salary expectations early,
   ask for the posted pay range for the level first. Many US states legally require employers
   to share it.
2. **Evaluate total compensation, not just base**: Compare base salary, target bonus (and
   historical payout percentage), equity vesting schedule (`4`-year vest, `1`-year cliff, public
   RSUs vs illiquid startup options), `401(k)` match, sign-on bonus, and relocation.
3. **Counter with data and scope, never personal expenses**: Employers pay for market value and
   impact, not rent or student loans.
4. **Always get the full offer in writing** and ask for 3 to 5 business days to review before
   responding.

### Example counter-offer framing

> "Thank you—I am genuinely excited about joining the transducer team and working on the next
> generation of active monitors. Looking at the scope of owning both acoustic prototyping and
> DSP tuning, along with current market ranges for this level, I was hoping to land closer to
> `$138,000` base (or bridge the gap with a `$15,000` sign-on bonus). Is there flexibility to
> get closer to that number?"

### What to negotiate when base salary is rigid

Smaller pro audio shops and consultancies often have tight base bands. Ask for:

- A **sign-on bonus** (comes from a different budget bucket and bridges lost bonuses or moving).
- An **early 6-month compensation review** tied to written milestones.
- **Title alignment** (e.g., Engineer II vs I) so future merit cycles start from a higher band.
- **Professional development budget** (AES/ASA membership, conference travel, JUCE/ADC passes,
  or home lab/monitoring equipment stipend).
- **Hybrid or remote flexibility** and extra PTO.

## Offer red flags vs green flags

- **Red flags**: Pressuring you with an exploding 24-hour deadline, refusing to share startup
  option strike price and total diluted share count, or vague verbal promises of "we'll bump
  you after three months" with nothing written.
- **Green flags**: Transparent leveling criteria, written pay band, candid discussion of
  on-call or travel percentage, and a hiring manager who encourages you to talk to a future
  peer before signing.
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
