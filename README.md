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

---

Built with ❤️ using React Router.
