import QtQuick
import QtQuick.Controls

FocusScope {
    id: screen
    objectName: "metadataSettings"
    required property var backend
    anchors.fill: parent
    visible: false
    readonly property bool active: visible
    property string draftProvider: "none"
    signal closed

    function start() {
        draftProvider = backend.smbMetadataProvider === "omdb" ? "omdb" : "none"
        apiKey.clear()
        warning.text = ""
        visible = true
        providerButton.forceActiveFocus()
    }

    function dismiss() {
        if (providers.visible) {
            providers.visible = false
        }
        apiKey.clear()
        warning.text = ""
        draftProvider = "none"
        visible = false
        closed()
    }

    function submit() {
        const key = apiKey.text.trim()
        if (draftProvider === "omdb" && !key.length && !(backend.smbMetadataProvider === "omdb" && backend.smbMetadataKeyConfigured)) {
            warning.text = qsTranslate("NachtzaalMetadata", "Vul je eigen OMDb API-sleutel in.")
            apiKey.forceActiveFocus()
            return
        }
        if (!backend.setSmbMetadata(draftProvider, draftProvider === "omdb" ? key : "")) {
            warning.text = qsTranslate("NachtzaalMetadata", "Instellingen niet opgeslagen. Controleer je sleutel en probeer opnieuw.")
            return
        }
        dismiss()
    }

    Keys.onEscapePressed: dismiss()
    Keys.onPressed: event => {
        if (event.key === Qt.Key_Back) {
            dismiss()
            event.accepted = true
        }
    }

    Rectangle {
        anchors.fill: parent
        color: "#cc000000"
        MouseArea {
            anchors.fill: parent
        }
    }

    Rectangle {
        anchors.centerIn: parent
        width: Math.min(880, parent.width - 80)
        height: layout.height + 70
        radius: 25
        color: "#1a1b20"
        border.color: "#35373e"
        Column {
            id: layout
            x: 35
            y: 35
            width: parent.width - 70
            spacing: 16
            Text {
                width: parent.width
                text: qsTranslate("NachtzaalMetadata", "Metadata Scraper")
                textFormat: Text.PlainText
                color: "white"
                font.pixelSize: 38
                font.bold: true
            }
            Text {
                width: parent.width
                text: qsTranslate("NachtzaalMetadata", "Kies een optionele metadatabron voor je SMB-bibliotheek. Lokale NFO-bestanden werken ook zonder online scraper.")
                textFormat: Text.PlainText
                wrapMode: Text.WordWrap
                color: "#ddd"
                font.pixelSize: 22
            }
            Chip {
                id: providerButton
                objectName: "metadataProvider"
                width: parent.width
                text: (screen.draftProvider === "omdb" ? "OMDb" : qsTranslate("NachtzaalMetadata", "Uit (Alleen Lokaal)")) + "  \u25be"
                onClicked: providers.open(qsTranslate("NachtzaalMetadata", "Metadata Scraper"), [qsTranslate("NachtzaalMetadata", "Uit (Alleen Lokaal)"), "OMDb"], screen.draftProvider === "omdb" ? 1 : 0)
                Keys.onRightPressed: clicked()
                Keys.onPressed: event => {
                    if ([Qt.Key_Return, Qt.Key_Enter, Qt.Key_Select].includes(event.key)) {
                        clicked()
                        event.accepted = true
                    }
                }
                KeyNavigation.down: apiKey.visible ? apiKey : saveButton
                KeyNavigation.tab: apiKey.visible ? apiKey : saveButton
            }
            Text {
                width: parent.width
                visible: screen.draftProvider === "omdb"
                text: qsTranslate("NachtzaalMetadata", "OMDb ontvangt de IMDb-ID of titel en jaar van je films en series. Gebruik je eigen API-sleutel (omdbapi.com/apikey.aspx).")
                textFormat: Text.PlainText
                wrapMode: Text.WordWrap
                color: "#ddd"
                font.pixelSize: 21
            }
            Text {
                width: parent.width
                visible: screen.draftProvider === "omdb"
                text: qsTranslate("NachtzaalMetadata", "Metadata: OMDb API door Brian Fritz (CC BY-NC 4.0, alleen niet-commercieel gebruik).")
                textFormat: Text.PlainText
                wrapMode: Text.WordWrap
                color: "#afb0b8"
                font.pixelSize: 18
            }
            TextField {
                id: apiKey
                objectName: "metadataApiKey"
                width: parent.width
                height: 54
                visible: screen.draftProvider === "omdb"
                echoMode: TextInput.Password
                inputMethodHints: Qt.ImhHiddenText | Qt.ImhNoPredictiveText | Qt.ImhSensitiveData
                placeholderText: screen.backend.smbMetadataProvider === "omdb" && screen.backend.smbMetadataKeyConfigured ? qsTranslate("NachtzaalMetadata", "Sleutel Opgeslagen (leeg laten om te behouden)") : qsTranslate("NachtzaalMetadata", "OMDb API-sleutel")
                font.pixelSize: 22
                maximumLength: 64
                onAccepted: saveButton.forceActiveFocus()
                KeyNavigation.up: providerButton
                KeyNavigation.down: saveButton
                KeyNavigation.tab: saveButton
            }
            Text {
                id: warning
                width: parent.width
                visible: text.length > 0
                textFormat: Text.PlainText
                wrapMode: Text.WordWrap
                font.pixelSize: 20
                color: "#ffa899"
            }
            Row {
                spacing: 14
                Chip {
                    id: saveButton
                    objectName: "metadataSave"
                    text: qsTranslate("Nachtzaal", "Opslaan")
                    onClicked: screen.submit()
                    Keys.onPressed: event => {
                        if ([Qt.Key_Return, Qt.Key_Enter, Qt.Key_Select].includes(event.key)) {
                            clicked()
                            event.accepted = true
                        }
                    }
                    KeyNavigation.up: apiKey.visible ? apiKey : providerButton
                    KeyNavigation.right: cancelButton
                    KeyNavigation.tab: cancelButton
                }
                Chip {
                    id: cancelButton
                    objectName: "metadataCancel"
                    text: qsTranslate("Nachtzaal", "Annuleren")
                    onClicked: screen.dismiss()
                    Keys.onPressed: event => {
                        if ([Qt.Key_Return, Qt.Key_Enter, Qt.Key_Select].includes(event.key)) {
                            clicked()
                            event.accepted = true
                        }
                    }
                    KeyNavigation.up: apiKey.visible ? apiKey : providerButton
                    KeyNavigation.left: saveButton
                    KeyNavigation.tab: providerButton
                }
            }
        }
    }

    TVChoices {
        id: providers
        objectName: "metadataProviderChoices"
        onPicked: at => {
            screen.draftProvider = at === 1 ? "omdb" : "none"
            if (screen.draftProvider === "none")
                apiKey.clear()
            warning.text = ""
            providerButton.forceActiveFocus()
        }
        onDismissed: providerButton.forceActiveFocus()
    }
}
