"""Remember the latest displayed revision without treating missing data as clear."""

from copy import deepcopy
from datetime import date
from math import isfinite


KINDS = {"clear", "outage", "possible", "unknown", "forecast", "forecast_clear"}
AXIS = ("date", "start", "end", "minutes", "time_zone")


def _number(value):
    return type(value) in (int, float) and isfinite(value)


def _snapshot(day, time_zone):
    """Canonical, bounded copy of an exact timeline, including restored data."""
    try:
        date.fromisoformat(day["date"])
        start, end, minutes = (day[key] for key in ("start", "end", "minutes"))
        if (not all(_number(v) for v in (start, end, minutes))
                or not 0 < minutes <= 1500 or end - start != minutes * 60
                or not isinstance(time_zone, str)):
            return None
        rows = {}
        for row in day["rows"]:
            group = row["id"]
            if not isinstance(group, str) or not group or group in rows:
                return None
            parts = []
            cursor = 0
            if not 0 < len(row["segments"]) <= 4096:
                return None
            for part in row["segments"]:
                a, b, kind = (part[key] for key in ("start", "end", "kind"))
                if (not all(_number(v) for v in (a, b)) or a != cursor
                        or not a < b <= minutes or kind not in KINDS):
                    return None
                if parts and parts[-1]["kind"] == kind:
                    parts[-1]["end"] = b
                else:
                    parts.append({"start": a, "end": b, "kind": kind})
                cursor = b
            if cursor != minutes:
                return None
            rows[group] = parts
        return {"date": day["date"], "start": start, "end": end, "minutes": minutes,
                "time_zone": time_zone,
                "rows": [{"id": group, "segments": rows[group]} for group in sorted(rows)]}
    except (KeyError, TypeError, ValueError, OverflowError):
        return None


def changes_between(previous, current):
    """Only clear↔outage on the same day's axis proves an addition/cancellation."""
    if not previous or any(previous[key] != current[key] for key in AXIS):
        return {}
    old_rows = {row["id"]: row["segments"] for row in previous["rows"]}
    result = {}
    for row in current["rows"]:
        old, new = old_rows.get(row["id"], []), row["segments"]
        i = j = 0
        changes = []
        while i < len(old) and j < len(new):
            before, after = old[i], new[j]
            start, end = max(before["start"], after["start"]), min(before["end"], after["end"])
            kind = {("clear", "outage"): "added", ("outage", "clear"): "removed"}.get(
                (before["kind"], after["kind"]))
            if start < end and kind:
                if changes and changes[-1]["end"] == start and changes[-1]["kind"] == kind:
                    changes[-1]["end"] = end
                else:
                    changes.append({"start": start, "end": end, "kind": kind})
            if before["end"] <= after["end"]:
                i += 1
            if after["end"] <= before["end"]:
                j += 1
        if changes:
            result[row["id"]] = changes
    return result


class DisplayChanges:
    """Per-entity history; metadata, selected groups and clock ticks are not edits."""

    def __init__(self):
        self.record = {}

    def restore(self, record):
        if not isinstance(record, dict) or record.get("version") != 1:
            return
        current, previous = record.get("current"), record.get("previous")
        if not isinstance(record.get("binding"), str) or not isinstance(current, dict):
            return
        current = _snapshot(current, current.get("time_zone"))
        previous = _snapshot(previous, previous.get("time_zone")) if isinstance(previous, dict) else None
        if current:
            self.record = {"version": 1, "binding": record["binding"],
                           "current": current, "previous": previous}

    def apply(self, data, binding):
        if data.get("status") != "ready" or not binding or not data.get("days"):
            return data
        day = data["days"][0]
        if day.get("date") != data.get("today"):
            return data
        current = _snapshot(day, data.get("time_zone"))
        if current is None:
            return data
        if self.record.get("binding") != binding or self.record.get("current") != current:
            previous = self.record.get("current") if self.record.get("binding") == binding else None
            self.record = {"version": 1, "binding": binding, "current": current, "previous": previous}
        changes = changes_between(self.record.get("previous"), current)
        # Never add transient highlights to the coordinator's shared data.
        result = deepcopy(data)
        for row in result["days"][0]["rows"]:
            row["changes"] = changes.get(row["id"], [])
        return result
