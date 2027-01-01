# lecturescrape — orientation

Read this before changing anything. One 3,911-line module, `lecturescrape.py`, with eleven subcommands: `sync process prune analyse export concepts verify autosync schedule serve status`. Plus a web UI and `build_app.py` for the packaged Mac app.

**What this is.** Panopto recording → notes covering *what the lecturer said that the slides don't*. The output is a **delta, not a summary**: timestamped transcript plus slide text from OCR, interleaved, and a model asked for the difference. Every claim carries a timestamp that deep-links back into the recording. Runs locally except the optional hosted-model step.

## The one thing to understand before touching anything

**This tool deletes data.** `prune` deletes recordings, `process` drops frames it judges blank, `export` supersedes notes in a real Obsidian vault. Most of the commits in this repo are post-mortems of it destroying or falsifying something. Read the log before changing a guard — `git log` here is the incident register, and the messages carry the reproductions.

A second rule, learned the same way: **when two places answer the same question, they drift.** `is_pruned` and `slides_extracted` did; so did six copies of the `*.info.json` parse, which disagreed on what to catch. One question, one predicate.

The rule the history has converged on: **when a guard misjudges, move the file, don't unlink it.** Blank frames go to `slides/dropped/`, superseded notes go to the vault's `.trash/`. Neither is deleted, because no test can distinguish a generated note someone annotated from the original it was copied from.

## The tests are the guard on all of that

```bash
pip install -r requirements-dev.txt && pytest
```

215 tests, about two seconds, no network, no ffmpeg, no Vision, no model server.
Every lecture, slide and vault is synthesised under `tmp_path` — `library/` is
gitignored and absent from a fresh clone, so no test can touch a real
recording while proving the code doesn't.

They are the incident register made executable: each test names the commit it
descends from and asserts what that commit bought. **If you change a guard,
the test that fails will tell you which lecture it once destroyed.**

The suite was validated by reverting each fix in a scratch copy and confirming
the matching test failed — seven mutations, seven caught, then seventeen of
seventeen for the November 2026 audit fixes, and 22 of 22 in January 2027. Do that again if you
add tests here: one written after the fix proves nothing until it has been
shown to fail without it.

## Destructive paths, and what actually guards them

- **`prune_video` requires the slides, not the bundle.** Taking "a bundle exists" as proof the slides were extracted destroyed a video the moment it arrived: a transcript-only lecture has a bundle *before* it has a recording, and afterwards `process` says "skip (done)" forever because the bundle is there and the video it needed is gone. `is_pruned` already asked the right question and now shares the predicate.
- **The all-blank path must write `slides.json` before returning.** The stale file it used to leave listed frames that no longer existed, which read downstream as "slides extracted" and authorised a prune that took the only remaining copy of a lecture.
- **Blank frames are judged only after OCR has testified.** Local contrast cannot separate a clean desktop (0.14) from a pale line diagram (0.13), so a frame goes for having no text *and* nothing visible — never on the picture alone.
- **Every step that thins slides calls `set_aside`, which moves the frame to `slides/dropped/`.** The `max_slides` cap, the same-text merge and the transition-burst collapse used to unlink. The video is pruned minutes later, so those frames had no other copy; two lectures sit at exactly the 60-slide cap with their videos gone. Text overlap cannot see a diagram change, and the cap drops by position alone.
- **`write_notes` moves the earlier notes to the lecture's `.trash/` before writing.** A second analysis used to replace `notes.md`, which on the claude backend discarded a paid result. The copy must not be named `notes*.md` in the lecture directory, or the viewer lists it as a second set of notes.
- **`export`'s supersede check reads only the frontmatter block, line by line.** Reading the first 800 characters of the whole file killed a user's own hand-written revision note for containing a pasted lecture link and a bullet that began "- transcript". A note is superseded only when its frontmatter shows this exporter wrote it, for this recording.

## Silent-failure paths

The expensive failures here were never crashes. They were success messages.

- **Panopto's folder API answers an unauthenticated caller with an empty list**, and yt-dlp exits 0 having listed nothing. `sync` printed "sync complete" and the weekly autosync would have done nothing, every week, all term, without ever saying so. **Exit 0 with an empty listing is a failure.** Keep it that way.
- **Every path that runs yt-dlp must call `preflight_auth` first.** `cmd_sync` skipped it, so an expired cookie surfaced as a bare exit code. `fetch_url`, behind the viewer's Add button, skipped it too and reported every failure as "usually an expired session", including the macOS 27 block on browser data that no login fixes.
- **On macOS 27 yt-dlp says "could not find chrome cookies database" for two different causes**: a wrong browser name, and the OS refusing to let the process read the browser's folder. `browser_data_blocked` lists the folder to tell them apart (EPERM is the block). The fix is not logging in, and not Full Disk Access either: the app was refused with it granted. It is a per-process switch in Files & Folders, and it only applies to a Python launchd started. `browser_block_advice` names the process to switch on.
- **Run yt-dlp through `stream` in anything the daemon calls.** `subprocess.call` writes past `_Tee`, so the viewer's log showed none of its output while the error said to read the lines above.
- **A daemon job is reused only while it is queued or running, and only for an identical request.** Matching on the URL alone made Write notes return the finished download and write nothing.
- **Slide times can be wrong.** Some recordings deliver a screen video longer than the captions (13 November 2026: 5:42 over). `slide_overrun` detects it and the bundle tells the model. The cause is not confirmed; a real fix needs one of those videos downloaded again.
- **Context budget arithmetic can go negative** when Ollama serves its 2,048 default. `stripped[:budget*3]` with a negative bound returned the *last* 71k characters — nearly the whole lecture pushed into a window a tenth its size, which is the exact silent eviction this code exists to prevent. Slice is clamped, and it refuses outright below `MIN_CONTEXT_BUDGET`.
- **Ask the server what window it serves; don't trust config.** The configured number and the served number were not the same.
- **The DELTA→SUMMARY fallback strips slide text from the pristine bundle**, not from the already-trimmed body. Refitting the trimmed body left the omission note empty, so the model was told nothing was missing while the summary prompt opened with "No slides are available."

## Constants that encode a measurement, not a preference

- **`BLANK_FRAME_CONTRAST = 0.5`** — local contrast against the frame's own blur. The earlier measure (pixel spread on a 48×48 downsample) was *inverted* for the slides most worth keeping: dense small text averages to flat grey, so the denser the slide the blanker it scored. Across 175 slides the three closest to deletion, at 8.21, were the densest present — a LaTeX regression table. Measured now: desktop 0.14, sparsest real slide 1.24. Costs 2 ms a frame against OCR's 266 ms.
- **OCR runs one slide at a time.** Threads were measured on 120 real slides: 1.08x at best, and the text came out different.
- **`MIN_CONTEXT_BUDGET = 2000`** — the floor below which it refuses rather than truncates.
- **`MIN_SLIDE_CHARS_FOR_DELTA = 600`** — below this there isn't enough slide text for a delta to mean anything, and it falls back to summary.
- **`LINKABLE_TS_RE`** is named that because a second module-level `TIMESTAMP_RE` is defined further down for `verify` and silently won. Don't reintroduce the collision.
- **`fit_to_context` drops whole slides, sparsest first** — not the tail of every slide. Trimming tails left 29 headings with their contents gone while the prompt still told the model the slide text was authoritative for every figure. Whole-slide dropping: 20 of 29 survive intact, and 402 lost figures became 266 kept.

## Verification quirks

`verify` checks the notes' figures and quotations against the source, and each of these was a real false positive: read `21 000` as one number, pair quotation marks *before* filtering by length, match quoted words as words rather than substrings, and check curly quotations as well as straight.

## Models and the daemon

Default is `qwen3.8:27b-mlx`, chosen by measurement rather than assumption: against nemotron on the same 80k bundle it was 2.2× faster for 1.9× the notes, with four times the figures cited and none unsupported. It also reads slide images, so `--vision` no longer needs a second model. Note the default answers on the reasoning channel — the notes are kept from there rather than discarded.

`backend: claude` sends each lecture to the Claude API in one streamed request. Its 1M window means `fit_to_context` never trims there, so the slide-dropping rules above only bite on the local backend. A refused reply or one that hits `max_tokens` writes no notes: a truncated note reads as complete.

`serve` runs the viewer's daemon. It once handed the library to every site you visited via a wildcard CORS header; the Chrome extension that needed cross-origin access is gone and so is the header. It answers no cross-origin request now — don't reintroduce one.

No CORS header stops another site reading a reply, not sending a request. `request_refusal` covers that: the Host must be 127.0.0.1 or localhost (a rebound domain is same-origin to the browser), a request labelled cross-site is refused, and a POST must be `application/json` because a text/plain POST skips the preflight. Anything that writes is a POST; export was a GET an image tag could trigger. A notes name from the query goes through `notes_path`, and `parse_panopto` refuses a host that only contains the word panopto.

`build_app.py` runs the daemon as a launchd job (`local.lecturescrape.serve`, plist in the bundle's Resources). As a child of the app, Python was refused Chrome's data even with Full Disk Access on the app; started by launchd it is judged as itself, and the Files & Folders switch for `python3.13` works. Don't move it back under the app. The launcher unloads the job on Quit. The bundle's executable is compiled and signed ad hoc so the app is not `/bin/bash` to macOS; it must spawn the script, not exec it.

## Commit messages

Say what changed in the subject line. Seven of the nine most recent subjects
stage a point instead. "Six copies of one question, disagreeing about the
answer" was a metadata parse consolidated from six call sites into one, and
the subject never says so; "Parse *.info.json in one place instead of six"
does.

Three habits recur. Measured over 2,313 words of this log: 24 em dashes,
11 "rather than" / "instead of" contrasts, and most paragraphs ending on a
short line that restates the paragraph above it ("Two code paths, one
behaviour."). Drop all three and the facts survive unchanged, about 10%
shorter. The `humanizer` plugin runs the full pass if you want it.

The existing history stays as written. Ten commit hashes are cited in test
docstrings, in this file and in the README, so rebasing to fix prose would
invalidate every citation and need a force-push over main. The prose is not
worth that; the citations are what make the tests legible.
