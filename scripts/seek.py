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

Hard filters applied here:
  duration: A/B 900-4500s, C 600-9000s (C 480-600s kept as borderline, flagged)
  always excluded: < 360s, Shorts, live / upcoming with no duration
  date: upload within --months unless --classic or --urls
  bot check / 429 on enrich: the video is reported as blocked, not scored.
"""
import argparse
import json
import math
import re
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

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


def clean(item, track, reason=""):
    desc = (item.get("description") or "")[:1500]
    chapters = item.get("chapters") or []
    return {
        "video_id": item.get("id"),
        "url": f"https://www.youtube.com/watch?v={item.get('id')}",
        "title": item.get("title"),
        "channel": item.get("channel") or item.get("uploader"),
        "duration_s": item.get("duration"),
        "upload_date": item.get("upload_date"),
        "view_count": item.get("view_count"),
        "like_count": item.get("like_count"),
        "comment_count": item.get("comment_count"),
        "track": track,
        "description": desc,
        "chapters": [c.get("title") for c in chapters][:20],
        "hard_filter_note": reason,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--track", default="all", choices=["A", "B", "C", "all"])
    ap.add_argument("--months", type=int, default=12)
    ap.add_argument("--per-track", type=int, default=3)
    ap.add_argument("--classic", action="store_true")
    ap.add_argument("--query", action="append", default=[])
    ap.add_argument("--urls", nargs="*", default=[])
    ap.add_argument("--cookies", default=None)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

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
            if dur > 4500:
                dropped.append({"video_id": vid, "title": meta.get("title"),
                                "reason": f"too long: {dur}s (> 75 min)"})
                continue
            if dur < 600:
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

    payload = {"results": results, "dropped": dropped, "blocked": blocked,
               "tracks": tracks, "months": args.months, "classic": args.classic}
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        log(f"wrote {out} ({len(results)} candidates)")
    else:
        print(json.dumps(payload, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
