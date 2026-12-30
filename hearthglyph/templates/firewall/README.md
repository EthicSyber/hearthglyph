# __TITLE__

Firewall rules, written once for Windows, macOS and Linux. Made with [hearthglyph](https://github.com/EthicSyber/hearthglyph).

[home.rules](home.rules) has the rules, and in its comments the connections to try on them. Change the addresses to yours first.

```sh
pip install -r requirements.txt
hearthglyph ruleedit home.rules             # write them, tried as you type
hearthglyph firewall home.rules --tries     # try them all, for each system
pytest                                      # the same, as tests
```

None of that touches a firewall. When the tries come out right, see what would change on this computer, and then put the rules in place. They
go back by themselves after a minute, unless you say to keep them:

```sh
sudo "$(which hearthglyph)" firewall home.rules --changes
sudo "$(which hearthglyph)" firewall home.rules --apply
```

On Windows, leave out `sudo "$(which hearthglyph)"`, write `hearthglyph`, and use a terminal opened with "Run as administrator".

What a rule can say is at the top of `hearthglyph.bench.rulefile` (`python -m pydoc hearthglyph.bench.rulefile`), and what a try can say at the
top of `hearthglyph.bench.ruletry`.
