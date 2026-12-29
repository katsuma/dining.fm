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

Your application will be available at `http://localhost:5173`.

## Building for Production

Create a production build:

```bash
npm run build
```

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

---

Built with ❤️ using React Router.
