<h1 align="center"><img src="static/mark.svg" width="36" alt=""> Fretveil</h1>

<p align="center"><strong>Turn a performance into a Guitar Pro score you can play along with and edit.</strong><br>
Drop in a recording or paste a YouTube or Bilibili link. Solo a part, edit notes and follow the live fretboard.</p>

<p align="center">
  <a href="README.md">简体中文</a> · <b>English</b>　│　
  <a href="https://github.com/YangLiu14/Fretveil/releases/latest/download/Fretveil.zip"><b>Download Fretveil</b></a> ·
  <a href="https://github.com/YangLiu14/Fretveil/releases/latest/download/Band-Example.gp">Sample score</a> ·
  <a href="https://github.com/YangLiu14/Fretveil/releases/latest/download/Band-Example.mp4">24-second practice video</a>
</p>

![A live electric guitar solo at half speed with synchronized fret positions, bends, releases and vibrato](media/live-bends.gif)

## From link to playback

1. Paste a link with <kbd>⌘</kbd> / <kbd>Ctrl</kbd> + <kbd>V</kbd> or drop in a local video or audio file.
2. Choose **Solo guitar** or **Band**. To focus on a solo, set **Start** and **End**.
3. Click **Download & transcribe** or **Transcribe recording** for a file. **Play when ready** is on by default.

## Hear the second guitar

One stereo recording, five instrumental parts. Turn on **Solo** and switch between two guitars, bass, drums and keys to hear what each player does in the same bar.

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

On Windows, replace `python3.12` with `py -3.12`. After the installer prints `Fretveil OK`, open the local address printed by the server. Installation and link imports need internet access. Local files work offline. Recordings and scores stay on your computer. No API key required.

<details>
<summary><b>Solo install, environment setup and troubleshooting</b></summary>

- Upgrading from an earlier version? Keep your `projects/` folder and rerun the installer after updating the code to add the link importer.
- For solo guitar, use `python3.12 deploy.py install --solo` as the first command to skip PyTorch and the band model. Rerun the full install to enable band mode later.
- With Conda, run `conda create -n fretveil -c conda-forge python=3.12 nodejs=22 ffmpeg=8 curl` and `conda activate fretveil`, then use `python` in the commands above. FFmpeg needs libx264, AAC and showfreqs.
- The installer sets up `.venv` and runs a self-test with a synthetic arpeggio. Next time, run only `start`. Add `--port 0` for a free port. Press <kbd>Ctrl</kbd> + <kbd>C</kbd> to stop. Back up `projects/` to keep your work.
- Tested on Apple Silicon Mac. Windows x64 and Linux x86-64 have yet to be tested on hardware. Guitar Pro 8 is optional for transcription and can open the exported scores.

</details>

<details>
<summary><b>Transcription limits and credits</b></summary>

Import YouTube, Bilibili (including b23.tv and individual parts), Vimeo and SoundCloud tracks via [yt-dlp](https://github.com/yt-dlp/yt-dlp), or use a direct HTTPS media link. Use public recordings you have permission to download. If a site requires sign-in, restricts your region or blocks a request, try a local file.

Files can be up to 4 GB. Analyze up to 20 minutes at a time. If the neck is out of view, Fretveil can infer fingering from audio. Guitars that overlap in the stereo mix may share a single tab. Check fingerings, techniques and chords against the recording. This version transcribes instrumental parts.

Powered by [Basic Pitch](models/BASIC-PITCH.md) for note detection, [Demucs](models/demucs/README.md) for separation, and [PyGuitarPro](https://github.com/Perlence/PyGuitarPro) and [alphaTab](https://github.com/CoderLine/alphaTab) for Guitar Pro export. The first GIF shows a manually reviewed live performance. The five-part demo and the sample downloads use an original instrumental recording.

</details>
