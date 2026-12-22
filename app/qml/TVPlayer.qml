import QtQuick
import QtMultimedia
import Marquee.Player 1.0

// Native TV overlay. The window routes remote keys here; there is one focus
// owner. A sheet intercepts them, so Back never accidentally stops the film.
Item {
    id: hud
    required property var player
    property bool externalEngine: false
    required property QtObject bridge
    property string title: ""
    property string qualitySummary: ""
    property string nextEpisodeTitle: ""
    readonly property bool canAdvance: nextEpisodeTitle.length > 0
    property var extraSubs: []
    property string externalCue: ""
    property string embeddedCue: ""
    onObservedSubtitleChanged: embeddedCue = ""
    property int seekStepSeconds: 10
    property string subtitlePolicy: "english"
    property bool allowVideoPlay: true
    property string episodeId: ""
    property var episodeOptions: []
    property bool episodeOptionsLoading: false
    signal episodesRequested
    signal episodePicked(var row)
    signal exitRequested
    signal skipRequested(int delta)
    signal userSeek
    property string region: "timeline"
    property string sheet: ""
    property string actionKey: "toggle"
    readonly property int actionIndex: actions.findIndex(a => a.key === actionKey)
    property int sheetIndex: 0
    property int externalIndex: -1
    property bool controlsShown: true
    property real targetMs: -1
    property real lastTap: 0
    property int repeatCount: 0
    property int lastDirection: 0
    property bool mouseDrag: false
    property bool explicitSubtitle: false
    property var incomingSubtitle: null
    function preselectSubtitle(spec) {
        if (!spec || !spec.kind)
            return
        explicitSubtitle = true
        if (spec.kind === "internal" && typeof player.chooseSubtitleStream === "function") {
            player.chooseSubtitleStream(spec.stream)
        } else
            incomingSubtitle = spec
    }
    property bool defaultApplied: false
    property bool sessionActive: false
    property int trackRevision: 0
    // FFmpeg can update these native getters without emitting Qt's
    // activeTracksChanged. Cache the observed values, never the requested ones.
    // -2 is "not read yet"; -1 is the distinct, verified 'no track' state.
    property int observedAudio: -2
    property int observedSubtitle: -2
    readonly property bool canSeek: player.seekable && player.duration > 0
    readonly property bool isPlaying: player.playbackState === MediaPlayer.PlayingState
    readonly property bool editing: targetMs >= 0
    readonly property real displayPos: editing ? targetMs : player.position
    readonly property real fraction: player.duration > 0 ? Math.max(0, Math.min(1, displayPos / player.duration)) : 0
    readonly property var audioOptions: buildOptions("audio", trackRevision)
    readonly property var subtitleOptions: buildOptions("subtitle", trackRevision)
    readonly property var currentOptions: sheet === "episodes" ? episodeOptions : sheet === "audio" ? audioOptions : subtitleOptions
    onEpisodeOptionsChanged: if (sheet === "episodes")
        focusEpisodeInSheet()
    function focusEpisodeInSheet() {
        const current = selectedRow("episodes")
        sheetIndex = episodeOptions.length ? Math.max(0, current) : -1
        Qt.callLater(() => {
            if (sheet === "episodes" && sheetIndex >= 0)
                choices.positionViewAtIndex(sheetIndex, ListView.Contain)
        })
    }
    function episodeSubtitle(row) {
        if (!row)
            return ""
        const parts = []
        if (row.season === 0)
            parts.push(qsTranslate("Nachtzaal", "Specials"))
        else if (row.season > 0)
            parts.push(qsTranslate("Nachtzaal", "Seizoen %1").arg(row.season))
        if (row.episode > 0)
            parts.push(qsTranslate("Nachtzaal", "Aflevering %1").arg(row.episode))
        if (row.id === episodeId)
            parts.push(qsTranslate("Nachtzaal", "Speelt nu"))
        return parts.join("  ·  ")
    }
    property var introSegments: []
    // Bind to the actual position, not the seek preview or wall clock. Pausing
    // stays in the intro; an invalid, out-of-bounds or absent marker never offers a jump.
    readonly property var currentIntro: introAt(player.position, player.duration)
    readonly property bool canSkipIntro: sessionActive && canSeek && !!currentIntro && !introCooldown.running
    readonly property var actions: [
        {
            key: "toggle",
            label: isPlaying ? qsTranslate("Nachtzaal", "Pauzeren") : qsTranslate("Nachtzaal", "Afspelen")
        },
        {
            key: "audio",
            label: "Audio"
        },
        {
            key: "subtitle",
            label: qsTranslate("Nachtzaal", "Ondertitels")
        }
    ].concat(canSkipIntro ? [
        {
            key: "intro",
            label: qsTranslate("Nachtzaal", "Intro overslaan")
        }
    ] : []).concat(canAdvance ? [
        {
            key: "next",
            label: qsTranslate("Nachtzaal", "Volgende aflevering"),
            short: qsTranslate("Nachtzaal", "Volgende")
        }
    ] : []).concat(episodeId ? [
        {
            key: "episodes",
            label: qsTranslate("Nachtzaal", "Afleveringen")
        }
    ] : []).concat([
        {
            key: "close",
            label: qsTranslate("Nachtzaal", "Sluiten")
        }
    ])
    onActionsChanged: if (!actions.some(a => a.key === actionKey))
        actionKey = actionKey === "intro" ? "toggle" : "close"
    readonly property int audioRow: findRow(audioOptions, "internal", observedAudio)
    readonly property int subtitleRow: externalIndex >= 0 ? findRow(subtitleOptions, "external", externalIndex) : findRow(subtitleOptions, observedSubtitle === -1 ? "off" : "internal", observedSubtitle)
    readonly property string currentAudio: audioRow >= 0 ? audioOptions[audioRow].title : qsTranslate("Nachtzaal", "Geen spoor")
    readonly property string currentSubtitle: subtitleRow >= 0 ? subtitleOptions[subtitleRow].title : externalIndex >= 0 || observedSubtitle === -2 ? qsTranslate("Nachtzaal", "Spoor laden…") : observedSubtitle >= 0 ? qsTranslate("Nachtzaal", "Ondertitelspoor ") + (observedSubtitle + 1) : qsTranslate("Nachtzaal", "Uit")
    TrackLabels { // qmllint disable import
        id: labels
    }

    function clock(ms) {
        const sec = Math.max(0, Math.floor(ms / 1000)), h = Math.floor(sec / 3600), m = Math.floor(sec / 60) % 60, s = sec % 60
        return (h ? h + ":" + String(m).padStart(2, "0") : m) + ":" + String(s).padStart(2, "0")
    }
    function buildOptions(kind, revision) {
        if (!player || !labels)
            return []
        const data = labels.listTracks(player, kind), out = []
        if (kind === "subtitle")
            out.push({
                kind: "off",
                ix: -1,
                title: qsTranslate("Nachtzaal", "Uit"),
                subtitle: qsTranslate("Nachtzaal", "Geen ondertitels weergeven")
            })
        for (let i = 0; i < data.length; i++) {
            const item = data[i]
            // qmllint disable missing-property
            const srv = bridge && typeof bridge.serverTrack === "function" ? bridge.serverTrack(kind, i, data.length) : ({})
            // qmllint enable missing-property
            let a = item.title, b = item.subtitle
            if (srv && srv.title && srv.title !== a) {
                if (!item.hasLanguage)
                    a = srv.title
                else if (b.toLowerCase().indexOf(srv.title.toLowerCase()) < 0)
                    b += "  ·  " + srv.title
            }
            if (srv && srv.subtitle && b.toLowerCase().indexOf(srv.subtitle.toLowerCase()) < 0)
                b += "  ·  " + srv.subtitle
            out.push({
                kind: "internal",
                ix: i,
                title: a,
                subtitle: b
            })
        }
        if (kind === "subtitle")
            for (let j = 0; j < extraSubs.length; j++) {
                const original = String(extraSubs[j] || "").trim() || qsTranslate("Nachtzaal", "Ondertitelspoor ") + (j + 1)
                out.push({
                    kind: "external",
                    ix: j,
                    title: original,
                    subtitle: qsTranslate("Nachtzaal", "Extern bestand  ·  via mediaserver")
                })
            }
        return out
    }
    function findRow(rows, kind, index) {
        for (let i = 0; i < rows.length; i++)
            if (rows[i].kind === kind && rows[i].ix === index)
                return i
        return -1
    }
    function syncActiveTracks() {
        if (!player || !sessionActive)
            return
        observedAudio = player.activeAudioTrack
        observedSubtitle = player.activeSubtitleTrack
    }
    function selectedRow(kind) {
        return kind === "episodes" ? episodeOptions.findIndex(row => row.id === episodeId) : kind === "audio" ? audioRow : subtitleRow
    }
    function applyRow(kind, r) {
        if (!r)
            return
        if (kind === "audio") {
            player.activeAudioTrack = r.ix
            syncActiveTracks()
            return
        }
        if (r.kind !== "internal" || r.ix !== player.activeSubtitleTrack)
            embeddedCue = ""
        player.activeSubtitleTrack = r.kind === "internal" ? r.ix : -1
        externalIndex = r.kind === "external" ? r.ix : -1
        syncActiveTracks()
        // qmllint disable missing-property
        bridge.pickSubtitle(externalIndex)
        // qmllint enable missing-property
    }
    function defaults() {
        if (!sessionActive || !visible || !player.source.toString() || ![MediaPlayer.LoadedMedia, MediaPlayer.BufferedMedia, MediaPlayer.BufferingMedia].includes(player.mediaStatus))
            return
        // Native playback has no "audio off" track option. If discovery left -1,
        // restore a real track without overwriting an existing language or OS mute.
        if (player.activeAudioTrack < 0 && audioOptions.length)
            player.activeAudioTrack = audioOptions[0].ix
        syncActiveTracks()
        if (incomingSubtitle) {
            const spec = incomingSubtitle
            const row = findRow(subtitleOptions, spec.kind, spec.ix)
            if (row >= 0) {
                incomingSubtitle = null
                applyRow("subtitle", subtitleOptions[row])
            }
            return
        }
        if (explicitSubtitle || defaultApplied)
            return
        if (subtitlePolicy === "manual") {
            defaultApplied = true
            return
        }
        if (subtitlePolicy === "off") {
            applyRow("subtitle", subtitleOptions[0])
            defaultApplied = true
            return
        }
        if (subtitlePolicy !== "english")
            return
        // Never silently pick signs/forced or a commentary track as full dialogue.
        for (const r of subtitleOptions) {
            const s = r.title + " " + r.subtitle
            const en = /\b(english|engels)\b/i.test(s) || /(?:^|[·•[(])\s*(?:en|eng)(?=$|[\s·•:/)\]_-])/i.test(s)
            if (r.kind !== "off" && en && !/(forced|signs|signage|commentary|commentaar|geforceerd|foreign.parts|alleen.borden|songs.only)/i.test(s)) {
                applyRow("subtitle", r)
                defaultApplied = true
                return
            }
        }
        // Discovery can still add a track later. Never select an unknown language.
        if (player.activeSubtitleTrack >= 0) {
            player.activeSubtitleTrack = -1
            syncActiveTracks()
        }
    }
    function introAt(position, duration) {
        if (!introSegments || !duration || position < 0 || editing)
            return null
        return introSegments.find(m => m.start >= 0 && m.end > m.start && m.end < duration - 250 && position >= m.start && position < m.end) || null
    }
    function skipIntro() {
        if (!canSkipIntro)
            return
        const destination = currentIntro.end
        introCooldown.restart()
        abortSeek()
        userSeek()
        player.setPosition(destination)
        region = "timeline"
        actionKey = "toggle"
        wake()
    }
    function wake() {
        syncActiveTracks()
        controlsShown = true
        idle.restart()
    }
    function reset() {
        sessionActive = true
        sheet = ""
        region = "timeline"
        actionKey = "toggle"
        sheetIndex = 0
        externalIndex = -1
        targetMs = -1
        repeatCount = 0
        lastTap = 0
        lastDirection = 0
        mouseDrag = false
        explicitSubtitle = false
        defaultApplied = false
        incomingSubtitle = null
        introSegments = []
        introCooldown.stop()
        settle.stop()
        trackRevision++
        wake()
        discover.restart()
    }
    function teardown() {
        sessionActive = false
        sheet = ""
        externalIndex = -1
        observedAudio = -2
        observedSubtitle = -2
        targetMs = -1
        mouseDrag = false
        introSegments = []
        introCooldown.stop()
        discover.stop()
        settle.stop()
        idle.stop()
        // qmllint disable missing-property
        if (bridge)
            bridge.pickSubtitle(-1)
        // qmllint enable missing-property
    }
    function openSheet(kind) {
        abortSeek()
        syncActiveTracks()
        sheet = kind
        wake()
        if (kind === "episodes") {
            focusEpisodeInSheet()
            episodesRequested()
            return
        }
        sheetIndex = Math.max(0, selectedRow(kind))
        Qt.callLater(() => {
            if (sheet === kind)
                choices.positionViewAtIndex(sheetIndex, ListView.Contain)
        })
    }
    // Consume exactly one layer. This also handles the desktop's D-Bus
    // Home router, which never reaches Keys.onPressed on the native video.
    function dismissTopLayer() {
        if (sheet) {
            closeSheet()
            return true
        }
        if (editing) {
            abortSeek()
            wake()
            return true
        }
        if (controlsShown) {
            idle.stop()
            controlsShown = false
            region = "timeline"
            return true
        }
        return false
    }
    function closeSheet() {
        sheet = ""
        region = "actions"
        wake()
    }
    function selectSheet(i) {
        const r = currentOptions[i]
        if (!r)
            return
        if (sheet === "episodes") {
            closeSheet()
            if (r.id && r.id !== episodeId && allowVideoPlay)
                episodePicked(r)
            return
        }
        if (sheet === "subtitle")
            explicitSubtitle = true
        applyRow(sheet, r)
        closeSheet()
    }
    function clampMs(ms) {
        return Math.round(Math.max(0, Math.min(ms, Math.max(0, player.duration - 250))))
    }
    function arrowSeek(dir, autoRepeat) {
        if (!canSeek)
            return
        userSeek()
        wake()
        region = "timeline"
        const t = Date.now()
        if (lastDirection === dir && ((t - lastTap < 300) || autoRepeat))
            repeatCount++
        else
            repeatCount = 0
        lastDirection = dir
        lastTap = t
        const base = Math.min(60, Math.max(1, seekStepSeconds)) * 1000
        const step = base * (repeatCount >= 12 ? 6 : repeatCount >= 5 ? 3 : 1)
        targetMs = clampMs((editing ? targetMs : player.position) + dir * step)
        settle.restart()
    }
    function dragSeek(x) {
        if (!canSeek)
            return
        userSeek()
        wake()
        region = "timeline"
        settle.stop()
        targetMs = clampMs((x - track.leftPadding) / track.railWidth * player.duration)
    }
    function commitSeek() {
        settle.stop()
        if (editing && canSeek) {
            player.setPosition(clampMs(targetMs))
        }
        targetMs = -1
        repeatCount = 0
        lastDirection = 0
        wake()
    }
    function abortSeek() {
        settle.stop()
        targetMs = -1
        repeatCount = 0
        lastDirection = 0
        mouseDrag = false
    }
    function togglePlay() {
        if (isPlaying)
            player.pause()
        else if (allowVideoPlay)
            player.play()
        wake()
    }
    function activateAction(key) {
        if (!actions.some(a => a.key === key))
            return
        actionKey = key
        region = "actions"
        if (key === "toggle")
            togglePlay()
        else if (key === "audio")
            openSheet("audio")
        else if (key === "subtitle")
            openSheet("subtitle")
        else if (key === "episodes")
            openSheet("episodes")
        else if (key === "intro")
            skipIntro()
        else if (key === "next")
            skipRequested(1)
        else if (key === "close")
            exitRequested()
    }
    function handleKey(k, autoRepeat) {
        const back = [Qt.Key_Back, Qt.Key_Escape, Qt.Key_Backspace].includes(k), ok = [Qt.Key_Return, Qt.Key_Enter, Qt.Key_Select].includes(k)
        // Browser Forward, fast-forward and media Next are distinct HID codes.
        const forward = [Qt.Key_Forward, Qt.Key_BackForward, Qt.Key_AudioForward, Qt.Key_F7, Qt.Key_MediaNext].includes(k)
        if (back || forward) {
            if (autoRepeat)
                return true
            if (dismissTopLayer())
                return true
            if (back)
                exitRequested()
            else if (k === Qt.Key_F7 || k === Qt.Key_MediaNext)
                skipRequested(1)
            else if (k === Qt.Key_AudioForward)
                arrowSeek(1, false)
            return true
        }
        if (k === Qt.Key_MediaPause) {
            if (!autoRepeat) {
                player.pause()
                wake()
            }
            return true
        }
        if (k === Qt.Key_MediaPlay) {
            if (!autoRepeat) {
                if (allowVideoPlay)
                    player.play()
                wake()
            }
            return true
        }
        if (k === Qt.Key_MediaTogglePlayPause) {
            if (!autoRepeat)
                togglePlay()
            return true
        }
        if (sheet) {
            wake()
            if (k === Qt.Key_Left) {
                closeSheet()
                return true
            }
            if (k === Qt.Key_Up || k === Qt.Key_Down) {
                if (!currentOptions.length)
                    return true
                sheetIndex = Math.max(0, Math.min(currentOptions.length - 1, sheetIndex + (k === Qt.Key_Up ? -1 : 1)))
                choices.positionViewAtIndex(sheetIndex, ListView.Contain)
            } else if (ok)
                selectSheet(sheetIndex)
            return true
        }
        if (k === Qt.Key_F12 || k === Qt.Key_MediaPrevious) {
            skipRequested(-1)
            return true
        }
        if ([Qt.Key_F6, Qt.Key_Space].includes(k)) {
            if (!autoRepeat)
                togglePlay()
            return true
        }
        if (!controlsShown) {
            region = "timeline"
            wake()
            if (ok)
                return true
        } else
            wake()
        if (k === Qt.Key_Up) {
            region = "timeline"
            return true
        }
        if (k === Qt.Key_Down) {
            if (editing)
                commitSeek()
            if (region === "timeline" && canSkipIntro)
                actionKey = "intro"
            region = "actions"
            return true
        }
        if (k === Qt.Key_Left || k === Qt.Key_Right) {
            const d = k === Qt.Key_Left ? -1 : 1
            if (region === "timeline")
                arrowSeek(d, Boolean(autoRepeat))
            else
                actionKey = actions[Math.max(0, Math.min(actions.length - 1, actionIndex + d))].key
            return true
        }
        if (ok) {
            if (autoRepeat && ["intro", "next", "episodes"].includes(actionKey))
                return true
            if (region === "timeline") {
                if (editing)
                    commitSeek()
                else
                    togglePlay()
            } else
                activateAction(actionKey)
            return true
        }
        return true
    }
    Timer {
        id: introCooldown
        interval: 700
    }
    Timer {
        id: settle
        interval: 600
        onTriggered: hud.commitSeek()
    }
    Timer {
        id: discover
        interval: 400
        onTriggered: hud.defaults()
    }
    Timer {
        id: idle
        interval: 4300
        onTriggered: if (hud.isPlaying && !hud.sheet && !hud.editing && !hud.mouseDrag)
            hud.controlsShown = false
    }
    // Only while someone can see the track state. Works for paused media too;
    // no position-based binding, no polling during ordinary film playback.
    Timer {
        interval: 350
        repeat: true
        running: hud.visible && hud.sessionActive && (hud.controlsShown || hud.sheet !== "")
        onTriggered: hud.syncActiveTracks()
    }
    Connections {
        target: hud.player
        function onActiveTracksChanged() {
            hud.syncActiveTracks()
        }
        function onTracksChanged() {
            hud.trackRevision++
            hud.syncActiveTracks()
            if (hud.sessionActive)
                discover.restart()
        }
        function onMediaStatusChanged() {
            if (hud.sessionActive)
                discover.restart()
        }
        function onDurationChanged() {
            if (hud.sessionActive && !hud.defaultApplied)
                discover.restart()
        }
        function onPlaybackStateChanged() {
            if (hud.visible && !hud.isPlaying)
                hud.wake()
        }
    }
    Connections {
        target: hud.bridge
        ignoreUnknownSignals: true
        function onEmbeddedCaption(text) {
            if (!hud.sessionActive || hud.externalIndex >= 0)
                return
            hud.syncActiveTracks()
            hud.embeddedCue = hud.observedSubtitle >= 0 ? text : ""
        }
        function onFailed(tag, message) {
            if (tag === "subs" && hud.externalIndex >= 0) {
                hud.externalIndex = -1
                // qmllint disable missing-property
                hud.bridge.pickSubtitle(-1)
                // qmllint enable missing-property
            }
        }
    }
    onExtraSubsChanged: if (sessionActive)
        discover.restart()

    Loader {
        anchors.fill: parent
        active: !hud.externalEngine && hud.visible && GraphicsInfo.api === GraphicsInfo.Software
        sourceComponent: Component {
            SoftwarePicture { // qmllint disable import
                player: hud.player
            }
        }
    }
    MouseArea {
        anchors.fill: parent
        onClicked: hud.wake()
    }
    Text {
        objectName: "externalCaption"
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: hud.controlsShown && !hud.sheet ? 285 : 60
        width: parent.width * .79
        visible: hud.sessionActive && text.length > 0 && !hud.sheet
        // Both sources have been escaped; only app-authored <i>/<br> remain.
        text: hud.externalIndex >= 0 ? hud.externalCue : hud.observedSubtitle >= 0 ? (typeof hud.player.subtitleText !== "undefined" ? hud.player.subtitleText : hud.embeddedCue) : ""
        textFormat: Text.StyledText
        horizontalAlignment: Text.AlignHCenter
        wrapMode: Text.Wrap
        maximumLineCount: 3
        elide: Text.ElideRight
        clip: true
        height: Math.min(implicitHeight, parent.height * .20)
        font.pixelSize: 38
        font.weight: Font.DemiBold
        color: "#fff"
        style: Text.Outline
        styleColor: "#0b0b0c"
    }
    // A compact hint appears even with the playback controls hidden. Down
    // focuses the action, OK confirms it; neither playback nor focus jumps on its own.
    Rectangle {
        objectName: "introShortcut"
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.rightMargin: 76
        anchors.bottomMargin: 130
        visible: hud.canSkipIntro && !hud.controlsShown && !hud.sheet
        width: introHint.implicitWidth + 42
        height: 58
        radius: 18
        color: "#ee22252a"
        border.color: "#696c76"
        Text {
            id: introHint
            anchors.centerIn: parent
            text: qsTranslate("Nachtzaal", "↓  Intro overslaan")
            color: "white"
            font.pixelSize: 21
            font.weight: Font.DemiBold
        }
        Accessible.role: Accessible.Button
        Accessible.name: qsTranslate("Nachtzaal", "Intro overslaan")
        Accessible.onPressAction: hud.skipIntro()
        MouseArea {
            anchors.fill: parent
            onClicked: hud.skipIntro()
        }
    }
    Item {
        anchors.fill: parent
        visible: hud.controlsShown && !hud.sheet
        Rectangle {
            width: parent.width
            height: 370
            anchors.bottom: parent.bottom
            gradient: Gradient {
                GradientStop {
                    position: 0
                    color: "#00000000"
                }
                GradientStop {
                    position: .32
                    color: "#9b000000"
                }
                GradientStop {
                    position: .78
                    color: "#ee000000"
                }
                GradientStop {
                    position: 1
                    color: "#fa000000"
                }
            }
        }
        Item {
            id: rack
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            anchors.leftMargin: 76
            anchors.rightMargin: 76
            anchors.bottomMargin: 40
            height: 232
            Row {
                spacing: 11
                Rectangle {
                    width: 7
                    height: 16
                    radius: 2
                    color: "#FF5C4D"
                    anchors.verticalCenter: parent.verticalCenter
                }
                Text {
                    text: hud.isPlaying ? qsTranslate("Nachtzaal", "NU AAN HET KIJKEN") : qsTranslate("Nachtzaal", "GEPAUZEERD")
                    color: "#dadbe0"
                    font.pixelSize: 15
                    font.weight: Font.Bold
                    font.letterSpacing: 2.4
                }
            }
            Text {
                objectName: "playbackQualityLabel"
                anchors.right: parent.right
                width: Math.min(implicitWidth, parent.width * .6)
                height: 20
                visible: hud.qualitySummary.length > 0
                text: hud.qualitySummary
                textFormat: Text.PlainText
                elide: Text.ElideRight
                horizontalAlignment: Text.AlignRight
                color: "#dadbe0"
                font.pixelSize: 16
                Accessible.role: Accessible.StaticText
            }
            Text {
                y: 23
                width: parent.width
                text: hud.title || "Media"
                textFormat: Text.PlainText
                elide: Text.ElideRight
                color: "white"
                font.pixelSize: 42
                font.bold: true
            }
            Item {
                id: track
                objectName: "scrubBar"
                x: -8
                y: 79
                width: parent.width + 16
                height: 70
                property real leftPadding: 12
                readonly property real railWidth: Math.max(1, width - 2 * leftPadding)
                readonly property bool chosen: hud.region === "timeline"
                Accessible.role: Accessible.Slider
                Accessible.name: qsTranslate("Nachtzaal", "Tijdlijn")
                Accessible.description: hud.clock(hud.displayPos) + qsTranslate("Nachtzaal", " van ") + hud.clock(hud.player.duration)
                Accessible.focusable: true
                Accessible.focused: chosen && hud.controlsShown && hud.visible && !hud.sheet
                Accessible.onIncreaseAction: hud.arrowSeek(1, false)
                Accessible.onDecreaseAction: hud.arrowSeek(-1, false)
                Rectangle {
                    anchors.fill: parent
                    radius: 14
                    color: track.chosen ? "#40ffffff" : "transparent"
                    border.width: track.chosen ? 2 : 0
                    border.color: "#eeeeef"
                }
                Rectangle {
                    id: rail
                    x: track.leftPadding
                    y: 16
                    width: track.railWidth
                    height: track.chosen ? 8 : 6
                    radius: height / 2
                    color: "#59606a"
                    Rectangle {
                        height: parent.height
                        width: parent.width * hud.fraction
                        radius: height / 2
                        color: "#FF5C4D"
                    }
                    Rectangle {
                        width: track.chosen ? 21 : 10
                        height: width
                        radius: width / 2
                        x: (parent.width - width) * hud.fraction
                        anchors.verticalCenter: parent.verticalCenter
                        color: "#fff"
                    }
                }
                Text {
                    x: track.leftPadding
                    y: 35
                    text: hud.clock(hud.player.position) + "   /   " + hud.clock(hud.player.duration)
                    color: "white"
                    font.pixelSize: 18
                    font.weight: Font.DemiBold
                }
                Text {
                    x: parent.width - width - track.leftPadding
                    y: 35
                    text: !hud.canSeek ? qsTranslate("Nachtzaal", "Geen tijdlijn beschikbaar") : hud.editing ? qsTranslate("Nachtzaal", "Naar ") + hud.clock(hud.targetMs) + qsTranslate("Nachtzaal", "    ·    OK: meteen   /   Terug: annuleren") : track.chosen ? qsTranslate("Nachtzaal", "‹  ›  Spoelen     ·     ↓  Opties") : ""
                    color: "#f0f0f2"
                    font.pixelSize: 17
                    font.weight: Font.Medium
                }
                MouseArea {
                    anchors.fill: parent
                    enabled: hud.canSeek
                    preventStealing: true
                    onPressed: m => {
                        hud.mouseDrag = true
                        hud.dragSeek(m.x)
                    }
                    onPositionChanged: m => {
                        if (pressed)
                            hud.dragSeek(m.x)
                    }
                    onReleased: m => {
                        hud.dragSeek(m.x)
                        hud.mouseDrag = false
                        hud.commitSeek()
                    }
                    onCanceled: hud.abortSeek()
                }
            }
            Row {
                id: actionRow
                objectName: "playerActionRow"
                y: 169
                width: parent.width
                spacing: 12
                function weight(key) {
                    return key === "next" || key === "intro" ? 1.25 : key === "audio" || key === "subtitle" ? 1.12 : key === "close" ? 0.8 : 1
                }
                readonly property real totalWeight: hud.actions.reduce((sum, a) => sum + weight(a.key), 0)
                Repeater {
                    model: hud.actions
                    delegate: Rectangle {
                        id: act
                        required property var modelData
                        required property int index
                        objectName: "playAction" + index
                        readonly property string key: modelData.key
                        readonly property bool chosen: hud.region === "actions" && hud.actionKey === key
                        readonly property bool advance: key === "next"
                        readonly property string summary: index === 1 ? hud.currentAudio : index === 2 ? hud.currentSubtitle : advance ? hud.nextEpisodeTitle : ""
                        width: Math.floor((actionRow.width - actionRow.spacing * (hud.actions.length - 1)) * actionRow.weight(key) / actionRow.totalWeight)
                        height: 61
                        radius: 18
                        color: chosen ? "#f5f5f6" : "#ed22252a"
                        border.width: 1
                        border.color: chosen ? "white" : "#34373c"
                        Accessible.role: Accessible.Button
                        Accessible.name: modelData.label + (summary ? ": " + summary : "")
                        Accessible.focusable: true
                        Accessible.focused: chosen && hud.visible && !hud.sheet
                        Accessible.onPressAction: hud.activateAction(act.key)
                        Column {
                            anchors.verticalCenter: parent.verticalCenter
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.margins: 17
                            spacing: 0
                            Text {
                                text: act.modelData.short || act.modelData.label
                                color: act.chosen ? "#101113" : "#f2f2f3"
                                font.pixelSize: 21
                                font.weight: Font.DemiBold
                                elide: Text.ElideRight
                                width: parent.width
                            }
                            Text {
                                visible: act.summary !== ""
                                text: act.summary
                                textFormat: Text.PlainText
                                color: act.chosen ? "#43464b" : "#b9bec5"
                                font.pixelSize: 15
                                elide: Text.ElideRight
                                width: parent.width
                            }
                        }
                        MouseArea {
                            anchors.fill: parent
                            onClicked: hud.activateAction(act.key)
                        }
                    }
                }
            }
        }
    }
    Item {
        objectName: "trackSheet"
        anchors.fill: parent
        visible: hud.sheet !== ""
        Rectangle {
            anchors.fill: parent
            color: "#70000000"
            MouseArea {
                anchors.fill: parent
                onClicked: hud.closeSheet()
            }
        }
        Rectangle {
            id: panel
            anchors.right: parent.right
            anchors.rightMargin: 56
            anchors.top: parent.top
            anchors.bottom: parent.bottom
            anchors.topMargin: 55
            anchors.bottomMargin: 55
            width: 560
            color: "#fc151619"
            radius: 30
            border.width: 1
            border.color: "#484a4f"
            MouseArea {
                anchors.fill: parent
            } // absorb clicks in unused panel space
            Item {
                id: heading
                anchors.left: parent.left
                anchors.top: parent.top
                anchors.right: parent.right
                anchors.margins: 34
                height: 165
                Text {
                    text: hud.sheet === "episodes" ? qsTranslate("Nachtzaal", "DEZELFDE SERIE") : qsTranslate("Nachtzaal", "AFSPEELOPTIES")
                    color: "#bbc0c6"
                    font.bold: true
                    font.pixelSize: 15
                    font.letterSpacing: 2.6
                }
                Text {
                    y: 35
                    text: hud.sheet === "episodes" ? qsTranslate("Nachtzaal", "Afleveringen") : hud.sheet === "audio" ? qsTranslate("Nachtzaal", "Audiotaal") : qsTranslate("Nachtzaal", "Ondertitels")
                    color: "white"
                    font.pixelSize: 42
                    font.weight: Font.Bold
                }
                Text {
                    y: 96
                    width: parent.width
                    text: hud.sheet === "episodes" ? qsTranslate("Nachtzaal", "In dit seizoen") : hud.title
                    textFormat: Text.PlainText
                    color: "#c4c6cb"
                    font.pixelSize: 21
                    elide: Text.ElideRight
                }
                Rectangle {
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.bottom: parent.bottom
                    height: 1
                    color: "#383b40"
                }
            }
            ListView {
                id: choices
                objectName: "trackChoices"
                anchors.left: heading.left
                anchors.right: heading.right
                anchors.top: heading.bottom
                anchors.topMargin: 20
                anchors.bottom: foot.top
                anchors.bottomMargin: 14
                clip: true
                spacing: 8
                model: hud.currentOptions
                currentIndex: hud.sheetIndex
                highlightMoveDuration: 90
                boundsBehavior: Flickable.StopAtBounds
                delegate: Rectangle {
                    id: option
                    required property var modelData
                    required property int index
                    objectName: "trackOption" + index
                    width: choices.width
                    height: 85
                    radius: 16
                    readonly property bool chosen: hud.sheetIndex === index
                    readonly property bool checked: hud.selectedRow(hud.sheet) === index
                    color: chosen ? "#f2f3f5" : "#23252a"
                    readonly property string rowTitle: modelData.title || qsTranslate("Nachtzaal", "Aflevering")
                    readonly property string rowDetail: hud.sheet === "episodes" ? hud.episodeSubtitle(modelData) : (modelData.subtitle || "")
                    Accessible.role: hud.sheet === "episodes" ? Accessible.Button : Accessible.RadioButton
                    Accessible.name: rowTitle + " · " + rowDetail
                    Accessible.checked: checked
                    Accessible.focused: chosen && hud.visible && hud.sheet !== ""
                    Accessible.focusable: true
                    Accessible.onPressAction: hud.selectSheet(index)
                    Column {
                        anchors.left: parent.left
                        anchors.leftMargin: 20
                        anchors.right: tick.left
                        anchors.rightMargin: 10
                        anchors.verticalCenter: parent.verticalCenter
                        spacing: 4
                        Text {
                            objectName: "trackLabel" + option.index
                            text: option.rowTitle
                            textFormat: Text.PlainText
                            font.pixelSize: 24
                            font.weight: Font.DemiBold
                            color: option.chosen ? "#111214" : "#f4f4f5"
                            width: parent.width
                            elide: Text.ElideRight
                        }
                        Text {
                            text: option.rowDetail
                            textFormat: Text.PlainText
                            font.pixelSize: 17
                            color: option.chosen ? "#45484f" : "#b7bbc3"
                            width: parent.width
                            elide: Text.ElideRight
                        }
                    }
                    Rectangle {
                        id: tick
                        anchors.right: parent.right
                        anchors.rightMargin: 22
                        anchors.verticalCenter: parent.verticalCenter
                        width: 24
                        height: 24
                        radius: 12
                        color: option.checked ? "#FF5C4D" : "transparent"
                        border.width: option.checked ? 0 : 2
                        border.color: option.chosen ? "#9c9fa5" : "#60636b"
                        Text {
                            anchors.centerIn: parent
                            visible: option.checked
                            text: "✓"
                            font.bold: true
                            font.pixelSize: 17
                            color: "#141414"
                        }
                    }
                    MouseArea {
                        anchors.fill: parent
                        onClicked: hud.selectSheet(option.index)
                    }
                }
            }
            Text {
                anchors.centerIn: choices
                visible: choices.count === 0
                text: hud.sheet === "episodes" ? (hud.episodeOptionsLoading ? qsTranslate("Nachtzaal", "Afleveringen ophalen…") : qsTranslate("Nachtzaal", "Geen afleveringen beschikbaar.")) : qsTranslate("Nachtzaal", "Geen sporen beschikbaar.")
                color: "#c1c4cb"
                font.pixelSize: 22
            }
            Text {
                id: foot
                anchors.left: heading.left
                anchors.bottom: parent.bottom
                anchors.bottomMargin: 29
                text: hud.sheet === "episodes" ? qsTranslate("Nachtzaal", "↑ ↓   Kiezen      OK   Afspelen      ‹   Terug") : qsTranslate("Nachtzaal", "↑ ↓   Kiezen      OK   Toepassen      ‹   Terug")
                color: "#b9bdc4"
                font.pixelSize: 18
            }
        }
    }
}
