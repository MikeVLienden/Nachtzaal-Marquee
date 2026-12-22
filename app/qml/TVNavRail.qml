import QtQuick

// Fixed icon rail. Its footprint does not depend on D-pad focus or the active tab.
Item {
    id: rail
    objectName: "tvNavRail"
    required property var labels
    required property int activeTab
    required property int focusedTab
    required property bool ownsFocus
    signal browse(int index)
    signal choose(int index)
    readonly property int powerIndex: labels.length - 1
    width: 104

    Rectangle {
        anchors.fill: parent
        color: "#f006070a"
    }
    Rectangle {
        anchors.right: parent.right
        height: parent.height
        width: 1
        color: "#35a7a8b7"
    }
    Image {
        objectName: "railBrandMark"
        source: "MarqueeMark.svg"
        anchors.horizontalCenter: parent.horizontalCenter
        y: 21
        width: 106
        height: 106
        sourceSize.width: 216
        sourceSize.height: 216
        Accessible.role: Accessible.Graphic
        Accessible.name: "Marquee"
    }
    Repeater {
        model: rail.labels
        delegate: Item {
            id: hit
            required property int index
            required property string modelData
            objectName: "railDestination" + index
            anchors.horizontalCenter: parent.horizontalCenter
            y: index === rail.powerIndex ? rail.height - height - 43 : 155 + index * 88
            width: 84
            height: 72
            readonly property bool highlighted: rail.ownsFocus && rail.focusedTab === index
            readonly property bool current: rail.activeTab === index
            Accessible.role: index === rail.powerIndex ? Accessible.Button : Accessible.PageTab
            Accessible.name: modelData
            Accessible.focusable: true
            Accessible.focused: highlighted
            Accessible.selected: current
            Accessible.onPressAction: rail.choose(index)
            Rectangle {
                anchors.centerIn: parent
                width: 66
                height: 62
                radius: 20
                color: hit.highlighted ? "#f6f6f8" : hit.current ? "#312427" : "transparent"
            }
            Rectangle {
                anchors.left: parent.left
                anchors.verticalCenter: parent.verticalCenter
                height: hit.current ? 24 : 0
                width: 3
                radius: 1.5
                color: "#ff6555"
            }
            NavIcon {
                anchors.centerIn: parent
                width: 30
                height: 30
                symbol: hit.index === rail.powerIndex ? 10 : hit.index === rail.powerIndex - 1 ? 5 : hit.index
                ink: hit.highlighted ? "#16161a" : hit.current ? "#ff7867" : "#bfc1ca"
            }
            MouseArea {
                anchors.fill: parent
                hoverEnabled: true
                // A real movement can browse; appearing under a resting pointer cannot.
                onPositionChanged: if (containsMouse && !hit.highlighted)
                    rail.browse(hit.index)
                onClicked: rail.choose(hit.index)
            }
        }
    }
}
