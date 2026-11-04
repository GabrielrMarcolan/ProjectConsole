import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Window

ApplicationWindow {
    id: window
    width: 1280
    height: 800
    minimumWidth: 900
    minimumHeight: 600
    visible: true
    title: "LSH DATA BANK // QT MIGRATION 10.2.8"
    color: "#070b09"

    property string activeSection: "OVERVIEW"
    property bool crtEnabled: false

    Rectangle {
        anchors.fill: parent
        color: "#070b09"

        RowLayout {
            anchors.fill: parent
            visible: auth.sessionActive
            spacing: 0

            Rectangle {
                Layout.preferredWidth: 238
                Layout.fillHeight: true
                color: "#0b120e"
                border.color: "#1b3024"
                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 20
                    spacing: 16
                    ColumnLayout {
                        spacing: 3
                        Label { text: "LSH"; color: "#54f5a1"; font.pixelSize: 32; font.bold: true }
                        Label { text: "DATA BANK // 2.0"; color: "#779587"; font.pixelSize: 10; font.letterSpacing: 2 }
                    }
                    Rectangle { Layout.fillWidth: true; height: 1; color: "#20372a" }
                    Label { text: "COMMAND MENU"; color: "#557363"; font.pixelSize: 10; font.letterSpacing: 1.5 }
                    Repeater {
                        model: ["OVERVIEW", "DOCUMENTS", "OPERATIONS", "MAP", "MESSAGES", "ADMINISTRATION"]
                        delegate: Button {
                            Layout.fillWidth: true
                            text: modelData
                            checkable: true
                            checked: window.activeSection === modelData
                            onClicked: window.activeSection = modelData
                            background: Rectangle {
                                radius: 4
                                color: parent.checked ? "#163324" : (parent.hovered ? "#111e17" : "transparent")
                                border.color: parent.checked ? "#2d9b69" : "transparent"
                            }
                            contentItem: Label {
                                text: parent.text
                                color: parent.checked ? "#54f5a1" : "#91a99b"
                                font.pixelSize: 11
                                font.bold: parent.checked
                                leftPadding: 12
                                verticalAlignment: Text.AlignVCenter
                            }
                        }
                    }
                    Item { Layout.fillHeight: true }
                    Rectangle { Layout.fillWidth: true; height: 1; color: "#20372a" }
                    Label { text: "MIGRATION BUILD 10.2.8"; color: "#557363"; font.pixelSize: 9 }
                    Label { text: "POSTGRESQL AUTHENTICATION CONNECTED"; color: "#557363"; font.pixelSize: 9 }
                }
            }

            ColumnLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                spacing: 0
                Rectangle {
                    Layout.fillWidth: true
                    height: 58
                    color: "#0d1511"
                    border.color: "#1b3024"
                    RowLayout {
                        anchors.fill: parent
                        anchors.leftMargin: 24
                        anchors.rightMargin: 24
                        Label { text: "// " + window.activeSection; color: "#d9e7de"; font.pixelSize: 14; font.bold: true }
                        Item { Layout.fillWidth: true }
                        Label { text: auth.displayName + " // " + auth.role; color: "#54f5a1"; font.pixelSize: 10 }
                        Button {
                            text: "LOGOUT"
                            onClicked: auth.logout()
                            background: Rectangle {
                                color: "#16241b"
                                border.color: "#28523a"
                                radius: 3
                            }
                            contentItem: Label {
                                text: parent.text
                                color: "#91a99b"
                                font.pixelSize: 9
                            }
                        }
                    }
                }
                Item {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    ColumnLayout {
                        anchors.fill: parent
                        anchors.margins: 34
                        spacing: 20
                        Label { text: "OPERATIONS TERMINAL"; color: "#54f5a1"; font.pixelSize: 11; font.letterSpacing: 2 }
                        Label { text: window.activeSection; color: "#d9e7de"; font.pixelSize: 30; font.bold: true }
                        GridLayout {
                            Layout.fillWidth: true
                            columns: 3
                            columnSpacing: 14
                            rowSpacing: 14
                            Repeater {
                                model: ["DATABASE STATUS", "ACTIVE SESSION", "DISPLAY MODE"]
                                delegate: Rectangle {
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: 112
                                    color: "#0d1511"
                                    border.color: "#20372a"
                                    radius: 5
                                    Column {
                                        anchors.fill: parent
                                        anchors.margins: 16
                                        spacing: 12
                                        Label { text: modelData; color: "#779587"; font.pixelSize: 10 }
                                        Label {
                                            text: index === 0 ? "CONNECTED" : (index === 1 ? auth.displayName : (window.crtEnabled ? "CRT ENABLED" : "CLEAN DISPLAY"))
                                            color: index === 0 ? "#d2a85d" : "#54f5a1"
                                            font.pixelSize: 15
                                            font.bold: true
                                        }
                                    }
                                }
                            }
                        }
                        Rectangle {
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            color: "#0a100c"
                            border.color: "#20372a"
                            radius: 5
                            ColumnLayout {
                                anchors.fill: parent
                                anchors.margins: 22
                                Label { text: "MIGRATION FOUNDATION"; color: "#54f5a1"; font.pixelSize: 11; font.letterSpacing: 1.5 }
                                Label {
                                    Layout.fillWidth: true
                                    wrapMode: Text.WordWrap
                                    text: "Qt authentication is now connected to the existing PostgreSQL database and uses the same password verification and account records as the legacy application. The remaining modules are being migrated incrementally."
                                    color: "#a9bdb0"
                                    font.pixelSize: 14
                                }
                                RowLayout {
                                    Label { text: "CRT DISPLAY"; color: "#d9e7de"; font.pixelSize: 12 }
                                    Item { Layout.fillWidth: true }
                                    Switch { checked: window.crtEnabled; onToggled: window.crtEnabled = checked }
                                }
                                Label { text: window.crtEnabled ? "CRT ACTIVE // SCANLINES · PHOSPHOR NOISE · VIGNETTE · TRACKING" : "CRT DISABLED // CLEAN DIGITAL DISPLAY"; color: "#557363"; font.pixelSize: 10; wrapMode: Text.WordWrap }
                                Item { Layout.fillHeight: true }
                            }
                        }
                    }
                }
            }
        }
    }

    Rectangle {
        id: loginScreen
        anchors.fill: parent
        visible: !auth.sessionActive
        z: 900
        color: "#070b09"
        Rectangle {
            width: 500
            height: auth.bootstrapRequired ? 570 : 470
            anchors.centerIn: parent
            color: "#0d1511"
            border.color: "#28523a"
            radius: 7
            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 34
                spacing: 15
                Label { text: "LSH"; color: "#54f5a1"; font.pixelSize: 38; font.bold: true }
                Label { text: "DATA BANK // SECURE ACCESS"; color: "#779587"; font.pixelSize: 11; font.letterSpacing: 2 }
                Rectangle { Layout.fillWidth: true; height: 1; color: "#20372a" }
                Label {
                    text: auth.bootstrapRequired ? "INITIAL ADMINISTRATOR SETUP" : "OPERATOR AUTHENTICATION"
                    color: "#d9e7de"; font.pixelSize: 17; font.bold: true
                }
                Label { Layout.fillWidth: true; wrapMode: Text.WordWrap; text: auth.status; color: "#d2a85d"; font.pixelSize: 10 }
                TextField { id: userField; Layout.fillWidth: true; enabled: !auth.busy; placeholderText: auth.bootstrapRequired ? "Administrator username" : "Username"; color: "#d9e7de"; selectByMouse: true }
                TextField { id: displayField; Layout.fillWidth: true; enabled: !auth.busy; visible: auth.bootstrapRequired; placeholderText: "Display name"; color: "#d9e7de"; selectByMouse: true }
                TextField { id: passField; Layout.fillWidth: true; enabled: !auth.busy; placeholderText: auth.bootstrapRequired ? "Password (10+ characters)" : "Password"; echoMode: TextInput.Password; color: "#d9e7de"; selectByMouse: true; onAccepted: if (!auth.busy && !auth.bootstrapRequired) auth.login(userField.text, passField.text) }
                TextField { id: confirmField; Layout.fillWidth: true; enabled: !auth.busy; visible: auth.bootstrapRequired; placeholderText: "Confirm password"; echoMode: TextInput.Password; color: "#d9e7de"; selectByMouse: true }
                Button {
                    Layout.fillWidth: true
                    enabled: !auth.busy
                    text: auth.busy ? "PLEASE WAIT..." : (auth.bootstrapRequired ? "CREATE ADMINISTRATOR" : "AUTHENTICATE")
                    onClicked: {
                        if (auth.bootstrapRequired) auth.createInitialAdmin(userField.text, displayField.text, passField.text, confirmField.text)
                        else auth.login(userField.text, passField.text)
                        passField.clear(); confirmField.clear()
                    }
                    contentItem: Label { text: parent.text; color: "#07110b"; font.bold: true; font.pixelSize: 11; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                    background: Rectangle { radius: 4; color: "#54f5a1" }
                }
                Item { Layout.fillHeight: true }
                Label { Layout.fillWidth: true; wrapMode: Text.WordWrap; text: "If PostgreSQL is not configured on this PC, open the existing LSH application and complete DATABASE CONNECT first. This Qt build reuses that saved connection."; color: "#557363"; font.pixelSize: 10 }
            }
        }
    }

    // Lightweight CRT pass. It is deliberately an overlay so it never blocks
    // input or changes the underlying application layout.
    Item {
        id: crtLayer
        anchors.fill: parent
        visible: window.crtEnabled
        enabled: false
        z: 1000
        opacity: 0.92 - (crtFlicker * 0.025)
        property real crtFlicker: 0
        property real trackingY: -100
        property real trackingHeight: 0

        Timer {
            id: crtRefresh
            interval: 250
            repeat: true
            running: window.crtEnabled
            onTriggered: {
                crtLayer.crtFlicker = Math.random()
                if (Math.random() > 0.72) {
                    crtLayer.trackingY = Math.random() * crtLayer.height
                    crtLayer.trackingHeight = 2 + Math.random() * 9
                } else {
                    crtLayer.trackingY = -100
                    crtLayer.trackingHeight = 0
                }
                crtCanvas.requestPaint()
            }
        }

        Canvas {
            id: crtCanvas
            anchors.fill: parent
            renderTarget: Canvas.FramebufferObject
            onPaint: {
                var ctx = getContext("2d")
                ctx.clearRect(0, 0, width, height)

                // Fine horizontal scanlines.
                ctx.fillStyle = "rgba(0, 0, 0, 0.24)"
                for (var y = 0; y < height; y += 3) {
                    ctx.fillRect(0, y, width, 1)
                }

                // Very subtle phosphor tint and analogue grain.
                ctx.fillStyle = "rgba(45, 255, 145, 0.018)"
                ctx.fillRect(0, 0, width, height)
                for (var i = 0; i < 420; ++i) {
                    var nx = Math.random() * width
                    var ny = Math.random() * height
                    var alpha = 0.025 + Math.random() * 0.055
                    ctx.fillStyle = Math.random() > 0.5
                        ? "rgba(210, 255, 225, " + alpha + ")"
                        : "rgba(0, 0, 0, " + alpha + ")"
                    ctx.fillRect(nx, ny, 1 + Math.random() * 2, 1)
                }

                // Occasional horizontal tracking tear.
                if (crtLayer.trackingHeight > 0) {
                    ctx.fillStyle = "rgba(120, 255, 190, 0.10)"
                    ctx.fillRect(0, crtLayer.trackingY, width, crtLayer.trackingHeight)
                    ctx.fillStyle = "rgba(0, 0, 0, 0.18)"
                    ctx.fillRect(0, crtLayer.trackingY + crtLayer.trackingHeight, width, 2)
                }

                // Darkened tube edges (vignette).
                var radius = Math.max(width, height) * 0.78
                var gradient = ctx.createRadialGradient(
                    width * 0.5, height * 0.5, Math.min(width, height) * 0.18,
                    width * 0.5, height * 0.5, radius
                )
                gradient.addColorStop(0, "rgba(0, 0, 0, 0)")
                gradient.addColorStop(0.68, "rgba(0, 0, 0, 0.04)")
                gradient.addColorStop(1, "rgba(0, 0, 0, 0.48)")
                ctx.fillStyle = gradient
                ctx.fillRect(0, 0, width, height)
            }
        }

        // Faint glass reflection near the upper edge.
        Rectangle {
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            height: parent.height * 0.16
            opacity: 0.10
            gradient: Gradient {
                GradientStop { position: 0.0; color: "#9affc5" }
                GradientStop { position: 1.0; color: "transparent" }
            }
        }
    }
}
