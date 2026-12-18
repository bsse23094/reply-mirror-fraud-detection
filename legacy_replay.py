"""Offline replay of the original agents with isolated SQLite and scripted I/O."""
import csv
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch


def legacy(cases, classify, rules=False):
    with TemporaryDirectory() as directory, closing(sqlite3.connect(":memory:")) as conn:
        root = Path(directory)
        config = SimpleNamespace(DATA_DIR=directory, OUTPUT_FILE=str(root / "ids"),
                                 MODEL_PRIMARY="script")
        conn.row_factory = sqlite3.Row
        db = SimpleNamespace(execute=conn.execute, executemany=conn.executemany,
                             fetchall=lambda sql: [dict(row) for row in conn.execute(sql)])
        conn.executescript("""
            CREATE TABLE risk_scores(transaction_id,user_biotag,behavior_score,
                geo_score,comms_score DEFAULT 0,audio_score DEFAULT 0,fusion_score,is_fraud);
            CREATE TABLE users(biotag,phishing_prob);
            CREATE TABLE sms_messages(user_biotag,from_field,msg_date,content);
            CREATE TABLE mail_messages(user_biotag,from_field,subject,msg_date,body);
        """)
        with (root / "transactions.csv").open("w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["transaction_id"])
            for c in cases:
                key = c["id"]
                writer.writerow([key])
                conn.execute("INSERT INTO users VALUES (?,0.5)", (key,))
                conn.execute("INSERT INTO risk_scores VALUES (?,?,?,?,0,0,NULL,NULL)",
                             (key, key, c["behavior"], c["geo"]))
                if c["message"]:
                    conn.execute("INSERT INTO sms_messages VALUES (?, 'sender', '', ?)",
                                 (key, c["message"]))
        # Load fresh copies so an installed provider or configured DB is never used.
        from runpy import run_path
        def agent(name, cls):
            return run_path(str(Path(__file__).parent / "agents" / (name + ".py")))[cls]()
        with patch.dict(sys.modules, config=config, db=db, llm=SimpleNamespace(classify=classify)):
            if not rules:
                agent("comms", "CommsRiskAgent").run()
            agent("fusion", "FusionAgent").run()
            agent("decision", "DecisionAgent").run()
        return db.fetchall("SELECT * FROM risk_scores")

if __name__ == "__main__":
    cases = [dict(id=str(i), behavior=b, geo=g, message="Payment " + str(i))
             for i, (b,g) in enumerate([(0.1,0.1),(0.65,0.0),(0.8,0.8)])]
    def classify(prompt, **kwargs):
        print("CALL")
        return {"scam_probability": 1}
    print(legacy(cases, classify))
    print(legacy(cases[:1], classify))
