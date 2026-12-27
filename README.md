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

## Rebuilding a summary without Gemini

`scripts/rebuild-summary <episode>` sends the published mp3 to Gemini. With `--local` it works from the raw microphone tracks instead, and no audio leaves the Mac:

1. The tracks are transcribed with Whisper, or read from the cache that `scripts/autocut` left behind.
2. The published mp3 is aligned to the tracks, so that only what survived the edit is kept, in the order of the episode.
3. The louder microphone tells who is speaking.
4. Claude corrects names (as a list of replacements, never by rewriting the transcript) and writes the summary, topics and `embedding_text`, using the published description from the RSS feed and `KNOWN_TERMS` as references. Each is a separate question, so one that fails does not cost the others.

```sh
export MP3_DIR=... OUT_DIR=... AUTOCUT_DIR=...

scripts/rebuild-summary 203 --local --dry-run  # writes $OUT_DIR/203_local.json and .txt, no database access
scripts/rebuild-summary 203 --local            # also updates the summary in the database
scripts/embed-episode 203 --local              # embeds the embedding_text of 203_local.json
```

It needs the Logic Pro project of the episode; use the default for older episodes without one. Add `--take N` when the project has several takes. The requirements and the tests are those of `scripts/autocut`.

---

Built with ❤️ using React Router.
