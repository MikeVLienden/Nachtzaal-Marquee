import QtQuick

FocusScope {
    id: s
    anchors.fill: parent
    z: 101
    visible: false
    property string heading: ""
    property var options: []
    property int selected: -1
    property int cursor: 0
    property string description: ""
    property bool forwardHome: false
    signal picked(int at)
    signal dismissed
    function open(title, rows, current) {
        heading = title
        options = rows
        selected = current
        cursor = Math.max(0, current)
        visible = true
        forceActiveFocus()
        list.positionViewAtIndex(cursor, ListView.Contain)
    }
    function reject() {
        visible = false
        dismissed()
    }
    function choose() {
        if (!options.length)
            return
        visible = false
        picked(cursor)
    }
    Keys.onPressed: e => {
        if (forwardHome && [Qt.Key_Home, Qt.Key_HomePage].includes(e.key)) {
            e.accepted = false
            return
        }
        if (e.key === Qt.Key_Up || e.key === Qt.Key_Down) {
            cursor = Math.max(0, Math.min(options.length - 1, cursor + (e.key === Qt.Key_Up ? -1 : 1)))
            list.positionViewAtIndex(cursor, ListView.Contain)
        } else if ([Qt.Key_Return, Qt.Key_Enter, Qt.Key_Select, Qt.Key_Space].includes(e.key))
            choose()
        else if ([Qt.Key_Back, Qt.Key_Backspace, Qt.Key_Escape, Qt.Key_Left].includes(e.key))
            reject()
        e.accepted = true
    }
    Rectangle {
        anchors.fill: parent
        color: "#ad000000"
        MouseArea {
            anchors.fill: parent
            onClicked: s.reject()
        }
    }
    Rectangle {
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        width: 630
        color: "#17181c"
        MouseArea {
            anchors.fill: parent
        }
        Column {
            id: header
            x: 42
            y: 50
            width: 546
            spacing: 16
            Text {
                text: qsTranslate("Nachtzaal", "NACHTZAAL    /    BIBLIOTHEEK").replace("NACHTZAAL", "MARQUEE")
                color: "#aeb0b6"
                font.pixelSize: 15
                font.bold: true
                font.letterSpacing: 3
            }
            Text {
                width: parent.width
                text: s.heading
                color: "white"
                font.pixelSize: 43
                font.bold: true
                wrapMode: Text.WordWrap
            }
            Text {
                width: parent.width
                visible: s.description.length > 0
                text: s.description
                textFormat: Text.PlainText
                color: "#bec0c8"
                font.pixelSize: 22
                lineHeight: 1.12
                wrapMode: Text.WordWrap
            }
        }
        ListView {
            id: list
            x: 30
            y: Math.max(170, header.y + header.height + 16)
            width: 570
            height: Math.max(0, parent.height - y - 82)
            clip: true
            model: s.options
            currentIndex: s.cursor
            spacing: 6
            delegate: Rectangle {
                id: r
                objectName: "choiceRow" + index
                required property string modelData
                required property int index
                width: list.width
                height: 64
                radius: 13
                color: s.cursor === index ? "#f2f2f5" : "#24252a"
                Text {
                    anchors.left: parent.left
                    anchors.leftMargin: 22
                    anchors.verticalCenter: parent.verticalCenter
                    width: parent.width - 85
                    elide: Text.ElideRight
                    text: r.modelData
                    textFormat: Text.PlainText
                    color: s.cursor === r.index ? "#101116" : "#eee"
                    font.pixelSize: 24
                }
                Text {
                    anchors.right: parent.right
                    anchors.rightMargin: 22
                    anchors.verticalCenter: parent.verticalCenter
                    text: s.selected === r.index ? "✓" : ""
                    font.pixelSize: 27
                    color: s.cursor === r.index ? "#101116" : "#eee"
                }
                MouseArea {
                    anchors.fill: parent
                    onClicked: {
                        s.cursor = r.index
                        s.choose()
                    }
                }
            }
        }
        Text {
            x: 45
            anchors.bottom: parent.bottom
            anchors.bottomMargin: 36
            text: qsTranslate("Nachtzaal", "↑ ↓   Kies       OK   Bevestig       ←   Terug")
            color: "#b9bbc4"
            font.pixelSize: 19
        }
    }
}
