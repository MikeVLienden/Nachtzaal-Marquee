import QtQuick

// A chip is ONE actual source version: never put a 4K tag from Plex beside audio
// from a different Jellyfin file and imply that they are available together.
Item {
    id: strip
    property var info: ({})
    property bool showBadges: false
    readonly property var badges: info.badges || []
    visible: showBadges ? badges.length > 0 : !!info.scope
    height: showBadges ? 40 : 37
    Row {
        id: badgeRow
        objectName: "qualityBadgeRow"
        anchors.fill: parent
        visible: strip.showBadges && strip.badges.length > 0
        spacing: 10
        Text {
            objectName: "qualityBadgeHeading"
            anchors.verticalCenter: parent.verticalCenter
            text: qsTranslate("Nachtzaal", "Beeldkwaliteit:")
            textFormat: Text.PlainText
            color: "#e6e9f1"
            font.pixelSize: 17
            font.bold: true
        }
        Repeater {
            model: strip.badges
            delegate: Rectangle {
                required property var modelData
                objectName: "filmQualityBadge"
                anchors.verticalCenter: parent.verticalCenter
                implicitWidth: badgeLabel.implicitWidth + 24
                width: implicitWidth
                height: 32
                radius: 8
                color: modelData.kind === "range" ? "#302426" : modelData.kind === "sound" ? "#222a36" : "#252931"
                border.width: 1
                border.color: modelData.kind === "range" ? "#84574f" : modelData.kind === "sound" ? "#515e75" : "#4b5360"
                Text {
                    id: badgeLabel
                    anchors.centerIn: parent
                    text: parent.modelData.text
                    textFormat: Text.PlainText
                    color: parent.modelData.kind === "range" ? "#ffd9cf" : parent.modelData.kind === "sound" ? "#deebff" : "#f2f4f8"
                    font.pixelSize: 16
                    font.bold: true
                }
            }
        }
    }
    Row {
        id: legacy
        anchors.fill: parent
        visible: !strip.showBadges
        readonly property var info: strip.info
        readonly property var versions: info.labels || []
        readonly property int cap: width >= 950 ? 3 : 2
        readonly property int shown: Math.min(cap, versions.length)
        readonly property int remaining: versions.length - shown + (info.extra || 0)
        readonly property string sourceHeading: (info.scope || "").startsWith("Voorbeeld ") ? qsTranslate("Nachtzaal", "Voorbeeld ") + info.scope.slice(10) : qsTranslate("Nachtzaal", info.scope || "")
        spacing: 9
        clip: true
        Accessible.role: Accessible.StaticText
        Accessible.name: sourceHeading + ": " + versions.join("; ")
        Text {
            id: scope
            anchors.verticalCenter: parent.verticalCenter
            text: legacy.sourceHeading
            textFormat: Text.PlainText
            font.pixelSize: 17
            font.bold: true
            color: "#babcc7"
        }
        Repeater {
            model: legacy.versions.slice(0, legacy.shown)
            delegate: Rectangle {
                required property string modelData
                width: Math.max(35, Math.min(label.implicitWidth + 26, (strip.width - scope.width - (legacy.remaining ? 58 : 0) - (legacy.shown + 1) * legacy.spacing) / Math.max(1, legacy.shown)))
                height: 34
                radius: 9
                color: "#ec20222a"
                border.width: 1
                border.color: "#665f6877"
                Text {
                    id: label
                    anchors.fill: parent
                    anchors.leftMargin: 12
                    anchors.rightMargin: 12
                    verticalAlignment: Text.AlignVCenter
                    text: parent.modelData || ""
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    font.pixelSize: 17
                    font.bold: true
                    color: "#f2f2f5"
                }
            }
        }
        Text {
            visible: legacy.remaining > 0
            anchors.verticalCenter: parent.verticalCenter
            text: "+" + legacy.remaining
            font.pixelSize: 17
            color: "#d6d7dc"
        }
    }
}
