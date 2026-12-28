# 29. Reading your own network

**You'll build** a watch over a greenhouse. Its sensors send their readings across the network in a small protocol of
their own. The program shows each bench's temperature as the readings pass, and points out anything else that's worth
a look, on a pretend night when two things go wrong. Along the way, you use:
- `build` and `write_pcap`, to make packets to try things on;
- a protocol described as data, and `read_protocol`;
- `Summarizer`, which sums packets up as they come: messages, flows and findings;
- `Capturer`, to do the same with your own network, live;
- filters that look inside messages, on the command line.

The finished program is [`examples/t29_greenhouse.py`](../../examples/t29_greenhouse.py).

```sh
python examples/t29_greenhouse.py                    # a pretend night, played quickly
python examples/t29_greenhouse.py --save night.pcap  # the same night as a file, and greenhouse.json beside it
python examples/t29_greenhouse.py night.pcap         # any capture file
```

![A night in the greenhouse: the tomatoes' heater fails, then something scans the hub](../images/greenhouse.gif)

Only watch networks that are yours, or that you've been asked to look after. Nothing here sends anything: it listens.

## What a sensor says

A reading is a few bytes in a UDP packet. This is one from the tomatoes, at 16.5 degrees:

```
47 48  01  08  74 6f 6d 61 74 6f 65 73  00 a5  40  50
G  H   │   │   t  o  m  a  t  o  e  s   16.5   │   battery, 80 %
       │   how long the name is                damp, 64 %
       1: a reading (2: the battery is low)
```

You could take that apart with `struct`, and then write the checks for a packet that ends early, a name that's too long
and a stranger's packet on the same port. Or you can say what it looks like, and have all that done.

## The protocol as data

```python
DESCRIPTION = {
    "name": "greenhouse",
    "title": "Greenhouse",
    "on": "udp port 4211",
    "fields": [
        {"name": "magic", "type": "text", "length": 2, "expect": "GH"},
        {"name": "kind", "type": "u8", "names": {"1": "reading", "2": "battery low"}},
        {"name": "sensor", "type": "text", "length": "u8"},
        {"name": "heat", "type": "i16", "scale": 0.1, "unit": "°C", "when": "kind == 1"},
        {"name": "damp", "type": "u8", "unit": "%", "when": "kind == 1"},
        {"name": "battery", "type": "u8", "unit": "%"},
    ],
    "info": "{sensor} {kind} {heat} {damp}",
}
GREENHOUSE = read_protocol(DESCRIPTION)
```

The fields are in the order they arrive:

- `on` is a filter: which packets to try. `expect` settles it, since a packet that doesn't begin `GH` isn't one of these.
- `"length": "u8"` says a byte comes first with the length in it. It could also be a number, or a sum such as `"size - 4"`.
- `when` leaves a field out: a low battery's message has no temperature.
- `names` says what numbers mean, `scale` turns 165 into 16.5, and `info` is the whole message on one line.

Try it on some bytes before going near a network:

```python
>>> m = GREENHOUSE.read(message("tomatoes", 16.5, 64, 80))[0]
>>> m.info
'tomatoes reading 16.5 °C 64 %'
>>> m.get("heat")
16.5
>>> print("\n".join(m.lines()))
```

If you make a mistake in a description, the error names the field: `field 4 (heat): 'i61' isn't a type (did you mean 'i64'?)`.
All that a description can say is under `Protocol` in the [API reference](../API.md). It's only data, so
one from somebody else can't run anything.

## A pretend night

You don't want to wait for a heater to fail to find out if your program notices. `night` makes the packets instead.
`build` makes one, with its addresses, ports and checksums right:

```python
def send(t: float, *args, **kw) -> None:
    frame = build(*args, **kw)
    out.append(Packet(t, frame, 1, len(frame)))

send(when, address, HUB, "udp", 50000 + n, 4211, message(sensor, heat, damp, battery))
```

Each sensor reports every five minutes for nine hours. Three hours after midnight the tomatoes' heater stops, the ferns'
battery runs down, and at ten past three a device nobody knows tries seventy ports on the hub. Randomness comes from a
seed, so every run is the same night, and a test can say exactly what should be found.

## Summing it up

A `Summarizer` takes packets one at a time and keeps the sums. Give it your protocol, and its messages are decoded
along with the ones hearthglyph knows already:

```python
summary = Summarizer(protocols=[GREENHOUSE])
summary.add(packet)
summary.cap.messages      # every message so far: when, from where, to where, and the message
summary.findings()        # what's worth a look so far, the most serious first
```

The scene plays the night at nine hundred times its real speed. Each tick, it adds the packets whose time has come,
then hears the messages it hasn't heard yet:

```python
def update(self, dt: float) -> None:
    self.now += dt * self.speed
    while self.played < len(self.waiting) and self.waiting[self.played].t <= self.now:
        self.summary.add(self.waiting[self.played])
        self.played += 1
    heard = self.summary.cap.messages
    for h in heard[self.seen:]:
        self.hear(h)
    self.seen = len(heard)
```

`hear` takes what it needs out of a message by name, and skips any that didn't fit the description:

```python
def hear(self, h) -> None:
    m = h.message
    if m.protocol.name != "greenhouse" or m.problem:
        return
    bench = self.benches.setdefault(m.get("sensor"), {"heat": [], "damp": 0})
    ...
```

## What's worth a look

The findings come for free. On this night there are four:

- **✖ 192.168.1.66 tried 70 ports on 192.168.1.2.** A port scan. It says which ports were open, and the next thing to do
  is find out what 192.168.1.66 is.
- **· 192.168.1.31 contacts 192.168.1.2:4211 every 5 minutes**, and two more like it. Unwanted software calls home on the
  clock like this. So does a sensor. These are ours, and that's the lesson: a finding is a reason to look, not a verdict.
  Press down, and each one says what it could mean, innocent reasons included.

Going over everything takes a moment on a busy network, so the scene asks once a second and not on every tick.

## Your own network

`--live` changes one thing. A `Capturer` fills a summary of its own on another thread, and the same scene watches it,
with no packets waiting to be played:

```python
if args.live:
    return Watch(Capturer(args.live, protocols=[GREENHOUSE]).start().summary)
```

Capturing needs `sudo` on macOS and Linux, and [Npcap](https://npcap.com) on Windows. `hearthglyph pcap --interfaces` lists
the names to use.

## The same, without a program

`--save` writes the night to `night.pcap`, and the description to `greenhouse.json`. With those two files, the packet
workbench does most of this by itself:

```sh
hearthglyph pcap night.pcap --protocol greenhouse.json                                       # the Messages and Findings tabs
hearthglyph pcap night.pcap --protocol greenhouse.json --messages --filter "greenhouse.heat < 5"
```

The second prints every reading from the cold bench, and nothing else. While the screen is open, change `greenhouse.json`
and press `ctrl+r` to read both again. That's the quickest way to work out a protocol you're guessing at.

## Testing it

The night is made up, so a test can play all of it in a moment and check what the screen knows at the end:

```python
def test_the_night():
    scene = greenhouse.main([])
    app = App(scene, headless=(110, 30))
    for _ in range(40 * 10):
        app.update(1 / 10)
    assert scene.benches["tomatoes"]["heat"][-1] < greenhouse.FROST
    assert scene.findings[0].kind == "port-scan"
```

## Ideas to try

- Ring the bell or send a notification when a bench is under `FROST`.
- Stop pointing out the sensors: leave out findings of kind `on-the-clock` that go to the hub.
- Say when a sensor goes quiet: compare its last `t` with the time now.
- Describe something you have at home. `hearthglyph new my-protocol --template protocol` starts one with a sample and tests,
  and `hearthglyph pcap --protocols` says where the built-in descriptions are, to learn from.
