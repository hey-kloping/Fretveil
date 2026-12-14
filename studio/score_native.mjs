// Convert GP5 into native GP7/8 containers, preserving Unicode metadata.
import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { deepStrictEqual, ok, strictEqual } from "node:assert";
import { importer, exporter, model, Settings } from "@coderline/alphatab";

const settings = new Settings();
settings.importer.beatTextAsLyrics = false;
const load = bytes => importer.ScoreLoader.loadScoreFromBytes(bytes, settings);
const score = load(readFileSync(process.argv[2]));
const metadata = JSON.parse(readFileSync(0, "utf8"));
score.title = metadata.title;
// The GP5 reader imports the header tempo twice.
score.masterBars[0].tempoAutomations.splice(1);

function followPerformance(beats) {
    if (beats.length < 2) return;
    // The bridge input already omits any unrecorded leading silence.
    // Keep the full beat map for tempo fitting at each original downbeat.
    score.masterBars[0].isAnacrusis = beats[0] < 0;
    let start = 0;
    let playback = beats[0];
    let tempo = score.tempo;
    for (const bar of score.masterBars) {
        const end = Math.min(start + bar.timeSignatureNumerator, beats.length - 1);
        if (start >= end) break;
        // Including the previous rounding error in the target interval keeps
        // integer BPM rounding from accumulating over a long performance.
        const remaining = beats[end] - playback;
        const units = 60 * (end - start);
        if (start && remaining > 0) {
            const exact = units / remaining;
            const low = Math.max(1, Math.floor(exact));
            const closest = Math.abs(units / low - remaining) <=
                Math.abs(units / (low + 1) - remaining) ? low : low + 1;
            if (closest !== tempo) {
                tempo = closest;
                // Keep the nominal first marking visible. Subsequent changes
                // affect playback without printing a marking over every bar.
                bar.tempoAutomations.push(model.Automation.buildTempoAutomation(
                    false, 0, tempo, 2, false
                ));
            }
        }
        playback += units / tempo;
        start = end;
    }
}

followPerformance(metadata.beats);

for (const [bar, name] of Object.entries(metadata.sections || {})) {
    const master = score.masterBars[Number(bar) - 1];
    if (!master) continue;
    master.section = new model.Section();
    master.section.text = name;
}

// GP5 uses two voices on one staff. Put each hand on its own staff in GP8.
function grandStaff(track) {
    track.ensureStaveCount(2);
    const [right, left] = track.staves;
    left.stringTuning.tunings = right.tuning.slice();
    left.showTablature = false;
    left.showStandardNotation = true;
    for (const bar of right.bars) {
        bar.clef = model.Clef.G2;
        const lower = new model.Bar();
        lower.clef = model.Clef.F4;
        left.addBar(lower);
        lower.addVoice(bar.voices.pop());
    }
}

// In GPIF the piano's hidden strings are just lanes. A tie has to keep its
// lane within a voice, even if a different chord pitch enters below it.
function pianoBeat(source, notes, state, written, phrases) {
    const beat = new model.Beat();
    beat.duration = source.value;
    beat.dots = source.dots || 0;
    if (source.triplet) {
        beat.tupletNumerator = 3;
        beat.tupletDenominator = 2;
    }
    const lanes = new Map();
    for (const id of source.notes) {
        if (source.tick === notes[id].tick) continue;
        ok(state.lanes.has(id), "Piano tie changes staff or voice");
        lanes.set(id, state.lanes.get(id));
    }
    const attacks = [];
    for (const id of source.notes) {
        const n = notes[id];
        const note = new model.Note();
        strictEqual(source.tick, n.tick + written[id], "Non-contiguous piano note");
        written[id] += source.ticks;
        note.isTieDestination = source.tick !== n.tick;
        if (!note.isTieDestination) {
            const used = new Set(lanes.values());
            const lane = [1, 2, 3, 4, 5, 6, 7].find(i => !used.has(i));
            ok(lane, "More than seven simultaneous pitches in one piano voice");
            lanes.set(id, lane);
            attacks.push(n.velocity ?? 79);
        }
        note.string = lanes.get(id);
        note.fret = n.midi - 21;
        // A staccato origin would prematurely silence a chain of ties.
        note.isStaccato = Boolean(n.staccato && source.ticks === n.ticks);
        beat.addNote(note);
    }
    state.lanes = lanes;
    if (phrases.length) {
        // Keep a written phrase marking in force across both hands. Avoid
        // printing a different dynamic on each note of a rolling figure.
        const phrase = phrases.findLast(p => p.tick <= source.tick);
        state.dynamic = phrase ? model.DynamicValue[phrase.dynamic.toUpperCase()] : model.DynamicValue.MF;
    } else if (attacks.length) {
        // GPIF gives each chord a single dynamic. alphaTab plays these at
        // velocities 15, 31, ..., 127. Keep the preceding level on rests.
        const mean = attacks.reduce((a, b) => a + b) / attacks.length;
        state.dynamic = Math.min(7, Math.max(0, Math.round((mean - 15) / 16)));
    }
    beat.dynamics = state.dynamic;
    return beat;
}

function pianoPedals(upper, {start, pedals}, barTicks) {
    const add = (tick, type) => {
        // Put a pedal release on the preceding bar's right edge. This
        // also handles the release at the very end of the piece.
        const index = Math.floor((tick - (type === model.SustainPedalMarkerType.Up ? 1 : 0)) / barTicks);
        const begin = index === 0 ? start : index * barTicks;
        const marker = new model.SustainPedalMarker();
        marker.ratioPosition = (tick - begin) / ((index + 1) * barTicks - begin);
        marker.pedalType = type;
        upper.bars[index].sustainPedals.push(marker);
    };
    for (const p of pedals || []) {
        const down = Math.max(p.tick, start);
        const up = Math.min(p.tick + p.ticks, upper.bars.length * barTicks);
        if (down >= up) continue;
        add(down, model.SustainPedalMarkerType.Down);
        add(up, model.SustainPedalMarkerType.Up);
    }
}

function engravedPiano(track, {pianoScore, notes}) {
    const {bars, start} = pianoScore;
    const barTicks = score.masterBars[0].timeSignatureNumerator * 480;
    strictEqual(bars.length, score.masterBars.length, "Piano and ensemble bar counts differ");
    if (start) score.masterBars[0].isAnacrusis = true;
    const written = notes.map(() => 0);
    const phrases = notes.filter(n => n.dynamic).sort((a, b) => a.tick - b.tick);
    pianoPedals(track.staves[0], pianoScore, barTicks);
    for (const [h, staff] of track.staves.entries()) {
        const states = [0, 1].map(() => ({lanes: new Map(), dynamic: model.DynamicValue.MF}));
        for (const [i, bar] of staff.bars.entries()) {
            const hand = bars[i][h];
            bar.voices = [];
            // Keep both slots for cross-bar links. An empty slot is omitted
            // from GPIF, so single-voice bars have no extra visible rests.
            for (const [v, state] of states.entries()) {
                const voice = new model.Voice();
                bar.addVoice(voice);
                for (const source of hand[v] || []) {
                    voice.addBeat(pianoBeat(source, notes, state, written, phrases));
                }
                if (!voice.beats.length) {
                    const placeholder = new model.Beat();
                    placeholder.isEmpty = true;
                    voice.addBeat(placeholder);
                }
            }
        }
        staff.finish(settings, new Map());
        for (const [i, bar] of staff.bars.entries()) {
            for (const [v, voice] of bar.voices.entries()) {
                if (voice.isEmpty) continue;
                let tick = i === 0 ? start : i * barTicks;
                for (const [j, beat] of voice.beats.entries()) {
                    const source = bars[i][h][v][j];
                    strictEqual(tick, source.tick);
                    strictEqual(beat.playbackDuration, source.ticks * 2);
                    tick += source.ticks;
                }
                strictEqual(tick, (i + 1) * barTicks, "Incomplete piano voice");
            }
        }
    }
    deepStrictEqual(written, notes.map(n => n.ticks));
}

// Keep GP5's hidden lane identifiers. Letting alphaTab
// auto-assign lanes can collapse two simultaneous tied harmony pitches.
function vocalStaff(staff) {
    for (const bar of staff.bars) bar.clef = model.Clef.G2;
    staff.showStandardNotation = true;
    staff.showTablature = false;
    staff.displayTranspositionPitch = 0;
}

// Collect the bridge labels before replacing any engraved piano measures.
const labels = new Map();
for (const bar of score.tracks[0].staves[0].bars) {
    for (const beat of bar.voices[0].beats) {
        if (beat.text) labels.set(beat.absolutePlaybackStart, beat.text);
    }
}
function addLabels(track) {
    for (const bar of track.staves[0].bars) {
        for (const beat of bar.voices[0].beats) {
            beat.text = labels.get(beat.absolutePlaybackStart) || null;
        }
    }
}

for (const [i, track] of score.tracks.entries()) {
    const info = metadata.tracks[i];
    track.name = info.name || track.name;
    track.shortName = track.name.slice(0, 10);
    if (info.kind === "keys") {
        grandStaff(track);
        if (info.pianoScore) {
            engravedPiano(track, info);
            if (!i) addLabels(track);
        }
    }
    if (info.kind === "vocal") vocalStaff(track.staves[0]);
    for (const staff of track.staves) {
        for (const bar of staff.bars) bar.keySignature = metadata.fifths || 0;
    }
    if (info.kind === "drums") {
        // GP5 uses program -1 as its percussion sentinel. Native files
        // select the standard drum kit on MIDI channel ten.
        track.playbackInfo.program = 0;
        const first = track.staves[0].bars[0].voices[0].beats[0];
        const sound = first.getAutomation(model.AutomationType.Instrument);
        if (sound) sound.value = 0;
    }
}

// Validate the written beats, including ties, silence, percussion and both hands.
function contents(song) {
    return {
        title: song.title,
        tempo: song.tempo,
        pickup: song.masterBars[0].isAnacrusis,
        meter: song.masterBars.map(bar => [
            bar.timeSignatureNumerator, bar.timeSignatureDenominator,
            bar.section?.text || "",
            bar.tempoAutomations.map(a => [a.ratioPosition, a.value])
        ]),
        tracks: song.tracks.map(track => track.staves.map(staff => ({
            capo: staff.capo,
            tab: staff.showTablature,
            tuning: staff.showTablature ? staff.tuning : [],
            keys: staff.bars.map(bar => bar.keySignature),
            pedals: staff.bars.flatMap(bar => bar.sustainPedals
                .filter(p => p.pedalType !== model.SustainPedalMarkerType.Hold)
                .map(p => [bar.index, p.ratioPosition, p.pedalType])),
            bars: staff.bars.map(bar => bar.voices.filter(v => !v.isEmpty).map(v => v.beats.map(beat => [
                beat.playbackDuration,
                beat.text || "",
                beat.dynamics, beat.hasTuplet,
                beat.notes.map(n => [
                    n.realValue, n.displayValue, staff.showTablature ? n.string : 0, n.isTieDestination,
                    n.isHammerPullOrigin, n.isHammerPullDestination, n.slideOutType,
                    n.vibrato, n.isPalmMute, n.isLetRing, n.isStaccato,
                    // GPIF stores percentages, while GP5 uses 60 divisions.
                    // Ignore only the floating point round trip of the offsets.
                    n.bendPoints?.map(p => [Math.round(p.offset), p.value]) ?? []
                ]).sort((a, b) => a[0] - b[0] || a[1] - b[1])
            ])))
        })))
    };
}

function encode() {
    const native = new exporter.Gp7Exporter().export(score);
    deepStrictEqual(contents(load(native)), contents(score));
    return native;
}

const tracks = score.tracks;
const full = encode();
if (process.argv[3]) {
    // The full score labels chords only above the top part. Carry the same
    // chord changes to the corresponding beat in each standalone part.
    for (const [i, track] of tracks.entries()) {
        score.tracks = [track];
        track.index = 0;
        score.stylesheet.perTrackDisplayTuning = new Map([[0, track.staves[0].showTablature]]);
        score.subTitle = track.name;
        addLabels(track);
        writeFileSync(join(process.argv[3], String(i) + ".gp"), encode());
    }
}
process.stdout.write(full);
