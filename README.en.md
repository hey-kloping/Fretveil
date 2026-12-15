<h1 align="center"><img src="static/mark.svg" width="36" alt=""> Fretveil</h1>

<p align="center"><strong>Turn a performance into a score you can hear, edit and play along with.</strong></p>

<p align="center">
  <a href="README.md">简体中文</a> · <b>English</b>　│　
  <a href="https://github.com/hey-kloping/Fretveil/releases/latest/download/Fretveil.zip"><b>Download Fretveil</b></a> ·
  <a href="https://github.com/hey-kloping/Fretveil/releases/latest/download/Band-Example.gp">Sample score</a> ·
  <a href="https://github.com/hey-kloping/Fretveil/releases/latest/download/Band-Example.mp4">24-second practice video</a>
  &nbsp; <a href="https://ifdian.net/a/heykloping"><img src="media/support/afdian.svg" align="center" width="132" alt="Support Fretveil on Afdian"></a>
</p>

**Fretveil transcribes music on your computer and helps you practice it.** Drop in audio or video, or paste a YouTube or Bilibili link. Get tab for a guitar solo, or separate a live band recording into guitar, bass, drums and keys with a score for each part and a chord chart for the song.

Follow the recording, fretboard and score in sync, or open a **MIDI** file directly. Edit notes by ear and export **Guitar Pro 8, MusicXML, MIDI, full scores, parts and Jianpu PDFs**. Recording projects also produce a **1080p practice video**.

![A live guitar solo at half speed with synchronized fret positions, bends, releases and vibrato](media/live-bends.gif)

## Install and launch

**Ask your agent to install it**　Copy this prompt into an agent that can run commands on your computer. It uses the [installation skill](skills/install-fretveil/SKILL.md).

```text
Use skills/install-fretveil/SKILL.md in https://github.com/hey-kloping/Fretveil
to install the full edition locally, run the self-test and open the app when it passes.
```

**Requirements**　64-bit Python 3.12, Node.js 22 or later, npm, FFmpeg 8, ffprobe and curl. Tested on Apple Silicon Macs. No API key or Guitar Pro installation required.

<details>
<summary><b>Manual setup · Solo edition · Upgrades</b></summary>

[Download and unzip Fretveil](https://github.com/hey-kloping/Fretveil/releases/latest/download/Fretveil.zip), then run these commands in the folder containing `deploy.py`. On Windows, replace `python3.12` with `py -3.12`.

```sh
python3.12 deploy.py install
python3.12 deploy.py start
```

The installer prints `Fretveil OK` after the self-test. Open the local address printed by the server. Next time, run only the second command. Add `--port 0` if the port is busy. Press <kbd>Ctrl</kbd> + <kbd>C</kbd> to stop.

- **Solo guitar only**　Run `python3.12 deploy.py install --solo` as the first command to skip PyTorch and the band model. Rerun the full install to enable band mode later.
- **Conda setup**　Run `conda create -n fretveil -c conda-forge python=3.12 nodejs=22 ffmpeg=8 curl` and `conda activate fretveil`, then use `python` in the commands above. FFmpeg needs libx264, AAC and showfreqs.
- **Upgrades and backups**　Keep `projects/` and rerun the installer after updating the code. Installation and link imports need internet access. Local recordings work offline.

</details>

**First session**　Drop in a file or paste a link. Choose **Solo guitar** or **Band**. To work on just one passage, set **Start** and **End**. Click **Download & transcribe** or **Transcribe recording**. Playback starts automatically by default.

## Hear a part. Learn a phrase.

<table>
  <tr>
    <td colspan="2" valign="top">
      <strong>Fix a note as soon as you hear it</strong>
      <p>Open <b>Score editor</b> and select a note on the staff, tab or Jianpu. Drag its block to change pitch or timing. Pull the right edge to resize it. Switch between <b>Original / Score / Solo</b> to compare the recording, synthesized arrangement and current part. <a href="https://github.com/hey-kloping/Fretveil/releases/latest/download/Studio-Example.mid">Try the five-part MIDI example</a></p>
      <p><b>Choose a sound for each part.</b> Use <b>Part sound</b> to try electric piano, or pair a steel-string guitar with a clean electric. <a href="https://github.com/hey-kloping/Fretveil/releases/latest/download/Instrument-Preview.mp3">Hear the 12-second mix</a> · <a href="https://github.com/hey-kloping/Fretveil/releases/latest/download/Instrument-Preview.mid">Try the same MIDI</a></p>
      <img src="media/score-editor.png" width="100%" alt="E4 selected on the staff and piano roll with its duration and velocity in the inspector">
      <p>Box-select a phrase to copy, transpose or quantize. Drafts save locally. Choose <b>Save version</b> to keep all parts together before using <b>Export</b>. Revisit earlier takes in <b>Versions</b>.</p>
    </td>
  </tr>
  <tr>
    <td colspan="2" valign="top">
      <strong>Hear the second guitar</strong>
      <p>Turn on <b>Solo</b> and switch parts without losing your place. Hear how the two guitars fit together, then listen to the bass, drums or keys.</p>
      <p>Switch between <b>鼓谱</b> (drum notation) and <b>Grid</b>. Stems point up for hands and down for feet. <b>Export → Drum sheet</b> saves a five-line drum part with a key as a PDF.</p>
      <img src="media/solo-the-band.gif" width="100%" alt="Switching between five parts reveals guitar and bass tab, drum hits and a piano roll">
    </td>
  </tr>
  <tr>
    <td colspan="2" valign="top">
      <strong>Switch to numbered notation</strong>
      <p>Select guitar, bass or keys and click <b>简谱</b> to follow the numbers in sync. Set the key of 1 manually or use the estimated key. The audio stays at its original pitch. <a href="https://github.com/hey-kloping/Fretveil/releases/latest/download/Jianpu-Example.pdf">Download a sample Jianpu PDF</a></p>
      <img src="media/jianpu.png" width="100%" alt="Numbered guitar notation with key, chords, octave dots and current beat">
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="media/chord-chart.png" width="100%" alt="Chord changes with timestamps and bar numbers"><br>
      <strong>Jump to a chord</strong>
      <p>Click a chord to hear it in the recording. Press <kbd>L</kbd> to loop that bar until the change feels natural.</p>
    </td>
    <td width="50%" valign="top">
      <img src="media/bend-list.png" width="100%" alt="Bend intervals, releases and vibrato with each note’s string and fret"><br>
      <strong>Half step or whole step?</strong>
      <p>Choose a bend in Techniques and slow it down. Follow the arrows to bend, hold and release.</p>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="media/neck-position.png" width="100%" alt="Rearranging bars 12 through 16 around the seventh fret"><br>
      <strong>Shift a phrase</strong>
      <p>Set the target for bars 12–16 to fret 7. Keep the same pitches and try a new fingering.</p>
    </td>
    <td width="50%" valign="top">
      <img src="media/edit-note.png" width="100%" alt="Editing a note’s string, fret, duration and hammer-on marking"><br>
      <strong>Edit one note</strong>
      <p>Click a number in <b>Edit tab</b> to change the fingering, duration or technique. Save a copy to keep the original.</p>
    </td>
  </tr>
</table>

## Still in development

Treat the score as an **editable first draft**. Check these details against the recording.

- **Separation**　Guitars that overlap in the stereo mix can bleed into each other or share a single part. The public version transcribes instruments only. The vocal and harmony parts in the opening GIF were prepared separately for the demo.
- **Fingering and rhythm**　When the neck is out of view, Fretveil infers positions from audio. String choices, bend intervals and note lengths in dense chords may need edits.
- **Sibelius**　Choose **Export → MusicXML · Sibelius** for the full score, one part or a ZIP. Unzip and open the `.musicxml` file with **File → Open**. Import has been tested in other readers only. Chords are text labels. Keep the Guitar Pro file for detailed fingerings and bends.
- **MIDI**　Type 0 and 1 files up to 4 MB, 16 parts and 20 minutes, with a single meter. Notes use 480 ticks per quarter. Printed rhythms may be simplified. Synthesized playback helps check notes. Timbre, pedals and some controller effects may differ from the source session.
- **Inputs and platforms**　Files can be up to 4 GB. Analyze up to 20 minutes at a time. Some sites restrict access by login or region. Windows x64 and Linux x86-64 have yet to be tested on hardware.

Found a mismatch? [Open an issue](https://github.com/hey-kloping/Fretveil/issues) with the bar, timestamp and what you hear.

<details>
<summary>Supported links, open source credits and demos</summary>

Import YouTube, Bilibili (including b23.tv and individual parts), Vimeo or SoundCloud tracks via [yt-dlp](https://github.com/yt-dlp/yt-dlp), or use a direct HTTPS media link. Use public recordings you have permission to download.

MIDI playback uses [SpessaSynth Core](https://github.com/spessasus/spessasynth_core). Setup downloads and verifies S. Christian Collins’ [GeneralUser GS](https://github.com/mrbumpy409/GeneralUser-GS) (about 31 MB, [license](https://github.com/mrbumpy409/GeneralUser-GS/blob/main/documentation/LICENSE.txt)) for offline use. If unavailable, Fretveil uses the Sonivox bank included with alphaTab. The editor footer shows the active bank. Choose **Save version** to render a fresh mix of an older MIDI project. Exported MIDI stores program numbers, so other players may sound different.

MIDI interchange uses [Mido](https://github.com/mido/mido). The PDF renderer uses [alphaTab](https://github.com/CoderLine/alphaTab) and [SVG-to-PDFKit](https://github.com/alafr/SVG-to-PDFKit). Fretveil uses [Basic Pitch](models/BASIC-PITCH.md) for note detection, [Demucs](models/demucs/README.md) for separation, [PDFKit](https://github.com/foliojs/pdfkit) for numbered scores, and [PyGuitarPro](https://github.com/Perlence/PyGuitarPro) and [alphaTab](https://github.com/CoderLine/alphaTab) for Guitar Pro export. The live demo and bend list show a manually reviewed score. The five-part demo and sample downloads use an original instrumental recording.

</details>

<h2 align="center">Support Fretveil</h2>

<div align="center">
  <p>Learned a favorite riff with Fretveil? You can buy me a coffee on <a href="https://ifdian.net/a/heykloping"><b>Afdian</b></a>.<br>
  Your support helps me test new ways to separate instruments and transcribe music.</p>
  <table>
    <tr>
      <td align="center" width="33%">
        <a href="https://ifdian.net/a/heykloping/plan"><img src="media/support/soda.webp" width="172" alt="Pixel art of a blue soda can with a yellow lightning bolt"><br><b>Soda</b></a><br>¥5/mo
      </td>
      <td align="center" width="33%">
        <a href="https://ifdian.net/a/heykloping/plan"><img src="media/support/coffee.webp" width="172" alt="Pixel art of a coffee mug with a code symbol and heart latte art"><br><b>Coffee</b></a><br>¥18/mo
      </td>
      <td align="center" width="33%">
        <a href="https://ifdian.net/a/heykloping/plan"><img src="media/support/rocket.webp" width="172" alt="Pixel art of a pink and white rocket flying through the stars"><br><b>Curiosity</b></a><br>¥50/mo
      </td>
    </tr>
  </table>
  <p>Sponsorship is optional. All amounts are in CNY.<br>Choose one month to give once, or <a href="https://ifdian.net/a/heykloping/plan">pick your own amount ↗</a></p>
</div>
