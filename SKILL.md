---
name: youbute-seek
description: Search YouTube for high signal-to-noise deep engineering talks and walkthroughs that match the user's taste in agile and requirements engineering, software design and complexity, and hardcore AI coding and agent engineering, then score each candidate on first-principles depth, transferability, signal-to-noise and track fit and keep only those scoring 15 or more out of 20. Use when the user asks to find, screen or recommend YouTube videos to watch, dub or archive, gives a topic or a list of candidate video links, or asks for the next videos in one of the three tracks.
---

# Youbute Seek

Find deep YouTube engineering content the user would actually watch, not what the algorithm pushes most.

## Taste profile

Screen every candidate against one or more of the three tracks below. A video that fits none of them is out, however popular it is.

- Track A, agile practice and requirements engineering. Anchor people are Kent Beck and Mike Cohn. Also watch Jeff Patton, Dave Farley, Gojko Adzic, Martin Fowler, Allen Holub and Teresa Torres. Core themes are user story splitting, requirements discovery and value alignment, small iterative steps, TDD and refactoring, engineering discipline, and real agility without the rituals.
- Track B, software design and complexity management. Anchor person is John Ousterhout. Also watch Rich Hickey, Casey Muratori, Neal Ford, Mark Richards, Mark Seemann, Scott Wlaschin and Vlad Khononov. Core themes are deep module design, lowering cognitive and system complexity, abstraction boundaries, architecture trade-offs, and arguments against overdesign and dogma.
- Track C, hardcore AI coding and agent engineering. Anchor person is Matt Pocock. Also watch Simon Willison, IndyDevDan, guests on the AI Engineer channel, Steve Yegge, Harper Reed, Boris Cherny and Dex Horthy. Core themes are AI coding workflows in practice, coding agent engineering standards, context engineering, test and verification loops, and code design and refactoring in the AI era.

## Hard filters

Apply these before scoring. A candidate that fails one is out, with the reason recorded.

- Include only deep talks and keynotes, hands-on walkthroughs from practitioners, in-depth interviews with senior practitioners, or focused analysis pieces.
- Prefer 15 to 75 minutes for Track A and Track B. Prefer 10 to 150 minutes for Track C, and allow a dense hands-on breakdown of 8 minutes or more in Track C only. The 150 minute cap is deliberate: the best long interviews with anchor people run 90 minutes or more.
- Require real information density. The video must contain concrete engineering cases, code or process comparisons, decision trade-offs, or a reusable method.
- Exclude YouTube Shorts and any fragmented opinion video under 6 minutes.
- Exclude pure AI news flashes, model benchmark comparisons, tool launch press releases, and anxiety marketing with titles like a tool killing programming or programmers being dead.
- Exclude beginner syntax lessons for newcomers, follow-along copy-code tutorials, and toy demos such as building a site with zero code in 5 minutes.
- Exclude rote Scrum exam question walkthroughs, mechanical recitations of agile rituals, and definition recitals of design patterns.

## Search

- Run `scripts/seek.py` for retrieval and hard filtering. It searches per track, deduplicates by video id, applies the duration and date filters, and enriches the top candidates with full metadata. Do not hand-roll the search with ad hoc yt-dlp calls when the script covers the request.
- Default to 2 to 3 videos per track from the last 12 months when the user gives no topic. Use the classic long-tail mode only when the user asks for classics or when a track yields nothing recent.
- When the user gives a topic, map it to the closest track first, then add that topic to the track queries. When the user gives candidate links, run the script in URL mode so the same hard filters and scoring apply to their list.
- Prefer anchor-person queries and channel searches over generic topic queries. A talk by an anchor person on a neighbouring topic beats a generic video that merely mentions the topic.
- Stop searching a track when another query is unlikely to change its top 3. Report the queries used so the user can see what was covered and what was not.
- When a track keeps fewer than the requested number from the recent window, fill the gap with classics instead of leaving the track empty. Track B anchors rarely publish new long talks, so this fallback matters most there. Mark every fallback pick as classic so the user can tell recent from long-tail.

## Evidence before scoring

- Never score from the title alone. Read the enriched description, the chapter list when present, and the view and engagement counts before scoring.
- For the top candidates, fetch a transcript excerpt or the auto subtitles when they exist and check whether the video actually delivers the case, the comparison or the trade-off it promises. A strong title with a thin transcript scores low on depth and signal-to-noise.
- Treat view count as a weak signal only. A high view count never rescues a video that fails a hard filter, and a modest view count never disqualifies a strong talk by an anchor person.
- When a video cannot be enriched because YouTube shows a bot check or a 429, stop and tell the user plainly. Ask for fresh YouTube login cookies and do not substitute a 360p download, a guess from the title, or a score made without evidence.

## Scoring rubric

Score each surviving candidate on four dimensions, 1 to 5 each, 20 in total. Keep only candidates scoring 15 or more. State every sub-score so the user can disagree with one dimension without rejecting the whole pick.

- First-principles depth. Does it reach complexity, feedback loops, the nature of requirements, or engineering trade-offs, instead of staying at surface technique.
- Transferability. Can the viewer directly improve their story splitting, module design, or AI coding workflow after watching.
- Signal-to-noise and original insight. Is the reasoning restrained, with independent thinking that runs against convention or dogma, and no filler.
- Track fit. How well it matches the three tracks, especially the crossing point of engineering discipline and AI coding.

## Output format

- Sort by total score, highest first.
- Give YouTube links as plain URL text, never as title links, so the user can copy them.
- Give every recommended video the same fields, in this order.
  - Video title and link, keeping the English original title plus a Chinese translation of it.
  - Author or channel, duration, and publish date.
  - Track, one of Track A, Track B, Track C, or a cross-track label.
  - Score detail, total out of 20 with the four sub-scores in parentheses.
  - Core insights, at most three, written in engineering language that states the key point or anti-dogma conclusion the video actually makes. Do not write a generic summary.
  - Recommendation reason, naming which part of the user's existing taste it resonates with or complements, such as Kent Beck, Mike Cohn, Ousterhout, or Matt Pocock.
- List the videos that were screened out only briefly, one line each with the reason, so the user can see the filter worked and can rescue one if they disagree.
- End by asking the user to confirm whether the taste is right, and record what they correct. A correction to a track, an anchor person, a hard filter, or a score threshold belongs in the skill, not only in that one reply.

## Available connectors

- No connector is required. Retrieval uses yt-dlp through `scripts/seek.py`. Archiving a chosen video to Google Drive uses the youtube-to-gdrive-archive skill, and dubbing a chosen video uses the en-video-dub-toutiao skill. Keep those steps separate and do not start them until the user picks a video.
