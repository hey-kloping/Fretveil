<h1 align="center"><img src="static/mark.svg" width="36" alt=""> Fretveil</h1>

<p align="center"><strong>Turn a performance into a Guitar Pro score you can play along with and edit.</strong><br>
Drop in audio or video, listen to individual parts, fix a note and export a practice video with a live fretboard.</p>

<p align="center">
  <a href="README.md">简体中文</a> · <b>English</b>　│　
  <a href="https://github.com/YangLiu14/Fretveil/releases/latest/download/Fretveil.zip"><b>Download Fretveil</b></a> ·
  <a href="https://github.com/YangLiu14/Fretveil/releases/latest/download/Amber-Room.gp">Sample score</a> ·
  <a href="https://github.com/YangLiu14/Fretveil/releases/latest/download/Amber-Room.mp4">24-second practice video</a>
</p>

![Guitar footage, fret positions, chord changes and tab move together, with H marking hammer-ons](media/follow-the-tab.gif)

## Hear the second guitar

“Amber Room” starts as a single stereo recording. Turn on **Solo** and switch between two guitars, bass, drums and keys to hear what each player does in the same bar.

![Switching between five parts reveals guitar and bass tab, drum hits and a piano roll](media/solo-the-band.gif)

## Jump to a chord. Fix a note.

Click a chord to find it in the recording. Press <kbd>L</kbd> to loop the bar. In **Edit tab**, pick a note to adjust the string, fret, duration, hammer-on or bend. Save a copy to keep the original.

<p align="center">
  <img src="media/chord-chart.png" width="49%" alt="Chord progression with timestamps and bar numbers">
  <img src="media/edit-note.png" width="49%" alt="Edit the string, fret, hammer-on and hold length">
</p>

**Export**　Guitar Pro 8 scores and parts (`.gp`) · `.gp5` · 1080p practice video · WAV stems · chord and note CSVs

## Run locally

Install **64-bit Python 3.12, Node.js 22, npm, FFmpeg 8, ffprobe and curl**. [Download and unzip Fretveil](https://github.com/YangLiu14/Fretveil/releases/latest/download/Fretveil.zip), then run these commands in the folder containing `deploy.py`.

```sh
python3.12 deploy.py install
python3.12 deploy.py start
```

On Windows, replace `python3.12` with `py -3.12`. After the installer prints `Fretveil OK`, open the local address printed by the server. The first install needs internet access. After that, you can work offline. Recordings and scores stay on your computer. No API key required.

<details>
<summary><b>Solo install, environment setup and troubleshooting</b></summary>

- For solo guitar, use `python3.12 deploy.py install --solo` as the first command to skip PyTorch and the band model. Rerun the full install to enable band mode later.
- With Conda, run `conda create -n fretveil -c conda-forge python=3.12 nodejs=22 ffmpeg=8 curl` and `conda activate fretveil`, then use `python` in the commands above. FFmpeg needs libx264, AAC and showfreqs.
- The installer sets up `.venv` and runs a self-test with a synthetic arpeggio. Next time, run only `start`. Add `--port 0` for a free port. Press <kbd>Ctrl</kbd> + <kbd>C</kbd> to stop. Back up `projects/` to keep your work.
- Tested on Apple Silicon Mac. Windows x64 and Linux x86-64 have yet to be tested on hardware. Guitar Pro 8 is optional for transcription and can open the exported scores.

</details>

<details>
<summary><b>Transcription limits and credits</b></summary>

Use local recordings up to 4 GB and analyze up to 20 minutes at a time. If the neck is out of view, Fretveil can infer fingering from audio. Guitars that overlap in the stereo mix may share a single tab. Check fingerings, techniques and chords against the recording. This version transcribes instrumental parts.

Powered by [Basic Pitch](models/BASIC-PITCH.md) for note detection, [Demucs](models/demucs/README.md) for separation, and [PyGuitarPro](https://github.com/Perlence/PyGuitarPro) and [alphaTab](https://github.com/CoderLine/alphaTab) for Guitar Pro export. The guitar footage is a cropped Carvin excerpt from [MagCIL](https://github.com/magcil/guitar_style_dataset) shown inside Fretveil under the [MIT license](media/MagCIL-LICENSE). “Amber Room” is an original instrumental written for Fretveil.

</details>
