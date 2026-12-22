import QtQuick
import QtQuick.Shapes

// Original, monochrome vector navigation symbols: identical strokes at every density.
Item {
    id: icon
    required property int symbol
    property color ink: "#bfc2c9"
    readonly property var paths: ["M3 11 L12 3 L21 11 M5 10 V21 H10 V15 H14 V21 H19 V10", "M3 9 H21 V20 H3 Z M3 9 L2 5 L20 2 L21 6 Z M7 4 L10 7 M13 3 L16 6", "M3 5 H21 V17 H3 Z M8 21 H16 M12 17 V21", "M16.5 16.5 L22 22 M18.5 10.5 A8 8 0 1 1 2.5 10.5 A8 8 0 1 1 18.5 10.5", "M7 6 H17 C20 6 21 9 22 17 C22.5 21 19.5 21 17.5 18 L16 16 H8 L6.5 18 C4.5 21 1.5 21 2 17 C3 9 4 6 7 6 Z M6 11 H10 M8 9 V13 M16 11 H16.1 M18.5 13 H18.6", "M3 6 H9 M13 6 H21 M9 3 V9 M3 17 H15 M19 17 H21 M15 14 V20", "M2 4 H22 V17 H2 Z M8 21 H16 M12 17 V21", "M3 3 H21 V16 H3 Z M5 20 H19 M8 23 H16", "M3 21 H21 L19 15 H5 Z M8 15 V7 M10 5 A2 2 0 1 1 6 5 A2 2 0 1 1 10 5 M15 12 H17", "M6 6 L17 17 L11 22 V2 L17 7 L6 18", "M12 2 V12 M6 5.5 A9 9 0 1 0 18 5.5"]
    Shape {
        width: 24
        height: 24
        anchors.centerIn: parent
        scale: Math.min(icon.width, icon.height) / 24
        ShapePath {
            strokeColor: icon.ink
            fillColor: "transparent"
            strokeWidth: 1.75
            capStyle: ShapePath.RoundCap
            joinStyle: ShapePath.RoundJoin
            PathSvg {
                path: icon.paths[icon.symbol] || ""
            }
        }
    }
}
