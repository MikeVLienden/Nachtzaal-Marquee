import QtQuick
import QtQuick.Controls

Item {
    id: page
    property var record: ({})
    property var info: ({})
    property int currentAction: -1
    property bool resumeEnabled: true
    readonly property int posterAction: 6
    readonly property string playLabel: page.resumeEnabled && page.record.progress > 0 ? qsTranslate("Nachtzaal", "Verder kijken") : qsTranslate("Nachtzaal", "Afspelen")
    signal pickAction(int index)
    signal pickPerson(var row)
    readonly property var people: meta.cast || []
    property int activeCast: -1
    readonly property int castColumns: Math.max(1, Math.floor((castFlow.width + castFlow.spacing) / (138 + castFlow.spacing)))
    function castStep(index, dx, dy) {
        const cols = castColumns
        const delta = dx || dy * cols
        if (!delta)
            return -1
        for (let i = index + delta; i >= 0 && i < people.length; i += delta) {
            if (dx && Math.floor(i / cols) !== Math.floor(index / cols))
                break
            if (people[i].actorId)
                return i
        }
        // A shorter row may have no card in the same column.
        if (dy) {
            const row = Math.floor(index / cols) + dy
            if (row >= 0 && row * cols < people.length) {
                for (let i = Math.min(people.length - 1, (row + 1) * cols - 1); i >= row * cols; i--)
                    if (people[i].actorId)
                        return i
            }
        }
        return -1
    }
    function showCast() {
        const tile = castRepeater.itemAt(activeCast)
        const pt = tile ? tile.mapToItem(body, 0, 0) : castShelf.mapToItem(body, 0, 0)
        const bottom = pt.y + (tile ? tile.height : 160)
        if (bottom > scroller.contentY + scroller.height - 24)
            step(bottom - (scroller.contentY + scroller.height) + 36)
        else if (pt.y < scroller.contentY + 10)
            step(pt.y - scroller.contentY - 20)
    }
    onActiveCastChanged: if (activeCast >= 0)
        Qt.callLater(showCast)
    property bool canMark: false
    property bool marking: false
    property bool softwareSubtitles: false
    property bool subtitleSelectionEnabled: true
    property string chosenSubtitle: ""
    readonly property var subtitleOptions: (meta.subtitleChoices || []).filter(s => !softwareSubtitles || s.software)
    readonly property bool canChooseSubtitle: subtitleSelectionEnabled && subtitleOptions.length > 0
    readonly property string subtitleLabel: chosenSubtitle === "off" ? qsTranslate("Nachtzaal", "Uit") : (subtitleOptions.find(s => s.key === chosenSubtitle) || {}).label || formats.subtitles || qsTranslate("Nachtzaal", "Automatisch")
    function showSubtitles() {
        const pt = streamTable.mapToItem(body, 0, streamTable.height)
        if (pt.y > scroller.contentY + scroller.height - 35)
            step(pt.y - (scroller.contentY + scroller.height) + 60)
    }
    property var watchedOverride
    readonly property bool watched: typeof watchedOverride === "boolean" ? watchedOverride : typeof meta.watched === "boolean" ? meta.watched : !!record.played
    readonly property var actions: canMark ? [0, 3, 1, 2] : [0, 1, 2]
    function moveAction(index, dx) {
        if (index === 4)
            return 0
        const navigation = [posterAction].concat(actions)
        return navigation[Math.max(0, Math.min(navigation.length - 1, navigation.indexOf(index) + dx))]
    }

    readonly property var meta: info.facts || ({})
    readonly property var ratings: Object.keys(meta.ratings || {}).length ? meta.ratings : (record.scores || ({}))
    readonly property var formats: meta.streams || ({})
    readonly property bool canScroll: scroller.contentHeight > scroller.height + 2
    function step(delta) {
        scroller.contentY = Math.max(0, Math.min(scroller.contentHeight - scroller.height, scroller.contentY + delta))
    }
    function resetScroll() {
        scroller.contentY = 0
    }
    onRecordChanged: resetScroll()

    Rectangle {
        anchors.fill: parent
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop {
                position: 0
                color: "#f2252529"
            }
            GradientStop {
                position: 1
                color: "#be3a383d"
            }
        }
    }
    Flickable {
        id: scroller
        objectName: "detailScroll"
        anchors.fill: parent
        clip: true
        contentWidth: width
        contentHeight: body.implicitHeight + 56
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: ScrollBar {
            policy: ScrollBar.AsNeeded
        }
        Column {
            id: body
            x: 36
            y: 22
            width: scroller.width - 76
            spacing: 32
            Text {
                objectName: "detailLibraryHeading"
                text: page.record.type === "Episode" ? qsTranslate("Nachtzaal", "Series") : qsTranslate("Nachtzaal", "Films")
                color: "#d5d3d5"
                font.pixelSize: 21
                font.bold: true
            }
            Row {
                id: top
                width: parent.width
                spacing: 36
                Column {
                    width: Math.min(255, Math.round(top.width * .23))
                    Rectangle {
                        id: poster
                        objectName: "detailPoster"
                        readonly property bool selected: page.currentAction === page.posterAction
                        width: parent.width
                        height: Math.round(width * 1.5)
                        radius: 10
                        color: "#222125"
                        Image {
                            anchors.fill: parent
                            anchors.margins: 2
                            source: page.record.poster || ""
                            asynchronous: true
                            sourceSize.width: 510
                            fillMode: Image.PreserveAspectFit
                        }
                        Rectangle {
                            objectName: "detailPosterFocus"
                            anchors.fill: parent
                            color: "transparent"
                            radius: 10
                            border.color: poster.selected ? "#fff" : "#55515a"
                            border.width: poster.selected ? 3 : 2
                        }
                        Rectangle {
                            anchors.centerIn: parent
                            width: 63
                            height: 63
                            radius: 32
                            color: "#a9141415"
                            border.width: 2
                            border.color: "#ece9e6"
                            Text {
                                anchors.centerIn: parent
                                text: "▶"
                                font.pixelSize: 28
                                color: "#fff"
                            }
                        }
                        TapHandler {
                            onTapped: page.pickAction(page.posterAction)
                        }
                        Accessible.role: Accessible.Button
                        Accessible.name: page.playLabel
                        Accessible.onPressAction: page.pickAction(page.posterAction)
                    }
                    Rectangle {
                        objectName: "detailWatchedBadge"
                        width: parent.width
                        height: visible ? 40 : 0
                        visible: page.watched
                        color: "#5b5559"
                        radius: 6
                        Text {
                            anchors.centerIn: parent
                            text: qsTranslate("Nachtzaal", "✓  Bekeken")
                            color: "white"
                            font.pixelSize: 18
                            font.bold: true
                        }
                    }
                }
                Column {
                    id: profile
                    width: top.width - poster.width - top.spacing - 6
                    spacing: 13
                    Text {
                        objectName: "detailTitle"
                        textFormat: Text.PlainText
                        text: page.record.title || ""
                        width: parent.width
                        wrapMode: Text.WordWrap
                        maximumLineCount: 2
                        elide: Text.ElideRight
                        color: "white"
                        font.pixelSize: 48
                        font.bold: true
                    }
                    Text {
                        objectName: "detailDirector"
                        textFormat: Text.PlainText
                        visible: !!page.meta.directors
                        text: qsTranslate("Nachtzaal", "Regie: ") + (page.meta.directors || "")
                        width: parent.width
                        elide: Text.ElideRight
                        color: "#dad7da"
                        font.pixelSize: 20
                    }
                    Text {
                        objectName: "detailMetadata"
                        textFormat: Text.PlainText
                        text: [page.meta.contentRating, page.record.sub, (page.meta.genres || page.record.genres || []).slice(0, 4).join(", ")].filter(x => x).join("   ·   ")
                        width: parent.width
                        elide: Text.ElideRight
                        color: "#e3dfe2"
                        font.pixelSize: 21
                    }
                    Flow {
                        objectName: "detailRatings"
                        width: parent.width
                        visible: Object.keys(page.ratings).length > 0
                        spacing: 24
                        Repeater {
                            model: ["IMDb", "RT critici", "RT publiek", "TMDb"].filter(k => page.ratings[k] !== undefined).concat(Object.keys(page.ratings).filter(k => !["IMDb", "RT critici", "RT publiek", "TMDb"].includes(k)))
                            delegate: ProviderRating {
                                objectName: "detailRating"
                                required property string modelData
                                provider: modelData
                                score: page.ratings[modelData]
                            }
                        }
                    }
                    Item {
                        width: parent.width
                        height: 8
                    }
                    Row {
                        objectName: "detailActions"
                        spacing: 15
                        Repeater {
                            model: page.actions
                            delegate: Button {
                                id: action
                                required property int modelData
                                readonly property bool primary: modelData === 0
                                readonly property bool mark: modelData === 3
                                readonly property bool selected: page.currentAction === modelData
                                objectName: mark ? "markWatchedButton" : primary ? "detailPlayButton" : ""
                                text: primary ? page.playLabel : mark ? (page.watched ? qsTranslate("Nachtzaal", "Markeren als niet bekeken") : qsTranslate("Nachtzaal", "Markeren als bekeken")) : modelData === 1 ? qsTranslate("Nachtzaal", "Vanaf begin") : qsTranslate("Nachtzaal", "Terug")
                                Accessible.name: text
                                focusPolicy: Qt.NoFocus
                                hoverEnabled: true
                                height: 53
                                enabled: !mark || !page.marking
                                width: mark ? 58 : Math.max(primary ? 131 : 80, actionLabel.implicitWidth + (primary ? 62 : 29))
                                onClicked: page.pickAction(modelData)
                                ToolTip.visible: mark && hovered
                                ToolTip.text: text
                                background: Rectangle {
                                    antialiasing: true
                                    radius: 7
                                    color: action.primary ? "#ffda19" : action.hovered || action.selected ? "#5b555a" : action.mark ? "transparent" : "#454146"
                                    border.width: action.selected ? 3 : 0
                                    border.color: "#fff"
                                }
                                contentItem: Item {
                                    Image {
                                        objectName: "detailWatchIcon"
                                        visible: action.mark
                                        anchors.centerIn: parent
                                        width: 31
                                        height: 31
                                        source: !visible ? "" : page.marking ? "MarkPending.svg" : page.watched ? "MarkWatched.svg" : "MarkUnwatched.svg"
                                        sourceSize: Qt.size(124, 124)
                                        smooth: true
                                    }
                                    Image {
                                        objectName: "detailPlayIcon"
                                        visible: action.primary
                                        x: 15
                                        anchors.verticalCenter: parent.verticalCenter
                                        width: 27
                                        height: 27
                                        source: visible ? "DetailPlay.svg" : ""
                                        sourceSize: Qt.size(108, 108)
                                        smooth: true
                                    }
                                    Text {
                                        id: actionLabel
                                        visible: !action.mark
                                        textFormat: Text.PlainText
                                        text: action.text
                                        x: action.primary ? 48 : 0
                                        width: parent.width - x - (action.primary ? 10 : 0)
                                        height: parent.height
                                        color: action.primary ? "#242018" : "#fff"
                                        font.pixelSize: 21
                                        font.bold: !action.primary
                                        horizontalAlignment: action.primary ? Text.AlignLeft : Text.AlignHCenter
                                        verticalAlignment: Text.AlignVCenter
                                    }
                                }
                            }
                        }
                    }
                    Item {
                        width: parent.width
                        height: 8
                    }
                    Text {
                        objectName: "detailSummary"
                        textFormat: Text.PlainText
                        text: page.record.overview || ""
                        visible: text.length > 0
                        width: Math.min(parent.width, 900)
                        wrapMode: Text.WordWrap
                        maximumLineCount: 6
                        elide: Text.ElideRight
                        color: "#eeeaec"
                        font.pixelSize: 22
                        lineHeight: 1.15
                    }
                    Column {
                        id: streamTable
                        objectName: "detailStreams"
                        visible: !!(page.formats.video || page.formats.audio || page.formats.subtitles || page.canChooseSubtitle)
                        width: parent.width
                        spacing: 5
                        Repeater {
                            model: [["Video", page.formats.video], ["Audio", page.formats.audio]]
                            delegate: Row {
                                required property var modelData
                                visible: !!modelData[1]
                                width: parent.width
                                spacing: 16
                                Text {
                                    textFormat: Text.PlainText
                                    text: parent.modelData[0]
                                    width: 138
                                    color: "#cec9cd"
                                    font.pixelSize: 18
                                }
                                Text {
                                    textFormat: Text.PlainText
                                    text: parent.modelData[1] || ""
                                    width: parent.width - 154
                                    elide: Text.ElideRight
                                    color: "white"
                                    font.pixelSize: 18
                                    font.bold: true
                                }
                            }
                        }
                        Row {
                            visible: page.canChooseSubtitle || !!page.formats.subtitles
                            width: parent.width
                            spacing: 16
                            Text {
                                text: qsTranslate("Nachtzaal", "Ondertitels")
                                width: 138
                                color: "#cec9cd"
                                font.pixelSize: 18
                            }
                            Text {
                                visible: !page.canChooseSubtitle
                                textFormat: Text.PlainText
                                text: page.formats.subtitles || ""
                                font.pixelSize: 18
                                color: "white"
                            }
                            Button {
                                id: subtitleButton
                                objectName: "detailSubtitleButton"
                                visible: page.canChooseSubtitle
                                focusPolicy: Qt.NoFocus
                                hoverEnabled: true
                                height: 28
                                text: page.subtitleLabel + "  ▾"
                                width: Math.min(parent.width - 154, subLabel.implicitWidth + 12)
                                padding: 2
                                onClicked: page.pickAction(4)
                                Accessible.name: qsTranslate("Nachtzaal", "Ondertitels kiezen: ") + page.subtitleLabel
                                background: Rectangle {
                                    radius: 5
                                    color: subtitleButton.hovered ? "#504947" : "transparent"
                                    border.width: page.currentAction === 4 ? 2 : 0
                                    border.color: "#ffda19"
                                }
                                contentItem: Text {
                                    id: subLabel
                                    text: subtitleButton.text
                                    textFormat: Text.PlainText
                                    elide: Text.ElideRight
                                    color: "#ffda19"
                                    font.pixelSize: 18
                                    font.bold: true
                                }
                            }
                        }
                    }
                    QualityStrip {
                        visible: !page.formats.video && !!info.scope && !!info.labels && info.labels.length > 0
                        width: parent.width
                        info: page.info
                    }
                }
            }
            Column {
                id: castShelf
                objectName: "detailCast"
                width: parent.width
                spacing: 12
                visible: !!page.people.length
                Text {
                    text: "Cast"
                    color: "white"
                    font.pixelSize: 29
                    font.bold: true
                }
                Flow {
                    id: castFlow
                    width: parent.width
                    spacing: 12
                    Repeater {
                        id: castRepeater
                        model: page.people
                        delegate: Column {
                            id: credit
                            objectName: "castPersonTile"
                            required property var modelData
                            required property int index
                            Accessible.role: modelData.actorId ? Accessible.Button : Accessible.StaticText
                            Accessible.name: modelData.name || ""
                            Accessible.onPressAction: if (modelData.actorId)
                                page.pickPerson(modelData)
                            TapHandler {
                                enabled: !!credit.modelData.actorId
                                onTapped: page.pickPerson(credit.modelData)
                            }
                            width: 138
                            spacing: 4
                            Rectangle {
                                width: 96
                                height: 96
                                radius: 48
                                anchors.horizontalCenter: parent.horizontalCenter
                                color: "#494451"
                                Text {
                                    textFormat: Text.PlainText
                                    text: (modelData.name || "").split(" ").slice(0, 2).map(x => x.charAt(0)).join("")
                                    anchors.centerIn: parent
                                    color: "#e1d8dd"
                                    font.bold: true
                                    font.pixelSize: 26
                                }
                                Image {
                                    id: portrait
                                    objectName: "castPortrait"
                                    anchors.fill: parent
                                    source: modelData.photo || ""
                                    sourceSize.width: 192
                                    fillMode: Image.PreserveAspectCrop
                                    visible: status === Image.Ready
                                    asynchronous: true
                                }
                                Rectangle {
                                    objectName: "castFocusRing"
                                    anchors.fill: parent
                                    radius: 48
                                    color: "transparent"
                                    antialiasing: true
                                    border.width: page.activeCast === credit.index ? 3 : 0
                                    border.color: "#ffda19"
                                }
                            }
                            Text {
                                textFormat: Text.PlainText
                                text: modelData.name || ""
                                width: parent.width
                                elide: Text.ElideRight
                                horizontalAlignment: Text.AlignHCenter
                                color: "white"
                                font.pixelSize: 17
                                font.bold: true
                            }
                            Text {
                                textFormat: Text.PlainText
                                text: modelData.role || ""
                                width: parent.width
                                elide: Text.ElideRight
                                horizontalAlignment: Text.AlignHCenter
                                color: "#cac4cb"
                                font.pixelSize: 15
                            }
                        }
                    }
                }
            }
            Column {
                objectName: "detailReviews"
                width: parent.width
                spacing: 12
                visible: !!(page.meta.reviews || []).length
                Text {
                    text: qsTranslate("Nachtzaal", "Recensies")
                    color: "white"
                    font.pixelSize: 29
                    font.bold: true
                }
                Repeater {
                    model: page.meta.reviews || []
                    delegate: Rectangle {
                        required property var modelData
                        width: Math.min(parent.width, 880)
                        height: review.implicitHeight + 24
                        radius: 9
                        color: "#333137"
                        Column {
                            id: review
                            x: 12
                            y: 12
                            width: parent.width - 24
                            spacing: 6
                            Text {
                                textFormat: Text.PlainText
                                text: parent.parent.modelData.author || "" // qmllint disable missing-property
                                visible: !!text
                                color: "#fff"
                                font.pixelSize: 18
                                font.bold: true
                            }
                            Text {
                                textFormat: Text.PlainText
                                text: parent.parent.modelData.text || "" // qmllint disable missing-property
                                width: parent.width
                                wrapMode: Text.WordWrap
                                color: "#e0dce1"
                                font.pixelSize: 18
                            }
                        }
                    }
                }
            }
        }
    }
}
