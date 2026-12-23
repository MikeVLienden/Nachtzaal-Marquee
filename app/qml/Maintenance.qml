import QtQuick

Item {
    id: screen
    required property var backend
    required property string version
    signal closed
    signal report(string message)
    property bool waiting: false
    property string task: ""
    property var available: []
    property string selectedTag: ""
    readonly property bool active: waiting || backupConfirm.visible || secret.visible || feed.visible || channels.visible || confirm.visible

    function start(kind) {
        if (active)
            return
        task = kind
        if (kind === "updates") {
            waiting = true
            report(qsTranslate("Nachtzaal", "GitHub-versies ophalen…"))
            backend.maintenanceRun("versions", "")
        } else {
            backupConfirm.open()
        }
    }

    function dismissKeyboard() {
        if (!legacyKeyboard.visible)
            return false
        legacyKeyboard.finish(false, true)
        return true
    }

    function dismiss() {
        if (backupConfirm.visible)
            backupConfirm.reject()
        else if (secret.visible)
            secret.reject()
        else if (feed.visible)
            feed.reject()
        else if (channels.visible)
            channels.reject()
        else if (confirm.visible)
            confirm.reject()
    }

    function showFeed(beta) {
        const choices = available.filter(x => x.beta === beta)
        if (!choices.length) {
            report(qsTranslate("Nachtzaal", "Geen versies in dit kanaal."))
            closed()
            return
        }
        feed.rows = choices
        const title = beta ? qsTranslate("Nachtzaal", "Bètaversies") : qsTranslate("Nachtzaal", "Stabiele Versies")
        const index = choices.findIndex(x => x.tag.replace(/^v/, "") === screen.version)
        feed.open(title, choices.map(x => x.tag), index)
    }

    function submitPassword() {
        const value = pass.text
        if (!value.length) {
            warning.text = qsTranslate("Nachtzaal", "Vul een wachtwoord in.")
            return
        }
        secret.clear()
        runBackupOrRestore(value)
    }

    function runBackupOrRestore(password) {
        waiting = true
        report(qsTranslate("Nachtzaal", "Even wachten…"))
        backend.maintenanceRun(task, password)
    }

    Connections {
        target: screen.backend
        ignoreUnknownSignals: true
        function onMaintenanceDone(kind, result, note) {
            screen.waiting = false
            if (kind === "restore" && !note && result.length && result[0].legacyPasswordRequired === true) {
                secret.open()
                return
            }
            if (note)
                screen.report(note)
            if (kind === "versions" && !note && result.length) {
                screen.available = result
                channels.open(qsTranslate("Nachtzaal", "Marquee Bijwerken"), [qsTranslate("Nachtzaal", "Stabiele Versies"), qsTranslate("Nachtzaal", "Bètaversies")], 0)
            } else {
                if (kind === "versions" && !note)
                    screen.report(qsTranslate("Nachtzaal", "Geen compatibele Marquee-versies gevonden."))
                screen.closed()
            }
        }
    }

    TVChoices {
        id: channels
        objectName: "updateChannels"
        description: qsTranslate("Nachtzaal", "Kies een Marquee-versie. Nachtzaal en de Hades-speler worden niet gewijzigd.")
        onPicked: at => screen.showFeed(at === 1)
        onDismissed: screen.closed()
    }
    TVChoices {
        id: feed
        objectName: "updateVersions"
        property var rows: []
        onPicked: at => {
            if (!rows[at])
                return
            screen.selectedTag = rows[at].tag
            confirm.open()
        }
        onDismissed: {
            channels.open(qsTranslate("Nachtzaal", "Marquee Bijwerken"), [qsTranslate("Nachtzaal", "Stabiele Versies"), qsTranslate("Nachtzaal", "Bètaversies")], 0)
        }
    }
    TVDialog {
        id: confirm
        objectName: "updateConfirm"
        dialogTitle: qsTranslate("Nachtzaal", "Marquee %1 Installeren?").arg(screen.selectedTag)
        explanation: qsTranslate("Nachtzaal", "Marquee herstart. Je instellingen en koppelingen blijven behouden.")
        confirmLabel: qsTranslate("Nachtzaal", "Installeren")
        ignoreKeyRepeats: true
        onAccepted: {
            screen.waiting = true
            screen.report(qsTranslate("Nachtzaal", "Update downloaden en controleren…"))
            screen.backend.maintenanceRun("install", screen.selectedTag)
        }
        onRejected: screen.closed()
    }
    TVDialog {
        id: backupConfirm
        objectName: "backupRestoreConfirm"
        dialogTitle: screen.task === "backup" ? qsTranslate("Nachtzaal", "Back-up Maken") : qsTranslate("Nachtzaal", "Back-up Terugzetten")
        explanation: screen.task === "backup" ? qsTranslate("Nachtzaal", "Maakt nachtzaal-backup.nzb op %1 en vervangt een eerdere back-up op die partitie. De back-up bevat inloggegevens en is niet versleuteld. Kopieer het bestand voor het flashen naar een veilige plek.").arg(screen.backend.backupPartitionName || "Backup") : qsTranslate("Nachtzaal", "Zet nachtzaal-backup.nzb op %1. Gebruik alleen een back-up die je vertrouwt. Herstel vervangt je huidige Marquee-instellingen en koppelingen en herstart Marquee.").arg(screen.backend.backupPartitionName || "Backup")
        confirmLabel: screen.task === "backup" ? qsTranslate("Nachtzaal", "Opslaan") : qsTranslate("Nachtzaal", "Terugzetten")
        ignoreKeyRepeats: true
        onAccepted: screen.runBackupOrRestore("")
        onRejected: screen.closed()
    }
    FocusScope {
        id: secret
        objectName: "backupPasswordDialog"
        visible: false
        anchors.fill: parent
        z: 110
        function open() {
            warning.text = ""
            visible = true
            pass.forceActiveFocus()
        }
        function clear() {
            legacyKeyboard.cancel()
            pass.clear()
            visible = false
        }
        function reject() {
            clear()
            screen.closed()
        }
        Keys.onEscapePressed: reject()
        Keys.onPressed: event => {
            if (event.key === Qt.Key_Back) {
                reject()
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
            width: 820
            height: fields.height + 70
            radius: 25
            color: "#1a1b20"
            border.color: "#35373e"
            Column {
                id: fields
                x: 35
                y: 35
                width: parent.width - 70
                spacing: 16
                Text {
                    width: parent.width
                    color: "white"
                    font.pixelSize: 38
                    font.bold: true
                    text: qsTranslate("Nachtzaal", "Back-up Terugzetten")
                }
                Text {
                    width: parent.width
                    color: "#ddd"
                    font.pixelSize: 22
                    wrapMode: Text.WordWrap
                    text: qsTranslate("Nachtzaal", "Deze oudere back-up is versleuteld. Vul het oorspronkelijke wachtwoord in.")
                }
                TVEditField {
                    id: pass
                    keyboard: legacyKeyboard
                    objectName: "profileBackupPassword"
                    width: parent.width
                    height: 54
                    font.pixelSize: 22
                    echoMode: TextInput.Password
                    inputMethodHints: Qt.ImhHiddenText | Qt.ImhNoPredictiveText | Qt.ImhSensitiveData
                    placeholderText: qsTranslate("Nachtzaal", "Wachtwoord")
                    onAccepted: submit.forceActiveFocus()
                    Keys.onDownPressed: submit.forceActiveFocus()
                    KeyNavigation.tab: submit
                }
                Text {
                    id: warning
                    visible: text.length > 0
                    width: parent.width
                    color: "#ffa899"
                    font.pixelSize: 20
                    wrapMode: Text.WordWrap
                }
                Row {
                    spacing: 14
                    Chip {
                        id: submit
                        text: qsTranslate("Nachtzaal", "Terugzetten")
                        onClicked: screen.submitPassword()
                        Keys.onPressed: event => {
                            if ([Qt.Key_Return, Qt.Key_Enter, Qt.Key_Select].includes(event.key)) {
                                if (!event.isAutoRepeat)
                                    clicked()
                                event.accepted = true
                            }
                        }
                        KeyNavigation.right: cancel
                        KeyNavigation.tab: cancel
                        Keys.onUpPressed: pass.forceActiveFocus()
                    }
                    Chip {
                        id: cancel
                        text: qsTranslate("Nachtzaal", "Annuleren")
                        onClicked: secret.reject()
                        Keys.onPressed: event => {
                            if ([Qt.Key_Return, Qt.Key_Enter, Qt.Key_Select].includes(event.key)) {
                                if (!event.isAutoRepeat)
                                    clicked()
                                event.accepted = true
                            }
                        }
                        KeyNavigation.left: submit
                        KeyNavigation.tab: pass
                    }
                }
            }
        }
        TVFieldKeyboard {
            id: legacyKeyboard
            objectName: "legacyBackupKeyboard"
            anchors.fill: parent
            z: 300
        }
    }
}
