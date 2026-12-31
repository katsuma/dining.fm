# dining.fm

https://dining.fm/

## Getting Started

### Installation

Install the dependencies:

```bash
npm install
```

### Development

Start the development server with HMR:

```bash
npm run dev
```

Your application will be available at `http://localhost:5173`. It reads
episodes from `data/episodes.json` when that file exists (it is left by
`scripts/release`), otherwise from the committed sample
`data/sample-episodes.json`. Neither needs the database.

## How the site is built

Every page that shows episodes (home, episode list, episode detail, sp
pages, `sitemap.xml`) is prerendered at build time from an episode
snapshot, a JSON file. Neither the build nor the deployed site reads the
database, so Neon only wakes for a release and while episodes are being
registered. Paths that were not prerendered (unknown episode ids, etc.) get
a 404 from the server function.

| Build | Snapshot |
|---|---|
| Production (`scripts/release`) | `data/episodes.next.json`, made from the database by the release (not in git) |
| Vercel Preview, CI, fresh clone | `data/sample-episodes.json`, a few published episodes (in git) |
| Local `npm run build` / `npm run dev` | `data/episodes.json` if present, else the sample |

A production build without a full snapshot fails (`VERCEL_ENV=production`
and no `DININGFM_SNAPSHOT`), and `vercel.json` turns off Git deployments of
`main`. **Merging to `main` does not deploy.**

To refresh the sample (for example when Preview should show newer
episodes), with a full `data/episodes.json` in place:

```bash
scripts/snapshot sample
```

and commit `data/sample-episodes.json`. It contains only what the site
shows (no embeddings or transcripts).

### Related episodes

`scripts/related.ts` chooses them when the snapshot is made, in this order:

1. Episodes whose `https://dining.fm/episodes/<id>` URL is in the
   description, in the order written. All of them are shown.
2. Episodes that link to this one in the same way, except round-ups that
   link to more than 5 episodes.
3. The most similar episodes, by embedding and by the words of the title
   and description, if they are similar enough.

2 and 3 fill the list up to 5. An episode with nothing similar to it shows
fewer, or no related episodes at all. To make an episode appear for sure,
put its URL in the description.

## Releasing

Production changes only when `scripts/release` is run on this machine:
new episodes and merged code alike.

```bash
git switch main && git pull
scripts/release --dry-run   # steps 1-4 only, nothing is uploaded
scripts/release
```

It stops at the first problem. Nothing reaches https://dining.fm before
step 6:

1. The checkout must be exactly `origin/main`, with no uncommitted changes
   or untracked files (`.claude/settings.local.json` and `.claude/worktrees/`
   are ignored).
2. One database query reads every episode into `data/episodes.next.json`,
   and the [related episodes](#related-episodes) are chosen. It stops if
   the snapshot is invalid, has fewer episodes than the last release, lost
   an episode, or lacks the newest episode of the RSS feed (run
   `scripts/import-feed` and the embedding scripts first).
3. `vercel build --prod` builds from that snapshot. The output is checked:
   every episode page is there, images go through `/_vercel/image`, the
   `images` settings are in `.vercel/output/config.json`, no native modules,
   and no value from `.env` or `.vercel/.env.production.local` appears in
   anything that would be uploaded. A `/release.json` with a unique id is
   added to the build.
4. It prints the episode count, the newest episode and the difference from
   the last release, and asks you to type `release`.
5. `vercel deploy --prebuilt --prod --skip-domain` uploads the build as a
   production deployment that is **not** on dining.fm yet. Its own URL is
   checked: `/release.json` has this release's id; `/`, the newest episode,
   `/episodes/page/2` and `/sitemap.xml` are there; an optimized image comes
   back as `image/webp`; and the function answers `/feed` with a 302 and an
   unknown episode with a 404. If anything fails, it stops without
   promoting. If the URL asks for a Vercel login (Deployment Protection),
   it stops and says how to go on.
6. `vercel promote <url>` moves dining.fm to that deployment, and the same
   checks run on https://dining.fm. The snapshot becomes
   `data/episodes.json`, the base for the next release.

`scripts/release --staged-only` runs steps 1-5 and never promotes:
dining.fm and `data/episodes.json` stay as they are. Use it to try a
build, for example from a pull request branch with `--skip-git-check`
(allowed only with `--dry-run` or `--staged-only`). The staged deployment
is listed under Deployments and can be left there.

Requires Node 24+ and `POSTGRES_URL` in `.env`. One-time setup of the
Vercel CLI in this checkout:

```bash
npx vercel@68 login
npx vercel@68 link --yes --scope katsuma-projects --project dining-fm </dev/null
```

Run `link` on `main` after this change was merged, or on any branch whose
`.gitignore` lists `.vercel`. The `</dev/null` matters: when its input is
a terminal, `vercel link` also writes the development environment variables
to `.env.local` and edits `.gitignore`, and an edited `.gitignore` stops
`scripts/release` at step 1.

The release runs `vercel pull --environment=production` itself, which
keeps the project settings in `.vercel/` (ignored by git).

## Rolling back

On the Hobby plan only the previous production deployment can be restored.

- Dashboard: dining-fm → Overview → the Production Deployment card →
  **Instant Rollback** → pick the deployment → **Continue** → **Confirm
  Rollback**. Or Deployments → ⋮ on a production deployment → **Instant
  Rollback**.
- CLI: `npx vercel@68 rollback` (or `npx vercel@68 rollback <deployment-url>`).

After a rollback, Vercel stops assigning new production deployments to
the domain automatically. `scripts/release` does not rely on that: it
always promotes explicitly, which also turns automatic assignment back
on. So once the problem is fixed, just run `scripts/release` again.

## Styling

This template comes with [Tailwind CSS](https://tailwindcss.com/) already configured for a simple default starting experience. You can use whatever CSS framework you prefer.

## Rough-cutting a recording

`scripts/autocut <episode>` turns the two raw microphone tracks of a Logic Pro project into an FCPXML with the sound check at the head, long pauses, fillers and false starts already cut out. Import it in Logic Pro and finish by hand; regions reference the untouched raw files, so any edge can be dragged back out, including the very first one. If the talk opens with an introduction, it is kept, and an `opening-alternative` row in the .csv gives the time where the topic itself starts.

```sh
export MP3_DIR=...      # holds <episode>.logicx and <episode>.mp3 (read only)
export AUTOCUT_DIR=...  # receives <episode>-autocut.fcpxml, .csv (list of cuts) and caches

scripts/autocut 203
scripts/autocut 203 --gentle       # fewer, safer cuts and longer pauses
scripts/autocut 203 --pauses-only  # no transcription, no Claude
scripts/autocut 203 --evaluate     # also compare with the published mp3
```

Requires an Apple Silicon Mac, [uv](https://docs.astral.sh/uv/), ffmpeg and the `claude` CLI. Audio is transcribed locally; only transcript text is sent to Claude. Results contain conversation text, so keep `AUTOCUT_DIR` outside this repository.

Tests: `uv run --python 3.12 --with pytest --with numpy pytest tests/autocut`

## Watching a long run

`scripts/autocut`, the local method of `scripts/rebuild-summary`, and `scripts/video-rough-cut` take minutes. They tell on stderr which step they are at:

```
[1/7] 音量の測定: 6.6秒
[2/7] 文字起こし 38% (16:01/41:43) 4分01秒経過
```

On a terminal the last line is updated in place; in a log a line is added once a minute at most. A percentage appears only where it is measured: seconds of audio transcribed, questions answered, seconds of video written. Other parts show the time that has passed, and the time left is never guessed. Steps that found their result in a cache say `キャッシュを使用`; a step that turns out not to be needed is skipped.

The same is written to a file per run, so it can be seen from anywhere else on the Mac:

```sh
scripts/progress         # what is running, and the last five runs that ended
scripts/progress 203     # of one episode
scripts/progress --json  # the same for programs
```

| `state` | |
|---|---|
| `running` 実行中 | |
| `silent` 応答なし | the process is there but has not updated its file for a minute; it does so every five seconds |
| `done` 完了 | |
| `failed` 失敗 | `reason` tells why |
| `interrupted` 中断 | Ctrl-C, `kill`, or the terminal was closed |
| `stopped` 停止 | the process is gone without having said so (`kill -9`, a crash, a restart), or has been silent for ten minutes |

The files are in `~/.local/state/dining.fm/progress` (`PROGRESS_DIR` in the environment, not in `.env`, changes that) and are deleted after 30 days. They contain no conversation text and no settings, so the reason of a failure may only name the kind of error; the terminal shows all of it. Read them through `scripts/progress`: `silent` and `stopped` are worked out when reading.

To report from a new step, see `scripts/lib/progress.py`. Tests: `uv run --python 3.12 --with pytest --with numpy --with pillow pytest tests/progress` (also needs Ruby).

## Rebuilding a summary

`scripts/rebuild-summary <episode>` writes the summary, topics, `embedding_text` and transcript of an episode to `OUT_DIR`, and updates the summary in the database unless `--dry-run` is given. There are two methods, and the script prints which one it uses and why:

| | Local | Gemini |
|---|---|---|
| Used when | there is a recording: `$MP3_DIR/<episode>.logicx` exists | there is none |
| Always with | `--local` | `--gemini` |
| Audio | stays on the Mac | the published mp3 is uploaded |
| Needs | `MP3_DIR`, `OUT_DIR`, `AUTOCUT_DIR` | `MP3_DIR`, `OUT_DIR`, `GEMINI_API_KEY`, the database (also for `--dry-run`) |
| Writes | `<episode>_local.json`, `.txt` | `<episode>_gemini.json`, `.txt`, `_gemini_raw.txt` |

The script never falls back to Gemini when a recording is there but cannot be used. It stops with an error if `AUTOCUT_DIR` is not set, if the project has no raw tracks, if it has several takes and no `--take N`, or if any step fails. Pass `--gemini` to upload the mp3 after all. All settings can be in the environment or in `.env`.

```sh
scripts/rebuild-summary 203 --dry-run  # local, no database access
scripts/rebuild-summary 203            # also updates the summary in the database
scripts/embed-episode 203              # embeds the embedding_text of 203_local.json, or of 203_gemini.json if there is none
scripts/embed-episode 203 --gemini     # embeds that of 203_gemini.json
```

The local method:

1. The two raw microphone tracks are transcribed with Whisper, or read from the cache that `scripts/autocut` left behind.
2. The published mp3 is aligned to the tracks, so that only what survived the edit is kept, in the order of the episode.
3. The louder microphone tells who is speaking.
4. Claude corrects names (as a list of replacements, never by rewriting the transcript) and writes the summary, topics and keywords, using the published description from the RSS feed and `KNOWN_TERMS` as references. Each is a separate question, so one that fails does not cost the others.

It warns, at the end of the run and under `warnings` in the .json, when conversation may be missing:

- One track is shorter than the other. Its end is treated as silence, so the other speaker is still transcribed.
- Parts of the published mp3 are not found in the raw tracks, beyond the usual theme, closing music and jingles. This happens when something was recorded elsewhere, or is heard more than 60 seconds later in the episode than in the recording, which the alignment does not search for. The times are given, so that you can listen to them.

The requirements are those of `scripts/autocut`. Tests: those of `scripts/autocut`, and `ruby tests/summary_method_test.rb`.

## Rough-cutting the video version

`scripts/video-rough-cut make <episode>` puts the finished audio, the background illustration, photos, videos, captions and chapter names of an episode on a timeline for Final Cut Pro. Import the `.fcpxml` and finish by hand: every item is connected to the audio on its own, so it can be moved or deleted without affecting the others.

```sh
# In the environment or in .env
MP3_DIR=...           # holds <episode>.mp3 and <episode>.logicx (read only)
AUTOCUT_DIR=...       # the transcript, shared with scripts/autocut; made if it is not there yet
VIDEO_MEDIA_DIR=...   # holds the photos and videos in <episode>/ (read only)
VIDEO_BACKGROUND=...  # background illustration, 16:9
VIDEO_OUT_DIR=...     # receives <episode>/ with the results and caches
OUT_DIR=...           # optional: <episode>_local.json of scripts/rebuild-summary corrects misheard names

scripts/video-rough-cut template 203          # describes every photo and video, and drafts the spec
scripts/video-rough-cut make 203              # the whole episode
scripts/video-rough-cut make 203 --only-spec  # nothing but what the spec asks for
scripts/video-rough-cut make 203 --end 600    # the first ten minutes
```

`--media`, `--background`, `--out` and `--summary` override the settings for one episode. Chapters come from the description in the RSS feed; for an episode that is not published yet, pass a text file with lines like `01:34 title` as `--description`. Add `--take N` when the project has several takes. Earlier results are never overwritten: without `--name`, the next free number is added.

`make` writes `<episode> 粗編集.fcpxml`, an `.mp4` preview, a `.json` with the placement (edit it and run `build` to render it again) and `確認.txt`, which lists what to check, what was placed when and why, and what was left out.

### The spec

Put `動画の指定.txt` among the photos and videos of the episode to decide things yourself. `template` drafts it with a description of every file; all of it is optional.

```
指定以外: 自動          (なし: only what is written here)

[使いたい素材]
0036 2-8秒 @ 9:34-9:40           part of a file name is enough if it is unique; 2-8秒 is the part of the video
IMG_0001 @ 会話に出る言葉 / 4秒    a scene is a time or words that are said
IMG_0002 @ 駅から / 2回目          the second time they are said
0040 @ テーマ曲                   over the opening theme; テーマ曲 3 is its third shot

[出したい字幕]
駅から3分 @ 駅から

[素材メモ]
0040 = what it really shows
```

What is written there always wins. Whatever cannot be placed as written (an unknown file, words that are not said or are said several times, overlaps) is listed in `確認.txt`.

### Photos

Photos can go in as they come from a phone or a browser, whatever their names. They are shown upright, following the orientation noted in the file. WebP and AVIF, also when they are called `.jpg`, are converted to PNG in `変換した写真/` next to the results, since Final Cut Pro may not read them; transparent parts become white. Keep that folder: the `.fcpxml` links to it. The photos themselves are never changed.

### How the rest is filled in

- The transcript is aligned to the published mp3 as for the summary, so words have their time in the episode.
- Claude describes the photos and videos from shrunken stills, and decides from text which of them belongs to which words and which captions to show. No audio and no original photo or video leaves the Mac. Answers are cached, so the same input gives the same result.
- What Claude gives no description of is listed in `確認.txt` and only shown where the spec puts it.
- Shots over the opening theme change on its beats. Each place and each kind of scene (street, shop front, meal, ...) appears once if there is enough material; if one has to come back, another kind goes in between.
- Parts of videos where the face of anyone but the hosts is large are not used, as far as Claude can tell from two stills per second. Check before publishing.

### Moving mouths

The background is a silent video of the illustration in which the mouth of whoever speaks moves. The confetti around the people floats slowly up and down all the time, each piece at its own pace; everything else stands still. It lies next to the results as `<episode> 背景 口の動き <key>.mp4`, and is used again as long as the audio and the illustration stay the same. Keep it: the `.fcpxml` links to it. For 36 minutes it takes about four minutes to make and 225 MB. When you cut or move the audio in Final Cut Pro, cut the background along with it, or the mouths no longer fit.

Who speaks is told from the level of the two raw tracks, aligned to the published mp3. Whoever is silent keeps the mouth of the illustration, which is open. While speaking, it changes between that one and two drawn ones, half open and closed.

`--still-background` shows the plain illustration instead, with nothing moving. So does, with a warning, an episode where the two voices cannot be told apart, or an illustration whose mouths are not known. The same goes for `build` without the raw tracks; `make` needs them in any case.

The values that fit one illustration only are in `scripts/lib/talking/mouths.json`, under the fingerprint of its pixels; the illustration itself is not in this repository. To add another one, run `video-rough-cut` with it, copy the fingerprint from the warning, and add an entry (all positions and widths in pixels of the illustration):

- `mouths`: the first is of the first speaker in `scripts/lib/autocut/tracks.py`, the second of the other. `upper` and `lower` are points along the middle of the outline of the open mouth, both from its left corner to its right; `smile` is how far a closed mouth sags between the corners.
- `line`, `inner_line`: width of the pen for the closed and for the half open mouth. `half`: how far the latter is open, where 1 is the mouth of the illustration.
- `floating`: one pixel of each loose thing that floats. They have to lie on pure white and touch nothing else; how far each may go without touching anything is worked out. Without this, or if one of them is not a separate thing, only the mouths move.
- `skin`, `inside`: colors around and inside the mouth. The skin around the mouth has to be a plain color.

### What it needs

It keeps going, with a warning, if there is no theme, no steady beat, no spec, no description or hardly any material. It needs the raw tracks of the episode, so episodes without a Logic Pro project are not supported. Photos must be HEIC, JPEG, PNG, WebP or AVIF and videos MP4 or MOV; others, and files that cannot be read, are listed and left out. Only 1080p videos at 29.97 frames per second have been tried in Final Cut Pro.

The requirements are those of `scripts/autocut`. Results contain conversation text and local paths, so keep `VIDEO_OUT_DIR` outside this repository.

Tests: `uv run --python 3.12 --with pytest --with numpy --with pillow pytest tests/videocut tests/talking`

---

Built with ❤️ using React Router.
