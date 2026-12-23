import QtQuick

// A TV search surface owns its D-pad focus; KDE's global input method is not involved.
FocusScope {
    id: board
    objectName: "tvSearchKeyboard"
    visible: false
    required property string query
    required property int leftInset
    property string scopeLabel: ""
    signal insert(string text)
    signal erase
    signal search
    signal dismiss
    property bool fieldMode: false
    property bool masked: false
    property bool uppercase: false
    property bool extraSymbols: false
    property bool symbols: false
    property bool physicalEditing: false
    property int rowIndex: 0
    property int columnIndex: 0
    readonly property int maxQuery: 180
    readonly property var shiftAction: ({
            text: uppercase ? "abc" : "ABC",
            kind: "shift",
            label: qsTranslate("Nachtzaal", "Hoofdletters")
        })
    readonly property var actions: [
        {
            text: symbols ? (fieldMode && !extraSymbols ? "#+=" : "ABC") : "123",
            kind: "layout",
            label: qsTranslate("Nachtzaal", "Wissel toetsenbord")
        },
        {
            text: qsTranslate("Nachtzaal", "Spatie"),
            kind: "space",
            label: qsTranslate("Nachtzaal", "Spatie")
        },
        {
            text: qsTranslate("Nachtzaal", "Wissen"),
            kind: "delete",
            label: qsTranslate("Nachtzaal", "Vorig teken wissen")
        },
        {
            text: fieldMode ? qsTranslate("Nachtzaal", "Gereed") : qsTranslate("Nachtzaal", "Zoeken"),
            kind: "search",
            label: fieldMode ? qsTranslate("Nachtzaal", "Gereed") : qsTranslate("Nachtzaal", "Zoeken")
        }
    ]
    readonly property var characterRows: symbols ? (fieldMode && extraSymbols ? ["~`$^*=|\\", "\"<>[]{};"] : ["1234567890", "-_'!?&.,:", "/()@+#%"]) : ["qwertyuiop", "asdfghjkl", "zxcvbnm"]
    readonly property var rows: characterRows.map(row => Array.from(row, value => ({
                    text: fieldMode ? (uppercase && !symbols ? value.toUpperCase() : value) : value.toUpperCase(),
                    value: uppercase && !symbols ? value.toUpperCase() : value,
                    kind: "char",
                    label: value
                }))).concat([fieldMode && !symbols ? actions.slice(0, 1).concat([shiftAction], actions.slice(1)) : actions])

    function open() {
        // qmllint disable missing-property
        Qt.inputMethod.hide()
        // qmllint enable missing-property
        symbols = false
        uppercase = false
        extraSymbols = false
        physicalEditing = false
        rowIndex = 0
        columnIndex = 0
        visible = true
        forceActiveFocus()
    }
    function close() {
        visible = false
    }
    function activate(r, c) {
        const key = rows[r] && rows[r][c]
        if (!visible || !key)
            return
        physicalEditing = false
        rowIndex = r
        columnIndex = c
        if (key.kind === "search") {
            if (fieldMode || query.trim())
                search()
        } else if (key.kind === "delete")
            erase()
        else if (key.kind === "layout") {
            if (fieldMode && symbols && !extraSymbols)
                extraSymbols = true
            else {
                symbols = !symbols
                extraSymbols = false
            }
            rowIndex = 0
            columnIndex = 0
        } else if (key.kind === "shift")
            uppercase = !uppercase
        else
            insert(key.kind === "space" ? " " : key.value)
    }
    function moveVertical(dy) {
        const dest = Math.max(0, Math.min(rows.length - 1, rowIndex + dy))
        if (dest === rowIndex)
            return
        columnIndex = Math.min(rows[dest].length - 1, Math.floor((columnIndex + 0.5) * rows[dest].length / rows[rowIndex].length))
        rowIndex = dest
    }
    function handle(key, text, modifiers, repeat) {
        if (!visible)
            return false
        if (key === Qt.Key_Home || key === Qt.Key_HomePage) {
            if (fieldMode && !repeat)
                dismiss()
            return fieldMode
        }
        if ([Qt.Key_Escape, Qt.Key_Back, Qt.Key_Cancel].includes(key)) {
            if (!repeat)
                dismiss()
            return true
        }
        if (key === Qt.Key_Up || key === Qt.Key_Down) {
            physicalEditing = false
            moveVertical(key === Qt.Key_Up ? -1 : 1)
            return true
        }
        if (key === Qt.Key_Left || key === Qt.Key_Right) {
            physicalEditing = false
            columnIndex = Math.max(0, Math.min(rows[rowIndex].length - 1, columnIndex + (key === Qt.Key_Left ? -1 : 1)))
            return true
        }
        // Some TV remotes send Backspace for Back. During real typing it edits;
        // otherwise the visible Wissen key is the unambiguous D-pad delete action.
        if (key === Qt.Key_Backspace && !physicalEditing) {
            if (!repeat)
                dismiss()
            return true
        }
        if (key === Qt.Key_Backspace || key === Qt.Key_Delete) {
            erase()
            return true
        }
        if ([Qt.Key_Return, Qt.Key_Enter, Qt.Key_Select].includes(key)) {
            if (!repeat) {
                if ((physicalEditing || (modifiers & Qt.ControlModifier)) && (fieldMode || query.trim()))
                    search()
                else
                    activate(rowIndex, columnIndex)
            }
            return true
        }
        if (text && !(modifiers & (Qt.ControlModifier | Qt.MetaModifier)) && !/[\u0000-\u001f\u007f-\u009f]/.test(text)) {
            physicalEditing = true
            insert(text)
        }
        return true
    }
    Keys.onPressed: event => {
        if (handle(event.key, event.text, event.modifiers, event.isAutoRepeat))
            event.accepted = true
    }

    Rectangle {
        anchors.fill: parent
        color: "#b508090c"
    }
    MouseArea {
        anchors.fill: parent
        onClicked: board.dismiss()
    }
    Rectangle {
        id: panel
        objectName: "tvKeyboardPanel"
        x: board.leftInset
        y: board.fieldMode ? Math.max(0, (parent.height - height) / 2) : 146
        width: parent.width - x - 48
        height: 626
        radius: 28
        color: "#14151b"
        border.width: 1
        border.color: "#33353e"
        MouseArea {
            anchors.fill: parent
        } // Keep panel taps from reaching the background.
        Text {
            x: 45
            y: 32
            text: (board.fieldMode ? qsTranslate("Nachtzaal", "INVOEREN") : qsTranslate("Nachtzaal", "ZOEKEN")) + (board.scopeLabel ? "  /  " + board.scopeLabel.toUpperCase() : "")
            font.pixelSize: 17
            font.bold: true
            font.letterSpacing: 2.5
            color: "#ff8673"
        }
        Rectangle {
            x: 45
            y: 72
            width: parent.width - 90
            height: 74
            radius: 15
            color: "#262830"
            Text {
                anchors.fill: parent
                anchors.leftMargin: 22
                anchors.rightMargin: 22
                verticalAlignment: Text.AlignVCenter
                textFormat: Text.PlainText
                objectName: "tvKeyboardPreview"
                text: board.query ? (board.masked ? "\u2022".repeat(Array.from(board.query).length) : board.query) : board.scopeLabel || qsTranslate("Nachtzaal", "Film, serie of aflevering")
                elide: Text.ElideLeft
                font.pixelSize: 31
                color: board.query ? "#f7f7fa" : "#bbbfc9"
            }
        }
        Column {
            x: 45
            y: 174
            width: parent.width - 90
            spacing: 12
            Repeater {
                model: board.rows
                delegate: Row {
                    id: keyRow
                    required property int index
                    required property var modelData
                    readonly property int rowNumber: index
                    width: parent.width
                    height: 70
                    spacing: 11
                    Repeater {
                        model: keyRow.modelData
                        delegate: Rectangle {
                            id: cell
                            required property int index
                            required property var modelData
                            objectName: "tvKeyboardKey-" + keyRow.rowNumber + "-" + index
                            width: Math.floor((keyRow.width - keyRow.spacing * (keyRow.modelData.length - 1)) / keyRow.modelData.length)
                            height: keyRow.height
                            radius: 14
                            readonly property bool chosen: board.rowIndex === keyRow.rowNumber && board.columnIndex === index
                            readonly property bool usable: modelData.kind !== "search" || board.fieldMode || !!board.query.trim()
                            color: chosen ? "#f4f4f7" : modelData.kind === "search" && usable ? "#472823" : "#252630"
                            Accessible.role: Accessible.Button
                            Accessible.name: modelData.label
                            Accessible.focusable: true
                            Accessible.focused: chosen && board.activeFocus
                            Accessible.onPressAction: board.activate(keyRow.rowNumber, index)
                            Text {
                                anchors.centerIn: parent
                                textFormat: Text.PlainText
                                text: cell.modelData.text
                                font.pixelSize: cell.modelData.kind === "char" ? 29 : 22
                                font.bold: true
                                color: !cell.usable ? (cell.chosen ? "#555664" : "#777985") : cell.chosen ? "#17181d" : "#f2f2f6"
                            }
                            MouseArea {
                                anchors.fill: parent
                                onClicked: board.activate(keyRow.rowNumber, cell.index)
                            }
                        }
                    }
                }
            }
        }
        Text {
            x: 45
            anchors.bottom: parent.bottom
            anchors.bottomMargin: 36
            text: qsTranslate("Nachtzaal", "Pijlen   Kiezen        OK   Invoeren        ‹   Toetsenbord sluiten")
            font.pixelSize: 20
            color: "#bfc1cc"
        }
    }
}
