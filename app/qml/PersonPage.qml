import QtQuick
import QtQuick.Controls

Item {
    id: page
    property var record: ({})
    property var profile: ({})
    property bool loading: false
    property int current: -1
    readonly property var titles: profile.titles || []
    readonly property int columns: Math.max(1, Math.floor((width - 76) / 182))
    signal picked(var row)
    signal back
    function reveal(i) {
        if (i < 0) {
            scroller.contentY = 0
            return
        }
        let pt = cards.mapToItem(body, 0, Math.floor(i / columns) * 270)
        if (pt.y < scroller.contentY + 35)
            scroller.contentY = Math.max(0, pt.y - 40)
        else if (pt.y + 222 > scroller.contentY + scroller.height)
            scroller.contentY = Math.max(0, Math.min(scroller.contentHeight - scroller.height, pt.y + 240 - scroller.height))
    }
    onRecordChanged: scroller.contentY = 0
    onCurrentChanged: reveal(current)
    Rectangle {
        anchors.fill: parent
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop {
                position: 0
                color: "#f5302830"
            }
            GradientStop {
                position: 1
                color: "#ee262331"
            }
        }
    }
    Flickable {
        id: scroller
        objectName: "personScroll"
        anchors.fill: parent
        clip: true
        contentWidth: width
        contentHeight: body.implicitHeight + 52
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: ScrollBar {
            policy: ScrollBar.AsNeeded
        }
        Column {
            id: body
            x: 36
            y: 24
            width: scroller.width - 76
            spacing: 25
            Chip {
                objectName: "personBack"
                text: qsTranslate("Nachtzaal", "‹  Terug")
                chosen: page.current < 0
                onClicked: page.back()
            }
            Row {
                id: hero
                width: parent.width
                spacing: 36
                Rectangle {
                    width: Math.min(254, Math.round(hero.width * .23))
                    height: Math.round(width * 1.35)
                    radius: 12
                    color: "#4b4050"
                    Text {
                        anchors.centerIn: parent
                        textFormat: Text.PlainText
                        text: page.record.name || ""
                        width: parent.width - 20
                        horizontalAlignment: Text.AlignHCenter
                        wrapMode: Text.WordWrap
                        font.pixelSize: 26
                        color: "#eadfe6"
                    }
                    Image {
                        id: portrait
                        objectName: "personPortrait"
                        anchors.fill: parent
                        anchors.margins: 2
                        source: page.profile.portrait || page.record.photo || ""
                        sourceSize.width: 420
                        fillMode: Image.PreserveAspectFit
                        asynchronous: true
                        visible: status === Image.Ready
                    }
                }
                Column {
                    width: hero.width - hero.spacing - hero.children[0].width
                    spacing: 12
                    Text {
                        objectName: "personName"
                        textFormat: Text.PlainText
                        text: page.record.name || ""
                        width: parent.width
                        wrapMode: Text.WordWrap
                        maximumLineCount: 2
                        color: "#fff"
                        font.pixelSize: 50
                        font.bold: true
                    }
                    Text {
                        textFormat: Text.PlainText
                        visible: !!text
                        text: page.profile.jobs || qsTranslate("Nachtzaal", "Acteur")
                        color: "#e1d7de"
                        font.pixelSize: 25
                    }
                    Text {
                        textFormat: Text.PlainText
                        visible: !!page.profile.birth
                        text: qsTranslate("Nachtzaal", "Geboren  ·  ") + (page.profile.birth || "")
                        color: "#ddd2d8"
                        font.pixelSize: 20
                    }
                    Text {
                        textFormat: Text.PlainText
                        visible: !!page.record.role
                        text: qsTranslate("Nachtzaal", "Rol in deze titel  ·  ") + (page.record.role || "")
                        color: "#ddd2d8"
                        font.pixelSize: 18
                    }
                    Text {
                        objectName: "personBio"
                        textFormat: Text.PlainText
                        visible: !!text
                        text: page.profile.bio || ""
                        width: parent.width
                        wrapMode: Text.WordWrap
                        maximumLineCount: 9
                        elide: Text.ElideRight
                        color: "#f0e9ed"
                        font.pixelSize: 21
                        lineHeight: 1.13
                    }
                    Text {
                        textFormat: Text.PlainText
                        visible: !!page.profile.bio
                        text: qsTranslate("Nachtzaal", "Biografie via Plex Discover · Wikipedia")
                        color: "#d4b8be"
                        font.pixelSize: 15
                    }
                    Chip {
                        visible: !!page.profile.publicUrl
                        text: qsTranslate("Nachtzaal", "Volledige filmografie op Plex  ↗")
                        onClicked: Qt.openUrlExternally(page.profile.publicUrl)
                    }
                }
            }
            Text {
                text: qsTranslate("Nachtzaal", "Films en series in je bibliotheek")
                color: "white"
                font.pixelSize: 30
                font.bold: true
            }
            Text {
                text: page.loading ? qsTranslate("Nachtzaal", "Bibliotheek doorzoeken…") : qsTranslate("Nachtzaal", "Geen andere titels gevonden.")
                visible: page.loading || !page.titles.length
                color: "#e3d8df"
                font.pixelSize: 20
            }
            Grid {
                id: cards
                objectName: "personTitles"
                width: parent.width
                columns: page.columns
                rowSpacing: 10
                columnSpacing: 12
                Repeater {
                    model: page.titles
                    delegate: Tile {
                        objectName: "personTitleCard"
                        required property int index
                        required property var modelData
                        dataRow: modelData.creditCaption ? Object.assign({}, modelData, {
                            sub: modelData.creditCaption
                        }) : modelData
                        width: 170
                        height: 260
                        selected: page.current === index
                        onPicked: page.picked(modelData)
                    }
                }
            }
        }
    }
}
