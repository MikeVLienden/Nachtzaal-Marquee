import QtQuick
import QtQml.Models
import QtQuick.Window
import QtQuick.Controls
import QtMultimedia

Window {
    id: win
    title: "Marquee"
    objectName: "marqueeWindow"
    width: 1280
    height: 720
    minimumWidth: 720
    minimumHeight: 405
    color: "black"
    visible: true
    visibility: windowed ? Window.Windowed : Window.FullScreen
    // Use the same high-contrast field on all TV setups instead of the desktop theme's thin focus cue.
    component TVField: TextField {
        id: field
        implicitHeight: 60
        verticalAlignment: TextInput.AlignVCenter
        leftPadding: 19
        rightPadding: 19
        color: "#f5f5f6"
        placeholderTextColor: "#bfc0c8"
        selectionColor: "#ff7163"
        selectedTextColor: "#111"
        Accessible.name: placeholderText
        background: Rectangle {
            radius: 12
            color: field.activeFocus ? "#292a33" : "#1c1d24"
            border.color: field.activeFocus ? "#f7f7fa" : "#51535d"
            border.width: field.activeFocus ? 3 : 1
        }
    }
    readonly property string releaseVersion: hub ? hub.appVersion : ""
    readonly property var filmEngine: typeof filmOSPlayer === "undefined" ? null : filmOSPlayer
    readonly property bool externalPlayback: filmEngine !== null
    readonly property var video: externalPlayback ? filmEngine : embeddedVideo
    property var tabs: ["Home", qsTranslate("Nachtzaal", "Films"), qsTranslate("Nachtzaal", "Series"), qsTranslate("Nachtzaal", "Instellingen")]
    readonly property int powerIndex: tabs.length
    readonly property int settingsTab: tabs.length - 1
    property string libraryQuery: ""
    property string librarySearchDraft: ""
    readonly property bool directionalSort: group === "films" || group === "series"
    readonly property var libraryFilters: [directionalSort ? librarySortButton : sorts[sortMode], seen[seenMode], genre || "Genre", qsTranslate("Nachtzaal", "Verras me"), qsTranslate("Nachtzaal", "Zoeken") + (libraryQuery ? " · " + (libraryQuery.length > 24 ? libraryQuery.slice(0, 23) + "…" : libraryQuery) : "")].concat(libraryQuery ? [qsTranslate("Nachtzaal", "Wissen")] : [])
    function openLibrarySearch() {
        if (!libraryRoot)
            return
        librarySearchDraft = libraryQuery
        searchBoard.open()
    }
    function dismissSearch() {
        searchBoard.close()
        if (libraryRoot) {
            zone = "filters"
            pos = 4
            focusRoot()
        } else
            focusSearch(false)
    }
    function updateLibrarySearch(term) {
        if (!libraryRoot)
            return
        libraryQuery = term
        listing = []
        pos = 4
        zone = "filters"
        focusRoot()
        loadGroup(group, "", term)
    }
    readonly property int bodyLeft: 138
    readonly property int bodyWidth: canvas.width - bodyLeft - 48
    property var railReturn: null
    function focusSearch(openKeyboard) {
        if (mode !== "search" || !hub.connected)
            return
        zone = "input"
        search.forceActiveFocus()
        if (openKeyboard)
            searchBoard.open()
    }
    function insertSearchText(text) {
        const printable = String(text).replace(/[\u0000-\u001f\u007f-\u009f]/g, "")
        const next = Array.from((libraryRoot ? librarySearchDraft : search.text) + printable).slice(0, searchBoard.maxQuery).join("")
        if (libraryRoot)
            librarySearchDraft = next
        else
            search.text = next
    }
    function eraseSearchText() {
        const next = Array.from(libraryRoot ? librarySearchDraft : search.text).slice(0, -1).join("")
        if (libraryRoot)
            librarySearchDraft = next
        else
            search.text = next
    }
    function focusRail() {
        if (zone !== "header")
            railReturn = {
                tab: tab,
                mode: mode,
                zone: zone
            }
        zone = "header"
        nav = tab
        focusRoot()
    }
    property int tab: 0
    property int nav: 0
    property string mode: "home"
    property string zone: "header"
    property string returnZone: "header"
    property bool busy: false
    property string message: ""
    property var listing: []
    property var shelves: []
    property int shelf: 0
    property int col: 0
    property int pos: 0
    readonly property int rowLen: Math.max(1, Math.floor(grid.width / grid.cellWidth))
    property string group: ""
    property string folder: ""
    property string caption: ""
    property var trail: []
    property var hero: ({})
    property var detail: ({})
    property var nextEpisode: ({})
    property var activeTitle: ({})
    property string framing: ""
    property var choices: []
    property string codeHint: ""
    property string codeLabel: ""
    property int previousPos: 0
    property bool returnPrompt: false
    property int returnChoice: 0
    property int settingsScroll: 0
    property bool doLogoutPlex: false
    property bool startRequested: false
    property var extSubs: []
    property string cue: ""
    property bool playback: false
    property bool playerLoading: false
    property bool pendingStart: false
    property int seekAttempts: 0
    property int pendingSeek: 0
    property bool started: false
    property string playerTitle: ""
    // While preparing HDMI, the real MediaPlayer remains stopped. No audio,
    // media timeline or watched/progress report starts underneath the slate.
    property bool startupHold: false
    property bool syncingDisplay: false
    property double startupAt: 0
    property bool sortDescending: false
    readonly property string sortArrow: sortDescending ? "↓" : "↑"
    readonly property string librarySortButton: (qsTranslate("Nachtzaal", "Sorteren")) + " " + sortArrow
    property int sortMode: 0
    property int seenMode: 0
    property string genre: ""
    property bool nativeBusy: false
    property bool restoreFull: false
    property int settingsSection: 0
    property int accountOriginTab: 3
    property int accountOriginRow: 0
    property bool accountFromRows: false
    property var memories: ({})
    readonly property bool libraryRoot: mode === "grid" && (group === "films" || group === "series") && hub.connected
    readonly property int libraryColumns: Math.max(5, Math.round((bodyWidth - 12) / 210))
    readonly property real uiZoom: showMarqueePlayer ? 1.0 : 0.75
    function rowAt(rows, i) {
        return !rows ? null : typeof rows.get === "function" ? rows.get(i) : rows[i]
    }
    function showLibraryTop() {
        if (libraryRoot)
            Qt.callLater(() => {
                if (libraryRoot && zone !== "content")
                    library.showHeading()
            })
    }
    function restoreLibraryPosition(i) {
        if (libraryRoot)
            Qt.callLater(() => {
                if (libraryRoot && zone === "content")
                    library.reveal(i)
            })
    }
    // A preview is not a D-pad focus change. Qt can deliver hover merely because an
    // asynchronous grid appeared under the stationary (hidden) mouse.
    property var pointerPeek: null
    readonly property var homeHero: mode === "home" && pointerPeek ? pointerPeek : hero
    component RankingLabel: Text {
        property var ranking: ({})
        readonly property bool hasRanking: !!ranking.source
        visible: hasRanking
        text: ranking.source === "rt-audience" ? qsTranslate("Nachtzaal", "Sorteerscore: %1% · Rotten Tomatoes (publiek)").arg(ranking.score) : ranking.source === "jellyfin-critic" ? qsTranslate("Nachtzaal", "Sorteerscore: %1% · Jellyfin (critici)").arg(ranking.score) : ""
        textFormat: Text.PlainText
        font.pixelSize: 17
        font.bold: true
        color: "#e6e9f1"
    }
    function clearPointerPeek() {
        pointerPeek = null
    }
    onZoneChanged: clearPointerPeek()
    function pointTitle(row, railIndex, index) {
        if (!hub.pointerCanPreview())
            return
        if (zone !== "content") {
            pointerPeek = row
            return
        }
        if (railIndex >= 0) {
            if (shelf === railIndex && col === index)
                return
            shelf = railIndex
            col = index
        } else {
            if (pos === index)
                return
            pos = index
        }
        orientHero()
    }
    function leaveTitle(row) {
        if (pointerPeek && row && pointerPeek.id === row.id)
            pointerPeek = null
    }

    // The open TV screen may keep a bounded set of *already decoded*, authorized
    // Plex pixmaps alive across tab navigation. No HTTP body cache override:
    // new relay GETs still obey no-cache; no-store and unversioned assets never enter.
    property int artworkSession: hub ? hub.artworkSession : -1
    onArtworkSessionChanged: {
        if (retainedArt)
            retainedArt.clear()
        watchChanges = ({})
        watchBusy = ""
        subtitlePick = ({})
    }
    ListModel {
        id: retainedArt
        objectName: "retainedPlexPixmaps"
    }
    function pruneArt() {
        for (let i = retainedArt.count - 1; i >= 0; i--)
            if (!hub.mayRetainArtwork(retainedArt.get(i).address))
                retainedArt.remove(i)
    }
    function keepArt(url, requested, pixelsW, pixelsH) {
        if (!hub || !url || !hub.mayRetainArtwork(url) || pixelsW < 1 || pixelsH < 1)
            return
        const weight = Math.ceil(pixelsW * pixelsH * 4 * Screen.devicePixelRatio * Screen.devicePixelRatio)
        if (weight > 128 * 1024 * 1024)
            return
        let size = 0
        for (let i = 0; i < retainedArt.count; i++) {
            const r = retainedArt.get(i)
            if (r.address === url && r.wantedWidth === requested) {
                if (i + 1 < retainedArt.count)
                    retainedArt.move(i, retainedArt.count - 1, 1)
                return
            }
            size += r.cost
        }
        while (retainedArt.count && (retainedArt.count >= 96 || size + weight > 128 * 1024 * 1024)) {
            size -= retainedArt.get(0).cost
            retainedArt.remove(0)
        }
        retainedArt.append({
            address: url,
            wantedWidth: requested,
            cost: weight
        })
    }
    Item {
        visible: false
        Repeater {
            model: retainedArt
            delegate: Image {
                required property string address
                required property int wantedWidth
                visible: false
                asynchronous: true
                cache: true
                fillMode: Image.PreserveAspectCrop
                sourceSize.width: wantedWidth
                source: address
            }
        }
    }

    readonly property string languageTitle: qsTranslate("Nachtzaal", "Taal")
    readonly property string sourcePreferenceTitle: qsTranslate("Nachtzaal", "Voorkeur Afspelen Content")
    readonly property bool networkFiles: hub.networkFilesAvailable === true
    readonly property bool canChooseSource: hub.hasPlex && hub.hasJellyfin
    property string networkKind: "smb"
    onCanChooseSourceChanged: {
        if (canChooseSource)
            return
        if (sourcePreferenceSheet.visible)
            sourcePreferenceSheet.reject()
        if (mode === "settings" && settingsSection === 0 && zone === "settingsRows" && pos > 1)
            pos = 1
    }
    readonly property string providerLinkedLabel: qsTranslate("Nachtzaal", "Verbonden · Koppeling Wijzigen")
    readonly property string audioSearchLabel: qsTranslate("Nachtzaal", "HDMI-audioapparaten zoeken…")
    readonly property string providerUnlinkedLabel: qsTranslate("Nachtzaal", "Niet Verbonden · Account Koppelen")
    readonly property string providerLoginLabel: qsTranslate("Nachtzaal", "Inloggen")
    readonly property string providerCodeLabel: qsTranslate("Nachtzaal", "Code Connect")
    readonly property var sourcePreferenceValues: ["plex", "jellyfin", "auto"]
    property var settingSections: [
        {
            title: qsTranslate("Nachtzaal", "Servers"),
            icon: 6,
            hint: canChooseSource ? qsTranslate("Nachtzaal", "Beheer je eigen bibliotheken en kies welke bron bij dubbele titels voorrang krijgt.") : qsTranslate("Nachtzaal", "Koppel of beheer je Plex- en Jellyfin-bibliotheken."),
            rows: [[0, "Jellyfin", hub.hasJellyfin ? providerLinkedLabel : providerUnlinkedLabel], [1, "Plex", hub.hasPlex ? providerLinkedLabel : providerUnlinkedLabel], ...(canChooseSource ? [[2, sourcePreferenceTitle, qsTranslate("Nachtzaal", "Kies Plex, Jellyfin of Automatisch als voorkeurskeuze.")]] : []), ...(networkFiles ? [[30, "SMB", hub.hasSmb ? providerLinkedLabel : qsTranslate("Nachtzaal", "Netwerkmap Koppelen")], [31, "NFS", hub.hasNfs ? providerLinkedLabel : qsTranslate("Nachtzaal", "Netwerkmap Koppelen")]] : [])]
        },
        {
            key: "general",
            title: qsTranslate("Nachtzaal", "Instellingen"),
            icon: 5,
            hint: qsTranslate("Nachtzaal", "Kies de interfacetaal en audio-uitvoer."),
            rows: [[19, languageTitle, hub.interfaceLanguage === "en" ? "English" : "Nederlands"], ...(filmOSPlayer && filmOSPlayer.audioSettingsAvailable ? [[21, audioDeviceLabel(), filmOSPlayer.audioDevice || "PulseAudio / PCM"], [22, "Audio Passthrough", audioTierLabel(0) + " / " + audioTierLabel(1)]] : [])]
        },
        ...(hub.maintenanceAvailable ? [
                {
                    key: "backup",
                    title: qsTranslate("Nachtzaal", "Back-up & Herstel"),
                    icon: 5,
                    hint: qsTranslate("Nachtzaal", "Bewaar je instellingen en serverkoppelingen in een versleutelde back-up."),
                    rows: [[26, qsTranslate("Nachtzaal", "Back-up Maken"), ""], [27, qsTranslate("Nachtzaal", "Back-up Terugzetten"), ""]]
                },
                {
                    key: "updates",
                    title: qsTranslate("Nachtzaal", "Software-updates"),
                    icon: 5,
                    hint: qsTranslate("Nachtzaal", "Bekijk en installeer beschikbare Marquee-versies."),
                    rows: [[28, qsTranslate("Nachtzaal", "Marquee Bijwerken"), qsTranslate("Nachtzaal", "Versie %1").arg(win.releaseVersion)]]
                }
            ] : []), ...(networkFiles ? [
                {
                    key: "metadata",
                    title: qsTranslate("NachtzaalMetadata", "Metadata Scraper Instellingen"),
                    icon: 5,
                    hint: qsTranslate("Nachtzaal", "Lokale NFO-bestanden en optionele online metadata."),
                    rows: [[32, qsTranslate("NachtzaalMetadata", "Metadata Scraper Instellingen"), hub.smbMetadataProvider === "omdb" ? "OMDb" : qsTranslate("Nachtzaal", "Alleen Lokaal")]]
                }
            ] : []),
        {
            key: "about",
            title: qsTranslate("Nachtzaal", "Over Marquee"),
            icon: 5,
            hint: (qsTranslate("Nachtzaal", "Je thuisbioscoop, gebouwd voor Nachtzaal.")),
            rows: [[16, qsTranslate("Nachtzaal", "Over deze versie"), ""], [25, "Debug Shell", "Ctrl+Alt+F2"], [24, qsTranslate("Nachtzaal", "Marquee Opnieuw Opstarten"), ""]]
        }
    ]
    property string infoHeading: ""
    property string infoBody: ""
    function helpCard(title, body) {
        infoHeading = title
        infoBody = body
        infoDialog.open()
    }
    property var sorts: ["A–Z", qsTranslate("Nachtzaal", "Toegevoegd"), qsTranslate("Nachtzaal", "Jaar"), qsTranslate("Nachtzaal", "Waardering")]
    property var seen: [qsTranslate("Nachtzaal", "Alle"), qsTranslate("Nachtzaal", "Onbekeken"), qsTranslate("Nachtzaal", "Bekeken")]
    function status(s) {
        message = qsTranslate("Nachtzaal", s || "")
        notice.restart()
    }
    function focusRoot() {
        canvas.forceActiveFocus()
    }
    function setsheet() {
        hub.browseOptions(sortMode, seenMode, genre, sortDescending)
    }
    function loadGroup(g, who, query) {
        group = g
        folder = who || ""
        busy = true
        setsheet()
        hub.fetch(g, folder, query || "", 0)
    }
    function reloadHome() {
        busy = true
        hub.home()
    }
    function cancelLoading() {
        if (playerLoading) {
            playerLoading = false
            if (typeof hub.cancelPendingPlay === "function")
                hub.cancelPendingPlay()
        }
    }
    // Afsluiten is an action, not a browsing page. Highlighting it never sends a power command.
    function selectHeader(i, pressed) {
        if (i === tab && zone !== "header") {
            if (pressed && trail.length)
                activateTab(i)
            else
                focusRail()
            return
        }
        if (i === powerIndex) {
            nav = i
            zone = "header"
            focusRoot()
            if (pressed && !powerDialog.visible)
                powerDialog.open()
        } else if (nav !== i || zone !== "header")
            activateTab(i)
    }
    function activateTab(i) {
        cancelLoading()
        railReturn = null
        searchBoard.close()
        clearPointerPeek()
        if (!trail.length && ((tab === 1 && group === "films") || (tab === 2 && group === "series")) && mode === "grid") {
            const mem = Object.assign({}, memories)
            mem[tab] = snapshot()
            memories = mem
        }
        hub.cancelBrowse()
        busy = false
        message = ""
        notice.stop()
        searchNoMatches = false
        submittedSearch = ""
        changeHero.stop()
        nav = tab = i
        trail = []
        pos = col = shelf = 0
        framing = ""
        detail = ({})
        hero = ({})
        listing = []
        group = folder = ""
        genre = ""
        sortMode = seenMode = 0
        sortDescending = false
        libraryQuery = ""
        librarySearchDraft = ""
        mode = ["home", "grid", "grid", "settings"][i]
        caption = tabs[i]
        zone = "header"
        focusRoot()
        if ((i === 1 || i === 2) && hub.connected && memories[i] && (memories[i].listing.length || memories[i].libraryQuery)) {
            const x = memories[i]
            libraryQuery = x.libraryQuery
            listing = x.listing
            group = x.group
            folder = x.folder
            pos = x.pos
            genre = x.genre
            sortMode = x.sort
            sortDescending = !!x.sortDescending
            seenMode = x.seen
            hero = x.hero
            showLibraryTop()
            return
        }
        if (i === 0) {
            if (hub.connected)
                reloadHome()
            else
                shelves = []
        } else if (i === 1 || i === 2) {
            group = i === 1 ? "films" : "series"
            folder = ""
            if (hub.connected)
                loadGroup(group, "", "")
        }
    }
    function orientHero() {
        if (zone === "header")
            return
        const r = selected()
        if (r) {
            activeTitle = r
            changeHero.restart()
        }
    }
    function selected() {
        if (mode === "home") {
            const s = shelves[shelf]
            return s && s.items ? s.items[col] : null
        }
        return rowAt(listing, pos)
    }
    property var personRecord: ({})
    property var personProfile: ({})
    property int personIndex: -1
    property int personSeq: 0
    property string personTicket: ""
    property bool personLoading: false
    property int castIndex: 0
    function showPerson(row) {
        if (!row || !row.actorId || typeof hub.loadPerson !== "function")
            return
        const at = filmDetail.people.indexOf(row)
        if (at >= 0) {
            castIndex = at
            pos = 5
            zone = "content"
        }
        trail = trail.concat([snapshot()])
        personRecord = row
        personProfile = ({})
        personIndex = -1
        personTicket = String(++personSeq)
        personLoading = true
        mode = "person"
        zone = "content"
        focusRoot()
        hub.loadPerson(personTicket, row.actorId, row.name || "", row.rawPhoto || "")
    }
    function snapshot() {
        return {
            libraryQuery: libraryQuery,
            personRecord: personRecord,
            personProfile: personProfile,
            personIndex: personIndex,
            personTicket: personTicket,
            personLoading: personLoading,
            castIndex: castIndex,
            tab: tab,
            mode: mode,
            zone: zone,
            listing: listing,
            shelves: shelves,
            shelf: shelf,
            col: col,
            pos: pos,
            group: group,
            folder: folder,
            caption: caption,
            hero: hero,
            detail: detail,
            genre: genre,
            sort: sortMode,
            sortDescending: sortDescending,
            seen: seenMode
        }
    }
    // Cancel when leaving the account flow, regardless of how navigation got there.
    readonly property bool inAccountFlow: ["login", "plexlogin", "networklogin", "pair", "plexchoice"].includes(mode)
    onInAccountFlowChanged: if (!inAccountFlow && hub) {
        hub.cancelPair()
        pairReturnMode = ""
        password.text = ""
        plexToken.text = ""
        networkForm.clearSecret()
    }
    function pop() {
        if (zone === "header" && nav === powerIndex) {
            nav = tab
            focusRoot()
            return
        }
        if (playerLoading) {
            cancelLoading()
            return
        }
        if (playback) {
            stopPlay()
            return
        }
        if (mode === "settings" && zone === "settingsRows") {
            zone = "content"
            pos = 0
            focusRoot()
            return
        }
        if (mode === "settings" && zone === "content") {
            zone = "header"
            focusRoot()
            return
        }
        if (["pair", "plexchoice"].includes(mode) && pairReturnMode) {
            hub.cancelPair()
            busy = false
            mode = pairReturnMode
            pairReturnMode = ""
            zone = "form"
            if (mode === "plexlogin")
                plexPair.forceActiveFocus()
            else
                quickLogin.forceActiveFocus()
            return
        }
        if (inAccountFlow) {
            activateTab(accountOriginTab)
            if (accountFromRows) {
                zone = "settingsRows"
                pos = accountOriginRow
            } else
                enterContent()
            focusRoot()
            return
        }
        if (trail.length) {
            const a = trail.slice()
            const x = a.pop()
            trail = a
            hub.cancelBrowse()
            busy = false
            tab = nav = x.tab
            mode = x.mode
            libraryQuery = x.libraryQuery
            listing = x.listing
            shelves = x.shelves
            shelf = x.shelf
            col = x.col
            pos = x.pos
            group = x.group
            folder = x.folder
            caption = x.caption
            hero = x.hero
            detail = x.detail
            personRecord = x.personRecord
            personProfile = x.personProfile
            personIndex = x.personIndex
            personTicket = x.personTicket
            personLoading = x.personLoading
            castIndex = x.castIndex
            genre = x.genre
            sortMode = x.sort
            sortDescending = !!x.sortDescending
            seenMode = x.seen
            zone = x.zone
            focusRoot()
            restoreLibraryPosition(pos)
            return
        }
        if (libraryRoot && zone !== "header") {
            zone = zone === "content" ? "filters" : "header"
            pos = 0
            nav = tab
            library.showHeading()
            focusRoot()
            return
        }
        if (tab !== 0) {
            activateTab(0)
            return
        }
        zone = "header"
        nav = tab
        focusRoot()
    }
    function openItem(x) {
        if (!x)
            return
        if (mode === "home" && shelves[shelf] && shelves[shelf].key === "resume" && ['Episode', 'Movie', 'Video'].includes(x.type)) {
            beginPlay(x, false)
            return
        }
        trail = trail.concat([snapshot()])
        detail = x
        hero = x
        caption = x.title
        if (['Series', 'Season', 'CollectionFolder', 'Folder', 'BoxSet', 'UserView'].includes(x.type)) {
            mode = "grid"
            zone = "content"
            listing = []
            pos = 0
            loadGroup('children', x.id, '')
            return
        }
        mode = "detail"
        zone = "content"
        pos = 0
        castIndex = 0
        focusRoot()
    }
    function beginPlay(x, fromZero) {
        beginPlayFromBrowse(x, fromZero, x)
    }
    function beginPlayFromBrowse(x, fromZero, browseRow) {
        if (playerLoading || !mayPlayVideo)
            return
        nextEpisode = ({})
        episodeShelf = []
        episodeShelfLoading = false
        previousEpisodePending = false
        resumeNeedsAction = false
        episodeTicket++
        playingRow = browseRow
        activeTitle = x
        pendingStart = fromZero || !hub.resumeTitles
        playerLoading = true
        const requested = subtitlePick[x.id] || ""
        if (requested && typeof hub.preparePlayWithSubtitle === "function")
            hub.preparePlayWithSubtitle(x.id, x.copies || [], requested, typeof video.chooseSubtitleStream === "function")
        else if (typeof hub.preparePlayWithCopies === "function")
            hub.preparePlayWithCopies(x.id, x.copies || [])
        else
            hub.preparePlay(x.id)
    }
    property var playingRow: ({})
    property string resolvedPlaybackId: ""
    property int episodeTicket: 0
    property var episodeShelf: []
    property bool episodeShelfLoading: false
    property bool previousEpisodePending: false
    property bool ownedWindowFocus: false
    property bool resumeNeedsAction: false
    readonly property bool separatePlayerWindow: externalPlayback && video.ownsSeparateWindow === true
    readonly property bool showMarqueePlayer: playback && !(separatePlayerWindow && video.hadesPresentation === true)
    readonly property bool mayPlayVideo: visibility !== Window.Hidden && visibility !== Window.Minimized && (separatePlayerWindow || !ownedWindowFocus || active)
    onActiveChanged: {
        if (active)
            ownedWindowFocus = true
        else if (ownedWindowFocus && !separatePlayerWindow)
            holdBackgroundVideo()
    }
    onVisibilityChanged: if (win.visibility === Window.Hidden || win.visibility === Window.Minimized)
        holdBackgroundVideo()
    function holdBackgroundVideo() {
        if (!playback && !playerLoading)
            return
        const wasPlaying = playback && nativeVideoPlaying
        resumeNeedsAction = true
        if (!playback)
            return
        tvPlayer.abortSeek()
        if (wasPlaying) {
            video.pause()
            if (started)
                hub.report("/Progress", Math.round(video.position), true)
        }
    }
    function loadEpisodeShelf() {
        if (!playback || playingRow.type !== "Episode" || episodeShelf.length || episodeShelfLoading)
            return
        if (typeof hub.lookupEpisodeShelf !== "function")
            return
        episodeShelfLoading = true
        hub.lookupEpisodeShelf(episodeTicket, resolvedPlaybackId)
    }
    function pickEpisode(row) {
        if (!playback || playerLoading || !mayPlayVideo || !row || !row.id || row.id === resolvedPlaybackId || !episodeShelf.some(x => x.id === row.id))
            return
        playSibling(row)
    }
    property bool closingVideo: false
    function stopPlay() {
        if (!playback || closingVideo)
            return
        closingVideo = true
        startProbe.stop()
        try {
            if (started)
                hub.report("/Stopped", Math.round(video.position), video.playbackState !== MediaPlayer.PlayingState)
            // Keep the cadence lease until the decoder/audio and the source are
            // detached. Toggling playback first releases the lease synchronously.
            video.stop()
            video.source = ""
            if (!externalPlayback && typeof hub.playbackVideoOutput === "function")
                video.videoOutput = hub.playbackVideoOutput("", screen, screen.videoSink)
            tvPlayer.teardown()
            playback = false
            startupHold = false
            syncingDisplay = false
            started = false
            episodeShelf = []
            episodeShelfLoading = false
            previousEpisodePending = false
            cue = ""
            extSubs = []
            pendingSeek = 0
            zone = returnZone
            pos = previousPos
            focusRoot()
        } finally {
            closingVideo = false
        }
    }
    function resolveNext() {
        if (playingRow.type !== "Episode")
            return
        if (typeof hub.lookupNextEpisode === "function")
            hub.lookupNextEpisode(episodeTicket, resolvedPlaybackId)
    }
    function playPreviousFromShelf() {
        previousEpisodePending = false
        const index = episodeShelf.findIndex(row => row.id === resolvedPlaybackId)
        const row = index > 0 ? episodeShelf[index - 1] : null
        if (row && row.id && row.available !== false)
            playSibling(row)
        else
            status(qsTranslate("Nachtzaal", "Geen vorige aflevering beschikbaar."))
    }
    function skipEpisode(offset) {
        if (playerLoading || playingRow.type !== "Episode")
            return
        if (offset < 0) {
            if (!playback)
                return
            if (episodeShelf.length || typeof hub.lookupEpisodeShelf !== "function") {
                playPreviousFromShelf()
                return
            }
            previousEpisodePending = true
            loadEpisodeShelf()
            return
        }
        if (!nextEpisode.id) {
            status(qsTranslate("Nachtzaal", "Geen volgende aflevering beschikbaar."))
            return
        }
        playSibling(nextEpisode)
    }
    function playSibling(row) {
        if (!mayPlayVideo || !row || !row.id || playerLoading)
            return
        if (playback && typeof hub.episodeTransition === "function")
            hub.episodeTransition()
        stopPlay()
        // Restore the selection within the same season when it exists in the list.
        // Coming from Verder kijken, keep Home as the place Back returns to.
        let browseRow = row
        if (mode === "detail" && trail.length && detail.id === playingRow.id) {
            const t = trail.slice(), ctx = t[t.length - 1], rows = ctx.listing || []
            const dest = ctx.group === "children" ? rows.findIndex(x => x.id === row.id || (x.copies || []).includes(row.id)) : -1
            if (dest >= 0) {
                browseRow = rows[dest]
                t[t.length - 1] = Object.assign({}, ctx, {
                    pos: dest,
                    hero: browseRow
                })
                trail = t
            }
            detail = browseRow
            hero = browseRow
            caption = browseRow.title
            pos = 0
        }
        // Keep playback on the resolved provider, but track the merged row for Back.
        beginPlayFromBrowse(row, false, browseRow)
    }
    property string pairReturnMode: ""
    property int providerIndex: 0
    property string plexChoiceError: ""
    function connectProvider(index) {
        providerIndex = index
        if (index === 0)
            plexLoginPage()
        else if (index === 1)
            loginPage()
        else if (networkFiles)
            networkLoginPage(index === 2 ? "smb" : "nfs")
    }
    property var watchChanges: ({})
    property var subtitlePick: ({})
    property var subtitleMenuRows: []
    function pickFilmSubtitle() {
        if (!filmDetail.canChooseSubtitle)
            return
        subtitleMenuRows = [
            {
                key: "",
                label: qsTranslate("Nachtzaal", "Automatisch")
            },
            {
                key: "off",
                label: qsTranslate("Nachtzaal", "Uit")
            }
        ].concat(filmDetail.subtitleOptions)
        const ix = subtitleMenuRows.findIndex(x => x.key === (subtitlePick[detail.id] || ""))
        subtitleSheet.open(qsTranslate("Nachtzaal", "Ondertitels"), subtitleMenuRows.map(x => x.label), ix)
    }
    property string watchBusy: ""
    function toggleFilmWatched() {
        if (watchBusy || !filmDetail.canMark || typeof hub.markPlexWatched !== "function")
            return
        watchBusy = detail.id
        hub.markPlexWatched(detail.id, !filmDetail.watched)
    }
    function librarySortOptions() {
        const labels = ["A–Z", qsTranslate("NachtzaalLibrary", "Toegevoegd"), qsTranslate("Nachtzaal", "Jaar"), qsTranslate("Nachtzaal", "Waardering")]
        if (sortMode === 0 && sortDescending)
            labels[0] = "Z–A"
        labels[sortMode] += " " + sortArrow
        return labels
    }
    function execute() {
        if (zone === "header") {
            if (nav === powerIndex)
                selectHeader(nav, true)
            else
                enterContent()
            return
        }
        if (mode === "settings") {
            if (zone === "content") {
                zone = "settingsRows"
                pos = 0
            } else {
                const row = settingSections[settingsSection].rows[pos]
                if (row)
                    settingsAction(row[0])
            }
            return
        }
        if (mode === "plexchoice") {
            if (!busy && pos < choices.length) {
                plexChoiceError = ""
                busy = true
                hub.choosePlex(pos)
            }
            return
        }
        if (mode === "pair") {
            pop()
            return
        }
        if (mode === "detail") {
            if (pos === 0)
                beginPlay(detail, false)
            else if (pos === 1)
                beginPlay(detail, true)
            else if (pos === 3)
                toggleFilmWatched()
            else if (pos === 4)
                pickFilmSubtitle()
            else if (pos === 5)
                showPerson(filmDetail.people[castIndex])
            else
                pop()
            return
        }
        if (mode === "person") {
            if (personIndex < 0)
                pop()
            else
                openItem(personPage.titles[personIndex])
            return
        }
        if (zone === "filters") {
            if (pos < 3) {
                const isLibrarySort = pos === 0 && directionalSort
                const options = isLibrarySort ? librarySortOptions() : pos === 0 ? sorts : pos === 1 ? seen : [qsTranslate("Nachtzaal", "Alle genres")].concat(hub.genres())
                const heading = isLibrarySort ? (qsTranslate("Nachtzaal", "Sorteer titels")) : [qsTranslate("Nachtzaal", "Sorteer titels"), qsTranslate("Nachtzaal", "Kijkstatus"), "Genre"][pos]
                filterSheet.open(heading, options, pos === 0 ? sortMode : pos === 1 ? seenMode : Math.max(0, options.indexOf(genre)))
            } else if (pos === 4)
                openLibrarySearch()
            else if (pos === 5 && libraryQuery)
                updateLibrarySearch("")
            else if (pos === 3 && listing.length)
                openItem(rowAt(listing, Math.floor(Math.random() * listing.length)))
            return
        }

        if (mode === "search" && zone === "input") {
            focusSearch(true)
            return
        }
        if (zone === "empty") {
            if (!hub.connected)
                connectProvider(providerIndex)
            else if (mode === "home")
                reloadHome()
            else if (group)
                loadGroup(group, folder, "")
            return
        }
        openItem(selected())
    }
    function enterContent() {
        const prior = railReturn
        railReturn = null
        if (prior && prior.tab === tab && prior.mode === mode && (prior.zone !== "content" || mode !== "home" || shelves.length)) {
            zone = prior.zone === "empty" && mode === "home" && shelves.length ? "content" : prior.zone
            if (zone === "input")
                focusSearch(true)
            else {
                focusRoot()
                restoreLibraryPosition(pos)
                orientHero()
            }
            return
        }
        if (mode === "settings") {
            zone = "content"
            pos = 0
        } else if (mode === "search") {
            if (hub.connected)
                focusSearch(true)
            else {
                zone = "empty"
                focusRoot()
            }
            return
        } else if (mode === "grid" && ['films', 'series'].includes(group) && hub.connected) {
            zone = "filters"
            pos = 0
            showLibraryTop()
        } else if (mode === "home" && shelves.length) {
            zone = "content"
            shelf = col = 0
            rails.positionViewAtBeginning()
        } else if (listing.length) {
            zone = "content"
            pos = 0
        } else
            zone = "empty"
        focusRoot()
        orientHero()
    }
    function move(dx, dy) {
        if (zone === "header") {
            if (dy) {
                const dest = Math.max(0, Math.min(powerIndex, nav + dy))
                if (dest !== nav)
                    selectHeader(dest, false)
            } else if (dx > 0 && nav !== powerIndex)
                enterContent()
            return
        }
        if (zone === "empty") {
            if (!hub.connected && dx > 0) {
                providerIndex = Math.min(networkFiles ? 3 : 1, providerIndex + 1)
                return
            }
            if (!hub.connected && dx < 0 && providerIndex > 0) {
                providerIndex -= 1
                return
            }
            if (dx < 0)
                focusRail()
            return
        }
        if (zone === "input") {
            if (dx < 0)
                focusRail()
            else if (dy > 0 && listing.length) {
                zone = "content"
                pos = 0
                focusRoot()
            }
            return
        }
        if (zone === "filters") {
            if (dx < 0 && pos === 0) {
                focusRail()
                return
            }
            if (dx)
                pos = Math.max(0, Math.min(libraryFilters.length - 1, pos + dx))
            else if (dy > 0 && listing.length) {
                zone = "content"
                pos = 0
                orientHero()
            }
            return
        }
        if (mode === "home") {
            if (!shelves.length) {
                zone = "empty"
                return
            }
            if (dx < 0 && col === 0) {
                focusRail()
                return
            }
            if (dx)
                col = Math.max(0, Math.min(shelves[shelf].items.length - 1, col + dx))
            if (dy) {
                shelf = Math.max(0, Math.min(shelves.length - 1, shelf + dy))
                col = Math.min(col, shelves[shelf].items.length - 1)
            }
            orientHero()
            return
        }
        if (mode === "plexchoice") {
            pos = Math.max(0, Math.min(choices.length - 1, pos + dy))
            return
        }
        if (mode === "settings") {
            if (zone === "content") {
                if (dx < 0)
                    focusRail()
                else if (dx > 0) {
                    zone = "settingsRows"
                    pos = 0
                } else if (dy)
                    settingsSection = Math.max(0, Math.min(settingSections.length - 1, settingsSection + dy))
            } else if (dx < 0) {
                zone = "content"
                pos = 0
            } else if (dy)
                pos = Math.max(0, Math.min(settingSections[settingsSection].rows.length - 1, pos + dy))
            return
        }
        if (mode === "person") {
            if (dx < 0 && personIndex < 0) {
                focusRail()
                return
            }
            if (personPage.titles.length)
                personIndex = Math.max(-1, Math.min(personPage.titles.length - 1, personIndex + (dx || dy * (personIndex < 0 ? 1 : personPage.columns))))
            return
        }
        if (mode === "detail") {
            if (pos === 5) {
                const next = filmDetail.castStep(castIndex, dx, dy)
                if (next >= 0) {
                    castIndex = next
                    return
                }
                if (dy < 0) {
                    pos = filmDetail.canChooseSubtitle ? 4 : 0
                    filmDetail.step(-500)
                    return
                }
                if (dy > 0)
                    filmDetail.step(170)
                return
            }
            if (dx < 0 && pos === 0) {
                focusRail()
                return
            }
            if (dy) {
                if (dy > 0 && pos !== 4 && filmDetail.canChooseSubtitle) {
                    pos = 4
                    filmDetail.showSubtitles()
                    return
                }
                if (dy > 0 && filmDetail.people.some(x => x.actorId)) {
                    pos = 5
                    castIndex = filmDetail.people.findIndex(x => x.actorId)
                    filmDetail.showCast()
                    return
                }
                if (dy < 0 && pos === 4) {
                    pos = 0
                    filmDetail.step(-9999)
                    return
                }
                filmDetail.step(dy * 180)
                return
            }
            pos = filmDetail.moveAction(pos, dx)
            return
        }
        const len = listing.length
        const cols = libraryRoot ? libraryColumns : rowLen
        if (dx < 0 && pos % cols === 0) {
            focusRail()
            return
        }
        if (dy < 0 && pos < cols) {
            if (libraryRoot) {
                zone = "filters"
                pos = 0
                showLibraryTop()
            } else if (mode === "search")
                focusSearch(false)
            return
        }
        if (dx > 0 && (pos + 1) % cols === 0)
            return
        pos = Math.max(0, Math.min(len - 1, pos + dx + dy * cols))
        if (libraryRoot)
            library.reveal(pos)
        orientHero()
    }
    function rememberAccountOrigin() {
        accountOriginTab = tab
        accountFromRows = mode === "settings" && zone === "settingsRows"
        accountOriginRow = pos
    }
    function loginPage() {
        rememberAccountOrigin()
        mode = "login"
        busy = false
        zone = "form"
        urlField.text = hub.server || ""
        password.text = ""
        urlField.forceActiveFocus()
    }
    function plexLoginPage() {
        rememberAccountOrigin()
        mode = "plexlogin"
        busy = false
        zone = "form"
        plexToken.text = ""
        plexUrl.forceActiveFocus()
    }
    function networkLoginPage(kind) {
        rememberAccountOrigin()
        networkKind = kind
        mode = "networklogin"
        busy = false
        zone = "form"
        networkForm.open(hub.networkSettings(kind))
    }
    function startPlexPair() {
        pairReturnMode = "plexlogin"
        mode = "pair"
        busy = false
        pos = 0
        zone = "content"
        codeHint = qsTranslate("Nachtzaal", "Open plex.tv/link op je telefoon.")
        codeLabel = qsTranslate("Nachtzaal", "Code ophalen…")
        focusRoot()
        hub.startPlexPin()
    }
    property var hdmiDeviceOptions: []
    property int audioCodecFamily: -1
    property int audioCodecFocus: 0
    readonly property var audioGroups: [
        {
            name: "Dolby",
            labels: ["Dolby Digital", "Dolby Digital Plus", "Dolby TrueHD/ Atmos"],
            keys: ["ac3", "eac3", "truehd"]
        },
        {
            name: "DTS",
            labels: ["DTS", "DTS-HD/ DTS-X"],
            keys: ["dts", "dts-hd"]
        }
    ]
    function audioTier(family) {
        const group = audioGroups[family], bits = filmOSPlayer.audioPassthrough
        for (let i = group.keys.length - 1; i >= 0; --i)
            if (bits.indexOf(group.keys[i]) >= 0)
                return i + 1
        return 0
    }
    function audioTierLabel(family) {
        const tier = audioTier(family)
        return tier ? audioGroups[family].labels[tier - 1] : (qsTranslate("Nachtzaal", "Uit (PCM)"))
    }
    function audioDeviceLabel() {
        return qsTranslate("Nachtzaal", "Audio Uitvoer Device")
    }
    function openCodecSheet() {
        if (!filmOSPlayer.audioDevice) {
            helpCard("Audio Passthrough", (qsTranslate("Nachtzaal", "Kies eerst een gedetecteerde HDMI-uitgang. Nieuwe uitgangen starten in PCM.")))
            return
        }
        audioCodecFocus = 0
        openAudioFamilies()
    }
    function openAudioFamilies() {
        audioCodecFamily = -1
        audioCodecSheet.open("Audio Passthrough", audioGroups.map((g, i) => g.name + "  -  " + audioTierLabel(i) + "  >"), -1)
        audioCodecSheet.cursor = audioCodecFocus
    }
    function openAudioTier(family) {
        audioCodecFamily = family
        const group = audioGroups[family]
        audioCodecSheet.open(group.name, [qsTranslate("Nachtzaal", "Uit (PCM)")].concat(group.labels), audioTier(family))
    }
    function settingsAction(i) {
        if (i === 30 || i === 31) {
            networkLoginPage(i === 30 ? "smb" : "nfs")
            return
        }
        if (i === 32) {
            metadataUI.start()
            return
        }
        if (i >= 26 && i <= 28) {
            maintenanceUI.start(i === 26 ? "backup" : i === 27 ? "restore" : "updates")
            return
        }
        if (i === 21) {
            status(audioSearchLabel)
            filmOSPlayer.discoverAudioDevices()
            return
        }
        if (i === 22) {
            openCodecSheet()
            return
        }
        if (i === 24) {
            if (!playback && !playerLoading)
                filmOSPlayer.restartInterface()
            return
        }
        if (i === 25) {
            helpCard("Debug Shell", qsTranslate("Nachtzaal", "Kies Debug in GRUB. Ctrl+Alt+F2 opent de shell; Ctrl+Alt+F1 brengt je terug naar Marquee."))
            return
        }
        if (i === 19) {
            languageSheet.open(languageTitle, ["Nederlands", "English"], hub.interfaceLanguage === "en" ? 1 : 0)
            return
        }
        if (i === 16) {
            const hades = filmOSPlayer && filmOSPlayer.hadesPresentation === true
            const title = qsTranslate("Nachtzaal", "Marquee voor Nachtzaal")
            const libraries = qsTranslate("Nachtzaal", "Marquee brengt je Plex- en Jellyfin-bibliotheken samen op Nachtzaal.")
            const player = qsTranslate("Nachtzaal", "Films spelen af via de Hades-speler, die op Kodi is gebaseerd. Op geschikte hardware ondersteunt deze build SDR, HDR en Dolby Vision en past hij de verversingssnelheid automatisch aan de video aan.")
            const version = typeof releaseVersion === "string" && releaseVersion ? qsTranslate("Nachtzaal", "Versie %1").arg(releaseVersion) + "\n\n" : ""
            helpCard(title, version + (hades ? libraries + "\n\n" + player : libraries))
            return
        }
        if (i === 0) {
            loginPage()
            return
        }
        if (i === 1) {
            plexLoginPage()
            return
        }
        if (i === 2 && canChooseSource) {
            sourcePreferenceSheet.open(sourcePreferenceTitle, ["Plex", "Jellyfin", qsTranslate("NachtzaalSettings", "Automatisch")], Math.max(0, sourcePreferenceValues.indexOf(hub.preferred)))
            return
        }
    }
    function remoteHome() {
        if (startupHold) {
            stopPlay()
            activateTab(0)
            return
        }
        if (playback && !nativeBusy && !hub.activeExternal && !returnPrompt && tvPlayer.dismissTopLayer())
            return
        if (metadataUI.active) {
            metadataUI.dismiss()
            return
        }
        if (maintenanceUI.active) {
            maintenanceUI.dismiss()
            return
        }
        for (const dialog of [networkLogoutDialog, networkProtocolSheet, infoDialog, nextDialog, filterSheet, subtitleSheet, languageSheet, sourcePreferenceSheet, audioDeviceSheet, audioCodecSheet, powerDialog, logoutDialog]) {
            if (dialog.visible)
                dialog.reject()
        }
        if (!nativeBusy && !playback && !hub.activeExternal) {
            activateTab(0)
            return
        }
        if (playback) {
            returnZone = "content"
        }
        returnChoice = 0
        returnPrompt = true
        if (!windowed)
            win.showFullScreen()
        else
            win.showNormal()
        win.raise()
        win.requestActivate()
        focusRoot()
    }
    function submitSearch(query) {
        const term = query.trim()
        if (!term)
            return
        searchBoard.close()
        // qmllint disable missing-property
        Qt.inputMethod.hide()
        // qmllint enable missing-property
        if (!hub.connected) {
            zone = "empty"
            focusRoot()
            return
        }
        if (libraryRoot) {
            updateLibrarySearch(term)
            return
        }
        submittedSearch = term
        searchNoMatches = false
        listing = []
        pos = 0
        zone = "content"
        focusRoot()
        loadGroup("search", "", term)
    }
    function remoteSearch(query) {
        if (playback)
            stopPlay()
        playerLoading = false
        startRequested = false
        returnPrompt = false
        nativeBusy = false
        if (metadataUI.active) {
            metadataUI.dismiss()
            return
        }
        if (maintenanceUI.active) {
            maintenanceUI.dismiss()
            return
        }
        for (const dialog of [networkLogoutDialog, networkProtocolSheet, infoDialog, nextDialog, filterSheet, subtitleSheet, languageSheet, sourcePreferenceSheet, audioDeviceSheet, audioCodecSheet, powerDialog, logoutDialog]) {
            if (dialog.visible)
                dialog.reject()
        }
        const target = tab === 2 ? 2 : 1
        hub.cancelBrowse()
        activateTab(target)
        if (!windowed)
            win.showFullScreen()
        else
            win.showNormal()
        win.raise()
        win.requestActivate()
        if (hub.connected) {
            submitSearch(query)
        } else {
            busy = false
            zone = "empty"
            focusRoot()
            status(qsTranslate("Nachtzaal", "Kies Plex of Jellyfin om je bibliotheek te koppelen."))
        }
    }
    onPlaybackChanged: {
        if (hub)
            hub.mediaScreen(playback)
        if (!playback)
            startProbe.stop()
    }
    function openVideoClock() {
        if (!playback)
            return
        startProbe.stop()
        if (pendingSeek > 0 && video.seekable && video.duration > 0)
            video.setPosition(Math.min(pendingSeek, Math.max(0, video.duration - 100)))
        startupHold = false
        syncingDisplay = false
        if (mayPlayVideo && !resumeNeedsAction)
            video.play()
        else
            tvPlayer.wake()
    }
    function pollVideoStart() {
        if (!playback || !startupHold) {
            startProbe.stop()
            return
        }
        const state = hub.videoStartState(video)
        syncingDisplay = (state === 2)
        if (state === 0) {
            // Authoritative server FPS may have resolved before the file header.
            // Set the actual resume point before the first sound/frame if possible.
            if (pendingSeek > 0 && !video.seekable && video.mediaStatus === MediaPlayer.LoadingMedia && Date.now() - startupAt < 4500)
                return
            openVideoClock()
        }
    }
    Timer {
        id: startProbe
        interval: 35
        repeat: true
        onTriggered: pollVideoStart()
    }
    readonly property bool nativeVideoPlaying: playback && video.playbackState === MediaPlayer.PlayingState
    onNativeVideoPlayingChanged: if (hub)
        hub.videoPlaying(nativeVideoPlaying)
    function pickReturn() {
        returnPrompt = false
        if (returnChoice === 0 && playback && !nativeBusy && !hub.activeExternal) {
            stopPlay()
            activateTab(0)
            return
        }
        if (returnChoice === 0) {
            if (playback)
                stopPlay()
            if (hub.activeExternal)
                hub.returnHere()
            nativeBusy = false
            activateTab(0)
            zone = "content"
            focusRoot()
        } else if (nativeBusy || hub.activeExternal) {
            hub.releaseReturnFocus()
            win.lower()
        }
    }
    // Called before Qt Quick delegates can swallow a dedicated remote key.
    // Scope is this Marquee window only; operating-system media capture is not used.
    function remoteSpecial(k, repeat) {
        if (k === Qt.Key_Back) {
            if (repeat)
                return true
            if (metadataUI.active) {
                metadataUI.dismiss()
                return true
            }
            if (maintenanceUI.active) {
                maintenanceUI.dismiss()
                return true
            }
            const dialog = [networkLogoutDialog, networkProtocolSheet, sourcePreferenceSheet, audioDeviceSheet, audioCodecSheet, languageSheet, subtitleSheet, filterSheet, logoutDialog, powerDialog, nextDialog, infoDialog].find(x => x.visible)
            if (dialog) {
                dialog.reject()
                return true
            }
            return press(k, false)
        }
        const stop = k === Qt.Key_MediaStop || k === Qt.Key_Stop
        const transport = [Qt.Key_MediaPlay, Qt.Key_MediaPause, Qt.Key_MediaTogglePlayPause, Qt.Key_MediaNext, Qt.Key_MediaPrevious].includes(k)
        if (!stop && !transport)
            return false
        if (hub.activeExternal || returnPrompt)
            return false
        if (repeat)
            return true
        if (stop) {
            if (playerLoading)
                cancelLoading()
            if (playback)
                stopPlay()
            return true
        }
        if (playback)
            return press(k, false)
        const blocked = searchBoard.visible || [sourcePreferenceSheet, audioDeviceSheet, audioCodecSheet, languageSheet, subtitleSheet, filterSheet, logoutDialog, powerDialog, nextDialog, infoDialog].some(x => x.visible)
        if (!blocked && !playerLoading && (k === Qt.Key_MediaPlay || k === Qt.Key_MediaTogglePlayPause)) {
            const row = mode === "detail" ? detail : (zone === "content" && ["home", "grid", "search"].includes(mode) ? selected() : null)
            if (row && row.id && ["Movie", "Episode", "Video"].includes(row.type)) {
                beginPlay(row, false)
                return true
            }
        }
        return false
    }
    function press(k, repeat) {
        if (searchBoard.visible && k !== Qt.Key_Home && k !== Qt.Key_HomePage)
            return searchBoard.handle(k, "", 0, repeat)
        if (searchBoard.visible)
            searchBoard.close()
        clearPointerPeek()
        if (returnPrompt) {
            if ([Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down].includes(k)) {
                returnChoice = 1 - returnChoice
                return true
            }
            if ([Qt.Key_Return, Qt.Key_Enter, Qt.Key_Select].includes(k)) {
                pickReturn()
                return true
            }
            if (k === Qt.Key_Back || k === Qt.Key_Escape) {
                returnChoice = 1
                pickReturn()
                return true
            }
            return true
        }
        if (playback && (k === Qt.Key_Home || k === Qt.Key_HomePage)) {
            if (!repeat)
                remoteHome()
            return true
        }
        if (startupHold) {
            if (!repeat) {
                if ([Qt.Key_Escape, Qt.Key_Back, Qt.Key_Backspace].includes(k))
                    stopPlay()
                else if ([Qt.Key_F7, Qt.Key_MediaNext].includes(k))
                    skipEpisode(1)
                else if ([Qt.Key_F12, Qt.Key_MediaPrevious].includes(k))
                    skipEpisode(-1)
            }
            // No premature Play/seek button can bypass the opening protection.
            return true
        }
        if (playback)
            return tvPlayer.handleKey(k, !!repeat)
        if (k === Qt.Key_Back || k === Qt.Key_Escape || k === Qt.Key_Backspace) {
            pop()
            return true
        }
        if (k === Qt.Key_Home || k === Qt.Key_HomePage) {
            activateTab(0)
            return true
        }
        if (mode === "login" || mode === "plexlogin" || mode === "networklogin")
            return false
        if (k === Qt.Key_Left || k === Qt.Key_Right || k === Qt.Key_Up || k === Qt.Key_Down) {
            move(k === Qt.Key_Left ? -1 : k === Qt.Key_Right ? 1 : 0, k === Qt.Key_Up ? -1 : k === Qt.Key_Down ? 1 : 0)
            return true
        }
        if (k === Qt.Key_Return || k === Qt.Key_Enter || k === Qt.Key_Select) {
            if (!(repeat && zone === "header" && nav === powerIndex))
                execute()
            return true
        }
        return false
    }

    Timer {
        id: resumeSeek
        interval: 120
        running: playback && started && pendingSeek > 0
        repeat: true
        onTriggered: {
            if (!video.seekable || video.duration <= 0)
                return
            const goal = Math.min(pendingSeek, Math.max(0, video.duration - 100))
            if (video.position >= goal - 100 && video.position <= goal + 1600) {
                pendingSeek = 0
                return
            }
            if (seekAttempts >= 12) {
                pendingSeek = 0
                status(qsTranslate("Nachtzaal", "Hervatten niet gelukt. Kies een positie op de tijdlijn."))
                return
            }
            seekAttempts++
            video.setPosition(goal)
        }
    }

    Timer {
        interval: 125
        repeat: true
        running: playback && tvPlayer.externalIndex >= 0
        onTriggered: cue = hub.subtitleAt(Math.round(video.position))
    }
    Timer {
        id: notice
        interval: message === audioSearchLabel ? 6600 : 4400
        onTriggered: message = ""
    }
    // Read only the settled selection. Never confuse the previously focused row with the new one.
    readonly property var previewRow: playback || playerLoading ? null : mode === "detail" ? detail : mode === "home" ? (zone === "content" ? selected() : homeHero) : ["grid", "search"].includes(mode) ? (zone === "content" ? selected() : pointerPeek) : null
    readonly property string previewKey: previewRow && ["Movie", "Series", "Episode"].includes(previewRow.type) ? JSON.stringify([artworkSession, previewRow.id, previewRow.type, previewRow.copies || []]) : ""
    property var previewData: ({})
    property string previewDataKey: ""
    onPreviewKeyChanged: {
        previewTimer.stop()
        if (hub && typeof hub.previewQuality === "function")
            hub.previewQuality("", "", "", [])
        if (previewKey)
            previewTimer.restart()
    }
    Timer {
        id: previewTimer
        interval: 300
        onTriggered: {
            if (previewKey && hub && typeof hub.previewQuality === "function")
                hub.previewQuality(previewKey, previewRow.id, previewRow.type, previewRow.copies || [])
        }
    }
    Connections {
        target: hub
        ignoreUnknownSignals: true
        function onPowerMessage(text) {
            status(text)
        }
        function onDisplayWarning(text) {
            status(text)
        }
        function onIntroSegmentsReady(url, rows) {
            if (playback && video.source.toString() === url)
                tvPlayer.introSegments = rows
        }
        function onNextEpisodeReady(ticket, row) {
            if (ticket === episodeTicket && playback && row.id && row.id !== resolvedPlaybackId)
                nextEpisode = row
        }
        function onEpisodeShelfReady(ticket, rows) {
            if (ticket !== episodeTicket || !playback)
                return
            episodeShelf = rows
            episodeShelfLoading = false
            if (previousEpisodePending)
                playPreviousFromShelf()
        }
        function onPreviewReady(key, value) {
            if (key === previewKey) {
                previewData = value
                previewDataKey = key
            }
        }
        function onPersonReady(ticket, data) {
            if (ticket !== personTicket)
                return
            personProfile = Object.assign({}, personProfile, data)
            if (Array.isArray(data.titles))
                personLoading = false
        }
        function onWatchStatusReady(id, data, error) {
            if (watchBusy === id)
                watchBusy = ""
            if (error) {
                status(error)
                return
            }
            if (typeof data.played !== "boolean")
                return
            let updated = Object.assign({}, watchChanges)
            updated[id] = data.played
            watchChanges = updated
            if (detail.id === id)
                detail = Object.assign({}, detail, data)
            status(data.played ? qsTranslate("Nachtzaal", "Gemarkeerd als bekeken") : qsTranslate("Nachtzaal", "Gemarkeerd als niet bekeken"))
        }
    }
    Timer {
        id: changeHero
        interval: 220
        onTriggered: hero = activeTitle
    }
    Timer {
        interval: 10000
        repeat: true
        running: playback && started && mayPlayVideo
        onTriggered: hub.report("/Progress", Math.round(video.position), video.playbackState !== MediaPlayer.PlayingState)
    }
    Connections {
        target: hub
        function onCatalogueReady(sec, rows) {
            if (!libraryRoot || sec !== group)
                return
            listing = rows
            busy = false
            if (zone === "content" && listing.length) {
                pos = Math.min(pos, listing.length - 1)
                orientHero()
                restoreLibraryPosition(pos)
            } else
                showLibraryTop()
        }
        function onContent(sec, items, id, m) {
            if (sec !== group || id !== folder)
                return
            listing = items
            busy = false
            if (sec === "search" && mode === "search") {
                searchNoMatches = !listing.length
                if (searchNoMatches && zone === "content")
                    focusSearch(false)
            }
            if (zone === "content" && listing.length)
                orientHero()
        }
        function onHomeLoaded(data) {
            pruneArt()
            memories = ({})
            if (mode !== "home")
                return
            shelves = data
            busy = false
            if (data.length) {
                shelf = Math.max(0, Math.min(shelf, data.length - 1))
                col = Math.max(0, Math.min(col, data[shelf].items.length - 1))
                hero = data[shelf].items[col] || ({})
                if (zone === "empty") {
                    zone = "content"
                    orientHero()
                }
            } else if (zone === "content")
                zone = "empty"
        }
        function onFailed(tag, msg) {
            if (tag === "plexChoice") {
                busy = false
                plexChoiceError = msg
                return
            }
            if (tag === "episodeShelf") {
                episodeShelfLoading = false
                if (previousEpisodePending)
                    playPreviousFromShelf()
                return
            }
            if (tag === "nextEpisode" || tag === "intro")
                return
            if (tag === "play" && typeof hub.cancelPendingPlay === "function")
                hub.cancelPendingPlay()
            busy = false
            playerLoading = false
            status(msg)
            if (mode === "login")
                password.text = ""
            if (mode === "networklogin")
                networkForm.clearSecret()
        }
        function onSignedIn() {
            pairReturnMode = ""
            password.text = ""
            shelves = []
            memories = ({})
            activateTab(0)
        }
        function onHomeRequested() {
            remoteHome()
        }
        function onSearchRequested(query) {
            remoteSearch(query)
        }
        function onPairCode(kind, code) {
            if (mode === "pair")
                codeLabel = code
        }
        function onPlexChoices(names) {
            plexChoiceError = ""
            mode = "plexchoice"
            choices = names
            zone = "content"
            pos = 0
            focusRoot()
        }
        function onChildStarted(app) {
            if (hub.activeExternal && nativeBusy)
                win.lower()
            nativeBusy = true
            restoreFull = win.visibility === Window.FullScreen
        }
        function onRestored(app) {
            const wasClosing = returnPrompt
            nativeBusy = false
            returnPrompt = false
            if (wasClosing) {
                activateTab(0)
                zone = "content"
            }
            if (restoreFull && !windowed)
                win.showFullScreen()
            else
                win.showNormal()
            win.requestActivate()
            focusRoot()
            status(qsTranslate("Nachtzaal", "Terug in Nachtzaal"))
        }
        function onPlayReady(url, name, ms) {
            resolvedPlaybackId = (typeof hub.playbackItemId === "function" && hub.playbackItemId()) || playingRow.id || ""
            extSubs = hub.extraTracks()
            cue = ""
            tvPlayer.reset()
            playerLoading = false
            returnZone = zone
            previousPos = pos
            seekAttempts = 0
            pendingSeek = pendingStart ? 0 : ms
            started = false
            playback = true
            playerTitle = name
            pos = 0
            focusRoot()
            syncingDisplay = false
            startupAt = Date.now()
            startupHold = !externalPlayback && typeof hub.expectVideo === "function" && hub.expectVideo(url) === true
            if (!externalPlayback && typeof hub.playbackVideoOutput === "function")
                video.videoOutput = hub.playbackVideoOutput(url, screen, screen.videoSink)
            video.source = url
            resolveNext()
            if (typeof hub.playbackSubtitleChoice === "function")
                tvPlayer.preselectSubtitle(hub.playbackSubtitleChoice())
            if (startupHold) {
                startProbe.restart()
                pollVideoStart()
            } else
                openVideoClock()
        }
    }
    property bool searchNoMatches: false
    property string submittedSearch: ""

    Component.onCompleted: {
        activateTab(0)
        if (hub.startupNote)
            status(hub.startupNote)
    }
    Item {
        id: canvas
        objectName: "canvas"
        x: (win.width - width * scale) / 2
        y: (win.height - height * scale) / 2
        width: 1600 / win.uiZoom
        height: 900 / win.uiZoom
        scale: Math.min(win.width / width, win.height / height)
        transformOrigin: Item.TopLeft
        focus: true
        Keys.onPressed: e => {
            if (press(e.key, e.isAutoRepeat))
                e.accepted = true
        }
        Rectangle {
            anchors.fill: parent
            color: "#000"
        }
        Image {
            objectName: "welcomeBackdrop"
            anchors.fill: parent
            visible: !hub.connected && !playback && ["home", "grid", "search"].includes(mode)
            source: visible ? "WelcomeBackdrop.svg" : ""
            // Image rasterizes SVGs before the 1600x900 canvas is scaled to the display.
            // Use two sizes so resizing does not rerender the backdrop on every pixel.
            sourceSize: canvas.width * canvas.scale * Screen.devicePixelRatio > 1920 ? Qt.size(3840, 2160) : Qt.size(1920, 1080)
            fillMode: Image.PreserveAspectCrop
        }
        Image {
            anchors.fill: parent
            visible: (mode === "home" || mode === "detail") && !showMarqueePlayer
            source: visible ? (homeHero.backdrop || "") : ""
            asynchronous: true
            cache: true
            sourceSize.width: 1920
            fillMode: Image.PreserveAspectCrop
            opacity: 0.79
            onStatusChanged: if (status === Image.Ready)
                keepArt(source.toString(), 1920, implicitWidth, implicitHeight)
        }
        Rectangle {
            anchors.fill: parent
            gradient: Gradient {
                orientation: Gradient.Horizontal
                GradientStop {
                    position: 0
                    color: "#f508090b"
                }
                GradientStop {
                    position: .55
                    color: "#b7050608"
                }
                GradientStop {
                    position: 1
                    color: "#24050608"
                }
            }
        }
        Rectangle {
            anchors.fill: parent
            gradient: Gradient {
                GradientStop {
                    position: 0
                    color: "#40000000"
                }
                GradientStop {
                    position: .48
                    color: "transparent"
                }
                GradientStop {
                    position: 1
                    color: "black"
                }
            }
        }
        TVNavRail {
            id: navRail
            height: canvas.height
            visible: !showMarqueePlayer && !["login", "plexlogin", "networklogin", "pair", "plexchoice"].includes(mode)
            labels: tabs.concat([qsTranslate("Nachtzaal", "Aan-uit")])
            activeTab: tab
            focusedTab: nav
            ownsFocus: zone === "header"
            readonly property bool railBlocked: metadataUI.active || maintenanceUI.active || returnPrompt || playerLoading || searchBoard.visible || [networkLogoutDialog, networkProtocolSheet, infoDialog, nextDialog, filterSheet, subtitleSheet, languageSheet, sourcePreferenceSheet, audioDeviceSheet, audioCodecSheet, powerDialog, logoutDialog].some(dialog => dialog.visible)
            onBrowse: i => {
                if (hub.pointerCanPreview() && !railBlocked)
                    selectHeader(i, false)
            }
            onChoose: i => {
                if (!railBlocked)
                    selectHeader(i, true)
            }
        }
        Item {
            objectName: "homePage"
            x: bodyLeft
            y: 76
            width: bodyWidth
            height: canvas.height - y - 39
            visible: mode === "home" && !showMarqueePlayer
            Item {
                id: heroPanel
                objectName: "homeHeroPanel"
                width: parent.width
                height: 294
                clip: true
                readonly property var matchingPreview: previewKey && previewDataKey === previewKey && homeHero.id === previewRow.id ? previewData : ({})
                readonly property var previewRatings: (matchingPreview.facts || {}).ratings || ({})
                readonly property var ratings: Object.keys(previewRatings).length ? previewRatings : (homeHero.scores || ({}))
                Column {
                    width: Math.min(heroPanel.width, 1200)
                    spacing: 7
                    Text {
                        textFormat: Text.PlainText
                        text: homeHero.type === "Episode" ? qsTranslate("Nachtzaal", "IN DE KIJKER   /   SERIE") : homeHero.type === "Movie" ? qsTranslate("Nachtzaal", "IN DE KIJKER   /   FILM") : qsTranslate("Nachtzaal", "NACHTZAAL   /   VANDAAG").replace("NACHTZAAL", "MARQUEE")
                        color: "#bfc2c9"
                        font.pixelSize: 17
                        font.bold: true
                        font.letterSpacing: 3
                    }
                    Text {
                        textFormat: Text.PlainText
                        text: homeHero.title || (hub.connected ? qsTranslate("Nachtzaal", "Je thuisbioscoop") : qsTranslate("Nachtzaal", "Welkom bij Nachtzaal").replace("Nachtzaal", "Marquee"))
                        width: parent.width
                        elide: Text.ElideRight
                        font.pixelSize: 68
                        font.bold: true
                        color: "white"
                    }
                    Text {
                        textFormat: Text.PlainText
                        width: parent.width
                        elide: Text.ElideRight
                        text: homeHero.sub ? homeHero.sub : (hub.interfaceLanguage === "en" ? "Your films and series in one place." : "Je films en series op één plek.")
                        color: "#bfc2c9"
                        font.pixelSize: 22
                    }
                    Flow {
                        objectName: "homeRatings"
                        width: parent.width
                        spacing: 24
                        visible: ratingRepeater.count > 0 || homeRanking.hasRanking
                        Repeater {
                            id: ratingRepeater
                            readonly property var featured: ["IMDb", "RT critici", "RT publiek", "TMDb"]
                            model: featured.concat(Object.keys(heroPanel.ratings).filter(k => !featured.includes(k))).filter(k => heroPanel.ratings[k] !== undefined && heroPanel.ratings[k] !== null && heroPanel.ratings[k] !== "")
                            delegate: ProviderRating {
                                objectName: "homeRating"
                                required property string modelData
                                provider: modelData
                                score: heroPanel.ratings[modelData]
                            }
                        }
                        RankingLabel {
                            id: homeRanking
                            objectName: "homeRanking"
                            ranking: zone === "content" && shelves[shelf] && shelves[shelf].key === "top" && homeHero.id === (selected() || {}).id ? (homeHero.rankingRating || ({})) : ({})
                        }
                    }
                    Text {
                        textFormat: Text.PlainText
                        text: homeHero.overview || ""
                        width: parent.width
                        maximumLineCount: 2
                        wrapMode: Text.WordWrap
                        elide: Text.ElideRight
                        lineHeight: 1.13
                        color: "#d6d7da"
                        font.pixelSize: 22
                    }
                }
                QualityStrip {
                    objectName: "homeQuality"
                    anchors.bottom: parent.bottom
                    width: parent.width
                    info: heroPanel.matchingPreview
                }
            }
            ListView {
                id: rails
                objectName: "homeShelves"
                y: heroPanel.height + 18
                width: parent.width
                height: parent.height - y
                clip: true
                model: shelves
                spacing: 22
                boundsBehavior: Flickable.StopAtBounds
                currentIndex: shelf
                highlightFollowsCurrentItem: false
                // Anchor the entire active rail, including its heading, below the hero. A partial
                // previous row is not a new shelf heading; the end gutter also allows the last rail to align.
                footer: Item {
                    width: 1
                    height: Math.max(0, rails.height - 175)
                }
                onCurrentIndexChanged: if (currentIndex >= 0)
                    positionViewAtIndex(currentIndex, ListView.Beginning)
                delegate: Column {
                    id: rail
                    objectName: "homeShelf"
                    clip: true
                    required property var modelData
                    required property int index
                    property int ri: index
                    property var rr: modelData
                    width: rails.width
                    height: rr.key === "resume" ? 336 : 310
                    spacing: 9
                    Text {
                        textFormat: Text.PlainText
                        text: qsTranslate("Nachtzaal", rail.rr.title || "")
                        color: "white"
                        font.pixelSize: 29
                        font.bold: true
                    }
                    ListView {
                        width: parent.width
                        height: parent.height - 45
                        spacing: 13
                        orientation: ListView.Horizontal
                        clip: true
                        model: rail.rr.items
                        currentIndex: rail.ri === shelf ? col : -1
                        highlightMoveDuration: 120
                        delegate: Tile {
                            required property var modelData
                            required property int index
                            width: rail.rr.key === "resume" ? 176 : 174
                            height: parent ? rail.height - 48 : 208
                            seriesFirst: rail.rr.key === "resume"
                            dataRow: modelData
                            onPaintReady: (u, n, w, h) => keepArt(u, n, w, h)
                            selected: zone === "content" && shelf === rail.ri && col === index
                            onPointed: pointTitle(modelData, rail.ri, index)
                            onUnpointed: leaveTitle(modelData)
                            onPicked: {
                                shelf = rail.ri
                                col = index
                                zone = "content"
                                orientHero()
                                openItem(modelData)
                            }
                        }
                    }
                }
            }
            ProviderChoices {
                networkSources: networkFiles
                visible: !hub.connected && !busy
                y: 290
                current: zone === "empty" ? providerIndex : -1
                onPicked: index => connectProvider(index)
            }
            Chip {
                visible: hub.connected && !shelves.length && !busy
                y: 290
                text: qsTranslate("Nachtzaal", "Ververs bibliotheek")
                chosen: zone === "empty"
                onClicked: reloadHome()
            }
        }
        Item {
            x: bodyLeft
            y: 72
            width: bodyWidth
            height: canvas.height - y - 28
            visible: libraryRoot && !showMarqueePlayer
            TVLibrary {
                id: library
                anchors.fill: parent
                anchors.bottomMargin: libraryFooter.visible ? libraryFooter.height + 4 : 0
                model: parent.visible ? listing : []
                heading: caption
                filters: libraryFilters
                searchFilterIndex: 4
                selection: pos
                focusZone: zone
                columns: libraryColumns
                showPosterRatings: group === "films"
                onAlignSelection: i => {
                    if (zone === "content") {
                        pos = i
                        orientHero()
                    }
                }
                onChooseFilter: i => {
                    zone = "filters"
                    pos = i
                    focusRoot()
                    execute()
                }
                onChooseTitle: (i, row) => {
                    zone = "content"
                    pos = i
                    focusRoot()
                    openItem(row)
                }
                onPointTitle: (i, row) => win.pointTitle(row, -1, i)
                onLeaveTitle: row => win.leaveTitle(row)
                onRememberPaint: (u, n, w, h) => keepArt(u, n, w, h)
            }
            Text {
                x: 8
                y: 160
                width: parent.width - 20
                elide: Text.ElideRight
                visible: !busy && !listing.length
                text: libraryQuery ? qsTranslate("Nachtzaal", "Geen resultaten voor ‘") + libraryQuery + "’" : qsTranslate("Nachtzaal", "Geen titels gevonden.")
                color: "#bfc2c9"
                font.pixelSize: 24
            }
            Column {
                id: libraryFooter
                anchors.left: parent.left
                anchors.bottom: parent.bottom
                width: parent.width
                spacing: 4
                visible: libraryRanking.hasRanking || (group === "films" ? (libraryBadges.info.badges || []).length > 0 : !!libraryBadges.info.scope)
                RankingLabel {
                    id: libraryRanking
                    objectName: "libraryRanking"
                    ranking: sortMode === 3 && previewRow ? (previewRow.rankingRating || ({})) : ({})
                }
                QualityStrip {
                    id: libraryBadges
                    objectName: "libraryQuality"
                    showBadges: group === "films"
                    width: parent.width
                    info: previewKey && previewDataKey === previewKey ? previewData : ({})
                }
            }
        }
        Item {
            x: bodyLeft
            y: 76
            width: bodyWidth
            height: canvas.height - y - 45
            visible: !libraryRoot && (mode === "grid" || mode === "search") && !showMarqueePlayer
            Text {
                textFormat: Text.PlainText
                text: caption
                width: Math.max(120, parent.width - 740)
                elide: Text.ElideRight
                color: "white"
                font.pixelSize: 46
                font.bold: true
            }
            TVField {
                id: search
                objectName: "search"
                y: 70
                width: 710
                height: 55
                visible: mode === "search" && hub.connected
                readOnly: true
                activeFocusOnPress: false
                selectByMouse: false
                font.pixelSize: 23
                placeholderText: qsTranslate("Nachtzaal", "Zoek een film, serie of aflevering")
                Accessible.description: qsTranslate("Nachtzaal", "Druk op OK voor het toetsenbord")
                TapHandler {
                    onTapped: focusSearch(true)
                }
                Keys.priority: Keys.BeforeItem
                Keys.onPressed: event => {
                    if ([Qt.Key_Return, Qt.Key_Enter, Qt.Key_Select].includes(event.key)) {
                        if (!event.isAutoRepeat)
                            focusSearch(true)
                        event.accepted = true
                    } else if ([Qt.Key_Escape, Qt.Key_Back, Qt.Key_Backspace, Qt.Key_Left, Qt.Key_Up].includes(event.key)) {
                        if (!event.isAutoRepeat)
                            focusRail()
                        event.accepted = true
                    } else if (event.key === Qt.Key_Down && listing.length) {
                        zone = "content"
                        pos = 0
                        focusRoot()
                        event.accepted = true
                    } else if (event.key === Qt.Key_Delete) {
                        eraseSearchText()
                        event.accepted = true
                    } else if (event.text && !(event.modifiers & (Qt.ControlModifier | Qt.MetaModifier)) && !/[\u0000-\u001f\u007f-\u009f]/.test(event.text)) {
                        focusSearch(true)
                        searchBoard.physicalEditing = true
                        insertSearchText(event.text)
                        event.accepted = true
                    }
                }
            }
            QualityStrip {
                objectName: "catalogQuality"
                anchors.right: parent.right
                y: 11
                width: 710
                info: previewKey && previewDataKey === previewKey ? previewData : ({})
            }
            GridView {
                id: grid
                y: mode === "search" || ['films', 'series'].includes(group) ? 148 : 83
                width: parent.width
                height: parent.height - y
                clip: true
                cellWidth: 246
                cellHeight: 308
                model: parent.visible ? listing : []
                currentIndex: zone === "content" ? pos : -1
                delegate: Tile {
                    required property int index
                    required property var modelData
                    width: 231
                    height: 295
                    dataRow: modelData
                    onPaintReady: (u, n, w, h) => keepArt(u, n, w, h)
                    selected: zone === "content" && pos === index
                    onPointed: pointTitle(modelData, -1, index)
                    onUnpointed: leaveTitle(modelData)
                    onPicked: {
                        zone = "content"
                        pos = index
                        openItem(modelData)
                    }
                }
            }
            Text {
                textFormat: Text.PlainText
                visible: !busy && !listing.length && hub.connected && mode !== "search"
                y: 210
                text: qsTranslate("Nachtzaal", "Geen titels gevonden.")
                color: "#bfc2c9"
                font.pixelSize: 24
            }
            Column {
                y: 191
                width: 1000
                spacing: 9
                visible: mode === "search" && searchNoMatches && !busy && hub.connected
                Text {
                    textFormat: Text.PlainText
                    text: qsTranslate("Nachtzaal", "Geen resultaten voor ‘") + submittedSearch + "’"
                    width: parent.width
                    elide: Text.ElideRight
                    font.pixelSize: 29
                    font.bold: true
                    color: "#f2f2f4"
                }
                Text {
                    textFormat: Text.PlainText
                    text: qsTranslate("Nachtzaal", "Probeer een andere titel of een korter zoekwoord.")
                    color: "#bfc2c9"
                    font.pixelSize: 23
                }
            }
            Column {
                y: 90
                spacing: 16
                visible: !hub.connected
                Text {
                    text: qsTranslate("Nachtzaal", "Koppel een bibliotheek om je films en series te zien.")
                    color: "#bfc2c9"
                    font.pixelSize: 23
                }
                ProviderChoices {
                    networkSources: networkFiles
                    current: zone === "empty" ? providerIndex : -1
                    onPicked: index => connectProvider(index)
                }
            }
        }
        MovieDetail {
            id: filmDetail
            objectName: "filmDetail"
            x: bodyLeft - 24
            y: 0
            width: bodyWidth + 46
            height: canvas.height
            visible: mode === "detail" && !showMarqueePlayer
            record: detail
            info: previewKey && previewDataKey === previewKey ? previewData : ({})
            activeCast: zone === "content" && pos === 5 ? castIndex : -1
            onPickPerson: row => showPerson(row)
            currentAction: zone === "content" ? pos : -1
            canMark: /^p_[0-9]+$/.test(detail.id || "") && (detail.type === "Movie" || detail.type === "Episode") && typeof hub.markPlexWatched === "function"
            marking: watchBusy === detail.id
            softwareSubtitles: typeof video.chooseSubtitleStream === "function"
            chosenSubtitle: subtitlePick[detail.id] || ""
            watchedOverride: watchChanges[detail.id]
            onPickAction: index => {
                zone = "content"
                pos = index
                focusRoot()
                execute()
            }
        }
        PersonPage {
            id: personPage
            objectName: "personPage"
            x: bodyLeft - 24
            y: 0
            width: bodyWidth + 46
            height: canvas.height
            visible: mode === "person" && !showMarqueePlayer
            record: personRecord
            profile: personProfile
            loading: personLoading
            current: personIndex
            onPicked: row => openItem(row)
            onBack: pop()
        }
        TVSettings {
            x: bodyLeft
            width: bodyWidth
            height: canvas.height
            visible: mode === "settings" && !showMarqueePlayer
            sections: settingSections
            section: settingsSection
            rowIndex: pos
            focusZone: zone
            onPickSection: at => {
                settingsSection = at
                pos = 0
                zone = "settingsRows"
                focusRoot()
            }
            onPickAction: at => {
                zone = "settingsRows"
                pos = at
                focusRoot()
                settingsAction(settingSections[settingsSection].rows[at][0])
            }
        }
        Column {
            x: 68
            y: 155
            spacing: 16
            width: 730
            visible: mode === "login" && !showMarqueePlayer
            Text {
                textFormat: Text.PlainText
                text: qsTranslate("Nachtzaal", "Jellyfin koppelen")
                color: "white"
                font.pixelSize: 50
                font.bold: true
            }
            Text {
                textFormat: Text.PlainText
                text: qsTranslate("Nachtzaal", "Gebruik je eigen account. Je wachtwoord wordt niet bewaard.")
                color: "#bfc2c9"
                font.pixelSize: 22
            }
            TVField {
                id: urlField
                objectName: "serverAddress"
                width: parent.width
                height: 60
                font.pixelSize: 24
                placeholderText: qsTranslate("Nachtzaal", "Serveradres, inclusief https:// of http://")
                onAccepted: username.forceActiveFocus()
                KeyNavigation.down: username
                Keys.onEscapePressed: pop()
            }
            TVField {
                id: username
                objectName: "username"
                width: parent.width
                height: 60
                font.pixelSize: 24
                placeholderText: qsTranslate("Nachtzaal", "Gebruikersnaam")
                onAccepted: password.forceActiveFocus()
                KeyNavigation.down: password
                KeyNavigation.up: urlField
                Keys.onEscapePressed: pop()
            }
            TVField {
                id: password
                objectName: "password"
                width: parent.width
                height: 60
                font.pixelSize: 24
                echoMode: TextInput.Password
                placeholderText: qsTranslate("Nachtzaal", "Wachtwoord")
                onAccepted: signin.clicked()
                KeyNavigation.down: signin
                KeyNavigation.up: username
                Keys.onEscapePressed: pop()
            }
            Row {
                spacing: 12
                Chip {
                    id: signin
                    objectName: "jellyfinLogin"
                    text: providerLoginLabel
                    enabled: !busy
                    KeyNavigation.right: quickLogin
                    KeyNavigation.up: password
                    Keys.onReturnPressed: clicked()
                    Keys.onEnterPressed: clicked()
                    Keys.onSelectPressed: clicked()
                    onClicked: {
                        busy = true
                        hub.login(urlField.text, username.text, password.text)
                    }
                }
                Chip {
                    id: quickLogin
                    objectName: "jellyfinQuickConnect"
                    text: "Quick Connect"
                    enabled: !busy
                    KeyNavigation.left: signin
                    KeyNavigation.right: cancelLogin
                    KeyNavigation.up: password
                    Keys.onReturnPressed: clicked()
                    Keys.onEnterPressed: clicked()
                    Keys.onSelectPressed: clicked()
                    onClicked: {
                        password.text = ""
                        pairReturnMode = "login"
                        mode = "pair"
                        pos = 0
                        zone = "content"
                        codeHint = qsTranslate("Nachtzaal", "Bevestig de code in je Jellyfin-app.")
                        codeLabel = qsTranslate("Nachtzaal", "Code ophalen…")
                        focusRoot()
                        hub.quickConnect(urlField.text)
                    }
                }
                Chip {
                    id: cancelLogin
                    objectName: "jellyfinBack"
                    text: qsTranslate("Nachtzaal", "Terug")
                    KeyNavigation.left: quickLogin
                    KeyNavigation.down: jellyfinSignOut.visible ? jellyfinSignOut : null
                    KeyNavigation.up: password
                    Keys.onReturnPressed: clicked()
                    Keys.onEnterPressed: clicked()
                    Keys.onSelectPressed: clicked()
                    onClicked: pop()
                }
            }
            Chip {
                id: jellyfinSignOut
                objectName: "jellyfinSignOut"
                visible: mode === "login" && hub.hasJellyfin
                enabled: !busy
                text: qsTranslate("Nachtzaal", "Afmelden bij Jellyfin")
                KeyNavigation.up: cancelLogin
                Keys.onReturnPressed: clicked()
                Keys.onEnterPressed: clicked()
                Keys.onSelectPressed: clicked()
                onClicked: {
                    doLogoutPlex = false
                    logoutDialog.open()
                }
            }
        }
        Column {
            x: 68
            y: 155
            spacing: 16
            width: 730
            visible: mode === "plexlogin" && !showMarqueePlayer
            readonly property string exampleAddress: "http://192.168.1.1:32400"
            Text {
                objectName: "plexSettingsTitle"
                textFormat: Text.PlainText
                text: qsTranslate("Nachtzaal", "Plex Instellingen")
                color: "white"
                font.pixelSize: 50
                font.bold: true
            }
            Text {
                objectName: "plexServerHelp"
                width: parent.width
                wrapMode: Text.WordWrap
                textFormat: Text.PlainText
                text: qsTranslate("Nachtzaal", "Gebruik je Plex alleen thuis? Vul het lokale adres van je Plex Media Server in, bijvoorbeeld %1 (zonder /web). Je hoeft Externe Toegang in Plex niet aan te zetten.").arg(parent.exampleAddress)
                color: "#bfc2c9"
                font.pixelSize: 22
            }
            Text {
                objectName: "plexTokenHelp"
                width: parent.width
                wrapMode: Text.WordWrap
                textFormat: Text.PlainText
                text: qsTranslate("Nachtzaal", "Zo vind je je token: log in bij Plex Web en open een film uit je bibliotheek. Kies … → Info ophalen → XML weergeven. Kopieer uit de adresbalk alleen de waarde achter X-Plex-Token= en plak die in het tokenveld.")
                color: "#bfc2c9"
                font.pixelSize: 22
            }
            Text {
                objectName: "plexCodeConnectHelp"
                width: parent.width
                wrapMode: Text.WordWrap
                textFormat: Text.PlainText
                text: qsTranslate("Nachtzaal", "Kies bij voorkeur Code Connect. Ga naar plex.tv/link en voer de code in om Marquee toegang te geven tot je Plex-account.")
                color: "#bfc2c9"
                font.pixelSize: 22
            }
            TVField {
                id: plexUrl
                objectName: "plexServerAddress"
                width: parent.width
                height: 60
                font.pixelSize: 24
                placeholderText: qsTranslate("Nachtzaal", "Plex-server, bijv. %1").arg(parent.exampleAddress)
                onAccepted: plexToken.forceActiveFocus()
                KeyNavigation.down: plexToken
                Keys.onEscapePressed: pop()
            }
            TVField {
                id: plexToken
                objectName: "plexServerToken"
                width: parent.width
                height: 60
                font.pixelSize: 24
                placeholderText: qsTranslate("Nachtzaal", "Plex-token")
                echoMode: TextInput.Password
                onAccepted: plexGo.clicked()
                KeyNavigation.down: plexGo
                KeyNavigation.up: plexUrl
                Keys.onEscapePressed: pop()
            }
            Row {
                spacing: 12
                Chip {
                    id: plexGo
                    objectName: "plexLogin"
                    text: providerLoginLabel
                    enabled: !busy
                    KeyNavigation.right: plexPair
                    KeyNavigation.up: plexToken
                    Keys.onReturnPressed: clicked()
                    Keys.onEnterPressed: clicked()
                    Keys.onSelectPressed: clicked()
                    onClicked: {
                        busy = true
                        hub.plexLogin(plexUrl.text, plexToken.text)
                        plexToken.text = ""
                    }
                }
                Chip {
                    id: plexPair
                    objectName: "plexPairWithCode"
                    text: providerCodeLabel
                    enabled: !busy
                    KeyNavigation.left: plexGo
                    KeyNavigation.right: plexCancel
                    KeyNavigation.up: plexToken
                    Keys.onReturnPressed: clicked()
                    Keys.onEnterPressed: clicked()
                    Keys.onSelectPressed: clicked()
                    onClicked: startPlexPair()
                }
                Chip {
                    id: plexCancel
                    objectName: "plexBack"
                    text: qsTranslate("Nachtzaal", "Terug")
                    KeyNavigation.left: plexPair
                    KeyNavigation.down: plexSignOut.visible ? plexSignOut : null
                    KeyNavigation.up: plexToken
                    Keys.onReturnPressed: clicked()
                    Keys.onEnterPressed: clicked()
                    Keys.onSelectPressed: clicked()
                    onClicked: pop()
                }
            }
            Chip {
                id: plexSignOut
                objectName: "plexSignOut"
                visible: mode === "plexlogin" && hub.hasPlex
                enabled: !busy
                text: qsTranslate("Nachtzaal", "Afmelden bij Plex")
                KeyNavigation.up: plexCancel
                Keys.onReturnPressed: clicked()
                Keys.onEnterPressed: clicked()
                Keys.onSelectPressed: clicked()
                onClicked: {
                    doLogoutPlex = true
                    logoutDialog.open()
                }
            }
        }
        NetworkForm {
            id: networkForm
            x: 68
            y: 145
            width: 850
            visible: mode === "networklogin" && !showMarqueePlayer
            kind: networkKind
            busy: win.busy
            linked: networkKind === "smb" ? hub.hasSmb === true : hub.hasNfs === true
            onCancelled: pop()
            onSubmitted: (url, user, password, protocol) => {
                win.busy = true
                hub.networkLogin(networkKind, url, user, password, protocol)
            }
            onChooseProtocol: networkProtocolSheet.open(qsTranslate("Nachtzaal", "Protocolversie"), networkForm.protocolLabels, Math.max(0, networkForm.protocolValues.indexOf(networkForm.protocol)))
            onUnlinkRequested: networkLogoutDialog.open()
        }
        Text {
            x: 62
            y: 741
            width: 1476
            visible: mode === "plexchoice" && plexChoiceError !== ""
            textFormat: Text.PlainText
            text: plexChoiceError
            color: "#ffb5a8"
            font.pixelSize: 23
            wrapMode: Text.WordWrap
        }
        Item {
            x: 62
            y: 136
            width: 1476
            height: 680
            visible: ["pair", "plexchoice"].includes(mode)
            Text {
                text: "MARQUEE    /    " + qsTranslate("Nachtzaal", "BRONNEN")
                color: "#afb0b9"
                font.bold: true
                font.pixelSize: 16
                font.letterSpacing: 3
            }
            Text {
                y: 44
                textFormat: Text.PlainText
                text: mode === "pair" ? qsTranslate("Nachtzaal", "Koppel je account") : qsTranslate("Nachtzaal", "Kies je Plex-server")
                width: parent.width
                elide: Text.ElideRight
                color: "white"
                font.pixelSize: 51
                font.bold: true
            }
            Text {
                y: 122
                textFormat: Text.PlainText
                text: mode === "pair" ? codeHint : qsTranslate("Nachtzaal", "Kies de server waarvan je de bibliotheek wilt gebruiken.")
                color: "#bfc2c9"
                font.pixelSize: 23
            }
            Rectangle {
                x: 0
                y: 200
                width: 470
                height: 279
                radius: 24
                color: "#191a20"
                NavIcon {
                    symbol: 6
                    width: 84
                    height: 84
                    anchors.horizontalCenter: parent.horizontalCenter
                    y: 41
                    ink: "#d4d5dc"
                }
                Text {
                    width: parent.width - 32
                    x: 16
                    y: 157
                    textFormat: Text.PlainText
                    text: mode === "pair" ? codeLabel : choices.length + " servers"
                    elide: Text.ElideRight
                    horizontalAlignment: Text.AlignHCenter
                    color: "white"
                    font.bold: true
                    font.pixelSize: 31
                }
            }
            ListView {
                id: deviceList
                objectName: "deviceChoices"
                x: 510
                y: 200
                width: 966
                height: 430
                clip: true
                spacing: 9
                currentIndex: pos
                highlightMoveDuration: 0
                // The clipped viewport must follow D-pad selection even without a Qt highlight delegate.
                onCurrentIndexChanged: if (currentIndex >= 0)
                    positionViewAtIndex(currentIndex, ListView.Contain)
                model: mode === "plexchoice" ? choices : [qsTranslate("Nachtzaal", "Annuleren")]
                delegate: Rectangle {
                    id: deviceChoice
                    required property int index
                    required property string modelData
                    width: deviceList.width
                    height: 66
                    radius: 13
                    color: pos === index ? "#f4f4f6" : "#222329"
                    Text {
                        x: 23
                        width: parent.width - 55
                        anchors.verticalCenter: parent.verticalCenter
                        textFormat: Text.PlainText
                        text: deviceChoice.modelData
                        elide: Text.ElideRight
                        color: pos === index ? "#17181b" : "#f2f2f5"
                        font.pixelSize: 24
                    }
                    MouseArea {
                        anchors.fill: parent
                        onClicked: {
                            pos = index
                            zone = "content"
                            execute()
                        }
                    }
                }
            }
        }
        Rectangle {
            anchors.fill: parent
            visible: showMarqueePlayer
            color: "black"
            VideoOutput {
                id: screen
                objectName: "videoSurface"
                anchors.fill: parent
            }
            Image {
                objectName: "sdrImageSurface"
                anchors.fill: parent
                visible: win.externalPlayback && typeof win.video.frameUrl !== "undefined"
                source: visible ? win.video.frameUrl : ""
                cache: false
                asynchronous: false
                fillMode: Image.PreserveAspectFit
            }
            TVPlayer {
                id: tvPlayer
                objectName: "tvPlayer"
                anchors.fill: parent
                visible: playback && !startupHold
                player: video
                externalEngine: externalPlayback
                title: playerTitle
                qualitySummary: (typeof video.previewOutput !== "undefined" && video.previewOutput) ? video.previewOutput : (hub.playbackQuality || "")
                extraSubs: extSubs
                externalCue: cue
                bridge: hub
                seekStepSeconds: hub.seekStep
                subtitlePolicy: hub.subtitlePolicy
                allowVideoPlay: win.mayPlayVideo
                episodeId: playback && playingRow.type === "Episode" ? resolvedPlaybackId : ""
                episodeOptions: win.episodeShelf
                episodeOptionsLoading: win.episodeShelfLoading
                onExternalIndexChanged: win.cue = ""
                onEpisodesRequested: loadEpisodeShelf()
                onEpisodePicked: row => pickEpisode(row)
                nextEpisodeTitle: playback && nextEpisode.id ? (nextEpisode.title || qsTranslate("Nachtzaal", "Volgende aflevering")) : ""
                onExitRequested: stopPlay()
                onSkipRequested: delta => skipEpisode(delta)
                onUserSeek: pendingSeek = 0
            }
            StartupSlate {
                objectName: "startupSlate"
                anchors.fill: parent
                visible: startupHold && playback
                row: win.activeTitle || ({})
                fallbackTitle: playerTitle
                switching: syncingDisplay
            }
        }
        Rectangle {
            x: bodyLeft
            y: canvas.height - height - 20
            height: 54
            width: Math.min(bodyWidth, msg.implicitWidth + 48)
            radius: 12
            color: "#ee23262e"
            visible: message !== "" || busy || playerLoading
            Text {
                id: msg
                textFormat: Text.PlainText
                anchors.centerIn: parent
                width: parent.width - 48
                elide: Text.ElideRight
                text: message || (playerLoading ? qsTranslate("Nachtzaal", "Speler openen…") : (mode === "plexchoice" ? qsTranslate("Nachtzaal", "Plex-server verbinden…") : qsTranslate("Nachtzaal", "Bibliotheek laden…")))
                color: "white"
                font.pixelSize: 21
            }
        }
        Rectangle {
            anchors.fill: parent
            visible: returnPrompt
            color: "#ee07090c"
            z: 20
            Column {
                anchors.centerIn: parent
                spacing: 25
                Text {
                    textFormat: Text.PlainText
                    text: qsTranslate("Nachtzaal", "Terug naar Nachtzaal?")
                    font.pixelSize: 52
                    font.bold: true
                    color: "white"
                }
                Text {
                    width: 800
                    wrapMode: Text.WordWrap
                    font.pixelSize: 24
                    color: "#c4c6cf"
                    text: hub.activeExternal ? qsTranslate("Nachtzaal", "Je keert terug naar Marquee.") : qsTranslate("Nachtzaal", "Je kijkpositie wordt bewaard.")
                }
                Row {
                    spacing: 15
                    Repeater {
                        model: [qsTranslate("Nachtzaal", "Terug naar Nachtzaal"), qsTranslate("Nachtzaal", "Blijf")]
                        delegate: Chip {
                            required property int index
                            required property string modelData
                            text: modelData
                            chosen: returnChoice === index
                            onClicked: {
                                returnChoice = index
                                pickReturn()
                            }
                        }
                    }
                }
            }
        }
        TVSearchKeyboard {
            id: searchBoard
            anchors.fill: parent
            z: 30
            leftInset: bodyLeft
            query: libraryRoot ? librarySearchDraft : search.text
            scopeLabel: libraryRoot ? caption : ""
            onInsert: text => insertSearchText(text)
            onErase: eraseSearchText()
            onSearch: submitSearch(searchBoard.query)
            onDismiss: win.dismissSearch()
        }
        MetadataSettings {
            id: metadataUI
            anchors.fill: parent
            z: 120
            backend: hub
            onClosed: focusRoot()
        }
        TVChoices {
            id: networkProtocolSheet
            objectName: "networkProtocolSheet"
            onDismissed: networkForm.protocolFocus()
            onPicked: at => {
                networkForm.protocol = networkForm.protocolValues[at] || "auto"
                networkForm.protocolFocus()
            }
        }
        TVDialog {
            id: networkLogoutDialog
            objectName: "networkLogoutDialog"
            dialogTitle: qsTranslate("Nachtzaal", "Netwerkmap Ontkoppelen") + "?"
            explanation: qsTranslate("Nachtzaal", "Alleen de lokale koppeling wordt verwijderd. De bestanden op de server blijven behouden.")
            confirmLabel: qsTranslate("Nachtzaal", "Afmelden")
            onAccepted: {
                if (hub.networkLogout(networkKind)) {
                    shelves = []
                    memories = ({})
                    activateTab(0)
                } else
                    networkForm.protocolFocus()
            }
            onRejected: networkForm.protocolFocus()
        }
        Maintenance {
            id: maintenanceUI
            anchors.fill: parent
            z: 120
            backend: hub
            version: win.releaseVersion
            onClosed: focusRoot()
            onReport: message => status(message)
        }
        TVDialog {
            id: infoDialog
            dialogTitle: infoHeading
            explanation: infoBody
            confirmLabel: qsTranslate("Nachtzaal", "Begrepen")
            single: true
            onAccepted: focusRoot()
            onRejected: focusRoot()
        }
        TVDialog {
            id: nextDialog
            ignoreKeyRepeats: true
            explanation: nextEpisode.title || ""
            confirmLabel: qsTranslate("Nachtzaal", "Afspelen")
            dialogTitle: qsTranslate("Nachtzaal", "Volgende aflevering afspelen?")
            onAccepted: skipEpisode(1)
            onRejected: focusRoot()
        }
        TVChoices {
            id: audioDeviceSheet
            objectName: "audioDeviceSheet"
            onDismissed: focusRoot()
            onPicked: at => {
                const item = hdmiDeviceOptions[at]
                if (item)
                    filmOSPlayer.selectAudioDevice(item.value)
                focusRoot()
            }
        }
        TVChoices {
            id: audioCodecSheet
            objectName: "audioCodecSheet"
            onDismissed: {
                if (audioCodecFamily >= 0)
                    openAudioFamilies()
                else
                    focusRoot()
            }
            onPicked: at => {
                if (audioCodecFamily < 0) {
                    if (audioGroups[at]) {
                        audioCodecFocus = at
                        openAudioTier(at)
                    }
                    return
                }
                filmOSPlayer.setAudioCodecTier(audioGroups[audioCodecFamily].name, at)
                openAudioFamilies()
            }
        }
        Connections {
            target: filmOSPlayer
            function onAudioSearchFinished(devices) {
                if (message === audioSearchLabel)
                    message = ""
                if (mode !== "settings" || settingSections[settingsSection]?.key !== "general")
                    return
                const options = [
                    {
                        value: "",
                        label: "PulseAudio / PCM"
                    }
                ].concat(devices)
                hdmiDeviceOptions = options
                const selected = options.findIndex(r => r.value === filmOSPlayer.audioDevice)
                audioDeviceSheet.open(devices.length ? audioDeviceLabel() : (qsTranslate("Nachtzaal", "Geen HDMI-apparaten gevonden")), options.map(r => r.label), Math.max(0, selected))
            }
            function onAudioSettingsError(reason) {
                status(reason)
            }
        }
        TVChoices {
            id: sourcePreferenceSheet
            objectName: "sourcePreferenceSheet"
            description: qsTranslate("Nachtzaal", "Kies je voorkeursbron als een titel op zowel Plex als Jellyfin staat. Kies Automatisch om de beste beschikbare versie af te spelen.")
            onDismissed: focusRoot()
            onPicked: at => {
                const value = sourcePreferenceValues[at]
                if (value && canChooseSource)
                    hub.setPreferred(value)
                focusRoot()
            }
        }
        TVChoices {
            id: languageSheet
            objectName: "interfaceLanguageSheet"
            onDismissed: focusRoot()
            onPicked: at => {
                hub.setInterfaceLanguage(at === 1 ? "en" : "nl")
                focusRoot()
            }
        }
        TVChoices {
            id: subtitleSheet
            objectName: "filmSubtitleSheet"
            onDismissed: focusRoot()
            onPicked: at => {
                const r = subtitleMenuRows[at]
                if (r && detail.id) {
                    let map = Object.assign({}, subtitlePick)
                    map[detail.id] = r.key
                    subtitlePick = map
                }
                focusRoot()
            }
        }
        TVChoices {
            id: filterSheet
            objectName: "libraryFilterSheet"
            onDismissed: focusRoot()
            onPicked: at => {
                if (pos === 0) {
                    if (directionalSort)
                        sortDescending = sortMode === at ? !sortDescending : at !== 0
                    sortMode = at
                } else if (pos === 1)
                    seenMode = at
                else
                    genre = at ? options[at] : ""
                listing = []
                loadGroup(group, folder, libraryQuery)
                focusRoot()
            }
        }
        TVDialog {
            id: powerDialog
            objectName: "powerDialog"
            ignoreKeyRepeats: true
            dialogTitle: qsTranslate("Nachtzaal", "Nachtzaal afsluiten?")
            allowConfirm: hub.canPowerOffImage
            explanation: allowConfirm ? (qsTranslate("Nachtzaal", "Herstart dit apparaat of schakel het uit.")) : (qsTranslate("Nachtzaal", "Herstarten en uitschakelen kan alleen vanuit een opgestarte Nachtzaal-image."))
            confirmLabel: qsTranslate("Nachtzaal", "Herstarten")
            extraLabel: qsTranslate("Nachtzaal", "Uitschakelen")
            onRejected: focusRoot()
            onAccepted: {
                focusRoot()
                hub.requestReboot()
            }
            onExtraAccepted: {
                focusRoot()
                hub.requestPowerOff()
            }
        }
        TVDialog {
            id: logoutDialog
            objectName: "providerLogoutDialog"
            explanation: qsTranslate("Nachtzaal", "Je meldt dit account alleen af in Nachtzaal. Je bibliotheek op de server blijft behouden.")
            confirmLabel: qsTranslate("Nachtzaal", "Afmelden")
            dialogTitle: qsTranslate("Nachtzaal", "Afmelden bij ") + (doLogoutPlex ? "Plex" : "Jellyfin") + "?"
            onAccepted: {
                const signedOut = doLogoutPlex ? hub.logoutPlex() : hub.logout()
                if (!signedOut) {
                    if (doLogoutPlex)
                        plexSignOut.forceActiveFocus()
                    else
                        jellyfinSignOut.forceActiveFocus()
                    return
                }
                shelves = []
                memories = ({})
                activateTab(0)
            }
            onRejected: {
                if (mode === "plexlogin")
                    plexSignOut.forceActiveFocus()
                else if (mode === "login")
                    jellyfinSignOut.forceActiveFocus()
                else
                    focusRoot()
            }
        }
    }
    // The HDMI projector may appear after login. Follow the actual system
    // default on hotplug/profile changes; do not pin the old analogue sink.
    MediaDevices {
        id: playbackDevices
    }
    MediaPlayer {
        id: embeddedVideo
        autoPlay: false
        objectName: "mediaEngine"
        videoOutput: screen
        audioOutput: AudioOutput {
            muted: startupHold
            device: playbackDevices.defaultAudioOutput
        }
    }
    Connections {
        target: win.video
        ignoreUnknownSignals: true
        function onReturnRequested() {
            if (playback)
                stopPlay()
        }
        function onMediaStatusChanged() {
            if (!playback)
                return
            if (video.mediaStatus === MediaPlayer.EndOfMedia) {
                stopPlay()
                if (nextEpisode.id) {
                    nextDialog.open()
                    nextDialog.choice = 1
                }
            }
        }
        function onPlaybackStateChanged() {
            if (video.playbackState !== MediaPlayer.PlayingState || !playback || startupHold)
                return
            if (!mayPlayVideo) {
                video.pause()
                return
            }
            resumeNeedsAction = false
            if (!started) {
                started = true
                hub.report("", pendingSeek > 0 ? pendingSeek : Math.round(video.position), false)
            }
        }
        function onErrorOccurred(error, errorString) {
            if (playback) {
                stopPlay()
                status(externalPlayback && errorString ? errorString : qsTranslate("Nachtzaal", "Afspelen mislukt. Controleer het bronformaat of gebruik de losse speler in Instellingen."))
            }
        }
    }
}
