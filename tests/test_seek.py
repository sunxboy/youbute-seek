#!/usr/bin/env python3
"""Unit tests for scripts/seek.py pure functions (no network, no yt-dlp).

Run: python3 -m unittest discover -s tests -v
"""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

SEEK_PY = Path(__file__).resolve().parent.parent / "scripts" / "seek.py"
spec = importlib.util.spec_from_file_location("seek", SEEK_PY)
seek = importlib.util.module_from_spec(spec)
spec.loader.exec_module(seek)


def make_item(**overrides):
    item = {
        "id": "dQw4w9WgXcQ",
        "title": "A Deep Talk",
        "channel": "Some Channel",
        "duration": 1800,
        "upload_date": "20261201",
        "view_count": 1000,
        "like_count": 50,
        "comment_count": 5,
        "language": "en",
        "description": "desc",
        "chapters": [
            {"title": "Intro", "start_time": 0, "end_time": 420},
            {"title": "Main", "start_time": 420, "end_time": 1800},
        ],
        "tags": ["software design", "complexity"],
    }
    item.update(overrides)
    return item


class TestDurationOk(unittest.TestCase):
    def test_track_a_boundaries(self):
        self.assertFalse(seek.duration_ok("A", 899)[0])
        self.assertTrue(seek.duration_ok("A", 900)[0])
        self.assertTrue(seek.duration_ok("A", 4500)[0])
        self.assertFalse(seek.duration_ok("A", 4501)[0])

    def test_track_b_boundaries(self):
        self.assertFalse(seek.duration_ok("B", 899)[0])
        self.assertTrue(seek.duration_ok("B", 900)[0])
        self.assertTrue(seek.duration_ok("B", 4500)[0])
        self.assertFalse(seek.duration_ok("B", 4501)[0])

    def test_track_c_boundaries_and_borderline(self):
        # 480-599s is borderline-kept for Track C only.
        ok, note = seek.duration_ok("C", 480)
        self.assertTrue(ok)
        self.assertIn("borderline", note)
        self.assertTrue(seek.duration_ok("C", 599)[0])
        self.assertTrue(seek.duration_ok("C", 600)[0])
        # 150 minute cap: the long anchor interviews must survive.
        self.assertTrue(seek.duration_ok("C", 9000)[0])
        self.assertFalse(seek.duration_ok("C", 9001)[0])

    def test_absolute_floor_and_missing_duration(self):
        for track in "ABC":
            self.assertFalse(seek.duration_ok(track, 359)[0])
            self.assertFalse(seek.duration_ok(track, None)[0])
        # 360-479s is too short everywhere, borderline does not rescue it.
        self.assertFalse(seek.duration_ok("C", 479)[0])


class TestCleanManifestFields(unittest.TestCase):
    def test_manifest_fields_present(self):
        rec = seek.clean(make_item(), "C")
        self.assertEqual(rec["video_id"], "dQw4w9WgXcQ")
        self.assertEqual(rec["youtube_url"],
                         "https://www.youtube.com/watch?v=dQw4w9WgXcQ")
        # Legacy field kept alongside the manifest name.
        self.assertEqual(rec["url"], rec["youtube_url"])
        self.assertEqual(rec["language"], "en")
        self.assertEqual(rec["state"], "candidate")
        self.assertEqual(rec["track"], "C")
        self.assertEqual(rec["duration_s"], 1800)

    def test_score_placeholders_are_null(self):
        # The script never scores; the agent fills these after scoring.
        rec = seek.clean(make_item(), "A")
        self.assertIsNone(rec["score"])
        self.assertEqual(rec["subscores"],
                         {"depth": None, "transferability": None,
                          "signal_to_noise": None, "track_fit": None})

    def test_language_missing_is_none_not_guessed(self):
        item = make_item()
        del item["language"]
        self.assertIsNone(seek.clean(item, "A")["language"])

    def test_chapters_are_objects_with_start_time(self):
        rec = seek.clean(make_item(), "B")
        self.assertEqual(rec["chapters"], [
            {"title": "Intro", "start_time": 0, "end_time": 420},
            {"title": "Main", "start_time": 420, "end_time": 1800},
        ])
        # Legacy plain-title list still available for old readers.
        self.assertEqual(rec["chapter_titles"], ["Intro", "Main"])

    def test_chapters_without_end_time_and_empty(self):
        item = make_item(chapters=[{"title": "Only", "start_time": 0}])
        rec = seek.clean(item, "B")
        self.assertEqual(rec["chapters"], [{"title": "Only", "start_time": 0}])
        rec = seek.clean(make_item(chapters=None), "B")
        self.assertEqual(rec["chapters"], [])
        self.assertEqual(rec["chapter_titles"], [])

    def test_needs_split_threshold(self):
        # > 40 min (2400s) splits; exactly 40 min does not.
        self.assertFalse(seek.clean(make_item(duration=2400), "C")["needs_split"])
        self.assertTrue(seek.clean(make_item(duration=2401), "C")["needs_split"])
        self.assertTrue(seek.clean(make_item(duration=9000), "C")["needs_split"])
        self.assertFalse(seek.clean(make_item(duration=None), "C")["needs_split"])


class TestChaptersTagsPassthrough(unittest.TestCase):
    def test_tags_pass_through_verbatim(self):
        rec = seek.clean(make_item(), "B")
        self.assertEqual(rec["tags"], ["software design", "complexity"])

    def test_tags_absent_or_null_is_explicit_empty_not_invented(self):
        item = make_item()
        del item["tags"]
        self.assertEqual(seek.clean(item, "B")["tags"], [])
        self.assertEqual(seek.clean(make_item(tags=None), "B")["tags"], [])
        self.assertEqual(seek.clean(make_item(tags="oops"), "B")["tags"], [])

    def test_chapters_absent_is_explicit_empty(self):
        item = make_item()
        del item["chapters"]
        rec = seek.clean(item, "B")
        self.assertEqual(rec["chapters"], [])
        self.assertEqual(rec["chapter_titles"], [])

    def test_all_chapters_pass_through_no_truncation(self):
        # >20 chapters: later split points must survive the handoff.
        chapters = [{"title": f"Ch{i}", "start_time": i * 100,
                     "end_time": (i + 1) * 100} for i in range(30)]
        rec = seek.clean(make_item(chapters=chapters), "C")
        self.assertEqual(len(rec["chapters"]), 30)
        self.assertEqual(rec["chapters"][-1]["title"], "Ch29")
        self.assertEqual(len(rec["chapter_titles"]), 30)

    def test_skill_versions_snapshot_in_record_and_payload(self):
        rec = seek.clean(make_item(), "C")
        self.assertEqual(rec["skill_versions"],
                         {"youbute-seek": seek.SKILL_VERSION})
        self.assertEqual(seek.SKILL_VERSION, "1.2.1")
        payload = seek.build_payload([rec], [], [], ["C"], 12, False)
        self.assertEqual(payload["skill_versions"],
                         {"youbute-seek": "1.2.1"})
        # Caller-known sibling versions merge in; ours is not guessed away.
        rec2 = seek.clean(make_item(), "C",
                          skill_versions={"en-video-dub-toutiao": "1.3.8"})
        self.assertEqual(rec2["skill_versions"]["en-video-dub-toutiao"],
                         "1.3.8")
        self.assertEqual(rec2["skill_versions"]["youbute-seek"], "1.2.1")


class TestEvolutionLog(unittest.TestCase):
    def test_append_and_read_jsonl(self):
        with tempfile.TemporaryDirectory() as td:
            log = Path(td) / "sub" / "evolution_log.jsonl"
            e1 = seek.append_evolution_log(
                log, "dQw4w9WgXcQ", "picked", "top pick",
                ts="2026-12-13T00:00:00+00:00")
            e2 = seek.append_evolution_log(
                log, "dQw4w9WgXcQ", "published", "7d: plays ok",
                days_since_publish=7, metrics={"plays_7d": 1200},
                ts="2026-12-20T00:00:00+00:00")
            self.assertEqual(e1["outcome"], "picked")
            self.assertEqual(e2["metrics"], {"plays_7d": 1200})
            self.assertEqual(e2["skill_versions"],
                             {"youbute-seek": "1.2.1"})
            lines = log.read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual(len(lines), 2)
            entries = seek.read_evolution_log(log)
            self.assertEqual([e["outcome"] for e in entries],
                             ["picked", "published"])
            self.assertEqual(json.loads(lines[0])["video_id"],
                             "dQw4w9WgXcQ")

    def test_read_missing_log_is_empty(self):
        with tempfile.TemporaryDirectory() as td:
            self.assertEqual(
                seek.read_evolution_log(Path(td) / "nope.jsonl"), [])

    def test_invalid_entries_rejected_and_not_written(self):
        with tempfile.TemporaryDirectory() as td:
            log = Path(td) / "evolution_log.jsonl"
            with self.assertRaises(ValueError):
                seek.append_evolution_log(log, "short", "picked")
            with self.assertRaises(ValueError):
                seek.append_evolution_log(log, "dQw4w9WgXcQ", "viral")
            with self.assertRaises(ValueError):
                seek.append_evolution_log(log, "dQw4w9WgXcQ", "dubbed",
                                          metrics=[1, 2])
            self.assertFalse(log.exists())

    def test_cli_subcommand(self):
        with tempfile.TemporaryDirectory() as td:
            log = str(Path(td) / "evolution_log.jsonl")
            rc = seek.main(["evolution-log", "--log", log,
                            "--video-id", "dQw4w9WgXcQ",
                            "--outcome", "dubbed", "--note", "QA pass",
                            "--days-since-publish", "7",
                            "--metrics-json", '{"plays_7d": 42}'])
            self.assertEqual(rc, 0)
            entries = seek.read_evolution_log(log)
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0]["analytics_note"], "QA pass")
            self.assertEqual(entries[0]["metrics"], {"plays_7d": 42})


class TestVideoIdFromUrl(unittest.TestCase):
    def test_watch_url(self):
        self.assertEqual(
            seek.video_id_from_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ"),
            "dQw4w9WgXcQ")
        self.assertEqual(
            seek.video_id_from_url(
                "https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=42s"),
            "dQw4w9WgXcQ")

    def test_short_and_embed_urls(self):
        self.assertEqual(seek.video_id_from_url("https://youtu.be/dQw4w9WgXcQ"),
                         "dQw4w9WgXcQ")
        self.assertEqual(
            seek.video_id_from_url("https://www.youtube.com/shorts/dQw4w9WgXcQ"),
            "dQw4w9WgXcQ")
        self.assertEqual(
            seek.video_id_from_url("https://www.youtube.com/embed/dQw4w9WgXcQ"),
            "dQw4w9WgXcQ")

    def test_unparsable_url(self):
        self.assertIsNone(seek.video_id_from_url("https://example.com/video"))
        self.assertIsNone(seek.video_id_from_url("not a url"))


if __name__ == "__main__":
    unittest.main()
