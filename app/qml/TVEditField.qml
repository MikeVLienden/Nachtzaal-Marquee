import QtQuick
import QtQuick.Controls

// Focus with the D-pad and press OK to edit. Normal keyboard typing and paste
// still use the native field when the on-screen keyboard is closed.
TextField {
    id: field
    property var keyboard: null
    Accessible.description: keyboard ? qsTranslate("Nachtzaal", "Druk op OK voor het toetsenbord") : ""
    Keys.priority: Keys.BeforeItem
    Keys.onPressed: event => {
        if (keyboard && !readOnly && [Qt.Key_Return, Qt.Key_Enter, Qt.Key_Select].includes(event.key)) {
            if (!event.isAutoRepeat)
                keyboard.edit(field)
            event.accepted = true
        }
    }
}
