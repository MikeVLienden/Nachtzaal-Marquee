import QtQuick

Rectangle {
    id: page
    objectName: "wifiSettings"
    required property var backend
    required property var keyboard
    signal closed
    visible: false
    color: "#101116"
    property var dataSet: ({})
    property var selected: null
    property string confirmOp: ""
    property bool busy: false
    property bool needsRefresh: false
    property bool scanCompleted: false
    readonly property string refreshNotice: scanCompleted ? qsTr("Scan voltooid. Vernieuw om de netwerken te controleren.") : qsTr("Netwerkwijziging geaccepteerd. Vernieuw om de verbinding te controleren.")
    property string error: ""
    property int previous: 0
    readonly property var errors: ({
            unavailable: qsTr("WiFi niet beschikbaar"),
            timeout: qsTr("Time-out"),
            auth: qsTr("Controleer het wachtwoord"),
            unsupported: qsTr("Niet ondersteund"),
            failed: qsTr("Actie mislukt"),
            busy: qsTr("Netwerkdienst bezig"),
            invalid: qsTr("Ongeldige invoer")
        })
    readonly property var options: {
        if (confirmOp)
            return ["cancel", confirmOp]
        if (!selected)
            return [needsRefresh ? "list" : "scan"].concat(dataSet.wifiAvailable ? dataSet.networks : [], ["back"])
        let items = []
        if (selected.connected)
            items.push("disconnect")
        else if (selected.supported) {
            if (!selected.opened)
                items.push("password")
            items.push("connect")
        }
        if (selected.saved)
            items.push("forget")
        return items.concat(["cancel"])
    }
    function label(item) {
        if (typeof item !== "string")
            return item.name || qsTr("Verborgen netwerk")
        switch (item) {
        case "scan":
        case "list":
            return qsTr("Vernieuwen")
        case "back":
            return qsTr("Terug")
        case "connect":
            return qsTr("Verbinden")
        case "disconnect":
            return qsTr("Verbinding verbreken")
        case "forget":
            return qsTr("Netwerk vergeten")
        case "password":
            return secret.placeholderText + (secret.text ? "   ••••••••" : "")
        default:
            return qsTr("Annuleren")
        }
    }
    function connectionState(n) {
        if (n.connected)
            return qsTr("Verbonden")
        switch (n.state) {
        case "association":
        case "configuration":
            return qsTr("Verbinden…")
        case "disconnect":
            return qsTr("Verbinding verbreken…")
        case "failure":
            return qsTr("Actie mislukt")
        default:
            return qsTr("Niet verbonden")
        }
    }
    function status(n) {
        return (needsRefresh ? qsTr("Laatst bekende status") + "    " : "") + n.strength + "%    " + (n.opened ? qsTr("Open") : n.security.join(" / ").toUpperCase()) + "    " + connectionState(n) + (n.saved ? "    " + qsTr("Opgeslagen") : "")
    }
    function start() {
        visible = true
        forceActiveFocus()
        request("list")
    }
    function request(op) {
        error = ""
        busy = true
        const pw = op === "connect" ? secret.text : ""
        secret.text = ""
        if (backend)
            backend.run(op, selected ? selected.id : "", pw)
        else {
            busy = false
            error = errors.unavailable
        }
    }
    Connections {
        target: page.backend
        function onUpdated(result) {
            page.busy = false
            page.confirmOp = ""
            if (result.error)
                page.error = page.errors[result.error] || page.errors.failed
            else if (result.refreshRequired) {
                page.selected = null
                page.needsRefresh = true
                page.scanCompleted = result.scanCompleted === true
                page.error = page.refreshNotice
            } else {
                page.selected = null
                page.needsRefresh = false
                page.scanCompleted = false
                page.dataSet = result
            }
            list.currentIndex = 0
        }
    }
    function dismiss() {
        if (keyboard.target === secret)
            keyboard.cancel()
        secret.text = ""
        if (backend)
            backend.cancel()
        busy = false
        needsRefresh = false
        scanCompleted = false
        selected = null
        confirmOp = ""
        dataSet = {}
        error = ""
        visible = false
        closed()
    }
    function back() {
        secret.text = ""
        error = ""
        if (busy || (!selected && !confirmOp)) {
            dismiss()
        } else if (confirmOp) {
            confirmOp = ""
            list.currentIndex = 0
        } else {
            selected = null
            list.currentIndex = previous
        }
    }
    function pick(item) {
        if (busy || keyboard.visible)
            return
        if (typeof item !== "string") {
            if (needsRefresh) {
                error = refreshNotice
                return
            }
            previous = list.currentIndex
            selected = item
            error = ""
            list.currentIndex = 0
        } else if (item === "cancel" || item === "back")
            back()
        else if (item === "password")
            keyboard.edit(secret)
        else if (!confirmOp && (item === "disconnect" || item === "forget")) {
            error = ""
            confirmOp = item
            list.currentIndex = 0
        } else
            request(item)
    }
    function handle(k, repeat) {
        if (k === Qt.Key_Home || k === Qt.Key_HomePage) {
            if (!repeat)
                dismiss()
            return true
        }
        if (keyboard.visible)
            return keyboard.handle(k, "", 0, repeat)
        if ([Qt.Key_Left, Qt.Key_Back, Qt.Key_Backspace, Qt.Key_Escape, Qt.Key_Cancel].includes(k)) {
            if (!repeat)
                back()
        } else if (!busy) {
            if (k === Qt.Key_Up)
                list.decrementCurrentIndex()
            if (k === Qt.Key_Down)
                list.incrementCurrentIndex()
            if (!repeat && [Qt.Key_Right, Qt.Key_Select, Qt.Key_Return, Qt.Key_Enter].includes(k) && list.currentIndex >= 0)
                pick(options[list.currentIndex])
        }
        return true
    }
    Item {
        id: secret
        property string text: ""
        property string placeholderText: qsTr("Wachtwoord")
        property int echoMode: TextInput.Password
        property int maximumLength: 64
        property bool readOnly: false
    }
    MouseArea {
        anchors.fill: parent
    }
    component Line: Text {
        textFormat: Text.PlainText
        color: "#f6f6f8"
        font.pixelSize: 26
        elide: Text.ElideRight
    }
    Column {
        x: parent.width * 0.1
        width: parent.width * 0.8
        y: 80
        spacing: 16
        Line {
            width: parent.width
            font.pixelSize: 48
            font.bold: true
            text: page.selected ? qsTr("WiFi-instellingen") + "    /    " + page.label(page.selected) : qsTr("WiFi-instellingen")
        }
        Line {
            width: parent.width
            color: "#bfc2ce"
            text: {
                const eth = page.dataSet.ethernet
                if (page.selected)
                    return page.status(page.selected)
                return eth ? "Ethernet    " + (eth.connected ? qsTr("Verbonden") + "    " + eth.address : qsTr("Niet verbonden")) : ""
            }
        }
        Line {
            objectName: "wifiStatusLine"
            width: parent.width
            color: page.error ? "#ffac91" : "#bfc2ce"
            text: page.busy ? qsTr("Bezig…") : page.confirmOp ? page.label(page.confirmOp) + "?" : page.error || (page.selected ? (!page.selected.supported ? page.errors.unsupported : "") : !page.dataSet.wifiAvailable ? page.errors.unavailable : !page.dataSet.networks.length ? qsTr("Geen netwerken gevonden") : "")
        }
        ListView {
            id: list
            width: parent.width
            height: page.height - y - 150
            clip: true
            spacing: 10
            model: page.options
            delegate: Rectangle {
                id: row
                required property var modelData
                required property int index
                width: list.width
                height: 82
                radius: 15
                property bool chosen: ListView.isCurrentItem && !page.busy
                color: chosen ? "#f6f6f8" : "#23242a"
                Line {
                    objectName: "wifiNetworkName"
                    x: 24
                    width: parent.width - details.width - 72
                    anchors.verticalCenter: parent.verticalCenter
                    text: page.label(row.modelData)
                    color: row.chosen ? "#141519" : "#f6f6f8"
                }
                Line {
                    id: details
                    anchors.right: parent.right
                    anchors.rightMargin: 24
                    anchors.verticalCenter: parent.verticalCenter
                    font.pixelSize: 22
                    width: Math.min(implicitWidth, parent.width * 0.65)
                    text: typeof row.modelData === "string" ? "" : page.status(row.modelData)
                    color: row.chosen ? "#353640" : "#bfc2ce"
                }
                MouseArea {
                    anchors.fill: parent
                    onClicked: {
                        list.currentIndex = row.index
                        page.pick(row.modelData)
                    }
                }
            }
        }
    }
}
