// MuseScore 3 plugin (3.5 or later): conduct the score with the trackpad, then insert tempo markings that follow it.
//   1. Conduct: exports the score as MIDI and opens conduct.py on it, from the start beat to the end beat.
//      MuseScore keeps running; the dialog notices when the conducted tempo is saved.
//   2. Insert markers: smooths the conducted tempo with smooth.py, then between the start and end beats replaces
//      the plain metronome markings ("♩ = 120") with its own, and sets the worded ones ("Allegro") to the conducted
//      tempo. After the end beat, the score's tempo is restored. Undo with Ctrl+Z.
// Beats are conducted beats counted from 0 (unit quarter notes each), as in conduct.py.
import QtQuick 2.9
import QtQuick.Controls 2.2
import QtQuick.Layouts 1.3
import Qt.labs.settings 1.0
import MuseScore 3.0
import FileIO 3.0

MuseScore {
    menuPath: "Plugins.Conduct Tempo"
    description: "Conduct the score with the trackpad, then insert tempo markings that follow your conducting"
    version: "1.4"
    pluginType: "dialog"
    requiresScore: true
    width: 440
    height: 440

    property string midiPath: temp.tempPath() + "/conduct_tempo.mid"
    property string command: ""  // the last one run, shown if it fails
    property bool conducting: false

    FileIO { id: temp }
    FileIO { id: jsonFile; source: temp.tempPath() + "/conduct_tempo.json" }
    QProcess { id: conductProc }  // only starts conduct.py, which detaches itself
    QProcess { id: smoothProc }
    Timer { id: waitTimer; interval: 500; repeat: true; onTriggered: checkConducted() }

    Settings {
        category: "ConductTempo"
        property alias python: pythonField.text
        property alias folder: folderField.text
        property alias unit: unitField.text
        property alias minInterval: minIntervalField.text
        property alias threshold: thresholdField.text
        property alias interpolateNum: interpolateField.text
        property alias showMarkings: showField.checked
    }

    GridLayout {
        anchors.fill: parent
        anchors.margins: 10
        columns: 2

        Label { text: "Python" }
        TextField { id: pythonField; text: "python"; Layout.fillWidth: true }
        Label { text: "tempo-conductor folder" }
        TextField { id: folderField; text: filePath + "/.."; Layout.fillWidth: true }
        Label { text: "Quarter notes per beat" }
        TextField { id: unitField; text: "1" }
        Label { text: "Start beat" }
        TextField { id: startField; text: "0" }
        Label { text: "End beat (empty: last)" }
        TextField { id: endField; text: "" }
        Label { text: "Min interval (quarters)" }
        TextField { id: minIntervalField; text: "4" }
        Label { text: "Keyframe threshold (%)" }
        TextField { id: thresholdField; text: "5" }
        Label { text: "Interpolate num" }
        TextField { id: interpolateField; text: "3" }
        Label { text: "Show inserted markings" }
        CheckBox { id: showField; checked: false }  // hidden ones still set the tempo (View > Show Invisible shows them grey)

        RowLayout {
            Layout.columnSpan: 2
            Button { text: "1. Conduct"; onClicked: conduct() }  // also starts over if a take never saved
            Button { text: "2. Insert markers"; enabled: !conducting; onClicked: insert() }
            Button { text: "Close"; onClicked: Qt.quit() }
        }
        Label {
            id: statusLabel
            Layout.columnSpan: 2
            Layout.fillWidth: true
            Layout.fillHeight: true
            wrapMode: Text.Wrap
            text: "Conduct, then insert markers. Beats count from 0."
        }
    }

    // the command line to run a python script of the tempo-conductor folder with args
    function pythonCommand(args) {
        return [pythonField.text, folderField.text + "/" + args[0]].concat(args.slice(1))
            .map(function(a) { return '"' + a + '"' }).join(" ")
    }

    // the start / end beat flags, for both scripts
    function rangeArgs() {
        return ["--start", startField.text].concat(endField.text !== "" ? ["--end", endField.text] : [])
    }

    function conduct() {
        if (!writeScore(curScore, midiPath, "mid"))
            return statusLabel.text = "Could not export the score as MIDI."
        if (jsonFile.exists())
            jsonFile.remove()
        command = pythonCommand(["conduct.py", midiPath, "-o", jsonFile.source, "--unit", unitField.text]
                                .concat(rangeArgs()))
        conductProc.start(command + " --detach")  // returns at once: MuseScore stays untied to the conducting window
        conductProc.waitForFinished(10000)
        conducting = true
        waitTimer.start()
        statusLabel.text = "Conducting. If no window opens, run this in a terminal to see why:\n" + command
    }

    // the conducting window saves the json when it's done
    function checkConducted() {
        if (!jsonFile.exists())
            return
        try {
            var beats = JSON.parse(jsonFile.read()).beats.length
        } catch (e) {
            return  // still being written
        }
        waitTimer.stop()
        conducting = false
        statusLabel.text = "Conducted " + beats + " beats. Now insert markers."
    }

    function insert() {
        if (!jsonFile.exists())
            return statusLabel.text = "Conduct first."
        command = pythonCommand(["smooth.py", jsonFile.source, "--min-interval", minIntervalField.text,
                                 "--keyframe-threshold", thresholdField.text, "--interpolate-num", interpolateField.text]
                                .concat(rangeArgs()))
        smoothProc.start(command)
        smoothProc.waitForFinished(30000)
        var data = JSON.parse(jsonFile.read())
        if (!data.markers || !data.markers.length)
            return statusLabel.text = "No markers: conduct at least two beats in the range. Command:\n" + command
        if (data.end * division > curScore.lastSegment.tick + division/2)  // the midi is longer than the score
            return statusLabel.text = "The MIDI played the repeats out, so its beats don't match the score. Turn off "
                + "Preferences > Export > MIDI > Expand repeats, then conduct again."
        statusLabel.text = apply(data)
    }

    // put data.markers on the score between data.range's ticks, and restore the score's tempo after it
    function apply(data) {
        var from = Math.round(data.range[0] * division), to = Math.round(data.range[1] * division)
        var segments = []  // chords and rests in the range: a tempo marking needs one
        for (var s = curScore.firstMeasure.firstSegment; s; s = s.next)
            if (s.segmentType == Segment.ChordRest && s.tick >= from && s.tick <= to)
                segments.push(s)
        if (!segments.length)
            return "No notes or rests in that range."
        var cursor = curScore.newCursor()
        cursor.rewindToTick(to)
        var after = Math.round(cursor.tempo * 60)  // the score's tempo after the range, before any change

        // where each marker goes: the nearest chord or rest, one marker per tick
        var places = []
        data.markers.forEach(function(m) {
            var s = nearest(segments, Math.round(m[0] * division))
            if (!places.length || s.tick > places[places.length - 1].segment.tick)
                places.push({ segment: s, bpm: m[1] })
        })
        // the tempo markings already in the range: plain ones go, worded ones get the conducted tempo
        var plain = [], worded = []
        segments.forEach(function(s) {
            for (var i = 0; i < s.annotations.length; i++) {
                var a = s.annotations[i]
                if (a.type == Element.TEMPO_TEXT && s.tick < to)
                    (isMetronome(a.text) ? plain : worded).push({ element: a, tick: s.tick })
            }
        })
        var restore = nearest(segments, to)
        var hasTempo = function(s) {
            for (var i = 0; i < s.annotations.length; i++)
                if (s.annotations[i].type == Element.TEMPO_TEXT && !plain.some(function(p) { return p.element.is(s.annotations[i]) }))
                    return true
            return false
        }

        curScore.startCmd()
        try {
            plain.forEach(function(p) { removeElement(p.element) })
            worded.forEach(function(w) {
                var inForce = places.filter(function(p) { return p.segment.tick <= w.tick }).pop()
                if (inForce) {
                    w.element.tempoFollowText = false  // keep the words, play the conducted tempo
                    w.element.tempo = inForce.bpm / 60
                }
            })
            var added = places.filter(function(p) { return !hasTempo(p.segment) && addTempo(cursor, p.segment, p.bpm) })
            var last = places[places.length - 1]
            var restored = to < curScore.lastSegment.tick && restore.tick > last.segment.tick && after != last.bpm
                && !hasTempo(restore) && addTempo(cursor, restore, after)
            curScore.endCmd()
        } catch (e) {
            curScore.endCmd(true)  // undo whatever got done, so the score is never left mid-edit
            return "Error, nothing changed: " + e
        }
        return "Inserted " + added.length + " markings (" + added.map(function(p) { return p.bpm }).join(", ")
            + "), removed " + plain.length + " old ones, set " + worded.length + " worded one(s) to the conducted tempo"
            + (restored ? ", and restored " + after + " at the end beat." : ".")
    }

    // a tempo marking of bpm quarter notes per minute at segment s
    function addTempo(cursor, s, bpm) {
        var track = 0
        while (track < curScore.ntracks - 1 && !s.elementAt(track))
            track++
        cursor.track = track
        cursor.rewindToTick(s.tick)
        if (cursor.tick != s.tick)
            return false
        var t = newElement(Element.TEMPO_TEXT)
        t.text = "<sym>metNoteQuarterUp</sym> = " + bpm
        cursor.add(t)
        t.tempo = bpm / 60  // quarter notes per second. only takes effect once added
        t.tempoFollowText = true  // editing the text later changes the tempo too
        t.visible = showField.checked
        return true
    }

    // "♩ = 120" (or just "120") with nothing else. the note is a <sym> tag, a plain ♩, or (in older scores) a
    // character of the music font, from Unicode's private use area
    function isMetronome(text) {
        return /^\s*=?\s*[\d.]+\s*$/.test(text.replace(/<sym>[^<]*<\/sym>/g, "").replace(/<[^>]*>/g, "")
                                              .replace(/[♩♪-]/g, ""))
    }

    // the segment whose tick is closest to tick
    function nearest(segments, tick) {
        var best = segments[0]
        segments.forEach(function(s) {
            if (Math.abs(s.tick - tick) < Math.abs(best.tick - tick))
                best = s
        })
        return best
    }
}
