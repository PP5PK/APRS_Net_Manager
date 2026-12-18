import datetime as dt
import tempfile
import unittest
from pathlib import Path

from netsched.main import Daemon, load_config
from netsched.schedule import ConfigError, Net
from netsched.util import utcnow

NETS = """\
nets:
  - {callsign: TICANET, mode: fixed, message: CQ TICANET, certificate: code, info_url: tinyurl.com/TICANET}
  - {callsign: PKTNET, mode: fixed, message: CHECK, certificate: email}
  - {callsign: ANSRVR, mode: fixed, message: CQ HOTG, certificate: none}
"""


class ReplyHandling(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()  # keep the reference: GC would delete the folder
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        (root / "nets.yaml").write_text(NETS, encoding="utf-8")
        (root / "config.yaml").write_text("station: {callsign: PP5PK-7}\n", encoding="utf-8")
        self.daemon = Daemon(load_config(str(root / "config.yaml")), dry_run=True)
        self.addCleanup(self.daemon.db.close)
        self.daemon._connect()

    def reply(self, src: str, text: str) -> None:
        self.daemon.handle_line(f"{src}>APRS,TCPIP*::PP5PK-7  :{text}")

    def certificates(self) -> list:
        return [tuple(r) for r in self.daemon.db.conn.execute("SELECT url, status, error FROM certificates")]

    def test_code_net_keeps_the_reply_for_the_manual_step(self):
        self.reply("TICANET", "Your code is 4821{9")
        rows = self.certificates()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][:2], ("https://tinyurl.com/TICANET", "manual"))
        self.assertIn("4821", rows[0][2])
        self.assertEqual(len(self.daemon.db.open_certificates()), 1)

    def test_email_net_is_recorded_but_not_listed_as_pending(self):
        self.reply("PKTNET", "Send your e-mail to receive the certificate")
        self.assertEqual(self.certificates()[0][1], "email")
        self.assertEqual(self.daemon.db.open_certificates(), [])

    def test_net_without_certificate_stores_only_the_reply(self):
        self.reply("ANSRVR", "Welcome to APRSThursday")
        self.assertEqual(self.certificates(), [])
        self.assertEqual(self.daemon.db.conn.execute("SELECT COUNT(*) FROM replies").fetchone()[0], 1)

    def test_unknown_station_and_duplicates_are_ignored(self):
        self.reply("N0BODY", "http://evil.example/cert.pdf")
        self.assertEqual(self.daemon.db.conn.execute("SELECT COUNT(*) FROM replies").fetchone()[0], 0)
        self.reply("TICANET", "Your code is 4821")
        self.reply("TICANET", "Your code is 4821")
        self.assertEqual(len(self.certificates()), 1)


PKTNET = """\
nets:
  - callsign: PKTNET
    mode: fixed
    message: CHECK
    certificate: email
    dialog_delay: 0
    dialog:
      - {when: '\\[2/2\\].*Ant:\\s*{name}\\s*/\\s*{email}', send: SIM}
      - {when: '\\[2/2\\]', send: NAO}
      - {when: 'Deseja o certificado', send: "{email}"}
      - {when: 'Usar "{name}"', send: SIM}
      - {when: 'Usar "', send: "{name}"}
"""


class Recorder:
    def __init__(self):
        self.sent = []

    def send_message(self, to, text, msgid=None):
        self.sent.append((to, text, msgid))


class Dialog(unittest.TestCase):
    NAME, EMAIL = "Daniel Kondlatsch", "svrutz@gmail.com"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        (root / "nets.yaml").write_text(PKTNET, encoding="utf-8")
        (root / "config.yaml").write_text(
            f"station: {{callsign: PP5PK-5, name: {self.NAME}, email: {self.EMAIL}}}\n", encoding="utf-8")
        self.daemon = Daemon(load_config(str(root / "config.yaml")), dry_run=True)
        self.addCleanup(self.daemon.db.close)
        self.client = self.daemon.client = Recorder()
        now = utcnow()
        self.send_id = self.daemon.db.create_send("PKTNET", now.date(), "CHECK", now)

    def bot(self, text: str) -> None:
        self.daemon.handle_line(f"PKTNET>APRS,TCPIP*::PP5PK-5  :{text}")

    def answers(self) -> list:
        return [text for to, text, msgid in self.client.sent if not text.startswith("ack")]

    def test_first_participation_sends_the_email_then_confirms_the_name(self):
        self.bot("Check-in OK 0515z. 73 de PP5PK")
        self.assertEqual(self.answers(), [])
        self.bot("Deseja o certificado? Responda com seu email ou apenas NAO")
        self.assertEqual(self.answers(), [self.EMAIL])
        self.bot('Usar "Daniel Kondlatsch"? SIM, ou envie outro nome')
        self.assertEqual(self.answers(), [self.EMAIL, "SIM"])

    def test_a_different_name_proposed_by_the_bot_is_corrected(self):
        self.bot('Usar "D. Kondlatsch"? SIM, ou envie outro nome')
        self.assertEqual(self.answers(), [self.NAME])

    def test_returning_participant_with_the_same_data_answers_yes(self):
        self.bot("Check-in OK 0515z. 73 de PP5PK")
        self.bot("[1/2]: Usar dados anteriores? SIM / NAO")
        self.assertEqual(self.answers(), [])  # waits for the saved data
        self.bot(f"[2/2]: Ant: {self.NAME} / {self.EMAIL}")
        self.assertEqual(self.answers(), ["SIM"])

    def test_returning_participant_with_other_data_starts_over(self):
        self.bot("[1/2]: Usar dados anteriores? SIM / NAO")
        self.bot("[2/2]: Ant: Old Name / old@example.com")
        self.assertEqual(self.answers(), ["NAO"])
        self.bot("Deseja o certificado? Responda com seu email ou apenas NAO")
        self.assertEqual(self.answers(), ["NAO", self.EMAIL])

    def test_each_rule_answers_once_and_the_step_is_acked(self):
        self.bot("Deseja o certificado? Responda com seu email ou apenas NAO")
        self.bot("Deseja o certificado? Responda com seu email ou apenas NAO!")
        self.assertEqual(self.answers(), [self.EMAIL])
        msgid = self.client.sent[-1][2]
        self.daemon.handle_line(f"PKTNET>APRS,TCPIP*::PP5PK-5  :ack{msgid[1:]}")  # not a dialog id: ignored
        self.daemon.handle_line(f"PKTNET>APRS,TCPIP*::PP5PK-5  :ack{msgid}")
        row = self.daemon.db.conn.execute("SELECT acked_at FROM dialog_steps").fetchone()
        self.assertIsNotNone(row[0])

    def test_nothing_is_sent_after_the_timeout_or_for_a_stranger(self):
        old = (utcnow() - dt.timedelta(minutes=30)).isoformat()
        self.daemon.db.conn.execute("UPDATE sends SET created_at = ?", (old,))
        self.bot("Deseja o certificado? Responda com seu email ou apenas NAO")
        self.assertEqual(self.answers(), [])
        self.daemon.handle_line("N0BODY>APRS,TCPIP*::PP5PK-5  :Deseja o certificado?")
        self.assertEqual(self.answers(), [])

    def test_a_rule_needing_a_missing_station_value_is_skipped(self):
        self.daemon.cfg["station"]["email"] = ""
        self.bot("Deseja o certificado? Responda com seu email ou apenas NAO")
        self.assertEqual(self.answers(), [])

    def test_the_text_to_send_is_read_from_the_bots_request(self):
        # YC1SNI: "Next Step, Reply Only: 59 TU" -> answer exactly what is asked, even if it changes
        net = Net.from_dict({"callsign": "PKTNET", "message": "CHECK", "dialog_delay": 0, "certificate": "manual",
                             "dialog": [{"when": r"Next Step,?\s*(?:Just\s+)?Reply(?:\s+Only)?\s*:\s*(.+?)\s*$",
                                         "send": "{1}"}]})
        self.daemon.store._nets = [net]
        self.bot("QSL PP5PK-4 WORLD KINDNESS DAY 2026")
        self.bot("13/11 01:28Z | PKT | 144.390 Confirmation on QRZ.com & LoTW")
        self.assertEqual(self.answers(), [])
        self.bot("Next Step, Reply Only: 59 TU")
        self.assertEqual(self.answers(), ["59 TU"])
        self.bot("Next Step, Just Reply: 73 DE YC1SNI")  # the bot changes the wording and the text
        self.assertEqual(self.answers(), ["59 TU"])      # ...but each rule still answers once per conversation
        self.bot("PP5PK-4 Be Kind to Everyone")
        self.bot("Happy Good Day PP5PK-4 Cuagn de YC1SNI 73")
        self.bot("https://aprs.yc1sni.id/e/606")
        self.assertEqual(self.answers(), ["59 TU"])
        rows = self.daemon.db.conn.execute("SELECT url, status FROM certificates").fetchall()
        self.assertEqual([tuple(r) for r in rows], [("https://aprs.yc1sni.id/e/606", "manual")])

    def test_invalid_rules_are_refused(self):
        for rule in ({"when": "("}, {"when": "x"}, {"send": "x"}):
            with self.assertRaises(ConfigError, msg=rule):
                Net.from_dict({"callsign": "PKTNET", "message": "CHECK", "dialog": [rule]})


HOTG = """\
nets:
  - callsign: ANSRVR
    mode: fixed
    message: CQ HOTG
    certificate: none
    followup: {after_minutes: 15, message: U HOTG}
"""


class FollowUp(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        (root / "nets.yaml").write_text(HOTG, encoding="utf-8")
        (root / "config.yaml").write_text(
            "station: {callsign: PP5PK-5}\nsend: {gap_seconds: 0, default_spread_minutes: 0}\n", encoding="utf-8")
        self.daemon = Daemon(load_config(str(root / "config.yaml")), dry_run=True)
        self.addCleanup(self.daemon.db.close)
        self.client = self.daemon.client = Recorder()
        self.client.poll = lambda timeout=1.0: []
        self.daemon.tick()
        self.start = utcnow()

    def texts(self) -> list:
        return [text for to, text, msgid in self.client.sent]

    def ack(self, msgid: str) -> None:
        self.daemon.handle_line(f"ANSRVR>APRS,TCPIP*::PP5PK-5  :ack{msgid}")

    def test_the_second_message_goes_out_after_the_delay_and_not_before(self):
        self.assertTrue(self.texts()[0].startswith("CQ HOTG"))
        first = self.client.sent[0][2]
        self.ack(first)                                            # check-in confirmed
        self.daemon.send_followups(self.start + dt.timedelta(minutes=10))
        self.assertEqual(len(self.texts()), 1)                     # too early
        self.daemon.send_followups(self.start + dt.timedelta(minutes=16))
        self.assertEqual(self.texts()[1:], ["U HOTG"])
        self.daemon.send_followups(self.start + dt.timedelta(minutes=16, seconds=30))
        self.assertEqual(self.texts()[1:], ["U HOTG"])             # waits `retry_interval` before repeating
        self.ack(self.client.sent[1][2])
        self.daemon.send_followups(self.start + dt.timedelta(minutes=40))
        self.assertEqual(self.texts()[1:], ["U HOTG"])             # acknowledged: never again
        row = self.daemon.db.conn.execute("SELECT status FROM followups").fetchone()
        self.assertEqual(row[0], "acked")

    def test_it_is_repeated_up_to_send_retries_when_no_ack_arrives(self):
        self.ack(self.client.sent[0][2])
        for minutes in (16, 18, 30, 45):
            self.daemon.send_followups(self.start + dt.timedelta(minutes=minutes))
        self.assertEqual(self.texts()[1:], ["U HOTG"] * 3)          # `send.retries` (3) attempts in total

    def test_it_waits_while_the_check_in_is_unconfirmed_and_is_dropped_if_rejected(self):
        self.daemon.send_followups(self.start + dt.timedelta(minutes=16))
        self.assertEqual(len(self.texts()), 1)                     # first message still waiting for its ACK
        self.daemon.handle_line(f"ANSRVR>APRS,TCPIP*::PP5PK-5  :rej{self.client.sent[0][2]}")
        self.daemon.send_followups(self.start + dt.timedelta(minutes=17))
        self.assertEqual(len(self.texts()), 1)
        self.assertEqual(self.daemon.db.conn.execute("SELECT status FROM followups").fetchone()[0], "skipped")

    def test_a_very_late_follow_up_is_dropped(self):
        self.ack(self.client.sent[0][2])
        self.daemon.send_followups(self.start + dt.timedelta(hours=30))
        self.assertEqual(len(self.texts()), 1)

    def test_invalid_followups_are_refused(self):
        for bad in ({"after_minutes": 5}, {"message": "x" * 80}, {"message": "U HOTG", "after_minutes": 0}, "U HOTG"):
            with self.assertRaises(ConfigError, msg=bad):
                Net.from_dict({"callsign": "ANSRVR", "message": "CQ", "followup": bad})


if __name__ == "__main__":
    unittest.main()
