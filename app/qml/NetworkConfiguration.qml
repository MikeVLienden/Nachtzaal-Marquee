import QtQuick

Rectangle {
    id: page
    objectName: "networkConfiguration"
    required property var backend
    required property var keyboard
    signal closed
    visible: false
    color: "#101116"
    property var interfaces: []
    property var selected: null
    property bool busy: false
    property bool confirming: false
    property bool needsRefresh: false
    property string notice: ""
    property string method4: "dhcp"
    property string method6: "auto"
    property bool dnsManual: false
    readonly property var options: {
        if (confirming)
            return ["cancel", "confirm"]
        if (!selected)
            return ["refresh"].concat(needsRefresh ? [] : interfaces, ["back"])
        if (needsRefresh || !selected.configurable || selected.dns.length > 4)
            return ["refresh", "back"]
        return ["ipv4"].concat(method4 === "manual" ? ["address4", "prefix4", "gateway4"] : [], ["ipv6"], method6 === "manual" ? ["address6", "prefix6", "gateway6"] : [], ["dnsMode"], dnsManual ? ["dns"] : [], ["apply", "back"])
    }
    function label(item) {
        if (typeof item !== "string")
            return (item.type === "ethernet" ? "Ethernet" : "WiFi") + "   " + item.name
        switch (item) {
        case "refresh":
            return qsTr("Vernieuwen")
        case "back":
            return qsTr("Terug")
        case "ipv4":
            return qsTr("IPv4-configuratie")
        case "ipv6":
            return qsTr("IPv6-configuratie")
        case "dnsMode":
            return qsTr("DNS-configuratie")
        case "apply":
            return qsTr("Toepassen")
        case "confirm":
            return qsTr("Wijzigingen toepassen")
        case "cancel":
            return qsTr("Annuleren")
        }
        const field = fieldFor(item)
        return field ? field.placeholderText : ""
    }
    function fieldFor(item) {
        return ({
                address4: address4,
                prefix4: prefix4,
                gateway4: gateway4,
                address6: address6,
                prefix6: prefix6,
                gateway6: gateway6,
                dns: dnsField
            })[item]
    }
    function methodLabel(method) {
        if (method === "dhcp")
            return "DHCP"
        if (method === "manual")
            return qsTr("Handmatig")
        if (method === "off")
            return qsTr("Uit")
        return qsTr("Automatisch")
    }
    function detail(item) {
        if (typeof item !== "string")
            return (["ready", "online"].includes(item.state) ? qsTr("Verbonden") : qsTr("Niet verbonden")) + (item.ipv4.address ? "    " + item.ipv4.address : "")
        if (item === "ipv4")
            return methodLabel(method4)
        if (item === "ipv6")
            return methodLabel(method6)
        if (item === "dnsMode")
            return dnsManual ? qsTr("Handmatig") : qsTr("Automatisch")
        const field = fieldFor(item)
        return field ? (field.text || qsTr("Niet ingesteld")) : ""
    }
    function configuration() {
        return {
            ipv4: {
                method: method4,
                address: address4.text,
                prefix: prefix4.text,
                gateway: gateway4.text
            },
            ipv6: {
                method: method6,
                address: address6.text,
                prefix: prefix6.text,
                gateway: gateway6.text
            },
            dns: dnsManual ? dnsField.text : ""
        }
    }
    function start() {
        visible = true
        forceActiveFocus()
        request("interfaces")
    }
    function request(op) {
        if (busy)
            return
        busy = true
        notice = ""
        if (backend)
            backend.run(op, op === "configure" ? selected.id : "", op === "configure" ? configuration() : {})
        else {
            busy = false
            notice = qsTr("Netwerkdienst niet beschikbaar")
        }
    }
    function load(row) {
        selected = row
        method4 = row.ipv4.method
        method6 = row.ipv6.method
        address4.text = row.ipv4.address
        prefix4.text = row.ipv4.prefix > 0 ? String(row.ipv4.prefix) : ""
        gateway4.text = row.ipv4.gateway
        address6.text = row.ipv6.address
        prefix6.text = row.ipv6.prefix > 0 ? String(row.ipv6.prefix) : ""
        gateway6.text = row.ipv6.gateway
        dnsManual = row.dns.length > 0
        dnsField.text = row.dns.join(", ")
        notice = row.dns.length > 4 ? qsTr("Meer dan vier DNS-servers ingesteld. Wijzigen is geblokkeerd om de bestaande configuratie te behouden.") : !row.configurable ? qsTr("Deze netwerkconfiguratie wordt niet ondersteund voor wijzigingen. Bestaande instellingen blijven behouden.") : ""
        list.currentIndex = 0
    }
    function dismiss() {
        if (keyboard.visible && [address4, prefix4, gateway4, address6, prefix6, gateway6, dnsField].includes(keyboard.target))
            keyboard.cancel()
        if (backend)
            backend.cancel()
        visible = false
        selected = null
        confirming = false
        needsRefresh = false
        busy = false
        interfaces = []
        notice = ""
        closed()
    }
    function back() {
        if (busy) {
            dismiss()
        } else if (confirming) {
            confirming = false
            list.currentIndex = 0
        } else if (selected) {
            selected = null
            list.currentIndex = 0
        } else
            dismiss()
    }
    function pick(item) {
        if (busy || keyboard.visible)
            return
        if (typeof item !== "string")
            load(item)
        else if (item === "back" || item === "cancel")
            back()
        else if (item === "refresh")
            request("interfaces")
        else if (item === "ipv4")
            method4 = ({
                    dhcp: "manual",
                    manual: "off",
                    off: "dhcp"
                })[method4]
        else if (item === "ipv6")
            method6 = ({
                    auto: "manual",
                    manual: "off",
                    off: "auto"
                })[method6]
        else if (item === "dnsMode")
            dnsManual = !dnsManual
        else if (item === "apply") {
            if (dnsManual && !dnsField.text.trim() || !backend || !backend.validate(selected.id, configuration())) {
                notice = qsTr("Ongeldige invoer. Controleer IP-adressen, prefixlengte, gateway en DNS.")
                return
            }
            confirming = true
            list.currentIndex = 0
            notice = ""
        } else if (item === "confirm")
            request("configure")
        else if (fieldFor(item))
            keyboard.edit(fieldFor(item))
    }
    function handle(k, repeat) {
        if (k === Qt.Key_Home || k === Qt.Key_HomePage) {
            if (!repeat)
                dismiss()
            return true
        }
        if (keyboard.visible)
            return keyboard.handle(k, "", 0, repeat)
        if ([Qt.Key_Left, Qt.Key_Backspace, Qt.Key_Escape, Qt.Key_Back, Qt.Key_Cancel].includes(k)) {
            if (!repeat)
                back()
        } else if (!busy) {
            if (k === Qt.Key_Up)
                list.decrementCurrentIndex()
            else if (k === Qt.Key_Down)
                list.incrementCurrentIndex()
            else if (!repeat && [Qt.Key_Right, Qt.Key_Return, Qt.Key_Enter, Qt.Key_Select].includes(k) && list.currentIndex >= 0)
                pick(options[list.currentIndex])
        }
        return true
    }
    Connections {
        target: page.backend
        function onUpdated(result) {
            if (!page.visible)
                return
            page.busy = false
            const applying = page.confirming
            page.confirming = false
            if (result.refreshRequired) {
                page.needsRefresh = true
                page.notice = result.error ? (applying ? qsTr("Netwerkwijziging mogelijk deels uitgevoerd. Vernieuw om de huidige configuratie te controleren.") : qsTr("Netwerkconfiguratie ophalen mislukt. Vernieuw voordat je wijzigingen aanbrengt.")) : qsTr("Wijziging geaccepteerd. Vernieuw om de verbinding te controleren.")
            } else if (result.error) {
                page.notice = result.error === "invalid" ? qsTr("Ongeldige invoer. Controleer IP-adressen, prefixlengte, gateway en DNS.") : qsTr("Netwerkactie mislukt. Instellingen zijn niet bevestigd.")
            } else {
                page.interfaces = result.interfaces || []
                page.needsRefresh = false
                page.selected = null
                page.notice = applying ? qsTr("Netwerkconfiguratie opgeslagen.") : ""
            }
            list.currentIndex = 0
        }
    }
    component Field: Item {
        property string text: ""
        property string placeholderText: ""
        property int echoMode: TextInput.Normal
        property int maximumLength: 64
        property bool readOnly: false
    }
    Field {
        id: address4
        placeholderText: qsTr("IPv4-adres")
    }
    Field {
        id: prefix4
        placeholderText: qsTr("IPv4-subnetprefix (1-32)")
        maximumLength: 2
    }
    Field {
        id: gateway4
        placeholderText: qsTr("IPv4-gateway")
    }
    Field {
        id: address6
        placeholderText: qsTr("IPv6-adres")
    }
    Field {
        id: prefix6
        placeholderText: qsTr("IPv6-subnetprefix (1-128)")
        maximumLength: 3
    }
    Field {
        id: gateway6
        placeholderText: qsTr("IPv6-gateway")
    }
    Field {
        id: dnsField
        placeholderText: qsTr("DNS-servers (maximaal 4, gescheiden door komma's)")
        maximumLength: 260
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
            text: qsTr("Netwerkconfiguratie") + (page.selected ? "    /    " + page.label(page.selected) : "")
        }
        Line {
            width: parent.width
            color: "#bfc2ce"
            text: page.selected ? qsTr("Kies automatisch of handmatig. Wijzigingen gelden pas na bevestiging.") : qsTr("Selecteer een Ethernet- of WiFi-verbinding.")
        }
        Line {
            objectName: "networkConfigStatus"
            width: parent.width
            wrapMode: Text.WordWrap
            elide: Text.ElideNone
            color: page.notice || page.confirming ? "#ffac91" : "#bfc2ce"
            text: page.busy ? qsTr("Bezig...") : page.confirming ? qsTr("Let op: de netwerkverbinding kan wegvallen. Wil je deze wijzigingen toepassen?") : page.notice || (!page.selected && !page.interfaces.length ? qsTr("Geen netwerkverbindingen gevonden") : "")
        }
        ListView {
            id: list
            objectName: "networkConfigList"
            width: parent.width
            height: page.height - y - 150
            clip: true
            spacing: 8
            model: page.options
            delegate: Rectangle {
                id: row
                objectName: typeof modelData === "string" ? "networkConfig-" + modelData : "networkConfig-interface-" + index
                required property var modelData
                required property int index
                width: list.width
                height: 66
                radius: 15
                property bool chosen: ListView.isCurrentItem && !page.busy
                color: chosen ? "#f6f6f8" : "#23242a"
                Line {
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
                    text: page.detail(row.modelData)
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
