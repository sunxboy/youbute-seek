#!/usr/bin/env python3
"""Youbute Seek retrieval: search YouTube per track, dedup, hard-filter, enrich.

Only retrieval and hard filtering live here. The four-dimension scoring
(depth / transferability / signal-to-noise / track fit, keep >= 15/20)
is done by the agent reading the enriched description, chapters and
transcript excerpt. This script never scores and never invents a verdict.

Usage:
  python3 scripts/seek.py --track all --months 12 --per-track 3
  python3 scripts/seek.py --track B --classic --per-track 3
  python3 scripts/seek.py --track C --query "context engineering coding agents"
  python3 scripts/seek.py --urls <url> [<url> ...]
  python3 scripts/seek.py --track all --months 12 --per-track 3 --out runs/candidates.json
  python3 scripts/seek.py evolution-log --video-id <id> --outcome published \
      --note "7d: 1.2k plays, completion ok" [--days-since-publish 7]

The evolution-log subcommand appends one retro outcome entry to a JSONL
(default runs/evolution_log.jsonl) for the 7-day feedback loop: what was
picked / dubbed / published and how it performed, so future scoring can
be calibrated against outcomes instead of taste alone.

Hard filters applied here:
  duration: A/B 900-4500s, C 600-9000s (C 480-600s kept as borderline, flagged)
  URL mode: only the absolute bounds apply, 360-9000s (>4500s kept, flagged;
  the 150 min Track C cap is the ceiling, not the 75 min A/B cap)
  always excluded: < 360s, Shorts, live / upcoming with no duration

Output records are manifest-friendly (see SKILL.md "Pipeline handoff /
Task Manifest"): video_id is the global key, and each record carries
youtube_url, language, chapters with start_time, tags, needs_split,
state="candidate" and a skill_versions snapshot. Chapters/tags pass
through exactly as yt-dlp metadata provides them; when absent they are
explicit empty lists, never invented. score/subscores are null
placeholders: this script never scores, the agent fills them after
reading the evidence.
  date: upload within --months unless --classic or --urls
  bot check / 429 on enrich: the video is reported as blocked, not scored.
"""
import argparse
import json
import math
import re
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

SKILL_NAME = "youbute-seek"
SKILL_VERSION = "1.2.1"


def skill_versions_snapshot(extra=None):
    """Version snapshot stamped into every emitted manifest record and
    payload, so a downstream stage (or a later retro) can tell exactly
    which skill versions produced a candidate. `extra` lets a caller
    that already knows sibling skill versions merge them in; this
    script never guesses versions it does not own."""
    snap = {SKILL_NAME: SKILL_VERSION}
    if extra:
        snap.update(extra)
    return snap


BASE = Path(__file__).resolve().parent.parent
YTDLP_CANDIDATES = [
    "/home/hatch/workspace/venvs/ytsearch/bin/yt-dlp",
    "yt-dlp",
]

QUERIES = {
    "A": [
        "Kent Beck talk software design",
        "Kent Beck agile TDD refactoring",
        "Mike Cohn user stories agile",
        "Jeff Patton user story mapping",
        "Dave Farley modern software engineering continuous delivery",
        "Gojko Adzic specification by example",
        "Teresa Torres continuous discovery product",
        "Martin Fowler agile refactoring",
    ],
    "B": [
        "John Ousterhout philosophy of software design",
        "John Ousterhout complexity software design talk",
        "Rich Hickey simple made easy",
        "Casey Muratori software design complexity",
        "Neal Ford Mark Richards software architecture tradeoffs",
        "Mark Seemann dependency injection architecture",
        "Scott Wlaschin domain driven design functional",
    ],
    "C": [
        "Matt Pocock AI coding workflow",
        "Matt Pocock Claude Code skills",
        "Simon Willison LLM coding agents",
        "IndyDevDan AI coding agents",
        "Dex Horthy context engineering",
        "Steve Yegge AI coding",
        "Boris Cherny Claude Code",
        "AI Engineer coding agents engineering",
    ],
}
CLASSIC_QUERIES = {
    "A": ["Kent Beck test driven development keynote"],
    "B": ["John Ousterhout A Philosophy of Software Design talk"],
    "C": ["Matt Pocock AI coding workflow end to end"],
}
ANCHORS = {
    "A": ["kent beck", "mike cohn", "mike cohn", "jeff patton", "dave farley",
          "gojko adzic", "teresa torres", "martin fowler", "allen holub"],
    "B": ["john ousterhout", "ousterhout", "rich hickey", "casey muratori",
          "neal ford", "mark richards", "mark seemann", "scott wlaschin",
          "vlad khononov"],
    "C": ["matt pocock", "simon willison", "indydevdan", "dex horthy",
          "steve yegge", "harper reed", "boris cherny", "ai engineer"],
}
# duration windows in seconds: (min, max, borderline_min or None)
DURATION = {"A": (900, 4500, None), "B": (900, 4500, None), "C": (600, 9000, 480)}


def find_ytdlp():
    for p in YTDLP_CANDIDATES:
        if "/" in p and Path(p).exists():
            return p
    return "yt-dlp"


YTDLP = find_ytdlp()


def ensure_egress_ca():
    """The venv yt-dlp verifies TLS via certifi, which lacks the platform
    egress proxy CA; without it every call dies with CERTIFICATE_VERIFY_FAILED
    (2026-12-02 root cause: 94/167 lost, misread as bot checks). Append the
    CA to the venv certifi bundle once; idempotent and self-healing."""
    try:
        ca_src = Path("/usr/local/share/ca-certificates/hatch-egress-ca.crt")
        if not ca_src.exists():
            return
        ca = ca_src.read_text(encoding="utf-8", errors="ignore").strip()
        if not ca:
            return
        venv = Path("/home/hatch/workspace/venvs/ytsearch")
        for bundle in venv.glob("lib/python*/site-packages/certifi/cacert.pem"):
            text = bundle.read_text(encoding="utf-8", errors="ignore")
            if ca[:80] not in text:
                with bundle.open("a", encoding="utf-8") as f:
                    f.write("\n" + ca + "\n")
                log("egress CA appended to venv certifi bundle")
    except Exception as e:
        log(f"CA self-heal skipped: {e}")


def run(cmd, timeout=180):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def log(*a):
    print(*a, flush=True)


def video_id_from_url(url):
    m = re.search(r"(?:v=|youtu\.be/|/shorts/|/embed/)([A-Za-z0-9_-]{11})", url)
    return m.group(1) if m else None


def flat_search(query, count=10):
    """ytsearch flat playlist, one JSON object per line."""
    cmd = [YTDLP, f"ytsearch{count}:{query}", "--dump-json", "--no-download",
           "--flat-playlist", "--no-warnings", "--ignore-errors", "--quiet"]
    r = run(cmd)
    if "CERTIFICATE_VERIFY_FAILED" in (r.stderr or ""):
        r = run(cmd + ["--no-check-certificates"])
    out = []
    for line in r.stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def enrich(video_id, cookies=None):
    """Full metadata for one video. Android client first: it bypasses the
    web bot check on this egress IP (same workaround as daily_scan.py).
    Some videos return no formats on the android client, so on failure
    retry with the web client plus the JS challenge solver, and cookies
    when supplied. Returns (metadata or None, reason)."""
    url = f"https://www.youtube.com/watch?v={video_id}"
    attempts = [
        [YTDLP, "--dump-json", "--no-download", "--no-warnings",
         "--extractor-args", "youtube:player_client=android", url],
        [YTDLP, "--dump-json", "--no-download", "--no-warnings",
         "--js-runtimes", "node", "--remote-components", "ejs:github", url],
    ]
    if cookies:
        for cmd in attempts:
            cmd[2:2] = ["--cookies", cookies]
    last_err = ""
    for cmd in attempts:
        try:
            r = run(cmd, timeout=120)
        except subprocess.TimeoutExpired:
            last_err = "enrich timeout"
            continue
        if r.returncode == 0 and r.stdout.strip():
            try:
                return json.loads(r.stdout), ""
            except json.JSONDecodeError:
                last_err = "enrich returned unparsable JSON"
                continue
        last_err = (r.stderr or "")[:300]
    if "bot" in last_err.lower() or "429" in last_err or "Sign in to confirm" in last_err:
        return None, f"blocked by YouTube bot check / 429: {last_err}"
    return None, f"enrich failed: {last_err or 'no output'}"


def duration_ok(track, duration):
    lo, hi, borderline = DURATION[track]
    if duration is None:
        return False, "no duration (live or upcoming)"
    if duration < 360:
        return False, f"too short: {duration}s (< 6 min, Shorts/fragment)"
    if borderline and borderline <= duration < lo:
        return True, f"borderline short for Track {track}: {duration}s"
    if duration < lo:
        return False, f"too short for Track {track}: {duration}s (< {lo}s)"
    if duration > hi:
        return False, f"too long for Track {track}: {duration}s (> {hi}s)"
    return True, ""


def pre_rank(track, item):
    """Anchor channel or title match first, then log views."""
    hay = f"{item.get('channel') or ''} {item.get('title') or ''}".lower()
    anchor = any(a in hay for a in ANCHORS[track])
    views = item.get("view_count") or 0
    return (100 if anchor else 0) + 10 * math.log10(views + 1)


# > 40 min: legacy informational duration flag only (needs_split).
# It triggers no episode/collection split: splitting is archive-only
# storage and downstream uses the whole local file (see SKILL.md).
NEEDS_SPLIT_S = 2400


def clean(item, track, reason="", skill_versions=None):
    desc = (item.get("description") or "")[:1500]
    # Chapters/tags pass through verbatim from yt-dlp metadata (all of
    # them, untruncated; chapters are structural metadata, not episode
    # split points). Absent
    # or null metadata becomes an explicit empty list, never invented
    # titles/tags guessed from the description.
    chapters = item.get("chapters") or []
    if not isinstance(chapters, list):
        chapters = []
    raw_tags = item.get("tags")
    tags = [t for t in raw_tags if isinstance(t, str)] \
        if isinstance(raw_tags, list) else []
    duration = item.get("duration")
    url = f"https://www.youtube.com/watch?v={item.get('id')}"
    chapter_objs = []
    for c in chapters:
        if not isinstance(c, dict):
            continue
        entry = {"title": c.get("title"), "start_time": c.get("start_time")}
        if c.get("end_time") is not None:
            entry["end_time"] = c.get("end_time")
        chapter_objs.append(entry)
    return {
        "video_id": item.get("id"),
        "url": url,
        # Manifest field name; "url" kept for existing readers.
        "youtube_url": url,
        "title": item.get("title"),
        "channel": item.get("channel") or item.get("uploader"),
        "duration_s": duration,
        "upload_date": item.get("upload_date"),
        "view_count": item.get("view_count"),
        "like_count": item.get("like_count"),
        "comment_count": item.get("comment_count"),
        "track": track,
        # Language of the video when enrich provides it (yt-dlp "language");
        # None when unknown. Never guess it from the search query.
        "language": item.get("language"),
        "description": desc,
        "chapters": chapter_objs,
        # Legacy plain-title list for readers written before the manifest.
        "chapter_titles": [c["title"] for c in chapter_objs],
        # yt-dlp tags verbatim; [] when metadata has none (explicit
        # empty, so downstream can tell "no tags" from "field dropped").
        "tags": tags,
        "skill_versions": skill_versions_snapshot(skill_versions),
        "needs_split": bool(duration and duration > NEEDS_SPLIT_S),
        # Manifest state before scoring/selection; the agent advances it
        # (selected -> processing -> dubbed -> published) downstream.
        "state": "candidate",
        # Placeholders only: this script never scores. The agent fills
        # score (total /20) and the four subscores after reading the
        # description, chapters and transcript excerpt; keep only >= 15.
        "score": None,
        "subscores": {"depth": None, "transferability": None,
                      "signal_to_noise": None, "track_fit": None},
        "hard_filter_note": reason,
    }


EVOLUTION_OUTCOMES = ("picked", "dubbed", "published")
DEFAULT_EVOLUTION_LOG = BASE / "runs" / "evolution_log.jsonl"
_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")


def append_evolution_log(log_path, video_id, outcome, analytics_note="",
                         days_since_publish=None, metrics=None, ts=None):
    """Append one retro outcome entry to a JSONL evolution log.

    Used for the 7-day feedback loop: after a pick is dubbed/published,
    record what happened (plays, completion, comments) against the same
    video_id the manifest used, so scoring taste can be calibrated on
    outcomes. Append-only; one JSON object per line. Returns the entry.
    Raises ValueError on a malformed video_id/outcome/metrics so a typo
    never silently pollutes the log."""
    if not isinstance(video_id, str) or not _VIDEO_ID_RE.match(video_id):
        raise ValueError(f"video_id must be an 11-char YouTube id, got {video_id!r}")
    if outcome not in EVOLUTION_OUTCOMES:
        raise ValueError(
            f"outcome must be one of {EVOLUTION_OUTCOMES}, got {outcome!r}")
    if metrics is not None and not isinstance(metrics, dict):
        raise ValueError("metrics must be an object/dict or None")
    entry = {
        "ts": ts or datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "video_id": video_id,
        "outcome": outcome,
        "analytics_note": analytics_note or "",
        "days_since_publish": days_since_publish,
        "metrics": metrics,
        "skill_versions": skill_versions_snapshot(),
    }
    path = Path(log_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def read_evolution_log(log_path):
    """Read all entries from an evolution-log JSONL ([] if absent)."""
    path = Path(log_path)
    if not path.exists():
        return []
    return [json.loads(line) for line in
            path.read_text(encoding="utf-8").splitlines() if line.strip()]


def build_payload(results, dropped, blocked, tracks, months, classic):
    return {"results": results, "dropped": dropped, "blocked": blocked,
            "tracks": tracks, "months": months, "classic": classic,
            "skill_versions": skill_versions_snapshot()}


def evolution_log_main(argv):
    ap = argparse.ArgumentParser(prog="seek.py evolution-log")
    ap.add_argument("--log", default=str(DEFAULT_EVOLUTION_LOG))
    ap.add_argument("--video-id", required=True)
    ap.add_argument("--outcome", required=True, choices=EVOLUTION_OUTCOMES)
    ap.add_argument("--note", default="")
    ap.add_argument("--days-since-publish", type=int, default=None)
    ap.add_argument("--metrics-json", default=None,
                    help='optional JSON object, e.g. \'{"plays_7d": 1200}\'')
    args = ap.parse_args(argv)
    metrics = json.loads(args.metrics_json) if args.metrics_json else None
    try:
        entry = append_evolution_log(
            args.log, args.video_id, args.outcome, args.note,
            days_since_publish=args.days_since_publish, metrics=metrics)
    except ValueError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    print(json.dumps(entry, ensure_ascii=False))
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "evolution-log":
        return evolution_log_main(argv[1:])
    ap = argparse.ArgumentParser()
    ap.add_argument("--track", default="all", choices=["A", "B", "C", "all"])
    ap.add_argument("--months", type=int, default=12)
    ap.add_argument("--per-track", type=int, default=3)
    ap.add_argument("--classic", action="store_true")
    ap.add_argument("--query", action="append", default=[])
    ap.add_argument("--urls", nargs="*", default=[])
    ap.add_argument("--cookies", default=None)
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)

    ensure_egress_ca()
    tracks = ["A", "B", "C"] if args.track == "all" else [args.track]
    cutoff = None if args.classic else date.today() - timedelta(days=30 * args.months)
    results, dropped, blocked = [], [], []

    if args.urls:
        ids = []
        for u in args.urls:
            vid = video_id_from_url(u)
            if vid:
                ids.append(vid)
            else:
                dropped.append({"url": u, "reason": "could not parse video id"})
        for vid in ids:
            meta, err = enrich(vid, args.cookies)
            if meta is None:
                blocked.append({"video_id": vid, "reason": err})
                continue
            # URL mode: the user named the video, so the agent assigns the
            # track afterwards. Only the absolute bounds apply here.
            track = args.track if args.track != "all" else "TBD"
            dur = meta.get("duration")
            if dur is None or dur < 360:
                dropped.append({"video_id": vid, "title": meta.get("title"),
                                "reason": f"too short: {dur}s (< 6 min, Shorts/fragment)"})
                continue
            note = ""
            # Ceiling is the Track C cap (150 min), not the A/B 75 min cap:
            # long anchor interviews the user explicitly named must survive
            # URL mode. >75 min is kept and flagged instead of dropped.
            if dur > 9000:
                dropped.append({"video_id": vid, "title": meta.get("title"),
                                "reason": f"too long: {dur}s (> 150 min)"})
                continue
            if dur > 4500:
                note = (f"long: {dur}s (> 75 min, within the 150 min cap; "
                        f"legacy needs_split flag only)")
            elif dur < 600:
                note = f"borderline short: {dur}s"
            ok = True
            # URL mode: the user named these videos explicitly, so no date
            # cutoff applies. Age is visible in the output instead.
            results.append(clean(meta, track, note))
        # URL mode: keep input order, no per-track cap
    else:
        for track in tracks:
            queries = list(args.query) if args.query else list(QUERIES[track])
            if args.classic:
                queries += CLASSIC_QUERIES[track]
            seen, pool = {}, []
            for q in queries:
                log(f"[{track}] searching: {q}")
                for item in flat_search(q, count=10):
                    vid = item.get("id")
                    if not vid or vid in seen:
                        continue
                    seen[vid] = True
                    dur = item.get("duration")
                    ok, note = duration_ok(track, dur)
                    if not ok:
                        dropped.append({"video_id": vid, "title": item.get("title"),
                                        "track": track, "reason": note})
                        continue
                    pool.append(item)
            pool.sort(key=lambda it: pre_rank(track, it), reverse=True)
            log(f"[{track}] {len(pool)} passed duration filter, enriching top "
                f"{args.per_track * 3}")
            kept = 0
            date_dropped = []
            for item in pool[:args.per_track * 3]:
                if kept >= args.per_track:
                    break
                meta, err = enrich(item["id"], args.cookies)
                if meta is None:
                    blocked.append({"video_id": item["id"], "title": item.get("title"),
                                    "track": track, "reason": err})
                    continue
                if cutoff and meta.get("upload_date"):
                    try:
                        d = date(int(meta["upload_date"][:4]), int(meta["upload_date"][4:6]),
                                 int(meta["upload_date"][6:8]))
                        if d < cutoff:
                            dropped.append({"video_id": item["id"], "title": meta.get("title"),
                                            "track": track,
                                            "reason": f"older than {args.months} months ({d})"})
                            date_dropped.append(item["id"])
                            continue
                    except ValueError:
                        pass
                ok, note = duration_ok(track, meta.get("duration"))
                if not ok:
                    dropped.append({"video_id": item["id"], "title": meta.get("title"),
                                    "track": track, "reason": note})
                    continue
                results.append(clean(meta, track, note))
                kept += 1
            if kept < args.per_track and not args.classic:
                # Track B anchors rarely publish new long talks, so a strict
                # 12 month window starves it. Fill the gap with classics:
                # first the date-dropped candidates, then the classic queries.
                log(f"[{track}] only kept {kept}, falling back to classics")
                for vid in date_dropped:
                    if kept >= args.per_track:
                        break
                    meta, err = enrich(vid, args.cookies)
                    if meta is None:
                        blocked.append({"video_id": vid, "track": track, "reason": err})
                        continue
                    ok, note = duration_ok(track, meta.get("duration"))
                    if not ok:
                        continue
                    results.append(clean(meta, track, note + " [classic fallback: older than "
                                              f"{args.months} months]"))
                    kept += 1
                if kept < args.per_track:
                    for q in CLASSIC_QUERIES[track]:
                        if kept >= args.per_track:
                            break
                        log(f"[{track}] classic searching: {q}")
                        for item in flat_search(q, count=10):
                            if kept >= args.per_track:
                                break
                            vid = item.get("id")
                            if not vid or vid in seen:
                                continue
                            seen[vid] = True
                            ok, note = duration_ok(track, item.get("duration"))
                            if not ok:
                                continue
                            meta, err = enrich(vid, args.cookies)
                            if meta is None:
                                blocked.append({"video_id": vid, "title": item.get("title"),
                                                "track": track, "reason": err})
                                continue
                            results.append(clean(meta, track,
                                               note + " [classic fallback]"))
                            kept += 1
            log(f"[{track}] kept {kept}")

    payload = build_payload(results, dropped, blocked, tracks,
                            args.months, args.classic)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        log(f"wrote {out} ({len(results)} candidates)")
    else:
        print(json.dumps(payload, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    sys.exit(main() or 0)
