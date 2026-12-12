"""Changes on a small display must describe evidence, not polling or clock ticks."""

from copy import deepcopy
from datetime import datetime, timedelta
import json
import unittest
from zoneinfo import ZoneInfo

from component_loader import load_component_module

mod = load_component_module("display_changes")


def data(outages=((600, 720),), *, day="2026-11-11", groups=("GPV2.1",)):
    start = datetime.fromisoformat(day).replace(tzinfo=ZoneInfo("Europe/Kyiv"))
    end = start + timedelta(days=1)
    minutes = (end.timestamp() - start.timestamp()) / 60
    parts = []
    cursor = 0
    for a, b in outages:
        if a > cursor:
            parts.append({"start": cursor, "end": a, "kind": "clear"})
        parts.append({"start": a, "end": b, "kind": "outage"})
        cursor = b
    if cursor < minutes:
        parts.append({"start": cursor, "end": minutes, "kind": "clear"})
    return {"status": "ready", "schema_version": 1, "time_zone": "Europe/Kyiv", "today": day,
            "days": [{"date": day, "start": start.timestamp(), "end": end.timestamp(), "minutes": minutes,
                      "ticks": [], "rows": [{"id": g, "label": g, "home": True, "selected": True,
                                              "segments": deepcopy(parts)} for g in groups]}]}


def highlights(result):
    return {r["id"]: r.get("changes", []) for r in result["days"][0]["rows"]}


class DisplayChangesTests(unittest.TestCase):
    def setUp(self):
        self.tracker = mod.DisplayChanges()

    def apply(self, source, binding="building-a"):
        return highlights(self.tracker.apply(source, binding))

    def test_exact_changed_parts_only_and_no_input_mutation(self):
        before, after = data(), data(((615, 735),))
        copy = deepcopy(after)
        self.assertEqual(self.apply(before), {"GPV2.1": []})
        self.assertEqual(self.apply(after), {"GPV2.1": [
            {"start": 600, "end": 615, "kind": "removed"},
            {"start": 720, "end": 735, "kind": "added"}]})
        self.assertEqual(after, copy)

    def test_whole_outage_added_and_cancelled(self):
        self.apply(data(()))
        self.assertEqual(self.apply(data())["GPV2.1"], [{"start": 600, "end": 720, "kind": "added"}])
        self.assertEqual(self.apply(data(()))["GPV2.1"], [{"start": 600, "end": 720, "kind": "removed"}])

    def test_clock_metadata_selection_and_equivalent_segments_do_not_erase_changes(self):
        self.apply(data())
        revised = data(((615, 735),))
        expected = self.apply(revised)
        revised.update(verified_at="later", selected_groups=[], event={"at": 9999})
        row = revised["days"][0]["rows"][0]
        row.update(label="New label", selected=False, home=False)
        row["segments"][:1] = [{"start": 0, "end": 100, "kind": "clear"},
                               {"start": 100, "end": 615, "kind": "clear"}]
        self.assertEqual(self.apply(revised), expected)

    def test_next_revision_compares_with_immediately_previous_revision(self):
        self.apply(data())
        self.apply(data(((615, 735),)))
        self.assertEqual(self.apply(data(((615, 750),)))["GPV2.1"],
                         [{"start": 735, "end": 750, "kind": "added"}])

    def test_restore_preserves_highlights_but_does_not_restore_live_data(self):
        self.apply(data())
        revised = data(((615, 735),))
        expected = self.apply(revised)
        saved = json.loads(json.dumps(self.tracker.record))
        self.tracker = mod.DisplayChanges()
        self.tracker.restore(saved)
        failure = {"status": "error", "days": []}
        self.assertEqual(self.tracker.apply(failure, "building-a"), failure)
        self.assertEqual(self.apply(revised), expected)

    def test_new_day_timezone_axis_and_building_are_separate_histories(self):
        for modify in (
                lambda d: d.update(time_zone="UTC"),
                lambda d: d["days"][0].update(start=d["days"][0]["start"]+60, end=d["days"][0]["end"]+60)):
            with self.subTest(modify=modify):
                self.tracker = mod.DisplayChanges()
                self.apply(data())
                revised = data(())
                modify(revised)
                self.assertEqual(self.apply(revised), {"GPV2.1": []})
        self.apply(data())
        self.assertEqual(self.apply(data((), day="2026-11-12")), {"GPV2.1": []})
        self.assertEqual(self.apply(data(), "building-b"), {"GPV2.1": []})

    def test_unknown_possible_and_forecast_do_not_prove_added_or_cancelled(self):
        for kind in ("unknown", "possible", "forecast", "forecast_clear"):
            for reverse in (False, True):
                with self.subTest(kind=kind, reverse=reverse):
                    self.tracker = mod.DisplayChanges()
                    uncertain = data()
                    for s in uncertain["days"][0]["rows"][0]["segments"]:
                        s["kind"] = kind
                    before, after = (data(), uncertain) if reverse else (uncertain, data())
                    self.apply(before)
                    self.assertEqual(self.apply(after), {"GPV2.1": []})

    def test_missing_poll_does_not_clear_grid_or_create_cancellations(self):
        self.apply(data())
        for status in ("error", "unpublished", "missing"):
            failed = {"status": status, "days": []}
            self.assertEqual(self.tracker.apply(failed, "building-a"), failed)
        self.assertEqual(self.apply(data()), {"GPV2.1": []})
        # A subsequent confirmed change is still meaningful across a missed poll.
        self.assertTrue(self.apply(data(()))["GPV2.1"])

    def test_groups_matched_by_id_not_order_and_new_group_has_no_baseline(self):
        self.apply(data(groups=("GPV2.1", "GPV3.2")))
        revised = data((), groups=("GPV3.2", "GPV2.1", "GPV4.1"))
        result = self.apply(revised)
        self.assertEqual(result["GPV2.1"], result["GPV3.2"])
        self.assertTrue(result["GPV2.1"])
        self.assertEqual(result["GPV4.1"], [])
        revised["days"][0]["rows"].reverse()
        self.assertEqual(self.apply(revised), result)

    def test_dst_elapsed_minutes_keep_exact_bounds(self):
        for day, minutes in (("2026-03-29", 1380), ("2026-10-25", 1500)):
            self.tracker = mod.DisplayChanges()
            self.apply(data(day=day))
            revised = data(((600, 735),), day=day)
            self.assertEqual(revised["days"][0]["minutes"], minutes)
            self.assertEqual(self.apply(revised)["GPV2.1"], [{"start": 720, "end": 735, "kind": "added"}])

    def test_corrupt_restore_and_malformed_timelines_are_ignored(self):
        for saved in (None, [], {}, {"version": 2}, {"version": 1, "binding": "x", "current": {}},
                      {"version": 1, "binding": "x", "current": {"date": []}}):
            self.tracker.restore(saved)
            self.assertEqual(self.tracker.record, {})
        self.apply(data())
        saved = deepcopy(self.tracker.record)
        for change in (lambda d: d["days"][0]["rows"].append(deepcopy(d["days"][0]["rows"][0])),
                       lambda d: d["days"][0]["rows"][0]["segments"][0].update(start=1),
                       lambda d: d["days"][0]["rows"][0]["segments"][0].update(end=float("nan"))):
            bad = data(())
            change(bad)
            self.tracker.apply(bad, "building-a")
            self.assertEqual(self.tracker.record, saved)
