"""
IngestAgent: Loads all challenge data files into the local DB.

Data sources (from DATA_DIR):
  transactions.csv   — financial transactions (sender_id = biotag)
  users.json         — 12 users with IBAN, residence, description
  locations.json     — GPS traces (biotag, timestamp, lat, lng, city)
  sms.json           — SMS messages (raw text, user linked by first-name)
  mails.json         — Email messages (raw text, user linked by To: field)
  audio/             — MP3 call recordings (user linked by filename)
"""
import csv
import json
import os
import re
from datetime import datetime

import config
import db
from agents.base import Agent


def _parse_dt(s: str) -> str:
    """Normalize timestamp to ISO string, return empty string on failure."""
    if not s:
        return ""
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%SZ"):
        try:
            return datetime.strptime(s.strip(), fmt).isoformat()
        except ValueError:
            pass
    return s.strip()


def _extract_city(location_text: str) -> str:
    """Extract city from 'City - Venue Name' format."""
    if not location_text:
        return ""
    return location_text.split(" - ")[0].strip()


def _extract_phishing_prob(description: str) -> float:
    """Extract phishing click probability from user description text."""
    # Match patterns like: "50 Prozent", "50%", "50 percent"
    matches = re.findall(
        r"(\d+(?:[.,]\d+)?)\s*(?:Prozent|percent|%)", description, re.IGNORECASE
    )
    # Pick the last numeric probability mentioned (most specific)
    for m in reversed(matches):
        try:
            val = float(m.replace(",", ".")) / 100.0
            if 0.0 <= val <= 1.0:
                return val
        except ValueError:
            pass
    return 0.5  # neutral default


class IngestAgent(Agent):
    name = "IngestAgent"

    def __init__(self, data_dir: str):
        self.data_dir = data_dir
        self._iban_to_biotag: dict[str, str] = {}
        self._users: list[dict] = []

    # ------------------------------------------------------------------ #
    #  Helpers                                                             #
    # ------------------------------------------------------------------ #

    def _link_user(self, text: str) -> str:
        """Find user biotag by searching for first name in text."""
        for u in self._users:
            fname = u["first_name"]
            if fname and (
                f"Hi {fname}" in text
                or f"Dear {fname}" in text
                or f", {fname}" in text
                or f" {fname}," in text
            ):
                return u["biotag"]
        return ""

    def _parse_sms(self, raw: str) -> dict:
        lines = raw.strip().split("\n")
        parsed = {"from": "", "to": "", "date": "", "message": ""}
        in_msg = False
        msg_lines = []
        for line in lines:
            if line.startswith("From:"):
                parsed["from"] = line[5:].strip()
            elif line.startswith("To:"):
                parsed["to"] = line[3:].strip()
            elif line.startswith("Date:"):
                parsed["date"] = _parse_dt(line[5:].strip())
            elif line.startswith("Message:"):
                in_msg = True
                msg_lines.append(line[8:].strip())
            elif in_msg:
                msg_lines.append(line)
        parsed["message"] = " ".join(msg_lines).strip()
        return parsed

    def _parse_mail(self, raw: str) -> dict:
        """Extract From, To, Subject, Date, and body from raw email text."""
        parsed = {"from": "", "to": "", "subject": "", "date": "", "body": ""}
        headers_done = False
        body_lines = []
        for line in raw.split("\n"):
            if not headers_done:
                if line.strip() == "":
                    headers_done = True
                    continue
                low = line.lower()
                if low.startswith("from:"):
                    parsed["from"] = line[5:].strip()
                elif low.startswith("to:"):
                    parsed["to"] = line[3:].strip()
                elif low.startswith("subject:"):
                    parsed["subject"] = line[8:].strip()
                elif low.startswith("date:"):
                    parsed["date"] = line[5:].strip()
            else:
                body_lines.append(line)
        # Strip HTML tags from body
        body = " ".join(body_lines)
        body = re.sub(r"<[^>]+>", " ", body)
        body = re.sub(r"\s+", " ", body).strip()
        parsed["body"] = body[:2000]  # cap at 2k chars
        return parsed

    def _name_to_biotag(self, name_str: str) -> str:
        """Match 'Firstname Lastname' string to a user biotag."""
        name_str = name_str.strip().lower()
        for u in self._users:
            full = f"{u['first_name']} {u['last_name']}".lower()
            if full in name_str or u["first_name"].lower() in name_str:
                return u["biotag"]
        return ""

    # ------------------------------------------------------------------ #
    #  Loaders                                                             #
    # ------------------------------------------------------------------ #

    def _load_users(self):
        path = os.path.join(self.data_dir, "users.json")
        with open(path, encoding="utf-8") as f:
            raw_users = json.load(f)

        rows = []
        for u in raw_users:
            # Biotag not in users.json directly — we derive it later from transactions
            u["biotag"] = ""  # placeholder
            u["phishing_prob"] = _extract_phishing_prob(u.get("description", ""))
            rows.append(u)
        self._users = rows
        print(f"    Loaded {len(rows)} users (biotags assigned after transactions)")

    def _reset_core_tables(self):
        """Clear dataset-scoped tables so each run starts from a clean slate."""
        db.execute("DELETE FROM risk_scores")
        db.execute("DELETE FROM transactions")
        db.execute("DELETE FROM users")
        db.execute("DELETE FROM gps_traces")
        db.execute("DELETE FROM sms_messages")
        db.execute("DELETE FROM mail_messages")
        db.execute("DELETE FROM audio_calls")

    def _load_transactions(self):
        path = os.path.join(self.data_dir, "transactions.csv")
        with open(path, encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            rows = list(reader)

        # Build IBAN → biotag mapping from sender data
        for r in rows:
            sid = r.get("sender_id", "")
            iban = r.get("sender_iban", "")
            if sid and iban and "-" in sid:  # biotag has dashes
                self._iban_to_biotag[iban] = sid

        # Back-fill biotag into users
        for u in self._users:
            biotag = self._iban_to_biotag.get(u["iban"], "")
            u["biotag"] = biotag

        # Upsert users now that we have biotags
        db.executemany(
            "INSERT OR REPLACE INTO users"
            "(biotag,first_name,last_name,salary,iban,residence_city,"
            "residence_lat,residence_lng,phishing_prob,description) "
            "VALUES(?,?,?,?,?,?,?,?,?,?)",
            [
                (
                    u["biotag"],
                    u.get("first_name", ""),
                    u.get("last_name", ""),
                    float(u.get("salary", 0) or 0),
                    u.get("iban", ""),
                    u.get("residence", {}).get("city", ""),
                    float(u.get("residence", {}).get("lat", 0) or 0),
                    float(u.get("residence", {}).get("lng", 0) or 0),
                    u.get("phishing_prob", 0.5),
                    u.get("description", ""),
                )
                for u in self._users
            ],
        )

        # Upsert transactions
        txn_rows = []
        for r in rows:
            txn_rows.append((
                r.get("transaction_id", ""),
                r.get("sender_id", ""),
                r.get("recipient_id", ""),
                r.get("transaction_type", ""),
                float(r.get("amount", 0) or 0),
                r.get("location", ""),
                _extract_city(r.get("location", "")),
                r.get("payment_method", ""),
                r.get("sender_iban", ""),
                r.get("recipient_iban", ""),
                float(r.get("balance_after", 0) or 0),
                r.get("description", ""),
                _parse_dt(r.get("timestamp", "")),
            ))

        db.executemany(
            "INSERT OR REPLACE INTO transactions"
            "(id,sender_id,recipient_id,txn_type,amount,location,location_city,"
            "payment_method,sender_iban,recipient_iban,balance_after,description,ts) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            txn_rows,
        )
        print(f"    Loaded {len(txn_rows)} transactions")

    def _load_locations(self):
        path = os.path.join(self.data_dir, "locations.json")
        with open(path, encoding="utf-8") as f:
            locs = json.load(f)

        db.execute("DELETE FROM gps_traces")  # fresh load each run
        db.executemany(
            "INSERT INTO gps_traces(biotag,ts,lat,lng,city) VALUES(?,?,?,?,?)",
            [
                (
                    l["biotag"],
                    _parse_dt(l["timestamp"]),
                    float(l.get("lat", 0)),
                    float(l.get("lng", 0)),
                    l.get("city", ""),
                )
                for l in locs
            ],
        )
        print(f"    Loaded {len(locs)} GPS traces")

    def _load_sms(self):
        path = os.path.join(self.data_dir, "sms.json")
        with open(path, encoding="utf-8") as f:
            items = json.load(f)

        db.execute("DELETE FROM sms_messages")
        rows = []
        for item in items:
            raw = item.get("sms", "")
            p = self._parse_sms(raw)
            biotag = self._link_user(p["message"] + " " + p["from"])
            rows.append((biotag, p["from"], p["to"], p["date"], p["message"]))

        db.executemany(
            "INSERT INTO sms_messages(user_biotag,from_field,to_field,msg_date,content)"
            " VALUES(?,?,?,?,?)",
            rows,
        )
        linked = sum(1 for r in rows if r[0])
        print(f"    Loaded {len(rows)} SMS ({linked} linked to users)")

    def _load_mails(self):
        path = os.path.join(self.data_dir, "mails.json")
        with open(path, encoding="utf-8") as f:
            items = json.load(f)

        db.execute("DELETE FROM mail_messages")
        rows = []
        for item in items:
            raw = item.get("mail", "")
            p = self._parse_mail(raw)
            biotag = self._name_to_biotag(p["to"])
            if not biotag:
                biotag = self._link_user(p["body"][:500])
            rows.append((biotag, p["from"], p["to"], p["subject"], p["date"], p["body"]))

        db.executemany(
            "INSERT INTO mail_messages"
            "(user_biotag,from_field,to_field,subject,msg_date,body) "
            "VALUES(?,?,?,?,?,?)",
            rows,
        )
        linked = sum(1 for r in rows if r[0])
        print(f"    Loaded {len(rows)} mails ({linked} linked to users)")

    def _load_audio(self):
        audio_dir = os.path.join(self.data_dir, "audio")
        if not os.path.isdir(audio_dir):
            print("    No audio directory found, skipping")
            return

        db.execute("DELETE FROM audio_calls")
        rows = []
        for fname in sorted(os.listdir(audio_dir)):
            if not fname.lower().endswith(".mp3"):
                continue
            # Format: YYYYMMDD_HHMMSS-firstname_lastname.mp3
            stem = fname[:-4]
            parts = stem.split("-", 1)
            biotag = ""
            call_ts = ""
            if len(parts) == 2:
                try:
                    call_ts = datetime.strptime(parts[0], "%Y%m%d_%H%M%S").isoformat()
                except ValueError:
                    pass
                name_part = parts[1].replace("_", " ")
                biotag = self._name_to_biotag(name_part)

            file_path = os.path.join(audio_dir, fname)
            rows.append((fname, biotag, call_ts, file_path))

        db.executemany(
            "INSERT OR IGNORE INTO audio_calls(filename,user_biotag,call_ts,file_path)"
            " VALUES(?,?,?,?)",
            rows,
        )
        linked = sum(1 for r in rows if r[1])
        print(f"    Loaded {len(rows)} audio files ({linked} linked to users)")

    # ------------------------------------------------------------------ #
    #  Seed risk_scores with all user-sent transactions                   #
    # ------------------------------------------------------------------ #

    def _seed_risk_scores(self):
        txns = db.fetchall(
            "SELECT id, sender_id FROM transactions WHERE sender_id LIKE '%-%'"
        )
        db.executemany(
            "INSERT OR IGNORE INTO risk_scores(transaction_id,user_biotag) VALUES(?,?)",
            [(t["id"], t["sender_id"]) for t in txns],
        )
        print(f"    Seeded {len(txns)} risk score rows")

    # ------------------------------------------------------------------ #
    #  Entry point                                                         #
    # ------------------------------------------------------------------ #

    def run(self):
        self._reset_core_tables()
        self._load_users()
        self._load_transactions()
        self._load_locations()
        self._load_sms()
        self._load_mails()
        self._load_audio()
        self._seed_risk_scores()
