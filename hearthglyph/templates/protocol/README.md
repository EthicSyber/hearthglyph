# __TITLE__

A network protocol described in [protocol.json](protocol.json), so captures show its messages decoded. Made with
[hearthglyph](https://github.com/EthicSyber/hearthglyph).

```sh
pip install -r requirements.txt
python sample.py                                                 # makes sample.pcap
hearthglyph pcap sample.pcap --protocol protocol.json            # look at it: the Messages tab
hearthglyph pcap sample.pcap --protocol protocol.json --messages # or print every field
pytest                                                           # the tests
```

Leave the capture open while you change `protocol.json`, and press `ctrl+r` to read both again. When it's right,
decode the real thing as it happens (this needs `sudo` on macOS and Linux):

```sh
hearthglyph pcap --capture en0 --protocol protocol.json --filter "station.value > 100"
```

What a description can say is at the top of `hearthglyph.bench.dissect` (`python -m pydoc hearthglyph.bench.dissect`).
The ones that come with hearthglyph are good examples: `hearthglyph pcap --protocols` says where they are.
