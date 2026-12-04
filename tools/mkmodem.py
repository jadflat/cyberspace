"""Synthesises the dial-up handshake the intro plays: python tools/mkmodem.py [modem.wav]
Stdlib only (wave/math/random, no numpy) so it can also run on the device. Mono 16-bit
22050 Hz, gain 0.4, about 13 s. The phase times must stay in step with PHASES in intro.py."""
import math, random, struct, sys, wave

RATE = 22050
GAIN = 0.4
NUMBER = "0852793112"                                  # 0852 79 31 12, the fake call
# phase times (s): dial tone | touch-tones | ringback | pickup + answer tone | screech | blips
T_DIAL, T_RING, T_PICKUP, T_SCRAMBLE, T_BLIPS, TOTAL = 1.0, 2.8, 5.2, 7.7, 12.2, 13.0
DTMF = {"1": (697, 1209), "2": (697, 1336), "3": (697, 1477), "4": (770, 1209),
        "5": (770, 1336), "6": (770, 1477), "7": (852, 1209), "8": (852, 1336),
        "9": (852, 1477), "0": (941, 1336)}
buf = []
rnd = random.Random(7)


def add(sec, fn, fade=.008):
    """One phase, faded at both ends so no block edge clicks."""
    n, f = round(sec * RATE), max(1, round(fade * RATE))
    for i in range(n):
        g = min(1.0, i / f, (n - 1 - i) / f)
        buf.append(GAIN * g * fn(i / RATE))


def tone(*freqs):
    return lambda t: sum(math.sin(2 * math.pi * f * t) for f in freqs) / len(freqs)


def sweep(sec, f0, f1):
    k = (f1 - f0) / sec / 2                             # instantaneous f = f0 + 2kt
    return lambda t: math.sin(2 * math.pi * (f0 * t + k * t * t))


def hush(sec):
    add(sec, lambda t: 0.0)


def noise(sec, lp=.25):
    """Roughly band-limited static: one-pole lowpass over white noise."""
    def fn(_t, v=[0.0]):
        v[0] += (rnd.uniform(-1, 1) - v[0]) * lp
        return v[0] * 2.2                               # the lowpass thins it: bring it back up
    add(sec, fn)


# 1. dial tone, then the touch-tones dial the number
add(T_DIAL, tone(350, 440))
for d in NUMBER:
    add(.12, tone(*DTMF[d]))
    hush(.06)
# 2. ringback: one 440+480 burst, then the wait
add(1.6, tone(440, 480))
hush(T_PICKUP - T_RING - 1.6)
# 3. pickup click, then the V.8 answer tone: 2100 Hz, 180-degree phase flip every 450 ms
add(.02, lambda t: math.exp(-t * 250) * (rnd.uniform(-1, 1)))
add(T_SCRAMBLE - T_PICKUP - .02,
    lambda t: math.sin(2 * math.pi * 2100 * t + math.pi * int(t / .45)))
# 4. the scrambled handshake: chirps, band pings, a burst of data-shaped noise, the screech pair
s = T_SCRAMBLE
for f0, f1 in ((1200, 2250), (2250, 1200), (1200, 1800), (1800, 1200)):
    add(.4, sweep(.4, f0, f1))                          # 1.6 s of sweeps
s += 1.6
for f in (1800, 2250, 1500, 2000, 1200):                # five short band pings
    add(.08, tone(f))
    hush(.02)
s += .5
noise(.6)                                               # shaped like data
s += .6
add(.9, sweep(.9, 2400, 700))                           # the descending/ascending screech pair
add(.9, sweep(.9, 700, 2400))
# 5. the connected beep: two clean blips, then silence
add(.08, tone(1250))
hush(.1)
add(.08, tone(1250))
hush(TOTAL - T_BLIPS - .26)

clamped = (max(-32767, min(32767, round(x * 32767))) for x in buf)
with wave.open(sys.argv[1] if len(sys.argv) > 1 else "modem.wav", "wb") as w:
    w.setnchannels(1)
    w.setsampwidth(2)
    w.setframerate(RATE)
    w.writeframes(b"".join(struct.pack("<h", x) for x in clamped))
peak = max(abs(x) for x in buf)
print("%.2f s, peak %.2f, %s" % (len(buf) / RATE, peak, sys.argv[1] if len(sys.argv) > 1 else "modem.wav"))
