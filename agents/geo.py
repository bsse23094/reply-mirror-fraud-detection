"""
GeoAgent (Non-LLM): Geospatial anomaly detection.

Transaction location is a text field ("Munich - Cafe"), not lat/lon.
Strategy:
  1. Extract city from transaction location text.
  2. Lookup city lat/lng from the GPS traces table (city→coords map built at start).
  3. Find user's GPS position at transaction time (nearest within 6 hours).
  4. Score = distance(user_gps, txn_city_coords) / expected_range.
  5. Impossible travel: two consecutive transactions that require > 900 km/h travel.

Score in [0, 1]:   0 = user was right there,  1 = physically impossible.
"""
import math
from datetime import datetime, timedelta
from collections import defaultdict

import db
from agents.base import Agent

EARTH_R_KM   = 6371.0
MAX_SPEED_KMH = 900.0   # max plausible travel (commercial jet)
MAX_NORMAL_KM = 50.0    # within 50 km of GPS → score 0
MAX_SCORE_KM  = 800.0   # 800+ km → score 1.0


def _haversine(lat1, lon1, lat2, lon2) -> float:
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (math.sin(dlat / 2) ** 2 +
         math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) *
         math.sin(dlon / 2) ** 2)
    return EARTH_R_KM * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def _extract_city(location_text: str) -> str:
    if not location_text:
        return ""
    return location_text.split(" - ")[0].strip()


def _parse_ts(s: str) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s)
    except ValueError:
        return None


def _clamp(v: float) -> float:
    return max(0.0, min(1.0, v))


class GeoAgent(Agent):
    name = "GeoAgent"

    def run(self):
        # Build city → (lat, lng) lookup from all GPS traces
        city_coords: dict[str, tuple[float, float]] = {}
        gps_rows = db.fetchall("SELECT city, lat, lng FROM gps_traces WHERE city != ''")
        for g in gps_rows:
            c = g["city"].strip()
            if c and c not in city_coords:
                city_coords[c] = (g["lat"], g["lng"])

        # Load GPS traces grouped by user
        all_gps = db.fetchall(
            "SELECT biotag, ts, lat, lng, city FROM gps_traces ORDER BY biotag, ts"
        )
        gps_by_user: dict[str, list[dict]] = defaultdict(list)
        for g in all_gps:
            gps_by_user[g["biotag"]].append(g)

        # Load all scored transactions (user-sent only)
        txns = db.fetchall(
            "SELECT r.transaction_id, r.user_biotag, "
            "       t.location, t.location_city, t.ts, t.amount "
            "FROM risk_scores r "
            "JOIN transactions t ON t.id = r.transaction_id "
            "ORDER BY r.user_biotag, t.ts"
        )

        if not txns:
            print("    No transactions to score")
            return

        # Group by user for impossible-travel check
        by_user: dict[str, list[dict]] = defaultdict(list)
        for t in txns:
            by_user[t["user_biotag"]].append(t)

        updates = []
        observed = set()
        for txn in txns:
            score = self._score(txn, gps_by_user, city_coords, by_user, observed)
            updates.append((round(score, 4), txn["transaction_id"]))

        db.executemany(
            "UPDATE risk_scores SET geo_score=? WHERE transaction_id=?",
            updates,
        )
        print(f"    Geo-scored {len(updates)} transactions")
        return observed

    # ------------------------------------------------------------------ #

    def _score(self, txn: dict, gps_by_user, city_coords, by_user, observed=None) -> float:
        biotag   = txn["user_biotag"]
        txn_city = txn.get("location_city") or _extract_city(txn.get("location", ""))
        txn_ts   = _parse_ts(txn["ts"])

        scores: list[float] = []

        # --- Score 1: GPS proximity to transaction city ---
        if txn_city and txn_ts and biotag in gps_by_user:
            gps_list = gps_by_user[biotag]
            nearest  = self._nearest_gps(txn_ts, gps_list, max_hours=6)

            if nearest:
                # Get transaction city coordinates
                txn_coords = city_coords.get(txn_city)
                if txn_coords is None:
                    # Try partial match
                    for cname, coords in city_coords.items():
                        if txn_city.lower() in cname.lower() or cname.lower() in txn_city.lower():
                            txn_coords = coords
                            break

                if txn_coords:
                    dist = _haversine(
                        nearest["lat"], nearest["lng"],
                        txn_coords[0], txn_coords[1]
                    )
                    # Linear: 0 km → 0, MAX_SCORE_KM → 1
                    s = _clamp((dist - MAX_NORMAL_KM) / (MAX_SCORE_KM - MAX_NORMAL_KM))
                    if observed is not None:
                        observed.add(txn["transaction_id"])
                    scores.append(s)

                    # Quick sanity: if user GPS city matches txn city → reward with 0
                    if nearest.get("city", "").lower() == txn_city.lower():
                        scores[-1] = 0.0

        # --- Score 2: Impossible travel between consecutive transactions ---
        user_txns = by_user.get(biotag, [])
        imp_score = self._impossible_travel(txn, txn_city, city_coords, user_txns)
        if imp_score > 0:
            if observed is not None:
                observed.add(txn["transaction_id"])
            scores.append(imp_score)

        if not scores:
            return 0.0
        return _clamp(max(scores))

    @staticmethod
    def _nearest_gps(ts: datetime, gps_list: list[dict],
                     max_hours: float) -> dict | None:
        best      = None
        best_diff = timedelta(hours=max_hours + 1)
        for g in gps_list:
            gt = _parse_ts(g["ts"])
            if gt is None:
                continue
            diff = abs(ts - gt)
            if diff < best_diff:
                best_diff = diff
                best = g
        if best_diff.total_seconds() > max_hours * 3600:
            return None
        return best

    @staticmethod
    def _impossible_travel(txn: dict, txn_city: str,
                            city_coords: dict, user_txns: list[dict]) -> float:
        if not txn_city or txn_city not in city_coords:
            return 0.0

        txn_ts  = _parse_ts(txn["ts"])
        if txn_ts is None:
            return 0.0

        txn_lat, txn_lng = city_coords[txn_city]
        max_score = 0.0

        for other in user_txns:
            if other["transaction_id"] == txn["transaction_id"]:
                continue
            other_city = other.get("location_city", "")
            if not other_city or other_city not in city_coords:
                continue
            other_ts = _parse_ts(other["ts"])
            if other_ts is None:
                continue

            time_diff_h = abs((txn_ts - other_ts).total_seconds()) / 3600.0
            if time_diff_h < 0.01:  # same-minute transactions skip
                continue

            other_lat, other_lng = city_coords[other_city]
            dist = _haversine(txn_lat, txn_lng, other_lat, other_lng)
            max_possible_km = MAX_SPEED_KMH * time_diff_h

            if dist > max_possible_km:
                # How impossible? ratio > 1 means impossible
                overshoot = dist / max_possible_km
                s = _clamp((overshoot - 1.0) * 0.5)
                if s > max_score:
                    max_score = s

        return max_score
