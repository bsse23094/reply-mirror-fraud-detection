"""Lift frozen text triage into a versioned policy with shared, revocable answers."""
from collections import defaultdict
from hashlib import sha256
import json

from triage import QUESTION, action
from .history import Event, History


def prepare(cases, model="script-v1", margin=.04):
    if not 0 <= margin < .5:
        raise ValueError("invalid margin")
    policies, events, requests = {}, {}, {}
    for case in cases:
        key = case["id"]
        if key in policies:
            raise ValueError("duplicate decision")
        b, g = case.get("behavior"), case.get("geo")
        if (not all(type(v) in (int, float) and 0 <= v <= 1 for v in (b, g))
                or abs(b-g) >= .65):
            policies[key] = "resolve-signals/" + key
            continue
        base = .6*b + .4*g
        # Each threshold predicate is observed or explicitly left for review.
        predicates = []
        for factor in (1, 1.34):
            result = action(round(min(1, base*factor), 6), margin)
            name = f"score/{key}/{factor}"
            if result != "review":
                events[name] = Event(name, "Structured", name, result == "release",
                                     note=f"behavior={b}, geo={g}, boost={factor}, margin={margin}")
            predicates.append(name)
        low, high = predicates
        if events.get(low) is None and events.get(high) is None:
            policies[key] = low
            continue
        msg, mid = case.get("message"), case.get("message_id")
        linked = isinstance(msg, str) and msg.strip() and mid
        if linked:
            binding = json.dumps([model, QUESTION, mid, msg, case.get("scope", key)])
            token = sha256(binding.encode()).hexdigest()
            parent = "message/" + token
            events[parent] = Event(parent, "Messages", parent, True, note=str(mid))
            fact = "diversion/" + token
            requests[fact] = (parent, msg, model)
        else:
            fact = "missing-message/" + key
        policies[key] = ("or", ("and", fact, high), ("and", ("not", fact), low))
    return History(policies, batches=(tuple(events.values()),) if events else ()), requests


def acquire(h, requests, provider=None, budget=0):
    """Invocation-local dedup. Live events are the only cache, including on replay."""
    if type(budget) is not int or budget < 0:
        raise ValueError("expected nonnegative request budget")
    relevant = defaultdict(list)
    for key, status in h.engine.actions.items():
        if status == "review":
            for fact in h.engine.analyze(key)["pivotal"]:
                if fact in requests:
                    relevant[fact].append(key)
    audit, events, calls = [], [], 0
    for fact in sorted(relevant, key=lambda f: (-len(relevant[f]), f)):
        parent, msg, model = requests[fact]
        reason = "budget exhausted"
        if parent not in h.live.get(parent, {}):
            reason = "message unavailable"
        elif h.live.get(fact):
            reason = "conflicting answers"
        elif provider is None:
            reason = "offline"
        elif calls < budget:
            calls += 1
            try:
                answer = provider(msg)
                label, quote = answer["label"], answer["quote"]
                if not isinstance(quote, str) or not quote.strip() or quote not in msg:
                    raise ValueError
                if label == "unclear":
                    reason = "unclear"
                elif label in ("routine", "diversion"):
                    reason = label
                    events.append(Event(f"{h.revision}/{fact}", model, fact, label == "diversion",
                                        parents=(parent,), note=quote))
                else:
                    raise ValueError
            except TimeoutError:
                reason = "timeout"
            except (KeyError, TypeError, ValueError):
                reason = "malformed"
            except OSError:
                reason = "provider error"
        audit.append(dict(fact=fact, decisions=relevant[fact], question=QUESTION, result=reason))
    if events:
        h.append(events)
    return calls, audit
