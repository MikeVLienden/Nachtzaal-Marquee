import QtQuick

// A title card, never presented as a captured frame or a measured sink-ready signal.
Rectangle {
    id: slate
    color: "#101014"
    required property var row
    required property string fallbackTitle
    required property bool switching
    readonly property string wide: row.backdrop || ""
    readonly property string poster: row.poster || ""
    Image {
        anchors.fill: parent
        visible: slate.visible && status === Image.Ready
        source: slate.visible ? slate.wide : ""
        sourceSize.width: 1600
        fillMode: Image.PreserveAspectCrop
        asynchronous: true
        cache: true
        opacity: .73
    }
    Rectangle {
        anchors.fill: parent
        gradient: Gradient {
            GradientStop {
                position: 0
                color: "#0c08080b"
            }
            GradientStop {
                position: .45
                color: "#4508080b"
            }
            GradientStop {
                position: 1
                color: "#f50b0b10"
            }
        }
    }
    Row {
        x: 78
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 86
        spacing: 30
        Image {
            visible: !slate.wide && status === Image.Ready
            width: 132
            height: 185
            sourceSize.width: 200
            fillMode: Image.PreserveAspectFit
            source: slate.visible && !slate.wide ? slate.poster : ""
            cache: true
            asynchronous: true
        }
        Column {
            anchors.verticalCenter: parent.verticalCenter
            spacing: 11
            Text {
                text: "MARQUEE    /    " + (slate.row.type === "Episode" ? qsTranslate("Nachtzaal", "AFLEVERING") : "VIDEO")

                color: "#ffc0b7"
                font.pixelSize: 17
                font.bold: true
                font.letterSpacing: 2
            }
            Text {
                text: slate.fallbackTitle || slate.row.title || ""
                textFormat: Text.PlainText
                width: 1250
                elide: Text.ElideRight
                color: "white"
                font.pixelSize: 52
                font.bold: true
            }
            Text {
                text: slate.switching ? qsTranslate("Nachtzaal", "Beeldfrequentie afstemmen…") : qsTranslate("Nachtzaal", "Video openen…")
                color: "#d0cfd3"
                font.pixelSize: 24
            }
        }
    }
    MouseArea {
        anchors.fill: parent
        acceptedButtons: Qt.AllButtons
    }
}
