import QtQuick
import QtQuick.Controls

Column {
    id: form
    required property string kind
    required property bool busy
    required property bool linked
    property string protocol: "auto"
    readonly property var protocolValues: kind === "smb" ? ["auto", "smb2", "smb3"] : ["auto", "3", "4"]
    readonly property var protocolLabels: [qsTranslate("NachtzaalSettings", "Automatisch")].concat(kind === "smb" ? ["SMB2", "SMB3"] : ["NFSv3", "NFSv4"])
    signal submitted(string url, string user, string password, string protocol)
    signal cancelled
    signal unlinkRequested
    signal chooseProtocol
    function open(saved) {
        address.text = saved.url || ""
        username.text = saved.user || ""
        secret.text = ""
        protocol = saved.protocol || "auto"
        address.forceActiveFocus()
    }
    function clearSecret() {
        secret.text = ""
    }
    function protocolFocus() {
        protocolButton.forceActiveFocus()
    }
    function submit() {
        if (!busy) {
            submitted(address.text, kind === "smb" ? username.text : "", kind === "smb" ? secret.text : "", protocol)
            clearSecret()
        }
    }

    spacing: 15
    component Field: TextField {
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
        text: form.kind === "smb" ? qsTranslate("Nachtzaal", "Vul een gedeelde netwerkmap in, bijvoorbeeld smb://192.168.1.1/Films. Alleen-lezen toegang is voldoende. Laat gebruikersnaam en wachtwoord leeg voor gasttoegang.") : qsTranslate("Nachtzaal", "Vul een NFS-export in, bijvoorbeeld nfs://192.168.1.1/Films. De server bepaalt toegang op basis van zijn exportregels; gebruik een alleen-lezen export.")
        color: "#bfc2c9"
        font.pixelSize: 22
    }
    Field {
        id: address
        objectName: "networkAddress"
        placeholderText: form.kind === "smb" ? "smb://server/share" : "nfs://server/export"
        onAccepted: (form.kind === "smb" ? username : protocolButton).forceActiveFocus()
        KeyNavigation.down: form.kind === "smb" ? username : protocolButton
    }
    Field {
        id: username
        objectName: "networkUser"
        visible: form.kind === "smb"
        placeholderText: qsTranslate("Nachtzaal", "Gebruikersnaam")
        onAccepted: secret.forceActiveFocus()
        KeyNavigation.down: secret
        KeyNavigation.up: address
    }
    Field {
        id: secret
        objectName: "networkPassword"
        visible: form.kind === "smb"
        echoMode: TextInput.Password
        placeholderText: qsTranslate("Nachtzaal", "Wachtwoord")
        onAccepted: protocolButton.forceActiveFocus()
        KeyNavigation.down: protocolButton
        KeyNavigation.up: username
    }
    Chip {
        id: protocolButton
        objectName: "networkProtocolButton"
        text: qsTranslate("Nachtzaal", "Protocolversie") + ": " + form.protocolLabels[Math.max(0, form.protocolValues.indexOf(form.protocol))] + " ▾"
        enabled: !form.busy
        KeyNavigation.up: form.kind === "smb" ? secret : address
        KeyNavigation.down: go
        Keys.onReturnPressed: clicked()
        Keys.onEnterPressed: clicked()
        Keys.onSelectPressed: clicked()
        onClicked: form.chooseProtocol()
    }
    Row {
        spacing: 12
        Chip {
            id: go
            objectName: "networkLogin"
            text: qsTranslate("Nachtzaal", "Inloggen")
            enabled: !form.busy
            KeyNavigation.right: back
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
            KeyNavigation.down: unlink.visible ? unlink : null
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
