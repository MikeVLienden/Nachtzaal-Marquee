import QtQuick
import QtQuick.Controls

Item {
    id: page
    property var record: ({})
    property var metadata: ({})
    property var episodes: []
    property bool loading: false
    property int currentEpisode: 0
    property int currentCast: 0
    property string focusSection: "header"
    readonly property var people: metadata.cast || []
    readonly property int episodeColumns: width >= 1480 ? 4 : 3
    readonly property var playableEpisodes: episodes.filter(row => row.type === "Episode" && row.available !== false)
    readonly property var resumeEpisode: playableEpisodes.find(row => !row.played && Number(row.progress) > 0) || null
    readonly property var playEpisode: resumeEpisode || playableEpisodes.find(row => !row.played) || playableEpisodes[0] || null
    signal playRequested
    signal episodePicked(int index)
    signal castPicked(int index)
    signal episodePointed(int index)
    signal castPointed(int index)
    signal playPointed

    function reveal(section, index) {
        grid.cancelFlick()
        grid.forceLayout()
        if (section === "episodes" && index >= 0 && index < grid.count) {
            grid.positionViewAtIndex(index, GridView.Contain)
            return
        }
        // GridView exposes headerItem as Item; our concrete header defines these aliases.
        const header = grid.headerItem
        if (!header)
            return
        // qmllint disable missing-property
        if (section === "cast" && header.castShelf.visible) {
            grid.contentY = Math.max(header.y, Math.min(grid.originY + grid.contentHeight - grid.height, header.castShelf.mapToItem(grid.contentItem, 0, 0).y - 12))
            if (index >= 0 && index < people.length)
                header.castStrip.positionViewAtIndex(index, ListView.Contain)
        } else if (section === "header" || section === "play")
            grid.contentY = header.y
        // qmllint enable missing-property
    }
    function deferReveal() {
        revealTimer.restart()
    }
    Timer {
        id: revealTimer
        interval: 40
        onTriggered: page.reveal(page.focusSection, page.focusSection === "cast" ? page.currentCast : page.currentEpisode)
    }
    Component.onCompleted: deferReveal()
    onWidthChanged: deferReveal()
    onHeightChanged: deferReveal()
    onFocusSectionChanged: deferReveal()
    onCurrentEpisodeChanged: if (focusSection === "episodes")
        deferReveal()
    onCurrentCastChanged: if (focusSection === "cast")
        deferReveal()

    GridView {
        id: grid
        objectName: "seasonGrid"
        anchors.fill: parent
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        model: page.episodes
        cellWidth: Math.floor((width - 10) / page.episodeColumns)
        cellHeight: Math.round((cellWidth - 20) * 9 / 16) + 77
        cacheBuffer: cellHeight
        currentIndex: -1
        highlightFollowsCurrentItem: false
        ScrollBar.vertical: ScrollBar {
            width: 7
            policy: ScrollBar.AsNeeded
        }
        header: Column {
            property alias castShelf: headerCast
            property alias castStrip: castList
            onHeightChanged: if (page.focusSection === "play" || page.focusSection === "header")
                page.deferReveal()
            width: grid.width - 18
            spacing: 26
            Row {
                width: parent.width
                spacing: 32
                Item {
                    width: Math.min(256, parent.width * .26)
                    height: width * 1.5
                    Rectangle {
                        anchors.fill: parent
                        radius: 12
                        color: "#20232a"
                    }
                    Image {
                        objectName: "seasonPoster"
                        anchors.fill: parent
                        source: page.metadata.poster || page.record.poster || ""
                        sourceSize.width: 512
                        asynchronous: true
                        fillMode: Image.PreserveAspectFit
                    }
                }
                Column {
                    width: parent.width - 32 - parent.children[0].width
                    spacing: 16
                    Text {
                        width: parent.width
                        textFormat: Text.PlainText
                        font.pixelSize: 54
                        font.bold: true
                        color: "#f2f2f4"
                        elide: Text.ElideRight
                        text: page.metadata.seriesTitle || page.record.seriesTitle || page.record.title || ""
                    }
                    Text {
                        width: parent.width
                        textFormat: Text.PlainText
                        font.pixelSize: 32
                        font.weight: Font.DemiBold
                        color: "#b3b5bf"
                        elide: Text.ElideRight
                        text: page.metadata.seasonTitle || page.record.title || ""
                    }
                    Text {
                        width: parent.width
                        textFormat: Text.PlainText
                        font.pixelSize: 23
                        color: "#cfd0d5"
                        wrapMode: Text.WordWrap
                        maximumLineCount: 4
                        elide: Text.ElideRight
                        text: page.metadata.overview || page.record.overview || ""
                        visible: text.length > 0
                    }
                    Chip {
                        objectName: "seasonPlay"
                        chosen: page.focusSection === "play"
                        enabled: !!page.playEpisode && !page.loading
                        focusPolicy: Qt.NoFocus
                        text: page.resumeEpisode ? qsTranslate("NachtzaalSeason", "Verder kijken") : qsTranslate("NachtzaalSeason", "Afspelen")
                        onClicked: page.playRequested()
                        HoverHandler {
                            onPointChanged: if (hovered)
                                page.playPointed()
                        }
                    }
                }
            }
            Column {
                id: headerCast
                objectName: "seasonCastShelf"
                width: parent.width
                spacing: 10
                visible: page.people.length > 0
                Text {
                    text: qsTranslate("NachtzaalSeason", "Cast & crew")
                    font.pixelSize: 31
                    font.bold: true
                    color: "white"
                }
                ListView {
                    id: castList
                    width: parent.width
                    height: 194
                    orientation: ListView.Horizontal
                    boundsBehavior: Flickable.StopAtBounds
                    clip: true
                    spacing: 10
                    model: page.people
                    delegate: Item {
                        id: person
                        property int castIndex: index
                        required property int index
                        required property var modelData
                        objectName: "seasonCastTile"
                        width: 155
                        height: castList.height
                        Rectangle {
                            anchors.fill: parent
                            anchors.margins: 3
                            radius: 12
                            color: page.focusSection === "cast" && page.currentCast === person.index ? "#342326" : "transparent"
                            border.color: "#ff6257"
                            border.width: page.focusSection === "cast" && page.currentCast === person.index ? 3 : 0
                        }
                        Column {
                            width: parent.width - 14
                            anchors.horizontalCenter: parent.horizontalCenter
                            y: 8
                            spacing: 4
                            Rectangle {
                                width: 118
                                height: width
                                radius: width / 2
                                anchors.horizontalCenter: parent.horizontalCenter
                                color: "#494451"
                                Text {
                                    anchors.centerIn: parent
                                    textFormat: Text.PlainText
                                    text: (person.modelData.name || "").split(" ").slice(0, 2).map(x => x.charAt(0)).join("")
                                    font.pixelSize: 28
                                    color: "white"
                                    font.bold: true
                                }
                                Image {
                                    anchors.fill: parent
                                    source: person.modelData.photo || ""
                                    sourceSize.width: 192
                                    fillMode: Image.PreserveAspectCrop
                                    visible: status === Image.Ready
                                    asynchronous: true
                                }
                            }
                            Text {
                                width: parent.width
                                textFormat: Text.PlainText
                                elide: Text.ElideRight
                                horizontalAlignment: Text.AlignHCenter
                                color: "white"
                                font.bold: true
                                font.pixelSize: 18
                                text: person.modelData.name || ""
                            }
                            Text {
                                width: parent.width
                                textFormat: Text.PlainText
                                elide: Text.ElideRight
                                horizontalAlignment: Text.AlignHCenter
                                color: "#babac2"
                                font.pixelSize: 16
                                text: person.modelData.role || ""
                            }
                        }
                        TapHandler {
                            onTapped: page.castPicked(person.index)
                        }
                        HoverHandler {
                            onPointChanged: if (hovered)
                                page.castPointed(person.index)
                        }
                    }
                }
            }
            Text {
                textFormat: Text.PlainText
                text: qsTranslate("NachtzaalSeason", "Afleveringen") + " (" + grid.count + ")"
                font.pixelSize: 31
                color: "white"
                font.bold: true
            }
            Text {
                visible: page.loading || grid.count === 0
                text: page.loading ? qsTranslate("NachtzaalSeason", "Laden...") : qsTranslate("NachtzaalSeason", "Geen afleveringen beschikbaar")
                font.pixelSize: 22
                color: "#babac2"
            }
        }
        delegate: Item {
            id: card
            objectName: "seasonEpisodeCard"
            required property int index
            required property var modelData
            readonly property int episodeIndex: index
            readonly property bool chosen: page.focusSection === "episodes" && page.currentEpisode === index
            width: grid.cellWidth
            height: grid.cellHeight
            Rectangle {
                anchors.fill: parent
                anchors.margins: 4
                radius: 10
                color: card.chosen ? "#342326" : "transparent"
                border.color: "#ff6257"
                border.width: card.chosen ? 3 : 0
            }
            Column {
                x: 10
                y: 10
                width: parent.width - 20
                spacing: 5
                Rectangle {
                    width: parent.width
                    height: width * 9 / 16
                    radius: 8
                    color: "#23262e"
                    clip: true
                    Image {
                        objectName: "seasonEpisodeArtwork"
                        anchors.fill: parent
                        source: card.modelData.episodeThumb || card.modelData.poster || card.modelData.backdrop || ""
                        sourceSize.width: 960
                        asynchronous: true
                        fillMode: Image.PreserveAspectCrop
                    }
                    Rectangle {
                        visible: !!card.modelData.played
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: 8
                        width: 34
                        height: 34
                        radius: 17
                        color: "#22242a"
                        Text {
                            anchors.centerIn: parent
                            text: "✓"
                            font.pixelSize: 22
                            color: "#ff6257"
                        }
                    }
                    Rectangle {
                        anchors.bottom: parent.bottom
                        height: 5
                        width: parent.width * Math.min(1, Math.max(0, card.modelData.progress || 0))
                        color: "#ff6257"
                    }
                }
                Text {
                    width: parent.width
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    font.pixelSize: 23
                    font.bold: true
                    color: "#f2f2f4"
                    text: card.modelData.title || ""
                }
                Text {
                    width: parent.width
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    font.pixelSize: 18
                    color: "#babac2"
                    text: card.modelData.episodeCode || card.modelData.sub || (qsTranslate("NachtzaalSeason", "Aflevering") + " " + (card.index + 1))
                }
            }
            TapHandler {
                onTapped: page.episodePicked(card.index)
            }
            HoverHandler {
                onPointChanged: if (hovered)
                    page.episodePointed(card.index)
            }
        }
    }
}
