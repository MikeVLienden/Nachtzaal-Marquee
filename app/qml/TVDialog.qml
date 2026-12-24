import QtQuick

FocusScope {
    id: sheet
    anchors.fill: parent
    z: 100
    visible: false
    property string dialogTitle: ""
    property string explanation: ""
    property string attribution: ""
    property string confirmLabel: "OK"
    property string cancelLabel: qsTranslate("Nachtzaal", "Annuleren")
    property bool keepOpenOnConfirm: false
    property string extraLabel: ""
    readonly property int choiceCount: extraLabel ? 3 : 2
    Accessible.role: Accessible.Dialog
    Accessible.name: dialogTitle
    Accessible.description: explanation + (attribution ? "\n\n" + attribution : "")
    property bool ignoreKeyRepeats: false
    property bool single: false
    property bool allowConfirm: true
    property int choice: 0
    signal accepted
    signal rejected
    signal extraAccepted
    function open() {
        choice = 0
        visible = true
        forceActiveFocus()
    }
    function accept() {
        if (!allowConfirm)
            return
        if (!keepOpenOnConfirm)
            visible = false
        accepted()
    }
    function reject() {
        visible = false
        rejected()
    }
    function acceptExtra() {
        if (!allowConfirm || !extraLabel)
            return
        visible = false
        extraAccepted()
    }
    function action() {
        if (single || choice === 1)
            accept()
        else if (choice === 2)
            acceptExtra()
        else
            reject()
    }
    Keys.onPressed: e => {
        if (ignoreKeyRepeats && e.isAutoRepeat) {
            e.accepted = true
            return
        }
        if ([Qt.Key_Left, Qt.Key_Right, Qt.Key_Tab, Qt.Key_Backtab].includes(e.key) && !single && allowConfirm)
            choice = (choice + choiceCount + ([Qt.Key_Left, Qt.Key_Backtab].includes(e.key) ? -1 : 1)) % choiceCount
        else if ([Qt.Key_Return, Qt.Key_Enter, Qt.Key_Select, Qt.Key_Space].includes(e.key))
            action()
        else if ([Qt.Key_Escape, Qt.Key_Back, Qt.Key_Backspace].includes(e.key))
            reject()
        e.accepted = true
    }
    Rectangle {
        anchors.fill: parent
        color: "#ca000000"
        MouseArea {
            anchors.fill: parent
            onClicked: sheet.reject()
        }
    }
    Rectangle {
        objectName: "dialogPanel"
        anchors.centerIn: parent
        width: 820
        height: dialogCol.height + 80
        radius: 25
        color: "#1a1b20"
        border.color: "#35373e"
        border.width: 1
        MouseArea {
            anchors.fill: parent
        }
        Column {
            id: dialogCol
            x: 40
            y: 38
            width: parent.width - 80
            spacing: 20
            Text {
                textFormat: Text.PlainText
                objectName: "dialogHeading"
                text: sheet.dialogTitle
                color: "#fff"
                font.bold: true
                font.pixelSize: 41
                wrapMode: Text.WordWrap
                width: parent.width
            }
            Text {
                textFormat: Text.PlainText
                objectName: "dialogExplanation"
                text: sheet.explanation
                color: "#d4d5dc"
                font.pixelSize: 25
                lineHeight: 1.12
                wrapMode: Text.WordWrap
                width: parent.width
            }
            Rectangle {
                objectName: "dialogAttribution"
                visible: sheet.attribution.length > 0
                width: parent.width
                implicitHeight: credit.implicitHeight + 24
                radius: 12
                color: "#25262c"
                border.color: "#3d3f47"
                border.width: 1
                Text {
                    id: credit
                    objectName: "dialogAttributionText"
                    textFormat: Text.PlainText
                    text: sheet.attribution
                    anchors.verticalCenter: parent.verticalCenter
                    x: 14
                    width: parent.width - 28
                    wrapMode: Text.WordWrap
                    color: "#bfc2c9"
                    font.pixelSize: 18
                }
            }
            Row {
                objectName: "dialogButtons"
                topPadding: 10
                spacing: 14
                Chip {
                    visible: !sheet.single
                    objectName: "dialogCancel"
                    text: sheet.cancelLabel
                    chosen: sheet.choice === 0
                    focusPolicy: Qt.NoFocus
                    onClicked: sheet.reject()
                }
                Chip {
                    objectName: "dialogConfirm"
                    enabled: sheet.allowConfirm
                    text: sheet.confirmLabel
                    chosen: sheet.single || sheet.choice === 1
                    focusPolicy: Qt.NoFocus
                    onClicked: sheet.accept()
                }
                Chip {
                    visible: !!sheet.extraLabel
                    enabled: sheet.allowConfirm
                    text: sheet.extraLabel
                    chosen: sheet.choice === 2
                    focusPolicy: Qt.NoFocus
                    onClicked: sheet.acceptExtra()
                }
            }
        }
    }
}
