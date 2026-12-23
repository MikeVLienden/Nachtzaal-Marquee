import QtQuick

Item {
    id: screen
    // Keep section navigation separate from action navigation; controls do not move on refresh.
    required property var sections
    required property int section
    required property int rowIndex
    required property string focusZone
    function menuCase(value) {
        return value.replace(/(^|[\s\/-])([a-z])/g, (_, boundary, letter) => boundary + letter.toUpperCase()).replace(/\bBack-Up\b/g, "Back-up")
    }
    signal pickSection(int at)
    signal pickAction(int at)
    readonly property var page: sections[section] || ({
            title: "",
            hint: "",
            rows: []
        })
    Column {
        x: 0
        y: 76
        spacing: 8
        Text {
            text: qsTranslate("Nachtzaal", "NACHTZAAL    /    VOORKEUREN").replace("NACHTZAAL", "MARQUEE")
            color: "#aeb0b6"
            font.pixelSize: 15
            font.bold: true
            font.letterSpacing: 3
        }
        Text {
            text: qsTranslate("Nachtzaal", "Instellingen")
            color: "#f7f7f8"
            font.pixelSize: 51
            font.bold: true
            font.letterSpacing: -2
        }
    }
    Column {
        x: 0
        y: 215
        width: 380
        spacing: 8
        Repeater {
            model: screen.sections
            delegate: Rectangle {
                id: cat
                required property int index
                required property var modelData
                width: 380
                height: 76
                radius: 15
                readonly property bool chosen: screen.focusZone === "content" && screen.section === index
                readonly property bool active: screen.section === index
                color: chosen ? "#f6f6f8" : active ? "#23242a" : "transparent"
                Row {
                    x: 23
                    anchors.verticalCenter: parent.verticalCenter
                    spacing: 16
                    NavIcon {
                        width: 26
                        height: 26
                        anchors.verticalCenter: parent.verticalCenter
                        symbol: cat.modelData.icon
                        ink: cat.chosen ? "#141519" : "#cbccd1"
                    }
                    Text {
                        objectName: "settingsSidebarTitle-" + cat.index
                        width: cat.width - 23 - 26 - 16 - 48
                        elide: Text.ElideRight
                        text: screen.menuCase(cat.modelData.title)
                        color: cat.chosen ? "#141519" : "#ecedef"
                        font.pixelSize: 24
                        font.weight: Font.DemiBold
                    }
                }
                Text {
                    anchors.right: parent.right
                    anchors.rightMargin: 20
                    anchors.verticalCenter: parent.verticalCenter
                    text: "›"
                    font.pixelSize: 30
                    color: cat.chosen ? "#141519" : "#777981"
                }
                MouseArea {
                    anchors.fill: parent
                    onClicked: screen.pickSection(cat.index)
                }
            }
        }
    }
    Rectangle {
        x: 408
        y: 193
        width: parent.width - x
        height: 628
        radius: 26
        color: "#14151a"
        border.width: 1
        border.color: "#282a31"
        Row {
            objectName: "settingsMarqueeWordmark"
            visible: screen.page.key === "about"
            anchors.right: parent.right
            anchors.rightMargin: 30
            y: 13
            spacing: 0
            Image {
                source: "MarqueeMark.svg"
                width: 78
                height: 68
                sourceSize.width: 156
                sourceSize.height: 136
            }
            Text {
                text: "nachtzaal"
                anchors.verticalCenter: parent.verticalCenter
                color: "#f6f6f8"
                font.bold: true
                font.pixelSize: 36
                font.letterSpacing: -1
            }
        }
        Text {
            x: 38
            y: 31
            text: screen.menuCase(screen.page.title)
            color: "#f7f7f9"
            font.pixelSize: 37
            font.bold: true
        }
        Text {
            x: 38
            y: 86
            width: parent.width - 76
            text: screen.page.hint
            color: "#bec0c8"
            font.pixelSize: 22
            elide: Text.ElideRight
        }
        ListView {
            id: options
            x: 26
            y: 145
            width: parent.width - 52
            height: parent.height - y - 24
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            spacing: 7
            model: screen.page.rows || []
            currentIndex: screen.rowIndex
            highlightMoveDuration: 0
            onCurrentIndexChanged: if (currentIndex >= 0)
                positionViewAtIndex(currentIndex, ListView.Contain)
            delegate: Rectangle {
                id: opt
                objectName: "settingsAction-" + modelData[0]
                required property var modelData
                required property int index
                width: options.width
                height: 84
                radius: 14
                readonly property bool selected: screen.focusZone === "settingsRows" && screen.rowIndex === index
                readonly property bool hasSubtitle: !!modelData[2]
                color: selected ? "#f4f4f6" : "#202127"
                Text {
                    x: 22
                    y: opt.hasSubtitle ? 13 : (parent.height - height) / 2
                    text: screen.menuCase(opt.modelData[1])
                    width: parent.width - 110
                    elide: Text.ElideRight
                    color: opt.selected ? "#121318" : "#f2f2f5"
                    font.pixelSize: 23
                    font.bold: true
                }
                Text {
                    x: 22
                    y: 48
                    visible: opt.hasSubtitle
                    text: opt.modelData[2] || ""
                    width: parent.width - 105
                    elide: Text.ElideRight
                    color: opt.selected ? "#454650" : "#b9bac3"
                    font.pixelSize: 18
                }
                Text {
                    anchors.right: parent.right
                    anchors.rightMargin: 24
                    anchors.verticalCenter: parent.verticalCenter
                    text: "›"
                    font.pixelSize: 31
                    color: opt.selected ? "#141519" : "#c3c4cb"
                }
                MouseArea {
                    anchors.fill: parent
                    onClicked: screen.pickAction(opt.index)
                }
                Accessible.role: Accessible.Button
                Accessible.name: screen.menuCase(modelData[1]) + (hasSubtitle ? ". " + modelData[2] : "")
            }
        }
    }
}
