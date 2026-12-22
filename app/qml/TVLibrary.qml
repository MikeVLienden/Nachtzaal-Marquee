import QtQuick
import QtQuick.Controls

// The title, filter controls and posters belong to ONE scroll surface. Main tabs live
// outside it; ordinary wheel, touch drag, scrollbar and D-pad all use the same contentY.
GridView {
    id: view
    required property string heading
    required property var filters
    required property int selection
    required property string focusZone
    required property int columns
    property bool showPosterRatings: false
    property int searchFilterIndex: -1
    signal chooseFilter(int i)
    signal chooseTitle(int i, var row)
    signal pointTitle(int i, var row)
    signal leaveTitle(var row)
    signal alignSelection(int i)
    signal rememberPaint(string address, int requested, int pixelsW, int pixelsH)
    objectName: "libraryViewport"
    clip: true
    boundsBehavior: Flickable.StopAtBounds
    model: []
    currentIndex: -1
    highlightFollowsCurrentItem: false
    cellWidth: Math.floor((width - 12) / columns)
    cellHeight: Math.round(cellWidth * 1.27)
    cacheBuffer: Math.round(cellHeight * 0.9)
    ScrollBar.vertical: ScrollBar {
        policy: ScrollBar.AsNeeded
        width: 8
        minimumSize: 0.055
    }
    function reveal(i) {
        if (i < 0 || i >= count)
            return
        forceLayout()
        if (i < columns && atYBeginning)
            return
        positionViewAtIndex(i, GridView.Contain)
    }
    // If a gesture moves the keyboard selection offscreen, the next D-pad move
    // starts near the visible posters, not back on the row where the scroll began.
    onMovementEnded: {
        if (focusZone !== "content" || !count)
            return
        const current = itemAtIndex(selection)
        if (current && current.y >= contentY && current.y + current.height <= contentY + height)
            return
        const col = Math.max(0, selection % columns)
        const first = indexAt(cellWidth / 2, contentY + Math.min(height / 2, cellHeight))
        if (first >= 0)
            alignSelection(Math.min(count - 1, first - first % columns + col))
    }
    function showHeading() {
        cancelFlick()
        positionViewAtBeginning()
    }
    header: Item {
        width: view.width
        height: 132
        Text {
            y: 3
            text: view.heading
            color: "#f2f2f5"
            font.bold: true
            font.pixelSize: 43
        }
        Text {
            x: parent.width - 390
            y: 24
            width: 365
            text: view.count === 1 ? qsTranslate("Nachtzaal", "1 titel") : view.count + qsTranslate("Nachtzaal", " titels")
            horizontalAlignment: Text.AlignRight
            font.pixelSize: 20
            color: "#bbc0ca"
        }
        Row {
            y: 64
            spacing: 10
            objectName: "libraryFilters"
            Repeater {
                model: view.filters
                delegate: Chip {
                    id: filterChip
                    required property int index
                    required property string modelData
                    objectName: "libraryFilter" + index
                    readonly property bool isSearch: index === view.searchFilterIndex
                    text: modelData
                    chosen: view.focusZone === "filters" && view.selection === index
                    width: implicitWidth + (isSearch ? 25 : 0)
                    leftPadding: isSearch ? 39 : 14
                    NavIcon {
                        visible: filterChip.isSearch
                        symbol: 3
                        x: 14
                        anchors.verticalCenter: parent.verticalCenter
                        width: 19
                        height: 19
                        ink: filterChip.chosen || filterChip.activeFocus ? "#141414" : "#F2F2F4"
                    }
                    onClicked: view.chooseFilter(index)
                }
            }
        }
    }
    delegate: Tile {
        required property int index
        required property var modelData
        objectName: "libraryPoster"
        width: view.cellWidth - 4
        height: view.cellHeight - 6
        dataRow: modelData
        showPosterRatings: view.showPosterRatings
        selected: view.focusZone === "content" && view.selection === index
        onPaintReady: (u, n, w, h) => view.rememberPaint(u, n, w, h)
        onPicked: view.chooseTitle(index, modelData)
        onPointed: view.pointTitle(index, modelData)
        onUnpointed: view.leaveTitle(modelData)
    }
}
