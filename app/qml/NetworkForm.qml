import QtQuick

Column {
    id: form
    required property string kind
    required property bool busy
    required property bool linked
    property var keyboard: null
    property bool discoveryAvailable: false
    property string protocol: "auto"
    readonly property var protocolValues: kind === "smb" ? ["auto", "smb2", "smb3"] : ["auto", "3", "4"]
    readonly property var protocolLabels: [qsTranslate("NachtzaalSettings", "Automatisch")].concat(kind === "smb" ? ["SMB2", "SMB3"] : ["NFSv3", "NFSv4"])
    signal submitted(string url, string user, string password, string protocol)
    signal cancelled
    signal unlinkRequested
    signal chooseProtocol
    readonly property string enteredAddress: address.text.trim()
    readonly property bool hasCredentials: !!username.text || !!secret.text
    signal discoveryRequested
    signal scanRequested(string address, string user, string password, string protocol)
    signal scanInputsChanged
    onProtocolChanged: scanInputsChanged()

    function open(saved) {
        const value = String(saved.url || "")
        const prefix = kind + "://"
        address.text = value.toLowerCase().startsWith(prefix) ? value.slice(prefix.length) : value
        username.text = saved.user || ""
        secret.text = ""
        protocol = saved.protocol || "auto"
        address.forceActiveFocus()
    }
    function clearSecret() {
        secret.text = ""
    }
    function clearCredentials() {
        username.text = ""
        clearSecret()
    }
    function protocolFocus() {
        protocolButton.forceActiveFocus()
    }
    function scanFocus() {
        if (scan.visible && scan.enabled)
            scan.forceActiveFocus()
        else
            address.forceActiveFocus()
    }
    function requestShares(selectedAddress, useCredentials) {
        // Browsing another server does not mutate the form. Only credentials
        // belonging to the explicitly selected host may be sent.
        scanRequested(selectedAddress, useCredentials ? username.text : "", useCredentials ? secret.text : "", protocol)
    }
    function fillShare(value) {
        address.text = value
        go.forceActiveFocus()
    }
    function submit() {
        if (!busy) {
            const entered = address.text.trim()
            const url = entered && !/^[a-z][a-z0-9+.-]*:\/\//i.test(entered) ? kind + "://" + entered : entered
            submitted(url, kind === "smb" ? username.text : "", kind === "smb" ? secret.text : "", protocol)
            clearSecret()
        }
    }

    spacing: 15
    component Field: TVEditField {
        keyboard: form.keyboard
        width: form.width
        height: 60
        font.pixelSize: 24
        color: "white"
        placeholderTextColor: "#bfc2c9"
        selectByMouse: true
        background: Rectangle {
            radius: 8
            color: "#22242a"
            border.width: parent.activeFocus ? 2 : 1
            border.color: parent.activeFocus ? "white" : "#50525b"
        }
        Keys.onEscapePressed: form.cancelled()
    }
    Text {
        textFormat: Text.PlainText
        text: form.kind.toUpperCase() + " " + qsTranslate("Nachtzaal", "Instellingen")
        color: "white"
        font.pixelSize: 50
        font.bold: true
    }
    Text {
        width: parent.width
        wrapMode: Text.WordWrap
        textFormat: Text.PlainText
        text: form.kind === "smb" ? qsTranslate("Nachtzaal", "Vul het adres van je SMB-server in, bijvoorbeeld 192.168.1.1/Movies. Voor alleen-lezen shares met gasttoegang zijn geen gebruikersnaam en wachtwoord nodig.") + (form.discoveryAvailable ? " " + qsTranslate("NachtzaalNetworkDiscovery", "Zoek naar SMB-shares op het netwerk of gebruik het ingevulde serveradres.") : "") : qsTranslate("Nachtzaal", "Vul het adres van je NFS-server in, bijvoorbeeld 192.168.1.1/Movies.")
        color: "#bfc2c9"
        font.pixelSize: 22
    }
    Field {
        id: address
        onTextChanged: form.scanInputsChanged()
        objectName: "networkAddress"
        placeholderText: "192.168.1.1/Movies"
        onAccepted: (form.kind === "smb" ? username : protocolButton).forceActiveFocus()
        KeyNavigation.down: form.kind === "smb" ? username : protocolButton
    }
    Field {
        id: username
        onTextChanged: form.scanInputsChanged()
        objectName: "networkUser"
        visible: form.kind === "smb"
        placeholderText: qsTranslate("Nachtzaal", "Gebruikersnaam")
        onAccepted: secret.forceActiveFocus()
        KeyNavigation.down: secret
        KeyNavigation.up: address
    }
    Field {
        id: secret
        onTextChanged: form.scanInputsChanged()
        objectName: "networkPassword"
        visible: form.kind === "smb"
        echoMode: TextInput.Password
        placeholderText: qsTranslate("Nachtzaal", "Wachtwoord")
        onAccepted: protocolButton.forceActiveFocus()
        KeyNavigation.down: protocolButton
        KeyNavigation.up: username
    }
    Row {
        spacing: 12
        Chip {
            id: protocolButton
            objectName: "networkProtocolButton"
            text: qsTranslate("Nachtzaal", "Protocolversie") + ": " + form.protocolLabels[Math.max(0, form.protocolValues.indexOf(form.protocol))] + " ▾"
            enabled: !form.busy
            KeyNavigation.up: form.kind === "smb" ? secret : address
            KeyNavigation.down: go
            KeyNavigation.right: scan.visible && scan.enabled ? scan : null
            Keys.onReturnPressed: clicked()
            Keys.onEnterPressed: clicked()
            Keys.onSelectPressed: clicked()
            onClicked: form.chooseProtocol()
        }
        Chip {
            id: scan
            objectName: "networkFindShares"
            visible: form.kind === "smb" && form.discoveryAvailable
            enabled: !form.busy
            text: qsTranslate("NachtzaalNetworkDiscovery", "Zoek SMB Shares")
            KeyNavigation.left: protocolButton
            KeyNavigation.up: secret
            KeyNavigation.down: go
            Keys.onReturnPressed: clicked()
            Keys.onEnterPressed: clicked()
            Keys.onSelectPressed: clicked()
            onClicked: form.discoveryRequested()
        }
    }
    Row {
        spacing: 12
        Chip {
            id: go
            objectName: "networkLogin"
            text: qsTranslate("Nachtzaal", "Verbinden")
            enabled: !form.busy
            KeyNavigation.right: back
            KeyNavigation.down: unlink.visible && unlink.enabled ? unlink : null
            KeyNavigation.up: protocolButton
            Keys.onReturnPressed: clicked()
            Keys.onEnterPressed: clicked()
            Keys.onSelectPressed: clicked()
            onClicked: form.submit()
        }
        Chip {
            id: back
            objectName: "networkBack"
            text: qsTranslate("Nachtzaal", "Terug")
            KeyNavigation.left: go
            KeyNavigation.down: unlink.visible && unlink.enabled ? unlink : null
            KeyNavigation.up: protocolButton
            Keys.onReturnPressed: clicked()
            Keys.onEnterPressed: clicked()
            Keys.onSelectPressed: clicked()
            onClicked: form.cancelled()
        }
    }
    Chip {
        id: unlink
        objectName: "networkSignOut"
        visible: form.linked
        enabled: !form.busy
        text: qsTranslate("Nachtzaal", "Netwerkmap Ontkoppelen")
        KeyNavigation.up: back
        Keys.onReturnPressed: clicked()
        Keys.onEnterPressed: clicked()
        Keys.onSelectPressed: clicked()
        onClicked: form.unlinkRequested()
    }
}
