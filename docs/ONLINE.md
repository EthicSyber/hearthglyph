# Playing on two computers

Ember Duel, any game made with the fighter template and your own games can be played by two people, each at
their own computer. One **hosts** and the other **joins**. There's no server in between and nothing to sign up
for: the two computers talk straight to each other. This page is about getting them to reach each other, first
at home and then across the internet.

## On the same network

Both computers on the same Wi-Fi or cable network need nothing set up.

1. The host runs `hearthglyph duel --host`, or chooses **Play online** in the game and then **Host a fight**. The
   screen shows an address, such as `192.168.1.20`, and a key, such as `k7mq-2xwd-p4tn-9hvc`.
2. The other player runs `hearthglyph duel --join 192.168.1.20 --key k7mq-2xwd-p4tn-9hvc`, or types
   both into **Join a fight**.

Both need the same version of hearthglyph (`hearthglyph --version`). To try it on one computer, use two terminal
windows.

## Across the internet

At home your router stands between your computer and the internet. It lets answers in to what you asked for,
and drops everything else, including someone trying to join your game. The host has to tell their router where to
send it. **Only the host does this**: whoever joins needs nothing.

You need the login for your router, which is often on a sticker underneath it. Only do this on a router
that's yours, or with the leave of whoever it belongs to.

1. **Find your computer's address at home.** It's the one the host's screen shows, such as `192.168.1.20`.
2. **Open the router's page.** Its address is usually called the *router* or *gateway* in your computer's network
   settings (on a Mac: System Settings → Network → your connection → Details → TCP/IP). Type it into a
   browser. Some routers use an app on your phone instead.
3. **Add a rule.** Look for *port forwarding*, sometimes under *NAT*, *virtual servers*, *gaming* or
   *advanced*:

   | the router asks for | give it |
   |---|---|
   | protocol | **UDP** |
   | outside (external, public) port | `7341` |
   | inside (internal, private) port | `7341` |
   | inside address, or device | your computer's, from step 1 |

4. **Find your public address.** The router's status page has it, as its *WAN* or *internet* address. That's the
   one to give the other player, with the key. Tell only the person you're playing: say it, or send it privately.
5. **Host as before.** The other player joins at your public address:
   `hearthglyph duel --join 203.0.113.7 --key ...`.

The address on the host's screen is still the one at home, so the other player has to swap it for the public one.
Trying the public address from inside your own network often fails even when the rule is right, as many routers
don't turn a connection back on itself. Ask the other player to try, or use a phone's hotspot.

**Turn the rule off when you've finished playing.** While nobody's hosting, nothing listens on the port, so the rule
leads nowhere, but there's no reason to leave it there.

To use another port, give it to both: `hearthglyph duel --host --port 9000` needs a rule for 9000, and the
other player joins `203.0.113.7:9000`.

## When it doesn't work

| what you see | what to look at |
|---|---|
| `nobody is listening at…` | the address is a computer, but no game is being hosted on that port. Is the host still waiting, and is the port the same? |
| `no answer from… (is the key right?)` | nothing came back. The key is mistyped, the address is wrong, or a router or firewall on the way dropped it |
| `Port 7341 is busy, so it's on…` | something else on the host's computer has the port, perhaps another game still open. Close it, or use the port it shows, in the rule too |
| `…update both` | the two versions of hearthglyph differ: `pip install --upgrade hearthglyph` |
| it joined, then `nothing from… for 10 seconds` | the connection dropped, or a computer went to sleep |

**The host's firewall.** Computers have a firewall of their own as well.

- *macOS*: if its firewall is on, it asks whether to accept incoming connections, for Python, the first time you host:
  choose Allow. To change it later: System Settings → Network → Firewall → Options. If you use a terminal
  program other than Terminal, macOS may also ask whether it can find devices on your local network. That's in
  System Settings → Privacy & Security → Local Network.
- *Windows*: it asks the first time too. Allow Python on private networks.
- *Linux*: if you've set up a firewall, let UDP 7341 in.

**The home address changed.** A router can give your computer a different address another day, and the rule
then points at nothing. Look for *DHCP reservation* or *static address* in the router's settings to keep
it the same.

**Your internet provider shares one address between homes.** Compare the router's WAN address with the one a "what's my
IP" website shows. If they differ, or the router's starts with `100.64` to `100.127`, `10.`,
`192.168.` or `172.16` to `172.31`, there's another router in front of yours. It may be your provider's, common on
mobile internet, or a second box at home. A rule on yours isn't enough then. Let the other player host instead, or
ask your provider for a public address. A private network (VPN) that joins the two computers works too:
the host gives the address it has on that network, and no rule is needed.

## Is it safe?

- The rule lets anyone on the internet send packets to that one port on that one computer, and only the game reads
  them. It signs every packet with the key and ignores the rest, so a stranger without the key gets nothing back and
  can't join. The key is a new one each time you host, and it's never sent.
- Nothing is encrypted. Someone on the way could read which buttons you're pressing and your player names. They
  couldn't change them.
- The other player learns your public address, as with anything two computers do directly. Play with people you know.
- A fighter or stage they send is data. Every value in it is checked, and none of it is run.

[The engine's guide](ENGINE.md#two-players-two-computers-rollback) says how the link works, if you want the
details.

## Card games

Card games online (`hearthglyph hearts --host`, then `hearthglyph join ADDRESS`) work the same way with one
difference: they use **TCP** port 7341, so the router's rule has to say TCP. They have no key: anyone who can reach
the port can sit down while the table is waiting for players. Turn that rule off as soon as you've finished.

## Your own games

[Tutorial 28](tutorials/28-volley.md) makes a small game for two computers, and
`hearthglyph new my-game --template fighter` starts a fighting game that already has it.
