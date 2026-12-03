# Architecture notes

The backend is split by responsibility so the transcription pipeline can evolve without turning one file into a bottleneck.

## Module responsibilities

- `audio.py` handles upload persistence and ffmpeg conversion only.
- `midi.py` handles Basic Pitch inference and MIDI parsing only.
- `processing.py` handles musical cleanup pipelines.
- `power_chords.py` contains grouped-onset and power-chord heuristics.
- `guitar.py` contains tunings and playable string/fret positions.
- `positioning.py` chooses guitar positions from cleaned notes.
- `renderer.py` converts `TabNote` objects into ASCII tab.
- `transcribe.py` orchestrates the full pipeline.
- `main.py` exposes FastAPI endpoints and validates request parameters.

## Why low-riff mode is separate

Distorted rhythm guitar behaves differently from clean lead guitar. A model may detect upper harmonics, octaves, and noisy partials. Keeping that logic in a separate mode prevents over-filtering lead lines while improving palm-muted riffs and power chords.

## Good next extension points

- Add `quantize.py` for BPM-aware timing.
- Add `evaluation.py` for comparing generated tabs with reference txt files.
- Add `profiles.py` for user-tunable presets.
- Add `exports/` for MusicXML, Guitar Pro, PDF, or MIDI exports.
