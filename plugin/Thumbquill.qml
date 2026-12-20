pragma ComponentBehavior: Bound

import QtQuick
import Quickshell
import Quickshell.Io
import Quickshell.Wayland
import Quickshell.Widgets as QsWidgets
import qs.Common
import qs.DCommon.Common as DCommon
import qs.Services
import qs.Modules.Plugins
import qs.DCommon.Widgets as Widgets

PluginComponent {
    id: root

    property string phase: "idle"
    property string message: ""
    property var levels: []

    readonly property var previewLevels: [0.04, 0.13, 0.30, 0.12, 0.03, 0.18, 0.55, 0.91, 0.47,
                                          0.16, 0.07, 0.24, 0.68, 0.43, 0.12, 0.03, 0.15, 0.05]

    function present(event) {
        if (!event.state)
            return;
        if (event.state === "idle") {
            phase = "idle";
            hide.stop();
            pill.revealed = false;
            return;
        }
        if (event.state === "recording") {
            const history = phase === "recording" ? levels.slice(1) : Array(previewLevels.length - 1).fill(0);
            levels = history.concat(event.level || 0);
        }
        if (event.state !== phase || !pill.visible) {
            const screen = CompositorService.getFocusedScreen();
            if (screen)
                pill.screen = screen;
        }
        phase = event.state;
        message = event.message || "";
        pill.visible = true;
        pill.revealed = true;
        if (["preview", "error", "copied", "pasted"].includes(phase))
            hide.restart();
        else
            hide.stop();
    }

    DCommon.DSocket {
        id: worker
        path: Quickshell.env("XDG_RUNTIME_DIR") + "/thumbquill/control.sock"
        connected: true
        onConnectionStateChanged: {
            if (linkUp)
                send({command: "watch"});
            else
                root.present({state: "idle"});
        }
        parser: SplitParser {
            onRead: line => root.present(JSON.parse(line))
        }
    }

    IpcHandler {
        target: "thumbquill"

        function preview(): string {
            if (["recording", "processing", "copy"].includes(root.phase))
                return "Dictation active";
            root.present({state: "preview"});
            return "Preview shown";
        }
    }

    Timer {
        id: hide
        interval: root.phase === "error" ? 4000 : (root.phase === "preview" ? 1800 : 950)
        onTriggered: pill.revealed = false
    }

    PanelWindow {
        id: pill
        property bool revealed: false

        visible: false
        anchors.bottom: true
        margins.bottom: 46
        implicitWidth: Math.ceil(Math.max(card.signalWidth, card.implicitWidth, card.width)) + 24
        implicitHeight: card.implicitHeight + 24
        color: "transparent"
        exclusionMode: ExclusionMode.Ignore
        mask: Region { item: pill.revealed && card.canCopy ? card : null }
        WlrLayershell.layer: WlrLayer.Overlay
        WlrLayershell.keyboardFocus: WlrKeyboardFocus.None
        WlrLayershell.namespace: "thumbquill"

        Timer {
            running: pill.visible && !pill.revealed
            interval: card.motionDuration + 16
            onTriggered: if (!pill.revealed) pill.visible = false
        }

        DictationPill {
            id: card
            anchors.horizontalCenter: parent.horizontalCenter
            y: pill.revealed ? 12 : 17
            width: implicitWidth
            height: implicitHeight
            opacity: pill.revealed ? 1 : 0
            phase: root.phase
            message: root.message
            levels: phase === "preview" ? root.previewLevels : root.levels
            onCopyRequested: worker.send({command: "copy"})

            Behavior on width {
                enabled: pill.revealed && pill.visible
                NumberAnimation { duration: card.motionDuration; easing.type: Easing.OutCubic }
            }
            Behavior on y {
                NumberAnimation { duration: card.motionDuration; easing.type: Easing.OutCubic }
            }
            Behavior on opacity {
                NumberAnimation { duration: card.motionDuration; easing.type: Easing.OutQuad }
            }
        }
    }

    component DictationPill: Rectangle {
        id: card

        required property string phase
        required property string message
        required property var levels
        signal copyRequested()

        readonly property bool capturing: phase === "recording" || phase === "preview"
        readonly property bool showWave: capturing || phase === "processing"
        readonly property bool canCopy: phase === "copy"
        readonly property color lilac: Qt.tint(Theme.tertiary, Theme.isLightMode ? "#a675478c" : "#a6cfadf5")
        readonly property color rose: Qt.tint(Theme.primary, Theme.isLightMode ? "#bfa34471" : "#bff3a5c8")
        readonly property color accent: phase === "error" ? Theme.error : (phase === "processing" ? rose : lilac)
        readonly property int motionDuration: SettingsData.reduceMotion ? 0 : Theme.mediumDuration
        readonly property real signalWidth: 24 + emblem.width + 2 * content.spacing + activeLabel.advanceWidth + waveform.implicitWidth

        implicitWidth: Math.ceil(content.implicitWidth + 24)
        implicitHeight: Math.max(46, content.implicitHeight + 6)
        radius: height / 2
        border.width: 1
        border.color: Theme.blend(Theme.surfaceContainerHigh, accent, hit.containsMouse && canCopy ? 0.62 : 0.28)
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0; color: Theme.blend(Theme.surfaceContainerHigh, card.accent, card.canCopy && hit.containsMouse ? 0.2 : 0.09) }
            GradientStop { position: 1; color: Theme.surfaceContainerHigh }
        }

        DCommon.ElevationShadow {
            anchors.fill: parent
            z: -1
            level: Theme.elevationLevel1
            targetColor: Theme.surfaceContainerHigh
            targetRadius: card.radius
            shadowEnabled: Theme.elevationEnabled && SettingsData.popoutElevationEnabled
        }

        Item {
            anchors.fill: parent
            clip: true

            Row {
                id: content
                anchors.verticalCenter: parent.verticalCenter
                x: 7
                spacing: 10

                QsWidgets.ClippingRectangle {
                    id: emblem
                    anchors.verticalCenter: parent.verticalCenter
                    width: card.showWave ? 40 : 32
                    height: width
                    radius: card.showWave ? 12 : width / 2
                    color: Theme.blend(Theme.surfaceContainerHigh, card.accent, 0.16)

                    Image {
                        anchors.fill: parent
                        source: Qt.resolvedUrl("assets/patchouli.png")
                        fillMode: Image.PreserveAspectFit
                        mipmap: true
                        visible: card.showWave
                    }

                    Widgets.DIcon {
                        anchors.centerIn: parent
                        visible: !card.showWave
                        size: 20
                        weight: 450
                        color: card.accent
                        name: {
                            switch (card.phase) {
                            case "copy": return "content_copy";
                            case "copied":
                            case "pasted": return "check";
                            case "error": return "error";
                            default: return "";
                            }
                        }
                    }
                }

                Widgets.StyledText {
                    id: label
                    anchors.verticalCenter: parent.verticalCenter
                    width: Math.min(350, Math.max(implicitWidth, card.showWave ? activeLabel.advanceWidth : 0))
                    color: card.canCopy ? card.accent : Theme.surfaceText
                    font.pixelSize: Theme.fontSizeMedium
                    font.weight: Theme.fontWeightMedium
                    elide: Text.ElideRight
                    text: {
                        switch (card.phase) {
                        case "preview": return "Thumbquill";
                        case "recording": return "Listening";
                        case "processing": return "Transcribing";
                        case "copy": return card.message || "Copy transcript";
                        case "copied": return "Copied";
                        case "pasted": return "Pasted";
                        case "error": return card.message;
                        default: return "";
                        }
                    }

                    TextMetrics {
                        id: activeLabel
                        font: label.font
                        text: "Transcribing"
                    }
                }

                Row {
                    id: waveform
                    visible: card.showWave
                    anchors.verticalCenter: parent.verticalCenter
                    height: 26
                    spacing: 2

                    Repeater {
                        model: 18
                        Rectangle {
                            required property int index
                            readonly property real sample: card.levels[index] || 0
                            anchors.verticalCenter: parent.verticalCenter
                            width: 3
                            height: 3 + (card.capturing ? 22 : 6) * Math.sqrt(sample)
                            radius: width / 2
                            color: Theme.blend(card.lilac, card.rose, index / 17)
                            opacity: 0.45 + 0.55 * index / 17
                            Behavior on height {
                                NumberAnimation { duration: Math.min(card.motionDuration, 100); easing.type: Easing.OutQuad }
                            }
                        }
                    }
                }
            }
        }

        Accessible.role: canCopy ? Accessible.Button : Accessible.StaticText
        Accessible.name: label.text
        Accessible.onPressAction: if (canCopy) copyRequested()

        MouseArea {
            id: hit
            anchors.fill: parent
            enabled: card.canCopy
            hoverEnabled: enabled
            cursorShape: Qt.PointingHandCursor
            onClicked: card.copyRequested()
        }
    }
}
