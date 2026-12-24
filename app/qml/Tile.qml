import QtQuick
import QtQuick.Effects
import QtQuick.Shapes

Item {
    id: c
    property var dataRow: ({})
    property bool selected: false
    property bool wide: false
    property bool seriesFirst: false
    property bool showPosterRatings: false
    readonly property var posterScores: (c.dataRow || {}).scores || ({})
    function hasScore(provider) {
        const s = c.posterScores[provider]
        return s !== undefined && s !== null && String(s).trim() !== ""
    }
    readonly property string resumePoster: c.seriesFirst && c.dataRow.type === "Episode" ? (c.dataRow.seriesPoster || "") : ""
    property bool episodeArtFallback: false
    onResumePosterChanged: episodeArtFallback = false

    // Older offline catalog snapshots have the same values joined in sub.
    readonly property var oldEpisode: ((c.dataRow.sub || "").match(/^(S\d+ · E\d+)? {3}(.+)$/) || [])
    readonly property string resumeSeries: c.seriesFirst && c.dataRow.type === "Episode" ? (c.dataRow.seriesTitle || c.oldEpisode[2] || "") : ""
    readonly property string tileTitle: c.resumeSeries || c.dataRow.title || ""
    readonly property string tileSubtitle: c.resumeSeries ? (c.dataRow.title || "") : (c.dataRow.sub || "")
    readonly property string tileEpisodeCode: c.resumeSeries ? (c.dataRow.episodeCode || c.oldEpisode[1] || "") : ""
    // Focus, artwork and optional enlargement are INSIDE the delegate's footprint.
    // This remains true at either end of a clipped ListView/GridView, at every DPR.
    property real inset: selected ? 5 : 10
    Behavior on inset {
        NumberAnimation {
            duration: 105
            easing.type: Easing.OutCubic
        }
    }
    readonly property bool sw: GraphicsInfo.api === GraphicsInfo.Software || GraphicsInfo.api === GraphicsInfo.Unknown
    signal picked
    signal pointed
    signal unpointed
    signal paintReady(string url, int requested, int pixelsW, int pixelsH)

    Item {
        id: frame
        anchors.fill: parent
        anchors.margins: c.inset
        Rectangle {
            id: mask
            anchors.fill: art
            radius: 12
            color: "white"
            layer.enabled: !c.sw
            visible: false
        }
        Item {
            id: art
            anchors.top: parent.top
            anchors.topMargin: 4
            anchors.horizontalCenter: parent.horizontalCenter
            width: Math.max(0, c.seriesFirst ? Math.min(parent.width - 8, (parent.height - 72) * 2 / 3) : parent.width - 8)
            height: Math.max(0, c.seriesFirst ? Math.round(width * 1.5) : parent.height - 8)
            layer.enabled: !c.sw
            layer.effect: MultiEffect {
                maskEnabled: true
                maskSource: mask
            }
            Rectangle {
                anchors.fill: parent
                color: "#23262e"
                radius: 12
            }
            Image {
                id: cover
                objectName: "tileArtwork"
                anchors.fill: parent
                source: c.resumePoster && !c.episodeArtFallback ? c.resumePoster : (c.dataRow.poster || "")
                sourceSize.width: c.wide ? 640 : 470
                cache: true
                asynchronous: true
                fillMode: c.seriesFirst ? Image.PreserveAspectFit : Image.PreserveAspectCrop
                clip: true
                visible: status === Image.Ready
                onStatusChanged: {
                    if (status === Image.Ready)
                        c.paintReady(source.toString(), c.wide ? 640 : 470, implicitWidth, implicitHeight)
                    else if (status === Image.Error && c.resumePoster && !c.episodeArtFallback)
                        c.episodeArtFallback = true
                }
            }
            Item {
                anchors.fill: parent
                visible: !cover.visible
                Text {
                    textFormat: Text.PlainText
                    anchors.centerIn: parent
                    color: "#aaa7a1"
                    font.pixelSize: 46
                    text: "▰"
                }
            }
            Rectangle {
                anchors.fill: parent
                visible: !c.seriesFirst
                gradient: Gradient {
                    GradientStop {
                        position: 0
                        color: "transparent"
                    }
                    GradientStop {
                        position: .45
                        color: "transparent"
                    }
                    GradientStop {
                        position: 1
                        color: "#f508090c"
                    }
                }
            }
            Row {
                id: posterRatings
                objectName: "posterRatings"
                visible: imdb.active || tomatoes.active || popcorn.active || jellyfinScore.active || jellyfinCritics.active || omdbTomatoes.active || localTomatoes.active || localTvdb.active || seriesTmdb.active || seriesImdb.active
                // Jellyfin scores fill in only for titles without any Plex score, so a card never mixes sources.
                readonly property bool plexScored: ["IMDb", "RT critici", "RT publiek"].some(k => c.hasScore(k))
                x: 8
                y: 8
                spacing: 4
                transformOrigin: Item.TopLeft
                readonly property real availableWidth: Math.max(0, art.width - (c.dataRow.played ? 50 : 16))
                scale: Math.min(0.7, availableWidth / Math.max(1, implicitWidth))
                // Rotten Tomatoes first (critics above audience), IMDb in the second column.
                Column {
                    visible: tomatoes.active || popcorn.active || omdbTomatoes.active || localTomatoes.active
                    spacing: 3
                    ScorePill {
                        id: tomatoes
                        provider: "RT critici"
                    }
                    ScorePill {
                        id: popcorn
                        provider: "RT publiek"
                    }
                    ScorePill {
                        id: omdbTomatoes
                        provider: "Rotten Tomatoes (OMDb)"
                    }
                    ScorePill {
                        id: localTomatoes
                        provider: "Rotten Tomatoes"
                    }
                }
                Column {
                    spacing: 3
                    visible: imdb.active || localTvdb.active
                    ScorePill {
                        id: imdb
                        provider: "IMDb"
                    }
                    ScorePill {
                        id: localTvdb
                        provider: "TVDb"
                    }
                }
                // Series use provider-certified TMDb and IMDb ratings of the show itself.
                ScorePill {
                    id: seriesTmdb
                    provider: "TMDb"
                    seriesRating: true
                }
                ScorePill {
                    id: seriesImdb
                    provider: "IMDb"
                    seriesRating: true
                }
                // Jellyfin has no IMDb column: critics above audience, top left.
                Column {
                    visible: jellyfinCritics.active || jellyfinScore.active
                    spacing: 3
                    ScorePill {
                        id: jellyfinCritics
                        provider: "Critici"
                        fallback: true
                    }
                    ScorePill {
                        id: jellyfinScore
                        provider: "Community"
                        fallback: true
                    }
                }
            }
            Rectangle {
                visible: !!c.dataRow.played
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.margins: 10
                width: 30
                height: 30
                radius: 15
                color: "#dd101113"
                Text {
                    anchors.centerIn: parent
                    text: "✓"
                    textFormat: Text.PlainText
                    font.pixelSize: 21
                    font.bold: true
                    color: "#FF5C4D"
                }
            }
            Rectangle {
                anchors.bottom: parent.bottom
                height: 4
                width: parent.width * Math.min(1, c.dataRow.progress || 0)
                color: "#FF5C4D"
            }
            // Software rasterizers cannot render shader masks. Small antialiased corner caps
            // supply the same silhouette on the TV's black shelf gutter (no black overlay on text).
            Shape {
                anchors.fill: parent
                visible: c.sw
                ShapePath {
                    strokeWidth: -1
                    fillColor: "#000"
                    fillRule: ShapePath.OddEvenFill
                    PathSvg {
                        path: {
                            const w = art.width, h = art.height, r = 12
                            return "M0 0H" + w + "V" + h + "H0Z M" + r + " 0H" + (w - r) + "Q" + w + " 0 " + w + " " + r + "V" + (h - r) + "Q" + w + " " + h + " " + (w - r) + " " + h + "H" + r + "Q0 " + h + " 0 " + (h - r) + "V" + r + "Q0 0 " + r + " 0Z"
                        }
                    }
                }
            }
        }
        Column {
            parent: c.seriesFirst ? frame : art
            anchors.top: c.seriesFirst ? art.bottom : undefined
            anchors.bottom: c.seriesFirst ? undefined : parent.bottom
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.margins: c.seriesFirst ? 5 : 13
            spacing: 2
            Text {
                objectName: "tileTitle"
                textFormat: Text.PlainText
                text: c.tileTitle
                color: "white"
                width: parent.width
                font.bold: true
                font.pixelSize: c.wide ? 24 : 20
                elide: Text.ElideRight
            }
            Text {
                objectName: "tileSubtitle"
                textFormat: Text.PlainText
                text: c.tileSubtitle
                visible: text.length > 0
                color: "#cacbd2"
                width: parent.width
                font.pixelSize: 15
                elide: Text.ElideRight
            }
            Text {
                objectName: "tileEpisodeCode"
                textFormat: Text.PlainText
                text: c.tileEpisodeCode
                visible: text.length > 0
                color: "#cacbd2"
                width: parent.width
                font.pixelSize: 14
                elide: Text.ElideRight
            }
        }
        Rectangle {
            objectName: "tileFocus"
            anchors.fill: parent
            radius: 16
            antialiasing: true
            color: "transparent"
            border.width: c.selected ? 3 : 0
            border.color: "#fff"
        }
    }
    // Most posters use only two or three of the possible provider badges.
    // Avoid constructing the unused rating's text, images and layout for
    // every delegate (particularly the unrated Home shelves).
    component ScorePill: Loader {
        id: pill
        required property string provider
        property bool fallback: false
        property bool seriesRating: false
        readonly property var rawScore: c.posterScores[provider]
        active: c.showPosterRatings && c.dataRow.type === (seriesRating ? "Series" : "Movie") && c.hasScore(provider) && (!fallback || !posterRatings.plexScored)
        visible: active
        sourceComponent: Rectangle {
            color: "#ea101113"
            radius: 5
            width: badge.implicitWidth + 10
            height: badge.height
            ProviderRating {
                id: badge
                objectName: "posterScore"
                anchors.centerIn: parent
                compact: true
                provider: pill.provider
                score: String(pill.rawScore ?? "")
            }
        }
    }
    MouseArea {
        anchors.fill: parent
        hoverEnabled: true
        onPositionChanged: if (containsMouse)
            c.pointed()
        onExited: c.unpointed()
        onClicked: c.picked()
    }
    Accessible.role: Accessible.Button
    Accessible.name: [c.tileTitle, c.tileSubtitle, c.tileEpisodeCode].filter(s => s.length > 0).join(" · ")
}
