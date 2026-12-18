# APRS_Net_Manager

Nets APRS participation manager, with scheduling of future events and automated collection and storage of participation certificates.

Automates check-ins on APRS nets: sends the right message to each net's callsign
at the right time through APRS-IS, waits for the reply, and downloads the
participation certificate when the reply contains a direct link.

## How it works

1. `nets.yaml` registers each net: callsign, schedule, message (or per-day words).
2. The daemon checks every 30 s what is due *today* (each net's day, UTC unless the
   net says otherwise) and sends each message once.
3. A message the net does not ACK is repeated (3 attempts, 60 s apart).
4. Replies from registered nets are stored. Links to images/PDFs are downloaded to
   `certs/<CALLSIGN>/`; replies that need a manual step (a code typed on a website)
   are listed by `report`.

State lives in plain files next to `config.yaml`: `data/netsched.db` (what was sent
and received; it is also what stops the same message going out twice, so do not
delete it) and `certs/`.

## Requirements

| What | Details |
| --- | --- |
| System | Linux with Python 3.9 or newer: Debian 11+, Ubuntu 22.04+, Raspberry Pi OS Bullseye+ |
| Packages | `python3`, `python3-yaml`, `python3-requests`, `tzdata`, `git` (all from `apt`) |
| Network | outbound TCP to the APRS-IS server (`rotate.aprs2.net:14580`) and HTTPS to the sites that host the certificates. No inbound ports |
| Clock | correct system time: schedules are based on UTC. `timedatectl` must show `System clock synchronized: yes` |
| Callsign | your callsign with an **SSID nothing else uses**. If APRSdroid or another client logs in with the same callsign-SSID, messages and ACKs get mixed up. The APRS-IS passcode is calculated for you |
| Permissions | the user that runs the program must be able to write in the project folder (`data/` and `certs/` are created there) |

## Installation

No virtual environment is needed: the two libraries come from `apt`.

```bash
sudo apt update
sudo apt install -y python3 python3-yaml python3-requests tzdata git
python3 --version                      # must say 3.9 or newer

git clone https://github.com/PP5PK/APRS_Net_Manager.git
cd APRS_Net_Manager
cp config.example.yaml config.yaml
nano config.yaml                       # set station.callsign (with SSID) and station.signature
```

Then check it step by step, from the project folder:

```bash
python3 -m netsched today              # what is due now and when it will be sent; sends nothing
python3 -m netsched run --dry-run      # runs the whole loop but only logs what it would send (Ctrl+C stops)
python3 -m netsched run                # live: connects to APRS-IS and sends what is due
```

The first live run sends every message whose time has already passed today (5 s
apart), exactly as it would after any downtime. Messages already sent are never
repeated.

On other systems install the libraries with `pip install -r requirements.txt`
(inside a virtual environment if your Python is "externally managed").

## Configuration

`config.yaml` (copy of `config.example.yaml`; it is git-ignored). Relative paths
are resolved from the folder that contains the file, and `--config` goes before the
command: `python3 -m netsched --config /path/config.yaml today`.

| Key | Meaning |
| --- | --- |
| `station.callsign` | **required.** Callsign with SSID used to send and receive |
| `station.signature` | text that replaces `{sig}` in messages |
| `station.name`, `station.email` | your name and e-mail, filled into `{name}` / `{email}` of a net's `dialog` rules (see Conversations) |
| `station.passcode` | normally empty (calculated). `APRS_PASSCODE` in the environment overrides it |
| `timezone` | your own zone, used only to display times and to read `today --at` |
| `net_timezone` | zone that defines a net's day (default `UTC`) |
| `aprs_is.host` / `port` | APRS-IS server (default `rotate.aprs2.net:14580`; `soam.aprs2.net` is closer to South America) |
| `paths.*` | `nets`, `words_csv`, `database`, `certificates` |
| `send.tick_seconds` | how often the schedule is checked (30) |
| `send.gap_seconds` | pause between two outgoing messages (5) |
| `send.retries` / `retry_interval` | attempts per message while waiting for an ACK (3) and seconds between them (60) |
| `send.default_start` | time of day (net time, UTC) at which the send window opens, for nets that do not set their own `after` or `at` (`"00:00"`; use `"03:00"` to start at 03:00Z). Keep the quotes |
| `send.default_spread_minutes` | spread of the send time after the window opens (60) |

Messages are limited to 67 characters; a longer one is reported as `too_long` and
not sent.

## Everyday commands

```bash
python3 -m netsched today [--at 2026-10-11T14:00] [--all]   # --all also lists inactive nets
python3 -m netsched agenda [--date 2026-11-05] [--days 2]    # everything scheduled in a window of YOUR time
python3 -m netsched report                                   # certificates that need a manual step
python3 -m netsched addword LU8HEG-5 MESSI --from 2026-11-01 --to 2026-11-03 --at 14:30
```

## Reading `today`

`python3 -m netsched today` evaluates every net **right now** and prints one line per
net, using the same logic as the service. Nothing is sent by this command.

```
STATE         CALLSIGN     SEND AT (UTC / yours)  MESSAGE / DETAIL
due           APRSMY       15 03:07Z / 00:07      CHECK Greetings from Daniel K. ...
waiting       CX2JO-10     15 14:34Z / 11:34      AYEAYE
done          ANSRVR       15 03:00Z / 00:00      CQ HOTG ... (APRSTh#42)
```

**SEND AT** is `day-of-month HH:MMZ / your local HH:MM`: the moment chosen for that
net today (see "Days, times and congestion"). For `done` nets it is the planned
time, not the moment it was really sent.

| State | Meaning | What happens |
| --- | --- | --- |
| `due` | today's message is ready, its send time has **already passed** and it is not recorded as sent | the service sends it at its next check (`send.tick_seconds`). It does **not** mean "already executed" |
| `waiting` | the net is active today and has a message, but its send time is still **in the future** | becomes `due` at the SEND AT time |
| `done` | the message is **recorded as sent** (any final status: acked, no ACK, rejected) | never sent again that day. The same callsign + day + text is sent only once |
| `closed` | the net has `before:` and that time has passed without a send | nothing is sent today. Usually the service was off during the whole window |
| `missing_word` | the net uses `by_date`/`by_weekday`, is **not** `sporadic`, and has no word for today | nothing is sent. Add the word (`addword` or `words.csv`); the detail names the `word_source` |
| `too_long` | the final text has more than 67 characters (the APRS message limit) | nothing is sent. Shorten the message or the signature; the detail shows the length |
| `no_event` | a `sporadic` net with no word registered for today | nothing to do, this is normal. Hidden unless you use `--all` |
| `inactive` | the net's schedule does not include today (other weekday, outside `start`/`end`, not the `nth` weekday) | hidden unless you use `--all` |
| `disabled` | the net has `enabled: false` | hidden unless you use `--all` |

Lines are sorted by urgency: `due`, `waiting`, `missing_word`, `too_long`, `closed`,
`done`, then (with `--all`) `no_event`, `inactive`, `disabled`. `--at 2026-10-11T14:00`
asks "what would be the state at this moment?" (your own `timezone` unless you add an
offset).

### `today` or `agenda`?

`today` answers "what is the state of every net *right now*?" and every net is looked at in
**its own day**. A net with its own timezone far from yours can therefore be in a different
day from the one you are living: a net on `Asia/Kuala_Lumpur` (UTC+8) starts its *November 5th*
at 16:00 of **November 4th** in Brasília (the `04 19:09Z` lines in `today --at 2026-11-05T00:00`).
Those sends are real: the service sends them on the evening before, at the time shown, and it is
correct, because for that net the day has already begun. Their state is `due` in that listing
only because `--at` simulates a later moment than the real one.

`agenda` answers "what will be sent between 00:00 and 24:00 of **my** day?" and includes those
nets, sorted by time, with the net's own day when it differs:

```
YOUR TIME    UTC        STATE     CALLSIGN     MESSAGE / DETAIL
05 00:01     05 03:01Z  waiting   CE4JWI-10    TSUNAMI
05 06:04     05 09:04Z  waiting   TICANET      APRSDAY ... [net day 2026-11-05 America/Costa_Rica]
05 16:02     05 19:02Z  waiting   APRSMY       CHECK ...   [net day 2026-11-06 Asia/Kuala_Lumpur]
```

`--date` is the first day of the window in your timezone (default today), `--days` how many days
to show, and `--at` simulates the current moment. The states are the same as in `today`.

**Window start and time zones:** `send.default_start` and `after` are read in the *net's*
time. With `default_start: "03:00"`, a UTC net starts at 03:00Z but a net on
`Asia/Kuala_Lumpur` starts at 03:00 *Kuala Lumpur* time (19:00Z of the day before). To make such a
net start at another moment, give it its own `after:` (or `at:`) in its `schedule`.

A net in `due` for many minutes means the service is not sending: check
`systemctl status netsched` and `journalctl -u netsched`. After editing `config.yaml`
restart the service (only `nets.yaml` and `words.csv` are reloaded by themselves);
`today` always reads the current files, so it can differ from a service that has not
been restarted.

`python3 -m netsched report` lists the replies that need your hands: nets with
`certificate: code` (a code typed on their website) and certificate downloads that
failed. Columns: reply time, station, status (`manual` or `failed`), link, and the
reply text or the error. Nets with `certificate: email` are recorded but not listed.

## Registering nets

Each net is one entry under `nets:` in `nets.yaml`. Examples first, the full list of fields below:

```yaml
- callsign: 9W4GTS                      # every Friday
  schedule: {type: weekly, weekdays: [fri]}
  mode: fixed
  message: CQ KV50S {sig}               # {sig} = station.signature

- callsign: TI0RHU-15                   # weekends inside a date range
  schedule: {type: date_range, start: 2026-10-03, end: 2026-12-27, weekdays: [sat, sun]}
  mode: fixed
  message: QSL

- callsign: CX2JO-10                    # a different word each day, only after 13:00
  schedule: {type: daily, after: "13:00"}
  mode: by_date
  words: {2026-10-05: DIVISION, 2026-10-06: VIRGIN}

- callsign: SOMENET                     # second Sunday of every month
  schedule: {type: nth_weekday, nth: 2, weekdays: [sun]}
  mode: fixed
  message: CHECK
```

### Every field of a net

Only `callsign` is required; `mode: fixed` also needs `message`, and `by_date`/`by_weekday`
nets need their words. Anything else has a default. An invalid entry is refused with a
message naming the net; while the service runs, the previous valid file stays in use.

| Field | Default | Meaning |
| --- | --- | --- |
| `callsign` | **required** | station to message, with SSID if it has one (`LU8HEG-5`). The same callsign may appear in several entries (ANSRVR runs several nets) |
| `notes` | | free text for you, never used by the program |
| `schedule` | `{type: daily}` | which days and when: see the next table |
| `mode` | `fixed` | where the text comes from: `fixed`, `by_date` or `by_weekday` (below) |
| `message` | | text of a `fixed` net. May use `{sig}` and `{week}` |
| `template` | `{word}` | for `by_date`/`by_weekday`, how the word becomes the message: `"CQ {word}"`, `"{word} {sig}"` |
| `words` | | `by_date`: `{2026-11-01: WORD}` or `{2026-11-01: {word: WORD, at: "14:30"}}` for an exact time. Words from `words.csv` are merged in |
| `words_by_weekday` | | `by_weekday`: `{mon: WORD, tue: OTHER}` (first three letters of the weekday) |
| `sporadic` | `false` | `true` = occasional net: no word for the day is normal (`no_event`). `false` = a missing word is a warning (`missing_word`) |
| `certificate` | `link` | what to do with the replies: `link` downloads images/PDFs from links in the reply; `code` keeps the reply for `report` (code typed on the website); `manual` is for a link that opens a page where you pick the file by hand: only replies with a link are kept for `report`; `email` only records it (the certificate arrives by e-mail); `none` ignores it |
| `ack` | `true` | `false` for nets that never send an ACK: the message is sent **once**, with no retries (status `unconfirmed`). Use it when each message counts as a participation |
| `followup` | | a second message sent some minutes after the first: `{after_minutes: 15, message: "U HOTG"}` (see Follow-up message) |
| `enabled` | `true` | `false` keeps the net registered and sends nothing (`disabled`) |
| `tz` | `net_timezone` (UTC) | timezone that defines this net's day and its `after`/`before`/`at` times. Use an IANA name (`America/New_York`, `Asia/Kuala_Lumpur`); it follows daylight saving time by itself |
| `info_url` | | the net's website, shown by `report` |
| `word_source` | | where the daily word is published, shown in the `missing_word` warning |
| `dialog`, `dialog_timeout`, `dialog_max_steps`, `dialog_delay` | | conversation rules for bots that ask follow-up questions (see Conversations) |

**`schedule:`** (all keys optional except where noted)

| Key | Meaning |
| --- | --- |
| `type` | `daily` (default); `weekly` (needs `weekdays`); `nth_weekday` (needs `weekdays` and `nth`); `date_range` (needs `start`) |
| `weekdays` | `[mon, tue, wed, thu, fri, sat, sun]`. With `daily` or `date_range` it also works as a filter |
| `nth` | `nth_weekday` only: `1`-`5`, or `-1` for the last one of the month. `{type: nth_weekday, nth: 2, weekdays: [mon]}` = second Monday |
| `start`, `end` | `YYYY-MM-DD`, inclusive. `end` is optional (without it the net never ends). They also limit `daily`/`weekly` nets |
| `after` | the send window opens at this time (`"13:00"`, net timezone) instead of `send.default_start` |
| `at` | exact send time (`"14:30"`), no spread. Cannot be combined with `after` |
| `before` | never send later than this time; after it the net becomes `closed` |
| `spread` | minutes of random spread after the window opens, for this net only (`0` = on the dot) |

**Message modes**

- `fixed`: always the same text, from `message`.
- `by_date`: a different word per calendar day, taken from `words:` and/or `words.csv`, inserted
  into `template`. The `time` of a word (an event) overrides the net's schedule for that day.
- `by_weekday`: one word per weekday from `words_by_weekday`, inserted into `template`.

**Placeholders** in `message` and `template`: `{sig}` = `station.signature`, `{word}` = the
day's word, `{week}` = ISO week of the year in the net's timezone (`(APRSTh#{week})` on
week 42 becomes `(APRSTh#42)`). The final text must have at most 67 characters.

**Things to know**

- A message is sent once per net, day and text. Two entries of the same callsign with
  different texts (`CQ HAMFINITY {sig}` and `CHECK {sig}`) are sent as two messages.
- Dates and times are always in the net's own timezone (`tz`, else UTC). Quote times:
  `"13:00"`.
- To send something again on the same day, delete its row in `sends` (see Operation).

Words for `by_date` nets live in `words.csv` (`callsign,date,word`, see
`words.example.csv`). The `addword` command appends to that file for you. Both
`nets.yaml` and `words.csv` are reloaded automatically when they change, so the
daemon never needs a restart to pick up new nets or words.

**Occasional nets** are registered with `sporadic: true`: nothing is sent until you
register a word for the day. **Daily nets whose word is published elsewhere**
(CE4JWI-10, CX2JO-10, XE1JMB-10) log a warning when today's word is missing, and
name `word_source` so you know where to look.

### Follow-up message (`followup`)

Some nets are group chats: after you check in, everyone else's messages are copied to you.
ANSRVR lets you leave the group with a command (`U HOTG`) and the check-in stays valid. A net can
send that second message by itself a few minutes after the first:

```yaml
  - callsign: ANSRVR
    message: "CQ HOTG {sig} (APRSTh#{week})"
    followup: {after_minutes: 15, message: U HOTG}
```

- The time counts from the moment the check-in is sent (`after_minutes` default 15, at least 1).
- It waits while the check-in is still waiting for its ACK, and is **dropped** if the net rejects the
  check-in or if it would go out more than 24 hours late (for instance after the Raspberry was off).
- It is sent with its own ACK tracking and repeated like any message, up to `send.retries` attempts
  in total, every `send.retry_interval` seconds. A follow-up is stored in the `followups` table
  (`pending`, `sent`, `acked`, `skipped`).
- Log lines: `NET: will send 'U HOTG' at HH:MM UTC`, then `sent follow-up N to NET: TEXT` and
  `ACK fN from NET (follow-up)`.
- The group's replies that arrive before the follow-up are still stored and logged as `reply from`.

### Conversations (`dialog`)

Some bots need more than one message: PKTNET answers `CHECK` and then asks for an
e-mail and a name. A net can carry `dialog` rules; when a reply from the net matches
a rule's `when` (a case-insensitive regular expression), the program answers with `send`:

```yaml
dialog:
  - when: '\[2/2\].*Ant:\s*{name}\s*/\s*{email}'   # saved data are right
    send: SIM
  - when: '\[2/2\]'                                  # saved data differ
    send: NAO
  - when: 'Deseja o certificado'
    send: "{email}"
```

- Rules are tried in order and the first match wins, so put the specific rule before
  the general one. `{name}`, `{email}` and `{call}` (your base callsign) come from the
  `station` section of `config.yaml`; inside `when` they are matched literally.
  `{1}`, `{2}`... in `send` are the groups captured by `when`. `done: true` ends the
  conversation without sending.
- Each rule answers **once** per conversation, at most `dialog_max_steps` answers
  (default 6) are sent, and only within `dialog_timeout` minutes (default 15) after the
  first message, so an unexpected reply can never start a loop.
  `dialog_delay` (default 3 s) is the pause before each answer.
- A rule that needs `{name}` or `{email}` while it is empty in `config.yaml` is
  skipped, with a warning in the log. The answers are stored in the `dialog_steps` table.
- Answers sent by a dialog are not retried if the ACK never arrives.

`nets.yaml` has the PKTNET rules for both cases (first participation and returning
participant).

Always quote times (`"13:00"`): YAML reads an unquoted `13:00` as a number.

## Days, times and congestion

**Which day is it?** Most nets run on UTC, so a net's day is the calendar date in
`net_timezone` (default `UTC`). A net that follows its own local time sets
`tz: Region/City` in `nets.yaml`. Your own `timezone` is only used to *display*
times and to read `today --at`.

**When is the message sent?** Not at the first second of the day. For every net
and day the scheduler picks a stable pseudo-random moment inside a window
(the same after a restart, different between nets), so a hundred stations do not
hit the same net at 00:00:

| In `schedule:` | Effect |
| --- | --- |
| *(nothing)* | window opens at `send.default_start` (00:00) and the send is spread over `send.default_spread_minutes` (60) |
| `after: "13:00"` | window opens at 13:00 (net time) instead of the default start, then the same spread |
| `at: "14:30"` | exactly 14:30, no spread |
| `before: "18:00"` | the send is never later than this; after it the net shows as `closed` |
| `spread: 15` | this net only: spread over 15 minutes (0 = on the dot) |

**Events:** an event is a word plus the days it applies to, and optionally the
exact time. Registering it also fixes the run time for those days:

```bash
python3 -m netsched addword LU8HEG-5 MESSI --from 2026-11-01 --to 2026-11-03 --at 14:30
```

In `nets.yaml` the same thing is `words: {2026-11-01: {word: MESSI, at: "14:30"}}`,
and in `words.csv` it is the optional `time` column. The time is in the net's
timezone. `python3 -m netsched today` shows, for every net, when it will be sent
(UTC and your own time).

## Running as a service (systemd)

After the `apt install` line above:

```bash
sudo useradd --system --home-dir /opt/APRS_Net_Manager netsched
sudo git clone https://github.com/PP5PK/APRS_Net_Manager.git /opt/APRS_Net_Manager
cd /opt/APRS_Net_Manager
sudo cp config.example.yaml config.yaml
sudo nano config.yaml                   # station.callsign, signature
sudo chown -R netsched: /opt/APRS_Net_Manager

sudo -u netsched python3 -m netsched today          # check before enabling

sudo cp deploy/netsched.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now netsched
systemctl status netsched
journalctl -u netsched -f               # follow the log
```

Run every command that touches the project as the `netsched` user (`sudo -u netsched
...`). If you ever ran one as root, fix the owner with
`sudo chown -R netsched: /opt/APRS_Net_Manager`.

A healthy log looks like this:

```
started as PP5PK-7
logged in: logresp PP5PK-7 verified, server T2...
sent to APRSMY: CHECK (msgid 2)
ACK 2 from APRSMY
reply from TI0RHU-15: ... https://.../certificate.png
TI0RHU-15: downloaded https://.../certificate.png /opt/APRS_Net_Manager/certs/TI0RHU-15/2026-10-14_certificate.png
```

## Operation

**Update:** `sudo -u netsched git -C /opt/APRS_Net_Manager pull`, then
`sudo systemctl restart netsched`. Edits to `nets.yaml` and `words.csv` are picked up
without a restart; an invalid edit is logged and the previous version keeps running.
**`config.yaml` is read only when the service starts**: after changing it (send window,
spread, tick, station name/e-mail...) restart the service, otherwise it keeps the old values
while `today` already shows the new ones.

**Back up:** `config.yaml`, `words.csv`, `data/` and `certs/` are not in git.

**What was sent?** (needs `sudo apt install sqlite3`)

```bash
sqlite3 -header -column data/netsched.db \
  "SELECT callsign, local_date, text, status, attempts FROM sends ORDER BY id DESC LIMIT 20;"
```

**Send it again** (same net, same day, same text): delete its row, then wait for the next
check: `sqlite3 data/netsched.db "DELETE FROM sends WHERE id = 12;"` (use the `id` from the
query above; run it as the `netsched` user and, with the service stopped, to be safe).

Status: `sent` waiting for the ACK, `acked` confirmed, `rejected` the net refused it,
`no_ack` never confirmed after all attempts, `unconfirmed` the net is set to `ack: false`.

## Log messages

The service writes to the journal (`journalctl -u netsched -f`). Put `-v` before `--config` in
`ExecStart` (`python3 -m netsched -v --config ... run`) to also see `DEBUG` lines (every packet sent). Each line is
`date time LEVEL message`. `INFO` is routine, `WARNING` deserves a look, `ERROR` stops or
skips something.

**Startup and connection**

| Message | Meaning |
| --- | --- |
| `started as PP5PK-5` | the service is running and will log in with this callsign |
| `connecting to host:port as CALL` | opening the APRS-IS connection |
| `logged in: logresp CALL verified, server X` | login accepted |
| `WARNING connection problem: ...; retrying in N s` | the link dropped (network, server restart). It reconnects by itself, waiting 5 s, then 10, 20... up to 5 minutes. Messages due meanwhile are sent after the reconnect |
| `ERROR login not verified: ...` and the service stops | the server refused the callsign/passcode pair. Fix `station.passcode` (or leave it empty to compute it) in `config.yaml` and `sudo systemctl restart netsched` |
| `stopping` | the service was stopped (`systemctl stop`) |
| `reloaded N nets` | `nets.yaml` or `words.csv` changed and was loaded again (on its own, no restart needed) |
| `ERROR nets file not reloaded, keeping previous version: ...` | your last edit has an error (the text says where). The old version keeps running until you fix the file |

**Sending**

| Message | Meaning |
| --- | --- |
| `sent to NET: TEXT (msgid N)` | the message left. `msgid` is the number the net returns in its ACK |
| `ACK N from NET` | the net confirmed receipt of message `N`. State in the database: `acked` |
| `REJ N from NET` | the net refused the message. State: `rejected`, no retry |
| `retry 2 to NET (no ACK yet)` | no ACK arrived within `send.retry_interval`; the same message is sent again (the number is the attempt). At most `send.retries` attempts in total |
| `WARNING no ACK from NET after N attempt(s): TEXT` | all attempts were used and no ACK came. State: `no_ack`. **It does not mean the net did not receive it**: some bots never ACK but do answer (a `reply from` right after confirms it). For those, set `ack: false` on the net |
| `WARNING NET skipped: ...` | the net is due but cannot be sent: `no word for DATE (source: ...)` (add the word) or `message is N characters, the APRS limit is 67`. Logged once per day |

**Replies**

| Message | Meaning |
| --- | --- |
| `reply from STATION: TEXT` | a message addressed to you arrived from a registered net and was stored. It includes the net's bots and also other participants speaking in the room (MYANET, XE1JMB-10) |
| `NET: certificate is sent by e-mail; reply: ...` | the net has `certificate: email`; the reply is only recorded |
| `NET: code required on the website; reply: ...` | the net has `certificate: code`; the reply (with the code) is kept for `report` |
| `NET: downloaded URL PATH` | a certificate image/PDF was saved in `certs/NET/` |
| `NET: failed URL reason` | the download failed (not an image/PDF, too big, address blocked, timeout). Listed by `report` |
| `NET: will send 'TEXT' at HH:MM UTC` | a `followup` was scheduled right after the first message |
| `sent follow-up N to NET: TEXT` / `repeated follow-up N ...` | the follow-up message went out (or was repeated for lack of ACK) |
| `ACK fN from NET (follow-up)` | the net confirmed the follow-up |
| `NET: 'TEXT' skipped, ...` | the follow-up was dropped: the first message was rejected, or it was more than 24 h late |
| `NET: dialog answer N sent: TEXT` | rule N of the net's `dialog` matched and the answer was sent (see Conversations) |
| `ACK dN from NET (dialog answer)` | the net confirmed an answer sent by a dialog (`d` + number) |
| `NET: dialog finished` | a rule with `done: true` matched |
| `WARNING NET: dialog rule N skipped, set station.email in the config` | the rule needs `{name}` or `{email}` and it is empty in `config.yaml` |
| `WARNING NET: dialog answer too long (N chars), not sent` | the answer exceeds 67 characters |

Repeated identical replies in a short time are stored once, and messages from stations that are
not registered nets are ignored without a log line (visible with `-v`).

**Dry run:** `[dry-run] ...` lines come from `run --dry-run`, which never connects or sends.

## Troubleshooting

| Symptom | Cause and fix |
| --- | --- |
| `ModuleNotFoundError: No module named 'yaml'` (or `requests`) | `sudo apt install python3-yaml python3-requests` |
| `unknown timezone 'UTC'` | `sudo apt install tzdata` |
| `error: cannot read config .../config.yaml` | run from the project folder or pass `--config /path/config.yaml`; create it with `cp config.example.yaml config.yaml` |
| `error: station.callsign is required` | fill in `station.callsign` in `config.yaml` |
| `error: cannot read the nets file` | `paths.nets` points to a file that does not exist; paths are relative to `config.yaml` |
| `login not verified` | wrong callsign or passcode. Leave `station.passcode` empty and unset `APRS_PASSCODE`. The service stops on purpose; fix and restart it |
| `connection problem ... retrying` | no route to APRS-IS: test `nc -zv rotate.aprs2.net 14580`, check the firewall and DNS. It reconnects by itself |
| `Permission denied` on `data/` or `certs/` | the service user cannot write: `sudo chown -R netsched: /opt/APRS_Net_Manager` |
| nothing is sent, `today` shows `waiting` | the send time has not come yet (it is spread after the day starts, see *Days, times and congestion*) |
| `skipped: no word for ...` | a daily net has no word for today: add it with `addword` or in `words.csv` |
| `never acknowledged` | the net did not ACK. Some nets never do: set `ack: false` on that net |
| certificate `failed` / `manual` in `report` | the link needs a code, a login or a browser: open the URL listed by `report` |
| messages arrive twice or ACKs are missing | another client uses the same callsign-SSID: give the program its own SSID |
| `words.csv: must be saved as UTF-8` | re-save the file as UTF-8 |

## Safety notes

Replies come over radio from stations anyone can impersonate, so the downloader
only talks to public hosts (private/loopback addresses are blocked, including
across redirects), accepts http(s) only, caps files at 15 MB, and saves only
images and PDFs. Replies from stations that are not registered nets are ignored.

## Not done yet

- Nets that require a code typed into a website (`certificate: code`, e.g.
  TICANET) are only reported, not automated.
- No notification channel yet (Telegram/e-mail) for items listed by `report`.
