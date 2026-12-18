"""Loopback-only synthetic demo. Serialize edits to one timeline tree."""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from time import perf_counter

from .domains import portfolio, SOURCES, recommend
from .history import Event, diff
from .oracle import verify, full

WEB = Path(__file__).resolve().parents[1] / "web"


def indices(keys):
    return sorted(int(k[1:]) for k in keys)


class Session:
    def __init__(self, n=4096):
        self.n = n
        self.h = portfolio(n)
        self.timeline = []
        self.history = []
        self.current = None
        self.record("Yesterday", dict(affected=set(), changed=set(), visited=0), 0)
        self.base = []
        for source in SOURCES:
            facts = {self.h.events[i].fact for i in self.h.sources[source]}
            group = indices(self.h.engine.affected(facts))
            self.base.append(dict(name=source, count=len(group), indices=group))

    def record(self, label, delta, ms):
        idx = len(self.history)
        self.timeline.append(dict(index=idx, label=label, parent=self.current))
        self.current = idx
        self.history.append((self.h.snapshot(), dict(affected=indices(delta["affected"]),
                             changed=indices(delta["changed"]), visited=delta["visited"],
                             elapsed_ms=ms)))
        self.plan = None

    def at(self, index):
        if type(index) is not int or not 0 <= index < len(self.history):
            raise ValueError("Invalid point in time")
        return self.h.branch(self.history[index][0])

    def request(self, body):
        op = body["op"]
        proof = comparison = replay = None
        if op == "reset":
            self.__init__(self.n)
        elif op == "withdraw":
            source = body["source"]
            if source not in SOURCES or not self.active(source):
                raise ValueError("Source already offline or unknown")
            start = perf_counter()
            delta = self.h.withdraw(source)
            self.record(f"Withdraw {source}", delta, (perf_counter()-start)*1000)
        elif op == "optimize":
            self.plan = recommend(self.h)
        elif op == "investigate":
            if not self.plan or self.plan["fact"] != body["fact"]:
                raise ValueError("Recompute the plan")
            result, fact = body["result"], body["fact"]
            value = {"positive": True, "negative": False, "inconclusive": None}[result]
            event = Event(f"check/{len(self.history)}", "Investigator",
                          fact if value is not None else "attempt/" + fact,
                          value if value is not None else False, start=self.h.at,
                          note="Simulated " + result)
            start = perf_counter()
            delta = self.h.append([event])
            self.record(f"{fact} {result}", delta, (perf_counter()-start)*1000)
        elif op == "rewind":
            self.h = self.at(body["index"])
            self.current = body["index"]
            self.plan = None
        elif op == "compare":
            comparison = dict(index=body["index"],
                              changed=indices(diff(self.h, self.at(body["index"]))))
        elif op == "verify":
            key = body["id"]
            proof = self.h.explain(key)
            proof["verified"] = verify(proof["receipt"], self.h.policies,
                                       self.h.engine.values, self.h.refs(key),
                                       self.h.revision, expected_id=key)
        elif op == "replay":
            start = perf_counter()
            answers = full(self.h.policies, self.h.engine.values)
            replay = dict(ms=(perf_counter()-start)*1000, equal=answers == self.h.engine.actions)
        elif op != "state":
            raise ValueError("Unknown operation")
        return dict(total=self.n, actions=list(self.h.engine.actions.values()),
                    sources=[s | dict(active=self.active(s["name"])) for s in self.base],
                    timeline=self.timeline.copy(), current=self.current,
                    nodes=self.h.engine.node_count, plan=self.plan, comparison=comparison,
                    replay=replay, proof=proof, **self.history[self.current][1])

    def active(self, source):
        return any(i not in self.h.disabled for i in self.h.sources[source])


class Handler(BaseHTTPRequestHandler):
    def send(self, data, mime, status=200):
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/api/state":
            return self.dispatch({"op": "state"})
        mime = {"/": "text/html", "/style.css": "text/css", "/app.js": "text/javascript"}
        if self.path not in mime:
            return self.send_error(404)
        self.send((WEB / (self.path[1:] or "index.html")).read_bytes(), mime[self.path])

    def do_POST(self):
        if self.path != "/api/action" or self.headers.get_content_type() != "application/json":
            return self.send_error(400)
        try:
            size = int(self.headers["Content-Length"])
            if not 0 < size <= 4096:
                raise ValueError
            body = json.loads(self.rfile.read(size))
        except (TypeError, ValueError):
            return self.send_error(400)
        self.dispatch(body)

    def dispatch(self, body):
        with self.server.lock:
            try:
                data = self.server.session.request(body)
                self.send(json.dumps(data).encode(), "application/json")
            except (KeyError, TypeError, ValueError, IndexError) as exc:
                self.send(json.dumps({"error": str(exc)}).encode(), "application/json", 400)


def serve(port):
    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
        server.lock = Lock()
        server.session = Session()
        print(f"Switchpoint http://127.0.0.1:{server.server_port}", flush=True)
        server.serve_forever()
