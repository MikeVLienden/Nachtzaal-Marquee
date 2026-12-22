import QtQuick
import QtQuick.Controls

Button {
    id: self
    property bool chosen: false
    activeFocusOnTab: true
    implicitHeight: 54
    implicitWidth: Math.max(90, label.implicitWidth + 40)
    hoverEnabled: true
    padding: 14
    background: Rectangle {
        radius: height / 2
        color: (self.activeFocus || self.chosen) ? "#F2F2F4" : "#23262e"
        border.width: 0
    }
    contentItem: Text {
        id: label
        textFormat: Text.PlainText
        text: self.text
        color: (self.activeFocus || self.chosen) ? "#141414" : "#F2F2F4"
        font.pixelSize: 21
        font.weight: 600
        verticalAlignment: Text.AlignVCenter
        horizontalAlignment: Text.AlignHCenter
    }
}
