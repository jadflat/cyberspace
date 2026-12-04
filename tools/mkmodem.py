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


# 1. dial tone, then the number dialing as quick soft ticks (no touch tones)
add(T_DIAL, tone(350, 440))
for d in NUMBER:
    add(.04, tone(1150))
    hush(.14)
# 2. ringback: one 440+480 burst, then the wait
add(1.6, tone(440, 480))
hush(T_PICKUP - T_RING - 1.6)
# 3. pickup click, then the ANSam answer tone (2100 Hz, 15 Hz amplitude shimmer,
#    180-degree phase flip every 450 ms - the flips are the faint clicks), one V.8bis burst
def ansam(t):
    a = 1.0 + 0.2 * math.sin(2 * math.pi * 15 * t)      # V.8: "I speak V.8"
    return a * math.sin(2 * math.pi * 2100 * t + math.pi * int(t / .45))
add(.02, lambda t: math.exp(-t * 250) * (rnd.uniform(-1, 1)))
add(1.3, ansam)
hush(.18)

def fsk_burst(sec):
    """V.8bis sounds like 300-baud FSK: random bits as 980/1180 Hz, phase kept."""
    bit = 1 / 300
    def fn(t, ph=[0.0]):
        f = 980 if int(t / bit) % 2 else 1180
        ph[0] += 2 * math.pi * f / RATE
        return math.sin(ph[0])
    add(sec, fn)

fsk_burst(T_SCRAMBLE - T_PICKUP - .02 - 1.3 - .18)
# 4. four more V.8bis bursts, then the scrambled-data snowstorm dipping lower, then quiet
s = T_SCRAMBLE
for _ in range(4):
    fsk_burst(.35)
    hush(.25)
s += 2.4
noise(1.7, lp=.25)                                      # the blizzard
s += 1.7
noise(.4, lp=.12)                                       # shifts to a lower pitch
s += .4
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
