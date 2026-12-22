import QtQuick
import QtQuick.Window

Window {
    id: boot
    objectName: "nachtzaalBootSplash"
    color: "#0b0c12"
    flags: Qt.FramelessWindowHint
    visibility: Window.FullScreen
    readonly property real scaleUnit: Math.max(0.65, Math.min(width / 1920, height / 1080))
    Column {
        anchors.centerIn: parent
        spacing: Math.round(8 * boot.scaleUnit)
        Image {
            anchors.horizontalCenter: parent.horizontalCenter
            width: Math.round(176 * boot.scaleUnit)
            height: width
            sourceSize: Qt.size(Math.ceil(width * Screen.devicePixelRatio), Math.ceil(height * Screen.devicePixelRatio))
            source: "MarqueeMark.svg"
            smooth: true
            fillMode: Image.PreserveAspectFit
        }
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: "NACHTZAAL"
            textFormat: Text.PlainText
            color: "#fff2ec"
            renderType: Text.NativeRendering
            font {
                pixelSize: Math.round(51 * boot.scaleUnit)
                weight: Font.Bold
                letterSpacing: 4 * boot.scaleUnit
            }
        }
    }
}
