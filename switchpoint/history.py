"""Append-only evidence batches. Valid time and ingestion sequence are independent."""
from collections import defaultdict
from dataclasses import dataclass, asdict
from hashlib import sha256
import json
import os
from pathlib import Path

from .engine import Engine
from .oracle import names


@dataclass(frozen=True, slots=True)
class Event:
    id: str
    source: str
    fact: str = ""
    value: bool | None = None
    start: int = 0
    end: int | None = None
    observed: int = 0
    origin: str = ""
    parents: tuple[str, ...] = ()
    replaces: str = ""
    reliability: float = 1.0
    note: str = ""

    def valid(self, at):
        return self.start <= at and (self.end is None or at < self.end)


@dataclass(frozen=True, slots=True)
class Snapshot:
    batches: tuple
    at: int

    @property
    def revision(self):
        return len(self.batches)


def freeze(expr, depth=0):
    if depth > 64:
        raise ValueError("cyclic or too deep expression")
    if isinstance(expr, (list, tuple)):
        return tuple(freeze(x, depth + 1) for x in expr)
    return expr


class History:
    """Single writer. A snapshot shares frozen batches. Restore builds new indexes."""
    def __init__(self, policies, at=0, batches=()):
        self.policies = {k: freeze(expr) for k, expr in policies.items()}
        self.at = at
        self.batches = ()
        self.events = {}
        self.sources = defaultdict(set)
        self.children = defaultdict(set)
        self.live = defaultdict(dict)
        self.disabled = set()
        self.revisions = defaultdict(list)
        self.engine = Engine(self.policies, {})
        for batch in batches:
            self.append(batch)

    @property
    def revision(self):
        return len(self.batches)

    def snapshot(self, known=None):
        if known is not None and not 0 <= known <= self.revision:
            raise ValueError("unknown revision")
        return Snapshot(self.batches[:known], self.at)

    def branch(self, snapshot=None, *, at=None, policies=None):
        snap = snapshot or self.snapshot()
        return History(self.policies if policies is None else policies,
                       snap.at if at is None else at, snap.batches)

    def _validate(self, batch):
        if not batch:
            raise ValueError("empty batch")
        pending = {}
        for e in batch:
            if (not isinstance(e, Event) or not isinstance(e.parents, tuple)
                    or not all(type(x) is str for x in (e.id, e.source, e.fact, e.origin,
                                                        e.replaces, e.note, *e.parents))
                    or type(e.observed) is not int or type(e.reliability) not in (float, int)):
                raise ValueError("invalid event types")
            if (not e.id or not e.source or e.id in self.events or e.id in pending
                    or not 0 <= e.reliability <= 1
                    or type(e.start) is not int or (e.end is not None and
                    (type(e.end) is not int or e.end <= e.start))):
                raise ValueError("invalid event metadata or duplicate ID")
            if e.value is None:
                if not e.replaces or e.fact or e.parents:
                    raise ValueError("retraction requires target only")
            elif not e.fact or type(e.value) is not bool:
                raise ValueError("expected Boolean assertion")
            for ref in e.parents + ((e.replaces,) if e.replaces else ()):
                prior = pending.get(ref) or self.events.get(ref)
                if prior is None or prior.value is None:
                    raise ValueError("references must point to earlier assertions")
                if ref == e.replaces and e.fact and e.fact != prior.fact:
                    raise ValueError("correction must target same fact")
            pending[e.id] = e

    def append(self, events):
        batch = tuple(events)
        self._validate(batch)
        touched = set()
        for e in batch:
            self.events[e.id] = e
            if e.value is not None:
                self.sources[e.source].add(e.id)
                if e.origin:
                    self.sources[e.origin].add(e.id)
                for parent in e.parents:
                    self.children[parent].add(e.id)
            if not e.valid(self.at):
                continue
            if e.replaces:
                # Retraction is a permanent tombstone within its own valid interval.
                todo = [e.replaces]
                while todo:
                    key = todo.pop()
                    if key in self.disabled:
                        continue
                    self.disabled.add(key)
                    fact = self.events[key].fact
                    if self.live[fact].pop(key, None) is not None:
                        touched.add(fact)
                    todo.extend(self.children.get(key, ()))
            if e.value is not None:
                if any(p not in self.live[self.events[p].fact] for p in e.parents):
                    self.disabled.add(e.id)
                else:
                    self.live[e.fact][e.id] = e.value
                    touched.add(e.fact)
        self.batches += (batch,)
        changes = {}
        for key in touched:
            states = set(self.live[key].values())
            changes[key] = ("conflict" if len(states) > 1 else next(iter(states), None))
        delta = self.engine.update(changes)
        # Reference-only changes still affect justification, even if masks are equal.
        delta["affected"] = self.engine.affected(touched)
        for key in delta["changed"]:
            self.revisions[key].append((self.revision, self.engine.actions[key]))
        return delta

    def withdraw(self, source, start=None):
        ids = sorted(self.sources.get(source, ()))
        if not ids:
            raise ValueError("unknown source")
        return self.append(Event(f"withdraw/{self.revision}/{i}", "audit",
                                 start=self.at if start is None else start, replaces=key)
                           for i, key in enumerate(ids))

    def counterfactual(self, assumptions):
        """Return changed actions only. No hypothetical events enter the journal."""
        twin = self.engine.fork()
        changes = twin.update(assumptions)
        return {k: (self.engine.actions[k], twin.actions[k]) for k in changes["changed"]}

    def refs(self, key):
        return {f: sorted(self.live.get(f, ())) for f in names(self.policies[key])}

    def receipt(self, key):
        expr = self.policies[key]
        digest = sha256(json.dumps(expr, separators=(",", ":")).encode()).hexdigest()
        return dict(id=key, policy=digest, revision=self.revision,
                    action=self.engine.actions[key],
                    facts={f: dict(value=self.engine.values.get(f), refs=r)
                           for f, r in self.refs(key).items()}, **self.engine.analyze(key))

    def explain(self, key):
        receipt = self.receipt(key)
        return dict(receipt=receipt, revisions=self.revisions.get(key, []),
                    valid_at=self.at, alternatives=["pass", "fail"]
                    if receipt["action"] == "review" else [receipt["action"]],
                    inference="resolve pivotal facts" if receipt["pivotal"] else "skip",
                    provenance=[asdict(self.events[i]) for fact in receipt["facts"].values()
                                for i in fact["refs"]])

    def save(self, path):
        path = Path(path)
        temp = path.with_suffix(path.suffix + ".tmp")
        with temp.open("wb") as out:
            digest = sha256()
            for row in [dict(at=self.at, policies=self.policies), *self.batches]:
                data = json.dumps(row, default=asdict, separators=(",", ":")).encode() + b"\n"
                digest.update(data)
                out.write(data)
            out.write(digest.hexdigest().encode() + b"\n")
            out.flush()
            os.fsync(out.fileno())
        temp.replace(path)

    @classmethod
    def load(cls, path):
        rows = Path(path).read_bytes().splitlines(keepends=True)
        if len(rows) < 2 or sha256(b"".join(rows[:-1])).hexdigest().encode()+b"\n" != rows[-1]:
            raise ValueError("incomplete or corrupt checkpoint")
        meta = json.loads(rows[0])
        result = cls(meta["policies"], meta["at"])
        for line in rows[1:-1]:
            result.append(Event(**(e | {"parents": tuple(e["parents"])})) for e in json.loads(line))
        return result


def diff(before, after):
    a, b = before.engine.actions, after.engine.actions
    return {k: (a.get(k), b.get(k)) for k in a.keys() | b.keys() if a.get(k) != b.get(k)}
