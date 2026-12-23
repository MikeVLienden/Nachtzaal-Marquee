import QtQuick

// Reuse the TV D-pad keyboard without applying a search or submitting a form.
// The draft is discarded on Back, and passwords remain masked.
TVSearchKeyboard {
    id: editor
    objectName: "tvFieldKeyboard"
    fieldMode: true
    leftInset: 48
    property var target: null
    property string draft: ""
    query: draft
    scopeLabel: target ? target.placeholderText : ""
    masked: target ? target.echoMode !== 0 : false
    function edit(field) {
        if (!field || !field.visible || !field.enabled || field.readOnly)
            return
        target = field
        draft = field.text
        open()
    }
    function finish(save, restoreFocus) {
        const field = target
        if (save && field && field.visible && field.enabled)
            field.text = draft
        close()
        draft = ""
        target = null
        if (restoreFocus && field && field.visible && field.enabled)
            field.forceActiveFocus()
    }
    function cancel() {
        finish(false, false)
    }
    onInsert: value => {
        if (target) {
            const next = draft + value
            if (next.length <= target.maximumLength)
                draft = next
        }
    }
    onErase: draft = Array.from(draft).slice(0, -1).join("")
    onSearch: finish(true, true)
    onDismiss: finish(false, true)
    Connections {
        target: editor.target
        function onVisibleChanged() {
            if (editor.target && !editor.target.visible)
                editor.cancel()
        }
    }
}
