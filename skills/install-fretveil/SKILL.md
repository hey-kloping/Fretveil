---
name: install-fretveil
description: Install Fretveil on a local computer, check the solo or band transcription pipeline, and open the browser studio. Use when someone asks to set up or verify Fretveil.
---

# Install Fretveil

Run on the computer that will play the music. Use the user's language for progress and handoff. Default to the full band and solo edition. Use the lighter solo edition when requested.

## Get a working copy

- If the user supplied a Fretveil checkout or extracted release, work in the folder containing `deploy.py`. Keep existing projects and local edits. For an already installed copy, try `check` and start it if healthy.
- Otherwise download [Fretveil.zip](https://github.com/hey-kloping/Fretveil/releases/latest/download/Fretveil.zip) and [SHA256SUMS](https://github.com/hey-kloping/Fretveil/releases/latest/download/SHA256SUMS) from the same release. Compare the ZIP's SHA-256 with its exact entry before extracting. If they differ, stop and report the mismatch. Extract into a new, writable, persistent user folder and locate `Fretveil/deploy.py`. The skill directory alone does not contain the app.
- Keep `projects/` intact. Use a separate folder for a new installation if the destination already contains another copy.

## Prepare the runtime

Check for 64-bit Python 3.12, Node.js 22 or newer, npm, FFmpeg 8 with libx264, AAC and showfreqs, ffprobe and curl. Use an existing compatible toolchain or prepare missing dependencies in an isolated environment. Fretveil can transcribe and export without Guitar Pro or API keys.

If Conda is available, one option is `conda create -n fretveil -c conda-forge python=3.12 nodejs=22 ffmpeg=8 curl`. Use a fresh environment name if needed. Activate it before installation and each launch. The installer creates its own project-local `.venv`.

## Install and verify

From the folder containing `deploy.py`, run the following commands in order. On Windows replace `python3.12` with `py -3.12`. In an activated Python 3.12 environment use `python`.

```sh
python3.12 deploy.py install
python3.12 deploy.py start --port 0
```

1. Wait for the installer to finish. It verifies models and uses synthetic audio to check transcription, GP, GP5, MP4, CSV, Jianpu PDF and stereo MIDI playback. Look for `Instrument playback OK`. GeneralUser GS is a 31 MB optional download. Sonivox is a working offline fallback. Mention which bank was verified. The full install must print `Fretveil OK (band + solo)`. For solo, append `--solo` to `install` or `check` only and expect `Fretveil OK (solo)`.
2. If a required download fails, identify which dependency failed, check connectivity and rerun the installer after correcting the cause. Reuse the same folder. For a slow Python package mirror, use a trusted package index for this session or install the matching wheel into the new project’s `.venv` after verifying its SHA-256 against the upstream release. Rerun `deploy.py install` to check dependencies and models. If only band dependencies remain unavailable, offer the solo fallback and explain that it omits band separation. Keep checksum and TLS checks enabled.
3. Keep the server running on loopback. Open the printed local address in a browser on that computer. Check that the demo loads. For a headless check, request `/api/studio` on the printed address, verify `app` is `Fretveil`, check for a project with ID `demo`, and confirm `bandAvailable` is true for the full edition. Check that `/api/projects/demo/score.gp`, `/api/projects/demo/score/all.mid` and `/api/projects/demo/practice.mp4` return nonempty files. Use only the bundled demo.
4. Give the user the working address, installation folder, installed edition, checks actually completed, and exact restart and stop instructions. Include any environment activation step. Stop a foreground server with Ctrl+C. If a persistent process or browser is unavailable, describe what remains to open locally.
