# Changelog

All notable changes are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[semantic versioning](https://semver.org).

## [Unreleased]

## [0.26.0] - 2027-01-02

Detection and response, the fifth release of the security track and the last of its first plan. `hearthglyph detect` tries rules on your logs, its own, Sigma's published ones and
yours, and watches with them as logs are gathered. What they find becomes alerts to look at, with what to check, what could be done and who stands out, and cases to keep what
belongs together. It proposes, and you decide: nothing is done about an alert by itself.

### Added
- `hearthglyph detect FILE ...` tries detection rules on logs of any kind, and says which found something, in which events, and
  what in each one the rule was looking for. The rules are Sigma's, the open format most published ones are written in: every condition and
  modifier but `expand`. It takes files, folders, this computer's own log or the store (`--stored`), and prints text, JSON or CSV, or
  opens a screen. A rule that can't be used, or had no event of its kind to look at, is counted, and `--unused` says why. In Python it's
  `hearthglyph.bench.sigma` (`read_rules`, `SigmaRule`) and `hearthglyph.bench.detect` (`detect_logs`, `Detector`).
- Rules of your own for anything `hearthglyph logs` reads: `product: hearthglyph` gives a rule the usual fields (`what`, `user`, `address`).
- `hearthglyph detect --coverage` says how many of the rules can work on each computer the logs are from, by what they look at, and what to turn on for the
  rest: how many rules each thing would help, its commands, the ones that undo them, and what to know first. Nothing is turned on for you. `c` on the screen
  shows the same, and in Python it's `Detections.coverage`.
- Rules to start with: `hearthglyph detect` without `--rules` uses 23 of hearthglyph's own, about what matters on any computer and needs nothing turned on.
  `--update` fetches Sigma's published rules, over a thousand, and they're used too from then on (`--rule-set` for the larger sets, and `u` on the screen).
  `--rules` takes a .zip as well. In Python it's `hearthglyph.bench.rulesets`: `load_rules`, `fetch_rules`.
- Rules over several events, which Sigma calls correlations: so many within a time, many different values, values that come to so much, several things in any order, or one
  thing and then another. They can go by each other, so "ten failed sign-ins, then one that worked" is two of them. What's found is shown with what was counted and the events
  behind it, and something that goes on is one find, not one for each event. Five of hearthglyph's own rules are such: many failures from an address or for an
  account, many names tried, and a sign-in that works after all that. In Python: `SigmaCorrelation`, `hearthglyph.bench.correlate`.
- Rules that watch: while `hearthglyph logs --collect` gathers, hearthglyph's own rules and the published ones you've fetched are tried on every event, from every computer that sends here.
  What they find is said at once and kept in the store as alerts, and `hearthglyph detect --alerts` shows them. The same thing again is one alert with a count. After a
  restart the rules go on where they were, with no alert missed or there twice. `--rules` and `--at-least` say which rules, `--no-detect` none. In Python:
  `Collector(rules=())`, `hearthglyph.bench.alerts.Watcher`, `LogStore.alerts`.
- A detection rule editor, `hearthglyph detectedit`: the rule on the left, and on the right what it finds in your own logs while you type, with why. It says how often the rule would go off, and
  warns you if that's too often to be of use. `ctrl+t` writes an exception for what's usual, and `f6` keeps the rule, so that it's used from then on, by a collector that's running too. `w` on any
  event writes a rule that finds it, and `e` on an alert or on what a rule found opens that rule. `hearthglyph detect --keep-rule`, `--kept-rules` and `--forget-rule` do the keeping from the
  command line, and `hearthglyph new --template detect` starts a project with rules, logs and tests. In Python: `hearthglyph.bench.tryrule`, `keep_rules`.
- Tutorial 33, somebody is up: a museum's alarm panel watched through one night, with rules tried on an ordinary week first, advice written beforehand and a case for the morning.
- Notifications: `hearthglyph detect --notify`, or `o` on the alerts screen, sets up how you're told of new alerts while logs are collected: on this computer, or with a message to an ntfy topic, a
  Slack or Discord webhook or a web address of your own. It's off until you do. There are quiet hours and a limit for each hour, and what waits comes together in one message. What's sent
  away is only the rules' names and how many alerts there are, unless you ask for more. In Python: `hearthglyph.bench.notify`.
- Suggested responses: `w` on an alert, or `hearthglyph detect --respond ALERT`, says what to check about it and what could be done, with the names filled in and the commands for the system that the
  alert's computer has. Searches open in the store. Commands are only shown or copied, never run, and a name that could mean something to a shell isn't put in one. There's something for each of
  hearthglyph's own rules, the lists of known bad things and any other alert, and small files of your own add to them or take their place. In Python: `hearthglyph.bench.respond`.
- `hearthglyph firewall --block ADDRESS` blocks an address both ways and leaves everything else as it is, with the same care as `--apply`: it shows the rules, asks, and goes back by itself unless
  you keep it. `--unblock` takes it away. With a rule file's name it's added to that file. A rule file can say `default in leave` for that: what it doesn't name is up to the other rules.
- Lists of known bad addresses, names, links and files. `hearthglyph detect --fetch-list drop` fetches a published one (also `attackers`, `phishing`, and with a free key `malware` and `links`), and
  `--add-list FILE` keeps one of yours: a line each, CSV, JSON, STIX 2 or MISP. What's on them is looked for like any rule, in logs, in the store and as events come, and when something new is on a
  list, the events that were there before are looked through for it. Each find says which list and how old it is. `--known-bad`, or `L` on the alerts screen, shows them, and `--look-up` says which
  lists something is on. In Python: `hearthglyph.bench.knownbad`.
- `hearthglyph detect --risks`, or `r` on the alerts screen, says which computer, account or address stands out. Alerts add up, by how serious they are, and fade with time, so several small things
  about one of them show. In Python: `hearthglyph.bench.risk.risk_scores`.
- Cases: `c` on an alert, on an event or on whoever stands out puts it in a case, with notes of yours, until you know what it was. What's in one is kept even when the store drops its oldest events. It
  saves as a report: a web page, Markdown or JSON. `hearthglyph detect --cases`, `--new-case` and `--case` do the same from the command line. In Python: `hearthglyph.bench.cases`.
- `hearthglyph detect --alerts` opens a screen: the alerts by seriousness, the events behind each, and what happened around them. `d` puts one you've looked at out of sight until
  something's added to it. `n` says that it's normal here: what's like it raises no alert any more, and `N` lists what's normal, with why, and takes it back. `--normal-here`,
  `--normal` and `--not-normal` do that from the command line, and `a` on the detection screen goes to the alerts. In Python: `hearthglyph.bench.alerts_ui`, `LogStore.add_normal`, `set_done`.
- `hearthglyph logs --collect --at-start` has the collector start by itself whenever you sign in, without a window, and again if it stops; with `--forward ADDRESS --at-start`, the
  forwarder. It uses launchd on macOS, systemd on Linux and the Task Scheduler on Windows, shows exactly what it would set up, and asks first. `--at-start` by itself says
  how it's doing, and `--not-at-start` takes it away. It has a log of its own, tries again after trouble, and goes on with the new hearthglyph after an update. In Python:
  `hearthglyph.bench.atstart`.
- Detection is in the opening menu, under Net tools and Security.
- Linux's audit log is read as what happened, not line by line: the records of one event are put together, with their time, what was started and by which
  program, the files, and the other end of a connection. `hearthglyph logs` adds it to this computer's own log where it can read it, and rules for Linux's
  audit log, programs starting, files being made and connections work on it. They work on Sysmon for Linux too.
- On Windows, `hearthglyph logs` and the collector also read the logs of PowerShell, Sysmon, the firewall, AppLocker, scheduled tasks and others that this
  Windows has, and Sysmon's and PowerShell's events say what happened in words.
- `parse_yaml` and `parse_yaml_all` read YAML, the part of it that settings and rule files use. What they don't read is refused with its line,
  never guessed at.
- `Pattern`, a regular expression that can't take for ever, for patterns somebody else wrote.

### Changed
- The message of Windows' event 4688, a program starting, has its command line, where Windows records it.

### Fixed
- On Windows, sending what a command prints to a file could stop it with an error at the first letter that Windows' old encodings don't have, such as
  one in a log. Such letters are now written as `\u2713`.

## [0.25.0] - 2026-12-31

Logs, the fourth release of the security track. `hearthglyph logs` reads logs of any kind into the same fields, from files or as they're
written, on macOS, Linux and Windows. It keeps them in one place that can be searched, counted and charted, gathers them from routers and
your other computers, and reads formats of your own. Everything stays on your computers. The menu that `hearthglyph` opens with is in groups.

### Added
- `hearthglyph logs FILE ...` reads logs of any kind into the same fields: when, how serious, what happened, which computer and
  program, who, and from where. It reads the system logs of Linux and macOS, the systemd journal (`journalctl -o json`), the macOS log
  (`log show`), Windows events saved as XML, the logs of nginx, Apache and IIS, JSON and `key=value`, a program's own log, and the logs of
  firewalls. It works out which each one is, takes several files or a folder, packed ones too, and puts everything in order of time.
  Sign-ins, failed ones, administrator rights, new accounts, services, crashes and blocked connections each have a name to filter by
  (`--filter "what = sign-in-failed"`), and `--since 2h` keeps to a time. A line it can't read is kept as it was written, and counted. In
  Python it's `hearthglyph.bench.logs`: `read_logs`, `LogFile`.
- This computer's own log: `hearthglyph logs` without a file reads the systemd journal, the macOS log or the Windows event logs (System,
  Application, Security and Defender), for the last hour on macOS and the last day elsewhere, or `--since` when you say. macOS writes
  thousands of lines a minute, so only sign-ins, administrator rights and the errors of programs that aren't Apple's are asked for, unless
  `--everything` is given.
- `hearthglyph logs --follow` shows events as they happen, and `--follow` with files shows what's added to them, also after a log is
  started afresh. `f` on the screen does the same. In Python it's `hearthglyph.bench.ownlog`: `read_own_log`, `follow_logs`.
- `hearthglyph logs` opens Windows' own event log files, `.evtx`, on any computer: one copied from a PC can be read on a Mac, without
  Windows. A file copied while Windows was writing to it, cut short or damaged is read as far as it can be, and says so. The commonest events
  have a plain sentence, since Windows' own aren't in the file. In Python, `hearthglyph.bench.evtx.read_evtx` gives each event as XML.
- A store for events: `hearthglyph logs FILE ... --store` adds what's read to one sqlite file on this computer (without a file, this computer's
  own log), and `--stored` shows what's in it, with `--filter`, `--since` and `--until`. An event is there once, however often its log is read.
  The store keeps up to 2 GB until `--limit 90d,2GB` says otherwise; the oldest events go first, and what's deleted is overwritten. Only
  your account can read the file. `--stored --filter ... --remove` deletes the events that fit, and asks first. In Python it's `hearthglyph.bench.logstore`: `LogStore`.
- Search over the whole store, however large: `--filter` finds events without reading the rest, `--by address,user` counts them by any field or
  several together, and `--chart` shows how many there were over time (`--step 1h` for how long a bar is). Both work on files too, and as
  JSON or CSV. `--save-search NAME` keeps a search, `--search NAME` does it again, and `--searches` lists them, with eight that come with
  hearthglyph, such as `failed-sign-ins` and `covered-tracks`. In Python it's `hearthglyph.bench.logsearch`, and `LogStore.count`,
  `count_by` and `over_time`.
- A search screen for the store, `hearthglyph logs --stored`: `/` types a search, a chart shows when it was, with errors in red, and enter on a
  bar zooms in. `=` and `-` keep or leave out a value, `i` counts a column's values beside the events, `backspace` goes back a search, and
  `w` and `o` keep and open searches by name. In Python it's `hearthglyph.bench.logsearch_ui.SearchScene`.
- Enter on an event, from the store or a file, also shows what happened around it on the same computer, or with `h` on every one, and how
  long before or after. In Python it's `LogStore.around`.
- A collector: `hearthglyph logs --collect` keeps adding events to the store until ctrl+c. It gathers this computer's own log, files you name as
  they grow, also when they're put aside and begun again, and with `--syslog`, what routers and other devices send over UDP or TCP. It carries on
  where it left off, so nothing is missed or added twice when it's stopped. Syslog is only taken from private addresses unless `--allow` says
  whose, and one device can't send without end. In Python it's `hearthglyph.bench.collect.Collector`.
- A forwarder: `hearthglyph logs --forward ADDRESS` sends one computer's events to the collector on another, which takes them with `--receive`.
  `--new-key NAME` makes the key that's copied across once, `--list-keys` shows who has one, and `--forget-key NAME` takes it back. What's sent is
  encrypted, and only goes to the collector the key is for. Events wait while it can't be reached, and each arrives once. A filter, `--not-own` and
  files work as with `--collect`. In Python it's `hearthglyph.bench.forward`: `Forwarder`, `new_key`, `keys`, `forget_key`.
- Log formats of your own: a small text file says how a program writes its log, and `hearthglyph logs` reads it into the same fields, and into fields
  of your own. `hearthglyph formatedit` is an editor for them that works out a pattern from a line of the log, shows what each line is read as while you
  type, and says how many fit. `--log-format FILE` reads files with one, `--keep-format FILE` keeps it for the logs it's for, and `--tries` tries it.
  `hearthglyph new --template logs` makes a project with one. In Python it's `hearthglyph.bench.logformat`, and `formats` in `read_logs`.
- The menu that `hearthglyph` opens with is in groups: games (card games, Lady Talos, Ember games and RPG), editors, net tools and demos. The editors, net
  tools and most demos weren't in it before. Typing finds anything by name, card games too, enter opens it, and escape goes back to where you were.
  Every command keeps its name.
- Tutorial 32, what happened last night: a library's door, website and server each write a log of their own. They're read into one place, asked
  the same questions, and a sign-in in the middle of the night is followed from one log into another.
- `f` on the search screen keeps up with what's added to the store.
- `query_tree` gives a filter as a tree, for something other than rows in memory to work from.
- Filters can compare words that have an order, such as `level >= warn`: `compile_query` and `RecordView` take `orders`.

### Fixed
- A mistake in a command is answered with one line that says what's wrong, not with every option there is before it. `--help` still shows them.
- In a filter, a name that two columns have but for their capitals means the one written just so, or the first, not the last.
- On older Pythons, 3.10 among them, a file after an option (`hearthglyph firewall --live rules.txt`) is taken for what it is, instead of being refused.
- Quitting from `hearthglyph firewall`'s screen of what was blocked no longer leaves the program waiting for the log.

## [0.24.0] - 2026-12-30

The firewall, the third release of the security track. `hearthglyph firewall` reads the rules this computer already has into one
form, on macOS, Linux and Windows, says whether a connection would be let through, and looks for weak spots. One rule file works on
all three, and is put in place so that it goes back by itself unless you keep it. It reads the firewall's log and published
blocklists, and on Linux it can ask about each connection as it's made. Only hearthglyph's own rules are ever changed.

### Added
- Tutorial 31, firewall rules for a small shop: a bakery's rules written from who needs what, a table of who can reach what, and
  last night's log to learn from, letting something in only if nothing that must be blocked gets in with it.
- `hearthglyph firewall` reads the rules of the firewall this computer already has into one form, and changes nothing:
  Windows Firewall, macOS's application firewall and pf, and nftables on Linux, which holds the rules ufw, firewalld and
  newer iptables make too. It says whether the firewall is on, what happens when no rule decides, and how it chooses
  between rules. A part of a rule that has no place in the common form is shown in the firewall's own words, and a Windows
  rule in full has Windows' own explanation of it, and what its words for ports and addresses mean. nftables and
  pf need sudo. It also reads rules saved on another computer: what `nft list ruleset` or `pfctl -s rules` print, or a
  `.reg` file. It prints text, JSON or CSV. In Python it's `hearthglyph.bench.firewall`: `read_firewalls`, `read_file`.
- Would this be allowed? `hearthglyph firewall --allowed "in tcp 22 from 192.168.1.50"`, or `t` on the screen, holds a
  connection up against the rules and says what would happen and which rule decides. Nothing is sent. If you don't name
  the program, it looks for the one listening on that port. What it can't know it says: the answer is then "it depends", with each way
  it could go. In Python it's `hearthglyph.bench.allowed`: `decide`, `parse_connection`.
- The firewall audit: `hearthglyph firewall --audit`, or `w` on the screen, looks for weak spots and says why each matters and
  how to fix it. It finds a firewall that's off or lets everything in, IPv6 that was forgotten, services open to everyone,
  rules that never decide because another one always does, programs that run any script, and rules left behind by programs that
  are gone. It lists what's listening here and who the firewall lets reach it, and if that depends on something, on what.
  Nothing is changed. In Python it's
  `hearthglyph.bench.audit`: `audit`, `audit_this_computer`.
- One rule file for every system: rules written once in a small file (`allow in tcp 22 from local`), which
  `hearthglyph firewall home.rules --for windows` (or `mac`, or `linux`) writes out for Windows Firewall, pf and the application
  firewall, or nftables. `--changes` says what would be different from the rules here now. The file can be shown, asked with `--allowed` and
  audited too. A rule that a system can't keep to exactly is left out, with the reason. Nothing is changed. In Python it's
  `hearthglyph.bench.rulefile`: `parse_rules`, `translate`, `compare`.
- Safe apply: `hearthglyph firewall home.rules --apply` puts a rule file in place on Windows, macOS or Linux. It shows what it
  would do and what to look out for, asks, and then goes back by itself after a minute unless you type `keep`, even if you're cut off
  or the window is closed. Only hearthglyph's own set of rules is changed, never anyone else's. `--keep-it` keeps it from another
  window, `--undo` takes it away again, and `--undo-after` sets the time. It needs an administrator. In Python it's
  `hearthglyph.bench.apply`: `plan_rules`, `Applier`.
- Blocklists: a rule file can block a whole list of addresses, kept in a file next to it: `bad = list "drop.txt"`, then
  `block in from bad`. `hearthglyph firewall --fetch drop` fetches The Spamhaus Project's list of networks run by criminals, and
  it takes the https address of any other. Your own network, the servers you ask for names and private addresses are always left
  out of a list, and it says so. In Python it's `hearthglyph.bench.blocklist`: `read_list`, `fetch_list`.
- The firewall's log: `hearthglyph firewall --blocked`, or `b` on the screen, shows what was stopped, how often and by which rule, with
  the line for a rule file that would let it in. `--follow` shows it as it happens. It reads the Linux kernel's log (ufw's lines too),
  Windows' `pfirewall.log`, and what pf logs on macOS. A rule file says what's logged with the word `log`: `default in block log`. What's
  left of connections from before the rules is marked, and comes last. In Python it's `hearthglyph.bench.fwlog`: `read_this_log`, `follow_log`, `suggest`.
- A live filter for Linux: `hearthglyph firewall --live` holds each new connection, says which program it is, and asks. An answer can
  count for now, or become a rule at the end of your rule file. Rules for one program work this way on Linux, which nftables can't do by
  itself. With `--format text` it asks nobody and keeps to the file. It lasts while it runs, and if it's killed nothing gets stuck. In Python
  it's `hearthglyph.bench.livefilter`: `LiveFilter`, `find_program`.
- The firewall workshop: `hearthglyph ruleedit home.rules` is an editor for rule files. As you type it shows mistakes, what each rule becomes on
  Windows, macOS and Linux, and how the connections you try come out. Those are kept in the file as comments, and `hearthglyph firewall home.rules
  --tries` tries them again. `hearthglyph new --template firewall` makes a project with tests. In Python it's `hearthglyph.bench.ruletry`: `try_rules`.

### Fixed
- `hearthglyph ports`, `scan`, `dns` and `netwatch` read what the system's own programs print without stopping at a letter they can't read.

## [0.23.0] - 2026-12-29

Network scanning, the second release of the security track. `hearthglyph scan` finds the devices on your own
network, what's open on them and what's running there, without administrator rights. It looks versions up in a
list of published weaknesses, does safe checks, says how to fix what it finds, and points out what's new since
last time. You can write checks of your own, in an editor that tries them on pretend devices. It never tries an
exploit or guesses a password, and anything outside your own network needs `--mine`.

### Added
- Tutorial 30, a health check for your network: a pottery's weekly round, with a check of its own for the kiln,
  one list of jobs, and a pretend network to try it on. `Checker` takes `visit`, for pretend networks of yours.
- `hearthglyph scan` finds the devices on your own network, without administrator rights, on macOS, Linux and
  Windows: their names, what they are, their hardware addresses and how each one answered. It asks by ping, the
  system's neighbour table, mDNS, UPnP and Windows' names, at a set `--pace`, and tries a few ports on addresses
  beyond your own segment. The screen lists devices as they're found, and enter checks one's ports; it prints
  text, JSON or CSV too. Addresses that aren't private need `--mine`. In Python it's `hearthglyph.bench.scan`:
  `discover`, `Scanner`, `local_networks`, `neighbours`.
- Port scans over one device or the whole network: `hearthglyph scan --ports common,udp`, or `p` on the scan
  screen, and enter for one device's ports. TCP ports by connecting, and nine UDP services that have a harmless
  question to ask. Open, closed and no answer are told apart. `hearthglyph.bench.portscan` has `scan_ports`,
  `PortScanner`, `parse_spec` and `Dialler`, which tries many ports together without a thread for each.
- What's running on each open port, and its version: `hearthglyph scan --ports` and the scan screens now ask, and
  read SSH, web, mail, FTP, file sharing, remote desktop, database, printer and other services. Windows PCs are
  named from their file sharing or remote desktop, and TLS certificates that have expired are pointed out. Nothing
  is logged in to, and printers' raw ports and industrial controllers are left alone. `--services FILE` adds
  patterns of your own. In Python it's `hearthglyph.bench.services`: `identify`, `load_book`, `Service`.
- Scans can be saved, opened again and compared: `--save` (`.json`, an `.html` report to read or print, or `.csv`), `--open`,
  and `--since` for what's new since an earlier one: devices, ports, programs, weaknesses and things the checks saw.
  `--repeat MINUTES` scans again and again and points out anything new. On the scan screen they're `ctrl+s`, `o`, `n` and
  `e`. In Python it's `hearthglyph.bench.scanfile`: `save_scan`, `load_scan`, `compare`, `remember`, `scan_html`. The JSON a
  scan prints can be opened too, and says which ports were closed or silent.
- The check editor, `hearthglyph checkedit [FILE.json]`: write checks of your own and see them tried on pretend devices as
  you type. A check's `tries` say what a device answers and what the check should make of it; `--check try` does them
  all without a network, `f6` keeps a real port's answers as a new one, and `k` in a device's ports starts a check for
  it. `hearthglyph new --template check` makes a project with tests. In Python it's `hearthglyph.bench.checktry`:
  `PretendVisit`, `try_check`, `try_all`.
- Safe checks of what's open: `hearthglyph scan --check all`, or `c` on the scan screens. Twenty that never
  sign in: databases, Docker, Jupyter and remote desktops that answer anyone, web pages that show too much, logins
  that aren't encrypted, old TLS, SSH 1 and SMB 1, and certificates out of date. Three more sign in as a guest (FTP,
  MQTT and Windows file shares), only if you name them. Each says why it matters and how to fix it.
  `--checks FILE` adds your own: a small JSON format that can only ask harmless questions, or Python functions for
  harder ones. In Python it's `hearthglyph.bench.checks`: `load_checks`, `Checker`, `check`, `Visit`, `Finding`.
- Known weaknesses: the versions a scan finds are looked up in a list of published ones, with those attackers use
  first, how many are serious, who could use each and the version that fixes it. `w` on a device's ports lists them, `--weaknesses` prints
  them, and `--look-up "openssh 9.6p1"` needs no scan. Nothing is tried on a device: each is likely, or can't be told
  from here, such as when a Linux maker fixes without changing the version, or it's only in a tool for connecting to others. The list comes with hearthglyph and
  works offline; `u` on the scan screens or `--update` fetches a newer one, which GitHub makes every week. In Python it's `hearthglyph.bench.weaknesses`: `load_weaknesses`,
  `WeaknessList`, `Report`, `Weakness`. `scripts/make_weaknesses.py` makes the list from the National Vulnerability
  Database's records and CISA's Known Exploited Vulnerabilities.

### Changed
- The `common` ports take in what homes have: cameras, printers, Chromecast, Plex, Home Assistant and Apple file
  sharing. `PortResult` has `proto`, and it's in the JSON that `hearthglyph ports` prints. `parse_ports` takes `most`.
- `--timeout` is for `hearthglyph scan` too (1.5 seconds there; still 1 second a port for `hearthglyph ports`).

## [0.22.0] - 2026-12-28

Capture 2.0, the first release of the security track. `hearthglyph pcap` captures on macOS, Linux and
Windows, on several interfaces at once and into files that rotate, with filters that run in the kernel on
macOS and Linux. It puts conversations back together and saves the files in them, names the sites, programs
and devices talking, points out what's worth a look, and decodes protocols you describe in a file. There's
a tutorial too. All of it only listens.

### Added
- Tutorial 29, reading your own network: a watch over a greenhouse's sensors, with their protocol described
  as data, and a pretend night to try it on.
- A fuller packet filter language (`hearthglyph.bench.filters`): brackets, networks
  (`net 10.0.0.0/8`), port lists, ranges and names (`port 80,443`, `port 8000-8100`, `port dns`; a name
  means every port the flows call by it),
  sizes (`len > 1000`, `payload = 0`), TCP flags (`syn and not ack`), more protocols, and hosts by
  name, looked up once when the filter is read. What's wrong with a filter is said plainly.
- Filters work on capture files too: `hearthglyph pcap FILE --filter "..."`, `read(path, filter=...)`,
  `summarize`, `Summarizer` and `PcapScene`. The summary says how many packets were left out.
- `Decoded` has `length` (the whole packet on the wire) and `size` (its payload on the wire).
- Live captures run their filter in the kernel, on Linux and macOS, so a busy network costs little when
  only a few packets are wanted. The live screen says so. `hearthglyph.bench.bpf` is the compiler:
  `compile_filter` makes a `Program`, which can be listed and run on a packet too.
- Conversations put back together from a capture (`hearthglyph.bench.streams`): `streams` sorts out
  packets that came twice, late or not at all, and says what's missing; `exchanges` reads the HTTP
  requests and answers out of them, unpacked; `save_files` saves the files they carried under safe
  names. `Reassembler` rebuilds IP packets split on the way, for the names and lookups in them too.
- In the pcap screens, `f` follows a flow's conversation, as text or hex, and a new HTTP tab lists
  every request with its answer; both can be saved. From the command line, `hearthglyph pcap FILE --follow`
  prints the conversations and `--extract DIR` saves the files, with `--filter` to narrow it down.
- More decoders for captures. QUIC's opening packets are read, so sites reached over HTTP/3 have names
  (`hearthglyph.bench.quic`). A TLS hello spread over several packets is put together, as most browsers' now are.
- Fingerprints of the programs that start encrypted conversations (`hearthglyph.bench.tls`,
  `hearthglyph.bench.decoders`): JA4 and JA3 for TLS and QUIC, JA3S for servers, HASSH for SSH. They're in
  `Capture.handshakes`, in print, and in the pcap screens' Handshakes tab.
- `Capture.devices` and a Devices tab: what's on the network by its own account, from DHCP, mDNS and ARP.
- HTTP/2 that isn't encrypted is read like HTTP/1, with its files (`hearthglyph.bench.h2`).
- The list of packets says what each one carries, and a packet shows a lookup's answers and DHCP's details.
- What's worth a look in a capture (`hearthglyph.bench.expert`, `Capture.findings`): packets sent again,
  connections that are slow, refused or never answered, lookups that fail, port scans and sweeps, contacts
  that keep to a beat, passwords sent in the open, old encryption, and two devices claiming one address.
  Each says what it could mean, innocent reasons included. They're in print, in JSON, in a new Findings tab
  and on the live screen. `Limits` holds the thresholds.
- Live capture on Windows, through the Npcap driver (`hearthglyph.bench.npcap`), which has to be installed first.
  Interfaces go by the names Windows gives them: `--capture Wi-Fi`, or `--capture loopback`.
- Several interfaces at once, `--capture en0,lo0`, and `any` for all of them on every system. Each packet
  remembers where it came from, in the list of packets and in the file (`PcapngWriter` writes pcapng).
- `--rotate 100MB` or `--rotate 1h` starts a new capture file every so often, and `--keep 10` keeps only the
  newest (`RotatingWriter`).
- The dissector kit (`hearthglyph.bench.dissect`): describe a protocol in a JSON file, and captures show its
  messages decoded, field by field, live or from a file. `hearthglyph pcap FILE --protocol mine.json` shows them in
  a new Messages tab (`ctrl+r` reads the description again after a change), and `--messages` prints them. Over TCP,
  messages are put together first, however they were cut up.
- MQTT, Modbus, NTP, STUN and Wake-on-LAN come described, and are always looked for (`--protocols` lists them).
- Filters look inside described messages: `mqtt.topic contains porch`, `modbus.function = 3`, `not ntp`.
- `hearthglyph new my-protocol --template protocol` starts a description of your own, with a sample and tests.
- A live capture says how many packets it missed (`Capture.dropped`), and `Decoded` has TCP's `window`.

### Changed
- `not udp port 53` now drops DNS and keeps everything else: a protocol straight before an address
  or a port is one test with it. Before, `not` covered only the `udp`.
- `Filter` holds a tree of tests (`tree`) instead of a list of groups.

### Fixed
- Live captures have far more room for packets that come in bursts, so big downloads lose fewer.
- Control characters in a site's name, in names looked up, and in what a packet carries, could reach the
  terminal from a capture.
- The pieces of a split packet count towards the flow they belong to.
- A live capture printed with `--format csv` came out as text.
- A live capture on Linux could begin with a few packets from other interfaces.
- Later pieces of a split packet are named by their protocol whatever it is, not only TCP, UDP and ICMP.
- Later pieces of a split IPv6 packet no longer have ports made up from their contents.

## [0.21.0] - 2026-12-28

Online fighting. Ember Duel between two computers: one player hosts, the other joins with an address
and a key, both choose their fighters, and the fight runs on both screens at once, with rematches and
replays. The parts underneath are there for any game of two players: rollback, a quick signed link,
and a pretend bad line to try it all on. The fighter template plays online too, with your own fighters
sent across and checked, and there's a tutorial and a guide to playing across the internet.

### Added
- Going back in a fight: `snapshot()` and `restore()` on `Match`, `Fight` and `Fighter` keep a
  fight as it stands and return to it at any frame, rounds and all, and `checksum()` is a number
  two computers can compare to see they have the same one.
- Rollback (`hearthglyph.engine.rollback`), for a game of two players on two computers: `Rollback`
  plays on by guessing what the other side is pressing, and goes back and plays the frames again
  when the guess was wrong. It gives each event once, waits when it's too far ahead, lets a slower
  computer catch up, and notices if the two games come apart. `BadLine` is a pretend line that
  delays, loses, doubles and reorders messages, for trying a game without a network.
- A quick link between two computers (`hearthglyph.term.link`): `Link.host` and `Link.join` send
  small messages over UDP, so one that's lost never holds up the rest. Every packet is signed with
  a random key the players share, so made-up, changed and replayed ones are ignored (it isn't
  encrypted). It measures the ping and the loss, notices when the other side goes, and can be
  spoilt on purpose to try a game on a bad line. No threads: `poll()` it every frame.
- `OnlineVersus` (`hearthglyph.engine.netversus`): the versus screen with the other player on another
  computer, with the ping, signs for waiting and leaving, rematches when both say yes, and replays.
  `f` takes both players back to choosing (`choose=`).
- Ember Duel between two computers: **Play online** on its menu, or `hearthglyph duel --host` and
  `--join ADDRESS --key KEY`. Both players choose their fighters, the host the stage, on one screen
  each; then the fight, a rematch, or back to choosing. `--lag` tries it on a slower line. Every
  `FightGame` has it, so games made with the fighter template do too.
- `hearthglyph duel FIGHTER.json` adds your own fighters to the roster (`FightGame(extra=...)`).
  Online, a fighter or stage the other side doesn't have is sent across, and every value in it is
  checked before it's used.
- `hearthglyph.engine.online`: `OnlineFight` (hosting and joining), `OnlineSelect` (choosing together
  over a link), `Parcels` (things too big for one message), `check_fighter` and `check_stage`.
- The fighter template plays online: `python game.py --host`, or `--join ADDRESS --key KEY`, with your
  own fighters, and tests that they can be sent.
- Tutorial 28, a game for two computers: Ember Volley, two paddles and an ember, with rollback, a link
  and a robot on a pretend bad line to play against (`examples/t28_volley.py`).
- A guide to [playing on two computers](docs/ONLINE.md): at home, across the internet (opening a port on
  the router, step by step), what to look at when it doesn't work, and what's safe.
- `SelectScene` has `fighter(side)`, `costumes(side)`, `heading()` and `label(side)` to build on, and its
  headings are in Spanish too. `App.fps` can be changed while it runs.
- `clean_name` in `hearthglyph.term.net` (it was in the card games).
- A `Match` gives `("perfect", who)` for a round won unhurt.
- `Player.prepare` in `hearthglyph.term.sound` makes sounds ready before they're needed. Fights do it as
  they begin, so the first K.O. and the first win aren't held up while their sounds are made.
- `Intent.to_data`, `Intent.from_data` and `Intent.held` in `hearthglyph.engine.fight`.

### Changed
- Ember Duel's sounds are a little quieter and softer. Other games' are as they were.

### Fixed
- Versus called "PERFECT" after every round but the last, hurt or not.
- The website's security pages say the release each part is planned for, as the roadmap does
  (they were behind it).

## [0.20.0] - 2026-12-27

Story and cards. Visual novels written as plain text, with a story editor that maps the scenes
and plays from any of them, and Hearth Kingdom: Lady Talos, a last stand at Helms Gate with four
endings. Stories, and the games' own menus and messages, in other languages, with Spanish for
everything. A deckbuilding engine and Lady Talos: Into the Moor, its cards drawn large, arms to
carry and a forge; a metroidvania engine and Lady Talos: The Northern Deep, twenty-six rooms and
eight powers down into the void. Templates for a visual novel, a deckbuilder and a metroidvania,
and `hearthglyph pack`, which puts a finished game in one file that runs anywhere Python does.

### Added
- Visual novels (`hearthglyph.engine.novel`, and `hearthglyph novel STORY.story`): stories
  written as plain text, with scenes, people speaking (`name: words`, and `name (mood): words`),
  narration, choices (`? prompt`, then `* text -> scene [if condition] {set flag}`), flags,
  conditions, jumps and endings, and stage lines for the background, who's shown where and how,
  music, sounds, waits, shakes and flashes. `parse_story` names the line of any mistake and
  `check_story` also finds scenes nothing leads to; `Reading` walks a story without a screen
  (flags, the stage, the backlog, saves); `NovelScene` reads it with backgrounds and portraits
  from a `NovelArt` (a portrait can be frames that play in turn, and keeps its shape in every pixel
  mode; `m` switches the pixel mode), the
  speaker bright and the rest
  dimmed, the words typing out in their voice,
  a read-back, reading on by itself, skipping to the next choice, hiding the words, saves and the
  endings found.
- Hearth Kingdom: Lady Talos (`hearthglyph talos`, and on the title screen), a visual novel. Lady
  Talos, heir of the Kingdom of Hearth, holds Helms Gate against the void knights of Vlad
  Wilhelmson, her father's old right hand, who crowned himself in the void and stole the colour of
  her birthstone for its light. Her choices lead to one of four endings. The cast are pixel
  portraits in their moods, head to mid-thigh, textured, the knights helmed in full plate, with
  flames flickering along her blade; void knights in the breach; the
  backgrounds move, and the story is a plain text file in `hearthglyph/games/stories`.
- Two voices for `hearthglyph.term.voice`: `lady` and `void`.
- The story editor (`hearthglyph.engine.storyedit`, and `hearthglyph storyedit [FILE.story | talos]`):
  a story's text beside a map of its scenes, their jumps, conditions, choices and endings, redrawn
  as you type, with the scene you're in lit and the endings still reachable from it, jumps to
  unwritten scenes marked, and mistakes listed as you make them (`ctrl+g` goes to the line). It
  plays the story from the start (`ctrl+t`) or the scene you're in (`ctrl+p`, reading up to it
  quietly so the flags and the stage are set), follows the jump on your line (`ctrl+o`) and keeps
  it (`ctrl+s`). `story_map`, `endings_from`, `path_to`, `read_to`, `scene_lines` and `scene_at`
  give its pieces to tools of your own.
- A deckbuilder template (`hearthglyph new NAME --template deck`): a warden's climb through the
  Thorn Wood to the Briar King, with the cards, arms, foes, fights and difficulty in `deck.json`,
  every picture a sprite in `pictures/` (to draw in `hearthglyph spriteedit`), the wood drawn in
  `backdrop.py`, `python game.py --check` for mistakes and missing pictures, and tests that play
  a whole climb. `MoorScene` takes the words around the climb (`words=`), and pictures may bring
  their own colours, as sprite files do.
- A visual novel template (`hearthglyph new NAME --template novel`): a short story in
  `story.story` with two people, a choice that matters and two endings; their portraits as sprites
  in `portraits/` (one file for each mood, to draw in `hearthglyph spriteedit`); backgrounds that
  move, in `backgrounds.py`; `python game.py --edit` for the story editor and `--check` for
  mistakes; and tests that read every path to every ending and check everything the story names
  is drawn.
- Stories in other languages (`hearthglyph.engine.translation`): a translation sits beside its
  story (`tale.es.story` beside `tale.story`) and holds every line the reader sees, each followed
  by `= ` and its translation; only the words change, so saves carry across languages.
  `hearthglyph translate STORY LANG` writes one ready to fill in and brings it up to date as the
  story changes (what's done is kept, and lines the story no longer has are kept as comments);
  `hearthglyph storyedit tale.es.story` translates it with the lines left to do on the side
  (`ctrl+g` goes to the next) and plays it in that language; `--lang` reads a story (`novel`) or
  Lady Talos (`talos`) in a language. `check_translation` finds dropped `{flag}`s and old lines.
  Lady Talos comes in Spanish (`hearthglyph talos --lang es`), and so does the visual novel
  template's story (`python game.py --lang es`, and `--edit es` to translate it), as worked
  examples; both are drafts for a Spanish speaker to read.
- The words on screen in other languages (`hearthglyph.term.words`): a words file lists a
  program's words, each followed by `= ` and its translation, and while its language is in use the
  toolkit shows the translation wherever words are drawn whole (text on a surface, menu items and
  hints, key hints, box and panel titles, dialogs, toasts). `tr("Level {n}", n=3)` for words
  built from values, `known(...)` for words put together elsewhere, `set_language`,
  `collect_words` (a program's words, read from its source) and `words_text` (a words file to
  fill in, keeping what's done). With no language set nothing is looked up.
- The games in other languages: Options → Language (every language with a words file), `--lang`
  for any game, and `hearthglyph translate words LANG` to start or update the games' words file.
  The games' menus, key hints and messages come in Spanish (`hearthglyph/games/words/es.words`, a
  draft for a Spanish speaker to read), and Lady Talos follows the games' language when her story
  has a translation.
- A menu item's hint gives way to its label when they don't both fit.
- A deckbuilding engine (`hearthglyph.engine.deck`), with no screen: cards and foes read from
  plain data (`load_catalog`), each card's effects and each foe's moves made of small steps
  (damage, block, draw, energy, heal, lose, status); battles with a draw pile, a hand, energy,
  exhausted cards and powers, and foes who show their intent; five statuses (charge, exposed,
  drained, burn, spikes); and a run up a branching map of battles, elites, rests, shops, shrines and
  a boss, with card rewards, upgrades and removals, saved and loaded as plain data. Cards can be
  upgraded twice; arms are carried into every fight (acting each fight, each turn or after each
  win, up to three tiers), won from elites, bought at shops and tempered at forges; foes can grow
  tougher with every floor. Two foes of a kind are told apart by a letter, and a card's text is
  made of whole phrases that can be translated.
- Lady Talos: Into the Moor (`hearthglyph moor`, and on the title menu), a deckbuilder: the
  march into Envordius Moor after the gate held, a climb of sixteen floors of fights, elites,
  rests, shops, shrines and forges to Vlad Wilhelmson, a card after every win and an arm after
  every elite, ten arms to carry and temper, and cards upgraded twice. Every card has a picture drawn in code,
  shown large beside the hand (faces with their weapons, weapons alone, the moor), and the void
  stand close up with their weapons across the field. The climb is kept between places; in
  Spanish too.
- `collect_words` (and so `hearthglyph translate words`) finds the names in deck games' JSON
  catalogs too (cards, arms, foes and moves).
- A metroidvania engine (`hearthglyph.engine.vania`, and `hearthglyph vania WORLD.json`): a world
  of rooms on a grid of screens, joined at their edges, read from plain data (`load_world`, with
  `check_world` for open edges and powers nowhere to be found); a hero who runs, jumps (higher the
  longer it's held), strikes and drops through ledges; the powers double jump, dash, climb (cling
  and kick off walls), shield, light and map, and gates any power can open; spikes, traps, foes
  that walk, fly, shoot or hop, and bosses whose walls stand until they fall; hearts, shrines that
  keep the game, and a map of the rooms found. `VaniaScene` plays it in pixels with art of a
  game's own (`VaniaArt`). `route` works out, roughly, the way through a world (which rooms and
  things can be reached, and in what order the powers are found), to check a world can be
  finished.
- Lady Talos: The Northern Deep (`hearthglyph deep`, and on the title menu), a metroidvania:
  twenty-six rooms in the Black Glass Halls, the Drowned Vaults and the Throne of Stolen Light;
  eight powers (the map, the void-dash, wall climb, the tourmaline lantern, the tempered edge,
  the double leap, the holo-shield and the plasma core), hidden hearts, three great foes and the
  Hollow Crown; Talos in pixels in every move, each place with its own stone, backdrop and song.
  `collect_words` finds the names in metroidvania worlds too.
- `VaniaScene`: a running jump carries on the way she jumped, all the way to landing, in terminals
  that can't say when a key is let go (where pressing space stops the arrow's repeat); a room's
  `hint` (a power and words) is said on coming in without that power (the Northern Deep's chasm
  says it needs the dash, the Cold Chapel's high heart a second jump); spikes are drawn as
  red-tipped teeth that still show at any size; a kept game asks first whether to carry on or
  start over (asking again before anything is lost), with `on_new_game` for a game's opening
  words; `+` and `-` bring the camera closer or further (`VaniaArt.zoom`, `hero_tiles`); a power
  pressed before it's found says so, and the key hints show only the powers found. Past a room's
  edge the next room's own tiles count, so climbing can't pull up onto a wall that carries on in
  the room above.
- A metroidvania template (`hearthglyph new NAME --template vania`): a miner's way down an old
  mine to the Coal Wyrm, six rooms in `world.json` drawn as rows of tiles, the Spring Boots and the
  Climbing Picks (which break rubble too), every picture a sprite in `pictures/`, the mine drawn
  in `backdrop.py`, `python game.py --check` for mistakes, rooms that can't be reached and missing
  pictures, and tests that each power opens something and that the game can be finished.
- `hearthglyph pack FOLDER` (and `hearthglyph.pack.pack`): a program, the files beside it and
  hearthglyph itself in one `.pyz` file that runs with `python NAME.pyz` wherever Python 3.10 or
  newer does, with nothing to install. Tests, caches, virtual environments and version control are
  left out; packing is repeatable byte for byte; the first run unpacks once into the cache folder
  (`HEARTHGLYPH_CACHE_DIR` to choose another) and later runs start from there; `--main` names the
  file to start from, `--out` where to write it.

## [0.19.0] - 2026-12-25

Arcade games. Ember Fall, falling blocks whose full rows burn, came out early in 0.18.1; now
come Ember Hearth, a match-three that feeds a fire, Ember Drive, a road racer at night in a
black car with ember lights, and Ember Wing, a shoot-'em-up in a sci-fi ember ship with red
lasers. Each has a template for `hearthglyph new`, a game of your own made of one file, and the
games behind them take pieces, roads and waves of your own. The title menu scrolls on a short
screen, and the real-time games let go of an arrow at once where the terminal never says a key
was let go.

### Added
- Four arcade templates for `hearthglyph new`, each a game made of a file with three tests:
  `blocks`, a falling-block puzzle (its pieces in `pieces.json`; `python game.py --pieces` draws
  them to check), `match`, a match-three puzzle (its kinds of piece in `pieces.json`), `racer`, a
  road racer (the road piece by piece, the clock, the cars, the scenery and the colours in
  `course.json`), and `shmup`, a shoot-'em-up (the waves in turn, the wardens, the gunships, the
  ships and your colours in `waves.json`).
- The games behind them take settings of your own: `FallGame` takes `shapes`, `brands` and
  `cinders`; `HearthGame` takes `kinds` as `(name, symbol, colour)`; `road_from` makes a road from a
  list of pieces, and `DriveGame` takes it with `rivals`, `scenery`, `start_time` and `lap_time`;
  `WingGame` takes `waves`, `lives`, `warden_every` and `gunships_from`. Their scenes take `make`
  (the game to make, again on a new go), `title` and `name` (where the best score is kept), and
  `DriveScene` takes `colours` and `car`, `WingScene` `ship` and `laser`.
- Ember Hearth (`hearthglyph hearth`, and on the title screen): a match-three that feeds a fire.
  Swap two pieces next to each other to make a line of three or more: kindling, coal, embers,
  flame, runes and spirits. Lines burn away in licking flames, the pieces above tumble down, and
  new lines burn in a chain worth more each time. Four in a line leaves a brand that burns its
  whole row or column, an L or a T a firepot that bursts three by three, and five a blaze that,
  swapped with any piece, burns every piece of that kind. Each burnt piece feeds the hearth;
  fill it before the moves run out and it flares, the moves fill up and the next level asks for
  more. `h` shows a move, a board with none left is shaken up, and the best score is kept.
  `HearthGame` holds the rules without the screen.
- Ember Drive (`hearthglyph drive`, and on the title screen): a road racer at night. A
  metallic black car with ember tail lights, an ember strip between them and fire pouring from
  its exhausts, on a road that winds and climbs towards a glowing horizon, braziers flickering
  beside it. Get as far as you can before the clock runs out; each lap puts forty seconds back.
  Passing cars and running flat out stoke the kindle meter, and space burns it for a boost, the
  flames growing and licking off the car. Hit the scenery and you spin out; run into the back of
  a car and you're slowed. The best distance is kept, and `DriveGame` holds the race without the
  screen.
- Ember Wing (`hearthglyph wing`, and on the title screen): a shoot-'em-up. Your ship is dark
  gunmetal with orange running lights and an engine burning orange, and it fires red lasers.
  Waves of ash drones sweep, dive and weave down the screen; gunships hold the top and fire
  embers back; cinder rocks tumble through; and every fifth wave a warden ship comes, firing
  aimed bursts, fans and rings in turn. Catch the sparks that fall from what you shoot for a
  second and third laser or a shield. Three ships, and the best score is kept; space fires, or
  `f` leaves it firing by itself. `WingGame` holds the game without the screen, and a shot that
  moves further than a foe is tall in one frame still hits it.

## [0.18.1] - 2026-12-25

Ember Beat's notes now fall on their own (in 0.18.0 the screen only moved when a key was
pressed), and Ember Fall, the first game of 0.19, comes out early.

### Added
- Ember Fall (`hearthglyph fall`, and on the title screen): a falling-block puzzle that burns.
  Full rows catch fire and burn away; cinders in them detonate, blasting the cells around them,
  and what's left settles and can burn again in a chain. Brands of five cells fall now and then,
  pieces can be held, the level rises every ten rows, and the best score is kept.
  `FallGame` holds the rules without the screen. Its cells are embers glowing through a dark
  tint of their colour, each flickering; a piece flares as it lands, embers puffing from under
  it, and a cinder's blast goes from a white flash to a ring of sparks to smoke.

### Fixed
- Ember Beat, Ember Fall and tutorial 27 redraw on their own, and the tracker, the step sequencer
  and the voice lab while they play or type: in a real terminal they had only redrawn when a key
  was pressed, so notes, pieces and play heads seemed to stand still.

## [0.18.0] - 2026-12-24

Sound. The synth grew a fuller voice (pink and brown noise, FM, a pitch drop, decay, tremolo,
resonant and band-pass filters that sweep) and learnt to stack (a second oscillator, unison,
power chords, drive, ring modulation, echo), with new sounds made that way: an alien, beaming up,
plasma, phasing, a shadow cloak, a sword clash. Sounds go through buses that duck and limit, come
from a place in the world (quieter with distance, from their side, muffled through walls, ringing
in a hall or a cave), and lie over ambience beds of wind, rain, fire and the sea. Music follows a
game: an intro, layers brought in on the bar, stingers on the beat; the tracker gained effects,
a block to copy and paste, transposing, an instrument editor and MIDI in and out. Characters can
have voices (blips, a made voice, recordings edited in the voice lab), and sound can be seen:
waveforms, spectra, a pulse on the beat, and captions with the side each sound came from, for
players who can't hear. Ember Beat, a rhythm game charted from the games' own songs, the step
sequencer, the rhythm template and tutorial 27 put it all to use.

### Added

#### The synth

- The synth's new voice: pink and brown noise, FM (`fm=(ratio, depth)`), a pitch drop
  (`drop=(semitones, seconds)`), decay to a held `level`, `tremolo`, a resonant filter
  (`resonance`), `bandpass`, a filter `sweep` and a sliding pulse width (`duty_slide`). They're
  off until set, so older sounds play, save and cache exactly as before.
- Sliders for all of them in the sound maker, whose panel now scrolls.
- Stacking: a second oscillator (`osc2=(semitones, mix)`, `wave2`), `unison=(voices, cents)`,
  `chord` (power chords and the rest), `drive`, ring modulation (`ring=(hz, mix)`) and
  `echo=(seconds, feedback)`, whose tail adds to the sound's `length`. Also off until set.
- New ready-made sounds made with them: `alien`, `beam`, `plasma`, `phase_in`, `phase_out`,
  `cloak`, `clash` and `bolt`; a `power` instrument for the tracker; aliens and beams among the
  random kinds (keys 1 to 9 in the sound maker), and knobs for every stacking setting.

#### The mix and the world

- The mix: a `Player` sends sounds through buses (`play(bus=...)`, `set_bus`), ducks them for a
  while (`duck`) or whenever another bus plays (`duck_under`), limits a sound's voices and how
  close together it starts (`limit`), and stops the least important sound when the voices are
  full (`priority=`). `play()` also takes `pitch`, `vary` (a little different each time),
  `fade_in` and `fade_out`; `repitch` and `faded` do the same to samples.
- `Music` ducks (`duck`), fades out (`fade_out`) and in (`play(fade_in=)`), follows a player's
  `"music"` bus (`follows=`, which `settings.music` does), and changes volume from where it is.
- Sound in the world: `Player.play_at` (distance, side, walls that halve and muffle, counted
  with `solid=`), `Player.place` and `play(room=...)` for reverb by place (`ROOMS`: cell, room,
  hall, church, cave, outside), `play(muffle=)`, and `hear`, `walls_between`, `muffled` and
  `reverb` for your own use.
- `hearthglyph.term.ambience`: `Ambience` loops a bed (`BEDS`: wind, rain, fire, cave, sea,
  night, machine) with `Extra` sounds over it at random times, follows an `"ambience"` bus, and
  `seamless` makes any samples loop without a seam.

#### Music and the tracker

- Music that follows the game: `Song(intro=, beats=, layers=)`, `Song.opening()` and
  `Song.only()`; `Music.play(on="beat"|"bar"|"end", layer=)`, `Music.layer(name, on=)`,
  `Music.sting(sound, on=, duck=)` and `Music.next(on)`. Songs without these keep their keys.
- Effects in a song's cells: `/7` and `\7` slide, `~` vibrato, `+4,7` a chord (`parse_effect`,
  `effect_text`, `Cell.effects`), and `transpose` to move a cell's note.
- The tracker: `M` marks a block, `C` `X` `V` copy, cut and paste it, `[` `]` `{` `}` move notes
  by the semitone or octave, `;` sets a note's effects, and `I` edits the chosen instrument in the
  sound maker, keeping it in the song. `SoundMaker(sound=, done=)` opens a sound to edit and hands
  it back.
- MIDI: `hearthglyph.term.midi` writes a song as a MIDI file (`song_to_midi`) and reads one as a
  song (`midi_to_song`); in the tracker `W` writes one, `F` brings one in, and `hearthglyph
  tracker tune.mid` opens one.

#### Voices

- Voices: `hearthglyph.term.voice` with `Talker` (blips as text types out), `Speech` and `speak`
  (a made voice), `VOICES` and `Voice`, and `Sample` (a recording trimmed, normalised, pitched,
  reversed, faded, on a radio, robotic or in a room). `hearthglyph voices [FILE.wav]` is the
  voice lab.

#### Sound you can see

- Sound you can see: `hearthglyph.term.soundview` with `peaks`, `draw_wave`, `spectrum`,
  `draw_spectrum` and `level`; `Captions` (and `CAPTIONS`) written by a player that has them
  (`player.captions`), drawn over every scene with `attach(app)`; `player.mono`. `Music.beat()`,
  `bar()`, `pulse()`, `new_beats()`, `level()` and `spectrum()`. The sound maker shows a sound's
  spectrum.
- Captions and Mono sound in the games' Options and `GameSettings` (`settings.captions`).

#### Ember Beat and your own

- Ember Beat (`hearthglyph beat [SONG] [easy|normal|hard]`): a rhythm game charted from the
  games' songs, with perfect, good and ok, combos, grades, best scores and a timing offset; on
  the title screen too. `chart`, `Judge` and `grade` in `hearthglyph.games.beat`.
- The step sequencer (`hearthglyph sequencer [FILE.json]`): eight rows of sixteen steps,
  accents, tuned rows, a random beat, changes heard from the next time round, saved as a song.
- `hearthglyph new NAME --template rhythm`: a rhythm game made of files, two songs charted into
  notes, best scores, and the tracker and sequencer to write more.
- Tutorial 27, the bonfire: sounds and a song of its own, layers changing on the bar, a stinger,
  keeping time, ambience and captions.

### Changed
- `Music.set_volume` carries on from where the song is instead of starting it again.

## [0.17.0] - 2026-12-24

Tactics and music. Grid tactics a unit at a time: ten jobs that move, jump and reach their own
way, ground that slows, hides and heals, height that helps the one above, facing that makes a
strike from the side or behind count for more, and the weapon triangle, all in a forecast shown
before every strike, with turns by phases and a computer opponent. Up close the board is an
isometric map you can turn and zoom, and every unit is a pixel sprite: the white knights and the
black knights, each with a hero, and the white knights' pegasus, griffon and hawk riders. Battles
are painted in the battle-map editor and jobs tuned in the job editor. Ember Banners, a campaign
of four battles where your units keep their levels and the fallen stay fallen, is made with it,
and the tactics template and tutorial 26 let you make your own. And music: songs for the synth
written as a tracker writes them, the tracker to write them in, and a song under each game.

### Added

#### Grid tactics

- Grid tactics: `hearthglyph.engine.tactics` has `Battle`, turn-based tactics on a `Board` of
  tiles with height and ground (forest, hills, marsh, sand, forts that heal, water and rock), with
  units of ten jobs (knight, soldier, fighter, swordsman, archer, mage, cleric, thief, cavalier,
  flier) that each move, jump and reach their own way. Every strike weighs height, facing (from
  the side or behind hits harder and isn't answered), cover and armour, and the weapon triangle,
  and `forecast` shows it all before you choose; units answer, strike twice when much faster, and
  go up levels. `plan` and `play_ai` are a computer opponent, and battles are JSON files
  (`TacticsMap`, `save_tactics`, `load_tactics`). `hearthglyph tactics` is the lab to play in.
- Tactics up close: the tactics lab now shows the board as an isometric map, where hills and
  ledges stand up, with a pixel sprite for each job in its side's colours, seen from the front or
  the back the way it faces, with a health bar; `t` turns the map, `+` and `-` zoom, `v` switches
  to the view from above. The sprites and the board-to-map pieces are in
  `hearthglyph.bench.tactics_looks` (`SPRITES`, `sprite_for`, `palette_for`, `iso_map`, `Figure`).
- The white and black knights (`hearthglyph.bench.tactics_factions`): two factions drawn as pixel
  sprites for every tactics job, from the project's own concept art. The white knights wear
  bright steel with blue plumes and gold; the black knights dark iron with red plumes and
  red-lined cloaks. Each has a hero (the black knight's visor glows), and the white knights have
  pegasus, griffon and hawk riders. A battle says which faction each side is (`factions`) and a
  unit can wear a special `look`; the sample ford is now white against black, each with its hero.
  `f` in the lab swaps to the plain sprites, and `shrink` makes pixel art smaller without losing
  its thin lines.

#### Workshops

- The battle-map editor, `hearthglyph tacticsmap [battle.json]`: paint a tactics board's ground
  and heights, put each side's units down with their facing, leader, name and look, dress the
  sides as factions, see it up close as the lab draws it, and play it. `TacticsMap.problems`
  lists what would spoil a battle (one side, units in the water or on each other, no leader when
  the goal is the leader), and the editor shows them as you go.
- The job editor, `hearthglyph jobedit [battle.json]`: a battle's jobs (stats, move and jump,
  weapon and reach, healing, flying, growth), with the job's sprites and how it fares against
  every other job face to face (`fare`). Saving writes the jobs into the battle; renaming a job
  follows into its units, and a job a unit is can't be taken away.

#### Ember Banners and your own

- Ember Banners, `hearthglyph banners`: a grid tactics campaign of four battles, the white
  knights under Hale against Mordane's black knights. Units carry their levels, experience and
  gains from battle to battle, others join on the way, and the fallen are gone for good unless the
  battle is fought again straight away; any battle can be practised, and there are achievements.
  The tactics lab takes `prepare` (to set up a battle's units each time it starts) and
  `again=False` (no starting over), for games like it.
- A grid tactics template, `hearthglyph new my-war --template tactics`: two battles of the white
  knights against the black, opening one after another, a ranger of its own in `jobs.json`, and
  the battle-map and job editors. Jobs a game's battles share can be kept in a file of their own
  (`save_jobs`, `load_jobs`), which the job editor opens and the battle-map editor uses
  (`jobs=`).
- Tutorial 26, the Greyfen causeway: grid tactics of your own, with a board and its heights, a
  halberdier that strikes over a friend, factions, the forecast, a harder setting through
  `prepare`, the files for the editors, and testing with `play_ai`.

#### Music

- Songs for the synth, `hearthglyph.term.music`: a `Song` is channels, patterns of rows (a note,
  a drum, `off` or nothing in each cell) and an order, with ready-made instruments (`INSTRUMENTS`)
  and room for your own sounds; held notes last until the next, drums their own length.
  `Music().play(song)` plays one under a game, round and round (`update` starts it again).
  `save_song` and `load_song` keep songs as JSON.
- The tracker, `hearthglyph tracker [song.json]`: write songs a row at a time with the keyboard
  as a piano (notes sound as they go in), an order of patterns to copy and rearrange, the
  instruments down the side (and any sound from the sound maker brought in), play from the start
  or from the cursor with a play head, and write the song as a WAV file.
- Music for the games: the title screen, Ember Banners, Ember Front and Ember Hold, Ember Climb,
  Ember Crypt and Ember Delve, and the card table each have a song, written as tracker files in
  `hearthglyph/games/songs/`, played round and round under the game and stopped when it ends.
  Options has a Music volume, `GameSettings().music` is the music kept at it, and
  `Music.set_volume` changes it as it plays.

### Changed

- The website shows Kindle in the colours of the theme it's in: the icon, the favicon and the
  banner turn icy blue in frost, old gold in brass and silver in mono, and in cyber Kindle is
  neon magenta between cyan brackets, and the flame on the theme button glows in the theme's own
  colour. `scripts/make_brand.py` makes the pictures from the originals. A little kindling flame
  of hearthglyph's own sits beside API in the header, in the theme's colours too, and a PyPI
  button beside GitHub: a crate of kindling with its flame rising out, hearthglyph's own too.

## [0.16.0] - 2026-12-23

Real-time strategy. Units are chosen with a click, a box or a control group and given orders, and
move as a crowd in formations on a shared flow field, under fog of war. Harvesters bring in ore,
gold and crystal; bases grow with power, production and a tech tree; weapons meet armour, and
veterans, medics, hackers, carriers, ships and a storm spire join the fight across swamp, snow and
lava. Every kind of unit, building, weapon and ground is data in one rules file, edited in the unit
editor, and maps are painted and mirrored fair in the map editor. A computer opponent plays at five
levels, and missions add briefings, objectives and triggers, tower defence among them. Up close,
every unit is a hand-drawn pixel sprite and every building has its own drawing, and every shot has
a sound made by the synth. Ember Front, a campaign of four missions and skirmishes, is made with it,
and the strategy template and tutorial 25 let you make your own.

### Added

#### The battlefield

- Real-time strategy, to begin with: `hearthglyph.engine.rts` has `Field`, a battlefield of
  units on a map of tiles moved a fixed step at a time, and their orders: move, attack,
  attack-move, patrol, guard (a spot or a unit), hold and stop, queued as waypoints if you like,
  with groups spreading out round where they're sent. Idle units take on who comes near and go
  back; anyone hit hits back; a barracks makes units and sends them to its rally point.
  `Selection` chooses units by a click, a box or their kind, with control groups 1 to 9.
  `hearthglyph rts` is the strategy lab to try it in.
- Moving as a crowd in real-time strategy: formations (loose, line, column, box, wedge, with
  shorter reach in front), one shared flow field for a group instead of a path each, steering
  round units in the way, friends giving way, and keeping to the slowest one's pace. A hundred
  and twenty units cross a bridge at about 1.5 ms a step.
- Fog of war in real-time strategy: each side sees what its units see, past rock and woods, and
  remembers what it has explored; units only take on what their side can see. The strategy lab
  draws the fog, remembers enemy buildings, and has a minimap you can click to look and
  right-click to send units.
- Kinds of ground in real-time strategy, as data: grass, dirt, road, rock, deep water, shallows,
  woods and ore, and now swamp, lava (which burns), volcanic rock, ash, snow, ice, desert sand and
  cliffs, each saying whether it can be walked, how slow it is, whether it can be built on or seen
  past, whether it burns and whether it's a liquid. Your own go in the rules file; the unit editor
  has a list for them and the map editor paints with them.
- Resources in real-time strategy, as data: ore and gold veins brought in as money, and crystal
  kept as its own store, each on its own ground. Kinds can cost crystal as well as money (the
  new lancer does), harvesters and refineries can keep to some resources, and harvesters go for
  money first unless sent to dig something else (a right-click in the strategy lab). The unit
  editor has a list for resources, and the sidebar shows each store.
- Ships and water in real-time strategy: kinds move on land, on water or both, each with its own
  paths; buildings can be made to stand by water; the shipyard launches gunboats and hovercraft.
  Maps count sides joined only by water as reachable when something can sail, and units no
  longer slip onto ground they can't be on when there's no way to where they're sent.

#### Bases, fighting and the computer

- Money, harvesters and bases in real-time strategy: harvesters dig ore and bring it to a
  refinery; buildings take up ground, make and use power, and make units and other buildings in
  a queue, paid for up front and slower on low power; buildings made are placed near your
  others; a tech tree of what needs what; and kinds of unit as plain data, in a file if you
  like. The strategy lab has a sidebar with money, power, the minimap and what to build.
- Fighting in real-time strategy: weapons against armour (blades, arrows, shells and bolts
  against none, light, heavy and buildings), shots you can see flying, splash from tank shells,
  and turrets that fall quiet on low power. Rangers, tanks and turrets join the sample sides.
- Weapons and armours of your own in real-time strategy: they're names in a table a field can be
  given, checked by `check_versus`, and kept with the kinds of unit in one rules file
  (`rules_to_data`, `load_rules`, `save_rules`).
- The computer's side in real-time strategy: `hearthglyph.engine.commander.Commander` plays a
  side by the same rules as you: it builds by its build order, keeps its harvesters and power
  up, saves for what it needs, scouts, defends its base and attacks in growing waves, at five
  levels. The strategy lab plays against you, and says when a wave is coming and who's won.
- Veterans in real-time strategy: units rise to veteran and elite as they beat enemies, hitting
  harder (and, elite, healing). Kinds of unit carry a title, a description and a role; weapons
  and armours have descriptions in the rules file; each side has its colours. In the strategy
  lab, `z` lets the computer play both sides to watch.
- Specialists in real-time strategy: the medic heals soldiers near by; the sniper's rail rifle
  and the rocketeer's rockets (new weapons, rail and rocket); the hacker takes a vehicle, ship or
  turret over for 45 seconds; the APC carries six soldiers (`board`, `unload`); the quick buggy
  sees far; and the armory, which the sniper, rocketeer and hacker need. Each has its own sprite.
- Superweapons in real-time strategy: a building that charges for a while, then strikes
  anywhere for heavy damage in a blast. The storm spire (2000 money and 200 crystal) strikes
  every three minutes; the computer builds one when it's rich and aims it well, and the strategy
  lab fires yours with `u` and warns you when theirs is charged.

#### Up close

- Real-time strategy up close: the strategy lab zooms in (`=` and `-`) to 2×, 3× and 4×, where
  units are hand-drawn pixel sprites in plated energy armour, grey with their side's colour as
  trim, glowing visors and energy cells and a shadow (standing, moving, firing and dying, seen
  from the side, front or back as they go), and buildings are plated with glowing windows. Shots
  have their own looks and trails, and fights have cyan muzzle flashes, sparks, debris, smoke and
  blasts at every zoom.
- Buildings up close in real-time strategy: each building has its own drawing (a command post
  under a glowing dome, a glowing sphere in struts, tanks and pipes, a fenced yard with a flag, a
  saw-tooth factory with a robot arm, a bunker, a slipway under a gantry crane, the storm spire,
  a twin-barrelled turret that turns to fire, and the tower-defence towers), grimed, scorched and
  burning as they're hurt. The tank is redrawn as a siege tank and the harvester with a glass
  tank of ore and a drill.
- Sounds for real-time strategy, all made by the synth: each weapon firing, hits on each kind
  of armour, soldiers, machines, ships and buildings dying, the clicks of choosing and ordering,
  units and buildings ready, and warnings (under attack, low power, their superweapon ready, a
  wave coming). `hearthglyph.bench.rtssounds.Soundboard` plays the few that matter most each
  frame, louder near what's on the screen and from its side, and nothing from the fog. The
  strategy lab, missions and tower defence have them (`n` turns them off), and a medic starting
  on a soldier is the field's `"healing"` event.

#### Missions and tower defence

- Missions in real-time strategy (`hearthglyph mission [mission.json]`): a map, a briefing,
  objectives (destroy, protect, survive, reach, gather, build; optional or hidden) and triggers
  (after a time, every so often, when units enter an area, when something tagged is destroyed or
  an objective's done, when a side's down to a few) that say things, send in units, give money,
  reveal objectives, or win and lose, all as data. The map editor tags things for them, and a
  sample mission, "Hold the crossing", comes with it.
- Tower defence (`hearthglyph defence`): "The long road", six waves down a winding road to your
  gate, with a workshop that builds watchtowers, cannons and boltcasters beside it. Missions
  gained what it's made of: a `hold` objective with lives, waves that trickle in (`gap`),
  bounties for kills, building anywhere off the road, and no fog.

#### Workshops

- The unit editor (`hearthglyph unitedit [rules.json]`): a strategy game's units, buildings,
  weapons and armours in one rules file, with renames followed through, who beats whom one on
  one, each building's place in the tech tree, and `g` to try a unit in the strategy lab.
- Maps of your own in real-time strategy: `BattleMap` holds a map's tiles, each side's start and
  money as data, says what would spoil a game on it, and mirrors part of it to make it fair: east
  onto west or west onto east, north onto south or back, turned half round, or one quarter onto
  all four corners for four sides.
  The skirmish map editor (`hearthglyph rtsmap [map.json [rules.json]]`) paints the ground, puts
  down each side's start with rally points, and plays the map against the computer.

#### Ember Front and your own

- Ember Front (`hearthglyph front`), real-time strategy made only with the strategy engine: a
  campaign of four missions (a base and a squad; medics and an APC over a guarded ford; rocketeers
  and hackers against a tank works; a storm spire) and skirmishes on any map, either side, against
  the computer at five levels, with best times and achievements. The strategy lab's scene takes
  `team`, `on_over` and `lab=False` for games like it.
- `hearthglyph new my-game --template strategy`: a real-time strategy game made of files, with
  two maps, a mission, rules with a unit of its own (the mortar), skirmishes against the computer,
  best times, the map and unit editors, and its tests.
- Tutorial 25, "Real-time strategy of your own": the bridge at Emberford, a map as text, a unit of
  your own, a mission with waves, a skirmish on the same map, and the files for the editors.

## [0.15.0] - 2026-12-21

True 3D. A software renderer in pure Python draws textured, lit and fogged triangles with a depth
buffer on the pixel canvas; models with moving parts are OBJ files, built from simple pieces in the
model editor; worlds of blocks, slopes, stairs, doors and lifts are walked, climbed and jumped
about in first person, with props and skies, and kept as level files made in the 3D level editor.
Weapons and enemies that hunt you turn a level into a fight, with kinds of damage, summoners and
keys carried, edited as an armoury with the sums of each fight and an arena. Ember Hold, three
levels from the Ash Road to the Cinder Warden, is made with it, and the shooter template and
tutorial 24 let you make your own. The website puts the docs online and plays the toolkit in the
browser.

### Added

#### The renderer

- True 3D on the pixel canvas, in pure Python. `hearthglyph.engine.render3d` has a `Camera3D`
  that looks any way (turn, move, orbit, look at a point) and a `Renderer3D` that draws
  `Object3D` things as triangles with a depth buffer: back faces left out, anything too near cut
  off cleanly, flat or smooth (Gouraud) shading from one far-off light. A few hundred triangles
  at 100 × 30 cells take about 10 ms a frame.
- `hearthglyph.engine.mesh3d`: a `Mesh` of coloured faces to build, transform, recolour and join,
  and ready-made ones: box, cube, the other four regular solids, sphere and torus.
- `hearthglyph.engine.math3d`: `Vec3`, and `Mat4` with moves, turns, scales, look-at, perspective
  and inverses.
- Textures, lamps and fog in 3D. A mesh's faces can wear `Texture`s (the sector engine's
  `bricks()`, `planks()` and the rest, or your own), drawn in true perspective, with see-through
  squares left out. `Renderer3D` takes `lights` (`SunLight`, `PointLight`), `fog` with
  `fog_start` and `fog_end`, and `textures=False` to compare. `Object3D(glow=True)` ignores the
  light, for lamps and flames.
- More 3D shapes: `cylinder` (cones and tapers too), `heightfield` for ground from rows of
  heights, and `hills` for land from noise, coloured by height.
- `lathe` (a profile spun round, for pots and columns) and `lump` (rocks, bushes, treetops).
- `brickwork()`: a finer brick texture with lit edges and shadows, for walls seen close to. The
  3D gallery's columns wear it, between stone bases and capitals.
- `Renderer3D(skip_hidden=True)` draws the nearest things first and leaves out whatever is wholly
  behind them, so big levels stay quick. `Object3D.light` dims one object.
- `hearthglyph 3d`: a gallery of spinning solids, flat and smooth shading side by side, shapes
  passing through each other (with the depth buffer to look at), a field of pillars to fly
  among, a textured crate, globe and column, a dark hall with two lamps going round it, and
  hills in the haze.

#### Models, props and skies

- 3D models. `hearthglyph.engine.model3d` has `Model3D` (named parts with pivots and parents,
  materials with colours and textures), `Clip3D` keyframe animations, and `Actor3D`, which plays
  them, easing from one to the next. The file is an ordinary OBJ, with the parts' joints,
  colours and clips in comment lines other programs skip, so models from other programs load as
  they are (with the colours of their `.mtl`). Three samples: a golem, a chest and a windmill.
- `hearthglyph models [FILE.obj]`: the model viewer. Turn it, play and step through its clips,
  pick out its parts; the file is read again whenever it's saved.
- `hearthglyph modeledit [FILE.obj]`: a 3D model editor. Build items and buildings from boxes,
  bricks, wedges, cylinders, cones, balls, rings, roofs, arches and rocks, in the same four views
  as the level editor; turn, mirror, colour and texture them, and walk round the result. The
  file is an ordinary OBJ model.
- `hearthglyph.engine.kit3d`: `Kit3D`, a model as a list of such pieces, with what's solid and
  what gives light worked out, and ten to start from, among them a cottage, a trunk, a water wheel and a skeleton.
- Models you build can move. `hearthglyph modeledit` has parts, joints, thirteen ready-made movements
  (swing open, lift the lid, spin round…) and keys of your own on a timeline; `Kit3D` has `animate`,
  `joint` and `key`. In a level a movement plays all the time, when someone comes near, or when it's
  used: `Gadget3D` is a chest, a door or a lever that opens and shuts, and can work a door elsewhere.
- 3D props. `hearthglyph.engine.props3d` has eighteen things to stand in a world, each a model with
  textures and the solid shape you bump into: barrels, crates, pots, statues, oaks, pines,
  bushes, grass and flowers, boulders, bones, burning torches, lamp posts, wells, timbered
  houses, fences, banners, keys and a beacon. `World3D.place` puts them, or any model or mesh, in a world, and
  `World3D.from_level` uses them where a level has flat pictures of the same things.
- `hearthglyph.engine.surfaces`: fifteen textures with lit edges and shadows, including stonework,
  cobbles, rock, plaster, timber framing, roof tiles, bark, leaves and iron.
- `hearthglyph.engine.sky3d`: skies for 3D worlds, with a sun or moon, drifting clouds and stars,
  and four ready-made (day, overcast, dusk, night). Painted only where nothing covers them.

#### Worlds and levels

- 3D worlds. `hearthglyph.engine.world3d` has `World3D`, made of solid `block`s, `ramp`s and
  `stairs` (or any convex mesh), with floors above floors; `Mover3D`, who walks, slides along
  walls, climbs steps and slopes, jumps and falls; `trace`, `ray` and `sees` to ask what's in the
  way; `Sprite3D` for pixel art that faces you; lamps and a sky. `World3D.from_level` and
  `from_dungeon` turn the sector levels and text dungeons you have into true 3D.
- `hearthglyph world [DUNGEON.txt]`: a yard with a tower to climb, a bridge to walk under and
  over and a pit, the sector gallery's keep, and the Ember Cellar, or a dungeon of yours.
- Doors and lifts in 3D worlds: `door3d`, `lift3d` and `Machine3D`. They carry and push whoever is
  in the way, open again rather than shut on someone, and can need a key. `World3D` has `use`,
  `take`, `drop`, `zones` and `on_change`, and `World3D.from_dungeon` makes a dungeon's doors, lifts,
  keys and way out work.
- Levels in 3D as files. `hearthglyph.engine.level3d` has `Level3D`, a list of things in a JSON
  file that builds into a `World3D`, and `LevelWalk3D`, a scene to play one: keys, locked doors,
  notes and a way out. `hearthglyph world lantern-keep` is the sample.
- `hearthglyph worldedit [LEVEL.json]`: a 3D level editor, with the level from above, the front,
  the side and in 3D at once. Put down blocks, rooms, holes, ramps, stairs, doors, lifts, props,
  lamps and keys with the keyboard or the mouse, drag them about and stretch them by their
  corners, change their settings, take the roofs off, and play it with `F5`. `?` explains it.
- 3D levels can use your own models: any OBJ file in the level's folder is a prop.

#### Fighting in first person

- First-person fighting in 3D levels. `hearthglyph.engine.shoot3d` has `Shooter3D`, a scene with a
  sword, a crossbow and a fire staff in your hand, skeletons, wisps and golems that see, hear and hunt
  you, health, ammunition, reloading and things to pick up; `Battle3D`, the fight by itself; and
  `Weapon3D` and `FoeKind3D` for your own. Aim with the mouse or the keys, with some help, which `h`
  changes. `hearthglyph shoot` plays the Bone Cellar.
- 3D levels can have `foe`, `weapon` and `supply` items, and the level editor puts them down.
- Weapons and enemies of your own as a file. An `armoury.json` beside a 3D level adds to the ones there
  are, or changes them (`hearthglyph.engine.armoury3d`). `hearthglyph armouryedit` edits it: each
  one's model, how many hits and seconds a fight takes, and an arena to try it in.
- Kinds of damage in 3D fights: weapons cut, pierce, hit blunt or burn (`Weapon3D.hits`), and enemies
  take more or less of each (`FoeKind3D.takes`). The armoury file and editor have both.
- Enemies in 3D can summon others as they're hurt (`FoeKind3D.summons`, `summon_at`), and a level's
  enemy can carry a key it drops when beaten (`carries`). Both are in the armoury and level editors.
- Enemies further off than `SEEN` (36 m) aren't drawn, and their ways to you share the work each
  frame, so open levels stay quicker.
- `Trail3D`: the way to someone who moves, through a 3D world, for any number of followers.
- `Campaign3D` plays 3D levels one after another, and what you have comes with you.
  `WorldEditor(play_with=)` plays a level in your own scene.
- `o` while playing a 3D level changes its controls: arrow keys or WASD, any key for any action, what
  the mouse does and how fast you turn. `Controls` can have whole `layouts` to choose from, and
  `GameOptions` keeps a game's own settings and shows them in the `SettingsScene`.

#### Ember Hold and your own

- **Ember Hold** (`hearthglyph hold`, and in the title menu): first person in true 3D, from the Ash Road
  through the Cinder Halls to the Cinder Warden's forge. It has its own ash wolves, spiders and a black
  widow queen, four kinds of wraith up to a wraith king, a war axe and a maul, and achievements and
  best times. The Forge's door shuts behind you, and the Warden's stone hardly feels bolts. A guard
  golem keeps the gate key and calls shades to help it, the village is of stone, a hidden shrine in
  the Cinder Halls holds a cinder lord, and the Warden is a golem titan.
- `hearthglyph new NAME --template shooter`: a first-person fighting game to start from, with two
  levels, an enemy and an axe of its own, best times, achievements and tests.
- Tutorial 24, "A fight in true 3D" (`docs/tutorials/24-smithy.md`, `examples/t24_smithy.py`):
  the Cold Smithy, with a beetle and a hammer built from pieces in code, kinds of damage, and a
  golem that summons beetles and carries the key to the back gate.

#### The toolkit

- `HeldKeys.settled(key)`: is a key surely held, not only maybe?
- Without key releases (Apple Terminal), a tapped turn key in 3D turns a little, not for half a second,
  and walking carries on while you turn.
- The monster and loot editors, and the new one, take clicks and the wheel, and scroll when the window's
  too small for every field.

#### The website

- The website, [ethicsyber.github.io/hearthglyph](https://ethicsyber.github.io/hearthglyph/), built
  from the repo's own docs by `scripts/make_site.py` and published by a GitHub Pages workflow on
  every push. Every guide, tutorial and reference is a themed page with a sidebar, contents and
  search; the API has a filter; topic pages cover apps, pictures and sound, games, making games,
  and networking, with GIFs of each; the security track (capture 2.0, scanning, the firewall, the
  SIEM) has pages ready to fill in. It wears the toolkit's own themes, read from
  `term/theme.py`, with a picker. The play page runs the real package in the browser under
  Pyodide (`site/play/bridge.py`): the launcher, the showcase, games, workshops, galleries and
  workbenches, and code you write yourself, drawn into a terminal made of HTML.
- The public roadmap plans phones and tablets: on-screen keys and touch gestures for the play
  page, a phone layout, the toolkit on phone terminals, and a play page that works offline.

### Fixed

- `ctrl+z` undoes in every editor. In a real terminal the system took it first and stopped the
  program. Programs now get it as a key, and it still suspends them if they have no use for it.
  `Terminal.session(suspend_key=False)` and `Terminal.suspend` do this for programs of your own.
- Pixel canvases are drawn onto the screen about twice as fast in every mode but `half`, so
  galleries and games that use them spend 20 to 50% less time on each frame.
- Textures in 3D that are too far off for each square to have a pixel are averaged down first, so
  thin lines such as mortar no longer come out thick in some rows and vanish in others, staying
  put on the screen as the thing turns (the windmill showed it). `soften=False` turns it off.
- The play page no longer stops with "dt can't be negative" when the browser's frame clock jumps
  backwards (as a test rig's fake clock can): a step that isn't a sane forward one counts as none,
  in the page and again in the bridge, and a long pause is a short step.
- The website's styles, scripts, the play page's bridge and wheel carry a hash of their
  contents in their addresses, so a new deploy is picked up without clearing the cache.
- On phones, a tap on the play page lands on the cell under your finger: the page asks the
  browser which character is there instead of dividing by a measured width (fonts fall back
  and round on phones, so that drifted), works from pointer events (touch, mouse and pen),
  acts on the first tap, doesn't scroll the page while you play, and fits the terminal to
  narrow screens.
- The play page times frames with `performance.now()` instead of the browser's frame
  timestamp (Safari's jumps about), and counts an odd reading as an ordinary frame, so
  play in Safari no longer crawls.
- After a program on the play page stops with an error, Restart (or Enter) starts it again;
  before, only reloading the page would.

## [0.14.0] - 2026-12-20

Worlds and minds. Pathfinding (A*, Dijkstra maps and flow fields, for chasing, fleeing and
flanking), seeded generators for rooms, caves, terrain and maps learnt from an example, behaviour
trees and utility AI, loot with rarities and random affixes, generated names, overworlds and
towns, quests made from templates and townsfolk who keep their day. A turn-based roguelike engine
ties them together, and Ember Delve, a roguelike under a town, is made with it; the roguelike
template, the monster and loot editors and tutorial 23 let you make your own. Ashen Deep takes up
the new field of view, generation and pathfinding, and the realm keeps Kindle's ember look
whatever theme you choose, with see-through talk boxes.

### Added

#### Pathfinding, generation and minds

- Pathfinding (`hearthglyph.engine.paths`): a `Grid` (from text rows with slow cells, a
  function, or engine `Tiles`; four or eight ways, never cutting a wall's corner); `astar` for
  the cheapest path (cells to treat as blocked, a limit); `DijkstraMap`, every cell's cost to the
  nearest of its goals, with `step` and `path` downhill, `flee()` for running away round corners
  and out of dead ends, `combine` to weigh maps together, extra costs and a reach; `FlowField`, a
  direction for every cell, for crowds; `flank`, a map each for hunters that share out the ways
  round; `chase_step`, `path_cost`. The pathfinding gallery, `hearthglyph paths`: hunters by A*,
  flankers, rabbits fleeing and a crowd on one flow field, with the maps and their directions,
  walls added with a click, turns or real time.
- Procedural generation (`hearthglyph.engine.generate`), every map from a seed you can share:
  `rooms` (a BSP tree of rooms joined by corridors, with doors and loops), `caves` (a cellular
  automaton; keep the biggest cave or tunnel between them all), `terrain` (fractal noise for
  height and moisture: seas, sand, grass, forest, hills, mountains, snow, and islands), and
  `learn` / `wfc` (wave function collapse: more of whatever an example drawing shows). A `Map`
  is text rows with its rooms, start and exit; `ends` puts the start and exit as far apart as
  walking goes, `place` scatters things, `regions` finds the open areas. The generator lab,
  `hearthglyph genlab`: each generator's settings, seeds flipped forward and back, the walk from
  start to exit, saving the map and copying the Python that makes it.
- Minds (`hearthglyph.engine.minds`): behaviour trees (`Sequence`, which can re-check its
  front every tick, `Selector`, where a higher branch interrupts the one running, `Parallel`,
  `Random`, `Condition`, `Action` with a stop hook, `Wait`, and `Invert`, `Succeed`, `Repeat`,
  `Cooldown`, `Timeout`), ticked with a `Blackboard` that keeps the time; `build` makes a tree
  from nested lists, so trees can be data; `Tree.trace`, `doing` and `text` show what ran. Utility
  AI: a `Reasoner` scores `Choice`s from `Consideration`s bent through a `Curve` (linear, power,
  logistic, step, bell), with compensation for many considerations, loyalty to the current
  choice, and an optional weighted pick among the best. The minds gallery, `hearthglyph minds`:
  guards that patrol, chase, search and run off to heal, with their tree lit up as it runs, and
  goblins weighing hunger, greed and fear with every choice's score shown.

#### Loot, places and quests

- Loot (`hearthglyph.engine.loot`): a `Forge` of `Base`s (a sword, a ring, a pile of potions),
  `Rarity`s (common to legendary by default: how often, how many affixes, how much stronger,
  from which level) and `Affix`es (prefixes and suffixes with stat ranges, the kinds they fit,
  a group so a sword gets one element, a level they start at) makes each `Loot`, named by its
  first prefix and suffix (*Keen Sword of the Fox*). A `LootTable` rolls weighted entries of
  bases, `Gold`, nothing or other tables, with things that always drop, luck that tilts rarities
  rarer, and gold that grows with level. Seeded throughout; forges, tables and finds save to
  data and back. The loot gallery, `hearthglyph loot`: a rat, a chest and a boss, by level and
  luck, with each rarity's odds and a thousand rolls counted.
- Places (`hearthglyph.engine.places`): `Names` learns how example names are spelt (a Markov
  chain over letters) and makes new ones in the same style, never an example or one cut short;
  `NAME_STYLES` towns, people, dwarves, elves and beasts. `overworld` makes an island, settles
  named towns on good ground apart from each other, and joins them with roads that go round
  mountains and cross water by the shortest bridges, the best-joined town the city. `town` lays a
  town out: a market square with a well, crossing streets (more for bigger towns), and buildings
  with doors onto the street, each with a job (inn, smithy, shop, temple, bakery, stables, guild,
  homes) and a name (*The Crooked Kettle*, *Wren's house*). All seeded. The atlas,
  `hearthglyph atlas`: names in each style, a world to walk round, and any town's streets with its
  buildings listed.
- Town life (`hearthglyph.engine.townlife`): `TownLife` gives a generated town its people (one
  for each home, more with `folk`), each with a job at one of the trades (innkeeper, smith,
  shopkeeper, priest, baker, groom, guildmaster; farmers, children and elders besides) and a
  `Schedule` of `Activity`s: sleep at home, work, lunch in the square, a drink at the inn. A
  clock moves on with `advance`, and everyone walks the streets by pathfinding, leaving early
  enough to arrive on time; `where` says where someone is in words.
- Quests (`hearthglyph.engine.questgen`): a `Quest` is `Stage`s (have, beat, reach, talk,
  bring) checked in order against a `Progress` you keep (`got`, `beat`, `reach`, `talk`,
  `follow`; kills, visits and talks count only from when a stage began), moving from new to
  active to ready to done, with a log. `make_quest` fills a `Template` (fetch, deliver, hunt,
  find, escort) from your world's `Ingredients` and writes the giver's words; gold grows with
  level, and a loot table can add a find. `QuestBoard` pins up several from different people.
  Seeded, and saved to data and back. The atlas gains two pages: a town's day, with the clock
  running and anyone's schedule, and its notice board, to take quests on and play them through.

#### The roguelike

- The roguelike engine (`hearthglyph.engine.rogue`): a `Run` holds the rules with no drawing
  (a `Hero`, `Floor`s made as you reach them, monster `Kind`s that grow tougher with depth, each
  `Actor` thinking with `MONSTER_TREE` on a behaviour tree, loot from a forge and tables, a
  prize to bring home, hooks for a town), and a `RogueScene` plays one: the map round the hero,
  their gear, what's in view, the log and the pack.
- Ember Delve (`hearthglyph delve`, and in the title menu): a roguelike under a town. Six floors,
  new every game, rooms and caves by turns; field of view with remembered tiles; rats, bats,
  slimes, goblin packs, skeletons and wisps that sleep until they see you, chase you by
  pathfinding, and (some) run off when hurt; the Cinder Warden on the sixth floor guarding the
  Ember Heart, to carry back up. Loot with rarities and affixes to wear; potions; levels. The
  town above keeps its day, its people give jobs (hunts below, errands in town), the inn rests
  you and the shop sells potions. Records and achievements kept.
- `RogueGame.run(seed, rules=...)` plays a game's data by rules of your own (a `Run` subclass),
  and passes other keywords on (`hero=`, `on_event=`); `RogueGame.scene` passes them on too.

#### Workshops and your own

- `hearthglyph new NAME --template roguelike`: a roguelike made of three files (`game.json`,
  `monsters.json`, `loot.json`) with its tests. The roguelike engine reads such a folder
  (`load_game` → `RogueGame`) and writes it back (`Kind.to_data`, `save_monsters`, `save_loot`;
  `tables_to_data` and `tables_from_data` keep shared loot tables shared); `fight_odds` says how a
  fight with a monster tends to go on a floor. A run carried out of the first floor with the prize,
  in a game with no town, now wins.
- The monster editor (`hearthglyph monsteredit [monsters.json]`): every monster's numbers, with
  the odds of a fight on each floor it lives on as you change them, and `g` to try it in a real
  fight. The loot editor (`hearthglyph lootedit [loot.json]`): bases, affixes and rarities, each
  base made at every rarity, and drops rolled from the tables as you edit. Both check every
  change, undo and save.

#### The toolkit

- `Scene.theme`: a scene can draw in a theme of its own (a name or a `Theme`), whatever theme is
  current; dialogs and toasts over it with no theme of their own take it on
  (`App.scene_themes(stack)` says which each scene gets).
- `panel(..., glass=0.8)`: a see-through panel that lays its colour over what's beneath instead
  of a solid fill. Pictures beneath show faintly through; letters beneath are wiped, so they
  can't mix with the panel's own text.

#### Documentation

- Tutorial 23, "A roguelike of your own" (`docs/tutorials/23-roguelike.md`,
  `examples/t23_warrens.py`): the Candle Warrens, with Pell the chandler. Monsters, things and
  loot tables as data; a candle that burns down and shrinks Pell's sight, added by subclassing
  `Run` and `Hero`; the wax in the side panel; each fight's odds; the game saved as files for
  the monster and loot editors.

### Changed

- Ashen Deep and the realm use the new pieces: `TileMap.fov` and `line_of_sight` are the
  toolkit's symmetric shadowcasting (whoever you see can see you), `TileMap.path` is the engine's
  A* (`TileMap.grid()` gives the map as an engine `Grid`), and `bsp_dungeon` and `cave` are made
  by the engine's rooms and caves generators, so the Deep's two floors are laid out afresh.
  A chasing monster that loses sight of you now goes to where it last saw you before it wanders
  off (`Entity.seen`); bosses and named foes (`Guard`) still keep to their posts.
- The realm (Ashen Deep and other adventures) keeps Kindle's ember look whatever theme is
  chosen (`realm.ui.REALM_THEME`, through `Scene.theme`): with the cyber theme on, its boxes were
  neon. Talk, sign and quest boxes are see-through (`GLASS`), and the map behind a box is now
  darkened, colours and all, where before only its text was dimmed and the pixel map stayed bright.
- SVG screenshots keep a run of text together across colours too close to tell apart (dim text
  over a see-through panel was split into pieces that some renderers spaced out).
- The colour workbench's `ColorsScene.theme()` is now `theme_colors()` (`theme` names a scene's
  theme now).

## [0.13.0] - 2026-12-20

Fighting games. A fighting engine counts every move in frames (startup, active, recovery,
hit and hurt boxes, stun, pushback) and reads buttons, motions such as quarter circles and
charges, cancels, combos, juggles, throws and supers; fighters are files with pictures drawn from
joint angles. On it come versus against the computer at eight levels or a friend, stages with
parallax, a sidestep lane, training mode, character select, an arcade ladder with a boss and
endings, combo trials and saved replays, and the workshops to make them: the frame-data lab and
the move, fighter and stage editors. The showcase is Ember Duel, four fighters and the Cinder
Warden in the Kindle world, made from files; `hearthglyph new --template fighter` starts one of
your own, and tutorial 22 builds one in code.

### Added

#### The fighting engine

- Fighting-game frame data (`hearthglyph.engine.fight`): a `Move` is `startup`, `active` and
  `recovery` frames (at 60 a second) with hit boxes, its own hurt boxes if it changes them,
  `damage`, `chip`, `hitstun`, `blockstun`, `pushback`, `block_push`, `hitstop`, a `guard`
  (`mid`, `low`, `overhead`, `unblockable`), `crouching`, `knockdown` and `advance`;
  `phase(frame)`, `total`, `on_hit()` and `on_block()` for the advantage; `to_data`/`from_data`.
  A `Box` is placed from a fighter's feet and turns with them. A `Character` has standing and
  crouching hurt boxes, a push box, walking speeds and its moves (`with_moves` adds more).
  `Fight(a, b, width).step(intent_a, intent_b)` plays a frame: walking, crouching, guarding by
  holding back (holding your ground when an attack is coming), moves frame by frame, hits and
  blocks with hitstun, blockstun, chip, pushback (the attacker slides back off a wall),
  hit-stop, knockdowns, trades, combos and knockouts, each in `events`. `TRAINEE` is a sample
  fighter with a jab, a kick, a low sweep, an overhead and a heavy.
- Buttons, motions and combos for fighting games: an `Intent` carries a `button`, and a
  `Character`'s `normals`, `crouch_normals`, `commands` (`Command(motion, button, move)`: motions
  in numpad notation such as `"236"`, `"623"`, `"[4]6"` for a charge, `"66"` for a dash, with
  arrow `label`s) and `throw_button` turn it into a move. An `InputLog` per fighter keeps the
  last two seconds: a button pressed up to `BUFFER` frames early still comes out, motions are
  read over `WINDOW` frames (leniently: `"23"` makes `"236"`, and forward, down-forward,
  down-forward makes `"623"`; each step can be held as long as you like, the window counting
  from where one step starts back to the one before), and inputs during hit-stop count.
  Moves gain `cancels` (into named moves, or `"specials"`), `launch` (into the air, juggled until
  `JUGGLES` hits), `invuln` (no hurt boxes as it starts), `throw` (unblockable, catches only
  someone standing about, broken by pressing throw within `BREAK` frames or throwing at the same
  moment); hits in a combo do less (`SCALING`). New events `grab`, `throw`, `tech`. The sample
  fighter has buttons, three specials, an overhead, a throw and dashes.
- Fighters as files: `Character.to_data`/`from_data`, `save(path)` and `Character.load(path)`
  (body, moves, buttons, commands and pictures in one JSON file); `hearthglyph frames
  FIGHTER.json` puts one in the lab.
- Fighters' pictures (`hearthglyph.engine.fightart`): a `Pose` of joint angles drawn by
  `draw_pose` as a jointed figure in pixel art, in a `Look`'s colours and build; `Art` holds the
  frames, a palette, the pictures for each state (`states`) and for each move's startup, active
  and recovery (`moves`), with `pose_for`; `POSES` and `sample_art()` give the sample fighter
  twenty-six poses. `Fighter.sprite()` picks the picture for this frame. The lab draws the
  fighters as pictures (the dummy tinted), with the boxes as outlines over them, and follows them
  along the stage.
- Compact fighter files: `Character.save(path, compact=True)` (and `to_data(compact=True)`)
  leaves out the pictures drawn from poses, which are drawn again when the file is read: a
  tenth of the size.
- A sidestep lane for 3D-style fights: `Fight(..., lanes=True)` (and `Match`, `VersusScene`,
  `hearthglyph versus --lanes`) lets fighters step into the screen (`Intent(side=1)`, up) or
  out of it (`side=-1`, or down tapped twice). Each fighter has a depth `z`; a move is aimed
  where the other one was as it started, and misses if they're more than `LANE` out of line by
  the time it lands, unless it `tracks` (`Move.tracks`: the sample fighter's sweep, heavy and
  Inferno do). Fighters square up again when they're not attacking. The computer steps away from
  slow straight attacks it sees coming, now and then on its own, and answers a sidestep with a
  move that tracks. The one further in is drawn higher, with a shadow at their feet. The move
  editor has the tracks setting.
- Fighting stages (`hearthglyph.engine.stage`): a `Stage` is a sky, a floor (colours and a pattern:
  boards, tiles, stone, grass) and `Layer`s that scroll at their own depth: a sun or moon, stars
  that twinkle, hills, bands across the stage (water with waves, planks, paper screens, bricks)
  and props from `PROPS` (lantern, gate, tree, house, boat, banner) that can repeat; as data
  (`to_data`, `save`, `load`, `stage(name or file)`). Five built in (`STAGES`): Dusk Road, Lantern
  Shrine, Night Harbour, Snow Peak, Ember Village. `hearthglyph versus --stage NAME|FILE`, and
  `VersusScene(stage=)` (the match is as wide as the stage). The stage editor,
  `hearthglyph stageedit [STAGE.json | NAME]` (`bench.stageedit.StageEditor`): the layers back
  to front and each one's settings, colours turned or typed, layers added, removed and
  reordered, the view scrolled to see the parallax, a fighter standing in for scale, start from
  a built-in stage, F5 to fight on it, undo, save.

#### Ways to play

- Versus (`hearthglyph.engine.versus`, `hearthglyph versus [P1.json [P2.json]]` with `--level 1-8`,
  `--two` for two players on one keyboard, `--watch-cpu`): `Match` runs rounds with a timer
  (calls between them, the round to whoever has more health at time up, draws give both a
  round, meter carried over) until someone has enough; `Cpu` plays a side at levels 1–8 (reacts
  after a delay, blocks high or low, punishes what it blocked, keeps to its moves' range, combos
  off a hit, throws, breaks throws, spends a full meter); `VersusScene` shows it with health bars,
  meter, timer and round wins, calls from the announcer, sparks where blows land, a shake for
  heavy ones and sounds, a pause, rematch and the same fighter in other colours on the right.
  Meter in the fight engine: `Move.meter` (a move that costs it), `Fighter.meter` up to `METER`,
  built by landing and taking hits (`METER_GAIN`), a `("super", i)` event; the sample fighter
  has a super, `236236 c` Inferno; the frame lab keeps your meter full.
- Training mode, `hearthglyph training [FIGHTER.json]` (with `--stage`, `--lanes`;
  `engine.training.TrainingScene`): a fight with no timer, rounds or knockouts against a dummy
  that stands, crouches, blocks everything, blocks low, blocks after the first hit, blocks now
  and then, or fights back; throws broken or taken; health that comes back once a combo's over
  (or stays down), meter kept full (or as earned); hit and hurt boxes over the pictures; the
  dummy recorded while you drive it and played back over and over; reset to the middle or the
  corner. Shown: your last move's advantage played out (and the book's if they differ), your
  combo and its damage, and your inputs. `VersusScene.hints()` and `rounds_shown` for scenes
  built on it.
- Character select, `hearthglyph fight [FIGHTER.json ...]` (`--two`, `--level`, `--lanes`;
  `engine.select.SelectScene`): the roster as portraits, your fighter then who you face (or each
  player their own with `--two`), a costume each (the same fighter in the same costume comes
  out in its next), random picks, then a stage with a picture of it, then the fight, and back
  to choose again. A sample roster (`engine.roster.ROSTER`): the Trainee, Swift (quick and
  light) and Bulwark (slow and heavy), each with two costumes; `portrait(fighter)` crops a
  fighter's head and shoulders for menus.
- Arcade mode, `hearthglyph arcade` (`engine.arcade`): choose a fighter and climb a ladder
  (`ladder()`: the rest of the roster shuffled, the computer getting better each fight, then a
  boss) with a face-off before each fight, points for each win (`score()`: the win, health kept,
  time left, a perfect), a continue after a loss for half your score, and at the top your
  fighter's ending typed out and your best score kept. `ArcadeScene`, `Ladder`, `Rung`,
  `ENDINGS`, `arcade()` (choose then climb, and back), and a boss for the sample roster,
  `roster.BOSS` (the Ember Warden). `SelectScene(solo=True)` chooses only your own fighter.
- Combo trials, `hearthglyph trials` (`engine.trials`): choose a fighter and land each combo on
  the dummy; the moves light up as they land as hits of one combo, a dropped combo starts again,
  cleared trials are remembered. `Trial`, `TRIALS` (six for the sample fighters, each checked to
  be possible by playing it), `trials_for(fighter)`, `TrialsScene` (training mode with trials),
  `trials()`.
- Fight replays: `FightReplay` holds both fighters, the stage, the rules and what each side did
  every frame (run-length packed JSON), and plays back to the same result. Once a match is over,
  `s` saves it (`VersusScene(replays=folder)`; the command line keeps them with the rest of
  hearthglyph's data), and `hearthglyph replay FILE.json` watches it again (`f` four times as
  fast, enter from the start). `SelectScene(replays=)` passes the folder on.
- `arcade()` takes `boss`, `stages` and `endings`; `trials()` takes a `stage`.

#### Workshops

- The frame-data lab, `hearthglyph frames`: attack a dummy that stands, crouches or guards, with
  the boxes drawn, each fighter's frames in a strip, and the advantage played out beside the
  move's own numbers; pause and step a frame at a time. A hit box stays drawn for a few frames
  after it's gone (a jab's is out for only two, less than a frame of the screen at 30 a second),
  yellow once it has connected, and through the hit-stop. You play with buttons (z x c, v to
  throw) and motions; the side panel shows each move's input, your inputs as you make them and
  your combos, with the move you're doing lit (dashes too) and a meter while you hold back to
  charge; `t` makes the dummy break throws. With left and right both counted as held (Apple
  Terminal not saying one was let go), the one pressed last wins, so a stuck key can't stop you.
- The move editor, `hearthglyph moveedit [FIGHTER.json]` (`bench.moveedit.MoveEditor`): a
  fighter's moves frame by frame, with the picture, hit and hurt boxes, a strip of frames, the
  advantage and whether it reaches a dummy in front; every number, the guard and the yes-or-no
  settings changed with the arrow keys (impossible moves refused, with the reason), hit boxes
  moved, resized, added and removed, the picture for each part of a phase chosen, moves renamed
  (their buttons, commands, cancels and pictures following) or copied, undo, F5 to try it in the
  frame lab (Esc comes back: the lab now returns to whoever opened it), and saving the fighter.
- The fighter editor, `hearthglyph fighteredit [FIGHTER.json]` (`bench.fighteredit.FighterEditor`),
  in five tabs: the body (name, health, walking speeds, how fast the standing pictures cycle);
  colours (turned, lightened or typed) and the build (limb lengths, the pictures drawn again);
  each pose's joint angles; which move each button makes standing and crouching, the commands
  and the throw button; and costumes (other colours for the same pictures). F5 tries the fighter
  in the costume worn in the frame lab, `m` opens its moves in the move editor and comes back
  with them. Fighters' pictures keep what they were drawn from: `Art.poses` and `Art.look`
  (`Art.posed`, `Art.redraw()`), and `Art.costumes` with `Art.costume(name)` and `Art.copy()`;
  files saved before keep working (colours only). The move editor takes `back=`, called
  instead of quitting.

#### Ember Duel and your own

- Ember Duel, `hearthglyph duel` (and on the title menu): a fighting game in the Kindle world
  built from files: Kindle, Hollis, Pip and the Lamplighter, each with their own build, numbers,
  two costumes and an ending, the Cinder Warden at the top of the arcade ladder, and five stages.
  Its menu has arcade, versus the computer (level ← →), two players, training, combo trials and
  saved replays, and turns sidesteps on. `games.duel`: `DuelMenu`, `fighters()`, `boss()`,
  `stages()`, `endings()`.
- `hearthglyph new NAME --template fighter`: a fighting game made of files: two fighters, a
  stage and endings, with arcade, versus, two players, training, combo trials and replays,
  `--edit`, `--moves` and `--stage` for the editors, and tests that play a match and every trial.
  `engine.fightgame.FightGame` (a fighting game's menu over a folder of files, which Ember Duel
  now is) with `fighters()`, `boss()`, `stages()` and `endings()`.

#### Documentation

- Tutorial 22, "A fighting game of your own" (`docs/tutorials/22-fighter.md`,
  `examples/t22_yard.py`): the Lantern Yard, with Wick the lamplighter: a new look and costume,
  a move of Wick's own (frame data, a hit box, a picture, a command), a stage of layers, a match,
  training, combo trials, a ladder with a boss and an ending, and Wick saved as a file.

### Fixed

- The computer in a fight is easier to get a move off against (it was too eager for someone on
  a keyboard, above all in a terminal that only repeats the last key held): after starting an
  attack of its own it rests a while (`Level.rest`, 50 frames at level 1 to 15 at level 8), it's
  less keen at every level and a little slower to react at the low ones; the default level is
  3 (was 4), and an arcade ladder goes from level 1 to 5 with the boss at 6 (was 2 to 6, and 7).
- A double tap (`66`, a dash) now needs letting go to neutral between the taps, so the end of a
  motion like `236236` isn't read as one.

## [0.12.0] - 2026-12-19

Pixels, light and first person. A pixel canvas draws up to eight dots a cell, and on it come
field of view, post-processing (scanlines, fog, palettes, wipes, distortion), text effects,
weather and animated tiles, sprites that turn and scale, big text, isometric maps, Mode 7
floors and pseudo-3D roads, and the cyber, retro and steampunk looks. UI 2.0 gives apps menu
bars, toolbars, tooltips, windows, drag and drop, text selection and more controls, and the
editors wear them. A first-person sector engine in the style of Doom and Dark Forces walks
rooms of any shape with steps, ledges, sky, textures, things, doors and lifts; dungeons can be
drawn as text and painted in the dungeon editor with a live view from inside; and the showcase
is Ember Crypt, a crawl through three dungeons past rats, ghouls, wisps and the Warden.
Tutorials 20 and 21 build a desktop-style app and a first-person crawl.

### Added

#### Pixels, light and motion

- `PixelCanvas` draws finer: besides half blocks (1×2 pixels a cell) it draws in quadrants
  (2×2), Unicode 13's sextants (2×3), Unicode 16's octants (2×4: square pixels, eight to a cell)
  and braille dots (2×4), with `mode=` or `draw(..., mode=)`. A cell can show two colours, so one
  whose pixels hold more is split into its two most different groups (`two_colours`), each shown
  as its average. `PixelCanvas.for_cells(columns, rows, mode)` makes one to fill so many cells;
  `cells` and `aspect` say how big it is and how tall its pixels look. `pixel_mode()` picks the
  finest mode the terminal draws well (octants in Ghostty, kitty, WezTerm, foot and Contour,
  sextants in Windows Terminal, quadrants elsewhere), and `HEARTHGLYPH_PIXELS` overrides it.
  `MODES`, `ASPECT` and `block_char(mode, mask)` are there for drawing your own.
- Drawing into a `PixelCanvas`: `line` (with a brush `width`), `lines`, `rect` (outline or filled),
  `ellipse` and `circle` (round in every mode), `polygon` (filled or outlined), `flood`, `clear`,
  `blit` with `scale` and `flip`, `image` for an `Image`, and `canvas` for another canvas.
- A `PixelCanvas` cell whose pixels hold more than two colours is split into brighter and
  darker, which is quicker, and its averages are rounded a little so that cells share styles:
  a full screen of plasma in octants draws in about half the time.
- `PixelCanvas.polygon(outline=False)` fills only the pixels inside, so polygons sharing edges
  fit together exactly.
- The Colour tab of `hearthglyph showcase` draws a small scene in each of the five modes, laid
  out in cells so each shows the same picture, to see which ones the terminal's font has.
- Field of view (`hearthglyph.term.fov`): `fov(x, y, radius, opaque, width, height)` is symmetric
  shadowcasting (a cell sees another exactly when that one sees it back; walls show whole), with
  a radius `shape` (circle, square or diamond) and a `cone` (direction and width in degrees) for
  torches and guards. `line_of_sight(a, b, opaque)` gives the same answer from either end.
  `Vision` keeps what's in view now and what has been seen, for fog of war: `look` (with `add`
  for several viewers), `reveal`, `forget`, `state` (visible, remembered or unknown), `remember`
  and `recall` what a cell looked like, `tint` a colour faded for remembered cells, `shade` a
  pixel canvas, and `to_data` / `from_data` for saves.
- Post-processing (`hearthglyph.term.post`): passes over a finished frame, on the screen or a
  `PixelCanvas`. `Scanlines` (with `flicker`), `Vignette`, `Fog` (all over, beyond a point
  `around` a lantern, or by `depth`, drifting with noise), `Fade` to any colour, `Tint`,
  `day_night(hour)` (the tint for any hour), `Palette` (the nearest of a few colours, ordered
  dithering between them with `dither`; `GAMEBOY` has the four greens) and `Wipe` (a dithered
  cover: `dissolve`, `left`, `right`, `up`, `down`, `iris`, `diamond`). On the screen they work
  in half-cell rows, so scanlines and dithering are as fine as half-block pixels. `apply(target,
  passes, t)` runs them over a buffer, a surface's area or a canvas. A `Scene`'s `post` list runs
  right after the scene is drawn (a dialog above stays untouched), and `App.post` over the
  whole frame. `bayer`, `BAYER` and `wipe_at` are there for your own patterns.
- Post-processing passes can move characters, not only colours (`on_cells`, `on_pixels`).
- Transitions `"dither"`, `"iris"` and `"diamond"`: the new scene shows through a dithered
  pattern (with reduced motion, `iris` and `diamond` become a fade).
- Text effects (`hearthglyph.term.textfx`): `EffectText(markup, cps)` types dialogue out letter
  by letter, pausing after commas and full stops (`PAUSES`), with effect tags in the markup
  alongside style tags: `[wave]`, `[shake]`, `[pulse]` (or `[pulse=#colour]`), `[rainbow]`,
  `[scramble]`, `[pause=seconds]` and `[speed=factor]`. `update`, `skip` (finish typing),
  `done`, `typed()`, `on_char` for a typing sound, a short fade-in for each letter, and `draw`
  wrapped at a width. Waves drop letters into the room they're given (`spacing`, `room`) and
  ripple in brightness in packed text; shaking words move together; reduced motion keeps them
  still. `draw_effects` draws a title in one call; `parse_effects` and `layout` are the parts.
- `[glitch]` in text effects: now and then the words tear, letters turning to noise, split red
  and cyan, jumping a cell.
- Highlights in text effects: `[mark]` draws a highlighter stroke in behind the words just after
  they're typed (`[mark=#colour]`), `[shine]` sweeps a bright band across them now and then, and
  `[glow]` makes their background breathe (`[glow=#colour]`). Spaces inside them are marked
  too; with reduced motion, marks appear at once and shine and glow hold still.
- The engine's `say(...)` takes text-effect markup, and its bubbles and captions are sized for
  the whole line from the start rather than growing as it types.
- The Motion tab of `hearthglyph showcase` types out a line with every effect.
- Big text (`hearthglyph.term.bigtext`): two pixel fonts, `block` (bold, 5×7) and `small`
  (3×5), with letters, numbers and punctuation; `draw_big` writes on a pixel canvas at any
  whole-pixel scale (`units` keeps letters square and every stroke the same width) with a
  gradient, outline, shadow, a wave and a shine, centred when `x` or `y` is None, and several
  lines centred under each other; `draw_big_cells` writes straight onto the screen, leaving
  the cells round the letters alone; `measure`, `cells_size`, `layout` and `text_rows` (the
  letters as a sprite). An `Announcer` queues calls that `slam`, `drop` or `slide` in, hold
  and go, calling `on_slam` as each lands. Gradients `FIRE`, `ICE`, `GOLD`, `NEON`. Reduced
  motion keeps the letters still.
- The big text gallery, `hearthglyph bigtext`: a title screen, an announcer calling a fight,
  both fonts in full, and a page that draws whatever you type.
- Sprites that turn and scale (`hearthglyph.term.sprites`): `transform` turns a sprite any
  number of degrees and scales it to any size (or across and down apart), about its middle or
  a pivot, allowing for the canvas's pixel aspect so it keeps its shape on screen (quarter turns
  exact); `smooth` blows it up with `scale2x` first and samples that (RotSprite's way) for clean
  edges without new colours. `PixelCanvas.blit_transformed` draws one in place, with `square`
  for art drawn with square pixels. Colour cycling: `PaletteCycle` steps runs of palette letters
  round, each at its own rate (backwards when negative); `cycle_colours` and
  `PixelCanvas.recolor` do it to a painted canvas. Reduced motion keeps them still.
- The sprite gallery, `hearthglyph sprites`: a ship turning plainly and smoothly side by side,
  tumbling asteroids, a zoom from tiny to huge, and a waterfall, pool and torches run by colour
  cycling.
- Distortion (`hearthglyph.term.distort`): post-processing passes that move pixels, or whole
  characters on the screen, rather than recolour them. `Shockwave` (a ring spreading from a
  spot, pushing outward and fading; `done` says when it's gone), `Ripple` (rings rolling out of
  a spot), `HeatHaze` (rows shimmering over an area, strongest at its bottom), `Underwater`
  (rows sway and columns bob; on text only the rows, so words hold together), `Swirl` (a twist
  for portals, turning as it goes) and `Lens` (magnifies, or pinches below 0). Places are shares
  of the area and sizes are cells across, so they look alike in every pixel mode; `Warp` is the
  base for your own. Reduced motion keeps them still.
- The distortion gallery, `hearthglyph distort`: shockwaves over a synthwave sunset, ripples in
  the waterfall's pool, haze over a bonfire, the isometric island under water, a portal swirling
  plasma, a lens that follows the mouse, and a page of text wavering.
- Weather (`hearthglyph.term.weather`): `Weather(kind, intensity, wind)` fills a screen with
  `rain`, a `storm` (lightning and thunder through `on_event`, with flashes), `snow`, a
  `blizzard`, `leaves`, `petals`, `embers`, `ash` or `fog`, from the ready-made particles.
  `set(kind, intensity, wind, fade)` fades one into the next; rain splashes on the bottom row
  (or `floor`) and follows the screen as it's resized. `passes()` gives the post-processing for
  its light: rain and storms darken, fog and blizzards thicken, lightning flashes.
- Animated tiles: `TileAnim(glyphs, colors, speed, wave, flicker, bg)` gives a tile a look that
  changes with time and place (`look(x, y, t)`): a slow ripple travelling across, or each tile
  flickering on its own. `TILE_ANIMS` has water, deep water, lava, a torch, fire, grass, a
  waterfall and sparkles, and they stay still with reduced motion. An engine `Tiles.draw` takes
  them (or any `fn(x, y, t)`) in its `look`, with a `t`.
- The weather gallery, `hearthglyph weather`: every kind over a small landscape of animated
  tiles, with wind, heaviness, the time of day (or day and night going round) and thunder.
- The SVG and GIF painters draw quadrants, sextants and octants as shapes, like the other block
  characters.

#### Worlds in pseudo-3D

- Pseudo-3D roads (`hearthglyph.term.road`): a `Road` built a piece at a time (`straight`,
  `curve`, `hill`, `add` with easing in and out, `level` to loop, `scenery` every so many
  segments) and a `RoadView` that draws it from any distance and place across: grass, kerb,
  road and lane bands alternating, bends and hills (what's past a hilltop hidden), an optional
  fog, scenery and `traffic` sized for distance and cut off behind hills, and `sprite_at` for
  hitting things. `RoadCar` drives on a road: steering (some even when crawling), throttle and
  brake, bends pushing it outward, the grass slowing it (with a `rumble` to judder by); running
  into scenery spins it out (`angle`) and slides it back to the road's edge, with a moment's
  grace before it can crash again; running into the back of another car slows it and bumps it
  aside with a wobble; it counts laps and keeps the best. `update` returns what happened:
  `crash`, `bump`, `grass`, `road`, `lap`. Mode 7 floors (`hearthglyph.term.mode7`): `Mode7` lays a `Texture` (or any
  function) flat and sees it from a camera that `move`s and `turn`s, with a horizon, a field of
  view, fog and a sky; `project`/`unproject` between floor and pixels; `billboards` stands
  things up on it, far ones first. `PixelCanvas.blit_scaled` stretches pixel art to any size,
  visiting only the pixels that show.
- The pseudo-3D gallery, `hearthglyph road`: an arcade road race (bends, hills, trees, palms,
  signs, other cars, laps, spinning out with a crunch when you hit something; the throttle stays
  on by itself, as Apple Terminal can't say when a key is let go), a Mode 7 kart track with cones and trees, and a flight over an island.
- Isometric tile maps (`hearthglyph.term.iso`): `IsoMap` from rows of letters and a legend of
  `IsoTile`s (a top in one colour, a few or animated with `rippling`; sides lit from the left;
  a height; walkable or not; a pyramid roof), with extra heights per tile. Drawn back to front
  on a pixel canvas with cliffs cut to what stands in front and a slab under the edges; things
  stand among the tiles (`IsoPawn`, `IsoTree`, `IsoSprite`, or anything that draws itself)
  and climb smoothly. `IsoView` holds the zoom, the height of a level, four turns, the camera
  (`scroll`, `look_at`) and a grid. `pick` and `pick_cell` find the tile under a pixel or a
  mouse click, front ones first; `project` and `cell_of` go the other way; `marks` tint tiles,
  `outline` rings one; `neighbours`, `reach` and `path` for walking with a climb limit.
- The isometric gallery, `hearthglyph iso`: a generated island with a castle on its hill and a
  road down to the shore, knights to choose and walk (the tiles they reach tinted, the way
  there shown) and raiders roaming; the camera pans (keys or a right drag), turns and zooms.

#### Cyber, retro and steampunk

- Cyber looks (`hearthglyph.term.cyber`): `DigitalRain` (columns of half-width katakana, digits
  and symbols, or `HEX` or `BINARY`, falling or rising at their own speeds with a bright head and
  a fading tail, glyphs flipping as they fall; `GREEN`, `AMBER`, `ICE`, `VIOLET` or your own;
  `message()` lights letters where the rain passes and keeps them), the `Glitch` and `Hologram`
  post-processing passes (tearing rows, splitting colours red and cyan, corrupting blocks; a
  tinted projection with rolling interference, flicker and slipping rows), `draw_neon` and
  `neon_box` (lit text and frames with a halo, a dead letter and the odd blink), `brackets` and
  `Radar` for a HUD, `BootLog` and `HackerTyper`. Glitches and flicker keep still with reduced
  motion.
- The `cyber` theme (neon on near-black), for `--theme cyber` and the options.
- The cyber gallery, `hearthglyph cyber`: digital rain, glitch, neon, HUD, hologram and boot.
- Synthwave and the demoscene (`hearthglyph.term.retro`), drawn into a `PixelCanvas` in any
  mode: `Synthwave` (a sky fading to pink, a striped sun, wire mountains and a grid floor
  scrolling to the horizon, every colour changeable), `Starfield` (flying through stars,
  stretching into warp streaks at speed), `Plasma`, `Tunnel`, `Fire` and `Rotozoom` (any sprite
  or picture, turning and zooming). `ramp(colours, n)` makes their palettes (`SUNSET`, `NEON`,
  `FIRE`, `OCEAN`). They hold still with reduced motion.
- The retro gallery, `hearthglyph retro`, with `m` to switch the pixel mode.
- Steampunk (`hearthglyph.term.steampunk`): `Gear` (teeth, spokes and a hub, lit from the top
  left, in `brass`, `copper`, `iron` or `verdigris`) and `mesh` / `mesh_on` to set one against
  another so their teeth interlock, sized to match and turning the other way at the speed their
  teeth set; `Gauge` (a needle on a spring that trembles, a red zone, a face that blushes when
  redlined), `Pendulum`, `steam` (a puff of steam for a valve), `riveted_panel` and
  `ornate_frame`, `draw_nixie` (digits glowing in tubes, the unlit ones faint behind), `SplitFlap`
  (letters flipping through the alphabet to the next destination), `Ticker` (a telegraph tape
  in Morse, with `morse()`), the `Sepia` and `Gaslight` passes, `Airship`, `parchment` and
  `blueprint`.
- The `brass` theme (polished brass on dark wood).
- The steampunk gallery, `hearthglyph steampunk`: a workshop (gears, gauges and a safety valve
  that vents when the pressure redlines), a station (a Nixie clock, the departures board and a
  telegraph), the sky with airships, a blueprint and a gaslit parlour.

#### UI 2.0

- Actions for UI 2.0: a `keymap.Action` is now the one place a command lives, for the menu
  bar, right-click menus and toolbars to come as well as the palette and the key help. It
  takes an `icon`, a `checked` state (True, False or a function; `radio` for one of several)
  shown as ✓, ● or ○, and can be turned off with `Keymap.enable(id, False)` as well as by
  `when`. `Keymap.trigger(id)` runs one if it's enabled and `Keymap.state(id)` says whether
  it's enabled and ticked; `find_action(app, id)` and `run_action(app, id)` look on the
  scene's keymap, then the app's. `Command` (the palette's) takes `icon`, `checked` and
  `radio`, and the palette and the key help show them.
- Menus (`hearthglyph.term.menubar`): a `MenuBar` of `Dropdown`s, opened with F10, a click on
  a title or Alt and the `&` letter (Apple Terminal sends Alt only with "Use Option as Meta
  key", so the others are always there), with submenus (a `Dropdown` inside a `Dropdown`),
  lines (`"-"`) and `Entry` items for things that aren't actions; items given as action ids
  show the action's label, keys, icon and tick and are greyed out when it's off.
  `open_context_menu(app, items, x, y)` opens the same kind of menu where a right-click was,
  kept on the screen. While open: ↑↓, ← and → (submenus, and along the bar), enter, a
  letter for the item it starts, esc one level; the mouse highlights as it moves, opens
  submenus, slides along the bar, and a click outside closes them.
- Menus: tab and shift+tab go to the next and previous menu along the bar (and down and up
  a right-click menu).
- Toolbars, tooltips and status bars (`hearthglyph.term.toolbar`): a `Toolbar` of buttons
  given as action ids (icon, tooltip and enabled state from the action; toggles and radio
  choices shown pressed), `Tool`s and `"|"` gaps, lit as the mouse passes, with `focus_keys`
  to reach it from the keyboard (←→, enter, esc); a `Tooltip` that shows after the mouse rests
  (`delay`) or at once for the keyboard's button, goes on a click or key, and keeps on the
  screen (`update` says when it came or went, for scenes that aren't animated); a `StatusBar`
  of `Section`s, fixed or sharing the room left, aligned left, right or centred, each with its
  own text (or function), tooltip and `on_click`.
- `Scene.mouse_moves`: a scene with it set asks the terminal for every move of the mouse, not
  only drags (`Terminal.enable_mouse_moves`, mode 1003), so hovering works. The notepad and
  the map, adventure and level editors use it, so their toolbar tooltips appear; before, a
  real terminal never told them where the mouse was.
- Menus from commands (`hearthglyph.term.chrome`): `Chrome(commands, order, tools, context)`
  gives a scene that lists its palette commands a menu bar (one menu per group, Alt letters
  picked so they don't clash), a toolbar (`(label, icon)` pairs matched to commands) with
  tooltips, and right-click menus (`context(x, y)` gives the items, or None to let the click
  through), all worked out again as they're drawn. The map editor (and so the adventure
  editor), the level editor, the sprite editor and the FX editor wear them. In the sprite
  editor the toolbar's play, walk, outline and onion-skin buttons show pressed while on, and a
  right-click off the canvas offers the frames; in the FX editor the 45 "Start from" looks are
  one "Start from an element…" item, and a right-click offers the timeline and cues. In the
  map and level editors: F10 or a click opens the menus, the toolbar has
  open, save, undo, redo, play and check, and in the map editor a right-click among things
  offers what to put on that cell (among tiles it still picks the tile up).
- Windows inside an app (`hearthglyph.term.windows`): a `Desktop` of `Window`s stacked bottom
  to top, the top one focused (keys go to it, and only its widget is `focused`). Each window
  has a title (or a function), content (any widget), a size no smaller than its least, and
  ─ □ × buttons; drag it by the title, resize it by the ◢ grip, minimise it to a taskbar
  (a click brings it back), maximise it and back, close it (`on_close` can say no), and
  `next`, `tile`, `cascade` and `move_mode` (arrows move, shift+arrows resize, enter when
  done) for the keyboard. Windows stay on the desktop when it shrinks; `data` keeps anything
  the app wants with a window.
- More controls (`hearthglyph.term.widgets.extras`, also from `hearthglyph.term`): `NumberBox`
  (− and + buttons, ↑↓, pgup/pgdn, the wheel, home/end for its limits, or type a number;
  `low`, `high`, `step`, `decimals`, `unit`), `ComboBox` (a text box whose suggestions narrow
  as you type, best match first; `free=False` keeps it to its options), `MultiSelect` (ticked
  choices; `a` for all or none), `ToggleGroup` (a row of buttons that stay pressed, one at a
  time or `multiple`), `Accordion` of `Fold`s (sections that open and close, `single` for one
  at a time; text or a widget inside) and `Breadcrumbs` (click a step to go back; … when it
  doesn't fit). `FocusGroup.draw_overlays` now draws any widget's overlay, not only a
  `Select`'s.
- Selecting text in `TextArea` and `TextInput`: drag with the mouse (a drag past the top or
  bottom scrolls a line at a time), double-click a word, triple-click a line (all of a
  `TextInput`), shift+click to stretch, or shift with the moving keys (←→↑↓, home/end, page
  up/down, ctrl+←→, ctrl+home/end); ctrl+l selects everything. Typing, pasting, enter, backspace and delete replace it; ←→
  land at its edges and escape drops it; a right-click inside keeps it. New `selection`,
  `selected_text`, `select`, `select_all`, `select_word`, `select_line`, `clear_selection`,
  `delete_selection`, `cut` and `copy` (the last two give the text for `app.copy`; a masked
  `TextInput` gives nothing), `word_span`, and a `selection` style in every theme. The notepad
  (`hearthglyph ui`) cuts (ctrl+x) and copies (ctrl+g, for grab, or ctrl+insert; ctrl+c still
  quits) the selection, or the line when nothing is selected, has Edit ▸ Select all (ctrl+l), and shows how much is selected in the status bar.
- Drag and drop (`hearthglyph.term.dragdrop`, also from `hearthglyph.term`): a `DragDrop` in
  front of a scene's widgets turns a press and a move into a drag (two cells across or a row;
  escape cancels), shows what's dragged by the mouse, and drops it on the widget under it that
  takes it. Widgets join in with `drag_from`, `drop_accepts`, `drop` and `drag_done`, and see
  `drop_hover` while a drop would land. `DragData(kind, value, label, source, effect, extra)`.
  New `SortableList` (in `widgets.extras`): drag items into order, or shift+↑↓ / `[` `]`;
  lists sharing a `group` swap items (an item dropped on something else, a text editor say, is
  copied there and stays), and a gap opens where one will land. Selected text in a
  `TextArea` drags (within it, it moves, as one undo step; into another editor or a
  `TextInput`, it's copied), and a click inside a selection still puts the cursor there.
  `dropped_paths(text)` reads the paths a terminal pastes when files are dropped on it
  (shell-escaped, quoted, `file://`, Windows quoting). The notepad (`hearthglyph ui`) has a task
  board (Window ▸ Task board) whose cards drag between columns, drags text between notes, opens
  files dropped on the terminal or chosen with File ▸ Open (ctrl+o) and saves them back
  (ctrl+s). `Desktop.let_go()` forgets a drag when something else took the release.
- The UI 2.0 gallery, `hearthglyph ui`: a notepad with a menu bar (File, Edit, View with Zoom
  and Theme submenus, Help), a toolbar (f6 to reach it with the keys), a status bar whose
  saved, zoom and theme sections can be clicked, tooltips on both, notes in windows (a Window
  menu: new, next, minimise, maximise, move with keys, close, tile, cascade; closing a note
  with changes warns first), a widget sampler window with the new controls, a right-click menu
  in the text, the key help on f1 and the palette on ctrl+p, all from the same actions.
- The showcase has a UI 2.0 tab (alt+9): a menu bar and toolbar from commands, three windows (a
  note to select and drag text in, a board of cards to drag, the smaller controls), drag and
  drop between them, and right-click menus.

#### First person

- A first-person sector engine (`hearthglyph.engine.sector`): a `Level` of sectors (rooms of
  any shape with floor and ceiling heights, colours, light and sky) joined by openings that
  `link()` finds (splitting long walls where rooms open off them), or made from a grid of
  characters with `Level.from_grid`. `SectorView` draws a `Camera`'s view onto a pixel canvas
  the Build way (each wall's columns filled, then the rooms beyond through what's left), with
  steps, windows, ledges, sky, fog by distance, light, side shading and looking up and down by
  shearing; it keeps each column's depth and projects points, for things to stand in it later.
  A `Mover` walks it: walls stop it and it slides along them, it climbs steps, won't pass under
  low ceilings, and falls off ledges. New gallery `hearthglyph sectors`: a keep and a dungeon. Columns
  are drawn by meeting each one's ray with the wall, so standing exactly on the line between
  two rooms or stepping through an opening never leaves part of the view undrawn.
- Sector engine textures, things and lights: walls (`Wall.texture`, `offset`; running on round
  corners), floors and ceilings (`Sector.floor_texture`, `ceil_texture`) take mode7 `Texture`s,
  fogged and lit per pixel; `add_sector(wall_texture=, floor_texture=, ceil_texture=, effect=,
  speed=)` and the same in `from_grid`'s legend. Ready-made `bricks`, `flagstones`, `planks` and
  `grass`. `Thing`s stand about (pixel art or frames, `width`, `z` above the floor), far ones
  first, each hidden by the walls, steps and ledges in front of it (`SectorView.draw(...,
  things=, t=)`, `draw_things`; the view keeps each column's openings). Light effects
  `"flicker"`, `"pulse"` and `"strobe"` (`Sector.light_at(t)`). The gallery's keep and dungeon
  are textured (`t` turns textures off and on), with torches, barrels, a statue, trees and bones.
- Sector engine doors, lifts and triggers: `Machines(level, on_change)` with `door(sector,
  open_to, speed, wait, key, start_open)` (the ceiling comes down to the floor; it waits open,
  closes, opens again if someone is under it; a key locks it), `lift(sector, low, high, speed,
  wait)` (rises when someone steps on at the bottom, carries them, waits, comes down),
  `on_enter(where, fn, once)`, `on_use(where, fn)` for switches, `start(where)`, `use(mover,
  keys)` and `update(dt, movers)`. `Mover.facing(reach)` finds the wall you're looking at, and
  `Level.tagged(tag)` sectors by tag or name. The gallery's crypt is behind a door (space or e
  opens it), the courtyard has a lift up to a wall walk, the dungeon's doorways are doors, and
  rooms greet you as you walk in.
- `Machines.door` and `Machines.lift` given a tag shared by several sectors make them one door or
  lift, moving together (a wide doorway, a big lift).
- Doors only the game opens: `Machines.door(..., by_hand=False)` (using one says `"shut"`;
  `start` opens it) and `"shut": True` in a dungeon legend. `DungeonWalk.locked(key)` is what's
  said at a locked door (or, with None, a shut one); override it for doors of your own.
- Dungeons drawn as text (`hearthglyph.engine.dungeon`): `build_dungeon(text, legend)` turns
  rows of characters (`#` `B` `b` `m` walls, `.` `=` floors, `~` water, `^` a dais, `,` a
  courtyard under the sky, `H` a ledge, `L` a lift, `D` doors, `d` locked doors, `K` their key,
  `t` `o` `s` `T` `x` things, `@` the start, `E` the way out) and `; light:`, `; ceiling:`,
  `; intro:` details into a `Dungeon` (its sector level, things, doors, lifts, start facing the
  longest way open, `cells`, `view()`, `machines()`); `check_dungeon` also warns when the way out
  can't be reached, a locked door has no key or a lift has nowhere to go; `load_dungeon(path)`;
  `DungeonWalk(dungeon, back, on_finish, sounds)` plays one (keys picked up as you pass, the
  clock stops at the way out, a map on tab). `DUNGEON_BRUSHES`, `DUNGEON_LEGEND`, `LOOKS`,
  `TEXTURES`, and the Ember Cellar to start from. `hearthglyph dungeon [FILE.txt]` plays one.
- The dungeon editor (`hearthglyph dungeonedit [FILE.txt]`, `engine.dungeonedit.DungeonEditor`):
  the level editor with the dungeon characters and, beside the map, the view from inside from
  the cursor's cell (`v` turns it), built again as you paint; F5 and F6 play it in
  `DungeonWalk`. `LevelEditor` gains `blank()`, `problems_of()`, `new_size`, `side_width()`,
  `hints()` and `draw_side()` for editors like it.
- Things in a dungeon (and the start) stand on the floor most of their neighbours have, so a key
  among ledge cells is up on the ledge; cells beside a ledge get the headroom to step down onto
  them.
- A dungeon legend entry can carry its own `"look"` (frames, palette, width, z, fps) instead of
  naming one in `LOOKS`.
- The first-person game layer (`hearthglyph.engine.crawl`): `Crawl(levels, back, on_finish,
  on_level, sounds, creatures, start)` plays a run of dungeons with creatures (`Kind`,
  `Creature`, `CREATURES`: a rat, a ghoul, a wisp that throws sparks, the crypt warden) that see
  you (`can_see`), chase, bite and throw; a swing (`x`, `strike()`), ember bolts (`z`, `bolt()`,
  costing embers that come back; `hp_max`, `bolt_damage`, `swing_damage`, `bolt_cost`,
  `embers_max` and `embers_back` tune it), hearts and ember flasks (`PICKUPS`), falling and trying again,
  run `Stats`, a hand that bobs and casts, a hurt flash and a heart and ember bar. Dungeons gain
  the characters `r` `g` `w` `W` `h` `p`; the dungeon editor and `hearthglyph dungeon` play
  them with `Crawl`.
- **Ember Crypt** (`hearthglyph crypt`, and on the title menu): a first-person crawl through
  three dungeons (the Cellar Stair, the Drowned Crypt, the Warden's Hall), each a text file
  made in the dungeon editor, with best times and achievements (`t`). `hearthglyph crypt
  FILE.txt` plays your own, and `hearthglyph dungeonedit` offers the game's dungeons to start from.
- `hearthglyph new NAME --template dungeon`: a first-person crawl to change, with two dungeons
  in `levels/` (keys, locked doors, water, a lift up to a ledge), a creature of its own (an imp:
  its pictures, `Kind`, character and editor brush in `game.py`), best times, achievements, the
  dungeon editor (`python game.py --edit`) and tests that play the first dungeon through.

#### Documentation

- A shorter README: a few lines and one GIF per part (apps, pictures and sound, games, making
  your own, workbenches), each GIF a tour through several of its views. The long version, with
  every GIF, moved to [docs/CAPABILITIES.md](docs/CAPABILITIES.md). New GIFs: the notepad (`ui`), the
  sector engine, retro, cyber, steampunk, weather and big text, and five tours (`make_gifs.py
  tour-apps` and so on; a tour records its clips and joins a few seconds of each).
- [docs/ROADMAP.md](docs/ROADMAP.md): what's done and what's coming, release by release.
- Tutorial 20, "A desktop-style app" (`examples/t20_desk.py`): the Lamp Office, two windows on
  a desktop (the night's rounds, dragged lamp by lamp from To light to Lit, and a log) with a
  menu bar, toolbar, tooltips, right-click menus and a status bar from one list of commands,
  selection and the clipboard, and files dropped on the terminal opened in windows.
- Tutorial 21, [A first-person crawl of your own](docs/tutorials/21-crawl.md), and
  `examples/t21_cellar.py`: the Lamplit Cellar, with lamps to light that brighten their rooms,
  moths, a gate that opens when the last lamp is lit, a best time and the dungeon editor.

### Changed

- Lights cast their shadows with the new field of view (`shadowcast` uses `fov`), so a light
  reaches a cell exactly when that cell can see it. Lighting looks much as before, a little
  darker in a few corners behind walls.
- Apps ask the terminal for drags by default (`mouse=True` is now `"drag"`, mode 1002, rather
  than `"click"`), so dividers, sliders and painting follow the mouse in a real terminal. They
  only did in tests before, which feed drag events directly. `mouse="click"` still asks for
  clicks alone.
- `App.copy` also puts the text on a Mac's clipboard through `pbcopy` when not over SSH, since
  macOS Terminal ignores OSC 52 (`system_copy` in `hearthglyph.term.app`).
- A drag that starts in a window's content stays with that window until the button is let go,
  even when the mouse leaves it.

### Fixed

- Without key releases (Apple Terminal), walking in first person carried on while you turned
  after letting go of up, as up stayed latched for as long as the turn key repeated. A scene's
  `key_latch` (and `HeldKeys(latch_max=)`) now caps how long a key stays latched; the dungeons
  and the sectors gallery use 0.4 s.
- The test for dropped file paths ran the Mac's escaped-path form against Windows paths on
  Windows CI; it now checks each system's own form.
- Sextants, octants and the other legacy-computing block characters are one cell wide on every
  Python. Pythons older than the Unicode that added them counted some of them as two cells.
- Isometric tiles are filled without outlines, so their edges meet cleanly instead of in small
  ticks, and a cell whose two colours are nearly the same is drawn in one (in terminals that
  don't fill the cell with block characters, such a cell showed a hairline); the rocky hill in
  `hearthglyph iso` has fewer steps.
- The isometric gallery's grass, sand, stone and water have quieter shades, and its island
  smoother hills: on tiles a couple of rows deep, shades far apart streaked like weaving.
- The galleries' pixel-mode key (`m` in `hearthglyph iso` and `hearthglyph retro`) skips
  octant in terminals whose fonts don't have the octant characters, like Apple Terminal, where
  each one showed as a box with a question mark. `pixel_modes()` says which modes to offer.
- Pixel cells no longer leave thin dark lines through bright shapes in terminals that don't
  stretch block characters to the cell's edge, like Apple Terminal. A cell's glyph now draws
  the fewer of its pixels on a background of the rest, so any sliver shows the colour around it.

## [0.11.0] - 2026-12-18

Effects and sound. Particles are rebuilt in cells: emitters of any shape, behaviours that stack,
colour and glyph ramps, trails and particles that set off more particles, in a pool that keeps
thousands quick, with twenty-one ready-made ones. An ability's look is data: phases of cues
(particles, projectiles, beams, shake, hit-stop, flashes, tints, sounds and events), with nine
elements in five kinds ready to use. Sound comes from a synthesiser in pure Python, played by the
computer's own player without waiting, with panning, tunes and your own recordings. Every game
has sound now, with a shared volume. Three workshops come with it: the particle gallery, the
sound maker and the FX editor. The showcase is Ember Arena, where Ashen Deep's own spells are
cast on the new core, and tutorial 19 builds an ability of your own.

### Added

#### Particles

- Particles 2.0 (`hearthglyph.term.particles`), in cells. A `ParticleSystem` updates and draws
  every `Emitter` of a scene, with a camera's `origin` and by `layer`. Particles are born on a
  `Shape`: `Point`, `Line`, `Circle`, `Ring`, `Rect` (filled or its edge), `Cone`, `Path` or
  `Outline` (the edge of a sprite drawn as text), heading off at angles or `"out"` / `"in"` from
  the shape. `Behaviour`s stack, in order: `Gravity`, `Drag`, `Wind` (with gusts), `Attract`
  (negative to push away), `Vortex`, `Turbulence` (a drifting field of smooth `noise`), `Orbit`,
  `Homing` and `Bounce` (off a floor, walls, or anything with `solid_at`, such as an engine
  `Tiles`). Colour follows a ramp over each particle's life, and the glyph follows its life, its
  speed, the way it's going (`─╲│╱`) or a random pick. There are fading `trail`s, three ways to
  meet what's already drawn (`over`, `add` brightening it, `glow` lighting the cell), `on_death`
  and `on_hit` sub-emitters, `inherit` to carry a moving emitter's speed, and one seed for
  everything. Particles live in a pool (dead ones are swapped out and their slots reused) with
  limits for each emitter and for the system: about 6,000 particles with four behaviours take
  around 11 ms a step in CPython.
- Twenty-one ready-made particles, each a function that makes a fresh `Emitter` (with keywords to
  change anything) and in `PRESETS` by name: `spark`, `ember`, `flame`, `smoke`, `dust`, `debris`,
  `ash`, `splash`, `bubble`, `ice_shard`, `frost_mist`, `leaf`, `petal`, `snowflake`, `raindrop`
  (with splashes where it lands), `magic_mote`, `rune`, `energy_arc`, `shockwave`, `hit_spark`
  and `heal_glow`. `preset(name, at, **changes)` makes one by name. `hearthglyph particles` shows
  them on a stage and copies the Python for each.
- Shapes and behaviours as data: `SHAPES`, `BEHAVIOURS`, `shape_from_data`,
  `behaviour_from_data` and `changes_from_data`. An ability's particle cue can give its emitter a
  `"shape"`, `"behaviours"` (in place of the preset's) or `"add_behaviours"` (on top), and a
  behaviour's `"target"` can be `"caster"`, `"target"` or `"projectile"`, which follow them as
  they move.

#### Ability effects

- Ability effects as data (`hearthglyph.term.abilityfx`). An `AbilityFX` is `Phase`s in order,
  usually wind-up, cast, travel, impact and linger. Each phase holds cues: `particles` (any
  preset, at the caster, the target, the projectile or between them, following whatever moves),
  `projectile` (flying from caster to target in an arc, the phase lasting the flight), `beam`,
  `shake`, `hitstop`, `flash` and `tint` (on the caster, the target or the screen), `sound` and
  `event` (your game's callback, such as the moment of the hit). A cue can come `after` a moment
  into its phase. A `Cast` plays one between a caster and a target (points, things with `x` and
  `y`, or functions) with your `Shake`, `Flash` and `HitStop`, at any `speed`; reduced motion
  turns off the shake, hit-stop and screen flashes. Abilities are saved and loaded as JSON.
  `element_fx(element, kind)` and `ELEMENT_FX` give nine elements (fire, ice, lightning, earth,
  wind, water, light, shadow, poison) in five kinds (`bolt`, `beam`, `burst`, `strike`, `aura`).
  `tab` in `hearthglyph particles` casts them.
- `AbilityFX.recolor(colors, tint=None)`: a copy of an ability effect in other colours.
- Ashen Deep's abilities as ability effects (`hearthglyph.realm.looks`): `look_for(ability,
  folder=None)` gives any ability a look, from a folder's `<key>.json`, then `LOOKS` (looks made by
  hand), then one worked out from what it is (`look_kind`: fire flies and bursts, bolt comes down
  as a beam, holy strikes as light, blows strike in steel, healing glows green, buffs glow in their
  status's colour). Every look sends a `"hit"` event when it lands. `save_looks(abilities, folder)`
  writes them out to edit, leaving ones already there.

#### Sound

- Sound, with no dependencies (`hearthglyph.term.sound`). A `Sound` is data: a wave (`sine`,
  `square`, `triangle`, `saw`, `pulse` with its `duty`, `noise`), a pitch with `slide`, `jump`
  and `vibrato`, an envelope (attack, sustain, release, `punch`), `lowpass` and `highpass`
  filters and a `crush`. `render` makes the samples in pure Python (a few milliseconds a
  sound), `wav` makes a 16-bit WAV file and `mix` puts sounds together. A `Player` plays them
  with the computer's own player (`afplay`, `paplay`, `pw-play`, `aplay`, `ffplay` or `winsound`)
  without waiting, several at once (`voices`, the oldest making way), at a `volume`. It keeps
  each WAV file once made, and is silent where there's no player, with `HEARTHGLYPH_SOUND=0`, or
  under pytest unless that's `1`. `SOUNDS` holds 18 ready-made ones: blip, select, coin, jump,
  hit, hurt, explosion, laser and powerup, plus the abilities' charge, cast, whoosh, chime, zap,
  thud, splash, hum and hiss. A `Cast`'s `sounds=` player plays its sound cues, and so does the
  abilities tab of `hearthglyph particles` (`m` turns them off).
- Panning: `player.play(sound, pan=…)` from -1 (left) to 1 (right) writes stereo, as loud
  anywhere across (`wav(samples, pan=…)`); `pan_for(x, width)` works it out from a position.
- Tunes: `Tune("C5:0.5 E5:0.5 | R G5 C4+E4+G4:2", tempo=…, instrument=Sound(…))`, with notes,
  `:beats`, `R` rests, `+` chords and `|` bars, played like any sound and saved as data;
  `note_freq("C#4")` gives a note's pitch.
- Your own recordings: `player.play_file(path, volume, pan)` plays any file the system's player
  can. The volume and pan apply to 8- and 16-bit WAV files (`read_wav` reads them), and other
  files play as they are.
- `random_sound(kind, seed)` makes a new coin, laser, explosion, powerup, hit, jump or blip each
  time, and `mutate(sound, amount)` makes one a little different, sfxr-style.
- `TUNES` holds five ready-made tunes: fanfare, victory, defeat, level_up and start.
- `SOUNDS` adds card, step and bump.
- `GameSettings.sounds` is a `Player` that follows the effects volume, and
  `GameSettings.play(name)` plays through it.

#### Workshops

- The FX editor, `hearthglyph fxedit [FILE.json]`:
  - The timeline lists an ability's phases and their cues: add, remove and move them, even
    from one phase into the next.
  - An inspector edits the chosen one. Numbers and choices change with ← →, and Enter types or
    picks; a particles cue's changes are edited as JSON.
  - The command palette adds behaviours and shapes to particles and starts from any of the 45
    ready-made abilities.
  - A stage plays the ability from a caster to a target with its shake, flashes and sounds, and
    can loop.
  - It has undo, saves and opens JSON, and copies the Python.
- The sound maker, `hearthglyph sounds [FILE.json]`. It has a slider for every setting (wave,
  pitch, slide, jump, vibrato, pulse width, envelope, punch, volume, filters, crush) and plays
  the sound as you change it. Its window shows the sound's shape and the Python that makes it.
  The number keys 1–7 make new random sounds by kind, `r` makes another of the same kind, `m`
  makes it a little different, and `l` starts from a ready-made one. It has undo and copies the
  Python, and it saves and opens sounds as JSON.

#### In the games

- Sound in the games:
  - Menus make a small blip as the highlight moves and a click when something is chosen, but
    only in games (`set_ui_sounds`, `ui_sound`); the tools stay quiet.
  - Alien Chase steps, bumps, catches, wins and loses.
  - The card table deals and plays its cards and greets the result.
  - In Ashen Deep's battles each blow lands with its element's sound (heavy ones with a thud),
    from the foes' side or the heroes'; heals chime, and victory and defeat have their tunes.
  - Ember Climb and the platformer template jump, collect, strike, get hurt and celebrate, and
    the Cinder Warden has its own sounds.
  - Options has a Volume setting (0–100, shared with every game's settings).
- Ember Arena (`hearthglyph arena [FOLDER]`, and on the title screen), the showcase for effects and
  sound: hold the hearth against waves of Ashen Deep's monsters with six of its spells (Ember,
  Frost, Spark, Smite, Inferno and Mend). Foes keep their weaknesses (fire feeds an Ember Slime,
  holy burns the dead); frost slows and lightning stops a foe for a moment. Every spell is an
  `AbilityFX` played by a `Cast` with shake, hit-stop, flashes and sound. Given a folder, it writes
  the spells' looks there the first time and plays with them after, to change in
  `hearthglyph fxedit`. The best run (waves held, foes beaten) is kept.

#### Documentation

- Tutorial 19, "An ability of your own" (`examples/t19_spells.py`): Ember Lance, built from a sound
  made by ear, ready-made particles with new shapes and behaviours, and phases of cues, cast at
  a training dummy; Frost Nova as it comes; and Drain, a ready-made one changed.

## [0.10.0] - 2026-12-17

The start of the game engine, `hearthglyph.engine`, for real-time games in the terminal. It
has a game loop with fixed steps and entities made of parts, plus physics with gravity, ledges,
lifts and raycasts. It can tell which keys are held and for how long, in any terminal. On top
of that come a camera with parallax, animation driven by rules, cutscenes and boss patterns
written as scripts, and replays with ghosts of your best run. Settings, rebindable controls and
achievements are shared by every game, and a developer overlay lets you slow time and step
through it. With it come a platformer template (`hearthglyph new --template platformer`), a
level editor that plays a level where you are, Ember Climb (a platformer in three levels with a
boss, built only on the engine) and a tutorial that builds one from nothing.

### Added

#### The game loop and the world

- `hearthglyph.engine`, the start of the game engine, with its guide in docs/ENGINE.md. First,
  the fixed-timestep loop (`hearthglyph.engine.loop`): `GameScene` runs a game's logic in
  `fixed_update(dt)` at a steady `rate` (60 steps a second unless set) whatever the frame rate,
  and draws between steps with `alpha`, so a game plays the same at 20 frames a second as at 144.
  `smooth(x, y)` makes values (`Smooth`) that are saved before each step and blended when drawn,
  with `jump` for teleports; `defer(event)` holds keys back to the start of the next step, so
  input lands on a step number (`tick`) and replays can repeat it; `paused`, `step_once()` and
  `app.speed` give pausing, single steps and slow motion. Slow frames run at most `max_steps`
  steps and drop the rest rather than piling up. `FixedStep` is the clock on its own, for loops
  outside a scene.
- Entities and parts (`hearthglyph.engine.entities`): a `World` of entities, each an id with
  parts attached (any object, one of each class), tags and a name, so a goblin is a set of parts
  rather than a class. `query(Position, Velocity, tag="enemy")` finds what systems work on;
  systems are functions `(world, dt)` run in order by `world.step(dt)`; `prefab` and `make`
  stamp out kinds of thing from data. Built-in parts: `Position` (blended between steps like
  `Smooth`), `Velocity`, `Box`, `Sprite` (a glyph or pixel art, with a depth), `Health`,
  `Brain` and `Lifetime`, with the systems that run them. `world.draw` draws sprites by depth
  (optionally lower-in-front for top-down games) from a camera origin. Entities destroyed during
  a step go at its end, so systems can loop safely, and everything runs in a fixed order.
- A spatial hash (`hearthglyph.engine.spatial.SpatialHash`) for what's near a point, inside an
  area or overlapping, which the world keeps up to date: `world.near`, `world.within` and
  `world.nearest` stay quick with hundreds of units (a thousand moving units with two hundred
  nearest-enemy searches take a few milliseconds a step).
- `World.place(entity)` brings one entity's place in the spatial hash up to date.

#### Input, physics and cameras

- Held keys (`hearthglyph.term.held`): every `App` keeps `app.held`, a `HeldKeys` that knows
  which keys are down and for how long, with chords (`all_held("ctrl", "s")`), axes
  (`axis("left", "right")`) and `"shift"`-style names for either side. A scene with
  `key_releases = True` asks the terminal for key repeats and releases through the kitty keyboard
  protocol (kitty, Ghostty, WezTerm, iTerm2, foot), and on Windows the console's key-up records
  are used, so held keys are exact and several can be held at once. Where releases never come
  (Apple Terminal, the Linux console, tmux), a key counts as held until its repeats stop, and a
  key silenced by another pressed after it (running, then jumping) is latched for a moment, so
  running jumps work. With two opposite keys held, `axis` goes the way of the last pressed. Every
  `GameScene` asks for releases and takes `self.keys` each step, a `KeyFrame` of what's held and
  what was pressed and released since the step before, so a tap between two steps is never lost.
- New events: `KeyRelease` (a key let go, sent only to scenes that ask) and `KeyboardMode` (the
  terminal's answer); `Key.repeat` marks repeats and `Key.base` the key without Shift, where the
  terminal says. The parser reads the kitty protocol's event types and typed text, the modifier
  keys themselves, keypad keys and F13 to F35. `Terminal.session(key_releases=True)`,
  `Terminal.enable_key_releases()` and `App(key_releases=True)`.
- Collision and physics (`hearthglyph.engine.physics`): `Physics(tiles, gravity)` attached to a
  world moves every `Body` as a box that stops exactly at the first solid tile or `Solid` entity
  in its way, however fast it goes, and records `on_ground`, `wall`, `on_ceiling` and the
  platform stood on. `Tiles` come from rows of text (`#` solid, `=` one-way floors you can jump up
  through and drop down through), a function, or a realm map. Jumping has coyote time (a jump
  just after walking off an edge still works), jump buffering (a jump pressed just before landing
  happens on landing) and `cut_jump` for shorter hops when the key is let go; bodies can bounce,
  fall at most `max_fall`, or ignore gravity for top-down games. Moving platforms are solids with
  a `Velocity` or a `Patrol` along points (back and forth or round, resting at each): they carry
  what stands on them, push what's in their way and say when they crush something. `Trigger`
  areas report what touches them (once, with `once=True`); `raycast` and `line_of_sight` work
  against tiles and entities. 300 bodies and 20 moving platforms take about 6 ms a step.
- Cameras (`hearthglyph.engine.camera`): a `Camera` follows an entity, a position or a function
  through a level bigger than the screen. The target roams a deadzone in the middle of the view
  without the camera moving; past it the camera eases after it, looks ahead the way it's moving,
  and stays inside the level's bounds (`Camera.bounds_of(tiles)`), centring levels smaller than
  the view. `pan_to` and `pan_to_entity` glide for cutscenes, then hold or go back to following;
  `shake` uses the toolkit's trauma shake; `origin(alpha, s)` blends between steps and keeps the
  view's size up to date; `to_screen`, `to_world` and `sees` convert and test points. `Layer`
  draws parallax backgrounds that move slower than the world (`draw_layers`), and `split` cuts a
  surface into views for split screen, a camera each.
- `Camera.shake_scale` scales every shake (the player's setting).

#### Animation, scripts and developer tools

- Animation (`hearthglyph.engine.animation`): an `Animation` part plays named clips (the
  toolkit's `Clip`, with frame events, priorities and a next clip) and picks between them by
  `Transition` rules written as data (`{"speed>": 0.5, "ground": True}`), one-off triggers
  (`"hurt"`, `"attack"`) and parameters read from the entity's velocity and body. Art faces the way
  the entity moves (text art is mirrored with `/` and `(` turned round), frame events such as
  `"hit"` and `"step"` go to `on_event`, and sprites come in `Look` layers that follow the same
  frames, so a sword follows the swing and a helmet can be taken off (`equip`, `unequip`, palette
  swaps with `recolor`). The `animations` system is part of every world. Text sprites may now have
  several lines, with see-through spaces.
- `hearthglyph.engine.sample.kindle()`: Kindle as a runner with idle, run, jump, fall, attack and
  hurt clips, a sword and a helmet, to start games from.
- Developer tools (`hearthglyph.engine.devtools`): `DevOverlay` shows, on F3, frames a second,
  frame time, cells redrawn and bytes sent, logic steps a second against the scene's rate, dropped
  time, entities and the time each system takes, the camera, held keys and values you `watch`;
  F4 outlines every entity's box. `HotReload` watches files and reloads levels (`tiles`), sprite
  layers (`look`) or anything else (`watch`) when they change, in place, keeping the game as it
  was (with a toast) when a file fails to load. `Tiles.load`, `Tiles.read` and `tiles.replace`
  read level files (rows of text, or JSON with a legend); `load_look` and `save_look` read and
  write sprite-editor files, so a character can be edited while the game runs.
- `App.overlays` (functions drawn over every scene) and `App.frame_ms`; the screen counts the
  cells (`last_cells`) and bytes (`last_bytes`) each frame writes; `World.profile` times each
  system into `World.timings`.
- Time controls for tuning (`TimeControls`): F5 pauses, F6 runs one step, F7 and F8 go slower and
  faster (×1/16 to ×4), F9 goes back to normal, with a note in the corner while time isn't
  running normally; the keys can be changed. `GameScene.time_scale` slows or speeds one scene
  with the same steps (so slow motion plays exactly the same game), and while paused a game
  scene's `alpha` is 1, so drawing shows the latest step exactly.
- Scripted sequences (`hearthglyph.engine.script`): cutscenes and boss patterns are generator
  functions where each `yield` says what to wait for: `wait` (or a number of seconds), the next
  step, `wait_until`, `wait_for` an event, `walk_to` (under physics, animated), `move_to` (a glide),
  `say` (a speech bubble over the speaker, typed out, until a key or for some seconds), `pan_to`
  (a camera pan), `play` (an animation clip), `together` and `race`, another script, or a
  `Command` of your own. A `Director` runs them inside every world step on game time, so they
  pause with the game and play the same at any frame rate, with `after` and `every` timers,
  `running` and `stop`, `advance` for speech and `draw_speech`. `Bus` is the event bus: `on`,
  `once`, `emit`, a `"*"` wildcard, and `post` to deliver at the next step.
- `walk_to`, `move_to` and `play` end, and their script carries on, when their entity is
  destroyed on the way, like a foe struck down in the middle of a swoop.

#### Replays, settings and achievements

- Replays and ghosts (`hearthglyph.engine.replay`): `scene.record()` keeps the keys of every step,
  the events deferred and the random seed in a `Replay`, and `scene.play(replay)` plays a fresh
  game back exactly, at any frame rate, then hands the keys back (`on_replay_end`). Game scenes
  have `seed` and `rng` for randomness that replays, and an optional `digest()` that replays
  check every second (`desync` says where a game went its own way). Replays save as small JSON.
  `GhostTrack` records where a character was and how it looked each step; `spawn_ghost` races it
  alongside the player in a faded palette, and `keep_best` keeps a run in a store only when it's
  faster.
- In a game scene `self.keys.held_for(...)` counts steps, so held times replay the same.
- Settings, controls and achievements for every game (`hearthglyph.engine.settings`):
  `GameSettings` keeps volume (overall, effects, music), a colour aid, screen shake, flashes and
  reduced motion with hearthglyph's other options (so the title screen's Options agree), applies
  them (`shake_scale`, `flashes`, `volume("effects")`, `apply_to(camera=..., animation=...)`), and
  aids colours for red-, green- or blue-blind sight or with stronger contrast. `Controls` names a
  game's actions and their keys, which players can rebind (kept per game); `controls.read(self.keys)`
  gives `down`, `tapped`, `let_go`, `axis` and `held_for` by action, and replays still work.
  `SettingsScene` is the menu for both, with "press the new key". `Stats` counts and keeps records
  (`add`, `best`, `most`); `Achievements` unlock when a stat reaches a goal or from code, with
  progress, hidden ones and a toast, listed by `AchievementsScene`.
- Colour aids in `chroma`: `aid_palette(colors, vision)` moves apart the colours a colour-blind
  sight confuses without making new pairs confusable (on random palettes it clears nearly every
  confused pair, where correcting colour by colour clears few), `daltonize` corrects one colour,
  and `boost_contrast` strengthens one.

#### Making games

- `hearthglyph new NAME --template platformer`: a complete platformer on the engine to play and
  change. A level edited as text (ground, ledges, coins, walkers, spikes, a lift, a checkpoint and
  the flag), the hero in a sprite file for the sprite editor, physics with coyote time and a
  narrower body than the art, a following camera with parallax, a sword, a pause menu with the
  shared settings and rebindable controls, achievements and stats, a replay of the last run
  (`--replay`), a ghost of the best, and `--dev` for the overlay, time controls and hot reload of
  the level and the hero. Every jump in the level was checked to be makeable. It comes with 8
  tests. Templates kept as folders live in `hearthglyph/templates`.
- The level editor (`hearthglyph.engine.leveledit`, `hearthglyph leveledit [FILE.txt]`, "Make a
  level" in Ember Climb, and `python game.py --edit` in the platformer template): paint a text
  level with every `GridEditor` tool and the mouse, set its details, see its problems as you go,
  and play it with F5, or from the cursor with F6, coming back from the game's menu. `LevelFile`
  reads and writes the format (`; key: value` details, then rows), `Brush` describes one
  character (`unique` ones like the start move when painted), `check_level` lists what's wrong,
  `blank_level` makes a new one, and `PLATFORMER_BRUSHES` are the template's characters.
  `Tiles.read` skips a level's details. `hearthglyph climb FILE.txt` plays a level of your own;
  playtests skip the opening lines and keep no times, ghosts or achievements. `GridEditor.busy` says whether a shape or a
  mouse stroke is in progress.
- Ember Climb (`hearthglyph climb`, and on the title menu), the engine's showcase: a platformer
  in three levels, the Hearth, the Ember Mine and Ash Peak, built only on `hearthglyph.engine`'s
  public API. Walkers, bats, lifts that go across and up, spikes, hearts and checkpoints; a short
  scene to open each level; and at the top the Cinder Warden, a boss whose patterns are scripts:
  it spits sparks (one at you, two either side of you, then a fan of three), swoops, then rests
  on the ground, the only time the sword can reach it.
  Levels open one after another, with best times, a ghost of your best run in each, par times and
  14 achievements, and the shared settings and controls. The levels are text files beside the
  code (`; name:`, `; sky:`, `; par:` and `; intro:` lines, then the rows), and the tests finish
  each one from a replay of a run found by search.

#### Documentation

- docs/ENGINE.md's examples are tested by running them, and its physics example has room above
  the ledge and draws the hero at his feet in a colour that stands out (he used to vanish off the
  top of the screen when standing on the ledge).
- Tutorial 18, "A platformer of your own" (`examples/t18_lanterns.py`): Lantern Run, built from
  nothing on the engine, with three lanterns that open a gate in a scripted moment, a best time
  with a ghost, and `--edit` for the level editor.
- GIFs of Ember Climb (a run through the Hearth, and the Cinder Warden put out) and of the level
  editor, made by `scripts/make_gifs.py` from replayed and scripted play.

## [0.9.0] - 2026-12-17

A release of network tools, all written from scratch with no dependencies, each with a screen
and a command-line mode that prints. Work out addresses and networks; ask DNS servers with a
client of its own and check a domain's mail set-up; read an email's route and its warning signs;
talk to a service byte by byte; see what's listening on this computer and check a host's ports;
watch latency, loss and traffic; and read packet captures, or capture live on Linux and macOS.
They are for looking after your own computers and networks: anything that touches a host outside
your own network asks first.

### Added

#### Addresses, names and mail

- `hearthglyph ip` (`hearthglyph.bench.ip`): addresses, networks and ranges worked out, with no
  network access. It reads `10.1.2.3/24`, netmasks and wildcard masks, ranges (`10.0.0.5 - 20`),
  IPv6, defanged addresses and the disguised forms browsers accept (one big number, hex, octal).
  It says what kind an address is from the IANA special-purpose registries (private, shared,
  loopback, link-local, documentation, benchmarking, multicast, 6to4, NAT64 and more), with its
  other forms, the IPv4 address inside an IPv6 one, and its network: mask and wildcard, hosts,
  broadcast, where the address sits, the networks either side. It splits networks into subnets,
  finds the blocks that cover a range exactly, merges lists into the fewest networks, and checks
  addresses against lists of yours (plain files or JSON). On screen it's worked out as you type,
  with the bits drawn, subnets to step into and back out of, and your lists kept; given a file, it
  tables every address in it. `--subnets`, `--count`, `--merge`, `--lists` and `--format
  text|json|csv` print instead.
- `hearthglyph dns` (`hearthglyph.bench.dns`): a DNS client of its own, with no dependencies. It
  builds queries and reads answers byte by byte, over UDP with EDNS and over TCP when an answer
  doesn't fit, asking this computer's resolver or any server. It reads A, AAAA, NS, CNAME, PTR,
  MX, TXT, SOA, SRV, CAA, DS, DNSKEY, SSHFP, TLSA, NAPTR, HTTPS and SVCB records (others as raw
  bytes), takes international names and addresses (for their PTR), and writes messages too.
  `compare` asks several resolvers and groups who agrees. The screen shows a name's records, its
  mail set-up, what resolvers say, and the raw answer as dig shows it; `--short`, `--tcp`,
  `--server`, `--compare` and `--format json` print instead.
- Mail checks (`hearthglyph.bench.mailauth`, `hearthglyph dns example.com --mail`): SPF read and
  weighed (`+all`, `?all`, missing `all`, deprecated `ptr`, several records), followed through its
  includes and redirect to count the lookups against the limit of 10 and the void lookups
  against 2; DMARC (policy, `pct`, reports and reports sent to another domain, subdomain policy,
  falling back to the organisation's record); DKIM keys found under the usual selectors (and
  yours) with their size read out of the key; MX (and null MX), MTA-STS, TLS reporting and BIMI.
- `hearthglyph headers` (`hearthglyph.bench.headers`): an email's headers (or a whole `.eml`) read
  for people, offline. The route, hop by hop, oldest first: who handed it on (the name it gave and
  the address it really came from), how long each hop waited, whether it was encrypted, and hops
  dated out of order. What the receiving server concluded (SPF, DKIM, DMARC, ARC, compauth; the
  top `Authentication-Results`, since lower ones can be forged), the DKIM signatures, and every
  header decoded. Warning signs, weighed and explained: a name shown that hides another address
  or uses a brand the sender doesn't own, a look-alike or punycode sender domain (your own, with
  `--own`, count most), an official-sounding name on a free mail address, replies going elsewhere,
  failed or missing checks, signatures from another domain or covering only part of the body,
  dates in the future or long before sending, programs, double extensions, macro and HTML
  attachments, links whose text shows another site, and links that look suspicious. `--network`
  (or `ctrl+n`, after asking) checks the sender's DMARC and each signature's key over DNS.

#### Connections

- `hearthglyph sockets` (`hearthglyph.bench.sockets`): talk to a network service by hand, like
  netcat. Connect over TCP, UDP or TLS (with the version, cipher and certificate shown, and
  `--insecure` to connect to one that isn't trusted, saying why), and see every byte both ways,
  as readable text with control bytes escaped or as a hexdump. Type escapes (`\r\n`, `\x00`, `\e`)
  or hex, with the line ending you choose. Or `--listen` on a port (this computer only, unless
  `--everywhere`) and see who connects and what they send, answer any of them, hang up on them,
  or `--echo`. Transcripts save as text, JSON or the raw bytes received. With `--say` and
  `--wait` it connects, says its piece, prints the replies and hangs up: a service's banner in
  one line.
- `hearthglyph ports` (`hearthglyph.bench.ports`): what's listening on this computer (from
  `/proc/net` on Linux, `lsof` on macOS, `netstat` on Windows), each port with its program and
  process, the service it usually is, and who can reach it (every network, this computer only,
  or one address), with a warning for databases, Redis, Docker, remote desktop and the like open
  to every network. Enter talks to a port in the sockets screen. `ports HOST [PORTS]` checks a
  host by connecting to each port (`22,80`, `8000-8100`, `common`; up to 1024), showing open,
  closed and filtered ports and what a service says first. A host outside this computer and your
  private network is only checked once you say it's yours to test (`--mine`, or confirming on screen).
- `hearthglyph netwatch` (`hearthglyph.bench.netwatch`): hosts probed every few seconds by timing
  a TCP connection (no administrator rights needed, unlike ping), each with its last, average,
  lowest and highest time, jitter and loss, a sparkline and a live chart, and a state (up, slow,
  down); alerts when a host slows past `--slow`, goes down (three tries with no answer) or comes
  back. Beside them, each network interface's traffic in and out (from `/proc/net/dev`,
  `netstat -ibn` on macOS, `netstat -e` on Windows). Hosts are kept for next time; samples save as
  CSV. `--rounds N` prints that many rounds and a summary (exit 1 if a host is down).

#### Packets

- `hearthglyph pcap` (`hearthglyph.bench.pcap`): packet captures read in pure Python: classic
  `.pcap` (either byte order, micro- or nanosecond times) and `.pcapng` (sections, interfaces with
  their time resolution, enhanced and simple packets), over Ethernet (with VLAN tags), raw IP,
  Linux cooked captures and BSD loopback; IPv4, IPv6, ARP, TCP, UDP and ICMP decoded. Summed up into
  flows (both directions together, who started them, their bytes, what they probably were, the
  sites seen in them), protocols, top talkers, DNS questions and answers, and the sites visited
  (TLS server names from ClientHellos, HTTP hosts). About 100,000 packets a second; flows and
  counts cover any size, the packet list the first 200,000. On screen: Summary, Flows (enter shows
  a flow's packets), Sites, DNS and Packets (enter shows a packet decoded and as a hexdump), all
  filterable; `ctrl+e` exports. `--format text|json|csv` prints. `write_pcap` and `build` make
  captures by hand.
- Live capture (`hearthglyph.bench.capture`, `hearthglyph pcap --capture IFACE`): packets read
  straight off an interface in pure Python, on Linux (a raw packet socket; `any` for every
  interface) and macOS (`/dev/bpf`), with administrator rights (`sudo`); Windows says it needs
  Npcap. A small filter (`host`, `src`, `dst`, `port`, `src port`, `dst port`, `tcp`, `udp`,
  `icmp`, `arp`, `ip`, `ip6`, with `and`, `or`, `not`), limits (`--packets`, `--seconds`), and
  `--write` to save it as a `.pcap` as it goes. On screen it's summed up live (protocols, biggest
  flows, sites, DNS); `s` stops and opens the whole capture. `--interfaces` lists what can be
  captured on. `pcap.Summarizer` sums packets up one at a time; `pcap.PcapWriter` writes as it goes.

#### Documentation

- GIFs of the seven new workbenches in the README, made by `scripts/make_gifs.py` from made-up
  data, so they come out the same on any computer.

### Fixed

- Tables of records (`RecordView`, `hearthglyph view` and every workbench) show very small
  numbers as `0.00001`, not `1e-05`.

## [0.8.0] - 2026-12-16

A release for role-playing. Conversations branch, with answers that depend on what the party has
done and that do things in turn, and maps have events: step somewhere, open a chest or beat a foe,
and lines are said, walls open, the ground shakes or a fight begins. Battles have a damage model
written down as rules an adventure can change, with attack types and a named damage scale;
monsters fight with tactics, change as they're worn down and answer back; fighters stand in rows,
heroes have limit moves and combos, and battles can go turn by turn at the speed you like. An
adventure can have its own items, monsters, quests, shops, encounter tables, statuses and
abilities, all written in its `adventure.json`, and tutorial 17 builds battles of your own on the
same engine.

### Added

#### Stories

- Conversations that branch (`hearthglyph.realm.dialogue`): nodes that say a line or several,
  answers that lead to other nodes, branches taken as soon as you arrive, and `next` to go on.
  Answers and branches can depend on flags, items, money, a quest's state, the party's level,
  a named foe beaten, having met the person or seen a node before (`not`, `any` and `all` combine
  them). Answers and nodes can set and clear flags, give and take items, pay and earn, heal, take
  on and hand in quests, and end by opening a shop, a night at the inn or a fight (which sets a
  flag if won). `{hero}`, `{name}`, `{money}` and `{currency}` are filled in. Flags are saved.
  `check_dialogue` explains anything wrong, by node and answer.
- Map files: a person's `"dialogue"`, written in them or named from the map's `"dialogues"`
  (written out laid out, so they read well), checked with the map. The map editor's **Write this
  person's conversation…** edits one with its problems listed as you type and `ctrl+t` to try it.
- Events in maps (`hearthglyph.realm.events`): when the party steps on a square or into an
  area of squares, arrives, opens a chest, a flag is set, or a named foe falls, and a condition
  holds, actions run in order: lines said a box at a time (with the speaker's portrait), a
  square changed (a wall opens), something removed, the party moved, the screen shaken, and every
  effect conversations have, ending in a shop, an inn or a fight if they say so. Once, unless
  `"once": false`. Map files keep them (one to a line), checked against the map; the map
  editor's **Write this map's events…** writes them with problems listed as you type. The sample
  cellar's Rat King taunts you as you come through the door.
- Hollis, in the Ember Mine, talks: his quest, the waystation, and a round for the old miners.
  The sample adventure's Lamplighter has a conversation too, and thanks you once the Rat King
  falls.

#### Battles

- The damage model (`hearthglyph.realm.rules`, [How battles work out](docs/DAMAGE.md)): every
  number in the battle maths in `Rules` (the usual numbers by default, so battles are as they
  were), which an adventure can change with `"rules"` in its `adventure.json` (checked, with
  "did you mean"). Physical blows have a type (slash, pierce, blunt) from the ability, the
  weapon, or the hero's job; fighters can be weak to or resist a type, more gently than an
  element (×1.5 and ×0.75). Skeletons and Slag Golems crack under blunt blows, bats are weak to
  piercing ones, and slimes and skeletons let them through. A named damage scale (light,
  medium, heavy, severe, massive) that abilities can be given instead of a power. Abilities can
  have accuracy, a critical bonus, several hits, armour-piercing, and fixed or percentage
  damage. The battle menu and the party screen say what each ability does ("Fire · heavy · all
  foes").
- How monsters fight (`hearthglyph.realm.tactics`): **tactics**, rules tried in order before a
  random choice (heal an ally below 30%, hit a hero's weakness, screech every third turn), with
  conditions on HP, the party, statuses and turns, and targets like the weakest hero or the one
  weak to the ability; a **clever** AI that heals and exploits weaknesses without any; **phases**
  that change a foe as it's worn down (it says so, gains a status, grows stronger, changes its
  abilities and tactics, calls for help), shown in battle with a burst of light; and
  **reactions**, counters and answers to being hit by blows, spells, an element or a type, or to
  an ally falling, taken at once outside its turn and never setting off another. An adventure's
  monsters can have all three. Ashmaw has two phases and snaps at whoever freezes him (the
  finale is a little harder: about 88% instead of 94% for a level-8 party, by simulation).
- Rows, limits and new targets ([How battles work out](docs/DAMAGE.md#rows)): fighters stand in
  the front or back row, and physical blows from or into the back do half (unless they're ranged,
  like a bow's); **Row** in the battle menu moves a hero, and heroes keep their rows in the save.
  A limit gauge, shown under the time gauge, fills as a hero is hurt and as they land blows; full,
  it offers their **Limit**: Hearthfire, Starfall, Sanctuary or Thousand Cuts. Two heroes with full
  gauges whose jobs go together use a **Combo** (Twin Flame, a warrior's and a mage's), spending
  both. Abilities can target a whole row of foes, or spread from one foe to the others. Auto
  battle uses limits and combos. `back_out`, `back_in`, `spread_share`, `limit_hurt` and
  `limit_hit` are rules an adventure can change; adventure monsters take `"row"` and weapons
  `"ranged"`.
- Battles turn by turn: `Battle(mode="turn")` goes in rounds, fastest first (the hasted twice, the
  slowed every other round), waiting for each hero's command, with the round shown. The pause
  menu's **Battles** chooses active time, wait or turn by turn, and **Battle speed** slow, normal,
  fast or fastest; both are saved with the settings.
- Tutorial 17, [Your own battles](docs/tutorials/17-battles.md) (`examples/t17_arena.py`): a pit fight on the
  battle engine with your own fighters, abilities, statuses, rules, a foe with tactics, phases and
  reactions, and your own screen, plus balancing it by simulation. `status()` defines a status in
  one call, and `hearthglyph.realm` now exports `ability`, `status`, `StatusEffect`, `STATUSES`,
  `Rules` and `MODES`. `auto_command` uses abilities of your own by what they do (heals, revives,
  spells and costly blows); the game's own heroes choose as before.

#### Adventures

- An adventure's own items, monsters, quests and encounter tables, in its `adventure.json`
  (`hearthglyph.realm.content`), used by name like the game's own in chests, shops,
  conversations, quests, fights and maps. Monsters borrow a look from the game's or are drawn
  with the adventure's sprites, with affinities written as words (weak, resist, immune, absorb).
  Maps can name an adventure's encounter table as their tier, and a monster on a map can name
  its own fight (`"encounter"`). Everything is checked as the adventure loads, explained by name
  and field. The sample adventure has a Cellar Rat, Lamp Oil and a rat-catching quest.
- An adventure's own shops (`"shops"`: name, keeper, greeting, stock with items held back until a
  quest is done, what kinds it buys back and at what rate), kept by people in its maps or opened
  by conversations and events. The adventure editor writes an adventure's items, monsters,
  quests, shops and encounter tables (`ctrl+p` → **The adventure's shops…** and the rest), with
  problems listed as you type. The sample Lamplighter keeps a cupboard with a Rat Spear for
  whoever deals with the rats.
- An adventure's own statuses and abilities: `"statuses"` (what they do each turn to HP and MP, to
  stats, to speed, losing turns until hit, damage taken, and whether they're harmful) and
  `"abilities"` (the game's ability fields) in `adventure.json`, checked, written in the adventure
  editor, and usable by its monsters, items and tactics. `{"learn": "ability"}` in a conversation
  or event teaches it to the party, or to one hero or job with `"who"`. The sample's rats gnaw,
  and the Lamplighter teaches Lamplight.

## [0.7.0] - 2026-12-16

A release for graphics. Pictures: PNG and GIF read and written with no dependencies, sprites
to and from PNG, images in `hearthglyph view`, real pixels in terminals that can show them and
dithering in those that can't. Motion that feels physical (bezier easing, springs, paths,
sprite clips, shake, flash and hit-stop) with a Reduce motion setting everything honours. Light:
coloured lights with shadows, and dark dungeons seen by them. Particles and effects: embers,
smoke, rain and a dozen more, lightning, lasers, explosions, auras, portals and dramatic
entrances, with `hearthglyph fx` to try them all. In the realm, every move in a battle has its
effect and named foes make an entrance, everyone walks from tile to tile, water and lava join up
at their edges, and maps can have tiles of their own.

### Added

#### Pictures

- `hearthglyph.term.image`: pictures with no dependencies. `read_png` reads every kind of PNG
  (grey, colour and palette, 1 to 16 bits, transparency, interlacing); `read_gif` reads GIFs,
  animated ones frame by frame with their delays; `write_png` writes small files (a palette when
  there are 256 colours or fewer). `Image` crops, scales by whole numbers, resizes (averaging
  when it shrinks), fits, blends over a colour, pastes, counts colours and spots pixel art saved
  blown up; `quantize` reduces colours by how alike they look; `draw_image` draws two pixels
  per cell.
- `ImageView`, and pictures in `hearthglyph view`: PNG and GIF files open as images, with zoom
  (`+` `-`, `0` fit, `1` actual size, the wheel), panning, a background for see-through pixels
  (`b`: checks, dark, light) and animation (`space`, `,` `.` frame by frame).
- The sprite editor exports PNGs (a frame or every frame side by side, at any size) and imports
  PNGs and GIFs (up to 32 colours; a sheet cut into frames, or a GIF's own frames; pixel art
  that was blown up comes back at its own size). `hearthglyph spriteedit picture.png` starts
  from a picture. `sprite_image`, `export_png`, `sprite_from_image` and `import_png` do the same
  from code.
- Real pixels: in kitty, Ghostty and Konsole (kitty's graphics protocol), iTerm2 and WezTerm
  (iTerm2's inline images) and foot and mlterm (sixel), pictures show at their own sharpness
  instead of as half blocks. `Surface.image()` draws the half blocks as always and asks the
  screen to show the picture over them; anything drawn over a picture afterwards (a dialog)
  hides it until it goes. Kitty gets each picture once and then only moves or hides it.
  `HEARTHGLYPH_GRAPHICS` (`kitty`, `iterm`, `sixel`, `off`) overrides what's worked out from the
  terminal (nothing is sent inside tmux or screen unless it's set), and `HEARTHGLYPH_CELL` gives
  the cell size in pixels when the terminal doesn't (`hearthglyph.term.graphics`).
- `dither()`: a picture in only the colours a 256- or 16-colour terminal has, by Floyd–Steinberg
  (for still pictures) or an ordered pattern (for animations, so it doesn't crawl). The image
  viewer dithers on such terminals, Apple Terminal included.

#### Motion, light and effects

- `hearthglyph.term.motion`: `cubic_bezier` easing (with CSS's `ease`, `ease_in`, `ease_out`,
  `ease_in_out`, plus `anticipate` and `overshoot`, in `EASINGS`) and `steps`; `Spring` (numbers or
  positions; presets gentle, snappy, bouncy, stiff, slow; retarget or `kick` at any time);
  `Path` (lines, bezier curves, smooth curves through points, arcs; travelled at an even speed)
  and `along()` to move on one; `Clip` and `ClipPlayer` (named runs of frames, events on chosen
  frames, one-off clips that go back to `idle`, priorities); `Shake` (trauma that decays),
  `Flash`, `HitStop` and `Popups`.
- Reduce motion: `set_reduce_motion()`, a **Reduce motion** option for every game, and
  `HEARTHGLYPH_REDUCE_MOTION=1`. With it on, shakes and freezes are off, springs and paths
  arrive at once, flashes are one soft glow instead of a flicker, pop-ups don't fly, and
  transitions fade instead of sliding or wiping.
- `hearthglyph.term.light`: `Light` (colour, radius, intensity, falloff, flicker, pulse, and a
  `cone` for spotlights), `LightMap` (ambient light, lights added up, walls casting shadows
  worked out once per map, beams with `add_ray`, `level`, `lit`, and `shade()` to light a
  `PixelCanvas` smoothly between cells, leaving emissive colours alone) and `shadowcast`.
  Flicker becomes a slow breath with reduced motion.
- `hearthglyph.term.fx`: a particle system in pixels. `Emitter` (rate and bursts, life, speed,
  angle, gravity, drag, wind, colours over life, size, dots, sparks or drifting flakes, glowing
  or mixed in like smoke, an area to be born across) and fourteen `PRESETS` (embers, sparks,
  fire, smoke, dust, rain, snow, magic, heal, bubbles, leaves, confetti, frost, poison). Effects:
  `Lightning` (forks, flickers with new strikes, chains through more points), `Beam` (charges,
  fires with a white core, sweeps, sparks where it hits), `Explosion` (a churning fireball,
  shockwave, sparks and smoke), `Shockwave`, `Aura`, `Trail`, `Portal`, `Rays` (shafts of light)
  and `Entrance` (darken, spotlight, light rays, rising motes and a title card). `FX` runs them,
  lights a `LightMap` with them, and collects screen flashes and shake; `blend` and `draw_line`
  for your own.
- `hearthglyph fx`: a playground for every effect and preset on a little stage, lit by them,
  with colour and size to change, replay, reduced motion to try, and `y` to copy the Python.
- More effects: `Slash` (a blade's arc), `Projectile` (flies along an arc with a trail and sets
  something off where it lands) and `Delay` (starts an effect later, for blows that land one
  after another). `FX.flash_canvas(scale=)` for a gentler flash.

#### Ashen Deep and adventures

- *Ashen Deep*'s battles hit harder: the one hit is knocked back and the attacker lunges in (on
  springs), flashes take the colour of the element, heavy blows and knockouts stop time for a
  moment and shake the screen, a hurt party shakes it too, and critical and super-effective hits
  say so ("-48 CRIT!"). Several numbers on one fighter stack instead of overlapping.
- Battles in *Ashen Deep* and adventures show every move (`hearthglyph.realm.battlefx`): attacks
  slash, Power Strike and Maul land with a shockwave, Flurry cuts four times, fire flies and
  bursts (Inferno engulfs, Cinder Storm rains meteors), ice shatters, bolt is lightning, Smite
  comes down as light, healing and buffs rise in their colour, and statuses, wails and spores
  each have theirs; thrown flasks arc. Hits, numbers and knockouts land when the effect arrives,
  and the fighters catch its light. Elites and bosses make a dramatic entrance with their name
  (enter skips it); Ashmaw's comes with lightning. Abilities without an effect of their own get
  one from what they are, and `ABILITY_FX` names one for any ability. Battle events now say what
  caused them (`BattleEvent.cause`). Calmer with reduced motion.
- Light in *Ashen Deep*: dark dungeons are lit by Kindle's flame (wider with the lantern),
  braziers and campfires, and the glow of lava, ember vents and sealed doors, stopped by walls.
  The party sees what's lit and in its line of sight, so the Ember Mine's waystation can be seen
  from down the gallery. By day, fires warm the tiles round them. The classic character map is
  lit too.
- Walking on the map: Kindle, townsfolk and monsters glide to the next tile instead of jumping,
  lifting one foot and then the other, and the view glides with Kindle
  (`hearthglyph.realm.walking.Walker`). `art.walk_cycle` makes the frames from any standing
  figure (those with no feet hop). With reduced motion they step their feet but arrive at once.
  The sprite editor previews a walk with `w`.
- Autotiling: water, shallows, lava and bog join up with their own kind and get an edge where
  they meet anything else, with rounded corners: foam that laps along the shore, a dark crust and
  a pulsing rim round lava, a muddy bank round bog.
- Lava churns: dark crust drifts on it with bright cracks round the plates, and bubbles swell and
  pop. Water catches the light here and there.

#### Map files and the map editor

- Things in map files can give off light (`"light": {"radius": 5, "color": "#ffcc66"}`), set in
  the map editor with **This gives off light…**. The sample adventure's cellar is now dark, lit
  by the Lamplighter's lamp.
- Tiles of a map's own: `"tiles"` in a map file draws tiles with sprites (any size; scaled to
  each zoom), walkable or not, see-through or not, animated when the sprite has frames, standing
  on a `ground` where the sprite is clear, and joined at their edges with `"joins": true`. The
  map editor makes them (`b` → A new tile from a sprite…) and lists them first; adventures'
  areas can draw them with the adventure's shared sprites.

## [0.6.0] - 2026-12-16

A release for adventures: your own games for the realm, made of maps, sprites and an
`adventure.json`, with an editor that works on the whole adventure, an Adventures list on the
title screen, and `hearthglyph play`. *Ashen Deep* gains a third dungeon, the Ember Mine, built
with the same tools, with an inn, a peddler and a new monster. Online card games can now be
watched, and end with a rematch.

### Added

#### Adventures

- Adventure folders: your own game for the realm, made of map files, sprites and an
  `adventure.json` that names the areas, the start, the exits between areas (both ways or one
  way, on stairs or caves), the currency and starting money, an intro, shared sprites, and a
  named foe whose defeat wins. `check_adventure` explains every problem by area (missing files,
  broken maps, exits off the map or on plain floor, an unknown start or goal) and warns about
  areas no exit reaches (`hearthglyph.realm.adventure`).
- `hearthglyph play DIR` plays an adventure from its own start screen (Continue, New game, Load
  game). Each adventure keeps its own saves, which remember its folder; a new game opens with
  its intro, and beating the goal shows a victory screen with its title.
- `hearthglyph new NAME --template adventure` writes a small adventure that works, to change:
  a village and a cellar joined by a cave, the Lamplighter, a lamp sprite and the Rat King.
- The adventure editor: `hearthglyph mapedit FOLDER` edits a whole adventure, one area at a
  time. `[` and `]` (or `ctrl+o`) switch area, offering to save first; `ctrl+n` makes a new
  area; among things, `o` makes an exit on the square under the cursor (offering to turn it
  into stairs), leading to a stairs or cave in any area or, one way, anywhere; exits show on the
  map. The title, intro, start, money, currency and goal are in the command palette; `F6`
  checks the whole adventure; `ctrl+s` saves the map and `adventure.json`; `F5` plays the whole
  adventure from the cursor with unsaved changes.
- An Adventures list (`hearthglyph adventures`, and **Adventures** on the title screen):
  hearthglyph's own adventures and every folder you've played or edited, most recent first, to
  play (enter), edit (`e`; a built-in one is copied first), make (`n`), add (`a`) or take off
  the list (`x`). One that can't be played says why. *The Lamplighter's Cellar* now comes with
  hearthglyph (`hearthglyph.realm.library`).
- People in map files can keep a shop (`"shop"`) or an inn (`"inn"`: the price of a night), and
  the map editor sets them, and a person's look, from the command palette. Map checks now catch
  unknown shops, quests and gifts, and inn prices that aren't whole numbers.
- [Making an adventure](docs/ADVENTURES.md), a guide to the format, the list and the editor.

#### Ashen Deep

- *Ashen Deep* has a third dungeon, the Ember Mine, down a cave in the Ashen Foothills. Hollis
  keeps the waystation at the top, an inn: a night costs 25 cinders, restores everyone, and is
  where the party wakes if it falls. Pip the peddler sells beside her (Smelling Salts, and
  Slagplate once the Foreman is gone). Below: a new monster tier with the Slag Golem (weak to
  ice, healed by fire), a lava river, a strongroom with the Delver's Band, and Hollis's quest,
  *The Foreman*.

#### Card games

- Watching online card games: `hearthglyph watch ADDRESS`, **Watch a game…** in "Play online",
  or `w` when a game you tried to join has already started. Watchers (up to eight) join from
  the lobby or mid-game, see only what's face up on the table (the game's view for seat `-1`),
  chat, and are listed in the lobby.
- Rematches: when an online game ends, everyone at the table is asked **Rematch** or **Not
  yet**. The same seats play again once everyone still there says yes, or when the host deals
  anyway; anyone who leaves has their seat played by the computer. Each new game is a new deal,
  and the table keeps a tally of games won.

### Changed

- Online play speaks a new version of its protocol (2): someone on an older hearthglyph is told to
  update instead of joining.

### Fixed

- Gin Rummy's table view no longer fails for a viewer without a seat.

## [0.5.1] - 2026-12-15

### Fixed

- A transition that replaces the only scene no longer ends the app. Started on its own
  (`hearthglyph realm`), *Ashen Deep* quit as soon as you chose Continue or New game, and the
  showcase's "Fade to a fresh showcase" did the same when it was started directly.

## [0.5.0] - 2026-12-15

A release for art: a colour library and a colour workbench, painting tools for the map and
sprite editors, a sprite editor with painter's shading and animation, and maps that use your own
sprites. In *Ashen Deep*, the walking map zooms in for more detail, and Kindle, Wren, Sera and
the eight townsfolk are redrawn, each shaded and outlined.

### Added

#### Colour

- `hearthglyph.term.chroma`, a colour library: OKLab, OKLCH, HSL and HSV; `mix` and
  `gradient` in any of them; `lighten`, `darken`, `saturate`, `desaturate`, `rotate`, `warm`,
  `cool`, `grayscale` and `invert`; `ramp` and `tones` for painter's shading (shadows cool,
  light warm); `harmony`; WCAG `luminance`, `contrast`, `meets` and `readable`; `nearest` and
  `distance`; `simulate` and `confusable` for colour-blindness; and `Palette`. Colours beyond the
  screen's range keep their hue (chroma is lowered, not clipped).
- `lerp_color`, `Gradient` and `pulse` take a `space`, so animations can blend in OKLab or OKLCH.

#### Drawing and editing

- Painting tools in `GridEditor`, so the map and sprite editors both have them: lines (`l`),
  hollow rectangles (`R`), ellipses (`c`) and hollow ones (`C`), shown as you shape them; spray
  (`s`); replace every cell like this one (`a`); and mirror painting (`m`: left-right,
  top-bottom, both), which copies every stroke, shape and fill to the other side. With the
  mouse, `GridEditor.tool` drags out shapes, fills or sprays. `paint_commands()` puts them all in
  an editor's command palette and `status()` says what's in use. `line_cells`, `ellipse_cells`
  and `shape_cells` give the cells of each shape.
- `GridEditor.brush_fn`: a brush that depends on what's already there (like shading), used by
  space, strokes, shapes and spray, with mirror painting and one undo per stroke.
- `hearthglyph spriteedit [FILE.json | SPRITE]`: a sprite editor built on `GridEditor`. Paint
  with rectangles, fill, pick-up and undo; add, change and remove colours; animation frames
  (copy, add, delete, reorder, speed) sharing one undo history; flip, shift and resize across
  every frame; a live preview at real size, playing or paused, outlined or not, on dark, grass,
  stone, sand or snow; open any of the game's sprites or townsfolk; "Copy as Python" for the
  `sprite(...)` code. Sprite files (`hearthglyph.realm.spriteedit`): `load_sprite`,
  `save_sprite`, `check_sprite`, `sprite_data` and `register_sprite`, which adds one to the game.
- Shading in the sprite editor: `t` makes light and shadow tones of the brush colour (the
  command palette makes a five-shade ramp), remembered in the sprite file as `"ramps"`; `+` and `-`
  step the pixel under the cursor lighter or darker along its ramp (or the nearest shade of the
  same hue, in hand-made palettes), and the mouse can shade too. Colours can be lightened,
  darkened, brightened, greyed out, warmed and cooled in place. Onion skin (`u`) shows the frame
  before; the preview can show the sprite as someone with protanopia, deuteranopia, tritanopia
  or achromatopsia sees it.
- Map files can use your own sprites: `"sprites"` lists sprite files (from the map's folder) or
  sprites written in, and monsters, named foes and people take `"sprite"` to be drawn with one; a
  monster or foe leads its battle in that look. A new `prop` thing is a sprite that stands there
  (solid unless `"solid": false`, saying its `text` when bumped). Sprites join the game's art
  under the map's name (`map_vault_lamp`). In the map editor: **Add a sprite file…**, `p` places
  a prop and `g` gives a creature or prop a sprite.

#### Ashen Deep

- Map zoom in *Ashen Deep*: `+` and `-` step the pixel map between far, middle and close, and
  the pause menu has a Map zoom setting (fit the window, far, middle, close) that is remembered.
  Far is the look you know; middle outlines every sprite; close draws Kindle in her full battle
  sprite, townsfolk and chests full size, and monsters from their battle art.
- Sprite outlines, with a warm ember edge next to fire instead of black: `art.outline()`, with
  `art.GLOW` naming the letters that glow in each sprite and `art.OUTLINE_PALETTE`.
- Kindle, Wren and Sera redrawn alike at 12×16, each with a palette of their own and a light, a
  base and a shadow tone for every material, and an idle animation each: Kindle's flames
  flicker, the fire on Wren's staff dances and Sera's gem glints. Heroes are outlined in battle.
- The eight townsfolk drawn as themselves, at every zoom, in place of one tinted person: Old
  Bram with his lantern, Mara with her herb basket, Sir Aldric in armour, Tobin with a pitchfork,
  Wynn with a fishing rod, Sister Elwen in her hood, Ranger Hask with a bow and Orla with her
  hammer (`mapart.PEOPLE`). People in map files can borrow one of these with `"look"`.

#### Workbenches

- `hearthglyph colors [COLOUR ...]`, a colour workbench: the colour in every form, with OKLCH
  lightness, chroma and hue sliders, and tabs for its ramp, its harmonies, its contrast on a
  background (with the nearest colour that passes AA), how it and your palette look to
  colour-blind players (warning about colours that look alike), your palette (kept between runs)
  and a small theme built round it. Click any swatch to use it. The palette exports as JSON,
  CSS, Python, a GIMP/Aseprite `.gpl` or plain hex. On the command line, `--ramp`, `--harmony`,
  `--contrast`, `--simulate`, `--export` and `--format json` print instead (`bench.colors`).

### Changed

- Monster art is only ever shrunk to fit a tile, never blown up.
- Wren is hand-drawn now instead of coming from the sprite sheet.

## [0.4.0] - 2026-12-15

A release for tools: four workbenches on the command line (`decode`, `url`, `http` and
`view`), `hearthglyph new` for starting a project, and the toolkit pieces they're built from:
viewers for tables, JSON, logs and bytes; logs read into columns with a filter language and
summaries; running programs with live output; diffs; charts; key bindings people can change,
with a `?` help and one command palette; remembered layouts; forms from argparse; and the
clipboard.

### Added

#### Workbenches and tools

- `hearthglyph view FILE` opens any file in the right viewer: logs as filterable columns, CSV and
  JSON lists as tables, other JSON as a tree, Markdown formatted, code highlighted, anything
  binary as hex. `v` switches to another view of the same file, `--follow` tails a log, two files
  are compared, and with no file you choose one.
- `hearthglyph new NAME` starts a project with a test, a README and a `make_scene()` for
  recording: `--template app` (a task list) or `--template tool` (a form from argparse,
  background work and a filterable table).
- `hearthglyph decode`, a workbench for encoded data (`hearthglyph.bench.decode`):
  - 70-odd operations: Base64 (standard, URL-safe, unpadded), Base32, Base58, Base85/Ascii85,
    hex, binary, octal, decimal codes, percent-encoding, HTML entities, quoted-printable,
    uuencode, `\x`/`\u` escapes, punycode, UTF-16 and other text encodings, ROT13/Caesar,
    ROT47, XOR with a key and a one-byte XOR finder, gzip/zlib/deflate/bzip2/xz both ways,
    MD5, SHA-1/2/3, BLAKE2, CRC32, Adler-32 and HMAC, JWTs (decoded, never verified), JSON,
    email headers (RFC 2047), PowerShell `-EncodedCommand`, UUIDs (version, and when v1/v6/v7
    ones were made), and timestamps (Unix s/ms/µs/ns, FILETIME, WebKit, Apple, or ISO to all).
  - Recipes chain them (`from_base64 | gunzip`), with a text form, saving by name, and every
    step's output to look at. A step that fails says why.
  - Magic works the recipe out, layer by layer, trying only the decoders the input could fit.
  - Analysis: entropy, readable strings, file types from their first bytes, and a description
    of what some bytes could be.
  - On the command line, `--recipe`, `--magic` and `--describe` print the result, so it works in
    pipes; `--list` lists everything.
- `hearthglyph url`, a defensive look at a URL, entirely offline (`hearthglyph.bench.url`):
  - It takes the address apart: the real host behind `user@host` tricks, IP addresses in
    disguise (one big number, hex, octal, short forms), percent-encoded names, Unicode names and
    their punycode, look-alike letters, and addresses hidden in the query (even Base64-wrapped).
  - Lookalikes of well-known sites and of your own domains (`--own`, or `ctrl+o` on the screen):
    look-alike characters, one letter off, the same name under another ending, the name with
    words added, and a brand name placed before the real domain.
  - Warning signs, each with points and a plain reason, add up to a score and a verdict.
  - Defang and refang; finding URLs (defanged ones too) in any text; reports in CSV, JSON and
    Markdown (with every URL defanged), worst first.
  - Screens for one URL and for a list, and a compact list of domain endings
    (`load_suffixes()` takes the full Public Suffix List).
  - Network checks, only when asked (`--network`, or `ctrl+n` on the screen after a
    confirmation) (`hearthglyph.bench.netcheck`):
    - DNS;
    - the TLS certificate (read even when it isn't trusted, saying why);
    - the redirect chain, followed one hop at a time with no cookies and no scripts, noticing
      meta refreshes and JavaScript redirects;
    - the final page's title and missing security headers;
    - the domain's age (RDAP, then WHOIS).

    They add their own warning signs: a domain registered days ago, an untrusted certificate,
    redirects to another site. Addresses inside your own network are refused unless
    `--allow-private` is given.
  - Defanging whole texts: `--defang` on a file or piped text defangs every URL, domain, IP
    address and email address and leaves the rest alone; `--refang` undoes it; `--indicators`
    lists them by kind.
- `hearthglyph http`, a request workbench (`hearthglyph.bench.http`):
  - Requests are written in the `.http` text form (as in VS Code's REST Client and JetBrains):
    `###` between requests, `@name = value` for `{{name}}`, headers, then a body.
  - `ctrl+r` sends the request under the cursor. The response shows its body (JSON indented,
    binary as hex), headers, redirects and a timing bar: DNS, connect, TLS, wait, download.
  - Curl commands can be pasted in (`ctrl+u`) and requests copied out as curl (`ctrl+t`).
  - There's a history of what you've sent, switches for following redirects and checking
    certificates, and saving and opening `.http` files.
  - `--send` prints a response like `curl` does (`--include` for headers, `--format json`,
    `--pick` to choose a request in a file), with exit code 2 for an error status.

#### Data, logs and charts

- Data viewers (`hearthglyph.term.widgets.viewers`, also importable from `hearthglyph.term`):
  - `table_for` turns a CSV, TSV, JSON or JSON Lines file, CSV text or a list of dicts into a ready
    table, with columns sized to their contents and numbers right-aligned and sorted as numbers.
    `read_csv` (delimiter and header worked out for you) and `read_records` give the rows alone.
  - `JsonView`: explore JSON as a tree that opens as you go (big lists a few hundred items at a
    time), coloured by type, with the selected value's path (`$.users[3].name`) and search.
  - `LogViewer`: lines coloured by level, a filter and a minimum level, search that wraps round,
    wrapping, and follow mode. `follow_file` tails a file like `tail -f` and copes with rotation,
    truncation and a file that disappears and comes back.
  - `HexView`: offset, hex and text columns for bytes or a file of any size (read a page at a
    time), with a cursor, `goto` and `find` (text or `de ad be ef`).
- `Table.extend()` for adding rows in batches.
- Logs as columns (`hearthglyph.term.logs`):
  - `parse_log` and `read_log` read web server access logs (nginx and Apache), syslog (both
    kinds), JSON Lines and `key=value` logs into records with columns, working out the format for
    you, or use a regular expression with named groups. Times become real times and numbers real
    numbers. Lines that don't fit are kept, not dropped. `.gz` files are read as they are.
  - A filter language: `status >= 400 and path ~ "/admin"`, with numbers, times, text, wildcards,
    regular expressions, `and`, `or`, `not` and brackets. Mistakes say where they are, and a
    misspelt column suggests the right one.
  - Summaries: the most common values, number statistics (median, 95th percentile...) and events
    per minute.
  - Export to CSV, JSON or JSON Lines.
- `RecordView`: a table of records with that filter line (applied as you type), a summary panel,
  "only this" and "not this" drill-down, hiding columns, copying a row and exporting what's shown.
  `RecordView.from_log(path)` opens a log in one line.
- Comparing (`hearthglyph.term.diff`): `diff_lines` and `unified` for text, with the changed
  characters inside a line marked, and `diff_json` for JSON, key by key, matching list items by an
  `id` field if you like.
- `DiffView`: side by side or one above the other, jumping between changes, showing every line or
  only those near changes, and ignoring spacing.
- Charts: `LineChart` for one or more live series, drawn with braille dots for smooth lines,
  with a scale and a legend; `Histogram` (and `histogram()`) for how values are spread.

#### Building apps

- Running programs (`hearthglyph.term.process`, also importable from `hearthglyph.term`):
  - `run_command` starts a program and hands you each line of its output on the app's thread as
    it arrives, marked as output or error. Progress bars drawn with `\r` show their final state,
    colour codes are removed (or kept), and you can send it input. `cancel()` asks it to stop and
    then makes it, its child processes included. A program that can't start is reported, not
    raised.
  - `ProcessPanel`: a command with a status line (time while running, then the exit code) over its
    live output, with errors in red. `r` reruns and `c` cancels. With `every=`, it's watch mode:
    rerun every few seconds, showing the latest output with changes highlighted, like `watch -d`.
  - `Jobs` and `JobsPanel`: run many commands at once with a limit on how many run together, and
    see them as a table with the chosen job's output below it.
  - Anything still running when the app closes is stopped.
  - Output arrives as it's written: Python programs are run unbuffered, and `pty=True` (macOS and
    Linux) runs any command in a pseudo-terminal, so programs that hold output back when piped
    write line by line, as in a real terminal.
- Keys and commands (`hearthglyph.term.keymap`): a `Keymap` of named actions and their keys, for a
  scene (`scene.keymap`) or the whole app (`app.keymap`). `app.keymap.standard()` adds `?`, a help
  overlay listing every key where people can change them, and `ctrl+p`, the command palette
  listing every action. Changed keys are saved (only the changes) when the keymap has a file;
  `Keymap.for_app(name)` puts it in the app's config folder. Ctrl, Alt and function keys run
  their action before the scene; plain keys only when the scene doesn't use them. Dialogs keep
  app-wide keys out (`Scene.app_keys`).
- `Layouts` remembers how someone left an app: split sizes, the chosen tab, a table's sort and
  filter, a log's filter, a record view's filter and columns, plus small values of your own.
  Widgets join in with `layout_state()` and `restore_layout()`.
- Forms from argparse: `ask_args(parser)` parses the command line as usual, but with no
  arguments in a terminal it shows a form to fill in. Each argument becomes a checkbox, a
  dropdown or a text box, checked with its own `type`; `form_for(parser)` gives the form alone.
- `LogViewer.capture_logging(app, logger)` shows Python `logging` records, from any thread.
- `app.copy(text)` puts text on the clipboard through the terminal (OSC 52), over SSH too.
- `app.on_close(fn)` runs `fn` when the app closes, for stopping and closing things.
- `LogViewer.add(text, stream="err")` marks a program's error output, shown in red.
- `pilot.wait_for("text")` in tests: keeps the app running in real time until the text is on
  screen, for work done on other threads.

#### Examples

- Tutorial 16 and `examples/t16_health.py`: a health dashboard that watches sites (status,
  response times, certificate days, uptime) on worker threads, with a chart for the chosen site.

### Fixed

- Calls queued from other threads (`app.call_soon`, and so finished background work and network
  messages) could be lost if several threads made the app's first such call at the same moment.
  The machinery behind them was created on first use without a lock, so two threads could each
  create their own copy.

### Changed

- `Table` is much faster with lots of rows. With 100,000 rows, typing in the filter takes 10–25 ms
  a key instead of half a second, and adding a row to a sorted table takes 0.1 ms instead of 90.
  The selection now follows the same row object, not just an equal one.
- Esc in a dialog with several buttons now picks the last one ("No", "Cancel", "Keep playing"),
  so you can always back out with it.

## [0.3.0] - 2026-12-15

A big release: Windows support, online card games, three new card games, saved card games and
statistics, shops and cinders in Ashen Deep, a map editor and a second dungeon, Alien Chase
difficulties and high scores, shared options, and new toolkit pieces for motion, saving,
recording, background work, networking and testing.

### Added

#### Toolkit

- `hearthglyph.term.anim`: easing curves, tweens (numbers, colours, tuples), timelines, an
  attribute `Animator`, `Frames`, gradients, text effects (typewriter, scramble, gradient,
  wave), a particle emitter, and scene transitions (fade, dissolve, wipe, slides).
- `App.push` and `App.replace` take `transition=` and `duration=`.
- Saving: `Store` (named, atomic, checksummed, versioned saves with migrations and automatic
  recovery from backups), `Settings`, `atomic_write`, and per-user `data_dir`/`config_dir`.
  New errors: `StorageError`, `CorruptSaveError`, `SaveVersionError`.
- `History`: undo/redo for any change, with groups, a limit and unsaved-changes tracking.
- New widgets and dialogs: `CommandPalette` (fuzzy search, recent commands first), `FilePicker`
  (open, save as, choose folder; filtering, hidden files, pasted paths), `Markdown` (headings,
  lists, emphasis, links, quotes, tables, highlighted code blocks), `CodeView` (Python, JSON,
  TOML/INI and shell highlighting, line numbers) and `DatePicker`. `fuzzy_match` and
  `fuzzy_filter` for your own lists.
- `GridEditor`: an editable grid (paint, rectangles, flood fill, pick up, mouse drag, scrolling,
  undo/redo, overlays) for tile, level and pixel editors. `ask_text` for one-line questions.
- Recording: `app.record("demo.cast")` or `.gif`, `hearthglyph TARGET --record FILE`, scripted
  recordings with no terminal (`--headless 100x30 --keys "ctrl+p type:reader wait:1 enter"`, or
  `record_script()`), recording any Python file (`hearthglyph my_app.py --record x.gif`), and
  `hearthglyph play FILE.cast`. Casts need nothing; GIFs need the new `gif` extra
  (`pip install 'hearthglyph[gif]'`).
- A pytest plugin (`hearthglyph.testing`, registered automatically): the `pilot` fixture drives an
  app (press, type, click on text, wait, paste, resize) and `snapshot` compares the screen, as
  text or SVG, with `__snapshots__` files, with `--snapshot-update` to write them.
- Background work: `app.spawn(coroutine)`, `app.run_in_thread(fn)`, `app.call_later`, `app.every`
  and `app.call_soon`, with results and errors delivered on the app's thread.
- Networking (`hearthglyph.term.net`): `listen` and `connect` for JSON messages over TCP, with
  every failure reported as a reason rather than an exception, plus `parse_address` and
  `local_addresses`.
- `App.speed`: run scene time faster or slower (animations, intros, computer players and battles
  follow it; toasts and the frame rate don't).

#### Windows

- **Windows support** (Windows 10 and later), with no extra dependencies: `term/winconsole.py` drives
  the console through the Win32 API with `ctypes`.
  - Keys, the mouse, pastes and focus reports arrive as the same escape sequences as on macOS and
    Linux, so apps and games run unchanged. Where the console can't send sequences (or with
    `HEARTHGLYPH_WINDOWS_INPUT=legacy`), its key and mouse records are translated instead.
  - Resizes are noticed whether or not the console reports them, Ctrl+C works in both modes, and the
    console's modes are put back on exit.
  - 24-bit colour in Windows Terminal and the Windows 10+ console.
  - Saving retries for a moment when another program (a virus scanner, the search indexer) briefly
    holds the file, and the save dialog refuses names Windows can't store (`CON`, `a?b`, `name.`).
  - CI runs the test suite on Windows, and on Linux with missing text encodings treated as errors.

#### Card games

- Three new card games, each playable online too:
  - **Euchre**: partnerships, the right and left bowers, ordering up, stick-the-dealer, marches and
    euchres, to 10 points.
  - **Gin Rummy**: sets and runs found automatically (the arrangement with the least deadwood), knocking,
    gin, lay-offs, undercuts, to 100 points.
  - **Cribbage**: the crib, the starter and his heels, pegging (fifteens, thirty-ones, pairs, runs, go, last
    card), the show with fifteens, pairs, runs, flushes and his nobs, to 121.
- Online card games: host any multiplayer game (`hearthglyph hearts --host`, or `o` in the card
  table) and join from other machines (`hearthglyph join ADDRESS`). Each seat only receives what
  it may see, moves are checked by the host, the computer fills empty or dropped seats, players
  can rejoin, and `/` chats.
- Card games are saved and counted (`cards/saved.py`):
  - An unfinished game is saved after each of your moves. Pick the game again to resume it, or start
    over. A saved game is the seed and the moves, replayed on resume, so every game (custom ones too)
    is saved without its own save format.
  - Your record in each game: played, won, lost, abandoned, the current streak and the best. It's in
    the launcher's preview, in the game-over box, and in full on the new statistics screen (`s`).
  - Leaving a game asks whether to keep it for later or abandon it.
- `hearthglyph <card game>` resumes your saved game, like the launcher (`--seed` still deals fresh).
- `GameState.tell(player, text)` for log lines only one player sees.

#### Ashen Deep and the realm toolkit

- Ashen Deep saves: three slots and an autosave (at campfires and on quit), a start screen with
  Continue / New game / Load, a pause menu on `esc` (save, load, settings, help, quit), `ctrl+s`
  to save, and remembered settings. Saves hold only what play changed, so they're a few KB.
- Shops in Ashen Deep (`realm/shops.py`): Mara's Remedies in Hearthstead and Orla's Forge in the
  foothills. Buy and sell, see what each piece of gear would do for each hero before buying, and put
  it on straight away or later from the items screen. Orla forges steel once her quest is done.
  Nine new pieces of gear (bronze, steel, ash, ember and leather among them), and every piece now
  has a price.
- Every game picks the name of its money: a `Currency` (name, symbol, colour) on the party. Ashen
  Deep's is **cinders** (✦). `Party.earn`, `Party.spend`, `Party.equip` and `Party.gear_change`.
- Map files for the realm (`hearthglyph.realm.maps`): hand-made areas as JSON with a legend,
  rows, chests, monsters, named foes, people and signs, checked with clear errors and warnings.
- The map editor: `hearthglyph mapedit [FILE]`. Paint, place things, undo anything, see problems
  as you go, import any Ashen Deep area, and press F5 to play the map. See
  [tutorial 14](docs/tutorials/14-maps.md).
- The Drowned Vault: a second, hand-made dungeon under Mirror Lake, with a locked treasure room,
  a named foe and a new reward. Its map ships as `realm/maps/vault.json`.
- ctrl+p opens a command palette in the showcase and in Ashen Deep. The showcase has a Reader
  tab (Markdown beside highlighted code, with a file picker) and a calendar on the Layout tab.

#### Alien Chase and the launcher

- Alien Chase has a start screen with three difficulties (easy, normal, hard) and a high-score board
  for each: the five best runs, fewest turns first, plus wins and losses. A win that makes the
  board says so. `ChaseScene(difficulty=..., scores=...)`, `ChaseScores`, `ChaseMenu`.
- Options for every game, on the title screen: the colour theme and the speed. Both apply at once,
  are saved, and are used by every app the `hearthglyph` command opens (`games/options.py`).

#### Docs

- A Motion tab in the showcase (alt+7), [tutorial 11](docs/tutorials/11-motion.md) and its
  example, and cookbook recipes.
- [Tutorial 12](docs/tutorials/12-saving.md) (a sketchpad with saving and undo) and cookbook recipes.
- [Tutorial 13](docs/tutorials/13-notes.md): a Markdown notes app.
- [Tutorial 15](docs/tutorials/15-network.md): background work and a LAN chat room.
- Animated GIFs in the README and docs, made by `scripts/make_gifs.py` from real headless runs.
- [The lore of Kindle](docs/KINDLE.md): the little flame in the hearth, and the shapes it takes in
  each game. The README tells the start of it, the title screen carries its motto, and Ashen Deep's
  "How to play" opens with Kindle's part of the story.
- A GIF for every game: the card table (Hearts), Klondike, Alien Chase from its new start screen,
  and buying at Orla's Forge join the existing ones, and the rest are re-recorded.
- [CONTRIBUTING.md](CONTRIBUTING.md): setting up, the checks CI runs and how the code is written,
  plus bug and idea forms and a pull-request template on GitHub.

### Fixed

- Online play: a player could end up with two card tables, one of which never heard it was their
  turn, so the game stalled. When the host started a game, its first two updates could both reach
  the join screen before the table took over. Messages now go to whoever is listening when they're
  handled, not when they arrived. The online test that showed it also seated its two players in a
  fixed order (it had depended on which reached the host first).
- Text drawn without a background colour no longer clears the background underneath it.
- Map monsters and named foes with any name now show their sprite on the pixel map.
- Finding this machine's network address never waits on a name lookup (which can stall for
  seconds on macOS), is cached, and happens once per lobby instead of on every frame.
- `scripts/make_reference.py` formats the command-line help at 80 columns, so the docs check
  passes in a terminal of any width.
- Starting a scene transition while another is still running no longer leaves the first one
  stuck on the stack.
- `atomic_write` gives new files normal permissions (it used to leave them readable only by you)
  and keeps an existing file's permissions.
- The file picker refuses file names that are too long or contain line breaks, instead of
  failing with an operating-system error.
- The file picker keeps the end of long paths visible (the folder you're in) instead of cutting
  it off.

### Changed

- Money is called money in the realm toolkit: `Party.money` (was `gold`; `party.gold` still works),
  `Quest.money`, `Rewards.money`, `Combatant.money_reward` and the bestiary's `money=`. Ashen Deep
  saves move to format 2; older saves are upgraded when loaded.
- `hearthglyph realm` and the launcher open Ashen Deep's start screen instead of a new game.
  `esc` in the game opens the pause menu (quit is in there).

## [0.2.0] - 2026-12-14

Ashen Deep becomes a pixel-art RPG with quests, and Alien Chase gets a UFO.

### Added

- **A pixel-art map for Ashen Deep.** Every tile is a little picture: shaded broadleaf trees and
  pines, boulders, cottages with roofs, windows and doors, fences, wells, gravestones, ruins,
  rippling water and lava, swaying wheat, flickering campfires. Kindle, the villagers, chests and
  every monster stand on the map as sprites, and nearer things overlap farther ones. The camera
  follows you, tiles are 4 or 6 pixels to fit the window, and `v` switches to the classic
  character map.
- **Quests**: eight people with their own quests (find an item, defeat N of a monster, or slay a
  named foe), a conversation box with portraits, a quest log (`j`), and rewards of gold, EXP,
  items and new gear (Dawn Charm, Ranger's Cloak, Guard's Crest, Dragonhide Mail).
- **New monsters**: the Shade and the Wraith (both shrug off weapons), the Abomination, and
  **Ashmaw, the Cinder Dragon**, the new final boss. Named foes (Warchief Grub, the Bog
  Abomination) lead their own groups into battle.
- **Pixel art for every hero and monster** in battle, with the party facing the enemies. Large
  versions are used when the window has room.
- **Tiles that vary and animate** (`Tile.variants`, `Tile.anim`, `Tile.look`), and new tiles: crops,
  fences, wells, windows, graves, ruins, bog, reeds, dead trees, ash, ember vents and an anvil.
- **Sprite-sheet importer** (`scripts/import_sprites.py`): cuts characters out of a sprite sheet,
  scales them to terminal pixels in two sizes and recolours them with per-sprite colour ramps.
  Much of the realm's art comes from `assets/realm-sheet.jpg` this way.
- **Alien Chase in pixel art**: a UFO flies in and beams the aliens down one by one, then a
  "Kindle vs Aliens" card. Tall grey aliens roam a board of grass, boulders and trees; Kindle, a
  little flame, burns down to ash if caught. Steps slide smoothly and caught aliens burst into
  sparkles. Any key skips the intro.
- Toolkit: `PixelCanvas` (compose overlapping pixel art, then draw it two pixels per cell) and
  `draw_pixels`; `spawn_group()`, and a `"physical"` affinity that resists weapon damage.
- **Fuzz tests**: every screen is driven with random keys, clicks, drags, pastes and resizes at sizes
  from 1×1 to 300×90.

### Changed

- The party leader is now **Kindle**, a flame-haired warrior (formerly Aldric), with Wren the
  wizard and Sera the cleric.
- The overworld is reworked: Hearthstead is a village with cottages, a well and a garden, plus
  Tobin's farm, the Hollow Graves with a ruined chapel, the Gloam Marsh, Orla's forge camp and
  the ash-covered Scorch.

### Fixed

- The generated API reference is now identical on every Python version (enum signatures differed).

## [0.1.0] - 2026-12-14

The first release.

### Added

- **Kindle**, the mascot, animated in pixel art on the title screen, and `draw_pixels` for
  two-pixels-per-cell sprites.

- **Terminal toolkit** (`hearthglyph.term`), written from scratch with no dependencies:
  - raw input with SGR mouse, bracketed paste, focus events and the kitty keyboard protocol
  - grapheme-aware widths, truecolor with downsampling to 256, 16 or no colours
  - diffing renderer with synchronized output; markup; `Rect` layout; themes
  - scene-stack apps with headless mode, error policies, a debug overlay and SVG/HTML screenshots
  - restores the terminal on exit, on exceptions and across suspend/resume
- **Widgets:** text input and editor, buttons, checkboxes, switches, radio groups, dropdowns,
  sliders, tables, trees, tabs, split panes, scroll views, forms with validators, progress bars,
  spinners, charts, dialogs and focus groups.
- **Inline tools** for scripts: `prompt`, `confirm`, `choose`, `track`, `spinner`, `Live`,
  table, tree and panel printers, all falling back to plain text without a terminal.
- **Errors:** one `HearthglyphException` family with single inheritance, carried causes, hints
  and context, composite `HearthErrorGroup`, `ErrorCollector`, and conversion helpers.
- **Card framework** (`hearthglyph.cards`): rules objects, `GameBuilder`, a trick-taking engine
  and a card table with three card sizes. Eleven games: Texas Hold'em, Blackjack, Jacks or
  Better, Hearts, Spades, Crazy Eights, Go Fish, Klondike (draw 1 and 3), FreeCell and War.
- **Realm** (`hearthglyph.realm`): tile maps, field of view, A*, BSP dungeons and caves, AI
  brains, an RPG model and an active-time battle engine, with the short adventure *Ashen Deep*.
- **Docs:** getting started, ten tutorials with runnable examples, a cookbook, a reference, and
  generated API, CLI and game-rules pages.

[Unreleased]: https://github.com/EthicSyber/hearthglyph/compare/v0.26.0...HEAD
[0.26.0]: https://github.com/EthicSyber/hearthglyph/compare/v0.25.0...v0.26.0
[0.25.0]: https://github.com/EthicSyber/hearthglyph/compare/v0.24.0...v0.25.0
[0.24.0]: https://github.com/EthicSyber/hearthglyph/compare/v0.23.0...v0.24.0
[0.23.0]: https://github.com/EthicSyber/hearthglyph/compare/v0.22.0...v0.23.0
[0.22.0]: https://github.com/EthicSyber/hearthglyph/compare/v0.21.0...v0.22.0
[0.21.0]: https://github.com/EthicSyber/hearthglyph/compare/v0.20.0...v0.21.0
[0.20.0]: https://github.com/EthicSyber/hearthglyph/compare/v0.19.0...v0.20.0
[0.19.0]: https://github.com/EthicSyber/hearthglyph/compare/v0.18.1...v0.19.0
[0.18.1]: https://github.com/EthicSyber/hearthglyph/compare/v0.18.0...v0.18.1
[0.18.0]: https://github.com/EthicSyber/hearthglyph/compare/v0.17.0...v0.18.0
[0.17.0]: https://github.com/EthicSyber/hearthglyph/compare/v0.16.0...v0.17.0
[0.16.0]: https://github.com/EthicSyber/hearthglyph/compare/v0.15.0...v0.16.0
[0.15.0]: https://github.com/EthicSyber/hearthglyph/compare/v0.14.0...v0.15.0
[0.14.0]: https://github.com/EthicSyber/hearthglyph/compare/v0.13.0...v0.14.0
[0.13.0]: https://github.com/EthicSyber/hearthglyph/compare/v0.12.0...v0.13.0
[0.12.0]: https://github.com/EthicSyber/hearthglyph/compare/v0.11.0...v0.12.0
[0.11.0]: https://github.com/EthicSyber/hearthglyph/compare/v0.10.0...v0.11.0
[0.10.0]: https://github.com/EthicSyber/hearthglyph/compare/v0.9.0...v0.10.0
[0.9.0]: https://github.com/EthicSyber/hearthglyph/compare/v0.8.0...v0.9.0
[0.8.0]: https://github.com/EthicSyber/hearthglyph/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/EthicSyber/hearthglyph/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/EthicSyber/hearthglyph/compare/v0.5.1...v0.6.0
[0.5.1]: https://github.com/EthicSyber/hearthglyph/compare/v0.5.0...v0.5.1
[0.5.0]: https://github.com/EthicSyber/hearthglyph/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/EthicSyber/hearthglyph/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/EthicSyber/hearthglyph/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/EthicSyber/hearthglyph/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/EthicSyber/hearthglyph/releases/tag/v0.1.0
