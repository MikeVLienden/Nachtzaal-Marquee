import QtQuick

Row {
    id: rating
    property string provider: ""
    property string score: ""
    readonly property bool critic: provider === "RT critici"
    readonly property bool audience: provider === "RT publiek"
    // Jellyfin: CriticRating carries Jellyfin's mark; CommunityRating (0-10 audience
    // average) uses the audience popcorn. Neither is labelled IMDb or Rotten Tomatoes.
    readonly property bool jellyfinCritic: provider === "Critici"
    readonly property bool community: provider === "Community"
    readonly property bool branded: ["IMDb", "TMDb", "RT critici", "RT publiek", "Critici", "Community"].includes(provider)

    // Percentages (RT, Jellyfin critics, card scores) split at 60%; 0-10 scores at 6.0.
    readonly property bool above: score.trim().endsWith("%") ? parseInt(score, 10) >= 60 : parseFloat(score) >= 6
    property bool compact: false
    spacing: compact ? 4 : 6
    height: compact ? 24 : 30
    Accessible.role: Accessible.StaticText
    Accessible.name: (jellyfinCritic ? "Jellyfin " + qsTranslate("Nachtzaal", "Critici") : community ? "Jellyfin " + qsTranslate("Nachtzaal", "Publiek") : qsTranslate("Nachtzaal", provider)) + " " + score
    Rectangle {
        visible: rating.provider === "IMDb"
        width: rating.compact ? 32 : 36
        height: rating.compact ? 15 : 17
        radius: 3
        color: "#f5c518"
        anchors.verticalCenter: parent.verticalCenter
        Text {
            anchors.centerIn: parent
            text: "IMDb"
            font.pixelSize: rating.compact ? 10 : 12
            font.weight: Font.Black
            color: "#15120b"
        }
    }
    Image {
        objectName: "rottenScoreIcon"
        visible: rating.critic || rating.audience || rating.community
        width: rating.compact ? 17 : 23
        height: rating.compact ? 17 : 23
        anchors.verticalCenter: parent.verticalCenter
        source: !visible ? "" : rating.critic ? (rating.above ? "ScoreTomato.svg" : "ScoreSplat.svg") : (rating.above ? "ScorePopcorn.svg" : "ScoreSpilled.svg")
        fillMode: Image.PreserveAspectFit
    }
    Image {
        objectName: "jellyfinScoreMark"
        visible: rating.jellyfinCritic
        width: rating.compact ? 17 : 23
        height: rating.compact ? 17 : 23
        anchors.verticalCenter: parent.verticalCenter
        source: visible ? "AddJellyfin.svg" : ""
        sourceSize.width: width * 2
        sourceSize.height: height * 2
        fillMode: Image.PreserveAspectFit
    }
    Text {
        visible: rating.provider === "TMDb"
        text: "TMDb"
        font.pixelSize: 15
        font.weight: Font.Black
        color: "#77ded3"
        anchors.verticalCenter: parent.verticalCenter
    }
    Text {
        textFormat: Text.PlainText
        text: (rating.branded ? "" : rating.compact && rating.provider === "Rotten Tomatoes (OMDb)" ? "RT (OMDb) " : rating.compact && rating.provider === "Rotten Tomatoes" ? "RT " : qsTranslate("Nachtzaal", rating.provider) + " ") + rating.score
        color: "#faf8fa"
        font.pixelSize: rating.compact ? 14 : 18
        font.bold: true
        anchors.verticalCenter: parent.verticalCenter
    }
}
