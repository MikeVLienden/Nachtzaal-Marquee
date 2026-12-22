import QtQuick
import QtQuick.Controls

Row {
    id: choices
    property int current: -1
    property bool networkSources: false
    signal picked(int index)
    spacing: 16
    Repeater {
        model: networkSources ? ["Plex", "Jellyfin", "SMB", "NFS"] : ["Plex", "Jellyfin"]
        delegate: Button {
            id: tile
            required property int index
            required property string modelData
            objectName: ["addPlex", "addJellyfin", "addSmb", "addNfs"][index]
            text: modelData
            Accessible.name: qsTranslate("Nachtzaal", "%1 toevoegen").arg(modelData)
            hoverEnabled: true
            focusPolicy: Qt.NoFocus
            width: 168
            height: 106
            onClicked: choices.picked(index)
            background: Rectangle {
                radius: 16
                color: tile.down ? "#383942" : (tile.hovered || choices.current === tile.index) ? "#2d3038" : "#1c1e25"
                border.width: choices.current === tile.index ? 3 : 1
                border.color: choices.current === tile.index ? "#f5f5f7" : "#3e414a"
            }
            contentItem: Item {
                Image {
                    objectName: ["plexMark", "jellyfinMark", "", ""][tile.index]
                    visible: tile.index < 2
                    anchors.centerIn: parent
                    width: 82
                    height: 82
                    source: tile.index === 0 ? "AddPlex.svg" : tile.index === 1 ? "AddJellyfin.svg" : ""
                    // Keep the 82-unit layout; rasterize the marks for a 4K canvas.
                    sourceSize: Qt.size(256, 256)
                    fillMode: Image.PreserveAspectFit
                }
                Text {
                    anchors.centerIn: parent
                    visible: tile.index >= 2
                    text: tile.modelData
                    color: "#f6f6f8"
                    font.pixelSize: 31
                    font.bold: true
                }
                Rectangle {
                    anchors.right: parent.right
                    width: 25
                    height: 25
                    radius: 13
                    color: "#3d404a"
                    Text {
                        anchors.centerIn: parent
                        text: "+"
                        color: "white"
                        font.pixelSize: 20
                        font.bold: true
                    }
                }
            }
        }
    }
}
