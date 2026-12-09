#!/usr/bin/env python3
"""Patch Panacea's island chat (ChatView.qml) into a single Claude tab.

  - removes the Gemini / ChatGPT / DeepSeek web tabs; the chat always uses
    the API from settings (aiUrl -> local Claude bridge, panacea-claude.service)
  - header: "Claude" + model pills (Opus / Sonnet / Haiku -> settings aiModel)
    + a "new chat" button
  - Enter sends, Shift+Enter inserts a new line
  - English placeholder / empty-state text

v49/v50 (the round-1 redesign): composer-first (no header; model, context ring, pictures, new chat,
mic and send/Stop in the message box's toolbar); Claude's work as ONE live activity line with a
shimmer (or its plan's phases, tools folded in; subagents as grouped rows) that folds into a
"Worked 1m 20s · 10 steps" summary; tools in small cards; the chat's pictures on a shelf with a
viewer over the thread; the / picker rich or simple and approval cards dark or white
(Settings > Claude > Chat -> ~/.config/panacea-claude/chat-ui.json).

Idempotent and all-or-nothing, like lock-patch.py: keeps ChatView.qml.pristine
to upgrade older patch versions; if an anchor is missing (Panacea changed the
file) nothing is written and the stock chat stays. Re-run automatically by
panacea-chat-patch.path whenever ChatView.qml changes (e.g. Panacea updates).
"""
import os
import sys

QML = os.path.expanduser("~/.config/panacea/ChatView.qml")
PRISTINE = QML + ".pristine"
VERSION = "v94"
TAG_PREFIX = "// panacea-local chat patch "
TAG = TAG_PREFIX + VERSION

def _zc(text):
    """v-corners: every plain rounded surface becomes a PkSquircle (screens/mod_zcorners.py)."""
    import importlib.util as _u
    _p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "screens", "mod_zcorners.py")
    _s = _u.spec_from_file_location("mod_zcorners", _p); _m = _u.module_from_spec(_s); _s.loader.exec_module(_m)
    return _m.convert(text)[0]


HEADER = '''        // ''' + TAG + ''': the model switcher (one segmented control) and a new-chat button.
        // No logo or title here: the island's own tab already says Chat, and the
        // pixel Claude marks Claude where it means something (working, asking).
        RowLayout {
            Layout.fillWidth: true
            spacing: 6
            Rectangle {
                id: segBox
                implicitWidth: segRow.implicitWidth + 6; implicitHeight: 30; radius: height / 2
                color: Qt.rgba(1, 1, 1, 0.05)
                // one pill slides (and stretches) behind the names instead of each name lighting up
                property Item active: null
                Rectangle {
                    visible: segBox.active !== null
                    y: (segBox.height - height) / 2; height: 24; radius: 12
                    x: segBox.active ? segRow.x + segBox.active.x : 3
                    width: segBox.active ? segBox.active.width : 0
                    color: Qt.rgba(1, 1, 1, 0.14)
                    Behavior on x { NumberAnimation { duration: 340; easing.type: Easing.OutBack; easing.overshoot: 0.9 } }
                    Behavior on width { NumberAnimation { duration: 300; easing.type: Easing.OutCubic } }
                }
                Row {
                    id: segRow; anchors.centerIn: parent; spacing: 2
                    Repeater {
                        model: [{id: "opus", name: "Opus"}, {id: "sonnet", name: "Sonnet"}, {id: "haiku", name: "Haiku"}]
                        delegate: Rectangle {
                            id: pill
                            required property var modelData
                            readonly property bool on: (view.sys.cfg.aiModel || "opus") === modelData.id
                            width: pillName.implicitWidth + 24; height: 24; radius: height / 2
                            color: "transparent"   // hover only lights the name; the sliding pill is the one highlight
                            onOnChanged: if (on) segBox.active = pill
                            Component.onCompleted: if (on) segBox.active = pill
                            Behavior on color { ColorAnimation { duration: 150 } }
                            Text {
                                id: pillName; anchors.centerIn: parent
                                text: pill.modelData.name
                                color: pill.on || pillMouse.containsMouse ? view.sys.colFg : view.sys.colMuted
                                Behavior on color { ColorAnimation { duration: 200 } }
                                scale: pillMouse.pressed ? 0.92 : 1
                                Behavior on scale { NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }
                                font { family: view.sys.fontBody; pixelSize: 11; bold: true }
                            }
                            MouseArea {
                                id: pillMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                                onClicked: { view.sys.cfg.aiModel = pill.modelData.id; view.sys.saveCfg(); }
                            }
                        }
                    }
                }
            }
            Item { Layout.fillWidth: true }
            Rectangle {
                implicitWidth: 30; implicitHeight: 30; radius: height / 2
                color: newMouse.containsMouse && !view.busy ? Qt.rgba(1, 1, 1, 0.1) : "transparent"
                opacity: view.busy ? 0.35 : 1
                Behavior on color { ColorAnimation { duration: 150 } }
                PkIcon { sys: view.sys; anchors.centerIn: parent; name: "broom"; size: 19; filled: newMouse.containsMouse   // clear the chat
                         color: newMouse.containsMouse ? view.sys.colFg : Qt.rgba(1, 1, 1, 0.75) }
                MouseArea {
                    id: newMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                    enabled: !view.busy
                    onClicked: { view.sys.islandChatMessages = []; view.attachments = []; }
                }
            }
        }
'''

ROW_START = '''        Row {
            Layout.alignment: Qt.AlignLeft
            spacing: 4
            Repeater {
                model: [{id:"chat", name:view.sys.tr("Остров")'''
ROW_END = '''        Item {
            Layout.fillWidth: true; Layout.fillHeight: true
            visible: view.service !== "chat"'''

LIVE_PROPS = '    property bool busy: false\n    // The conversation outlives the shell: saved on every change, put back when the page\n    // starts empty (after a shell restart). Only New chat clears it. The bridge resumes\n    // its Claude session because the restored last reply is exactly the one it gave.\n    FileView { id: chatStore; path: Quickshell.env("HOME") + "/.local/state/panacea-claude/chat.json"\n               blockLoading: true; printErrors: false }\n    property bool restoring: false\n    function restoreChat() {\n        if (view.sys.islandChatMessages.length) return;\n        try { var a = JSON.parse(chatStore.text()); if (Array.isArray(a) && a.length) { view.restoring = true; view.sys.islandChatMessages = a; view.restoring = false; } } catch (e) {}\n    }\n    Connections { target: view.sys\n        function onIslandChatMessagesChanged() { if (!view.restoring) chatStore.setText(JSON.stringify(view.sys.islandChatMessages)); } }\n    // One radius system, taken from the island\'s corner so the curves echo it:\n    // surfaces (message box, cards, bubbles) boxR, controls inside them rInner,\n    // small controls (model switcher, new chat) fully round.\n    readonly property real islandR: sys.cfg.islandRadius > 0 ? sys.cfg.islandRadius : 26\n    readonly property real boxR: Math.max(14, islandR - 6)\n    readonly property real rInner: Math.max(8, boxR - 6)\n    // what the pixel Claude above the steps is doing: a card is up, a tool runs, or it thinks\n    readonly property string statusMood: (approval && approval.id) ? "waiting" : answered.tuid !== undefined ? "working"\n        : ((live.steps || []).length && live.steps[live.steps.length - 1].k === "tool") ? "working" : "thinking"\n    // The chat page is rebuilt whenever you come back to it (and when an approval\n    // is answered from the notification, which swaps the page out), and its\n    // request dies with the old page. The bridge keeps working regardless and\n    // records the reply in live.json, so a page only needs to catch up:\n    // still working -> show it; finished -> take the reply that answers our message.\n    property bool ownReq: false          // our own request is still out\n    property string fallbackAnswer: ""   // chat.py\'s answer, used if the bridge left no record\n    function awaiting() { var m = view.sys.islandChatMessages; return m.length > 0 && m[m.length - 1].role === "user"; }\n    function finish(answer, cards, timeline) {\n        if (view.awaiting()) { var a = view.sys.islandChatMessages.slice(); a.push({ role: "assistant", content: answer, cards: cards || [], timeline: timeline || [] }); view.sys.islandChatMessages = a; }\n        view.busy = false; view.fallbackAnswer = "";\n    }\n    function sync() {\n        var l = view.live || {}, m = view.sys.islandChatMessages;\n        if (!view.awaiting()) { if (!l.busy && !view.ownReq) view.busy = false; return; }\n        var at = m[m.length - 1].at;\n        if (l.busy) { if (!view.ownReq && (!at || l.at === at || l.at === undefined)) view.busy = true; return; }\n        if (l.last && at && l.last.at === at) { view.finish(l.last.answer || "Couldn\'t get a reply.", l.last.cards, l.last.timeline); return; }\n        if (view.ownReq) return;                       // not recorded yet: our request is still coming\n        if (view.fallbackAnswer) view.finish(view.fallbackAnswer, []);\n        else if (view.busy) view.finish("Couldn\'t get a reply.", []);\n    }\n\n    // live progress + in-chat approval cards, written by bridge.py / approve-mcp.py\n    readonly property string pcDir: Quickshell.env("HOME") + "/.cache/panacea-claude/"\n    readonly property string pcLogo: "file://" + Quickshell.env("HOME") + "/.config/panacea-claude/claude-logo.svg"\n    property var live: ({ busy: false, steps: [] })\n    property var approval: ({})\n    // polled while busy; only a real change touches the view (re-setting the same state\n    // every 350 ms rebuilt the steps and made them blink)\n    property string liveText: ""\n    property string approvalText: ""\n    FileView { id: liveFile; path: view.pcDir + "live.json"; printErrors: false\n        onLoaded: { var t = text(); if (t !== view.liveText) { try { view.live = JSON.parse(t); view.liveText = t; } catch (e) { return; } } view.sync(); } }\n    FileView { id: approvalFile; path: view.pcDir + "approval.json"; printErrors: false\n        onLoaded: { var t = text(); if (t === view.approvalText) return; view.approvalText = t\n                    try { view.approval = JSON.parse(t) || ({}); } catch (e) { view.approval = ({}); } } }\n    // One timeline, in order: Claude\'s remarks, what it runs, its approval cards. A card sits\n    // where its tool step is, stays put once answered ("Allowed - running") and turns into\n    // its outcome in place. Kept in a ListModel updated item by item, so nothing redraws\n    // that didn\'t change.\n    property var answered: ({})      // the card you just answered, until its outcome arrives\n    ListModel { id: timelineModel }\n    function stepRow(o) {\n        return { k: String(o.k || ""), t: String(o.t || ""), title: String(o.title || ""), body: String(o.body || ""),\n                 why: String(o.why || ""), decision: String(o.decision || ""), ok: !!o.ok, answered: String(o.answered || "") };\n    }\n    function buildTimeline() {\n        var steps = view.live.steps || [], ap = view.approval || {}, an = view.answered || {};\n        var out = [], apPlaced = false, anPlaced = false;\n        for (var i = 0; i < steps.length; i++) {\n            var st = steps[i];\n            if (st.k === "think") continue;\n            if (st.k === "tool" && ap.id && ap.tuid && st.id === ap.tuid) { out.push(view.stepRow({ k: "ask", title: ap.title, body: ap.body, why: ap.why })); apPlaced = true; continue; }\n            if (st.k === "tool" && an.tuid && st.id === an.tuid) { out.push(view.stepRow({ k: "ask", title: an.title, body: an.body, why: an.why, answered: an.choice })); anPlaced = true; continue; }\n            if (st.k === "card" && an.tuid && st.id === an.tuid) anPlaced = true;\n            out.push(view.stepRow(st));\n        }\n        if (an.choice && !anPlaced) out.push(view.stepRow({ k: "ask", title: an.title, body: an.body, why: an.why, answered: an.choice }));\n        if (ap.id && !apPlaced) out.push(view.stepRow({ k: "ask", title: ap.title, body: ap.body, why: ap.why }));\n        for (var j = 0; j < out.length; j++) {\n            if (j < timelineModel.count) {\n                var cur = timelineModel.get(j);\n                for (var key in out[j]) if (cur[key] !== out[j][key]) timelineModel.setProperty(j, key, out[j][key]);\n            } else timelineModel.append(out[j]);\n        }\n        while (timelineModel.count > out.length) timelineModel.remove(timelineModel.count - 1);\n        // its outcome is in: the answered card has done its job\n        if (an.choice && steps.some(function (x) { return x.k === "card" && x.id === an.tuid; })) view.answered = ({});\n    }\n    onLiveChanged: buildTimeline()\n    onApprovalChanged: buildTimeline()\n    onAnsweredChanged: buildTimeline()\n    Timer { running: true; interval: 1; onTriggered: { liveFile.reload(); approvalFile.reload(); } }   // catch up on open\n    Timer { interval: 350; repeat: true; running: view.busy; triggeredOnStart: true\n        onTriggered: { liveFile.reload(); approvalFile.reload(); } }\n    onBusyChanged: if (!busy) { view.answered = ({}); view.live = ({ busy: false, steps: [] }); view.approval = ({}); view.liveText = ""; view.approvalText = ""; }\n    Process { id: answerProc }\n    function answerApproval(choice) {\n        if (!view.approval || !view.approval.id) return;\n        answerProc.command = ["python3", "-I", Quickshell.env("HOME") + "/.local/lib/panacea-claude/approve-mcp.py",\n                              "--answer", String(view.approval.id), choice];\n        answerProc.running = true;\n        view.answered = { tuid: String(view.approval.tuid || ""), title: view.approval.title, body: view.approval.body,\n                          why: view.approval.why, choice: choice };\n        view.approval = ({});\n    }\n'
LIVE_BLOCK = '                // what Claude is doing right now: one timeline, then the pixel Claude at the bottom\n                Column {\n                    visible: view.busy\n                    width: parent.width; spacing: 10\n                    Repeater {\n                        model: timelineModel\n                        delegate: PanaceaClaudeStep {\n                            required property string k; required property string t; required property string title\n                            required property string body; required property string why; required property string decision\n                            required property bool ok; required property string answered\n                            width: parent.width; sys: view.sys; boxR: view.boxR; rInner: view.rInner\n                            kind: k; text: t; cardTitle: title; cardBody: body; reason: why; outcome: decision; worked: ok; answer: answered\n                            animateIn: true\n                            onChosen: c => view.answerApproval(c)\n                        }\n                    }\n                    Row {\n                        spacing: 10\n                        PanaceaClaudeCritter { px: 2; mood: view.statusMood; anchors.verticalCenter: parent.verticalCenter }\n                        Text { text: ({ thinking: "Thinking", working: "Working", waiting: "Waiting for you" })[view.statusMood]\n                               anchors.verticalCenter: parent.verticalCenter\n                               color: view.sys.colMuted; font { pixelSize: 12; family: view.sys.fontBody } }\n                    }\n                }\n'
MASCOT = '        // v93: Panacea 3D stippled liquid sphere (follows system accent / monochrome, multi-mood 3D animation)\n        PkAiOrb { anchors.horizontalCenter: parent.horizontalCenter; sys: view.sys; size: 168; state: "idle"; interactive: true }\n        Item { width: 1; height: 10 }\n'

STEP_QML = r'''import QtQuick

// written by chat-patch.py (panacea-claude-bridge)
// One line of Claude's timeline: a remark, a tool it ran, an approval card (then
// "Allowed - running" once answered), or the outcome of an approved action.
// The same rows show while Claude works and after it finishes, so nothing reflows.
// A tool line opens (click) to what it ran and what came back; a card opens to its
// full command. Changing kind (ask -> card) happens in place, the height easing.
Item {
    id: st
    property var sys
    readonly property var t: sys.pk   // the ui kit's tokens (DESIGN.md)
    property real boxR: 20
    property real rInner: 14
    property string kind: ""          // text | tool | ask | card | you (a message you sent while it worked)
    property string files: ""         // you: the files sent with it, one path per line
    property string prevKind: ""      // the row above: sets the gap (tools sit close together)
    property string text: ""
    property string detail: ""        // tool: what it ran (command, path, query...)
    property string output: ""        // tool: what came back, trimmed
    property bool failed: false       // tool: it returned an error
    property bool running: false      // tool: no result yet
    property string cardTitle: ""
    property string cardBody: ""
    property string reason: ""
    property string outcome: ""       // allow | deny (card)
    property bool worked: false
    property string answer: ""        // ask: "" while waiting, then allow | deny
    property bool animateIn: false
    // v49: tools and approved actions fold into the activity line (PanaceaClaudeActivity); approval
    // cards dark or white (Settings > Claude > Chat); pictures open in the chat's own viewer
    property bool fold: false
    property string cardStyle: "dark"
    property var imageOpener: null
    // v51: remarks too - while working they are the activity line's caption and history, not messages
    readonly property bool folded: fold && (kind === "tool" || kind === "card" || kind === "text")
    readonly property bool light: cardStyle === "light"
    signal chosen(string choice)

    property bool open: false
    readonly property bool canOpen: kind === "tool" ? (detail.length > 0 || output.length > 0)
                                  : kind === "card" ? cardBody.length > 0 : false
    readonly property real gap: prevKind === "" ? 0 : (kind === "tool" && prevKind === "tool") ? 2 : 12
    readonly property Item shown: kind === "card" ? cardWrap : kind === "ask" ? ask : kind === "tool" ? tool : kind === "you" ? you : line
    implicitHeight: folded ? 0 : gap + shown.height
    height: implicitHeight
    visible: !folded
    clip: true
    Behavior on height { enabled: st.ready; NumberAnimation { duration: 200; easing.type: Easing.OutCubic } }
    property bool ready: false
    opacity: animateIn ? 0 : 1
    Component.onCompleted: { if (animateIn) opacity = 1; ready = true; }
    Behavior on opacity { NumberAnimation { duration: 220; easing.type: Easing.OutCubic } }

    // a remark: formatted like the reply itself (code in colour, a click copies it)
    PanaceaClaudeText {
        id: line
        y: st.gap
        visible: st.kind === "text"
        width: st.width
        sys: st.sys; r: st.rInner; imageOpener: st.imageOpener   // v51: its pictures open in the chat too
        text: st.kind === "text" ? st.text : ""
    }

    // a message you sent while Claude worked: your bubble, at the point of the run where it went in,
    // with the files sent with it shown the same way as in a normal message (thumbnails, file chips)
    Column {
        id: you
        y: st.gap
        visible: st.kind === "you"
        width: st.width; spacing: 6
        Flow {
            visible: st.kind === "you" && st.files.length > 0
            width: parent.width; spacing: 6; layoutDirection: Qt.RightToLeft
            Repeater { model: st.kind === "you" && st.files.length ? st.files.split("\n") : []
                       delegate: PanaceaClaudeFile { required property var modelData
                           sys: st.sys; path: String(modelData); r: st.rInner; imageOpener: st.imageOpener } }
        }
        Item {
            visible: st.kind === "you" && st.text.length > 0
            width: parent.width; height: youBubble.height
            Rectangle {
                id: youBubble
                anchors.right: parent.right
                width: Math.min(st.width * 0.82, youMetrics.advanceWidth + 30)
                height: youText.implicitHeight + 20
                radius: st.boxR; color: st.t.bubble
                TextMetrics { id: youMetrics; text: st.kind === "you" ? st.text : ""; font: youText.font }
                Text { id: youText; x: 14; y: 10; width: parent.width - 28
                       text: st.kind === "you" ? st.text : ""; wrapMode: Text.Wrap
                       color: st.sys.colFg; lineHeight: 1.15
                       font { family: st.sys.fontBody; pixelSize: 13 } }
            }
        }
    }

    // a tool: one quiet line with a chevron; opens to the command and its output
    Item {
        id: tool
        y: st.gap
        visible: st.kind === "tool"
        width: st.width
        height: toolRow.height + (st.open ? toolBox.height + 6 : 0)
        Item {
            id: toolRow
            width: parent.width; height: Math.max(20, toolLabel.implicitHeight + 4)
            PkIcon {
                id: chev
                sys: st.sys; name: "caret-right"; size: st.t.iXs - 2
                anchors.verticalCenter: parent.verticalCenter
                color: toolMa.containsMouse ? st.t.fg : st.t.muted
                opacity: st.canOpen ? 1 : 0.4
                rotation: st.open ? 90 : 0
                Behavior on rotation { NumberAnimation { duration: st.t.dBase; easing.type: Easing.OutCubic } }
            }
            Text {
                id: toolLabel
                x: 18; width: parent.width - x - mark.width - 6
                anchors.verticalCenter: parent.verticalCenter
                elide: Text.ElideRight; maximumLineCount: 1; textFormat: Text.PlainText
                text: st.text
                color: toolMa.containsMouse && st.canOpen ? st.t.fg : st.t.muted
                Behavior on color { ColorAnimation { duration: st.t.dFast } }
                font { family: st.t.font; pixelSize: st.t.tLabel }
            }
            Item {
                id: mark
                anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
                width: 14; height: 14
                Rectangle {   // still running: a soft pulse
                    anchors.centerIn: parent; width: 6; height: 6; radius: 3
                    color: st.t.fg; visible: st.running
                    SequentialAnimation on opacity {
                        running: st.running; loops: Animation.Infinite
                        NumberAnimation { to: 0.2; duration: 650; easing.type: Easing.InOutSine }
                        NumberAnimation { to: 1; duration: 650; easing.type: Easing.InOutSine }
                    }
                }
                PkIcon {
                    anchors.centerIn: parent; visible: st.failed && !st.running
                    sys: st.sys; name: "warning"; size: st.t.iXs; color: st.t.accentText
                }
            }
            MouseArea {
                id: toolMa
                anchors.fill: parent; hoverEnabled: true
                enabled: st.canOpen
                cursorShape: st.canOpen ? Qt.PointingHandCursor : Qt.ArrowCursor
                onClicked: st.open = !st.open
            }
        }
        Rectangle {
            id: toolBox
            x: 18; y: toolRow.height + 6
            width: parent.width - x; height: boxCol.implicitHeight + 18
            visible: st.open
            radius: st.t.rSmall
            color: st.t.scrim
            Column {
                id: boxCol
                x: st.t.s3; y: 9; width: parent.width - 2 * st.t.s3; spacing: st.t.s3   // no divider: space apart
                TextEdit {
                    visible: st.detail.length > 0
                    width: parent.width; readOnly: true; selectByMouse: true
                    wrapMode: TextEdit.WrapAnywhere; textFormat: TextEdit.PlainText
                    text: st.detail; color: st.t.fg
                    selectionColor: st.t.selectionAccent; selectedTextColor: st.t.fg
                    font { family: st.t.font; pixelSize: st.t.tCaption }
                }
                TextEdit {
                    visible: st.output.length > 0
                    width: parent.width; readOnly: true; selectByMouse: true
                    wrapMode: TextEdit.WrapAnywhere; textFormat: TextEdit.PlainText
                    text: st.output; color: st.failed ? st.t.accentText : st.t.muted
                    selectionColor: st.t.selectionAccent; selectedTextColor: st.t.fg
                    font { family: st.t.font; pixelSize: st.t.tCaption }
                }
            }
        }
    }

    // an approved action and how it went: a compact card, opens to the full command
    Item {
        id: cardWrap
        y: st.gap
        visible: st.kind === "card"
        width: st.width; height: card.height
        PanaceaClaudeCard {
            id: card
            width: parent.width; sys: st.sys
            open: st.open; hovered: cardMa.containsMouse && st.canOpen
            card: ({ title: st.cardTitle, body: st.cardBody, decision: st.outcome, ok: st.worked })
        }
        MouseArea {
            id: cardMa
            anchors.fill: parent; hoverEnabled: true
            enabled: st.canOpen
            cursorShape: st.canOpen ? Qt.PointingHandCursor : Qt.ArrowCursor
            onClicked: st.open = !st.open
        }
    }

    // v53: an approval card (the chosen design, D3 B): a compact header - small pixel Claude,
    // "Claude wants to ...", a quiet tag ("Bash · needs sudo") - the command as plain monospace
    // in an inset (commands in code red, 4 lines then "Show more"), why, then Deny (quiet text)
    // and Allow once ↵ (a pill: white on the dark card, black on the white one). Enter in an
    // empty message box allows once. Answered, the buttons give way to what you chose.
    readonly property bool askCmd: cardTitle === "Run a command"
    readonly property string askTag: {
        var t = cardTitle, b = String(cardBody).trim();
        if (t === "Run a command") return "Bash" + (/(^|[\n;&|(])\s*(sudo|doas|pkexec)\s/.test(b) ? " · needs sudo" : "");
        if (/^(Edit|Write) a file$/.test(t)) return t.split(" ")[0] + " · " + b.slice(b.lastIndexOf("/") + 1);
        if (t === "Edit a notebook") return "Notebook";
        if (/browser|web page|tab\b|cookie/i.test(t)) return "Browser";
        var m = /^Use (.*)$/.exec(t); return m ? m[1].replace(/^mcp__/, "").replace(/__/g, " · ") : "";
    }
    property bool askMore: false
    Rectangle {
        id: ask
        y: st.gap
        visible: st.kind === "ask"
        width: st.width; height: apCol.implicitHeight + 28; radius: st.t.rSurface
        color: st.light ? st.t.on : st.t.surface
        Column {
            id: apCol; x: 14; y: 14; width: parent.width - 28; spacing: 10
            Item {
                width: parent.width; height: Math.max(apCritter.height, apHead.implicitHeight)
                PanaceaClaudeCritter { id: apCritter; y: 2; px: 2; mood: st.answer === "" ? "asking" : "working" }
                Column {
                    id: apHead; x: apCritter.width + 10; width: parent.width - x; spacing: 2
                    Text { width: parent.width; wrapMode: Text.Wrap; textFormat: Text.PlainText
                           text: "AI wants to " + st.cardTitle.charAt(0).toLowerCase() + st.cardTitle.slice(1)
                           color: st.light ? st.t.onInk : st.t.fg; font { family: st.t.font; pixelSize: st.t.tLabel + 1; weight: Font.DemiBold } }
                    Text { visible: st.askTag.length > 0; width: parent.width; elide: Text.ElideRight; textFormat: Text.PlainText
                           text: st.askTag; color: st.light ? Qt.rgba(0, 0, 0, 0.5) : st.t.muted
                           font { family: st.t.font; pixelSize: st.t.tCaption } }
                }
            }
            Rectangle {
                visible: st.cardBody.length > 0
                width: parent.width; height: apBody.height + 16 + (apMore.visible ? apMore.height + 2 : 0); radius: st.t.rSmall + 2
                color: st.light ? Qt.rgba(0, 0, 0, 0.07) : st.t.scrim
                Text { id: apBody; x: 12; y: 8; width: parent.width - 24; wrapMode: Text.WrapAnywhere
                       textFormat: Text.PlainText; maximumLineCount: st.askMore ? 40 : 4; elide: Text.ElideRight
                       text: st.cardBody
                       color: st.askCmd ? (st.light ? (st.t.levelIndex > 0 ? Qt.darker(st.t.sysAccent, 1.35) : st.t.onInk) : st.t.codeAccent) : (st.light ? st.t.onInk : st.t.fg)
                       font { family: st.t.font; pixelSize: st.t.tCaption + 1 } }
                Text { id: apMore; x: 12; y: apBody.y + apBody.height + 2
                       visible: apBody.truncated || st.askMore
                       text: st.askMore ? "Show less" : "Show more"
                       color: apMoreMa.containsMouse ? (st.light ? st.t.onInk : st.t.fg) : (st.light ? Qt.rgba(0, 0, 0, 0.5) : st.t.muted)
                       font { family: st.t.font; pixelSize: st.t.tCaption; underline: apMoreMa.containsMouse }
                       MouseArea { id: apMoreMa; anchors.fill: parent; anchors.margins: -4; hoverEnabled: true
                                   cursorShape: Qt.PointingHandCursor; onClicked: st.askMore = !st.askMore } }
            }
            Text { visible: text.length > 0; width: parent.width; wrapMode: Text.Wrap; textFormat: Text.PlainText
                   text: st.reason; color: st.light ? Qt.rgba(0, 0, 0, 0.62) : st.t.soft; lineHeight: 1.1
                   font { family: st.t.font; pixelSize: st.t.tLabel } }
            Item {
                width: parent.width; height: 30
                Item {
                    anchors.fill: parent
                    opacity: st.answer === "" ? 1 : 0; visible: opacity > 0
                    Behavior on opacity { NumberAnimation { duration: st.t.dBase } }
                    Rectangle {      // Deny: quiet text
                        anchors.left: parent.left; anchors.leftMargin: -6; anchors.verticalCenter: parent.verticalCenter
                        width: denyT.implicitWidth + 20; height: 30; radius: 15
                        color: "transparent"   // no wash: the word darkens / whitens under the pointer
                        Text { id: denyT; anchors.centerIn: parent; text: "Deny"
                               color: st.light ? (denyMa.containsMouse ? st.t.onInk : Qt.rgba(0, 0, 0, 0.62)) : denyMa.containsMouse ? st.t.fg : st.t.soft
                               font { family: st.t.font; pixelSize: st.t.tLabel; weight: denyMa.containsMouse ? Font.Bold : Font.DemiBold } }
                        MouseArea { id: denyMa; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                                    enabled: st.answer === ""; onClicked: st.chosen("deny") }
                    }
                    Rectangle {      // Allow once: the pill
                        anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
                        width: allowRow.implicitWidth + 28; height: 30; radius: 15
                        color: st.light ? st.t.onInk : st.t.on   // no grey press (panacea-island build 5)
                        Row { id: allowRow; anchors.centerIn: parent; spacing: 7
                              Text { text: "Allow once"; color: st.light ? st.t.on : st.t.onInk
                                     font { family: st.t.font; pixelSize: st.t.tLabel; weight: Font.DemiBold } }
                              Text { text: "↵"; color: st.light ? Qt.rgba(1, 1, 1, 0.5) : Qt.rgba(0, 0, 0, 0.45)
                                     font { family: st.t.font; pixelSize: st.t.tLabel } } }
                        MouseArea { id: allowMa; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                                    enabled: st.answer === ""; onClicked: st.chosen("allow") }
                    }
                }
                Row {
                    anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter; height: 28; spacing: st.t.s1 + 2
                    opacity: st.answer === "" ? 0 : 1
                    Behavior on opacity { NumberAnimation { duration: st.t.dBase } }
                    PkIcon { sys: st.sys; anchors.verticalCenter: parent.verticalCenter; size: st.t.iXs
                             name: st.answer === "allow" ? "check" : "x"; color: st.light ? st.t.onSub : st.t.muted }
                    Text { anchors.verticalCenter: parent.verticalCenter
                           text: st.answer === "allow" ? "Allowed · running" : "Denied"
                           color: st.light ? st.t.onSub : st.t.muted; font { family: st.t.font; pixelSize: st.t.tLabel } }
                }
            }
        }
    }
}
'''

CARD_QML = r'''import QtQuick

// written by chat-patch.py (panacea-claude-bridge)
// a finished approval: what ran, and whether it worked. One line; opened (the step
// handles the click) it shows the whole command. Kit look: a surface at rControl, a bare
// Phosphor mark (check / warning / x, never in a circle), the state as a caption.
Rectangle {
    property var sys
    readonly property var t: sys.pk
    id: cr
    property var card: ({})
    property bool open: false
    property bool hovered: false
    readonly property string outcome: cr.card.decision === "allow" ? (cr.card.ok ? "done" : "failed")
                                    : cr.card.decision === "deny" ? "denied" : "unanswered"
    height: crRow.implicitHeight + 2 * t.s3; radius: t.rControl
    color: t.surface   // no hover wash
    Row {
        id: crRow; x: cr.t.s3; y: cr.t.s3; width: parent.width - 2 * cr.t.s3; spacing: cr.t.s3 - 2
        PkIcon {
            id: crMark
            sys: cr.sys; y: 0; size: cr.t.iSm
            name: cr.outcome === "done" ? "check" : cr.outcome === "failed" ? "warning" : "x"
            color: cr.outcome === "done" ? cr.t.fg : cr.outcome === "failed" ? cr.t.accentText : cr.t.muted
        }
        Column {
            width: parent.width - crMark.width - crState.implicitWidth - 2 * crRow.spacing; spacing: 3
            Text { width: parent.width; elide: Text.ElideRight; text: String(cr.card.title || "")
                   color: cr.t.fg; font { family: cr.t.font; pixelSize: cr.t.tLabel; weight: Font.DemiBold } }
            Text { width: parent.width; textFormat: Text.PlainText
                   visible: text.length > 0
                   text: cr.open ? String(cr.card.body || "") : String(cr.card.body || "").replace(/\s*\n\s*/g, " ")
                   wrapMode: cr.open ? Text.WrapAnywhere : Text.NoWrap
                   elide: cr.open ? Text.ElideNone : Text.ElideRight
                   maximumLineCount: cr.open ? 16 : 1
                   color: cr.t.muted; font { family: cr.t.font; pixelSize: cr.t.tCaption } }
        }
        Text { id: crState; y: 2
               text: ({ done: "Done", failed: "Failed", denied: "Denied", unanswered: "No answer" })[cr.outcome]
               color: cr.outcome === "failed" ? cr.t.accentText : cr.t.muted
               font { family: cr.t.font; pixelSize: cr.t.tCaption } }
    }
}
'''

TEXT_QML = r'''import QtQuick
import Quickshell
import Quickshell.Io
import Quickshell.Widgets

// written by chat-patch.py (panacea-claude-bridge)
// Claude's text, readable: paragraphs, '-' and '1.' lists (nested by two spaces), **bold**,
// `inline code` in a colour of its own (a click copies it), ``` blocks in a box (a click
// anywhere on the box copies all of it), and [links](target) that open what they point to:
// a file or picture in its app, a folder in Files, a page in the browser. Copy is red and
// monospaced; open is white and underlined. Plain text stays selectable.
Item {
    id: md
    property var sys
    property string text: ""
    property real r: 10
    property int size: 13
    property color fg: sys ? sys.colFg : "white"
    property var imageOpener: null    // v49: pictures open in the chat's own viewer (ChatView.openImage)
    // what to type, paste or look for: follows the system accent (white in Monochrome)
    readonly property color codeColor: md.sys && md.sys.pk ? md.sys.pk.codeAccent : "#ff7a7f"
    implicitHeight: col.implicitHeight
    height: implicitHeight

    readonly property var blocks: md.parse(md.text)

    function esc(s) { return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;"); }
    function inline(s) {
        // code spans, links and bare URLs are set aside first (placeholders), so ** __ * _ ~~
        // pair up across them ("**`code`**" is bold code) and never fire inside them
        var keep = [];
        function stash(html) { keep.push(html); return "\u0000" + (keep.length - 1) + "\u0000"; }
        var linkCol = md.sys && md.sys.pk ? md.sys.pk.link : md.fg;
        var linkStyle = '" style="color:' + linkCol + '; text-decoration:underline">';
        var t = String(s).replace(/`([^`\n]+)`/g, function (m0, c) {
            return stash('<a href="copy:' + encodeURIComponent(c) + '" style="color:' + md.codeColor
                         + '; text-decoration:none; font-family:\'' + (md.sys ? md.sys.fontFam : "monospace") + '\'">'
                         + md.esc(c) + '</a>');
        });
        t = t.replace(/!\[([^\]\n]*)\]\(([^)\s]+)\)/g, function (m0, label, url) { return "[" + (label || url.split("/").pop()) + "](" + url + ")"; });
        t = t.replace(/\[([^\]\n]+)\]\(([^)\s]+)\)/g, function (m0, label, url) {
            return stash('<a href="open:' + encodeURIComponent(url) + linkStyle + md.esc(label).replace(/\u0000(\d+)\u0000/g, function (m1, i) { return keep[+i]; }) + '</a>');
        });
        t = t.replace(/(https?:\/\/[^\s<>"')\]\u0000]+[^\s<>"')\].,;:!?\u0000])/g, function (m0, url) {
            return stash('<a href="open:' + encodeURIComponent(url) + linkStyle + md.esc(url) + '</a>');
        });
        t = md.esc(t);
        t = t.replace(/\*\*(?=\S)([^\n]+?)\*\*/g, "<b>$1</b>")
             .replace(/(^|[^\w])__(?=\S)([^\n]+?)__(?!\w)/g, "$1<b>$2</b>")
             .replace(/~~(?=\S)([^\n]+?)~~/g, "<s>$1</s>")
             .replace(/(^|[^\w*])\*(?=[^\s*])([^*\n]+?)\*(?![\w*])/g, "$1<i>$2</i>")
             .replace(/(^|[^\w])_(?=[^\s_])([^_\n]+?)_(?!\w)/g, "$1<i>$2</i>");
        return t.replace(/\u0000(\d+)\u0000/g, function (m0, i) { return keep[+i]; });
    }
    function plain(s) { return md.inline(s); }
    // what an open link points to -> a URL the desktop can open (xdg-open via Qt)
    function target(t) {
        t = decodeURIComponent(t);
        if (/^[a-z][a-z0-9+.-]*:/i.test(t)) return t;              // https:, file:, mailto:...
        if (t.indexOf("~/") === 0 || t === "~") t = Quickshell.env("HOME") + t.slice(1);
        if (t.charAt(0) === "/") return "file://" + encodeURI(t);
        return "https://" + t;                                       // a bare domain
    }
    function parse(src) {
        var lines = String(src || "").replace(/\r/g, "").split("\n");
        var out = [], para = [], list = null, i = 0;
        function flushPara() { if (para.length) { out.push({ k: "p", h: para.map(md.inline).join("<br>") }); para = []; } }
        function flushList() { if (list) { out.push(list); list = null; } }
        while (i < lines.length) {
            var L = lines[i];
            var f = /^\s*```\s*([\w+#.-]*)\s*$/.exec(L);
            if (f) {
                flushPara(); flushList();
                var code = []; i++;
                while (i < lines.length && !/^\s*```\s*$/.test(lines[i])) { code.push(lines[i]); i++; }
                i++;
                out.push({ k: "code", lang: f[1], t: code.join("\n").replace(/\s+$/, "") });
                continue;
            }
            if (/^\s*(!\[[^\]\n]*\]\([^)\s]+\)\s*)+$/.test(L)) {     // ![alt](picture or video)
                flushPara(); flushList();
                var mre = /!\[([^\]\n]*)\]\(([^)\s]+)\)/g, mm;
                while ((mm = mre.exec(L)) !== null) out.push({ k: "media", alt: mm[1], src: mm[2] });
                i++; continue;
            }
            if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(L)) { flushPara(); flushList(); out.push({ k: "hr" }); i++; continue; }
            if (/^\s*>/.test(L)) {                       // a quote: consecutive "> " lines
                flushPara(); flushList();
                var q = [];
                while (i < lines.length && /^\s*>/.test(lines[i])) { q.push(md.inline(lines[i].replace(/^\s*>\s?/, ""))); i++; }
                out.push({ k: "quote", h: q.join("<br>") });
                continue;
            }
            if (/\|/.test(L) && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/.test(lines[i + 1])) {
                flushPara(); flushList();
                function cells(r) { return r.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map(function (c) { return md.inline(c.trim()); }); }
                var head = cells(L), rows = [];
                i += 2;
                while (i < lines.length && /\|/.test(lines[i]) && !/^\s*$/.test(lines[i])) { rows.push(cells(lines[i])); i++; }
                out.push({ k: "table", head: head, rows: rows });
                continue;
            }
            var m = /^(\s*)([-*•]|\d+[.)])\s+(.*)$/.exec(L);
            if (m) {
                flushPara();
                if (!list) list = { k: "list", items: [] };
                var body = m[3], mark = /\d/.test(m[2]) ? m[2].replace(")", ".") : "•";
                var box = /^\[([ xX])\]\s+(.*)$/.exec(body);          // - [ ] / - [x] task boxes
                if (box) { mark = box[1] === " " ? "☐" : "☑"; body = box[2]; }
                list.items.push({ lvl: Math.min(3, Math.floor(m[1].replace(/\t/g, "  ").length / 2)),
                                  mark: mark, h: md.inline(body) });
                i++; continue;
            }
            if (/^\s*$/.test(L)) { flushPara(); flushList(); i++; continue; }
            if (list && /^\s{2,}\S/.test(L)) {          // a list item running on to the next line
                var last = list.items[list.items.length - 1];
                last.h += "<br>" + md.inline(L.trim());
                i++; continue;
            }
            var h = /^\s*#{1,6}\s+(.*)$/.exec(L);
            if (h) { flushPara(); flushList(); out.push({ k: "h", lvl: L.trim().indexOf(" "), h: md.inline(h[1]) }); i++; continue; }
            flushList(); para.push(L); i++;
        }
        flushPara(); flushList();
        return out;
    }
    function html(h) { return '<div style="line-height:118%">' + h + '</div>'; }

    // "Copied": a small pill where you clicked, fading out
    function copy(t, item, x, y) {
        if (md.sys && md.sys.copyText) md.sys.copyText(t);
        var p = item.mapToItem(md, x, y);
        tip.x = Math.max(0, Math.min(md.width - tip.width, p.x - tip.width / 2));
        tip.y = Math.max(0, p.y - tip.height - 6);
        tipAnim.restart();
    }
    function activate(link, item, x, y) {
        if (link.indexOf("copy:") === 0) md.copy(decodeURIComponent(link.slice(5)), item, x, y);
        // straight to the default app (xdg-open): the portal's route asks "Open with..." first
        else if (link.indexOf("open:") === 0) {
            var u = md.target(link.slice(5));
            // v49: a picture from the chat opens over the thread, the chat stays
            if (md.imageOpener && /\.(png|jpe?g|gif|webp|bmp|svg)$/i.test(u.split("?")[0]) && md.imageOpener(u)) return;
            Quickshell.execDetached(["xdg-open", u]);
        }
        else Quickshell.execDetached(["xdg-open", link]);
    }

    Column {
        id: col
        width: md.width
        spacing: 8
        Repeater {
            model: md.blocks
            delegate: Loader {
                required property var modelData
                property var b: modelData
                width: md.width
                sourceComponent: b.k === "code" ? codeBlock : b.k === "list" ? listBlock : b.k === "quote" ? quoteBlock
                               : b.k === "hr" ? hrBlock : b.k === "table" ? tableBlock : b.k === "media" ? mediaBlock : textBlock
            }
        }
    }

    Component {
        id: textBlock
        TextEdit {
            id: te
            width: parent ? parent.width : 0
            readOnly: true; selectByMouse: true; persistentSelection: false
            textFormat: TextEdit.RichText; wrapMode: TextEdit.Wrap
            text: md.html(parent ? parent.b.h : "")
            color: md.fg
            selectionColor: md.sys && md.sys.pk ? md.sys.pk.selectionAccent : "#f4f4f4"; selectedTextColor: md.fg
            font { pixelSize: md.size + (parent && parent.b.k === "h" ? Math.max(0, 4 - parent.b.lvl) * 2 : 0)
                   bold: parent ? parent.b.k === "h" : false; family: md.sys ? md.sys.fontBody : "" }
            onLinkActivated: link => md.activate(link, te, teHover.point.position.x, teHover.point.position.y)
            HoverHandler { id: teHover; cursorShape: te.hoveredLink ? Qt.PointingHandCursor : Qt.IBeamCursor }
        }
    }

    Component {
        id: listBlock
        Column {
            width: parent ? parent.width : 0
            spacing: 4
            Repeater {
                model: parent && parent.parent ? parent.parent.b.items : []
                delegate: Item {
                    id: li
                    required property var modelData
                    required property int index
                    readonly property real indent: modelData.lvl * 16
                    readonly property real markW: modelData.mark === "•" ? 16 : 24
                    width: parent ? parent.width : 0
                    height: Math.max(liText.implicitHeight, 18)
                    Text {
                        x: li.indent; width: li.markW
                        text: li.modelData.mark
                        color: md.sys ? md.sys.colMuted : "grey"
                        font { pixelSize: md.size; family: md.sys ? md.sys.fontBody : "" }
                    }
                    TextEdit {
                        id: liText
                        x: li.indent + li.markW; width: li.width - x
                        readOnly: true; selectByMouse: true
                        textFormat: TextEdit.RichText; wrapMode: TextEdit.Wrap
                        text: md.html(li.modelData.h)
                        color: md.fg
                        selectionColor: md.sys && md.sys.pk ? md.sys.pk.selectionAccent : "#f4f4f4"; selectedTextColor: md.fg
                        font { pixelSize: md.size; family: md.sys ? md.sys.fontBody : "" }
                        onLinkActivated: link => md.activate(link, liText, liHover.point.position.x, liHover.point.position.y)
                        HoverHandler { id: liHover; cursorShape: liText.hoveredLink ? Qt.PointingHandCursor : Qt.IBeamCursor }
                    }
                }
            }
        }
    }

    // ![alt](path): the picture itself (a GIF plays), or a video's first frames with a play mark
    // (ffmpeg grabs one frame into ~/.cache/panacea-claude/thumbs). A click opens it in its app:
    // the island viewer for pictures, mpv for videos.
    Component {
        id: mediaBlock
        Item {
            id: mb
            readonly property var b: parent ? parent.b : ({ src: "", alt: "" })
            readonly property string url: md.target(b.src || "")
            readonly property string ext: String(b.src || "").split("?")[0].split(".").pop().toLowerCase()
            readonly property bool video: ["mp4", "mkv", "webm", "mov", "avi", "m4v", "ogv", "wmv", "flv"].indexOf(ext) >= 0
            readonly property bool gif: ext === "gif"
            readonly property string local: url.indexOf("file://") === 0 ? decodeURI(url.slice(7)) : ""
            readonly property string thumb: video && local ? Quickshell.env("HOME") + "/.cache/panacea-claude/thumbs/" + Qt.md5(local) + ".jpg" : ""
            property string poster: ""
            readonly property string shown: video ? poster : url
            readonly property real natW: video ? (pic.implicitWidth || 16) : gif ? (anim.implicitWidth || 16) : (pic.implicitWidth || 16)
            readonly property real natH: video ? (pic.implicitHeight || 9) : gif ? (anim.implicitHeight || 9) : (pic.implicitHeight || 9)
            readonly property bool ready: (gif ? anim.status : pic.status) === Image.Ready
            width: parent ? parent.width : 0
            height: frame.height + (cap.visible ? cap.implicitHeight + 6 : 0)

            Process {
                running: mb.video && mb.local !== "" && mb.poster === ""
                command: ["sh", "-c", 'mkdir -p "$(dirname "$2")"; [ -s "$2" ] || ffmpeg -v error -y -ss 1 -i "$1" -frames:v 1 -vf "scale=960:-2" "$2" 2>/dev/null || ffmpeg -v error -y -i "$1" -frames:v 1 -vf "scale=960:-2" "$2"; [ -s "$2" ] && echo ok', "_", mb.local, mb.thumb]
                stdout: StdioCollector { onStreamFinished: if (text.indexOf("ok") >= 0) mb.poster = "file://" + mb.thumb }
            }

            ClippingRectangle {
                id: frame
                readonly property real maxH: 300
                width: !mb.ready ? Math.min(parent.width, 320) : Math.min(parent.width, mb.natW, maxH * mb.natW / mb.natH)
                height: !mb.ready ? 180 : width * mb.natH / mb.natW
                radius: Math.max(8, md.r)
                color: md.sys.pk.surface
                Image {
                    id: pic
                    anchors.fill: parent
                    visible: !mb.gif
                    source: mb.gif ? "" : mb.shown
                    asynchronous: true; cache: true; smooth: true; mipmap: true
                    fillMode: Image.PreserveAspectFit
                    sourceSize.width: 1200
                }
                AnimatedImage {
                    id: anim
                    anchors.fill: parent
                    visible: mb.gif
                    source: mb.gif ? mb.url : ""
                    asynchronous: true; playing: visible
                    fillMode: Image.PreserveAspectFit
                }
                // loading / missing
                Text {
                    anchors.centerIn: parent
                    visible: !mb.ready
                    text: (mb.gif ? anim.status : pic.status) === Image.Error || (mb.video && !mb.local) ? "can't show this" : ""
                    color: md.sys ? md.sys.colMuted : "grey"
                    font { pixelSize: md.size - 1; family: md.sys ? md.sys.fontBody : "" }
                }
                // a video: a white play circle
                Rectangle {
                    visible: mb.video
                    anchors.centerIn: parent
                    width: 46; height: 46; radius: 23
                    color: mbMa.containsMouse ? "white" : Qt.rgba(1, 1, 1, 0.9)
                    Text { anchors.centerIn: parent; anchors.horizontalCenterOffset: 2; text: "▶"; color: "black"; font.pixelSize: 18 }
                }
                Rectangle {        // hover veil
                    anchors.fill: parent
                    color: "white"
                    opacity: mbMa.containsMouse ? 0.06 : 0
                    Behavior on opacity { NumberAnimation { duration: 120 } }
                }
                MouseArea {
                    id: mbMa
                    anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                    onClicked: md.activate("open:" + encodeURIComponent(mb.b.src), mb, mouseX, mouseY)
                }
            }
            Text {
                id: cap
                y: frame.height + 6
                width: parent.width
                visible: (mb.b.alt || "") !== ""
                text: mb.b.alt || ""
                elide: Text.ElideRight
                color: md.sys ? md.sys.colMuted : "grey"
                font { pixelSize: md.size - 2; family: md.sys ? md.sys.fontBody : "" }
            }
        }
    }

    Component {
        id: quoteBlock
        Item {
            width: parent ? parent.width : 0
            height: qText.implicitHeight
            Rectangle { width: 2; height: parent.height; radius: 1; color: md.sys.pk.faint }
            TextEdit {
                id: qText
                x: 12; width: parent.width - 12
                readOnly: true; selectByMouse: true
                textFormat: TextEdit.RichText; wrapMode: TextEdit.Wrap
                text: md.html(parent && parent.parent ? parent.parent.b.h : "")
                color: md.sys ? md.sys.colMuted : "grey"
                selectionColor: md.sys && md.sys.pk ? md.sys.pk.selectionAccent : "#f4f4f4"; selectedTextColor: md.fg
                font { pixelSize: md.size; family: md.sys ? md.sys.fontBody : "" }
                onLinkActivated: link => md.activate(link, qText, qHover.point.position.x, qHover.point.position.y)
                HoverHandler { id: qHover; cursorShape: qText.hoveredLink ? Qt.PointingHandCursor : Qt.IBeamCursor }
            }
        }
    }

    Component {
        id: hrBlock
        Item {
            width: parent ? parent.width : 0; height: 9
            Rectangle { y: 4; width: parent.width; height: 1; color: md.sys.pk.divider }
        }
    }

    // tables: a card with a muted header row and hairlines between rows, columns sized by content
    Component {
        id: tableBlock
        Rectangle {
            id: tb
            readonly property var t: parent ? parent.b : ({ head: [], rows: [] })
            width: parent ? parent.width : 0
            height: tbText.implicitHeight + 12
            radius: Math.max(8, md.r)
            color: md.sys.pk.surface
            function row(cs, head) {
                var h = "";
                for (var c = 0; c < tb.t.head.length; c++)
                    h += '<td style="padding:4px 10px 4px 10px;' + (head ? ' color:' + (md.sys ? md.sys.colMuted : "grey") + ';' : '')
                       + '">' + (head ? "<b>" : "") + (cs[c] || "") + (head ? "</b>" : "") + "</td>";
                return "<tr>" + h + "</tr>";
            }
            TextEdit {
                id: tbText
                x: 2; y: 6; width: parent.width - 4
                readOnly: true; selectByMouse: true
                textFormat: TextEdit.RichText; wrapMode: TextEdit.Wrap
                text: {
                    var h = '<table cellspacing="0" width="100%">' + tb.row(tb.t.head, true);
                    for (var r = 0; r < tb.t.rows.length; r++) h += tb.row(tb.t.rows[r], false);
                    return h + "</table>";
                }
                color: md.fg
                selectionColor: md.sys && md.sys.pk ? md.sys.pk.selectionAccent : "#f4f4f4"; selectedTextColor: md.fg
                font { pixelSize: md.size - 1; family: md.sys ? md.sys.fontBody : "" }
                onLinkActivated: link => md.activate(link, tbText, tbHover.point.position.x, tbHover.point.position.y)
                HoverHandler { id: tbHover; cursorShape: tbText.hoveredLink ? Qt.PointingHandCursor : Qt.IBeamCursor }
            }
        }
    }

    Component {
        id: codeBlock
        Rectangle {
            id: cb
            readonly property string code: parent ? parent.b.t : ""
            readonly property string lang: parent ? parent.b.lang : ""
            property bool done: false
            width: parent ? parent.width : 0
            height: codeText.implicitHeight + 22
            radius: Math.max(8, md.r)
            color: cbMa.containsMouse ? md.sys.pk.surfaceHover : md.sys.pk.surface
            Behavior on color { ColorAnimation { duration: 120 } }
            Text {
                id: codeText
                x: 12; y: 11; width: parent.width - 24 - copyMark.width - 8
                text: cb.code
                textFormat: Text.PlainText; wrapMode: Text.WrapAnywhere
                color: md.codeColor
                font { family: md.sys ? md.sys.fontFam : "monospace"; pixelSize: md.size - 1 }
                lineHeight: 1.15
            }
            // the copy mark: an icon, a check for a moment once copied
            PkIcon {
                id: copyMark
                anchors.right: parent.right; anchors.rightMargin: 11; y: 10
                sys: md.sys; name: cb.done ? "check" : "copy"; size: 14
                color: cb.done || cbMa.containsMouse ? md.fg : (md.sys ? md.sys.colMuted : "grey")
            }
            Timer { id: cbDone; interval: 1400; onTriggered: cb.done = false }
            MouseArea {
                id: cbMa
                anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                onClicked: mouse => { md.copy(cb.code, cb, mouse.x, mouse.y); cb.done = true; cbDone.restart(); }
            }
        }
    }

    Rectangle {
        id: tip
        z: 50
        width: tipText.implicitWidth + 16; height: 22; radius: 11
        color: md.sys.pk.raised
        opacity: 0
        visible: opacity > 0
        Text { id: tipText; anchors.centerIn: parent; text: "Copied"; color: md.fg
               font { pixelSize: 11; bold: true; family: md.sys ? md.sys.fontBody : "" } }
        SequentialAnimation {
            id: tipAnim
            NumberAnimation { target: tip; property: "opacity"; to: 1; duration: 90 }
            PauseAnimation { duration: 800 }
            NumberAnimation { target: tip; property: "opacity"; to: 0; duration: 260 }
        }
    }
}
'''

FILE_QML = r'''import QtQuick
import QtQuick.Effects

// written by chat-patch.py (panacea-claude-bridge)
// A file in the chat: a picture as a rounded thumbnail, anything else as a chip with
// its name. Click opens it; in the message box it has its own x to take it back out.
Item {
    id: f
    property var sys
    property string path: ""
    property bool removable: false
    property real r: 10
    property var imageOpener: null    // v49: a picture opens in the chat's own viewer
    signal removed()
    readonly property bool image: /\.(png|jpe?g|gif|webp|bmp|svg)$/i.test(path)
    readonly property string name: path.replace(/^.*\//, "")
    readonly property string ext: (/\.([A-Za-z0-9]{1,6})$/.exec(path) || ["", "file"])[1].toUpperCase()
    width: image ? 72 : Math.min(240, chip.implicitWidth)
    height: image ? 72 : removable ? 34 : 44   // v49: in a message, a small card: the name, its type under it

    Item {
        visible: f.image
        anchors.fill: parent
        Image {
            id: img
            anchors.fill: parent
            source: f.image ? "file://" + f.path : ""
            fillMode: Image.PreserveAspectCrop
            sourceSize: Qt.size(144, 144)
            asynchronous: true
            visible: false
        }
        Rectangle { id: imgMask; anchors.fill: parent; radius: f.r; visible: false; layer.enabled: true }
        MultiEffect { anchors.fill: parent; source: img; maskEnabled: true; maskSource: imgMask }
        Rectangle {   // until it loads (or if it can't)
            anchors.fill: parent; radius: f.r; color: f.sys.pk.surface
            visible: img.status !== Image.Ready
        }
    }
    Rectangle {
        id: chip
        visible: !f.image
        anchors.fill: parent
        implicitWidth: chipRow.implicitWidth + 22 + (f.removable ? 18 : 0)
        radius: f.r
        color: fileMa.containsMouse ? f.sys.pk.surfaceHover : f.sys.pk.surface
        Behavior on color { ColorAnimation { duration: 120 } }
        Row {
            id: chipRow
            x: 11; anchors.verticalCenter: parent.verticalCenter; spacing: 7
            Text { anchors.verticalCenter: parent.verticalCenter; text: String.fromCodePoint(0xF0214)
                   color: f.sys.colMuted; font { family: f.sys.fontFam; pixelSize: 13 } }
            Column {
                anchors.verticalCenter: parent.verticalCenter; spacing: 1
                Text { text: f.name
                       width: Math.min(implicitWidth, 170); elide: Text.ElideMiddle; textFormat: Text.PlainText
                       color: f.sys.colFg; font { pixelSize: 12; family: f.sys.fontBody } }
                Text { visible: !f.removable; text: f.ext; color: f.sys.colMuted; font { pixelSize: 10; family: f.sys.fontBody } }
            }
        }
    }
    MouseArea {
        id: fileMa
        anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
        onClicked: { if (f.image && f.imageOpener && f.imageOpener("file://" + f.path)) return; Qt.openUrlExternally("file://" + f.path); }
    }
    // take it back out (message box only)
    Rectangle {
        visible: f.removable
        width: 18; height: 18; radius: 9
        x: parent.width - width - (f.image ? 4 : 8); y: f.image ? 4 : (parent.height - height) / 2
        color: xMa.containsMouse ? Qt.rgba(0.15, 0.15, 0.15, 0.95) : Qt.rgba(0, 0, 0, 0.7)
        Text { anchors.centerIn: parent; text: "×"; color: f.sys.colFg; font.pixelSize: 13 }
        MouseArea { id: xMa; anchors.fill: parent; anchors.margins: -3; hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor; onClicked: f.removed() }
    }
}
'''

# Small QML types used by the patched ChatView, written next to it. (Separate
# files, not inline components: Quickshell 0.3 refused an inline one as a type.)
EXTRA = {
    "PanaceaClaudeStep.qml": STEP_QML,
    "PanaceaClaudeIcon.qml": 'import QtQuick\nimport QtQuick.Shapes\n\n// written by chat-patch.py (panacea-claude-bridge)\n// Line icons drawn like Panacea\'s own island tab icons (IslandTabIcon.qml):\n// a 20-unit grid, 1.5 strokes, round caps - crisp at any size.\nItem {\n    id: icon\n    property string kind: "attach"     // attach | send | compose\n    property color tint: "white"\n    property real stroke: 1.6\n    implicitWidth: 18; implicitHeight: 18\n    // the path\'s coordinates are scaled, not the item: a scaled Shape blurs its strokes\n    // at fractional display scales, and the stroke width would shrink with it\n    Shape {\n        anchors.fill: parent\n        antialiasing: true\n        preferredRendererType: Shape.CurveRenderer\n        ShapePath {\n            scale: Qt.size(Math.min(icon.width, icon.height) / 20, Math.min(icon.width, icon.height) / 20)\n            fillColor: "transparent"; strokeColor: icon.tint; strokeWidth: icon.stroke\n            capStyle: ShapePath.RoundCap; joinStyle: ShapePath.RoundJoin\n            PathSvg { path: icon.kind === "send" ? "M 10 15.5 L 10 4.5 M 5.5 9 L 10 4.5 L 14.5 9"\n                          : icon.kind === "compose" ? "M 9.5 3.5 L 5.5 3.5 Q 3.5 3.5 3.5 5.5 L 3.5 14.5 Q 3.5 16.5 5.5 16.5 L 14.5 16.5 Q 16.5 16.5 16.5 14.5 L 16.5 10.5 M 14.4 3.4 Q 15.4 2.4 16.4 3.4 L 16.6 3.6 Q 17.6 4.6 16.6 5.6 L 10.6 11.6 L 7.9 12.1 L 8.4 9.4 Z"\n                          : "M 10 4.5 L 10 15.5 M 4.5 10 L 15.5 10" }\n        }\n    }\n}\n',
    "PanaceaClaudeCritter.qml": 'import QtQuick\n\n// written by chat-patch.py (panacea-claude-bridge)\n// The pixel Claude, with a mood for each state of the chat:\n//   idle      empty chat: a slow walk in place, a gentle bob, blinks\n//   thinking  eyes up, "· · ·" lighting up above its head\n//   working   running a tool: quick steps, eyes focused ahead\n//   waiting   a card needs you: it stops and glances toward it\n//   asking    on the card itself: waves one arm, then the other, with a hop\nItem {\n    id: pc\n    property int px: 3\n    property string mood: "idle"\n    property int frame: 0\n    property bool blink: false\n    readonly property color bodyColor: "#d97757"\n    readonly property color eyeColor: "#141414"\n    readonly property color dotColor: Qt.rgba(1, 1, 1, 0.8)\n    readonly property int interval: ({ idle: 320, thinking: 300, working: 150, waiting: 420, asking: 260 })[mood] || 300\n    // 9 rows: 2 above the head (thought dots), 6 of body, 1 of legs\n    readonly property var grid: build(mood, frame, blink)\n    readonly property real hop: mood === "asking" ? (frame % 2 === 0 ? 0 : px)\n                              : mood === "idle" ? (Math.floor(frame / 2) % 2 === 0 ? 0 : px * 0.5)\n                              : 0\n    width: 11 * px; height: 9 * px + px\n\n    onMoodChanged: frame = 0\n\n    function setAt(row, col, ch) { return row.substring(0, col) + ch + row.substring(col + 1); }\n    function build(m, f, b) {\n        var top = ["...........", "..........."];\n        var body = ["..XXXXXXX..", "..XXXXXXX..", "..XXXXXXX..", "XXXXXXXXXXX", "XXXXXXXXXXX", "..XXXXXXX.."];\n        var stand = "..X.X.X.X..", step = ".X.X.X.X...";\n        var legs = stand, er = 2, el = 3, eR = 7;\n        if (m === "idle") {\n            legs = Math.floor(f / 2) % 2 ? step : stand;\n        } else if (m === "thinking") {\n            er = 1;                                            // eyes up\n            if (Math.floor(f / 4) % 2) { el = 4; eR = 8; }     // ...and drifting while it ponders\n            var lit = f % 4;                                   // · · · filling in, then clearing\n            for (var i = 0; i < 3; i++) if (i < lit) top[0] = setAt(top[0], 4 + 2 * i, "D");\n        } else if (m === "working") {\n            legs = f % 2 ? step : stand;\n            el = 4; eR = 8;                                    // focused on the task\n        } else if (m === "waiting") {\n            er = 2; el = 4; eR = 8;                            // a look toward the card\n            top[1] = setAt(top[1], 9, Math.floor(f / 3) % 2 ? "D" : ".");   // a small "!" blink\n            top[0] = setAt(top[0], 9, Math.floor(f / 3) % 2 ? "D" : ".");\n        } else if (m === "asking") {\n            var w = f % 4;\n            if (w === 0) {                                     // left arm up\n                body[1] = setAt(setAt(body[1], 0, "X"), 1, "X"); body[2] = setAt(setAt(body[2], 0, "X"), 1, "X");\n                body[3] = setAt(setAt(body[3], 0, "."), 1, "."); body[4] = setAt(setAt(body[4], 0, "."), 1, ".");\n            } else if (w === 2) {                              // right arm up\n                body[1] = setAt(setAt(body[1], 9, "X"), 10, "X"); body[2] = setAt(setAt(body[2], 9, "X"), 10, "X");\n                body[3] = setAt(setAt(body[3], 9, "."), 10, "."); body[4] = setAt(setAt(body[4], 9, "."), 10, ".");\n            }\n            legs = w % 2 ? step : stand;\n        }\n        if (!b) { body[er] = setAt(setAt(body[er], el, "E"), eR, "E"); }\n        return top.concat(body).concat([legs]);\n    }\n\n    Timer { interval: pc.interval; repeat: true; running: pc.visible; onTriggered: pc.frame = (pc.frame + 1) % 8 }\n    Timer { interval: 3200; repeat: true; running: pc.visible && pc.mood !== "thinking"\n            onTriggered: { pc.blink = true; pcUnblink.restart(); } }\n    Timer { id: pcUnblink; interval: 140; onTriggered: pc.blink = false }\n\n    Grid {\n        columns: 11\n        y: pc.hop\n        Behavior on y { NumberAnimation { duration: 110; easing.type: Easing.OutQuad } }\n        Repeater {\n            model: 99\n            Rectangle {\n                required property int index\n                readonly property string ch: pc.grid[Math.floor(index / 11)].charAt(index % 11)\n                width: pc.px; height: pc.px\n                color: ch === "X" ? pc.bodyColor : ch === "E" ? pc.eyeColor : ch === "D" ? pc.dotColor : "transparent"\n            }\n        }\n    }\n}\n',
    "PanaceaClaudeCard.qml": CARD_QML,
    "PanaceaClaudeFile.qml": FILE_QML,
    "PanaceaClaudeText.qml": TEXT_QML,
}

REPLACEMENTS = [
    ('            id: scroll\n            Layout.fillWidth: true; Layout.fillHeight: true\n', "            id: scroll\n            Layout.fillWidth: true; Layout.fillHeight: true\n            // a slim nub along the island's own edge (3 px in from it), not a chunky bar:\n            // shows while scrolling or hovered, then fades away\n            ScrollBar.vertical: ScrollBar {\n                id: nub\n                parent: scroll\n                x: scroll.width + 15 - width - 3\n                y: scroll.topPadding; height: scroll.availableHeight\n                policy: ScrollBar.AsNeeded\n                width: hovered || pressed ? 6 : 3\n                padding: 0\n                Behavior on width { NumberAnimation { duration: 120 } }\n                background: Item {}\n                contentItem: Rectangle {\n                    implicitWidth: 3; radius: width / 2\n                    color: (nub.pressed ? view.sys.pk.muted : view.sys.pk.faint)\n                    opacity: nub.active || nub.hovered ? 1 : 0\n                    Behavior on opacity { NumberAnimation { duration: 260 } }\n                }\n            }\n"),
    ('    ColumnLayout {\n        anchors.fill: parent\n        spacing: 10\n', "    ColumnLayout {\n        anchors.fill: parent\n        // the island gives a page 20 px below it but 15 px at the sides; the message\n        // box sits 15 px from the bottom too, so its corners run parallel to the island's\n        anchors.bottomMargin: -8\n        spacing: 10\n"),
    # the message box: concentric corners, no outline, line icons
    ('            radius: height / 2\n            color: Qt.rgba(1, 1, 1, 0.07)\n            border.width: 1\n            border.color: input.activeFocus ? Qt.rgba(1, 1, 1, 0.25) : Qt.rgba(1, 1, 1, 0.07)\n', '            // concentric with the island: its corner radius minus the 15 px the content sits inside it.\n            // No outline; focus only lifts the fill a touch.\n            radius: view.boxR\n            color: input.activeFocus ? view.sys.pk.surfaceHover : view.sys.pk.surface\n            Behavior on color { ColorAnimation { duration: 150 } }\n'),
    ('                    Layout.preferredWidth: 36; Layout.preferredHeight: 36; radius: 18\n                    color: attachMouse.containsMouse ? Qt.rgba(1,1,1,0.16) : Qt.rgba(1,1,1,0.07)\n                    Glyph { anchors.centerIn: parent; glyph: String.fromCodePoint(0xF03E2); fontFam: view.sys.fontFam; size: 19; color: view.sys.colFg }\n', '                    Layout.preferredWidth: 36; Layout.preferredHeight: 36; radius: view.rInner\n                    color: attachMouse.containsMouse ? view.sys.pk.hover : "transparent"\n                    Behavior on color { ColorAnimation { duration: 150 } }\n                    PanaceaClaudeIcon { anchors.centerIn: parent; width: 18; height: 18; kind: "attach"\n                                        tint: attachMouse.containsMouse ? view.sys.colFg : view.sys.colMuted }\n'),
    ('                    Layout.preferredWidth: 36; Layout.preferredHeight: 36; radius: 18\n                    color: !view.busy && (input.text.trim().length || view.attachments.length) ? view.sys.colFg : Qt.rgba(1,1,1,0.09)\n                    Text { anchors.centerIn: parent; text: "↑"; color: !view.busy && (input.text.trim().length || view.attachments.length) ? view.sys.colBg : view.sys.colMuted; font { pixelSize: 21; bold: true } }\n', '                    readonly property bool ready: !view.busy && (input.text.trim().length || view.attachments.length) > 0\n                    Layout.preferredWidth: 36; Layout.preferredHeight: 36; radius: view.rInner\n                    color: ready ? view.sys.colFg : Qt.rgba(1, 1, 1, 0.06)\n                    Behavior on color { ColorAnimation { duration: 150 } }\n                    PanaceaClaudeIcon { anchors.centerIn: parent; width: 18; height: 18; kind: "send"\n                                        tint: parent.ready ? view.sys.colBg : view.sys.colMuted }\n'),
    # the message box shares the left/right edges of the header, messages and cards
    ('            Layout.leftMargin: 8; Layout.rightMargin: 8\n', '            Layout.leftMargin: -3; Layout.rightMargin: -3   // 12 px from the island, like the bottom\n'),
    ("width: scroll.availableWidth; spacing: 10", "width: scroll.availableWidth; spacing: 22"),   # v51: more air between messages
    ("""                Repeater {
                    model: view.sys.islandChatMessages
                    delegate: Rectangle {
                        required property var modelData
                        width: parent.width; height: message.implicitHeight + 20; radius: 12
                        color: modelData.role === "user" ? Qt.rgba(1,1,1,0.1) : Qt.rgba(1,1,1,0.04)
                        Text { id: message; x: 10; y: 10; width: parent.width - 20; text: modelData.content; color: view.sys.colFg; wrapMode: Text.Wrap; textFormat: Text.PlainText; font.pixelSize: 13 }
                    }
                }
""", """                Repeater {
                    model: view.sys.islandChatMessages
                    delegate: Column {
                        id: msgItem
                        required property var modelData
                        readonly property bool mine: modelData.role === "user"
                        width: parent.width; spacing: 8
                        // what Claude ran with your approval, and how it went
                        // older replies kept only their cards; newer ones keep the whole timeline
                        Repeater { model: msgItem.modelData.timeline || (msgItem.modelData.cards || []).map(function (c) { return Object.assign({ k: "card" }, c); })
                                   delegate: PanaceaClaudeStep { required property var modelData
                                       width: msgItem.width; sys: view.sys; boxR: view.boxR; rInner: view.rInner
                                       kind: String(modelData.k || ""); text: String(modelData.t || ""); cardTitle: String(modelData.title || "")
                                       cardBody: String(modelData.body || ""); outcome: String(modelData.decision || ""); worked: !!modelData.ok } }
                        // yours: a bubble on the right; Claude's: plain text across the width
                        Rectangle {
                            visible: String(msgItem.modelData.content || "").length > 0
                            anchors.right: msgItem.mine ? parent.right : undefined
                            width: msgItem.mine ? message.width + 28 : parent.width
                            height: message.implicitHeight + (msgItem.mine ? 20 : 0)
                            radius: view.boxR
                            color: msgItem.mine ? Qt.rgba(1, 1, 1, 0.1) : "transparent"
                            Text { id: message
                                   x: msgItem.mine ? 14 : 0; y: msgItem.mine ? 10 : 0
                                   width: msgItem.mine ? Math.min(implicitWidth, msgItem.width * 0.78 - 28) : parent.width
                                   text: msgItem.modelData.content; color: view.sys.colFg; wrapMode: Text.Wrap
                                   textFormat: Text.PlainText; font.pixelSize: 13; lineHeight: 1.15 }
                        }
                    }
                }
"""),
    ("""        attachments = []; input.text = ""; busy = true;
""", """        attachments = []; input.text = ""; busy = true; ownReq = true; fallbackAnswer = "";
"""),
    ("""                    var result = JSON.parse(text);
                    var arr = view.sys.islandChatMessages.slice();
                    arr.push({role: "assistant", content: result.answer || ("Ошибка: " + result.error)});
                    view.sys.islandChatMessages = arr;
                } catch (e) {
                    var arr2 = view.sys.islandChatMessages.slice();
                    arr2.push({role:"assistant", content:"Не удалось получить ответ."});
                    view.sys.islandChatMessages = arr2;
                }
                view.busy = false;
""", """                    var result = JSON.parse(text);
                    view.fallbackAnswer = result.answer || ("Error: " + result.error);
                } catch (e) {}
                // the bridge's record of this reply (with its done/failed/denied cards) wins;
                // chat.py's answer is only the fallback
                view.ownReq = false; Qt.callLater(liveFile.reload);
"""),
    ("""        a.push({role:"user", content:msg}); sys.islandChatMessages = a;""", """        a.push({role:"user", content:msg, at:Date.now()}); sys.islandChatMessages = a;   // "at": the bridge tags its reply with it"""),
    # Super+C: the message box has focus as soon as the chat opens. The shell
    # gives focus to the loaded view (again 60 ms after opening); a plain Item
    # root kept it for itself, a FocusScope passes it on to the input.
    ("Item {\n    id: view\n", "FocusScope {   " + TAG + "\n    id: view\n"),
    ("id: input; width: inputScroll.width;", "id: input; focus: true; width: inputScroll.width;"),
    # Ctrl+N: new chat, like the + button
    ("if ((event.modifiers & Qt.ControlModifier) && event.key === Qt.Key_V) {",
     "if ((event.modifiers & Qt.ControlModifier) && event.key === Qt.Key_N) { if (!view.busy) { view.sys.islandChatMessages = []; view.attachments = []; input.text = \"\"; } event.accepted = true; }\n"
     "                                else if ((event.modifiers & Qt.ControlModifier) && event.key === Qt.Key_V) {"),
    # no "agent event" cards in the chat: Panacea copies every notification
    # mentioning Claude/Codex into the chat tab (Claude desktop's session
    # status updates piled up there and could not be dismissed)
    # live progress, approval cards, logo and the pixel Claude (bridge.py / approve-mcp.py)
    ("    property bool busy: false\n", LIVE_PROPS),
    ('                Text { visible: view.busy; text: view.sys.tr("Думаю…"); color: view.sys.colMuted }\n', LIVE_BLOCK),
    ('        Text { anchors.horizontalCenter: parent.horizontalCenter; text: "✦"; color: view.sys.colFg; font.pixelSize: 28 }\n', MASCOT),
    ("    readonly property var visibleEvents: sys.islandAgentEvents.filter(e =>\n",
     "    readonly property var visibleEvents: [].filter(e =>   " + TAG + "\n"),
    # always the API chat, never the web tabs
    ("    property string service: sys.islandChatService\n",
     "    property string service: \"chat\"   " + TAG + "\n"
     "    Component.onCompleted: {\n"
     "        sys.islandChatService = \"chat\";\n"
     "        view.restoreChat();   // after a shell restart: the conversation, as you left it\n"
     "        // coming back from the island file picker (portal-patch in panacea-config):\n"
     "        // restore the draft and attachments, plus the files just picked\n"
     "        view.takePending();\n"
     "        Qt.callLater(function () { input.forceActiveFocus(); input.cursorPosition = input.length; });   // type right away\n"
     "    }\n"
     "    // ...and \"Ask Claude about this\" (scripts/custom/ask_claude.sh, IPC askAbout) hands over a\n"
     "    // screen region or selected text the same way, also while the chat is already open;\n"
     "    // with sys.chatAskSend it goes out at once (Settings > Claude > Then).\n"
     "    property bool leaving: false\n"
     "    function takePending() {\n"
     "        if (view.leaving) return;\n"
     "        if (sys.pendingChatAttach && sys.pendingChatAttach.length) {\n"
     "            view.attachments = view.attachments.concat(sys.pendingChatAttach); sys.pendingChatAttach = [];\n"
     "        }\n"
     "        if (sys.chatDraft) { input.text = sys.chatDraft; sys.chatDraft = \"\"; input.cursorPosition = input.length; }\n"
     "        if (sys.chatAskSend) { sys.chatAskSend = false; Qt.callLater(view.send); }\n"
     "    }\n"
     "    Connections { target: view.sys; ignoreUnknownSignals: true\n"
     "        function onChatAskRevChanged() { view.takePending(); input.forceActiveFocus(); } }\n"
     "    Component.onDestruction: {\n"
     "        view.leaving = true;\n"
     "        if (sys.chatDraft !== undefined) sys.chatDraft = input.text;\n"
     "        if (sys.pendingChatAttach !== undefined) sys.pendingChatAttach = view.attachments.slice();\n"
     "    }\n"),
    # Enter sends, Shift+Enter = new line (Ctrl+Enter still sends)
    ("else if ((event.modifiers & Qt.ControlModifier) && (event.key === Qt.Key_Return || event.key === Qt.Key_Enter)) { view.send(); event.accepted = true; }",
     "else if ((event.key === Qt.Key_Return || event.key === Qt.Key_Enter) && !(event.modifiers & Qt.ShiftModifier)) { view.send(); event.accepted = true; }"),
    ('text: view.sys.tr("Сообщение…")', 'text: "Message AI…"'),
    ('text: view.sys.tr("Спросите что угодно")', 'text: "Ask anything"'),
    ('text: view.sys.tr("Добавьте адрес API, модель и ключ в настройках лаунчера.")',
     'text: "Enter to send · Shift+Enter for a new line"'),
]


# Second pass, on the patched text: typing while Claude works (queue, or stop it and
# send now), slash commands with a picker (Claude Code's own, from the bridge's
# commands.json, plus /clear and /model handled here), and /command replies shown
# as Markdown (they come back as tables and lists).
POST = [
    (r'''    property bool restoring: false
''', r'''    property bool restoring: false
    // ---- while Claude works: what you send waits in a queue (sent as one message when it
    // finishes), or "Send now" stops the run (the session is kept) and sends it right away
    property var queue: []
    readonly property string ctl: Quickshell.env("HOME") + "/.local/lib/panacea-claude/ctl.py"
    Process { id: ctlProc }
    function interrupt() { if (!view.busy) return; ctlProc.command = ["python3", "-I", view.ctl, "interrupt"]; ctlProc.running = true; }
    function enqueue(t) { var q = view.queue.slice(); q.push(t); view.queue = q; }
    function flushQueue() {
        if (view.busy || !view.queue.length) return;
        var draft = input.text;
        input.text = view.queue.join("\n\n"); view.queue = [];
        view.send();
        input.text = draft;
    }
    Connections { target: view; function onBusyChanged() { if (!view.busy) Qt.callLater(view.flushQueue); } }
    // ---- slash commands
    property var commands: []
    FileView { id: cmdFile; path: view.pcDir + "commands.json"; printErrors: false; watchChanges: true
        onFileChanged: reload()
        onLoaded: { try { var c = JSON.parse(text()); if (Array.isArray(c)) view.commands = c; } catch (e) {} } }
    // only what makes sense in the island, in plain words; Claude Code's own commands
    // show only if this install has them (commands.json from the bridge)
    readonly property var palette: [
        { name: "clear",   description: "Start a new chat",                  argumentHint: "",        local: true },
        { name: "model",   description: "Switch model",                      argumentHint: "opus · sonnet · haiku", local: true },
        { name: "stop",    description: "Stop the AI, keep the conversation", argumentHint: "",       local: true },
        { name: "compact", description: "Summarize the chat to free up room", argumentHint: "" },
        { name: "context", description: "How full the conversation is",      argumentHint: "" },
        { name: "usage",   description: "Your plan usage this week",         argumentHint: "" },
        { name: "recap",   description: "One-line recap of this chat",       argumentHint: "" },
        { name: "deep-research", description: "Research the web, with sources", argumentHint: "topic" } ]
    function localCommand(msg) {
        var m = /^\/(\S+)\s*(.*)$/.exec(msg); if (!m) return false;
        var name = m[1].toLowerCase(), arg = m[2].trim().toLowerCase();
        if (name === "clear" || name === "new" || name === "reset") {
            view.interrupt(); view.queue = []; view.attachments = []; view.sys.islandChatMessages = []; return true;
        }
        if (name === "model" && ["opus", "sonnet", "haiku"].indexOf(arg) >= 0) {
            view.sys.cfg.aiModel = arg; view.sys.saveCfg(); return true;
        }
        if (name === "stop") { view.interrupt(); return true; }
        return false;
    }
    property string pickDismissed: ""
    // the "/word" being typed at the cursor, anywhere in the message (start, or after a space)
    readonly property var pickToken: {
        var before = input.text.slice(0, input.cursorPosition);
        var m = /(^|\s)\/([\w:.-]*)$/.exec(before);
        return m ? { start: before.length - m[2].length - 1, q: m[2].toLowerCase() } : null;
    }
    readonly property string pickQuery: view.pickToken ? view.pickToken.q : "\u0000"
    // every command: the plain-worded ones above first, then all of Claude Code's (skills too)
    readonly property var allCommands: {
        var have = view.commands.map(function (c) { return c.name; });
        var out = view.palette.filter(function (c) { return c.local || have.indexOf(c.name) >= 0; });
        var seen = out.map(function (c) { return c.name; });
        for (var i = 0; i < view.commands.length; i++) {
            var c = view.commands[i];
            if (seen.indexOf(c.name) < 0) { out.push({ name: c.name, description: c.description || "", argumentHint: c.argumentHint || "" }); seen.push(c.name); }
        }
        return out;
    }
    readonly property var picks: {
        if (view.pickQuery === "\u0000" || input.text === view.pickDismissed) return [];
        var q = view.pickQuery;          // names that start with what's typed, then names containing it
        var a = [], b = [];
        for (var i = 0; i < view.allCommands.length; i++) {
            var n = String(view.allCommands[i].name).toLowerCase(), k = n.indexOf(q);
            if (k === 0) a.push(view.allCommands[i]); else if (k > 0) b.push(view.allCommands[i]);
        }
        return a.concat(b).slice(0, 12);
    }
    // a known /command in the middle of a message: moved to the front (Claude Code only runs it
    // there), the rest of the message as what it works on
    function hoistCommand(msg) {
        if (msg.charAt(0) === "/") return msg;
        var names = view.allCommands.map(function (c) { return String(c.name).toLowerCase(); });
        var re = /(^|\s)\/([\w:.-]+)(?=\s|$|[,.;!?])/g, m;
        while ((m = re.exec(msg)) !== null) {
            if (names.indexOf(m[2].toLowerCase()) < 0) continue;
            var rest = (msg.slice(0, m.index) + m[1] + msg.slice(m.index + m[0].length)).replace(/\s{2,}/g, " ").trim();
            return "/" + m[2] + (rest ? " " + rest : "");
        }
        return msg;
    }
    property int pickIndex: 0
    onPicksChanged: pickIndex = 0
    readonly property bool pickerShown: picks.length > 0
    function complete(run) {
        var c = view.picks[view.pickIndex]; if (!c) return;
        var t = view.pickToken; if (!t) return;
        var head = input.text.slice(0, t.start), tail = input.text.slice(input.cursorPosition);
        if (run && !c.argumentHint && !head.trim() && !tail.trim()) { input.text = "/" + c.name; view.send(); return; }
        input.text = head + "/" + c.name + " " + tail.replace(/^\s+/, "");
        input.cursorPosition = head.length + c.name.length + 2;
    }
'''),
    # sending: local commands first; while Claude works, text goes to the queue
    (r'''        if ((!msg && !attachments.length) || busy) return;
''', r'''        if (msg.charAt(0) === "/" && view.localCommand(msg)) { input.text = ""; return; }
        if (msg.charAt(0) !== "/") { var hoisted = view.hoistCommand(msg); if (hoisted !== msg) { input.text = hoisted; msg = hoisted; } }
        if (busy && msg) { view.enqueue(msg); input.text = ""; return; }
        if ((!msg && !attachments.length) || busy) return;
'''),
    # replies to a /command: Markdown
    (r'''                        required property var modelData
                        readonly property bool mine: modelData.role === "user"
''', r'''                        required property var modelData
                        required property int index
                        readonly property bool mine: modelData.role === "user"
                        readonly property bool cmdReply: !mine && index > 0
                            && String((view.sys.islandChatMessages[index - 1] || {}).content || "").charAt(0) === "/"
'''),
    (r'''                                   textFormat: Text.PlainText; font.pixelSize: 13; lineHeight: 1.15 }''',
     r'''                                   textFormat: msgItem.cmdReply ? Text.MarkdownText : Text.PlainText; font.pixelSize: 13; lineHeight: 1.15 }'''),
    # keys: the picker takes Up/Down/Tab/Esc/Enter while it's open
    (r'''else if ((event.key === Qt.Key_Return || event.key === Qt.Key_Enter) && !(event.modifiers & Qt.ShiftModifier)) { view.send(); event.accepted = true; }''',
     r'''else if (view.pickerShown && (event.key === Qt.Key_Down || event.key === Qt.Key_Up)) { view.pickIndex = (view.pickIndex + (event.key === Qt.Key_Down ? 1 : -1) + view.picks.length) % view.picks.length; event.accepted = true; }
                                else if (view.pickerShown && event.key === Qt.Key_Tab) { view.complete(false); event.accepted = true; }
                                else if (view.pickerShown && event.key === Qt.Key_Escape) { view.pickDismissed = input.text; event.accepted = true; }
                                else if ((event.key === Qt.Key_Return || event.key === Qt.Key_Enter) && !(event.modifiers & Qt.ShiftModifier)) { if (view.pickerShown) view.complete(true); else view.send(); event.accepted = true; }'''),
    # the command picker and the queue, just above the message box
    (r'''        Rectangle {
            Layout.fillWidth: true
            Layout.leftMargin: -3; Layout.rightMargin: -3   // 12 px from the island, like the bottom
''', r'''        Rectangle {
            id: picker
            Layout.fillWidth: true
            Layout.leftMargin: -3; Layout.rightMargin: -3
            visible: view.service === "chat" && view.pickerShown
            // concentric: rows are 24 px pills (radius 12), inset by the panel's radius minus 12
            readonly property real inset: Math.max(4, view.boxR - 12)
            Layout.preferredHeight: Math.min(pickList.contentHeight, 3 * 24) + 2 * inset     // 3 rows, like the CLI; arrows scroll
            radius: view.boxR
            color: Qt.tint(view.sys.colBg, Qt.rgba(1, 1, 1, 0.07))      // solid: nothing shows through
            ListView {
                id: pickList
                anchors.fill: parent; anchors.margins: picker.inset; clip: true
                model: view.picks
                currentIndex: view.pickIndex
                highlightMoveDuration: 90; highlightMoveVelocity: -1
                highlightResizeDuration: 0; highlightResizeVelocity: -1
                boundsBehavior: Flickable.StopAtBounds
                highlight: Rectangle { width: pickList.width; height: 24; radius: 12; color: Qt.rgba(1, 1, 1, 0.08) }
                delegate: Item {
                    required property var modelData
                    required property int index
                    width: pickList.width; height: 24
                    Text { id: pickName; x: 10; anchors.verticalCenter: parent.verticalCenter
                           text: "/" + modelData.name; color: view.sys.colFg; font { family: view.sys.fontFam; pixelSize: 11; bold: true } }
                    Text { anchors.left: pickName.right; anchors.leftMargin: 10; anchors.right: parent.right; anchors.rightMargin: 10
                           anchors.verticalCenter: parent.verticalCenter; elide: Text.ElideRight
                           text: modelData.description + (modelData.argumentHint ? "  ·  " + modelData.argumentHint : "")
                           color: view.sys.colMuted; font { pixelSize: 11; family: view.sys.fontBody } }
                    MouseArea {
                        anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                        onEntered: view.pickIndex = index
                        onClicked: { view.pickIndex = index; view.complete(true); input.forceActiveFocus(); }
                    }
                }
            }
        }
        Rectangle {
            Layout.fillWidth: true
            Layout.leftMargin: -3; Layout.rightMargin: -3
            visible: view.service === "chat" && view.queue.length > 0
            Layout.preferredHeight: 48
            radius: view.boxR
            color: view.sys.pk.surface
            RowLayout {
                anchors.fill: parent; anchors.leftMargin: 14; anchors.rightMargin: 7; spacing: 6
                Column {
                    Layout.fillWidth: true; spacing: 2
                    Text { text: view.queue.length === 1 ? "Queued · sends when the AI finishes" : view.queue.length + " queued · sent together when the AI finishes"
                           color: view.sys.colMuted; font { pixelSize: 11; family: view.sys.fontBody } }
                    Text { width: parent.width; elide: Text.ElideRight; maximumLineCount: 1; textFormat: Text.PlainText
                           text: String(view.queue[view.queue.length - 1] || "").replace(/\s*\n\s*/g, " ")
                           color: view.sys.colFg; font { pixelSize: 12; family: view.sys.fontBody } }
                }
                Rectangle {
                    Layout.preferredWidth: 82; Layout.preferredHeight: 32; radius: view.rInner
                    color: nowMa.pressed ? Qt.darker(view.sys.pk.on, 1.12) : view.sys.colFg
                    Text { anchors.centerIn: parent; text: "Send now"; color: view.sys.colBg; font { pixelSize: 12; bold: true; family: view.sys.fontBody } }
                    MouseArea { id: nowMa; anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: view.interrupt() }
                }
                Rectangle {
                    Layout.preferredWidth: 32; Layout.preferredHeight: 32; radius: view.rInner
                    color: dropMa.containsMouse ? view.sys.pk.controlHover : view.sys.pk.control
                    Text { anchors.centerIn: parent; text: "×"; color: view.sys.colMuted; font.pixelSize: 16 }
                    MouseArea { id: dropMa; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: view.queue = [] }
                }
            }
        }
        Rectangle {
            Layout.fillWidth: true
            Layout.leftMargin: -3; Layout.rightMargin: -3   // 12 px from the island, like the bottom
'''),
    # the send button: queues while Claude works; with nothing typed it's a stop button
    (r'''                    readonly property bool ready: !view.busy && (input.text.trim().length || view.attachments.length) > 0
''', r'''                    readonly property bool ready: (input.text.trim().length || (!view.busy && view.attachments.length)) > 0
                    readonly property bool stop: view.busy && !ready
'''),
    (r'''                    color: ready ? view.sys.colFg : Qt.rgba(1, 1, 1, 0.06)
''', r'''                    color: ready ? view.sys.colFg : stop ? (stopMa.containsMouse ? Qt.rgba(1, 1, 1, 0.16) : Qt.rgba(1, 1, 1, 0.1)) : Qt.rgba(1, 1, 1, 0.06)
'''),
    (r'''                    PanaceaClaudeIcon { anchors.centerIn: parent; width: 18; height: 18; kind: "send"
                                        tint: parent.ready ? view.sys.colBg : view.sys.colMuted }
''', r'''                    PanaceaClaudeIcon { anchors.centerIn: parent; width: 18; height: 18; kind: "send"; visible: !parent.stop
                                        tint: parent.ready ? view.sys.colBg : view.sys.colMuted }
                    Rectangle { anchors.centerIn: parent; visible: parent.stop; width: 10; height: 10; radius: 2.5; color: view.sys.colFg }
'''),
    (r'''                    MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; enabled: !view.busy && (input.text.trim().length || view.attachments.length) > 0; onClicked: view.send() }
''', r'''                    MouseArea { id: stopMa; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; enabled: parent.ready || parent.stop
                                onClicked: parent.stop ? view.interrupt() : view.send() }
'''),
    (r'''text: "Enter to send · Shift+Enter for a new line"''', r'''text: "Enter to send · Shift+Enter for a new line · / for commands"'''),
    # Keep focus on: the island has no keyboard focus, and Wayland gives the clipboard only to
    # the focused app, so Qt's paste comes up empty. Text then comes from wl-paste, like images.
    (r'''            else input.paste();
''', r'''            else if (view.sys.keepFocus) pasteText.running = true;
            else input.paste();
'''),
    (r'''    Process {
        id: pasteImage
''', r'''    Process {
        id: pasteText
        command: ["wl-paste", "--no-newline", "--type", "text"]
        stdout: StdioCollector { onStreamFinished: { if (text) { input.remove(input.selectionStart, input.selectionEnd); input.insert(input.cursorPosition, text); } } }
    }
    Process {
        id: pasteImage
'''),
]


# Third pass (v32), the chat's UX: a reply keeps the timeline it showed while Claude worked
# (tools stay as quiet lines that open to what ran and what came back; approved actions as
# compact cards that open too), files show in your bubble and as chips in the message box,
# the queue survives leaving the island, and the view only follows new text while you're
# at the bottom.
UX = [
    ('                        width: parent.width; spacing: 8\n                        // what Claude ran with your approval, and how it went\n                        // older replies kept only their cards; newer ones keep the whole timeline\n                        Repeater { model: msgItem.modelData.timeline || (msgItem.modelData.cards || []).map(function (c) { return Object.assign({ k: "card" }, c); })\n                                   delegate: PanaceaClaudeStep { required property var modelData\n                                       width: msgItem.width; sys: view.sys; boxR: view.boxR; rInner: view.rInner\n                                       kind: String(modelData.k || ""); text: String(modelData.t || ""); cardTitle: String(modelData.title || "")\n                                       cardBody: String(modelData.body || ""); outcome: String(modelData.decision || ""); worked: !!modelData.ok } }\n',
     '                        width: parent.width; spacing: 10\n                        // the reply\'s timeline - remarks, the tools it ran (open one to see what ran and\n                        // what came back), approved actions - exactly as it showed while Claude worked;\n                        // older replies kept only their cards\n                        readonly property var steps: msgItem.modelData.timeline || (msgItem.modelData.cards || []).map(function (c) { return Object.assign({ k: "card" }, c); })\n                        Column {\n                            visible: msgItem.steps.length > 0\n                            width: msgItem.width; spacing: 0\n                            Repeater { model: msgItem.steps\n                                       delegate: PanaceaClaudeStep { required property var modelData; required property int index\n                                           width: msgItem.width; sys: view.sys; boxR: view.boxR; rInner: view.rInner\n                                           prevKind: index > 0 ? String((msgItem.steps[index - 1] || {}).k || "") : ""\n                                           kind: String(modelData.k || ""); text: String(modelData.t || ""); cardTitle: String(modelData.title || "")\n                                           cardBody: String(modelData.body || ""); outcome: String(modelData.decision || ""); worked: !!modelData.ok\n                                           detail: String(modelData.d || ""); output: String(modelData.out || ""); failed: !!modelData.err } }\n                        }\n                        // the files sent with it: pictures as thumbnails, other files by name\n                        Flow {\n                            visible: (msgItem.modelData.files || []).length > 0\n                            width: msgItem.width; spacing: 6\n                            layoutDirection: msgItem.mine ? Qt.RightToLeft : Qt.LeftToRight\n                            Repeater { model: msgItem.modelData.files || []\n                                       delegate: PanaceaClaudeFile { required property var modelData\n                                           sys: view.sys; path: String(modelData); r: view.rInner } }\n                        }\n'),
    ('        RowLayout {\n            visible: view.service === "chat" && view.attachments.length > 0\n            Layout.fillWidth: true\n            Text { Layout.fillWidth: true; text: view.sys.tr("Прикреплено файлов:") + " " + view.attachments.length; color: view.sys.colMuted }\n            Text { text: "×"; color: view.sys.colMuted; font.pixelSize: 18; MouseArea { anchors.fill: parent; anchors.margins: -5; onClicked: view.attachments = [] } }\n        }\n',
     '        // what goes with the next message: thumbnails and file chips, each with its own x\n        Flow {\n            visible: view.service === "chat" && view.attachments.length > 0\n            Layout.fillWidth: true\n            spacing: 6\n            Repeater { model: view.attachments\n                       delegate: PanaceaClaudeFile { required property var modelData; required property int index\n                           sys: view.sys; path: String(modelData); removable: true; r: view.rInner\n                           onRemoved: { var a = view.attachments.slice(); a.splice(index, 1); view.attachments = a; } } }\n        }\n'),
    ('                Column {\n                    visible: view.busy\n                    width: parent.width; spacing: 10\n                    Repeater {\n                        model: timelineModel\n                        delegate: PanaceaClaudeStep {\n                            required property string k; required property string t; required property string title\n                            required property string body; required property string why; required property string decision\n                            required property bool ok; required property string answered\n                            width: parent.width; sys: view.sys; boxR: view.boxR; rInner: view.rInner\n                            kind: k; text: t; cardTitle: title; cardBody: body; reason: why; outcome: decision; worked: ok; answer: answered\n                            animateIn: true\n                            onChosen: c => view.answerApproval(c)\n                        }\n                    }\n                    Row {\n',
     '                Column {\n                    visible: view.busy\n                    width: parent.width; spacing: 0\n                    Repeater {\n                        model: timelineModel\n                        delegate: PanaceaClaudeStep {\n                            required property string k; required property string t; required property string title\n                            required property string body; required property string why; required property string decision\n                            required property bool ok; required property string answered\n                            required property string d; required property string out; required property bool err; required property bool run\n                            required property int index\n                            width: parent.width; sys: view.sys; boxR: view.boxR; rInner: view.rInner\n                            prevKind: index > 0 ? String(timelineModel.get(index - 1).k) : ""\n                            kind: k; text: t; cardTitle: title; cardBody: body; reason: why; outcome: decision; worked: ok; answer: answered\n                            detail: d; output: out; failed: err; running: run\n                            animateIn: true\n                            onChosen: c => view.answerApproval(c)\n                        }\n                    }\n                    Item { width: 1; height: timelineModel.count > 0 ? 14 : 0 }\n                    Row {\n'),
    ('        return { k: String(o.k || ""), t: String(o.t || ""), title: String(o.title || ""), body: String(o.body || ""),\n                 why: String(o.why || ""), decision: String(o.decision || ""), ok: !!o.ok, answered: String(o.answered || "") };',
     '        return { k: String(o.k || ""), t: String(o.t || ""), title: String(o.title || ""), body: String(o.body || ""),\n                 why: String(o.why || ""), decision: String(o.decision || ""), ok: !!o.ok, answered: String(o.answered || ""),\n                 d: String(o.d || ""), out: String(o.out || ""), err: !!o.err, run: o.k === "tool" && o.done === false };'),
    ('        a.push({role:"user", content:msg, at:Date.now()}); sys.islandChatMessages = a;',
     '        a.push({role:"user", content:msg, at:Date.now(), files:attachments.slice()}); sys.islandChatMessages = a;   // the files show in your bubble'),
    ('    property var queue: []\n',
     '    property var queue: []\n    // the queue outlives the page: leave the island and come back, it\'s still there, and it\n    // goes out as soon as Claude is free (also when the reply came in while you were away)\n    FileView { id: queueStore; path: Quickshell.env("HOME") + "/.local/state/panacea-claude/queue.json"\n               blockLoading: true; printErrors: false }\n    property bool queueLoaded: false\n    function restoreQueue() {\n        try { var q = JSON.parse(queueStore.text()); if (Array.isArray(q)) view.queue = q.map(String); } catch (e) {}\n        view.queueLoaded = true;\n    }\n    onQueueChanged: if (view.queueLoaded) queueStore.setText(JSON.stringify(view.queue))\n    Timer { interval: 600; repeat: true; running: view.queue.length > 0 && !view.busy\n            onTriggered: if (!view.awaiting() && !view.ownReq) view.flushQueue() }\n'),
    ('        if (view.busy || !view.queue.length) return;',
     '        if (view.busy || view.awaiting() || !view.queue.length) return;'),
    ('        view.restoreChat();   // after a shell restart: the conversation, as you left it\n',
     "        view.restoreChat();   // after a shell restart: the conversation, as you left it\n        view.restoreQueue();  // and what you'd queued\n"),
    ('            onContentHeightChanged: if (contentItem) contentItem.contentY = Math.max(0, contentHeight - availableHeight)\n',
     "            // follows the conversation down while you're at the bottom; scrolled up to read (or\n            // opening a step further up), it stays where you are\n            property real lastH: 0\n            onContentHeightChanged: {\n                if (contentItem && contentItem.contentY >= lastH - availableHeight - 40)\n                    contentItem.contentY = Math.max(0, contentHeight - availableHeight);\n                lastH = contentHeight;\n            }\n"),
    ('                    onClicked: { view.sys.islandChatMessages = []; view.attachments = []; }',
     '                    onClicked: { view.sys.islandChatMessages = []; view.attachments = []; view.queue = []; }'),
    ('{ if (!view.busy) { view.sys.islandChatMessages = []; view.attachments = []; input.text = ""; } event.accepted = true; }',
     '{ if (!view.busy) { view.sys.islandChatMessages = []; view.attachments = []; view.queue = []; input.text = ""; } event.accepted = true; }'),
]

# v33: the page opens without a stutter (a window on the last messages, in a ListModel that
# grows a row at a time), only the new message goes to the bridge (it keeps one session),
# and replies read well: lists, colour for code, one click to copy, a copy button per message.
UX2 = [
    ("""    Connections { target: view.sys
        function onIslandChatMessagesChanged() { if (!view.restoring) chatStore.setText(JSON.stringify(view.sys.islandChatMessages)); } }
""", """    Connections { target: view.sys
        function onIslandChatMessagesChanged() {
            // auto-clear (v37): once a reply lands and the chat holds more than 8 messages, only
            // the last exchange stays on screen - a long chat made the page stutter. Claude keeps
            // its session, notebook and journal; this only trims the view.
            var m = view.sys.islandChatMessages;
            if (!view.restoring && m.length > 8 && m[m.length - 1].role === "assistant") {
                view.sys.islandChatMessages = m.slice(-2);
                return;
            }
            if (!view.restoring) chatStore.setText(JSON.stringify(m.slice(-400)));
            view.syncMsgs();
        } }
    // """ + TAG + """: the conversation on screen is a window on its last messages, kept in a
    // ListModel: a new message adds one row instead of rebuilding every message (that rebuild,
    // and building the whole history when the page opened, was the stutter). The newest few
    // show at once, the rest of the first page a few rows per frame; older ones come in pages
    // from "Show earlier". Clearing the chat only clears this view: Claude keeps its session,
    // its notebook and its journal (bridge.py).
    ListModel { id: msgModel }
    readonly property int pageSize: 16
    property int shownFrom: 0
    property int fillTo: 0
    property int syncedLen: 0
    property string syncedLast: ""
    property real holdDist: -1          // while older rows come in above: keep the view where it is
    function msgRow(i) { return { j: JSON.stringify(view.sys.islandChatMessages[i]), n: i }; }
    function rebuildMsgs() {
        var m = view.sys.islandChatMessages;
        fillTimer.stop(); msgModel.clear();
        var first = Math.max(0, m.length - 4);
        for (var i = first; i < m.length; i++) msgModel.append(view.msgRow(i));
        view.shownFrom = first;
        view.syncedLen = m.length; view.syncedLast = m.length ? JSON.stringify(m[m.length - 1]) : "";
        view.fillTo = Math.max(0, m.length - view.pageSize);
        if (view.shownFrom > view.fillTo) fillTimer.start();
    }
    Timer { id: fillTimer; interval: 16; repeat: true
        onTriggered: { if (view.shownFrom <= view.fillTo) { stop(); return; } view.prependMsgs(Math.max(view.fillTo, view.shownFrom - 3)); } }
    function prependMsgs(from) {
        if (view.holdDist < 0 && scroll.contentItem) view.holdDist = scroll.contentHeight - scroll.contentItem.contentY;
        holdTimer.restart();
        for (var i = view.shownFrom - 1; i >= from; i--) msgModel.insert(0, view.msgRow(i));
        view.shownFrom = from;
    }
    Timer { id: holdTimer; interval: 200; onTriggered: view.holdDist = -1 }
    function showEarlier() { view.fillTo = Math.max(0, view.shownFrom - view.pageSize); fillTimer.start(); }
    function syncMsgs() {
        var m = view.sys.islandChatMessages;
        if (view.syncedLen > 0 && m.length > view.syncedLen && JSON.stringify(m[view.syncedLen - 1]) === view.syncedLast) {
            for (var i = view.syncedLen; i < m.length; i++) msgModel.append(view.msgRow(i));
        } else if (m.length !== view.syncedLen || (m.length && JSON.stringify(m[m.length - 1]) !== view.syncedLast)) {
            view.rebuildMsgs(); return;
        }
        view.syncedLen = m.length; view.syncedLast = m.length ? JSON.stringify(m[m.length - 1]) : "";
    }
"""),
    ("""        view.restoreQueue();  // and what you'd queued
""", """        view.restoreQueue();  // and what you'd queued
        if (!view.syncedLen) view.rebuildMsgs();   // """ + TAG + """: the page's window on the chat
"""),
    # v58: the draft (text + attachments) survives shell reloads and restarts: draft.json
    ("""    property bool leaving: false
""", """    property bool leaving: false
    // """ + TAG + """: what you're writing outlives the shell (reload, restart, crash)
    FileView { id: draftStore; path: Quickshell.env("HOME") + "/.local/state/panacea-claude/draft.json"
               blockLoading: true; printErrors: false }
    property bool draftLoaded: false
    function restoreDraft() {
        try {
            var d = JSON.parse(draftStore.text());
            if (d && typeof d.text === "string" && d.text && !input.text) { input.text = d.text; input.cursorPosition = input.length; }
            if (d && Array.isArray(d.attachments) && d.attachments.length && !view.attachments.length) view.attachments = d.attachments;
        } catch (e) {}
        view.draftLoaded = true;
    }
    function saveDraft() {
        if (!view.draftLoaded) return;
        draftStore.setText(JSON.stringify({ text: input.text, attachments: view.attachments }));
    }
    Timer { id: draftT; interval: 300; onTriggered: view.saveDraft() }
    Connections { target: input; function onTextChanged() { draftT.restart(); } }
    onAttachmentsChanged: draftT.restart()
"""),
    ("""        view.takePending();
        Qt.callLater(function () { input.forceActiveFocus();""", """        view.restoreDraft();   // """ + TAG + """
        view.takePending();
        Qt.callLater(function () { input.forceActiveFocus();"""),
    ("""        view.leaving = true;
""", """        view.leaving = true;
        view.saveDraft();   // """ + TAG + """
"""),
    ("""                Repeater {
                    model: view.sys.islandChatMessages
                    delegate: Column {
                        id: msgItem
                        required property var modelData
                        required property int index
                        readonly property bool mine: modelData.role === "user"
                        readonly property bool cmdReply: !mine && index > 0
                            && String((view.sys.islandChatMessages[index - 1] || {}).content || "").charAt(0) === "/"
""", """                // """ + TAG + """: older messages, a page at a time
                Item {
                    visible: view.shownFrom > 0
                    width: parent.width; height: 30
                    Rectangle {
                        anchors.centerIn: parent
                        width: earlierText.implicitWidth + 26; height: 28; radius: 14
                        color: earlierMa.containsMouse ? view.sys.pk.surfaceHover : view.sys.pk.surface
                        Behavior on color { ColorAnimation { duration: 120 } }
                        Text { id: earlierText; anchors.centerIn: parent
                               text: "Show earlier · " + view.shownFrom
                               color: earlierMa.containsMouse ? view.sys.colFg : view.sys.colMuted
                               font { pixelSize: 11; bold: true; family: view.sys.fontBody } }
                        MouseArea { id: earlierMa; anchors.fill: parent; hoverEnabled: true
                                    cursorShape: Qt.PointingHandCursor; onClicked: view.showEarlier() }
                    }
                }
                Repeater {
                    model: msgModel
                    delegate: Column {
                        id: msgItem
                        required property string j
                        required property int n
                        readonly property var modelData: JSON.parse(j)
                        readonly property bool mine: modelData.role === "user"
"""),
    ("""                        // yours: a bubble on the right; Claude's: plain text across the width
                        Rectangle {
                            visible: String(msgItem.modelData.content || "").length > 0
                            anchors.right: msgItem.mine ? parent.right : undefined
                            width: msgItem.mine ? message.width + 28 : parent.width
                            height: message.implicitHeight + (msgItem.mine ? 20 : 0)
                            radius: view.boxR
                            color: msgItem.mine ? Qt.rgba(1, 1, 1, 0.1) : "transparent"
                            Text { id: message
                                   x: msgItem.mine ? 14 : 0; y: msgItem.mine ? 10 : 0
                                   width: msgItem.mine ? Math.min(implicitWidth, msgItem.width * 0.78 - 28) : parent.width
                                   text: msgItem.modelData.content; color: view.sys.colFg; wrapMode: Text.Wrap
                                   textFormat: msgItem.cmdReply ? Text.MarkdownText : Text.PlainText; font.pixelSize: 13; lineHeight: 1.15 }
                        }
""", """                        // yours: a bubble on the right; Claude's: formatted text across the width (lists,
                        // code in colour - a click copies it). Hover either for a copy button.
                        Item {
                            id: msgBody
                            readonly property string content: String(msgItem.modelData.content || "")
                            property bool copied: false
                            visible: content.length > 0
                            width: parent.width
                            height: msgItem.mine ? bubble.height : reply.height + 26
                            HoverHandler { id: msgHover }
                            Rectangle {
                                id: bubble
                                visible: msgItem.mine
                                anchors.right: parent.right
                                width: message.width + 28; height: message.implicitHeight + 20
                                radius: view.boxR
                                color: view.sys.pk.bubble
                                Text { id: message; x: 14; y: 10
                                       width: Math.min(implicitWidth, msgItem.width * 0.78 - 28)
                                       text: msgItem.mine ? msgBody.content : ""; color: view.sys.colFg; wrapMode: Text.Wrap
                                       textFormat: Text.PlainText; font.pixelSize: 13; lineHeight: 1.15 }
                            }
                            PanaceaClaudeText {
                                id: reply
                                visible: !msgItem.mine
                                width: parent.width
                                sys: view.sys; r: view.rInner
                                text: msgItem.mine ? "" : msgBody.content
                            }
                            Rectangle {
                                id: copyBtn
                                width: copyRow.implicitWidth + 16; height: 22; radius: 11
                                x: msgItem.mine ? bubble.x - width - 6 : -4
                                y: msgItem.mine ? (bubble.height - height) / 2 : reply.height + 4
                                color: copyMa.containsMouse ? view.sys.pk.hover : "transparent"
                                opacity: msgHover.hovered || msgBody.copied ? 1 : 0
                                visible: opacity > 0
                                Behavior on opacity { NumberAnimation { duration: 140 } }
                                Row {
                                    id: copyRow; anchors.centerIn: parent; spacing: 5
                                    PkIcon { anchors.verticalCenter: parent.verticalCenter
                                             sys: view.sys; name: msgBody.copied ? "check" : "copy"; size: 13
                                             color: copyMa.containsMouse || msgBody.copied ? view.sys.colFg : view.sys.colMuted }
                                    Text { anchors.verticalCenter: parent.verticalCenter
                                           text: msgBody.copied ? "Copied" : "Copy"
                                           color: copyMa.containsMouse || msgBody.copied ? view.sys.colFg : view.sys.colMuted
                                           font { pixelSize: 11; family: view.sys.fontBody } }
                                }
                                Timer { id: copiedTimer; interval: 1400; onTriggered: msgBody.copied = false }
                                MouseArea { id: copyMa; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                                            onClicked: { view.sys.copyText(msgBody.content); msgBody.copied = true; copiedTimer.restart(); } }
                            }
                        }
"""),
    ("""        payload = JSON.stringify({messages:a, files:attachments});
""", """        // """ + TAG + """: only the new message: the bridge keeps the conversation in its session
        payload = JSON.stringify({messages:[{role:"user", content:msg, at:a[a.length - 1].at}], files:attachments});
"""),
    ("""            onContentHeightChanged: {
                if (contentItem && contentItem.contentY >= lastH - availableHeight - 40)
""", """            onContentHeightChanged: {
                // """ + TAG + """: older rows coming in above keep what you're looking at in place
                if (view.holdDist >= 0 && contentItem) { contentItem.contentY = Math.max(0, contentHeight - view.holdDist); lastH = contentHeight; return; }
                if (contentItem && contentItem.contentY >= lastH - availableHeight - 40)
"""),
]


# v39: dictation in the chat box, ChatGPT-style. The mic (or holding Right Ctrl while the chat is
# open) records through scripts/custom/vox.sh; while it listens the box becomes the voice wave
# (PkVoiceWave), with x (drop) on the left and a white check (done) on the right. The text
# arrives through the shell's voxChatTextArrived and goes in at the cursor.
UX3 = [
    ('    property var attachments: []\n',
     '    property var attachments: []\n'
     '    readonly property bool voxHere: view.sys.voxTo === "chat" && view.sys.voxState !== ""   // v39: dictating into this box\n'
     '    Connections {\n'
     '        target: view.sys\n'
     '        function onVoxChatTextArrived(text) {\n'
     '            var pos = input.cursorPosition, pre = input.text.slice(0, pos);\n'
     '            input.insert(pos, (pre.length && !/\\s$/.test(pre) ? " " : "") + text);\n'
     '            input.forceActiveFocus();\n'
     '        }\n'
     '    }\n'),
    ('                Item {\n                    Layout.fillWidth: true; Layout.fillHeight: true\n                    Flickable {\n                        id: inputScroll; anchors.fill: parent; clip: true\n',
     '                Item {\n                    Layout.fillWidth: true; Layout.fillHeight: true\n'
     '                    PkVoiceWave {   // v39\n'
     '                        sys: view.sys; anchors.fill: parent; anchors.topMargin: 9; anchors.bottomMargin: 9\n'
     '                        visible: view.voxHere\n'
     '                        listening: view.voxHere && view.sys.voxState === "listening"\n'
     '                        busy: view.voxHere && view.sys.voxState === "transcribing"\n'
     '                    }\n'
     '                    Flickable {\n                        id: inputScroll; anchors.fill: parent; clip: true\n'
     '                        visible: !view.voxHere\n'),
    ('                Rectangle {\n                    Layout.preferredWidth: 36; Layout.preferredHeight: 36; radius: view.rInner\n                    color: attachMouse.containsMouse',
     '                Rectangle {   // v39: drop the dictation\n'
     '                    visible: view.voxHere\n'
     '                    Layout.preferredWidth: 36; Layout.preferredHeight: 36; radius: view.rInner\n'
     '                    color: voxDropMa.containsMouse ? view.sys.pk.hover : "transparent"\n'
     '                    Behavior on color { ColorAnimation { duration: view.sys.pk.dFast } }\n'
     '                    PkIcon { sys: view.sys; anchors.centerIn: parent; size: 18; name: "x"\n'
     '                             color: voxDropMa.containsMouse ? view.sys.pk.fg : view.sys.pk.muted }\n'
     '                    MouseArea { id: voxDropMa; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor\n'
     '                                onClicked: view.sys.voxRun("cancel", "") }\n'
     '                }\n'
     '                Rectangle {\n                    visible: !view.voxHere\n                    Layout.preferredWidth: 36; Layout.preferredHeight: 36; radius: view.rInner\n                    color: attachMouse.containsMouse'),
    ('                Rectangle {\n                    readonly property bool ready:',
     '                Rectangle {   // v39: the mic; while it listens, a white check that ends it\n'
     '                    readonly property bool rec: view.voxHere && view.sys.voxState === "listening"\n'
     '                    readonly property bool wait: view.voxHere && view.sys.voxState === "transcribing"\n'
     '                    Layout.preferredWidth: 36; Layout.preferredHeight: 36; radius: view.rInner\n'
     '                    color: rec ? (micMa.containsMouse ? Qt.darker(view.sys.pk.on, 1.08) : view.sys.pk.on)\n'
     '                               : (micMa.containsMouse ? view.sys.pk.hover : "transparent")\n'
     '                    Behavior on color { ColorAnimation { duration: view.sys.pk.dFast } }\n'
     '                    PkIcon { sys: view.sys; anchors.centerIn: parent; size: 18\n'
     '                             name: parent.rec || parent.wait ? "check" : "microphone"   // Bold: Fill\'s check is a check-square\n'
     '                             color: parent.rec ? view.sys.pk.onInk : micMa.containsMouse ? view.sys.pk.fg : view.sys.pk.muted\n'
     '                             opacity: parent.wait ? 0.45 : 1 }\n'
     '                    MouseArea { id: micMa; anchors.fill: parent; hoverEnabled: true; enabled: !parent.wait\n'
     '                                cursorShape: Qt.PointingHandCursor; onClicked: view.sys.voxRun("toggle", "chat") }\n'
     '                }\n'
     '                Rectangle {\n                    visible: !view.voxHere\n                    readonly property bool ready:'),
]


# v41: opening the Claude tab never builds messages while the island is still opening (that was
# the stutter): the page comes up empty with a skeleton in the conversation's place, and once
# the island has settled (the Motion tab's duration + a frame or two) the newest two messages
# appear, the rest two per frame.
UX4 = [
    ('    ListModel { id: msgModel }\n',
     '    ListModel { id: msgModel }\n'
     '    property bool settled: false   // v41: the island has finished opening; messages may be built\n'
     '    Timer { id: settleTimer; interval: Math.max(140, (view.sys.animMs || 300) + 90)\n'
     '            onTriggered: { view.settled = true; view.rebuildMsgs(); } }\n'),
    ('        if (!view.syncedLen) view.rebuildMsgs();   // ' + TAG + ': the page\'s window on the chat\n',
     '        settleTimer.start();   // ' + TAG + ': the messages come once the island has opened (skeleton until then)\n'),
    ('    function syncMsgs() {\n        var m = view.sys.islandChatMessages;\n',
     '    function syncMsgs() {\n        if (!view.settled) return;   // v41: settleTimer builds them\n        var m = view.sys.islandChatMessages;\n'),
    ('        var first = Math.max(0, m.length - 4);\n',
     '        var first = Math.max(0, m.length - 2);   // v41: two at once, the rest two per frame\n'),
    ('view.prependMsgs(Math.max(view.fillTo, view.shownFrom - 3)); } }',
     'view.prependMsgs(Math.max(view.fillTo, view.shownFrom - 2)); } }'),
    ('                // ' + TAG + ': older messages, a page at a time\n',
     '                // v41: the skeleton while the island opens: your bubble, a reply\'s lines, twice; it pulses\n'
     '                Column {\n'
     '                    visible: !view.settled && view.sys.islandChatMessages.length > 0\n'
     '                    width: parent.width; spacing: 14\n'
     '                    SequentialAnimation on opacity { running: parent.visible; loops: Animation.Infinite\n'
     '                        NumberAnimation { from: 1; to: 0.5; duration: 650; easing.type: Easing.InOutSine }\n'
     '                        NumberAnimation { from: 0.5; to: 1; duration: 650; easing.type: Easing.InOutSine } }\n'
     '                    Repeater {\n'
     '                        model: 2\n'
     '                        delegate: Column {\n'
     '                            width: parent.width; spacing: 9\n'
     '                            Rectangle { anchors.right: parent.right; width: parent.width * 0.42; height: 38; radius: view.boxR; color: view.sys.pk.surface }\n'
     '                            Rectangle { width: parent.width * 0.92; height: 11; radius: 5.5; color: view.sys.pk.surface }\n'
     '                            Rectangle { width: parent.width * 0.78; height: 11; radius: 5.5; color: view.sys.pk.surface }\n'
     '                            Rectangle { width: parent.width * 0.55; height: 11; radius: 5.5; color: view.sys.pk.surface }\n'
     '                        }\n'
     '                    }\n'
     '                }\n'
     '                // ' + TAG + ': older messages, a page at a time\n'),
]


# ==== v60: corners and insets (panacea-island ui/DESIGN.md, "Corners and insets") ====
# The shell now gives every page one inset (pk.inset, 12) on the sides and the bottom, so the chat's
# own -3 / -8 compensations go (they pulled the boxes out to 12 from the old 15 / 20). Radii come
# from the kit: surfaces (composer, bubbles, cards, picker, shelf) rSurface = 26 - 12 = 14, controls
# 6 px inside them rControl = 8; the model menu is a 14 surface with its rows at 6 px, r 8.
# (old, new, count): count = how many times the anchor must occur (all are replaced)
UX8 = [
    ("        // the island gives a page 20 px below it but 15 px at the sides; the message\n"
     "        // box sits 15 px from the bottom too, so its corners run parallel to the island's\n"
     "        anchors.bottomMargin: -8\n",
     "        // the island gives the page one inset (pk.inset, 12) on the sides and the bottom: the boxes\n"
     "        // sit right on it, so their corners (rSurface) run parallel to the island's\n", 1),
    ("            Layout.leftMargin: -3; Layout.rightMargin: -3   // 12 px from the island, like the bottom\n",
     "            // 12 px from the island (the page's inset), like the bottom\n", 1),
    ("            Layout.leftMargin: -3; Layout.rightMargin: -3\n", "", 3),
    ("    readonly property real boxR: Math.max(14, islandR - 6)\n    readonly property real rInner: Math.max(8, boxR - 6)\n",
     "    readonly property real boxR: sys.pk.rSurface     // " + TAG + ": a surface one inset inside the island (14)\n"
     "    readonly property real rInner: sys.pk.rControl   // a control 6 px inside it: rNested(14) = 8\n", 1),
    ("        width: 220; height: menuCol.implicitHeight + 12\n        radius: view.rInner\n",
     "        width: 220; height: menuCol.implicitHeight + 12\n        radius: view.boxR\n", 1),
    ("width: menuCol.width; height: 40; radius: Math.max(6, view.rInner - 6)\n",
     "width: menuCol.width; height: 40; radius: view.rInner\n", 1),
    ("width: parent.width; height: eventText.implicitHeight + 20; radius: 12\n",
     "width: parent.width; height: eventText.implicitHeight + 20; radius: view.boxR\n", 1),
]
# ==== v60 (end) ====


# ==== v61: G2 corners for the chat's surfaces (PkSquircle: the clothoid corner, ui/DESIGN.md) ====
# The composer, the bubbles, the /command card, the queue box, the model menu, the picker, the
# shelf and the approval card draw the kit's G2 corner instead of a circular one. Buttons in the
# queue box are pills (h / 2); a box nested in the approval card is rControl (8). Tool cards keep
# Rectangle: they grow and shrink every frame inside the list (DESIGN.md: plain there).
UX9 = [
    ("        Rectangle {\n            id: composer\n", "        PkSquircle {   // " + TAG + ": G2\n            id: composer\n", 1),
    ("                            Rectangle {\n                                id: bubble\n", "                            PkSquircle {\n                                id: bubble\n", 1),
    ("                            Rectangle {   // v49: a /command's reply: a card, the command as its caption\n",
     "                            PkSquircle {   // v49: a /command's reply: a card, the command as its caption (v61: G2)\n", 1),
    ("        Rectangle {\n            Layout.fillWidth: true\n            visible: view.service === \"chat\" && view.queue.length > 0\n",
     "        PkSquircle {\n            Layout.fillWidth: true\n            visible: view.service === \"chat\" && view.queue.length > 0\n", 1),
    ("Layout.preferredWidth: 82; Layout.preferredHeight: 32; radius: view.rInner\n", "Layout.preferredWidth: 82; Layout.preferredHeight: 32; radius: height / 2\n", 1),
    ("Layout.preferredWidth: 32; Layout.preferredHeight: 32; radius: view.rInner\n", "Layout.preferredWidth: 32; Layout.preferredHeight: 32; radius: height / 2\n", 1),
    ("    Rectangle {\n        id: modelMenuBox\n", "    PkSquircle {\n        id: modelMenuBox\n", 1),
    # the skeleton bubble: G2 too (the toolbar buttons are circles by now)
    ("                            Rectangle { anchors.right: parent.right; width: parent.width * 0.42; height: 38; radius: view.boxR;", "                            PkSquircle { anchors.right: parent.right; width: parent.width * 0.42; height: 38; radius: view.boxR;", 1),
]
# the helper types' text (written as files): (dict, name, old, new, count)
V61_HELPERS = [
    ("V49", "PanaceaClaudePicker.qml", "\nRectangle {\n", "\nPkSquircle {   // v61: G2\n", 1),
    ("V49", "PanaceaClaudePicker.qml", "                    anchors.fill: parent; radius: 14\n", "                    anchors.fill: parent; radius: pk.t.rControl   // v61: a row 6 px inside the picker\n", 1),
    ("V49", "PanaceaClaudePicker.qml", "                    width: richList.width; height: 30; radius: 15\n", "                    width: richList.width; height: 30; radius: pk.t.rControl\n", 1),
    ("V49", "PanaceaClaudeShelf.qml", "\nRectangle {\n    id: sf\n", "\nPkSquircle {   // v61: G2\n    id: sf\n", 1),
    ("V49", "PanaceaClaudeBlock.qml", "        Rectangle {\n            id: bubble\n", "        PkSquircle {\n            id: bubble\n", 1),
    ("EXTRA", "PanaceaClaudeStep.qml", "            Rectangle {\n                id: youBubble\n", "            PkSquircle {\n                id: youBubble\n", 1),
    ("EXTRA", "PanaceaClaudeFile.qml", "        Rectangle { id: imgMask; anchors.fill: parent; radius: f.r;", "        PkSquircle { id: imgMask; anchors.fill: parent; radius: f.r; color: \"#ffffff\";", 1),
    ("EXTRA", "PanaceaClaudeFile.qml", "        Rectangle {   // until it loads (or if it can't)\n            anchors.fill: parent; radius: f.r;", "        PkSquircle {   // until it loads (or if it can't)\n            anchors.fill: parent; radius: f.r;", 1),
    ("EXTRA", "PanaceaClaudeStep.qml", "    Rectangle {\n        id: ask\n", "    PkSquircle {   // v61: G2\n        id: ask\n", 1),
    ("EXTRA", "PanaceaClaudeStep.qml", "(apMore.visible ? apMore.height + 2 : 0); radius: st.t.rSmall + 2\n", "(apMore.visible ? apMore.height + 2 : 0); radius: st.t.concentric(st.t.rSurface, 14)   // inside the card at its 14 padding\n", 1),
]
def apply_v61_helpers():
    for d, name, old, new, n in V61_HELPERS:
        tbl = V49_EXTRA if d == "V49" else EXTRA
        if tbl[name].count(old) != n:
            print(f"chat-patch: v61 helper anchor not found in {name}: {old[:50]!r} - untouched", file=sys.stderr)
            return False
        tbl[name] = tbl[name].replace(old, new)
    return True
# ==== v61 (end) ====


# ==== v62: the composer's toolbar (round 2 composer.png, panacea-island ui/DESIGN.md) ====
# The model is plain text "Opus ⌄" with a hover veil (no grey pill inside the grey box); its menu is
# the kit's pop-up (PkMenuSelect look: raised, a check in a lead column, the current model lying on
# the button). Every toolbar glyph is a Fluent icon at 18 px in a 32 px hit area: outline in soft ink
# at rest, filled / thickened and white on hover. The white send circle is the only filled control.
# Look only: the toolbar's behaviour, the model logic and the menu's state (view.modelMenu) stay.
TB_BTN = "                    Layout.preferredWidth: 32; Layout.preferredHeight: 32; radius: 16   " + TAG + ": 18 px glyph, 32 px hit area\n"
UX10 = [
    # dictation's x
    ("""                    Layout.preferredWidth: 34; Layout.preferredHeight: 34; radius: 17
                    color: voxDropMa.containsMouse ? view.sys.pk.hover : "transparent"
                    Behavior on color { ColorAnimation { duration: view.sys.pk.dFast } }
                    PkIcon { sys: view.sys; anchors.centerIn: parent; size: 18; name: "x"
                             color: voxDropMa.containsMouse ? view.sys.pk.fg : view.sys.pk.muted }
""", TB_BTN + """                    color: voxDropMa.containsMouse ? view.sys.pk.hover : "transparent"
                    Behavior on color { ColorAnimation { duration: view.sys.pk.dFast } }
                    PkIcon { sys: view.sys; anchors.centerIn: parent; size: 18; name: "x"; active: voxDropMa.containsMouse
                             color: voxDropMa.containsMouse ? view.sys.pk.fg : view.sys.pk.soft }
""", 1),
    # files (+)
    ("""                    Layout.preferredWidth: 34; Layout.preferredHeight: 34; radius: 17
                    color: attachMouse.containsMouse ? view.sys.pk.hover : "transparent"
                    Behavior on color { ColorAnimation { duration: 150 } }
                    PanaceaClaudeIcon { anchors.centerIn: parent; width: 18; height: 18; kind: "attach"
                                        tint: attachMouse.containsMouse ? view.sys.colFg : view.sys.colMuted }
""", TB_BTN + """                    color: attachMouse.containsMouse ? view.sys.pk.hover : "transparent"
                    Behavior on color { ColorAnimation { duration: 150 } }
                    PkIcon { sys: view.sys; anchors.centerIn: parent; size: 18; name: "plus"; active: attachMouse.containsMouse
                             color: attachMouse.containsMouse ? view.sys.pk.fg : view.sys.pk.soft }
""", 1),
    # the model: plain text + chevron, a veil on hover / while the menu is open
    ("""                Rectangle {   // the model: a pill, a click opens the menu above it
                    id: modelPill
                    visible: !view.voxHere   // v55
                    Layout.preferredWidth: modelRow.implicitWidth + 22; Layout.preferredHeight: 28; radius: 14
                    color: view.modelMenu ? view.sys.pk.selected : modelMa.containsMouse ? view.sys.pk.surface : view.sys.pk.surfaceLow
                    Behavior on color { ColorAnimation { duration: view.sys.pk.dFast } }
                    Row {
                        id: modelRow; anchors.centerIn: parent; spacing: 5
                        Text { anchors.verticalCenter: parent.verticalCenter; text: view.modelName
                               color: modelMa.containsMouse || view.modelMenu ? view.sys.colFg : view.sys.pk.soft
                               font { family: view.sys.fontBody; pixelSize: 12; bold: true } }
                        PkIcon { anchors.verticalCenter: parent.verticalCenter; sys: view.sys; name: view.modelMenu ? "caret-up" : "caret-down"; size: 11
                                 color: view.sys.pk.muted }
                    }
""", """                Rectangle {   // the model: plain text "Opus ⌄", no pill in the box (""" + TAG[3:] + """), a click opens the menu over it
                    id: modelPill
                    visible: !view.voxHere   // v55
                    Layout.preferredWidth: modelRow.implicitWidth + 16; Layout.preferredHeight: 30; radius: view.sys.pk.rControl
                    color: view.modelMenu ? view.sys.pk.selected : modelMa.pressed ? view.sys.pk.pressed : modelMa.containsMouse ? view.sys.pk.hover : "transparent"
                    Behavior on color { ColorAnimation { duration: view.sys.pk.dFast } }
                    Row {
                        id: modelRow; anchors.centerIn: parent; spacing: 4
                        Text { anchors.verticalCenter: parent.verticalCenter; text: view.modelName
                               color: modelMa.containsMouse || view.modelMenu ? view.sys.colFg : view.sys.pk.soft
                               font { family: view.sys.fontBody; pixelSize: 12; bold: true } }
                        PkIcon { anchors.verticalCenter: parent.verticalCenter; sys: view.sys; name: "caret-down"; size: 12
                                 active: modelMa.containsMouse || view.modelMenu
                                 color: modelMa.containsMouse || view.modelMenu ? view.sys.pk.soft : view.sys.pk.muted }
                    }
""", 1),
    # the pictures (count)
    ("""                    Layout.preferredWidth: imgRow.implicitWidth + 18; Layout.preferredHeight: 28; radius: 14
                    color: view.shelfOpen ? view.sys.pk.selected : imgMa.containsMouse ? view.sys.pk.hover : "transparent"
                    Behavior on color { ColorAnimation { duration: view.sys.pk.dFast } }
                    Row {
                        id: imgRow; anchors.centerIn: parent; spacing: 5
                        PkIcon { anchors.verticalCenter: parent.verticalCenter; sys: view.sys; name: "images"; size: 15
                                 color: view.shelfOpen || imgMa.containsMouse ? view.sys.colFg : view.sys.pk.muted }
""", """                    Layout.preferredWidth: imgRow.implicitWidth + 14; Layout.preferredHeight: 32; radius: 16
                    color: view.shelfOpen ? view.sys.pk.selected : imgMa.containsMouse ? view.sys.pk.hover : "transparent"
                    Behavior on color { ColorAnimation { duration: view.sys.pk.dFast } }
                    Row {
                        id: imgRow; anchors.centerIn: parent; spacing: 5
                        PkIcon { anchors.verticalCenter: parent.verticalCenter; sys: view.sys; name: "images"; size: 18
                                 active: view.shelfOpen || imgMa.containsMouse
                                 color: view.shelfOpen || imgMa.containsMouse ? view.sys.colFg : view.sys.pk.soft }
""", 1),
    # a new chat
    ("""                    Layout.preferredWidth: 34; Layout.preferredHeight: 34; radius: 17
                    color: newMouse.containsMouse && !view.busy ? view.sys.pk.hover : "transparent"
                    opacity: view.busy ? 0.35 : 1
                    Behavior on color { ColorAnimation { duration: 150 } }
                    PkIcon { sys: view.sys; anchors.centerIn: parent; name: "note-pencil"; size: 18
                             color: newMouse.containsMouse ? view.sys.colFg : view.sys.colMuted }
""", TB_BTN + """                    color: newMouse.containsMouse && !view.busy ? view.sys.pk.hover : "transparent"
                    opacity: view.busy ? 0.35 : 1
                    Behavior on color { ColorAnimation { duration: 150 } }
                    PkIcon { sys: view.sys; anchors.centerIn: parent; name: "note-pencil"; size: 18; active: newMouse.containsMouse
                             color: newMouse.containsMouse ? view.sys.colFg : view.sys.pk.soft }
""", 1),
    # the mic
    ("""                    Layout.preferredWidth: 34; Layout.preferredHeight: 34; radius: 17
                    color: rec ? (micMa.containsMouse ? Qt.darker(view.sys.pk.on, 1.08) : view.sys.pk.on)
                               : (micMa.containsMouse ? view.sys.pk.hover : "transparent")
                    Behavior on color { ColorAnimation { duration: view.sys.pk.dFast } }
                    PkIcon { sys: view.sys; anchors.centerIn: parent; size: 18
                             name: parent.rec || parent.wait ? "check" : "microphone"   // Bold: Fill's check is a check-square
                             color: parent.rec ? view.sys.pk.onInk : micMa.containsMouse ? view.sys.pk.fg : view.sys.pk.muted
""", TB_BTN + """                    color: rec ? (micMa.containsMouse ? Qt.darker(view.sys.pk.on, 1.08) : view.sys.pk.on)
                               : (micMa.containsMouse ? view.sys.pk.hover : "transparent")
                    Behavior on color { ColorAnimation { duration: view.sys.pk.dFast } }
                    PkIcon { sys: view.sys; anchors.centerIn: parent; size: 18
                             name: parent.rec || parent.wait ? "check" : "microphone"
                             active: parent.rec || micMa.containsMouse
                             color: parent.rec ? view.sys.pk.onInk : micMa.containsMouse ? view.sys.pk.fg : view.sys.pk.soft
""", 1),
    # send: always the white circle (dimmed until there is something to send); Fluent's arrow, thick
    ("""                    Layout.preferredWidth: 34; Layout.preferredHeight: 34; radius: 17
                    color: ready || stop ? (stopMa.pressed ? Qt.darker(view.sys.pk.on, 1.12) : view.sys.colFg) : view.sys.pk.control
                    Behavior on color { ColorAnimation { duration: 150 } }
                    PanaceaClaudeIcon { anchors.centerIn: parent; width: 18; height: 18; kind: "send"; visible: !parent.stop
                                        tint: parent.ready ? view.sys.colBg : view.sys.colMuted }
""", """                    Layout.preferredWidth: 32; Layout.preferredHeight: 32; radius: 16   """ + TAG + """: the one filled control
                    color: stopMa.pressed ? Qt.darker(view.sys.pk.on, 1.12) : stopMa.containsMouse && (ready || stop) ? Qt.darker(view.sys.pk.on, 1.05) : view.sys.pk.on
                    opacity: ready || stop ? 1 : 0.4
                    Behavior on color { ColorAnimation { duration: 150 } }
                    Behavior on opacity { NumberAnimation { duration: 150 } }
                    PkIcon { sys: view.sys; anchors.centerIn: parent; size: 18; name: "arrow-up"; active: true; visible: !parent.stop
                             color: view.sys.pk.onInk }
""", 1),
    # the model menu: the kit's pop-up look, opened over the button with the current model on it
    ("""        readonly property point at: view.modelMenu ? modelPill.mapToItem(view, 0, 0) : Qt.point(0, 0)
        x: at.x; y: at.y - height - 8
        width: 220; height: menuCol.implicitHeight + 12
""", """        readonly property point at: view.modelMenu ? modelPill.mapToItem(view, 0, 0) : Qt.point(0, 0)
        """ + TAG + """: like PkMenuSelect - the current row lies on the button, the name in line with its text
        readonly property int cur: { var id = view.sys.cfg.aiModel || "opus"; for (var i = 0; i < view.models.length; i++) if (view.models[i].id === id) return i; return 0; }
        x: Math.max(4, Math.min(at.x + 8 - 6 - 22, view.width - width - 4))
        y: Math.max(4, Math.min(at.y + (modelPill.height - 40) / 2 - 6 - cur * 40, view.height - height - 4))
        smoothing: view.sys.pk.smooth
        width: 220; height: menuCol.implicitHeight + 12
""", 1),
    ("""                    width: menuCol.width; height: 40; radius: view.rInner
                    color: mMa.containsMouse ? view.sys.pk.hover : "transparent"
                    Column {
                        x: 10; anchors.verticalCenter: parent.verticalCenter; spacing: 1
                        Text { text: modelData.name; color: view.sys.colFg; font { family: view.sys.fontBody; pixelSize: 12; bold: true } }
                        Text { text: modelData.note; color: view.sys.pk.muted; font { family: view.sys.fontBody; pixelSize: 11 } }
                    }
                    PkIcon { visible: parent.on; anchors.right: parent.right; anchors.rightMargin: 10; anchors.verticalCenter: parent.verticalCenter
                             sys: view.sys; name: "check"; size: 14; color: view.sys.colFg }
""", """                    width: menuCol.width; height: 40; radius: view.sys.pk.concentric(view.boxR, 6)
                    color: mMa.pressed ? view.sys.pk.pressed : mMa.containsMouse ? view.sys.pk.selected : "transparent"
                    PkIcon { visible: parent.on; x: 6; anchors.verticalCenter: parent.verticalCenter
                             sys: view.sys; name: "check"; size: 14; active: true; color: view.sys.colFg }
                    Column {
                        x: 22; anchors.verticalCenter: parent.verticalCenter; spacing: 1
                        Text { text: modelData.name; color: view.sys.colFg; font { family: view.sys.fontBody; pixelSize: 12; bold: parent.parent.on } }
                        Text { text: modelData.note; color: view.sys.pk.muted; font { family: view.sys.fontBody; pixelSize: 11 } }
                    }
""", 1),
]
# ==== v62 (end) ====

# ==== v63: the composer, Grok-like (owner, feedback-r4 grok-composer.png; panacea-island BUILD-SPEC) ====
# A clean box: "+" on the left; on the right "Opus ⌄" as plain text and ONE white circle. With
# nothing to send (no text, no files) the circle starts dictation
# (an audio wave glyph, like Grok's voice button), with text or a file it turns into the send arrow (the glyphs cross-fade and scale); while Claude
# works with nothing typed, Stop. Dictating keeps its row: x | wave | the white check. The pictures
# count and "new chat" leave the box for a small header over the thread (only when there is a
# conversation); the context ring is gone. No pill or wash behind anything: hover fills the icon
# and whitens it, the menu's rows turn bold. Look only: the actions are the ones the box had.
V63_TB_START = '                Rectangle {   // the model: plain text "Opus ⌄", no pill in the box'
V63_TB_END = ("                    MouseArea { id: stopMa; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; enabled: parent.ready || parent.stop\n"
              "                                onClicked: parent.stop ? view.interrupt() : view.send() }\n"
              "                }\n")
V63_TB = """                Item {   // v55: the spacer; while dictating, the voice wave between x and the check
                    Layout.fillWidth: true; Layout.fillHeight: true
                    PkVoiceWave {
                        sys: view.sys; anchors.fill: parent; anchors.leftMargin: 6; anchors.rightMargin: 6
                        anchors.topMargin: 7; anchors.bottomMargin: 7
                        visible: view.voxHere
                        listening: view.voxHere && view.sys.voxState === "listening"
                        busy: view.voxHere && view.sys.voxState === "transcribing"
                    }
                }
                Item {   // """ + TAG + """: the model, "Opus ⌄" as plain text (no pill, no wash), a click opens the menu over it
                    id: modelPill
                    visible: !view.voxHere   // v55
                    Layout.preferredWidth: modelRow.implicitWidth + 16; Layout.preferredHeight: 30
                    Row {
                        id: modelRow; anchors.centerIn: parent; spacing: 4
                        opacity: modelMa.pressed ? 0.6 : 1
                        Text { anchors.verticalCenter: parent.verticalCenter; text: view.modelName
                               color: modelMa.containsMouse || view.modelMenu ? view.sys.colFg : view.sys.pk.soft
                               font { family: view.sys.fontBody; pixelSize: 13; bold: modelMa.containsMouse || view.modelMenu } }
                        PkIcon { anchors.verticalCenter: parent.verticalCenter; sys: view.sys; name: "caret-down"; size: 14
                                 active: modelMa.containsMouse || view.modelMenu
                                 color: modelMa.containsMouse || view.modelMenu ? view.sys.colFg : view.sys.pk.soft }
                    }
                    MouseArea { id: modelMa; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                                onClicked: view.modelMenu = !view.modelMenu }
                }
                Rectangle {   // """ + TAG + """: the one white circle: mic when empty, send with something to send, Stop while Claude works, the check while dictating
                    id: goBtn
                    readonly property bool ready: (input.text.trim().length || view.attachments.length) > 0
                    readonly property bool stop: view.busy && !ready && !view.voxHere
                    readonly property bool wait: view.voxHere && view.sys.voxState === "transcribing"
                    readonly property string mode: view.voxHere ? "check" : stop ? "stop" : ready ? "send" : "mic"
                    Layout.preferredWidth: 32; Layout.preferredHeight: 32; radius: 16
                    color: goMa.pressed ? Qt.darker(view.sys.pk.on, 1.12) : goMa.containsMouse ? Qt.darker(view.sys.pk.on, 1.05) : view.sys.pk.on
                    Behavior on color { ColorAnimation { duration: view.sys.pk.dFast } }
                    Repeater {   // the glyphs cross-fade and scale on the swap
                        model: [{ m: "send", i: "arrow-up" }, { m: "check", i: "check" }]
                        PkIcon {
                            required property var modelData
                            sys: view.sys; anchors.centerIn: parent; size: 18; name: modelData.i; active: true
                            color: view.sys.pk.onInk
                            readonly property bool on: goBtn.mode === modelData.m
                            opacity: on ? (goBtn.wait ? 0.45 : 1) : 0
                            scale: on ? 1 : 0.6
                            Behavior on opacity { NumberAnimation { duration: view.sys.pk.dBase; easing.type: Easing.OutCubic } }
                            Behavior on scale { NumberAnimation { duration: view.sys.pk.dBase; easing.type: Easing.OutBack } }
                        }
                    }
                    Row {   // empty: an audio wave (dictation), drawn: five rounded bars
                        anchors.centerIn: parent; spacing: 2
                        opacity: goBtn.mode === "mic" ? 1 : 0; scale: goBtn.mode === "mic" ? 1 : 0.6
                        Behavior on opacity { NumberAnimation { duration: view.sys.pk.dBase; easing.type: Easing.OutCubic } }
                        Behavior on scale { NumberAnimation { duration: view.sys.pk.dBase; easing.type: Easing.OutBack } }
                        Repeater {
                            model: [6, 11, 15, 11, 6]
                            Rectangle { required property int modelData; anchors.verticalCenter: parent.verticalCenter
                                        width: 2; height: modelData; radius: 1; color: view.sys.pk.onInk }
                        }
                    }
                    Rectangle { anchors.centerIn: parent; width: 11; height: 11; radius: 2.5; color: view.sys.colBg
                                opacity: goBtn.mode === "stop" ? 1 : 0; scale: goBtn.mode === "stop" ? 1 : 0.6
                                Behavior on opacity { NumberAnimation { duration: view.sys.pk.dBase } }
                                Behavior on scale { NumberAnimation { duration: view.sys.pk.dBase; easing.type: Easing.OutBack } } }
                    MouseArea { id: goMa; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; enabled: !goBtn.wait
                                onClicked: goBtn.mode === "stop" ? view.interrupt() : goBtn.mode === "send" ? view.send() : view.sys.voxRun("toggle", "chat") }
                }
"""
# the pictures and a new chat: a small header over the thread, only when there is a conversation
V63_HEAD_AT = "        ScrollView {\n            id: scroll\n"
V63_HEAD = """        Item {   // """ + TAG + """: the chat's header: its pictures and a new chat (out of the box), no pills
            id: chatHead
            Layout.fillWidth: true
            readonly property bool on: view.service === "chat" && (view.sys.islandChatMessages.length > 0 || view.images.length > 0)
            Layout.preferredHeight: on ? 26 : 0
            visible: on
            Row {
                anchors.right: parent.right; anchors.rightMargin: -6; anchors.verticalCenter: parent.verticalCenter
                spacing: 4
                Item {   // the chat's pictures - opens the shelf
                    visible: view.images.length > 0
                    width: imgRow.implicitWidth + 12; height: 28
                    Row {
                        id: imgRow; anchors.centerIn: parent; spacing: 5
                        opacity: imgMa.pressed ? 0.6 : 1
                        PkIcon { anchors.verticalCenter: parent.verticalCenter; sys: view.sys; name: "images"; size: 18
                                 active: view.shelfOpen || imgMa.containsMouse
                                 color: view.shelfOpen || imgMa.containsMouse ? view.sys.colFg : view.sys.pk.soft }
                        Text { anchors.verticalCenter: parent.verticalCenter; text: view.images.length
                               color: view.shelfOpen || imgMa.containsMouse ? view.sys.colFg : view.sys.pk.soft
                               font { family: view.sys.fontBody; pixelSize: 12; bold: view.shelfOpen } }
                    }
                    MouseArea { id: imgMa; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                                onClicked: { view.shelfOpen = !view.shelfOpen; if (!view.shelfOpen) view.closeViewer(); } }
                }
                Item {   // a new chat
                    width: 30; height: 28
                    opacity: view.busy ? 0.35 : newMouse.pressed ? 0.6 : 1
                    PkIcon { sys: view.sys; anchors.centerIn: parent; name: "note-pencil"; size: 18; active: newMouse.containsMouse
                             color: newMouse.containsMouse ? view.sys.colFg : view.sys.pk.soft }
                    MouseArea {
                        id: newMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                        enabled: !view.busy
                        onClicked: { view.sys.islandChatMessages = []; view.attachments = []; view.queue = []; view.extraImages = []; view.viewIdx = -1; view.shelfOpen = false; }
                    }
                }
            }
        }
"""
UX11 = [
    # the rest of the box's toolbar: no wash behind x and +
    ("""                    color: voxDropMa.containsMouse ? view.sys.pk.hover : "transparent"
                    Behavior on color { ColorAnimation { duration: view.sys.pk.dFast } }
                    PkIcon { sys: view.sys; anchors.centerIn: parent; size: 18; name: "x"; active: voxDropMa.containsMouse""",
     """                    color: "transparent"   """ + TAG + """: no wash
                    PkIcon { sys: view.sys; anchors.centerIn: parent; size: 18; name: "x"; active: voxDropMa.containsMouse""", 1),
    ("""                    color: attachMouse.containsMouse ? view.sys.pk.hover : "transparent"
                    Behavior on color { ColorAnimation { duration: 150 } }
                    PkIcon { sys: view.sys; anchors.centerIn: parent; size: 18; name: "plus"; active: attachMouse.containsMouse""",
     """                    color: "transparent"   """ + TAG + """: no wash
                    PkIcon { sys: view.sys; anchors.centerIn: parent; size: 20; name: "plus"; active: attachMouse.containsMouse""", 1),
    # the model menu: no veil on the row under the pointer, its name turns bold
    ("""                    color: mMa.pressed ? view.sys.pk.pressed : mMa.containsMouse ? view.sys.pk.selected : "transparent"
""", """                    color: "transparent"   """ + TAG + """: no veil; the row under the pointer is bold
""", 1),
    ("""font { family: view.sys.fontBody; pixelSize: 12; bold: parent.parent.on } }""",
     """font { family: view.sys.fontBody; pixelSize: 12; bold: parent.parent.on || mMa.containsMouse } }""", 1),
    # a message's copy: no wash, the bold check once copied
    ("""                                color: copyMa.containsMouse ? view.sys.pk.hover : "transparent"
                                opacity: msgHover.hovered""", """                                color: "transparent"   """ + TAG + """: no wash
                                opacity: msgHover.hovered""", 1),
    # the box's surface: Grok-like black + hairline (composerStyle "stroke", the default for now) or
    # the grey fill ("fill"); Settings > Claude > Chat switches it (chat-ui.json)
    ("""adapter: JsonAdapter { id: chatUi; property string cardStyle: "dark"; property string pickerStyle: "rich" } }""",
     """adapter: JsonAdapter { id: chatUi; property string cardStyle: "dark"; property string pickerStyle: "rich"; property string composerStyle: "stroke" } }   """ + TAG, 1),
    ("""            color: input.activeFocus ? view.sys.pk.surfaceHover : view.sys.pk.surface
            Behavior on color { ColorAnimation { duration: 150 } }
            Item {
                id: inputArea""", """            readonly property bool stroked: chatUi.composerStyle !== "fill"   """ + TAG + """: black + hairline, or the grey fill
            color: stroked ? view.sys.colBg : input.activeFocus ? view.sys.pk.surfaceHover : view.sys.pk.surface
            outlined: stroked
            strokeColor: input.activeFocus ? view.sys.pk.veil(0.22) : view.sys.pk.stroke
            Behavior on color { ColorAnimation { duration: 150 } }
            Item {
                id: inputArea""", 1),
]


def apply_v63(out):
    """-> the text with the v63 composer, or None if an anchor is missing."""
    a = out.find(V63_TB_START)
    b = out.find(V63_TB_END, a + 1) if a >= 0 else -1
    if out.count(V63_TB_START) != 1 or out.count(V63_TB_END) != 1 or b < 0:
        print("chat-patch: v63 toolbar anchors not found - untouched", file=sys.stderr)
        return None
    out = out[:a] + V63_TB + out[b + len(V63_TB_END):]
    if out.count(V63_HEAD_AT) != 1:
        print("chat-patch: v63 header anchor not found - untouched", file=sys.stderr)
        return None
    out = out.replace(V63_HEAD_AT, V63_HEAD + V63_HEAD_AT, 1)
    for old, new, n in UX11:
        if out.count(old) != n:
            print(f"chat-patch: v63-pass anchor not found: {old[:50]!r} - untouched", file=sys.stderr)
            return None
        out = out.replace(old, new)
    return out
# ==== v63 (end) ====


# ==== v64: build3 (owner 2026-12-06; panacea-island BUILD-SPEC) ====
# - The composer's corners are concentric with the island: the exact parallel curve 12 px inside the
#   island's G2 corner (PkSquircle outerInset), fill and hairline on one path (the hairline lies on the
#   fill's own curve, half its width inside). A plain r14 G2 corner starts 1.5 x 14 from its vertex, the
#   island's 1.5 x 26 - 12 further out, so the gap to the island used to swell at the corners.
# - HOVER vs SELECTED: hover = the subtle wash + a heavier outline icon + white text; selected = filled
#   + bold, no wash. The x / + / model / copy / header buttons and the model menu's rows get their hover
#   washes back (v63 removed them).
# - A finished reply while the chat isn't on screen: the island says so ("Panacea Claude" notification,
#   transient: the critter card, Open / Reply; a click opens the chat). Nothing signalled it before.
UX12 = [
    ("""            outlined: stroked
""", """            outlined: stroked
            outerInset: view.sys.pk.inset   """ + TAG + """: concentric with the island (the parallel of its corner)
""", 1),
    ("""                    color: "transparent"   """ + TAG + """: no wash
                    PkIcon { sys: view.sys; anchors.centerIn: parent; size: 18; name: "x"; active: voxDropMa.containsMouse""",
     """                    color: voxDropMa.containsMouse ? view.sys.pk.hover : "transparent"   """ + TAG + """: hover wash
                    PkIcon { sys: view.sys; anchors.centerIn: parent; size: 18; name: "x"; active: voxDropMa.containsMouse""", 1),
    ("""                    color: "transparent"   """ + TAG + """: no wash
                    PkIcon { sys: view.sys; anchors.centerIn: parent; size: 20; name: "plus"; active: attachMouse.containsMouse""",
     """                    color: attachMouse.containsMouse ? view.sys.pk.hover : "transparent"   """ + TAG + """: hover wash
                    PkIcon { sys: view.sys; anchors.centerIn: parent; size: 20; name: "plus"; active: attachMouse.containsMouse""", 1),
    ("""                                color: "transparent"   """ + TAG + """: no wash
                                opacity: msgHover.hovered""",
     """                                color: copyMa.containsMouse ? view.sys.pk.hover : "transparent"   """ + TAG + """: hover wash
                                opacity: msgHover.hovered""", 1),
    ("""                    color: "transparent"   """ + TAG + """: no veil; the row under the pointer is bold
""", """                    color: mMa.containsMouse ? view.sys.pk.hover : "transparent"   """ + TAG + """: hover wash; the current model: check + bold
""", 1),
    ("""font { family: view.sys.fontBody; pixelSize: 12; bold: parent.parent.on || mMa.containsMouse } }""",
     """font { family: view.sys.fontBody; pixelSize: 12; bold: parent.parent.on } }""", 1),
    ("""                    id: modelPill
                    visible: !view.voxHere   // v55
""", """                    id: modelPill
                    visible: !view.voxHere   // v55
                    PkHoverWash { sys: view.sys; radius: height / 2; hovered: modelMa.containsMouse && !view.modelMenu; pressed: modelMa.pressed }   """ + TAG + """
""", 1),
    ("""font { family: view.sys.fontBody; pixelSize: 13; bold: modelMa.containsMouse || view.modelMenu } }""",
     """font { family: view.sys.fontBody; pixelSize: 13; bold: view.modelMenu } }""", 1),
    ("""                    width: imgRow.implicitWidth + 12; height: 28
""", """                    width: imgRow.implicitWidth + 12; height: 28
                    PkHoverWash { sys: view.sys; radius: height / 2; hovered: imgMa.containsMouse; pressed: imgMa.pressed }   """ + TAG + """
""", 1),
    ("""                                 active: view.shelfOpen || imgMa.containsMouse
""", """                                 filled: view.shelfOpen; active: imgMa.containsMouse
""", 1),
    ("""                    width: 30; height: 28
                    opacity: view.busy ? 0.35 : newMouse.pressed ? 0.6 : 1
""", """                    width: 30; height: 28
                    opacity: view.busy ? 0.35 : newMouse.pressed ? 0.6 : 1
                    PkHoverWash { sys: view.sys; radius: height / 2; hovered: newMouse.containsMouse && !view.busy }   """ + TAG + """
""", 1),
    ("""    onBusyChanged: if (!busy) { view.answered = ({}); """,
     """    // """ + TAG + """: a finished reply while the chat isn't on screen -> the island's Claude card
    Process { id: doneSay }
    function sayDone() {
        if (view.service !== "chat" || (view.sys.expanded && view.sys.page === "chat")) return;
        var m = view.sys.islandChatMessages, last = m.length ? m[m.length - 1] : null;
        if (!last || last.role !== "assistant") return;
        var text = (typeof last.content === "string" ? last.content : "").replace(/```[\\s\\S]*?```/g, " ").replace(/[#*_`>|]/g, "").trim();
        if (!text) return;
        var lines = text.split(/\\n+/).map(function (x) { return x.trim(); }).filter(function (x) { return x; });
        var title = lines[0], dot = title.search(/[.!?](\\s|$)/);
        if (dot > 0 && dot < 70) title = title.slice(0, dot + 1);
        if (title.length > 70) title = title.slice(0, 67) + "…";
        var body = text.slice(text.indexOf(title.replace(/…$/, "")) + title.replace(/…$/, "").length).replace(/\\s+/g, " ").trim();
        doneSay.command = ["notify-send", "--app-name", "Panacea Claude", "-h", "int:transient:1", title, body.slice(0, 240)];
        doneSay.running = true;
    }
    onBusyChanged: if (!busy) { view.sayDone(); view.answered = ({}); """, 1),
]


def apply_v64(out):
    for old, new, n in UX12:
        if out.count(old) != n:
            print(f"chat-patch: v64-pass anchor not found: {old[:50]!r} - untouched", file=sys.stderr)
            return None
        out = out.replace(old, new)
    return out
# ==== v64 (end) ====


# ==== v65: build4 (owner 2026-12-06; panacea-island BUILD-SPEC "UNIVERSAL ISLAND SIDE RULE") ====
# The side rule (panacea-island ui/DESIGN.md "The side rule"): nothing hugs the island side. Claude's
# reply text, the "Reply" marker and its copy button sit on the content edge (24 from the island side
# = pk.side inside the page) and end on w - 24; a /command card pads 12; the header's pictures / new
# chat glyphs end on w - 24. Bubbles and the composer are surfaces: they keep reaching the 12 inset.
UX13 = [
    ("""                anchors.right: parent.right; anchors.rightMargin: -6; anchors.verticalCenter: parent.verticalCenter
                spacing: 4
""", """                anchors.right: parent.right; anchors.rightMargin: view.sys.pk.side - 6; anchors.verticalCenter: parent.verticalCenter   """ + TAG + """: glyphs end on w - 24
                spacing: 4
""", 1),
    ("""                                x: msgItem.cmdReply ? 14 : 0; y: msgItem.cmdReply ? 34 : msgItem.worked ? 22 : 0
""", """                                x: view.sys.pk.side; y: msgItem.cmdReply ? 34 : msgItem.worked ? 22 : 0   """ + TAG + """: side rule
""", 1),
    ("""                                Text { x: 14; y: 12; text: msgItem.cmdName;""",
     """                                Text { x: view.sys.pk.side; y: 12; text: msgItem.cmdName;""", 1),
    ("""                                visible: msgItem.worked && !msgItem.cmdReply
                                spacing: 6; height: 14
""", """                                visible: msgItem.worked && !msgItem.cmdReply
                                x: view.sys.pk.side; spacing: 6; height: 14   """ + TAG + """
""", 1),
    ("""                                x: msgItem.mine ? bubble.x - width - 6 : -4
""", """                                x: msgItem.mine ? bubble.x - width - 6 : view.sys.pk.side - 8   """ + TAG + """: its label on the content edge
""", 1),
]


def apply_v65(out):
    for old, new, n in UX13:
        if out.count(old) != n:
            print(f"chat-patch: v65-pass anchor not found: {old[:50]!r} - untouched", file=sys.stderr)
            return None
        out = out.replace(old, new)
    return out
# ==== v65 (end) ====


# ==== v66: build5 (owner 2026-12-06): no grey press anywhere ====
# A click shows no grey flash (owner video 2026-12-06: the header's pictures button flashed a grey pill
# and dimmed to 60 % on press). Pressed = the hover look; the white circles (send / dictate / stop /
# "now") stay white. Runs last, on the finished text.
UX14 = [
    ("""; hovered: imgMa.containsMouse; pressed: imgMa.pressed }""", """; hovered: imgMa.containsMouse }""", 1),
    ("""                        opacity: imgMa.pressed ? 0.6 : 1
""", "", 1),
    ("""                    opacity: view.busy ? 0.35 : newMouse.pressed ? 0.6 : 1
""", """                    opacity: view.busy ? 0.35 : 1   """ + TAG + """: no press dim
""", 1),
    ("""                    color: nowMa.pressed ? Qt.darker(view.sys.pk.on, 1.12) : view.sys.colFg
""", """                    color: view.sys.colFg   """ + TAG + """: no grey press
""", 1),
    ("""; hovered: modelMa.containsMouse && !view.modelMenu; pressed: modelMa.pressed }""",
     """; hovered: modelMa.containsMouse && !view.modelMenu }""", 1),
    ("""                        opacity: modelMa.pressed ? 0.6 : 1
""", "", 1),
    ("""                    color: goMa.pressed ? Qt.darker(view.sys.pk.on, 1.12) : goMa.containsMouse ? Qt.darker(view.sys.pk.on, 1.05) : view.sys.pk.on
""", """                    color: goMa.containsMouse ? Qt.darker(view.sys.pk.on, 1.05) : view.sys.pk.on   """ + TAG + """: no grey press
""", 1),
]


def apply_v66(out):
    for old, new, n in UX14:
        if out.count(old) != n:
            print(f"chat-patch: v66-pass anchor not found: {old[:50]!r} - untouched", file=sys.stderr)
            return None
        out = out.replace(old, new)
    return out
# ==== v66 (end) ====

# ==== v67: build6 (owner 2026-12-06): the island's "asks" pill ====
# A finished reply that ends on a question tells the island so (x-panacea-asks hint): the shell then shows
# the critter with an arm up and the red dot, and keeps the pill until it has been seen (portal-patch v117).
UX15 = [
    ("""        doneSay.command = ["notify-send", "--app-name", "Panacea Claude", "-h", "int:transient:1", title, body.slice(0, 240)];
""", """        var asks = /\\?\\s*$/.test(lines[lines.length - 1] || "");   """ + TAG + """: it asks: the island's asks pill
        doneSay.command = ["notify-send", "--app-name", "Panacea Claude", "-h", "int:transient:1"].concat(asks ? ["-h", "string:x-panacea-asks:1"] : []).concat([title, body.slice(0, 240)]);
""", 1),
]


def apply_v67(out):
    for old, new, n in UX15:
        if out.count(old) != n:
            print(f"chat-patch: v67-pass anchor not found: {old[:50]!r} - untouched", file=sys.stderr)
            return None
        out = out.replace(old, new)
    return out
# ==== v67 (end) ====

# ==== v68: owner 2026-12-06: notify only when a reply has really finished ====
# The chat goes idle for a moment between steps (subagents, tool hand-backs); each blip used to send a
# "finished" notification. Now the reply must stay idle 4 s, and the same reply is never sent twice.
UX16 = [
    ("""    onBusyChanged: if (!busy) { view.sayDone(); """,
     """    property string lastSaid: ""   """ + TAG + """: the last reply the island was told about
    Timer { id: doneT; interval: 4000; onTriggered: if (!view.busy) view.sayDone() }   """ + TAG + """: idle for real, not a blip between steps
    Connections { target: view; function onBusyChanged() { if (view.busy) doneT.stop(); } }   """ + TAG + """
    onBusyChanged: if (!busy) { doneT.restart(); """, 1),
    ("""        var asks = /\\?\\s*$/.test(lines[lines.length - 1] || "");""",
     """        if (view.lastSaid === title + body) return;   """ + TAG + """: never the same reply twice
        view.lastSaid = title + body;
        var asks = /\\?\\s*$/.test(lines[lines.length - 1] || "");""", 1),
]


def apply_v68(out):
    for old, new, n in UX16:
        if out.count(old) != n:
            print(f"chat-patch: v68-pass anchor not found: {old[:50]!r} - untouched", file=sys.stderr)
            return None
        out = out.replace(old, new)
    return out
# ==== v68 (end) ====


# ==== v69: build 9 (owner 2026-12-06): the model menu ("Opus ⌄") is the kit's pop-up menu ====
# PkMenuPanel, as PkMenuSelect uses it: raised, G2, rows on the menu's 12 padding, the current model = the
# thick check + bold (no pill), the hover pill (hoverPill) only under the pointer or the keys, the current
# row lying on the button, kept inside the island and snapped concentric into its corner when near one;
# keys: up / down, Enter, Esc, type-ahead. The model's note is the row's faint hint. view.modelMenu stays
# the menu's state (the button, Esc and goBack keep working).
V69_START = "    // v49: the model menu, over the toolbar's pill\n    MouseArea {\n"
V69_END = "    Column {\n        anchors.centerIn: parent\n        width: parent.width - 60\n"
V69_NEW = """    // v49: the model menu, over the toolbar's pill
    """ + TAG + """: the kit's pop-up menu (PkMenuPanel, like PkMenuSelect)
    PkMenuPanel {
        id: modelMenuBox
        parent: view.Window.window ? view.Window.window.contentItem : view
        sys: view.sys; host: modelPill
        lead: 22; rowH: 30; minWidth: 240
        // labs first. A lab is listed only when it is signed in or has a key. Click one to open its models.
        property string menuLab: ""   // "" = the labs; a lab id = that lab's models
        readonly property int cur: { var it = modelMenuBox.items; for (var i = 0; i < it.length; i++) if (it[i].checked) return i; return 0; }
        escapeBack: menuLab !== ""
        onBacked: { menuLab = ""; hot = -1; typed = ""; }
        items: {
            var out = [], curId = String(view.sys.cfg.aiModel || "opus").replace(/^claude:/, "");
            var labs = ["claude", "openai", "grok", "copilot", "gemini", "openrouter"], groups = [];
            for (var q = 0; q < labs.length; q++) {
                var L = labs[q], info = aiBe.lab(L), nm = info && info.name ? info.name : L, ms = [];
                for (var k = 0; k < view.models.length; k++) if (view.models[k].lab === L) ms.push(view.models[k]);
                if (ms.length) groups.push({ lab: L, name: nm, models: ms });
            }
            var picked = null;
            if (menuLab) { for (var g = 0; g < groups.length; g++) if (groups[g].lab === menuLab) picked = groups[g]; }
            if (!picked) {
                for (var g2 = 0; g2 < groups.length; g2++) {
                    var here = false;
                    for (var j = 0; j < groups[g2].models.length; j++) if (groups[g2].models[j].id === curId) here = true;
                    out.push({ id: "lab:" + groups[g2].lab, text: groups[g2].name, lab: groups[g2].lab, logo: !here, stay: true, checked: here, hint: "›" });
                }
                return out;
            }
            out.push({ id: "back:", text: picked.name, lab: picked.lab, logo: true, stay: true, hint: "Back" });
            for (var j2 = 0; j2 < picked.models.length; j2++)
                out.push({ id: picked.models[j2].id, text: picked.models[j2].name, checked: picked.models[j2].id === curId, lab: picked.lab });
            return out;
        }
        onChosen: (i, id) => {
            if (id.indexOf("lab:") === 0) { menuLab = id.slice(4); hot = -1; typed = ""; return; }
            if (id === "back:") { menuLab = ""; hot = -1; typed = ""; return; }
            if (id.indexOf("signin:") === 0) { view.modelMenu = false; view.sys.openSettingsAt("ai"); return; }
            view.sys.cfg.aiModel = id; view.sys.saveCfg(); view.modelMenu = false; input.forceActiveFocus();
        }
        Repeater {   // the lab logos sit in the check column of their header rows (static, greyed)
            model: modelMenuBox.items.length
            delegate: AiLogo {
                required property int index
                readonly property var o: modelMenuBox.items[index]
                visible: !!(o && o.logo); labId: o ? o.lab : "claude"; grey: true; size: 14
                opacity: o && o.dim ? 0.6 : 1
                x: modelMenuBox.pad + 6; y: modelMenuBox.pad + modelMenuBox.rowTop(index) + (modelMenuBox.rowH - 14) / 2
            }
        }
        onShownChanged: if (!shown) view.modelMenu = false
        Component.onDestruction: modelMenuBox.shown = false
    }
    Connections {
        target: view
        function onModelMenuChanged() {
            if (view.modelMenu) { modelMenuBox.menuLab = ""; if (!modelMenuBox.shown) modelMenuBox.openAt(modelPill, modelRow.x, modelPill.height / 2, modelMenuBox.cur); }
            else modelMenuBox.dismiss(true);
        }
    }
"""


def apply_v69(out):
    a, b = out.find(V69_START), out.find(V69_END)
    if out.count(V69_START) != 1 or out.count(V69_END) != 1 or not 0 <= a < b or "id: modelMenuBox" not in out[a:b]:
        print("chat-patch: v69-pass anchor not found (model menu) - untouched", file=sys.stderr)
        return None
    return out[:a] + V69_NEW + out[b:]
# ==== v69 (end) ====


# ==== v70: build 10 (owner 2026-12-07): the thread's scroll fade is the kit's PkScrollFade ====
# The v51 fades were two gradients painted over the thread in the page's black; now the thread itself
# fades out (an alpha mask on the ScrollView's Flickable, ui/PkScrollFade.qml), only where there is more
# to scroll to, and only while it can scroll (the layer is off otherwise). The scroll nub sits outside
# the Flickable, so it is not masked.
V70_START = "    // v51: the message list fades out at its edges, only where there is more to scroll to\n    Rectangle {\n"
V70_END = "    // v49: a picture over the thread only (the box and the shelf stay); × or Esc: back where you were\n"
V70_NEW = """    // v51: the message list fades out at its edges, only where there is more to scroll to
    """ + TAG + """: the kit's scroll fade (PkScrollFade) on the thread's own Flickable
    Binding { target: scroll.contentItem; property: "layer.enabled"; value: view.visible && view.service === "chat" && scroll.contentHeight > scroll.height + 1 }
    Binding { target: scroll.contentItem; property: "layer.effect"; value: threadFadeC }
    Component { id: threadFadeC; PkScrollFade { flick: scroll.contentItem; len: 56 } }
    Binding { target: scroll.contentItem; property: "boundsBehavior"; value: Flickable.DragAndOvershootBounds }
    PkRubber { parent: scroll.contentItem; view: scroll.contentItem }   // Apple's scroll resistance (ui/PkRubber.qml)
"""


def apply_v70(out):
    a, b = out.find(V70_START), out.find(V70_END)
    if out.count(V70_START) != 1 or out.count(V70_END) != 1 or not 0 <= a < b or out[a:b].count("    Rectangle {\n") != 2:
        print("chat-patch: v70 anchor not found (thread fade) - untouched", file=sys.stderr)
        return None
    return out[:a] + V70_NEW + out[b:]
# ==== v70 (end) ====


# ==== v72: owner 2026-12-08: the thread runs under the header (never under the tabs) ====
# The header's two icons float over it; the fade there is frosted glass (PkScrollFade.headLen). A spacer
# keeps the first message below the header.
V72 = [
    # v73: the box's own text runs to its edges - a tight fade on top, a deeper one under its buttons -
    # and what you type is marked up (PkInputMarks)
    ("                x: 15; y: 12; width: parent.width - 30; height: composer.inputH\n",
     "                x: 15; y: 1; width: parent.width - 30; height: parent.height - 2\n"),
    ("                    contentWidth: width; contentHeight: Math.max(height, input.contentHeight)\n",
     "                    contentWidth: width; contentHeight: Math.max(height, 11 + input.contentHeight + 45)\n"
     "                    boundsBehavior: Flickable.StopAtBounds\n"
     "                    layer.enabled: inputScroll.contentHeight > inputScroll.height + 1\n"
     "                    layer.effect: PkScrollFade { flick: inputScroll; len: 50; headLen: 13 }\n"),
    ("                        id: input; focus: true; width: inputScroll.width; height: contentHeight\n"
     "                        color: view.sys.colFg; ",
     "                        id: input; focus: true; width: inputScroll.width; height: contentHeight\n"
     "                        y: 11\n"
     "                        cursorDelegate: Rectangle { id: caret; width: 1.5; color: view.sys.pk.accentSubtle; visible: input.cursorVisible\n"
     "                            SequentialAnimation on opacity { loops: Animation.Infinite; running: caret.visible\n"
     "                                PauseAnimation { duration: 500 } PropertyAction { value: 0 } PauseAnimation { duration: 500 } PropertyAction { value: 1 } } }\n"
     "                        color: marks.needed ? \"transparent\" : view.sys.colFg; "),
    ("                            if (cursorRectangle.y + cursorRectangle.height > inputScroll.contentY + inputScroll.height) inputScroll.contentY = cursorRectangle.y + cursorRectangle.height - inputScroll.height;\n"
     "                            else if (cursorRectangle.y < inputScroll.contentY) inputScroll.contentY = cursorRectangle.y;\n",
     "                            var top = cursorRectangle.y + 11, bottom = top + cursorRectangle.height;\n"
     "                            if (bottom > inputScroll.contentY + inputScroll.height - 45) inputScroll.contentY = Math.max(0, bottom - inputScroll.height + 45);\n"
     "                            else if (top < inputScroll.contentY + 11) inputScroll.contentY = Math.max(0, top - 11);\n"),
    ("                    Text { anchors.verticalCenter: parent.verticalCenter; visible: !input.text; text: \"Message AI",
     "                    PkInputMarks { id: marks; edit: input; ink: view.sys.colFg }\n"
     "                    Text { y: 13; visible: !input.text; text: \"Message AI"),
    ("            id: chatHead\n", "            id: chatHead\n            z: 3\n"),
    ("            id: scroll\n            Layout.fillWidth: true; Layout.fillHeight: true\n",
     "            id: scroll\n            Layout.fillWidth: true; Layout.fillHeight: true\n"
     "            readonly property real under: (chatHead.on ? chatHead.height + 32 : 0)\n"
     "            Layout.topMargin: -under\n"
     "            readonly property real over: (attachFlow.visible ? attachFlow.height + 10 : 0) + (shelfBox.visible ? shelfBox.height + 10 : 0)   // files and the picture shelf float over the thread\n"
     "            property real lastOver: 0\n"
     "            Layout.bottomMargin: -22 - over   // behind the box's top edge: the fade ends on it\n"),
    ("                y: scroll.topPadding; height: scroll.availableHeight\n",
     "                y: scroll.under; height: scroll.availableHeight - scroll.under\n"),
    ("            Column {\n                width: scroll.availableWidth; spacing: 22\n",
     "            Column {\n                width: scroll.availableWidth; spacing: 22\n"
     "                bottomPadding: 22 + scroll.over\n"
     "                Item { width: 1; height: Math.max(0, scroll.under - 22) }\n"),
    ("PkScrollFade { flick: scroll.contentItem; len: 56 }",
     "PkScrollFade { flick: scroll.contentItem; len: 36 + scroll.over; headLen: scroll.under + 44 }"),
    ("        x: scroll.x - 2; y: scroll.y; width: scroll.width + 4; height: scroll.height\n",
     "        x: scroll.x - 2; y: scroll.y + scroll.under; width: scroll.width + 4; height: scroll.height - scroll.under - scroll.over - 22\n"),
    ("        Flow {\n            visible: view.service === \"chat\" && view.attachments.length > 0\n",
     "        Flow {\n            id: attachFlow\n            visible: view.service === \"chat\" && view.attachments.length > 0\n"),
    # attaching doesn't scroll the thread (it slides under the files); everything else still follows
    ("                if (contentItem && contentItem.contentY >= lastH - availableHeight - 40)\n"
     "                    contentItem.contentY = Math.max(0, contentHeight - availableHeight);\n"
     "                lastH = contentHeight;\n",
     "                var grew = over > lastOver && lastH > 0, slack = Math.max(over, lastOver);\n"
     "                lastOver = over;\n"
     "                if (!grew && contentItem && contentItem.contentY >= lastH - availableHeight - 40 - slack)\n"
     "                    contentItem.contentY = Math.max(0, contentHeight - availableHeight);\n"
     "                lastH = contentHeight;\n"),
    ("        Item {\n            Layout.fillWidth: true\n            readonly property bool on: view.service === \"chat\" && view.shelfOpen && view.images.length > 0\n",
     "        Item {\n            id: shelfBox\n            Layout.fillWidth: true\n            readonly property bool on: view.service === \"chat\" && view.shelfOpen && view.images.length > 0\n"),
]


def apply_v72(out):
    for old, new in V72:
        if out.count(old) != 1:
            print(f"chat-patch: v72 anchor not found ({old.strip()[:40]!r}) - untouched", file=sys.stderr)
            return None
        out = out.replace(old, new)
    return out
# ==== v72 (end) ====


# ==== v78: AI accounts (onboarding when nobody is signed in, error cards, a greyed static Claude logo on the model) ====
V78 = [
    # the model, "Opus": Claude's STATIC logo, greyed (the animated critter is for notifications, the thinking bubble and approval cards only)
    ('                        id: modelRow; anchors.centerIn: parent; spacing: 4\n',
     '                        id: modelRow; anchors.centerIn: parent; spacing: 4\n'
     '                        AiLogo { labId: view.modelLab; grey: true; size: 14; anchors.verticalCenter: parent.verticalCenter }   // panacea-local chat patch v81: the active lab\n'),
    # the chat's state of accounts, "Connect an AI" over the chat while nobody is signed in or a sign-in is running, and the error card
    ('    // v49: the model menu, over the toolbar\'s pill\n',
     r"""    // panacea-local chat patch v78: accounts. AiBackend asks ~/.local/bin/panacea-ai; nobody signed in (twice in a row) -> "Connect an AI"
    AiBackend { id: aiBe; polling: view.visible && view.service === "chat" }
    Rectangle {
        anchors.fill: parent; z: 60; color: "#000"
        visible: view.service === "chat" && aiBe.loaded && (!aiBe.anySignedIn || aiBe.flowState !== "idle")
        MouseArea { anchors.fill: parent; hoverEnabled: true; onWheel: wheel => wheel.accepted = true }
        AiConnect { anchors.fill: parent; sys: view.sys; be: aiBe }
    }
    property var aiErr: null
    // a failed reply, said plainly: signed out / out of credits / offline (anything else stays the plain reply)
    function classifyErr(a) {
        var s = String(a).toLowerCase();
        if (/log ?in|sign ?in|signed out|unauthorized|\b401\b|authenticat|oauth|token.*(expired|invalid)|session (ended|expired)/.test(s))
            return { t: "Claude signed you out", b: "Your session ended. Sign in again to keep going.", f: "Sign in again", fi: "", k: "auth" };
        if (/credit|billing|balance|quota|\b402\b|insufficient/.test(s))
            return { t: "Out of credits", b: "Your Anthropic credits are used up. Top up to continue.", f: "Add credits", fi: "arrow-square-out", k: "credits" };
        if (/offline|network|enotfound|econnrefused|timed out|timeout|unreachable|connection|fetch failed|dns|no output from claude/.test(s))
            return { t: "You're offline", b: "The AI can't be reached. It works again as soon as you're back online.", f: "Try again", fi: "", k: "offline" };
        return null;
    }
    AiErrCard {
        visible: !!view.aiErr && view.service === "chat" && !view.busy
        z: 40; sys: view.sys; lab: "claude"
        x: 12; width: view.width - 24; y: view.height - composer.height - 24 - height
        title: view.aiErr ? view.aiErr.t : ""; body: view.aiErr ? view.aiErr.b : ""; fix: view.aiErr ? view.aiErr.f : ""; fixIcon: view.aiErr ? view.aiErr.fi : ""
        alt: "Open AI settings"
        onFixClicked: {
            var k = view.aiErr.k; view.aiErr = null;
            if (k === "auth") aiBe.login("claude");
            else if (k === "credits") Quickshell.execDetached(["xdg-open", "https://console.anthropic.com/settings/billing"]);
            else { var m = view.sys.islandChatMessages; for (var i = m.length - 1; i >= 0; i--) if (m[i].role === "user") { input.text = m[i].content; break; } input.forceActiveFocus(); }
        }
        onAltClicked: { view.aiErr = null; view.sys.openSettingsAt("ai"); }
    }
    // v49: the model menu, over the toolbar's pill
"""),
    ('        view.busy = false; view.fallbackAnswer = "";\n    }\n',
     '        view.busy = false; view.fallbackAnswer = "";\n'
     '        view.aiErr = String(answer).indexOf("Error:") === 0 ? view.classifyErr(answer) : null;   // panacea-local chat patch v78\n    }\n'),
    ('        if ((!msg && !attachments.length) || busy) return;\n',
     '        if ((!msg && !attachments.length) || busy) return;\n        view.aiErr = null;   // panacea-local chat patch v78\n'),
]
def apply_v78(out):
    for old, new in V78:
        if out.count(old) != 1:
            print(f"chat-patch: v78 anchor not found ({old.strip()[:40]!r}) - untouched", file=sys.stderr)
            return None
        out = out.replace(old, new)
    return out
# ==== v78 (end) ====


def read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def with_motion(p, text):
    """The shell's motion springs (motion-patch.py), applied as the file is written, so a re-run
    never puts a screen back on the old easings."""
    if not p.endswith(".qml") or p.endswith(".pristine"):
        return text
    ns = {"__file__": os.path.join(os.path.dirname(os.path.abspath(__file__)), "motion-patch.py")}
    if not os.path.exists(ns["__file__"]):
        return text
    exec(compile(open(ns["__file__"]).read().replace("\nmain()\n", "\n"), "motion", "exec"), ns)
    out = ns["ease"](text)
    return ns["TAG"] + out if out != text and "panacea-local motion" not in out else out


def write_atomic(p, text):
    # In place, not tmp + rename: Quickshell's file watcher loses a file that is
    # swapped for a new one, and then never reloads the shell.
    text = with_motion(p, text)
    with open(p, "r+" if os.path.exists(p) else "w", encoding="utf-8") as f:
        f.seek(0)
        f.write(text)
        f.truncate()


CHAT_PY = os.path.expanduser("~/.config/panacea/scripts/chat.py")
CHAT_PY_OLD = "urlopen(req,timeout=90)"
CHAT_PY_NEW = "urlopen(req,timeout=None)"   # no limit: a reply runs until it's done (no inline comment: mid-line)
CHAT_PY_V4 = "urlopen(req,timeout=600)"     # the earlier ten-minute limit
CHAT_PY_BROKEN = "urlopen(req,timeout=600)  # panacea-claude: room for approval cards"   # chat-patch v4 bug


def patch_chat_py():
    """The chat script gives up after 90 s; a reply may take long (tasks, approval cards): no limit."""
    try:
        s = read(CHAT_PY)
    except OSError:
        return
    if CHAT_PY_BROKEN in s:
        s = s.replace(CHAT_PY_BROKEN, CHAT_PY_OLD)
        write_atomic(CHAT_PY, s)
        os.chmod(CHAT_PY, 0o755)
    if CHAT_PY_NEW in s:
        return
    if s.count(CHAT_PY_V4) == 1:
        s = s.replace(CHAT_PY_V4, CHAT_PY_OLD)
    if s.count(CHAT_PY_OLD) != 1:
        print("chat-patch: chat.py timeout anchor not found - long tasks may time out", file=sys.stderr)
        return
    write_atomic(CHAT_PY, s.replace(CHAT_PY_OLD, CHAT_PY_NEW))
    os.chmod(CHAT_PY, 0o755)


# Attachments: Panacea's chat.py takes images and UTF-8 text only (5 MB each), and its errors are
# Russian. Here any file goes: images up to 5 MB as images, small text files inline (with their
# path), everything else - video, PDF, archives, any size - as its path, type and size, which
# Claude opens itself (the bridge runs Claude Code). Errors in English.
CHAT_FILES_MARK = "# panacea-claude: any file type"
CHAT_FILES_OLD = """    paths = request.get('files', [])
    if paths and messages:
        parts = [{'type':'text','text':messages[-1]['content']}]
        for raw in paths:
            path = pathlib.Path(raw)
            if not path.is_file() or path.stat().st_size > 5*1024*1024: raise ValueError('Файл недоступен или больше 5 МБ: '+path.name)
            data = path.read_bytes(); mime = mimetypes.guess_type(path.name)[0] or 'application/octet-stream'
            if mime.startswith('image/'):
                parts.append({'type':'image_url','image_url':{'url':'data:'+mime+';base64,'+base64.b64encode(data).decode()}})
            else:
                try: text = data.decode('utf-8')
                except UnicodeDecodeError: raise ValueError('Поддерживаются изображения и текстовые файлы: '+path.name)
                parts.append({'type':'text','text':'Файл '+path.name+':\\n'+text})
        messages[-1]['content'] = parts
"""
CHAT_FILES_NEW = """    paths = request.get('files', [])
    if paths and messages:
        """ + CHAT_FILES_MARK + """: images inline, small text inline, anything else by path
        def size_of(n):
            for unit in ('B', 'KB', 'MB', 'GB'):
                if n < 1024 or unit == 'GB': return (str(n) if unit == 'B' else '%.1f' % n) + ' ' + unit
                n /= 1024
        parts = [{'type':'text','text':messages[-1]['content']}]
        for raw in paths:
            path = pathlib.Path(raw).expanduser()
            if not path.is_file(): raise ValueError('File not found: ' + str(path))
            size = path.stat().st_size; mime = mimetypes.guess_type(path.name)[0] or 'application/octet-stream'
            if mime.startswith('image/') and size <= 5*1024*1024 and mime != 'image/svg+xml':
                parts.append({'type':'image_url','image_url':{'url':'data:'+mime+';base64,'+base64.b64encode(path.read_bytes()).decode()}})
                continue
            text = None
            if size <= 200*1024:
                try: text = path.read_bytes().decode('utf-8')
                except UnicodeDecodeError: text = None
            if text is not None:
                parts.append({'type':'text','text':'[Attached file: ' + str(path) + ']\\n' + text})
            else:
                parts.append({'type':'text','text':'[Attached file: ' + str(path) + ' (' + mime + ', ' + size_of(size) + ')]'})
        messages[-1]['content'] = parts
"""
CHAT_TEXTS = [("'Укажите адрес API и модель в настройках лаунчера'", "'Set the API address and model in the launcher settings'")]


def patch_chat_files():
    try:
        s = read(CHAT_PY)
    except OSError:
        return
    t = s
    if CHAT_FILES_MARK not in t:
        if t.count(CHAT_FILES_OLD) != 1:
            print("chat-patch: chat.py attachment anchor not found - only images and text attach", file=sys.stderr)
        else:
            t = t.replace(CHAT_FILES_OLD, CHAT_FILES_NEW)
    for old, new in CHAT_TEXTS:
        t = t.replace(old, new)
    if t != s:
        write_atomic(CHAT_PY, t)
        os.chmod(CHAT_PY, 0o755)

# v42: a message sent while Claude works goes straight into the run (bridge /v1/inject, like
# typing in the CLI while it works): Claude reads it at its next step, and it shows as your
# bubble in the live timeline where it went in. Only when no run takes it (the run is just
# ending) does it wait in the queue as before.
UX5 = [
    ('    function enqueue(t) { var q = view.queue.slice(); q.push(t); view.queue = q; }\n',
     '    function enqueue(t) { var q = view.queue.slice(); q.push(t); view.queue = q; }\n'
     '    // ' + TAG + ': into the running turn; queued only if no run takes it\n'
     '    property var injecting: []\n'
     '    Process { id: injectProc; property string text: ""; property var files: []\n'
     '        stdout: StdioCollector { onStreamFinished: {\n'
     '            var ok = false; try { ok = JSON.parse(text).injected === true; } catch (e) {}\n'
     '            if (!ok) { view.attachments = view.attachments.concat(injectProc.files); if (injectProc.text) view.enqueue(injectProc.text); }\n'
     '            view.injectNext(); } } }\n'
     '    function injectMsg(t, files) { var q = view.injecting.slice(); q.push({ t: t, f: files || [] }); view.injecting = q; if (!injectProc.running) view.injectNext(); }\n'
     '    function injectNext() {\n'
     '        if (injectProc.running || !view.injecting.length) return;\n'
     '        var q = view.injecting.slice(); var m = q.shift(); view.injecting = q;\n'
     '        injectProc.text = m.t; injectProc.files = m.f;\n'
     '        var cmd = ["python3", "-I", view.ctl, "inject", m.t];\n'
     '        for (var i = 0; i < m.f.length; i++) cmd.push("--file", String(m.f[i]));\n'
     '        injectProc.command = cmd;\n'
     '        injectProc.running = true;\n'
     '        liveFile.reload();\n'
     '    }\n'),
    ('        if (busy && msg) { view.enqueue(msg); input.text = ""; return; }\n',
     '        if (busy && (msg || attachments.length)) {   // ' + TAG + ': the files go with it, as in a normal message\n'
     '            view.injectMsg(msg, attachments.slice()); input.text = ""; attachments = []; return; }\n'),
    ('d: String(o.d || ""), out: String(o.out || ""), err: !!o.err, ',
     'd: String(o.d || ""), out: String(o.out || ""), err: !!o.err, f: String(o.f || ""), '),
    ('required property string d; required property string out; required property bool err; required property bool run',
     'required property string d; required property string out; required property bool err; required property bool run; required property string f'),
    ('detail: d; output: out; failed: err; running: run',
     'detail: d; output: out; failed: err; running: run; files: f'),
    ('detail: String(modelData.d || ""); output: String(modelData.out || ""); failed: !!modelData.err } }',
     'detail: String(modelData.d || ""); output: String(modelData.out || ""); failed: !!modelData.err; files: String(modelData.f || "") } }'),
    ('                    readonly property bool ready: (input.text.trim().length || (!view.busy && view.attachments.length)) > 0\n',
     '                    readonly property bool ready: (input.text.trim().length || view.attachments.length) > 0\n'),
]


# v46: the bridge keeps only the last steps of a long run, so each new step can drop the oldest.
# Matching rows by position then shifted every row by one and re-laid out every message block
# (the text blanked and the view jumped). Rows that fell off the top are now removed from the
# top, so the rest stay exactly as they are.
UX6 = [
    ('        for (var j = 0; j < out.length; j++) {\n',
     '        // ' + TAG + ': steps dropped from the top of a long run: drop the same rows, keep the rest\n'
     '        if (timelineModel.count && out.length) {\n'
     '            var same = function (row, o) { return row.k === o.k && row.t === o.t && row.d === o.d && row.title === o.title; };\n'
     '            if (!same(timelineModel.get(0), out[0])) {\n'
     '                for (var m = 1; m < Math.min(timelineModel.count, 80); m++) {\n'
     '                    if (same(timelineModel.get(m), out[0])) { timelineModel.remove(0, m); break; }\n'
     '                }\n'
     '            }\n'
     '        }\n'
     '        for (var j = 0; j < out.length; j++) {\n'),
]


# ==== v49 (begin): generated section ====
# v49, the redesign picked from the round-1 previews (/tmp/pk/claude-r1): composer-first (no header,
# the controls in the message box), every tool call folded into one live activity line or Claude's plan
# (bridge.py streams its TodoWrite todos and tags subagent steps), tools / files / replies in cards,
# the shimmer on what Claude is doing, the pictures on a shelf with a viewer over the thread, and the
# / picker rich or simple (Settings > Claude > Chat, ~/.config/panacea-claude/chat-ui.json).
V49_PanaceaClaudeSteps_js = r'''.pragma library
// written by chat-patch.py (panacea-claude-bridge)
// What a run's steps (bridge.py's live.json / a reply's timeline) mean for the chat: each tool
// call in words (icon, verb, object), subagents grouped with their own steps, Claude's plan
// (its TodoWrite todos) with the tool calls folded into the phase they belong to, and counts.

var PAST = { Reading: "Read", Running: "Ran", Searching: "Searched", Looking: "Looked", Editing: "Edited",
             Writing: "Wrote", Opening: "Opened", Clicking: "Clicked", Typing: "Typed", Pressing: "Pressed",
             Scrolling: "Scrolled", Taking: "Took", Closing: "Closed", Waiting: "Waited", Checking: "Checked",
             Using: "Used", Fetching: "Fetched", Finding: "Found" };

function home(p) { return String(p).replace(/^\/home\/[^\/]+/, "~"); }

function isAgent(s) {
    if (!s || s.k !== "tool") return false;
    if (s.agent === true) return true;
    var n = String(s.n || "");
    return n === "Agent" || n === "Task" || /^Using (Agent|Task)$/.test(String(s.t || ""));
}

function agentName(s) {
    if (s.agent === true || s.n === "Agent" || s.n === "Task") return String(s.t || "Subagent");
    try { var o = JSON.parse(String(s.d || "{}")); return String(o.description || o.subagent_type || "Subagent"); } catch (e) {}
    return "Subagent";
}

function failed(s) {
    if (!s) return false;
    if (s.k === "tool") return !!s.err;
    if (s.k === "card") return s.decision === "allow" && !s.ok;
    return false;
}

var NOT_BASH = /^(Reading|Searching|Looking|Editing|Writing|Opening|Using|Clicking|Typing|Pressing|Scrolling|Taking|Closing|Waiting|Checking) /;

// -> { icon, verb, obj, red }: red = the object is a command (shown in the red of code)
function describe(s) {
    s = s || {};
    var t = String(s.t || ""), d = String(s.d || ""), n = String(s.n || ""), run = s.k === "tool" && s.done === false, m;
    function v(pres, past) { return run ? pres : past; }
    function words(icon) {
        var w = t.split(" ");
        return { icon: icon, verb: run ? w[0] : (PAST[w[0]] || w[0]), obj: w.slice(1).join(" ").replace(/ in Claude's Zen$/, ""), red: false };
    }
    if (s.k === "card") return { icon: "shield-check", verb: String(s.title || "Approved action"), obj: String(s.body || "").split("\n")[0], red: true };
    if (isAgent(s)) return { icon: "robot", verb: "Agent", obj: agentName(s), red: false };
    if (n === "Bash" || (!n && /^Running /.test(t)) || (!n && d && !NOT_BASH.test(t))) {
        // the command itself when it is short; a long or multi-line one by its description
        // (opening the card shows the whole command)
        var cmd = d || t.replace(/^Running /, ""), desc = /^Running /.test(t) ? "" : t;
        if (desc && (cmd.indexOf("\n") >= 0 || cmd.length > 60)) return { icon: "terminal-window", verb: v("Running", "Ran"), obj: desc, red: false };
        return { icon: "terminal-window", verb: v("Running", "Ran"), obj: cmd.split("\n")[0], red: true };
    }
    if ((m = /^Searching the web: (.*)$/.exec(t))) return { icon: "globe", verb: v("Searching", "Searched"), obj: m[1], red: false };
    if ((m = /^Reading (https?:\/\/\S+)/.exec(t))) return { icon: "globe", verb: v("Reading", "Read"), obj: m[1], red: false };
    if (/^mcp__claudezilla/.test(n) || / in Claude's Zen$| the page|tabs?$|a tab$|a key$|^Pressing /.test(t)) return words("browser");
    if ((m = /^Reading (.*)$/.exec(t))) return { icon: "file-text", verb: v("Reading", "Read"), obj: home(m[1]), red: false };
    if ((m = /^Searching files for (.*)$/.exec(t))) {
        var inp = / in (.*)$/.exec(d);
        return { icon: "magnifying-glass", verb: v("Searching", "Searched"), obj: '"' + m[1] + '"' + (inp ? " in " + home(inp[1]) : ""), red: false };
    }
    if ((m = /^Looking for (.*)$/.exec(t))) return { icon: "magnifying-glass", verb: v("Looking for", "Looked for"), obj: m[1], red: false };
    if ((m = /^Editing (.*)$/.exec(t))) return { icon: "pencil-simple", verb: v("Editing", "Edited"), obj: home(m[1]), red: false };
    if ((m = /^Writing (.*)$/.exec(t))) return { icon: "pencil-simple", verb: v("Writing", "Wrote"), obj: home(m[1]), red: false };
    if ((m = /^Using (.*)$/.exec(t))) return { icon: "lightning", verb: v("Using", "Used"), obj: m[1].replace(/^mcp__/, "").replace(/__/g, " · "), red: false };
    return words("lightning");
}

function base(p) { p = String(p).replace(/\/+$/, ""); return p.slice(p.lastIndexOf("/") + 1) || p; }
function clip(x, n) { x = String(x).replace(/\s+/g, " ").trim(); return x.length > n ? x.slice(0, n - 1) + "…" : x; }
// what the live line says: one short, human phrase - never a raw command
function phrase(s) {
    s = s || {};
    var t = String(s.t || ""), n = String(s.n || ""), d = String(s.d || ""), m;
    if (isAgent(s)) return "Waiting on the agent: " + clip(agentName(s), 40);
    if (n === "Bash" || (!n && /^Running /.test(t)) || (!n && d && !NOT_BASH.test(t))) {
        var desc = /^Running /.test(t) ? "" : t;
        return desc && desc.length <= 48 && desc.indexOf("\n") < 0 ? desc : "Running a shell command";
    }
    if (/^Searching the web: /.test(t)) return "Searching the web";
    if ((m = /^Reading (https?:\/\/[^\/\s]+)/.exec(t))) return "Reading " + m[1].replace(/^https?:\/\/(www\.)?/, "");
    if (/^mcp__claudezilla/.test(n) || / in Claude's Zen$| the page|tabs?$|a tab$|a key$|^Pressing /.test(t)) return clip(t.replace(/ in Claude's Zen$/, "").replace(/^Opening https?:\/\/(www\.)?([^\/\s]+).*/, "Opening $2"), 44);
    if ((m = /^Reading (.*)$/.exec(t))) return "Reading " + clip(base(m[1]), 36);
    if (/^Searching files for /.test(t)) return "Searching files";
    if (/^Looking for /.test(t)) return "Looking for files";
    if ((m = /^Editing (.*)$/.exec(t))) return "Editing " + clip(base(m[1]), 36);
    if ((m = /^Writing (.*)$/.exec(t))) return "Writing " + clip(base(m[1]), 36);
    if ((m = /^Using (.*)$/.exec(t))) return "Using " + clip(m[1].replace(/^mcp__/, "").replace(/__/g, " "), 36);
    return clip(t, 44) || "Working";
}

function action(s) {
    var x = describe(s);
    return (x.verb + " " + x.obj).trim();
}

// the run, organised: main rows (tools, approved actions, subagents as one row each, and Claude's
// interim remarks as dim notes), the plan's phases (2+ todos) with their rows, counts, what is
// happening right now and the latest remark (the live line's caption). A subagent's own steps and
// remarks (bridge "p") go under its row. The old bridge didn't tag them: whatever comes after a
// subagent that is still running is taken as its own.
// v53: the live line's caption - the main agent's latest remark, only while a tool it started
// after that remark is running; one line. A remark with nothing after it is the reply (shown as the reply, not here);
// one followed by finished tools is history.
function caption(steps) {
    steps = steps || [];
    var L = steps.length - 1;
    while (L >= 0 && (!steps[L] || steps[L].p || steps[L].k === "think")) L--;
    if (L >= 0 && steps[L].k === "text") return String(steps[L].t || "");   // v54: just said, not settled yet
    if (L < 0 || steps[L].k !== "tool" || steps[L].done !== false || isAgent(steps[L])) return "";
    for (var q = L - 1; q >= 0; q--) {
        var x = steps[q] || {};
        if (x.p || x.k === "think") continue;
        if (x.k === "text") return String(x.t || "");
        if (x.k !== "tool") return "";
    }
    return "";
}

function build(steps, todos) {
    steps = steps || []; todos = todos || [];
    var agents = {}, main = [], n = 0, err = 0, nAgents = 0, i, s, note = "";
    for (i = 0; i < steps.length; i++) {
        s = steps[i];
        if (isAgent(s) && s.id && !agents[s.id]) agents[s.id] = { step: s, kids: [], name: agentName(s), err: 0, running: s.done === false, note: "" };
    }
    var tagged = false;
    for (i = 0; i < steps.length; i++) if (steps[i] && steps[i].p) { tagged = true; break; }
    var seen = {}, open = null, lastPh;
    for (i = 0; i < steps.length; i++) {
        s = steps[i];
        if (!s || (s.k !== "tool" && s.k !== "card" && s.k !== "text")) continue;
        if (isAgent(s)) {
            if (!s.id || seen[s.id]) continue;
            seen[s.id] = true; nAgents++;
            if (s.ph !== undefined && s.ph !== null) lastPh = s.ph;
            main.push({ agent: agents[s.id], ph: lastPh });
            if (!tagged && s.done === false) open = agents[s.id];
            continue;
        }
        var owner = s.p && agents[s.p] ? agents[s.p] : (!tagged && open && !s.p ? open : null);
        if (owner) {
            owner.kids.push(s);
            if (s.k === "text") owner.note = String(s.t || "");
            else { n++; if (failed(s)) { err++; owner.err++; } }
            continue;
        }
        if (s.p) continue;                         // a subagent's remark whose row fell off: never the main thread
        if (s.ph !== undefined && s.ph !== null) lastPh = s.ph;
        if (s.k === "text") { note = String(s.t || ""); main.push({ note: s, ph: lastPh }); continue; }
        n++;
        if (failed(s)) err++;
        main.push({ step: s, ph: lastPh });
    }
    // right now: the main thread's running tool; else a running subagent's ("name · action")
    var act = "", agentAct = "";
    for (i = steps.length - 1; i >= 0; i--) {
        s = steps[i];
        if (!s || s.k !== "tool" || s.done !== false || isAgent(s)) continue;
        var ow = null;
        for (var id0 in agents) if (agents[id0].kids.indexOf(s) >= 0) { ow = agents[id0]; break; }
        if (ow) { if (!agentAct) agentAct = "Agent · " + phrase(s); continue; }
        act = phrase(s); break;
    }
    if (!act && !agentAct) {
        for (var id in agents) if (agents[id].running) { agentAct = phrase(agents[id].step); break; }
    }
    var running = [];
    for (var a in agents) if (agents[a].running) running.push(agents[a]);
    for (var r = 0; r < running.length; r++) {
        var cur = "";
        for (var k = running[r].kids.length - 1; k >= 0; k--) if (running[r].kids[k].k === "tool" && running[r].kids[k].done === false) { cur = phrase(running[r].kids[k]); break; }
        running[r].action = cur || "Thinking";
    }
    var phases = [];
    if (todos.length >= 2) {
        for (var j = 0; j < todos.length; j++)
            phases.push({ title: String(todos[j].t || ""), active: String(todos[j].a || ""), status: String(todos[j].s || ""), items: [], n: 0, agents: 0, err: 0 });
        for (var q = 0; q < main.length; q++) {
            var ph = main[q].ph;
            ph = (ph === undefined || ph === null) ? 0 : Math.max(0, Math.min(phases.length - 1, ph));
            var P = phases[ph];
            P.items.push(main[q]);
            if (main[q].agent) { P.agents++; P.err += main[q].agent.err; for (var z = 0; z < main[q].agent.kids.length; z++) if (main[q].agent.kids[z].k !== "text") P.n++; }
            else if (main[q].step) { P.n++; if (failed(main[q].step)) P.err++; }
        }
    }
    var tools = 0;
    for (var w = 0; w < main.length; w++) if (!main[w].note) tools++;
    return { main: main, phases: phases, n: n, err: err, agents: nAgents, action: act || agentAct, running: running,
             note: caption(steps), tools: tools };
}

function fmt(secs) {
    secs = Math.max(0, Math.floor(secs));
    var m = Math.floor(secs / 60), s = secs % 60;
    return m ? m + "m " + (s < 10 ? "0" : "") + s + "s" : s + "s";
}

// ---- v52: a turn you wrote into while it ran is several exchanges, not one run.
// Each message of yours ("you" step) closes the work before it: that work folds to its own
// summary, the remark Claude made right before your message (after its last tool) is its
// reply, your message a bubble, and a new run starts after it. Only remarks followed by more
// tools in the same stretch are interim.
function youKey(s) { return String((s && s.t) || "").replace(/\s+/g, " ").trim().slice(0, 200); }
function trailingReply(acc) {
    // the main agent's remarks after its last tool (subagent remarks, thinking skipped)
    var i = acc.length, txt = [];
    while (i > 0) {
        var s = acc[i - 1] || {};
        if (s.k === "think" || s.p) { i--; continue; }
        if (s.k !== "text") break;
        txt.unshift(String(s.t || "")); i--;
    }
    var rest = [];
    for (var j = 0; j < acc.length; j++) if (j < i || acc[j].k === "think" || acc[j].p) rest.push(acc[j]);
    return { steps: rest, reply: txt.join("\n\n").trim() };
}
// marks: remarks already shown as a reply (by key). v54: once a reply, always a reply - even when
// more work follows it in the same turn (a hand-back, a task notice, more tools), it closes its
// stretch like a message of yours would, so nothing that was shown as a reply disappears again.
function segments(steps, marks) {
    steps = steps || []; marks = marks || {};
    var closed = [], acc = [];
    for (var i = 0; i < steps.length; i++) {
        var s = steps[i] || {};
        if (s.k === "text" && !s.p && marks[youKey(s)]) {
            acc.push(s);
            var tm = trailingReply(acc);
            closed.push({ steps: tm.steps, reply: tm.reply, you: null });
            acc = [];
        } else if (s.k === "you") {
            var tr = trailingReply(acc);
            closed.push({ steps: tr.steps, reply: tr.reply, you: { t: String(s.t || ""), f: String(s.f || "") } });
            acc = [];
        } else acc.push(s);
    }
    return { closed: closed, cur: acc };
}
// stored stretches + ones seen now: the same message of yours is the same stretch (the live
// window may have lost the start of one: the longer copy wins); new ones are added in order
function segKey(g) { return g.you && g.you.t ? "y:" + youKey(g.you) : "r:" + youKey({ t: g.reply }); }
function mergeSegs(a, b) {
    var out = (a || []).slice(), from = 0;
    for (var i = 0; i < (b || []).length; i++) {
        var k = segKey(b[i]), hit = -1;
        for (var j = from; j < out.length; j++) if (segKey(out[j]) === k) { hit = j; break; }
        if (hit < 0) { out.push(b[i]); from = out.length; continue; }
        var o = out[hit], n = b[i];
        if ((n.steps || []).length > (o.steps || []).length || (!o.reply && n.reply))
            out[hit] = { steps: (n.steps || []).length >= (o.steps || []).length ? n.steps : o.steps, reply: n.reply || o.reply, you: n.you };
        from = hit + 1;
    }
    return out;
}
function spanSecs(steps) {
    var a = -1, b = -1;
    for (var i = 0; i < (steps || []).length; i++) if (steps[i].ts !== undefined) { if (a < 0) a = steps[i].ts; b = steps[i].ts; }
    return a >= 0 && b > a ? b - a : -1;
}

// ---- v54: the thread, like Claude Code's own: every remark of the main agent is a message, in
// order, never folded or reclassified; the tool steps between two of them fold into one work
// block right where they happened; your messages are bubbles. A subagent's steps and remarks
// go into the block that holds its Agent row.
function stepKey(s) {
    if (!s) return "";
    if ((s.k === "tool" || s.k === "card") && s.id) return "call:" + s.id;   // v90: a tool turned into an approval card is the same step (no ghost trailing work)
    if (s.k === "tool" || s.k === "card") return s.k + ":" + youKey(s);
    if (s.k === "text" && s.id) return "text:" + s.id;      // v83: a remark that grows while it streams (other labs) is one step, not one per snapshot
    return s.k + ":" + (s.p || "") + ":" + youKey(s);
}
// everything seen so far + the bridge's current window (which may have dropped older steps):
// steps already known are updated in place, new ones go where the window has them
function mergeSteps(S, W) {
    function keep(x) { return x && x.k !== "think"; }
    var out = (S || []).filter(keep); W = (W || []).filter(keep);
    if (!W.length) return out;
    if (!out.length) return W;
    var where = {};
    for (var i = 0; i < out.length; i++) { var k = stepKey(out[i]); (where[k] = where[k] || []).push(i); }
    function find(k, after) { var a = where[k]; if (!a) return -1; for (var q = 0; q < a.length; q++) if (a[q] > after) return a[q]; return -1; }
    var pos = out.length - 1;
    for (var j = 0; j < W.length; j++) { var f = find(stepKey(W[j]), -1); if (f >= 0) { pos = f - 1; break; } }
    var res = out.slice(0, pos + 1), rest = out.slice(pos + 1), ri = 0;
    for (var w = 0; w < W.length; w++) {
        var kw = stepKey(W[w]), hit = -1;
        for (var r = ri; r < rest.length; r++) if (stepKey(rest[r]) === kw) { hit = r; break; }
        if (hit >= 0) { for (var c = ri; c < hit; c++) res.push(rest[c]); ri = hit + 1; }
        res.push(W[w]);
    }
    for (; ri < rest.length; ri++) res.push(rest[ri]);
    return res;
}
function blocks(steps, answer) {
    var out = [], work = null, byAgent = {}, cardIds = {};
    steps = steps || [];
    for (var c = 0; c < steps.length; c++) if (steps[c] && steps[c].k === "card" && steps[c].id) cardIds[steps[c].id] = true;
    for (var i = 0; i < steps.length; i++) {
        var s = steps[i];
        if (!s || s.k === "think") continue;
        if (s.k === "tool" && s.id && cardIds[s.id]) continue;   // v90: drop stale pre-approval tool duplicate when its card exists
        if (s.k === "text" && !s.p) { work = null; out.push({ k: "text", t: String(s.t || ""), key: stepKey(s) }); continue; }
        if (s.k === "you") { work = null; out.push({ k: "you", t: String(s.t || ""), f: String(s.f || ""), key: stepKey(s) }); continue; }
        var into = s.p && byAgent[s.p] ? byAgent[s.p] : null;
        if (!into) { if (!work) { work = { k: "work", steps: [], key: "w:" + stepKey(s) }; out.push(work); } into = work; }
        into.steps.push(s);
        if (isAgent(s) && s.id) byAgent[s.id] = into;
    }
    var a = String(answer || "").trim();      // the final reply is the message itself: not twice
    while (a && out.length && out[out.length - 1].k === "text") {     // v85: also a streamed first part of it ("This")
        var lt = out[out.length - 1].t.trim();
        if (lt === a || (lt && a.indexOf(lt) === 0)) out.pop(); else break;
    }
    if (a) {   // v90: also drop an earlier streamed prefix of the final reply if a trailing housekeeping tool landed after it
        out = out.filter(function (b) {
            if (b.k !== "text") return true;
            var bt = b.t.trim();
            return !(bt === a || (bt.length >= 24 && a.indexOf(bt) === 0));
        });
    }
    return out;
}
'''

V49_PanaceaClaudeShimmer_qml = r'''import QtQuick

// written by chat-patch.py (panacea-claude-bridge)
// One line of text with a light band sweeping through it, like current AI apps show "Thinking":
// grey letters, a soft white highlight passing left to right (1.5 s sweep, 0.7 s rest). A new
// text cross-fades in. Reduce motion (Settings > Motion): plain text, nothing moves.
// The band is the same text in white, seen through a row of thin clipped slices whose opacity
// rises and falls (a soft edge without shaders or masks, so it shows the same everywhere).
Item {
    id: sh
    property var sys
    property string text: ""
    property int size: 12
    property bool bold: false
    property bool running: true
    property color base: Qt.rgba(1, 1, 1, 0.42)
    property color glow: "#ffffff"
    property color rest: Qt.rgba(1, 1, 1, 0.75)      // v57: the text when nothing moves
    Behavior on base { ColorAnimation { duration: 160 } }
    Behavior on glow { ColorAnimation { duration: 160 } }
    Behavior on rest { ColorAnimation { duration: 160 } }
    property string family: sys ? sys.fontFam : "monospace"
    readonly property bool still: !sys || !!sys.noMotion
    readonly property bool moving: running && !still && visible && text.length > 0
    implicitWidth: baseText.implicitWidth
    implicitHeight: baseText.implicitHeight
    property real prog: 0            // 0: the band wholly before the text, 1: wholly past its end
    // v54: in pixels, from the text's real width - the band always leaves it fully (a short word
    // like "Thinking" kept a sliver of glow on its last letter while resting)
    readonly property real textW: Math.min(sh.width, baseText.implicitWidth)
    readonly property real cx: -sh.bandW / 2 - 2 + sh.prog * (sh.textW + sh.bandW + 4)
    readonly property real bandW: Math.max(40, Math.min(140, sh.textW * 0.6))

    Item {
        id: content
        width: sh.width; height: sh.height
        Text {
            id: baseText
            width: parent.width; height: parent.height
            verticalAlignment: Text.AlignVCenter
            text: sh.text; textFormat: Text.PlainText; elide: Text.ElideRight; maximumLineCount: 1
            color: sh.moving ? "#ffffff" : sh.rest
            font { family: sh.family; pixelSize: sh.size; weight: sh.bold ? Font.DemiBold : Font.Normal }
        }
        ShaderEffectSource {
            id: shimSrc
            sourceItem: sh.moving ? baseText : null
            hideSource: sh.moving
            live: true
            smooth: false
        }
        Loader {
            anchors.fill: parent
            active: sh.moving
            sourceComponent: ShaderEffect {
                anchors.fill: parent
                property var source: shimSrc
                property real cx: sh.cx
                property real halfW: sh.bandW / 2
                property real itemW: content.width
                property color baseCol: sh.base
                property color glowCol: sh.glow
                fragmentShader: Qt.resolvedUrl("PkShimmer.frag.qsb")
            }
        }
    }
    SequentialAnimation on prog {
        running: sh.moving
        loops: Animation.Infinite
        NumberAnimation { from: 0; to: 1; duration: 1500; easing.type: Easing.InOutSine }
        PauseAnimation { duration: 700 }
    }
    // a new phrase cross-fades in, rising a little
    onTextChanged: if (!still) swap.restart()
    ParallelAnimation {
        id: swap
        NumberAnimation { target: content; property: "opacity"; from: 0.55; to: 1; duration: 220; easing.type: Easing.OutCubic }
        NumberAnimation { target: content; property: "y"; from: 3; to: 0; duration: 220; easing.type: Easing.OutCubic }
    }
}
'''

V49_PanaceaClaudeTool_qml = r'''import QtQuick
import "PanaceaClaudeSteps.js" as Steps

// written by chat-patch.py (panacea-claude-bridge)
// One step of the work. A tool call is a quiet line - icon, what it did ("Ran", "Read",
// "Edited"...) and on what (a command in a soft code red, a path or query in grey), a faint check
// when done, or a red dot and the error's first line in muted red. No surface of its own.
// Only an approved action (k "card": "allowed · done") keeps the card. A click opens what it ran
// and what came back.
Item {
    id: tc
    property var sys
    readonly property var t: sys.pk
    property var step: ({})
    property real r: 14
    property bool open: false
    readonly property string k: String(step.k || "")
    readonly property bool running: k === "tool" && step.done === false
    readonly property bool failed: Steps.failed(step)
    readonly property var info: Steps.describe(step)
    readonly property string detail: k === "card" ? String(step.body || "") : String(step.d || "")
    readonly property string output: String(step.out || "")
    readonly property bool card: k === "card"
    readonly property bool canOpen: detail.length > 0 || output.length > 0
    readonly property string rightText: k === "card"
        ? (step.decision === "allow" ? (step.ok ? "allowed · done" : "allowed · failed") : step.decision === "deny" ? "denied" : "no answer")
        : (failed ? output.split("\n").filter(function (x) { return x.trim().length > 0; })[0] || "error" : "")
    implicitHeight: box.height
    height: implicitHeight

    Rectangle {
        id: box
        width: parent.width
        height: row.height + (tc.open ? body.height + 6 : 0)
        radius: tc.card ? tc.r : 6
        color: tc.card ? tc.t.surface : "transparent"   // no hover wash
        clip: true
        Behavior on color { ColorAnimation { duration: tc.t.dFast } }
        Behavior on height { NumberAnimation { duration: tc.t.dBase; easing.type: Easing.OutCubic } }

        Item {
            id: row
            width: parent.width; height: tc.card ? 32 : 24
            PkIcon {
                id: ic
                x: tc.card ? 11 : 4; anchors.verticalCenter: parent.verticalCenter
                visible: !tc.failed
                sys: tc.sys; name: tc.info.icon; size: tc.card ? tc.t.iXs : tc.t.iXs - 2
                color: tc.card ? tc.t.soft : tc.t.faint
            }
            Rectangle {      // failed: a red dot in the icon's place
                visible: tc.failed
                x: tc.card ? 15 : 7; anchors.verticalCenter: parent.verticalCenter
                width: 6; height: 6; radius: 3; color: tc.t.accent
            }
            Text {
                id: verb
                x: tc.card ? 33 : 24; anchors.verticalCenter: parent.verticalCenter
                width: Math.min(implicitWidth, parent.width * 0.45)
                elide: Text.ElideRight; textFormat: Text.PlainText
                text: tc.info.verb
                color: tc.card ? tc.t.fg : tc.t.soft
                font { family: tc.t.font; pixelSize: tc.card ? tc.t.tLabel : tc.t.tCaption + 1; weight: tc.card ? Font.DemiBold : Font.Normal }
            }
            Text {
                id: obj
                anchors.left: verb.right; anchors.leftMargin: 8
                anchors.right: right.left; anchors.rightMargin: 10
                anchors.verticalCenter: parent.verticalCenter
                elide: Text.ElideMiddle; maximumLineCount: 1; textFormat: Text.PlainText
                text: tc.info.obj
                color: tc.card ? (tc.failed ? tc.t.accentText : tc.info.red ? tc.t.codeAccent : tc.t.muted)
                               : tc.failed ? Qt.rgba(1, 0.48, 0.5, 0.72) : tc.info.red ? Qt.rgba(tc.t.codeAccent.r, tc.t.codeAccent.g, tc.t.codeAccent.b, 0.75) : tc.t.faint
                font { family: tc.t.font; pixelSize: tc.card ? tc.t.tLabel : tc.t.tCaption + 1 }
            }
            Item {
                id: right
                anchors.right: parent.right; anchors.rightMargin: tc.card ? 11 : 6
                anchors.verticalCenter: parent.verticalCenter
                height: 16
                // v52: the text's natural width from TextMetrics (an elided Text's implicitWidth follows its width: a loop)
                width: tc.running ? 8 : rt.visible ? Math.min(Math.ceil(rtm.advanceWidth) + 1, row.width * 0.38) : 14
                TextMetrics { id: rtm; text: tc.rightText; font: rt.font }
                Rectangle {          // running: a soft pulse
                    anchors.centerIn: parent; width: 6; height: 6; radius: 3
                    visible: tc.running; color: tc.t.fg
                    SequentialAnimation on opacity {
                        running: tc.running && !tc.t.still; loops: Animation.Infinite
                        NumberAnimation { to: 0.2; duration: 650; easing.type: Easing.InOutSine }
                        NumberAnimation { to: 1; duration: 650; easing.type: Easing.InOutSine }
                    }
                }
                Text {
                    id: rt
                    anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
                    width: parent.width
                    visible: !tc.running && tc.rightText.length > 0
                    horizontalAlignment: Text.AlignRight
                    elide: Text.ElideRight; maximumLineCount: 1; textFormat: Text.PlainText
                    text: tc.rightText
                    color: tc.failed ? (tc.card ? tc.t.accentText : Qt.rgba(1, 0.48, 0.5, 0.7)) : tc.t.muted
                    font { family: tc.t.font; pixelSize: tc.t.tCaption }
                }
                PkIcon {
                    anchors.centerIn: parent
                    visible: !tc.running && !rt.visible
                    sys: tc.sys; name: "check"; size: tc.t.iXs - (tc.card ? 1 : 3)
                    color: tc.card ? tc.t.muted : tc.t.faint; opacity: tc.card ? 1 : 0.7
                }
            }
            MouseArea {
                id: ma
                anchors.fill: parent; hoverEnabled: true
                enabled: tc.canOpen
                cursorShape: tc.canOpen ? Qt.PointingHandCursor : Qt.ArrowCursor
                onClicked: tc.open = !tc.open
            }
        }
        Rectangle {
            id: body
            x: tc.card ? 6 : 24; y: row.height
            width: parent.width - x - 6; height: bodyCol.implicitHeight + 16
            visible: tc.open
            radius: Math.max(6, tc.r - 6)
            color: tc.t.scrim
            Column {
                id: bodyCol
                x: 10; y: 8; width: parent.width - 20; spacing: tc.t.s2
                TextEdit {
                    visible: tc.detail.length > 0
                    width: parent.width; readOnly: true; selectByMouse: true
                    wrapMode: TextEdit.WrapAnywhere; textFormat: TextEdit.PlainText
                    text: tc.detail; color: tc.failed ? tc.t.accentText : tc.info.red ? tc.t.codeAccent : tc.t.fg
                    selectionColor: tc.t.selectionAccent; selectedTextColor: tc.t.fg
                    font { family: tc.t.font; pixelSize: tc.t.tCaption }
                }
                TextEdit {
                    visible: tc.output.length > 0
                    width: parent.width; readOnly: true; selectByMouse: true
                    wrapMode: TextEdit.WrapAnywhere; textFormat: TextEdit.PlainText
                    text: tc.output; color: tc.failed ? tc.t.accentText : tc.t.soft
                    selectionColor: tc.t.selectionAccent; selectedTextColor: tc.t.fg
                    font { family: tc.t.font; pixelSize: tc.t.tCaption }
                }
            }
        }
    }
}
'''

V49_PanaceaClaudeAgent_qml = r'''import QtQuick
import "PanaceaClaudeSteps.js" as Steps

// written by chat-patch.py (panacea-claude-bridge)
// A subagent: one grouped line, never mixed into the main list. "Agent  what it does   3 steps ›";
// while it works, its own live line under it (its current action, shimmering). Opened, its own
// steps and remarks, quiet lines indented under it.
Item {
    id: ag
    property var sys
    readonly property var t: sys.pk
    property var a: ({ step: {}, kids: [], name: "" })
    property real r: 14
    property real started: 0        // the run's start (epoch s), for this agent's time
    property real now: 0
    property bool open: false
    readonly property bool running: !!(a.step && a.step.done === false)
    readonly property var kids: a.kids || []
    readonly property int nTools: kids.filter(function (k) { return k.k !== "text"; }).length
    // its live line: the tool it runs, else its latest sentence
    readonly property string current: {
        for (var i = kids.length - 1; i >= 0; i--) if (kids[i].k === "tool" && kids[i].done === false) return Steps.phrase(kids[i]);
        if (a.note) return String(a.note).replace(/\s+/g, " ").trim();
        return "Thinking";
    }
    readonly property real since: a.step && a.step.ts !== undefined && started > 0 ? Math.max(0, now - started - a.step.ts) : -1
    implicitHeight: box.height
    height: implicitHeight

    Rectangle {
        id: box
        width: parent.width
        height: head.height + (ag.running ? liveRow.height : 0) + (ag.open && ag.kids.length ? kidCol.height + 4 : 0)
        radius: 6
        color: "transparent"   // no hover wash
        clip: true
        Behavior on color { ColorAnimation { duration: ag.t.dFast } }
        Behavior on height { NumberAnimation { duration: ag.t.dBase; easing.type: Easing.OutCubic } }
        Item {
            id: head
            width: parent.width; height: 26
            PkIcon { x: 4; anchors.verticalCenter: parent.verticalCenter; sys: ag.sys; name: "robot"; size: ag.t.iXs - 2; color: ag.t.muted }
            Text {
                id: lbl
                x: 24; anchors.verticalCenter: parent.verticalCenter
                text: "Agent"; color: ag.t.soft
                font { family: ag.t.font; pixelSize: ag.t.tCaption + 1; weight: Font.DemiBold }
            }
            Text {
                anchors.left: lbl.right; anchors.leftMargin: 8
                anchors.right: meta.left; anchors.rightMargin: 10
                anchors.verticalCenter: parent.verticalCenter
                elide: Text.ElideRight; textFormat: Text.PlainText
                text: ag.a.name || "Subagent"; color: ag.t.muted
                font { family: ag.t.font; pixelSize: ag.t.tCaption + 1 }
            }
            Row {
                id: meta
                anchors.right: parent.right; anchors.rightMargin: 6
                anchors.verticalCenter: parent.verticalCenter
                spacing: 6
                Rectangle { visible: (ag.a.err || 0) > 0; width: 6; height: 6; radius: 3; color: ag.t.accent; anchors.verticalCenter: parent.verticalCenter }
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    text: ag.nTools + (ag.nTools === 1 ? " step" : " steps")
                    color: ag.t.faint; font { family: ag.t.font; pixelSize: ag.t.tCaption }
                }
                PkIcon {
                    anchors.verticalCenter: parent.verticalCenter
                    visible: ag.kids.length > 0
                    sys: ag.sys; name: "caret-right"; size: ag.t.iXs - 3; color: ag.t.muted
                    rotation: ag.open ? 90 : 0
                    Behavior on rotation { NumberAnimation { duration: ag.t.dBase; easing.type: Easing.OutCubic } }
                }
            }
            MouseArea {
                id: ma
                anchors.fill: parent; hoverEnabled: true
                enabled: ag.kids.length > 0
                cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
                onClicked: ag.open = !ag.open
            }
        }
        Component { id: kidTool
            PanaceaClaudeTool { width: parent ? parent.width : 0; sys: ag.sys; step: parent ? parent.kid : ({}); r: Math.max(8, ag.r - 4) } }
        Component { id: kidNote      // its remarks, dim, in order
            Text { width: parent ? parent.width : 0; leftPadding: 24; rightPadding: 6; topPadding: 3; bottomPadding: 3
                   text: parent ? String(parent.kid.t || "") : ""; textFormat: Text.PlainText; wrapMode: Text.Wrap
                   maximumLineCount: 6; elide: Text.ElideRight
                   color: ag.t.muted; font { family: ag.t.font; pixelSize: ag.t.tCaption } } }
        Item {      // its own live line
            id: liveRow
            y: head.height - 4
            visible: ag.running
            width: parent.width; height: 22
            PanaceaClaudeShimmer {
                x: 24; width: parent.width - x - liveMeta.width - 22; height: 18
                anchors.verticalCenter: parent.verticalCenter
                sys: ag.sys; text: ag.current; size: ag.t.tCaption + 1
            }
            Text {
                id: liveMeta
                anchors.right: parent.right; anchors.rightMargin: 6; anchors.verticalCenter: parent.verticalCenter
                visible: ag.since >= 0
                text: ag.since >= 0 ? Steps.fmt(ag.since) : ""
                color: ag.t.faint; font { family: ag.t.font; pixelSize: ag.t.tCaption }
            }
        }
        Column {
            id: kidCol
            x: 20; y: head.height + (ag.running ? liveRow.height : 0)
            width: parent.width - 20; spacing: 0
            visible: ag.open
            Repeater {
                model: ag.open ? ag.kids : []
                delegate: Loader {
                    required property var modelData
                    width: kidCol.width
                    property var kid: modelData
                    sourceComponent: modelData.k === "text" ? kidNote : kidTool
                }
            }
        }
    }
}
'''

V49_PanaceaClaudeActivity_qml = r'''import QtQuick
import "PanaceaClaudeSteps.js" as Steps

// written by chat-patch.py (panacea-claude-bridge)
// How Claude's work shows in the chat - never a row per tool call.
//  working: ONE live line: the pixel Claude, the current action with a light sweeping through it,
//           the step count (a red dot + "1 warning" if something failed) and the time at the
//           right; › opens the history inline. With a plan (Claude's TodoWrite todos, 2+), its
//           phases sit under the line, the live one marked, and the tool calls fold into the
//           phase they belong to. A subagent is one grouped card with its own live line.
//  done:    folds to one summary row: "Worked 1m 20s · 10 steps · 1 agent · ● 1 warning ›",
//           which opens to the same history.
Item {
    id: ac
    property var sys
    readonly property var t: sys.pk
    property var steps: []
    property var todos: []
    property bool live: false
    property real started: 0          // epoch seconds (bridge), while working
    property real secs: -1            // how long it took, once done (-1: not known)
    property int nOverride: -1
    property int errOverride: -1
    property int agentsOverride: -1
    property string mood: "thinking"  // thinking | working | waiting (a card needs you)
    property bool open: false
    property var imageOpener: null    // v51: pictures in its remarks open in the chat's viewer
    property real r: 20
    property real now: Date.now() / 1000
    Timer { interval: 1000; repeat: true; running: ac.live && ac.visible; triggeredOnStart: true; onTriggered: ac.now = Date.now() / 1000 }

    readonly property var m: Steps.build(steps, todos)
    readonly property bool plan: m.phases.length >= 2
    readonly property int nSteps: Math.max(nOverride, m.n)
    readonly property int nErr: Math.max(errOverride, m.err)
    readonly property int nAgents: Math.max(agentsOverride, m.agents)
    readonly property real elapsed: live ? (started > 0 ? Math.max(0, now - started) : -1) : secs
    readonly property bool hasHistory: m.main.length > 0
    readonly property bool empty: !live && !hasHistory
    readonly property string actionText: mood === "waiting" ? "Waiting for you" : (m.action || "Thinking")
    readonly property bool boxed: open || (live && plan) || (live && m.running.length > 1)
    readonly property string metaText: {
        var p = [];
        if (nSteps > 0) p.push(nSteps + (nSteps === 1 ? " step" : " steps"));
        if (!live && nAgents > 0) p.push(nAgents + (nAgents === 1 ? " agent" : " agents"));
        return p.join(" · ");
    }
    implicitHeight: col.implicitHeight + (boxed ? 6 : 0)
    height: implicitHeight
    Behavior on implicitHeight { enabled: !ac.t.still; NumberAnimation { duration: ac.t.dBase; easing.type: Easing.OutCubic } }

    // the surface: the whole block when open / planned, else (done) a pill around the summary
    Rectangle {
        width: ac.boxed ? ac.width : head.contentW + 22
        height: head.height
        radius: ac.boxed ? 8 : height / 2
        // v51: no filled surfaces - typography and space carry it; a faint wash only on hover
        color: "transparent"   // v57: no hover wash - the text turns white instead
    }

    Column {
        id: col
        width: parent.width
        spacing: 0
        // ---- the line: live action, or the summary
        Item {
            id: head
            width: parent.width; height: 30
            readonly property real lx: ac.live ? 1 : 8
            readonly property real contentW: (ac.live ? critter.width + 10 + shim.implicitWidth : sumIcon.width + 8 + sum.implicitWidth)
                                             + (ac.hasHistory ? 22 : 0)
            PanaceaClaudeCritter {
                id: critter
                visible: ac.live
                x: head.lx; anchors.verticalCenter: parent.verticalCenter
                px: 2; mood: ac.mood
            }
            PanaceaClaudeShimmer {
                id: shim
                visible: ac.live
                x: critter.x + critter.width + 10
                width: Math.min(implicitWidth + 2, metaRow.x - x - 10); height: 20
                anchors.verticalCenter: parent.verticalCenter
                sys: ac.sys; text: ac.actionText; size: ac.t.tLabel
                running: ac.mood !== "waiting"
                // v57: hovered, the letters go white and the band through them turns dark grey
                readonly property bool hot: headMa.containsMouse
                base: hot ? ac.t.fg : Qt.rgba(1, 1, 1, 0.42)
                glow: hot ? Qt.rgba(0.30, 0.30, 0.30, 1) : "#ffffff"
                rest: hot ? ac.t.fg : Qt.rgba(1, 1, 1, 0.75)
            }
            PkIcon {
                id: sumIcon
                visible: !ac.live
                x: head.lx; anchors.verticalCenter: parent.verticalCenter
                sys: ac.sys; name: "check"; size: ac.t.iXs - 1; color: headMa.containsMouse ? ac.t.fg : ac.t.muted
                Behavior on color { ColorAnimation { duration: ac.t.dFast } }
            }
            Text {
                id: sum
                visible: !ac.live
                x: sumIcon.x + sumIcon.width + 8; anchors.verticalCenter: parent.verticalCenter
                width: Math.min(implicitWidth, head.width - x - 34)
                elide: Text.ElideRight; textFormat: Text.StyledText
                readonly property string grey: "<font color=\"" + ac.t.muted + "\">"
                text: "Worked" + (ac.elapsed >= 0 ? " " + Steps.fmt(ac.elapsed) : "")
                      + (ac.metaText ? grey + " · " + ac.metaText + "</font>" : "")
                      + (ac.nErr > 0 ? grey + " · </font><font color=\"" + ac.t.accentText + "\">●</font>" + grey + " " + ac.nErr
                                       + (ac.nErr === 1 ? " problem" : " problems") + "</font>" : "")
                color: headMa.containsMouse ? ac.t.fg : ac.t.soft
                Behavior on color { ColorAnimation { duration: ac.t.dFast } }
                font { family: ac.t.font; pixelSize: ac.t.tLabel }
            }
            Row {
                id: metaRow
                visible: ac.live
                anchors.right: ac.hasHistory ? chev.left : head.right; anchors.rightMargin: ac.hasHistory ? 8 : 8
                anchors.verticalCenter: parent.verticalCenter
                spacing: 6
                // live: only a faint time, and a tiny red dot if something failed (counts: summary / opened)
                Rectangle { visible: ac.nErr > 0; width: 5; height: 5; radius: 2.5; color: ac.t.accent; anchors.verticalCenter: parent.verticalCenter }
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    visible: ac.elapsed >= 0
                    text: Steps.fmt(ac.elapsed)
                    color: ac.t.faint; font { family: ac.t.font; pixelSize: ac.t.tCaption }
                }
            }
            PkIcon {
                id: chev
                visible: ac.hasHistory
                x: ac.live || ac.boxed ? head.width - width - 8 : head.contentW + 22 - width - 11
                anchors.verticalCenter: parent.verticalCenter
                sys: ac.sys; name: "caret-right"; size: ac.t.iXs - 2
                color: headMa.containsMouse ? ac.t.fg : ac.t.muted
                rotation: ac.open ? 90 : 0
                Behavior on rotation { NumberAnimation { duration: ac.t.dBase; easing.type: Easing.OutCubic } }
            }
            MouseArea {
                id: headMa
                anchors.fill: parent; hoverEnabled: true
                enabled: ac.hasHistory
                cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
                onClicked: ac.open = !ac.open
            }
        }

        // ---- the latest remark Claude made while working: the line's caption (dim). Its remarks
        // belong to the work, not the conversation; only the final reply is a message.
        Item {
            visible: false   // v54: no caption - every remark is a message in the thread already
            width: parent.width; height: visible ? capText.implicitHeight + 6 : 0
            Text {
                id: capText
                x: head.lx + 32; y: -2
                width: parent.width - x - 14
                text: ac.m.note.replace(/\s+/g, " ").trim()
                textFormat: Text.PlainText; wrapMode: Text.NoWrap; maximumLineCount: 1; elide: Text.ElideRight   // v53: one line
                color: ac.t.muted; font { family: ac.t.font; pixelSize: ac.t.tCaption }
                lineHeight: 1.1
            }
        }
        // ---- subagents working in parallel (2+): each its own nested live line
        Column {
            visible: ac.live && !ac.open && !ac.plan && ac.m.running.length > 1
            x: 8; width: parent.width - 16; spacing: 4
            Repeater {
                model: ac.live && !ac.open && !ac.plan && ac.m.running.length > 1 ? ac.m.running : []
                delegate: PanaceaClaudeAgent {
                    required property var modelData
                    width: parent.width; sys: ac.sys; a: modelData; r: Math.max(8, ac.r - 8)
                    started: ac.started; now: ac.now
                }
            }
        }

        // ---- the plan: 2-4 phases, the live one marked; opened, each with its tool calls
        Column {
            visible: ac.plan && (ac.live || ac.open)
            width: parent.width; spacing: 2
            Repeater {
                model: ac.plan && (ac.live || ac.open) ? ac.m.phases : []
                delegate: Column {
                    id: phase
                    required property var modelData
                    required property int index
                    readonly property string st: modelData.status
                    readonly property bool now: ac.live && st === "in_progress"
                    width: parent.width; spacing: 0
                    Item {
                        width: parent.width; height: 24
                        Item {
                            x: 4; width: 16; height: parent.height
                            PkIcon {
                                anchors.centerIn: parent
                                visible: phase.st === "completed" || (!ac.live && phase.st !== "pending")
                                sys: ac.sys; name: "check"; size: ac.t.iXs - 1; color: ac.t.soft
                            }
                            Rectangle {
                                anchors.centerIn: parent
                                visible: phase.now
                                width: 10; height: 10; radius: 5; color: ac.t.on
                            }
                            Rectangle {
                                anchors.centerIn: parent
                                visible: phase.st === "pending" || (ac.live && phase.st !== "completed" && !phase.now)
                                width: 7; height: 7; radius: 3.5; color: ac.t.dotOff
                            }
                        }
                        Text {
                            id: phTitle
                            x: 26; anchors.verticalCenter: parent.verticalCenter
                            width: Math.min(implicitWidth, parent.width - x - phMeta.width - 70)
                            elide: Text.ElideRight; textFormat: Text.PlainText
                            text: phase.modelData.title
                            color: phase.now ? ac.t.fg : phase.st === "completed" || !ac.live ? ac.t.soft : ac.t.faint
                            font { family: ac.t.font; pixelSize: ac.t.tLabel; weight: phase.now ? Font.DemiBold : Font.Normal }
                        }
                        Rectangle {      // a phase run by a subagent: an "agent" tag
                            visible: phase.modelData.agents > 0
                            anchors.left: phTitle.right; anchors.leftMargin: 8; anchors.verticalCenter: parent.verticalCenter
                            width: tagRow.implicitWidth; height: 16
                            color: "transparent"
                            Row {
                                id: tagRow; anchors.centerIn: parent; spacing: 4
                                PkIcon { sys: ac.sys; name: "robot"; size: 11; color: ac.t.soft; anchors.verticalCenter: parent.verticalCenter }
                                Text { text: "agent"; color: ac.t.soft; anchors.verticalCenter: parent.verticalCenter
                                       font { family: ac.t.font; pixelSize: ac.t.tCaption - 1 } }
                            }
                        }
                        Row {
                            id: phMeta
                            anchors.right: parent.right; anchors.rightMargin: 8; anchors.verticalCenter: parent.verticalCenter
                            spacing: 6
                            Rectangle { visible: phase.modelData.err > 0; width: 6; height: 6; radius: 3; color: ac.t.accent; anchors.verticalCenter: parent.verticalCenter }
                            Text {
                                anchors.verticalCenter: parent.verticalCenter
                                visible: phase.modelData.n > 0
                                text: phase.modelData.n + (phase.modelData.n === 1 ? " step" : " steps")
                                color: ac.t.faint; font { family: ac.t.font; pixelSize: ac.t.tCaption }
                            }
                        }
                    }
                    Column {
                        visible: ac.open && phase.modelData.items.length > 0
                        x: 22; width: parent.width - 26; spacing: 0
                        Repeater {
                            model: ac.open ? phase.modelData.items : []
                            delegate: Loader {
                                required property var modelData
                                width: parent.width
                                sourceComponent: modelData.agent ? agentRow : modelData.note ? noteRow : toolRow
                                property var item0: modelData
                            }
                        }
                        Item { width: 1; height: 4 }
                    }
                }
            }
        }

        // ---- no plan: the history, opened under the line
        Column {
            visible: ac.open && !ac.plan
            x: 4; width: parent.width - 8; spacing: 0
            Repeater {
                model: ac.open && !ac.plan ? ac.m.main : []
                delegate: Loader {
                    required property var modelData
                    width: parent.width
                    sourceComponent: modelData.agent ? agentRow : modelData.note ? noteRow : toolRow
                    property var item0: modelData
                }
            }
        }
    }

    Component {
        id: toolRow
        PanaceaClaudeTool { sys: ac.sys; step: parent ? parent.item0.step : ({}); r: Math.max(8, ac.r - 8); width: parent ? parent.width : 0 }
    }
    Component {      // an interim remark, dim, inside the work (as modern harnesses show them)
        id: noteRow
        Item {
            width: parent ? parent.width : 0
            height: noteMd.height + 6
            PanaceaClaudeText {
                id: noteMd
                x: 24; y: 3; width: parent.width - 30
                sys: ac.sys; r: 8; size: 12
                fg: ac.t.muted
                imageOpener: ac.imageOpener
                text: parent.parent ? String(parent.parent.item0.note.t || "") : ""
            }
        }
    }
    Component {
        id: agentRow
        PanaceaClaudeAgent { sys: ac.sys; a: parent ? parent.item0.agent : ({ step: {}, kids: [] }); r: Math.max(8, ac.r - 8)
                             started: ac.started; now: ac.now; width: parent ? parent.width : 0 }
    }
}
'''

V49_PanaceaClaudeShelf_qml = r'''import QtQuick
import Quickshell.Widgets

// written by chat-patch.py (panacea-claude-bridge)
// The chat's pictures on a shelf above the message box: every image in the conversation as a
// thumbnail; a click opens it over the thread (the box and the shelf stay). The one on show is
// lit, the rest dimmed. × puts the shelf away (and closes the picture).
Rectangle {
    id: sf
    property var sys
    readonly property var t: sys.pk
    property var images: []
    property int current: -1
    property real r: 20
    signal picked(int index)
    signal closed()
    color: t.surfaceLow
    radius: r
    onCurrentChanged: if (current >= 0) strip.positionViewAtIndex(current, ListView.Contain)

    Row {
        id: count
        x: 14; anchors.verticalCenter: parent.verticalCenter; spacing: 6
        PkIcon { sys: sf.sys; name: "images"; size: sf.t.iXs; color: sf.t.muted; anchors.verticalCenter: parent.verticalCenter }
        Text { text: sf.images.length; color: sf.t.muted; anchors.verticalCenter: parent.verticalCenter
               font { family: sf.t.font; pixelSize: sf.t.tCaption } }
    }
    ListView {
        id: strip
        anchors.left: count.right; anchors.leftMargin: 10
        anchors.right: closeBtn.left; anchors.rightMargin: 8
        anchors.verticalCenter: parent.verticalCenter
        height: 44
        orientation: ListView.Horizontal
        spacing: 6; clip: true
        boundsBehavior: Flickable.StopAtBounds
        model: sf.images
        delegate: ClippingRectangle {
            required property var modelData
            required property int index
            width: 54; height: 44
            radius: Math.max(6, sf.r - 12)
            color: sf.t.surface
            opacity: sf.current < 0 || index === sf.current || thMa.containsMouse ? 1 : 0.5
            Behavior on opacity { NumberAnimation { duration: sf.t.dFast } }
            Image {
                anchors.fill: parent
                source: modelData.url
                fillMode: Image.PreserveAspectCrop
                sourceSize: Qt.size(120, 100)
                asynchronous: true; cache: true
            }
            MouseArea { id: thMa; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                        onClicked: sf.picked(index) }
        }
    }
    Rectangle {
        id: closeBtn
        anchors.right: parent.right; anchors.rightMargin: 8; anchors.verticalCenter: parent.verticalCenter
        width: 30; height: 30; radius: 15
        color: "transparent"
        PkIcon { anchors.centerIn: parent; sys: sf.sys; name: "x"; size: sf.t.iXs + 1; active: closeMa.containsMouse
                 color: closeMa.containsMouse ? sf.t.fg : sf.t.muted }
        MouseArea { id: closeMa; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                    onClicked: sf.closed() }
    }
}
'''

V49_PanaceaClaudeViewer_qml = r'''import QtQuick
import Quickshell

// written by chat-patch.py (panacea-claude-bridge)
// A picture from the chat, over the thread only: the island keeps its size, the message box and
// the shelf stay. "4 / 5 · Claude · 13:48", zoom, copy, open in its app, ×.
// v56: a carousel. The pictures before and after peek in at the sides (just their tips; hover
// nudges one in, a click goes to it). Two fingers sideways on the touchpad, or a mouse drag,
// move the strip under your fingers; letting go settles on the nearest picture. ← → too.
// A click on the picture opens it in the picture viewer; a double click or Ctrl+wheel zooms.
// × / Esc closes it: the chat is where you left it.
Rectangle {
    id: vw
    property var sys
    readonly property var t: sys.pk
    property var images: []
    property int index: 0
    readonly property int n: images.length
    readonly property var cur: images[index] || ({ url: "" })
    readonly property string local: String(cur.url || "").indexOf("file://") === 0 ? decodeURI(String(cur.url).slice(7)) : ""
    signal closed()
    signal moved(int index)
    color: sys ? sys.colBg : "black"
    property real zoom: 1                 // 1 = fit
    property real cursor: index           // where the strip is, in pictures (fractional while moving)
    property bool dragging: false
    property int hoverSide: 0             // -1 / 1: the pointer is on a side tip
    property Item curImg: null
    onIndexChanged: { zoom = 1; if (!anim.running && !dragging) cursor = index; }
    function setZoom(z) { vw.zoom = Math.max(1, Math.min(6, z)); }
    function openIt() { Quickshell.execDetached(["xdg-open", String(vw.cur.url)]); }
    function go(target) {
        target = Math.max(0, Math.min(n - 1, target));
        anim.stop(); anim.goal = target; anim.from = vw.cursor; anim.to = target;
        anim.duration = Math.max(180, Math.min(340, 340 * Math.abs(target - vw.cursor)));
        anim.start();
    }
    function step(d) { if (n > 1) go(index + d); }
    NumberAnimation {
        id: anim
        property int goal: 0
        target: vw; property: "cursor"; easing.type: Easing.OutCubic
        onFinished: { if (goal !== vw.index) vw.moved(goal); vw.cursor = vw.index; }
    }

    // the strip follows the fingers; past the first / last picture it only gives a little
    property real raw: 0
    property real vel: 0
    function rubber(x) { return 0.12 * (1 - Math.exp(-x * 4)); }
    function dragBy(px) {
        if (!dragging) { anim.stop(); dragging = true; raw = cursor; }
        var d = -px / stage.stepW;
        raw = Math.max(index - 1, Math.min(index + 1, raw + d));
        raw = Math.max(-1, Math.min(n, raw));
        cursor = raw < 0 ? -rubber(-raw) : raw > n - 1 ? n - 1 + rubber(raw - n + 1) : raw;
        vel = d;
    }
    function settle() {
        if (!dragging) return;
        dragging = false;
        var d = cursor - index, tgt = index;
        if (d > 0.18 || (d > 0.04 && vel > 0.012)) tgt = index + 1;
        else if (d < -0.18 || (d < -0.04 && vel < -0.012)) tgt = index - 1;
        go(tgt);
    }
    Timer { id: settleT; interval: 110; onTriggered: vw.settle() }

    property bool copied: false
    Timer { id: copiedT; interval: 1300; onTriggered: vw.copied = false }
    function copyImage() {
        if (vw.local) Quickshell.execDetached(["sh", "-c", 'wl-copy --type "$(file -b --mime-type "$1")" < "$1"', "_", vw.local]);
        else Quickshell.execDetached(["sh", "-c", 'curl -sL "$1" | wl-copy', "_", String(vw.cur.url)]);
        vw.copied = true; copiedT.restart();
    }
    Keys.onPressed: e => {
        if (e.key === Qt.Key_Left) { vw.step(-1); e.accepted = true; }
        else if (e.key === Qt.Key_Right) { vw.step(1); e.accepted = true; }
        else if (e.key === Qt.Key_Escape) { vw.closed(); e.accepted = true; }
        else if (e.key === Qt.Key_Return || e.key === Qt.Key_Enter) { vw.openIt(); e.accepted = true; }
        else if (e.key === Qt.Key_Plus || e.key === Qt.Key_Equal) { vw.setZoom(vw.zoom * 1.5); e.accepted = true; }
        else if (e.key === Qt.Key_Minus) { vw.setZoom(vw.zoom / 1.5); e.accepted = true; }
        else if (e.key === Qt.Key_0) { vw.zoom = 1; e.accepted = true; }
        else if ((e.modifiers & Qt.ControlModifier) && e.key === Qt.Key_C) { vw.copyImage(); e.accepted = true; }
    }

    // the bar: where you are, and what you can do with it
    Item {
        id: bar
        width: parent.width; height: 34
        Text {
            anchors.verticalCenter: parent.verticalCenter; x: 2
            width: parent.width - tools.width - 12; elide: Text.ElideRight
            textFormat: Text.StyledText
            text: "<b>" + (Math.round(Math.max(0, Math.min(vw.n - 1, vw.cursor))) + 1) + "</b><font color=\"" + vw.t.muted + "\"> / " + vw.n
                  + (vw.cur.who ? " · " + vw.cur.who : "") + (vw.cur.time ? " · " + vw.cur.time : "") + "</font>"
            color: vw.t.fg; font { family: vw.t.font; pixelSize: vw.t.tLabel }
        }
        Row {
            id: tools
            anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
            spacing: 2
            Repeater {
                model: [{ i: vw.zoom > 1 ? "magnifying-glass-minus" : "magnifying-glass-plus", a: "zoom" },
                        { i: vw.copied ? "check" : "copy", a: "copy" },
                        { i: "arrow-square-out", a: "open" },
                        { i: "x", a: "close" }]
                delegate: Rectangle {
                    required property var modelData
                    width: 30; height: 30; radius: 15
                    color: "transparent"
                    PkIcon { anchors.centerIn: parent; sys: vw.sys; name: modelData.i; size: vw.t.iSm; active: bMa.containsMouse
                             color: bMa.containsMouse ? vw.t.fg : vw.t.soft }
                    MouseArea {
                        id: bMa; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                        onClicked: {
                            var a = parent.modelData.a;
                            if (a === "zoom") vw.zoom = vw.zoom > 1 ? 1 : 2;
                            else if (a === "copy") vw.copyImage();
                            else if (a === "open") vw.openIt();
                            else vw.closed();
                        }
                    }
                }
            }
        }
    }

    Item {
        id: stage
        anchors.top: bar.bottom; anchors.topMargin: 8
        anchors.left: parent.left; anchors.right: parent.right; anchors.bottom: parent.bottom
        clip: true
        readonly property real peek: vw.n > 1 ? 22 : 0      // how much of a neighbour shows
        readonly property real gap: 10
        readonly property real boxW: width - 2 * (peek + gap)
        readonly property real stepW: Math.max(1, boxW + gap)
        property real nudgeL: vw.hoverSide < 0 ? 14 : 0
        property real nudgeR: vw.hoverSide > 0 ? 14 : 0
        Behavior on nudgeL { SpringAnimation { spring: 4; damping: 0.32; epsilon: 0.2 } }
        Behavior on nudgeR { SpringAnimation { spring: 4; damping: 0.32; epsilon: 0.2 } }

        Repeater {
            model: vw.n
            delegate: Flickable {
                id: cell
                required property int index
                readonly property real d: index - vw.cursor                 // signed distance in pictures
                readonly property real ad: Math.min(1, Math.abs(d))
                readonly property bool isCur: index === vw.index
                readonly property bool near: Math.abs(d) < 1.6
                readonly property bool hov: (vw.hoverSide < 0 && index === vw.index - 1) || (vw.hoverSide > 0 && index === vw.index + 1)
                visible: near
                width: stage.boxW; height: stage.height
                x: stage.peek + stage.gap + d * stage.stepW
                   + (index === vw.index - 1 ? stage.nudgeL : index === vw.index + 1 ? -stage.nudgeR : 0)
                opacity: hov ? 0.85 : 1 - 0.6 * ad
                Behavior on opacity { enabled: !vw.dragging && !anim.running; NumberAnimation { duration: vw.t.dFast } }
                scale: 1 - 0.05 * ad
                clip: isCur && vw.zoom > 1
                interactive: isCur && vw.zoom > 1
                contentWidth: Math.max(width, img.width); contentHeight: Math.max(height, img.height)
                boundsBehavior: Flickable.StopAtBounds
                Component.onCompleted: if (isCur) vw.curImg = img
                onIsCurChanged: if (isCur) vw.curImg = img
                Image {
                    id: img
                    source: cell.near ? ((vw.images[cell.index] || {}).url || "") : ""
                    asynchronous: true; cache: true; smooth: true; mipmap: true
                    fillMode: Image.PreserveAspectFit
                    readonly property real natW: implicitWidth > 0 ? implicitWidth : 1
                    readonly property real natH: implicitHeight > 0 ? implicitHeight : 1
                    readonly property real fit: Math.min(cell.width / natW, cell.height / natH, 2)
                    readonly property real zf: cell.isCur ? vw.zoom : 1
                    width: natW * fit * zf; height: natH * fit * zf
                    // neighbours lean toward the middle so their tip shows; centred when current
                    x: zf > 1 ? Math.max(0, (cell.width - width) / 2)
                             : (cell.width - width) * (0.5 - 0.5 * Math.max(-1, Math.min(1, cell.d)))
                    y: Math.max(0, (cell.height - height) / 2)
                    opacity: status === Image.Ready ? 1 : 0
                    Behavior on opacity { NumberAnimation { duration: vw.t.dBase } }
                }
                Text {
                    anchors.centerIn: parent
                    visible: cell.isCur && img.status === Image.Error
                    text: "can't show this"; color: vw.t.muted
                    font { family: vw.t.font; pixelSize: vw.t.tLabel }
                }
                MouseArea {   // zoomed in: drag pans (the Flickable), double click / Ctrl+wheel zoom
                    enabled: cell.isCur && vw.zoom > 1
                    width: cell.contentWidth; height: cell.contentHeight
                    onDoubleClicked: vw.zoom = 1
                    onClicked: vw.forceActiveFocus()
                    onWheel: w => {
                        if (w.modifiers & Qt.ControlModifier) { vw.setZoom(vw.zoom * (w.angleDelta.y > 0 ? 1.2 : 1 / 1.2)); w.accepted = true; }
                        else w.accepted = false;
                    }
                }
            }
        }

        // at fit size: swipe / drag / click / double click, over the whole stage
        MouseArea {
            id: touch
            anchors.fill: parent
            enabled: vw.zoom <= 1
            property real px: 0
            property real lastX: 0
            property bool moved: false
            property int axis: 0                 // per touchpad gesture: 1 sideways, 2 up/down
            Timer { id: clickT; interval: 230; onTriggered: vw.openIt() }
            function onPicture(mx, my) {
                var im = vw.curImg;
                if (!im || im.status !== Image.Ready) return false;
                var p = im.mapFromItem(touch, mx, my);
                return p.x >= 0 && p.y >= 0 && p.x <= im.width && p.y <= im.height;
            }
            cursorShape: containsMouse && onPicture(mouseX, mouseY) ? Qt.PointingHandCursor : Qt.ArrowCursor
            hoverEnabled: true
            onPressed: m => { px = m.x; lastX = m.x; moved = false; vw.forceActiveFocus(); }
            onPositionChanged: m => {
                if (!pressed) return;
                if (!moved && Math.abs(m.x - px) > 6) moved = true;
                if (moved) { vw.dragBy(m.x - lastX); lastX = m.x; }
            }
            onReleased: { if (moved) vw.settle(); }
            onClicked: m => { if (!moved && onPicture(m.x, m.y)) clickT.restart(); }
            onDoubleClicked: m => { clickT.stop(); if (onPicture(m.x, m.y)) vw.zoom = 2.5; }
            onWheel: w => {
                if (w.modifiers & Qt.ControlModifier) { vw.setZoom(vw.zoom * (w.angleDelta.y > 0 ? 1.2 : 1 / 1.2)); w.accepted = true; return; }
                var dx = w.pixelDelta.x !== 0 || w.pixelDelta.y !== 0 ? w.pixelDelta.x : w.angleDelta.x / 4;
                var dy = w.pixelDelta.x !== 0 || w.pixelDelta.y !== 0 ? w.pixelDelta.y : w.angleDelta.y / 4;
                if (!settleT.running && !vw.dragging) axis = Math.abs(dx) >= Math.abs(dy) ? 1 : 2;
                if (axis === 1 && vw.n > 1) { vw.dragBy(dx); settleT.restart(); w.accepted = true; }
                else if (axis === 2) { settleT.restart(); w.accepted = true; }
                else w.accepted = false;
            }
        }

        // the neighbours' tips: hover nudges one in, a click goes there
        Repeater {
            model: vw.n > 1 ? [-1, 1] : []
            delegate: MouseArea {
                required property var modelData
                readonly property bool has: vw.index + modelData >= 0 && vw.index + modelData < vw.n
                visible: has && vw.zoom <= 1
                x: modelData < 0 ? 0 : stage.width - width
                width: stage.peek + stage.gap; height: stage.height
                hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                onContainsMouseChanged: vw.hoverSide = containsMouse ? modelData : (vw.hoverSide === modelData ? 0 : vw.hoverSide)
                onVisibleChanged: if (!visible && vw.hoverSide === modelData) vw.hoverSide = 0
                onClicked: vw.step(modelData)
                onWheel: w => { w.accepted = false; }
            }
        }
    }
}
'''

V49_PanaceaClaudePicker_qml = r'''import QtQuick
import "PkIcons.js" as Icons

// written by chat-patch.py (panacea-claude-bridge)
// The / picker above the message box, in one of two styles (Settings > Claude > Chat):
//   rich    a short list (5 rows) and a pane explaining the picked command, with how to use it
//   simple  one grouped list: Commands, then Skills, the matched letters underlined, a source
//           tag on each row, "7 of 76" and the keys at the bottom
// After a command with fixed choices (/model, /effort, /fast ...) both turn into chips.
Rectangle {
    id: pk
    property var sys
    readonly property var t: sys.pk
    property string style: "rich"
    property var picks: []            // [{name, description, argumentHint, group: local|command|skill}]
    property int index: 0
    property string query: ""
    property int total: 0
    property var arg: null            // { cmd, choices, sel, desc } when picking an argument
    property real r: 20
    signal hovered(int i)
    signal chosen(int i)
    signal argChosen(int i)
    readonly property var cur: picks[index] || null
    readonly property real inset: Math.max(6, r - 14)
    color: sys ? sys.pk.raised : "black"   // solid: nothing shows through (the kit's raised)
    radius: r
    implicitHeight: arg ? argBox.implicitHeight + 2 * inset + 4
                  : style === "simple" ? simpleBox.implicitHeight + 2 * inset
                  : Math.max(132, Math.min(5, picks.length) * 30 + 28) + 2 * inset

    function tagOf(c) { return c.group === "local" ? "local" : c.group === "skill" ? "skill" : "built-in"; }
    function iconOf(c) {
        var m = { clear: "broom", "new": "broom", model: "cpu", stop: "stop", compact: "arrows-in-simple", context: "gauge",
                  usage: "gauge", cost: "coins", resume: "clock-counter-clockwise", review: "magnifying-glass",
                  "security-review": "shield-check", "code-review": "magnifying-glass", memory: "brain", mcp: "plugs",
                  config: "sliders-horizontal", color: "palette", effort: "lightning", fast: "lightning", recap: "list-checks",
                  "deep-research": "globe", doctor: "shield-check", init: "file-text" };
        return m[c.name] || (c.group === "skill" ? "sparkle" : "terminal-window");
    }
    // v51: the icon as a glyph - a plain Text, so moving the selection only flips its colour
    // (PkIcon fades its colour, and mid-fade it vanished on the white row: the flicker)
    // v62: Fluent (the kit's PkIcons.js; Phosphor names map through byPhosphor), the Regular 20 master
    function glyph(c) { var n = pk.iconOf(c), e = Icons.icons[Icons.byPhosphor[n] || n]; return e ? String.fromCodePoint(e.r[20]) : ""; }
    // "/review" with the typed letters underlined
    function nameHtml(c) {
        var n = String(c.name), q = pk.query, i = q ? n.toLowerCase().indexOf(q) : -1;
        function e(s) { return s.replace(/&/g, "&amp;").replace(/</g, "&lt;"); }
        return "/" + (i < 0 ? e(n) : e(n.slice(0, i)) + "<u>" + e(n.slice(i, i + q.length)) + "</u>" + e(n.slice(i + q.length)));
    }
    function scrollTo() {
        if (pk.style === "simple") { for (var r = 0; r < rows.length; r++) if (rows[r].i === pk.index) { simpleList.positionViewAtIndex(r, ListView.Contain); break; } }
        else richList.positionViewAtIndex(pk.index, ListView.Contain);
    }
    onIndexChanged: Qt.callLater(scrollTo)
    // the simple list's rows: group headers, then their commands
    readonly property var rows: {
        var out = [], last = "";
        for (var i = 0; i < picks.length; i++) {
            var g = picks[i].group === "skill" ? "Skills" : "Commands";
            if (g !== last) { out.push({ h: g }); last = g; }
            out.push({ c: picks[i], i: i });
        }
        return out;
    }

    // ---------------------------------------------------------------- argument chips
    Column {
        id: argBox
        visible: !!pk.arg
        x: pk.inset + 6; y: pk.inset + 2; width: pk.width - 2 * x; spacing: 9
        Item {
            width: parent.width; height: 16
            Text {
                textFormat: Text.StyledText
                text: pk.arg ? "<b>/" + pk.arg.cmd + "</b><font color=\"" + pk.t.muted + "\"> · pick one</font>" : ""
                color: pk.t.fg; font { family: pk.t.font; pixelSize: pk.t.tLabel }
            }
            Text { anchors.right: parent.right; text: "Tab cycles · ↵ picks"; color: pk.t.muted; font { family: pk.t.font; pixelSize: pk.t.tCaption } }
        }
        Flow {
            width: parent.width; spacing: 6
            Repeater {
                model: pk.arg ? pk.arg.choices : []
                delegate: Rectangle {
                    required property var modelData
                    required property int index
                    readonly property bool on: pk.arg && index === pk.arg.sel
                    width: chipT.implicitWidth + 16; height: 28; radius: 14
                    color: "transparent"   // a bare word, no chip: the chosen one bold and white
                    Text { id: chipT; anchors.centerIn: parent; text: modelData
                           color: parent.on || chipMa.containsMouse ? pk.t.fg : pk.t.muted
                           font { family: pk.t.font; pixelSize: pk.t.tLabel; weight: parent.on ? Font.Bold : Font.Normal } }
                    MouseArea { id: chipMa; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                                onClicked: pk.argChosen(index) }
                }
            }
        }
        Text {
            width: parent.width; wrapMode: Text.Wrap; maximumLineCount: 2; elide: Text.ElideRight
            visible: text.length > 0
            text: pk.arg ? pk.arg.desc : ""
            color: pk.t.muted; font { family: pk.t.font; pixelSize: pk.t.tCaption }
        }
    }

    // ---------------------------------------------------------------- simple: one grouped list
    Column {
        id: simpleBox
        visible: !pk.arg && pk.style === "simple"
        x: pk.inset; y: pk.inset; width: pk.width - 2 * pk.inset; spacing: 2
        Item {
            width: parent.width; height: 24
            Text {
                x: 10; anchors.verticalCenter: parent.verticalCenter
                textFormat: Text.StyledText
                text: pk.query ? "Matching <b><font color=\"" + pk.t.fg + "\">" + pk.query + "</font></b>" : "All commands and skills"
                color: pk.t.muted; font { family: pk.t.font; pixelSize: pk.t.tCaption }
            }
            Text {
                anchors.right: parent.right; anchors.rightMargin: 10; anchors.verticalCenter: parent.verticalCenter
                text: pk.query ? pk.picks.length + " of " + pk.total : String(pk.total)
                color: pk.t.muted; font { family: pk.t.font; pixelSize: pk.t.tCaption }
            }
        }
        Item {
          width: parent.width; height: simpleList.height
          // v51: soft edges where the list scrolls on
          Rectangle { z: 2; width: parent.width; height: 18; opacity: simpleList.contentY > 1 ? 1 : 0
                      gradient: Gradient { GradientStop { position: 0; color: pk.color } GradientStop { position: 1; color: Qt.rgba(pk.color.r, pk.color.g, pk.color.b, 0) } } }
          Rectangle { z: 2; width: parent.width; height: 18; y: parent.height - height
                      opacity: simpleList.contentY < simpleList.contentHeight - simpleList.height - 1 ? 1 : 0
                      gradient: Gradient { GradientStop { position: 0; color: Qt.rgba(pk.color.r, pk.color.g, pk.color.b, 0) } GradientStop { position: 1; color: pk.color } } }
        ListView {
            id: simpleList
            width: parent.width
            height: Math.min(contentHeight, 7 * 28 + 2 * 22)
            cacheBuffer: 2000; reuseItems: true
            clip: true; boundsBehavior: Flickable.StopAtBounds
            model: pk.rows

            delegate: Item {
                required property var modelData
                width: simpleList.width
                height: modelData.h ? 22 : 28
                Text {
                    visible: !!modelData.h
                    x: 10; anchors.bottom: parent.bottom; anchors.bottomMargin: 4
                    text: modelData.h ? modelData.h.toUpperCase() : ""
                    color: pk.t.faint; font { family: pk.t.font; pixelSize: pk.t.tCaption - 1; letterSpacing: 0.6 }
                }
                Rectangle {
                    visible: !modelData.h
                    readonly property bool on: !modelData.h && modelData.i === pk.index
                    anchors.fill: parent; radius: 14
                    color: "transparent"   // no white row (BUILD-SPEC): the picked one is bold and white
                    Text { id: sIc; x: 10; anchors.verticalCenter: parent.verticalCenter; width: pk.t.iXs; height: pk.t.iXs
                           horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
                           text: modelData.c ? pk.glyph(modelData.c) : ""; font { family: pk.t.iconReg; pixelSize: pk.t.iXs }
                           color: parent.on ? pk.t.fg : pk.t.soft }
                    Text { id: sName; x: 32; anchors.verticalCenter: parent.verticalCenter
                           textFormat: Text.StyledText; text: modelData.c ? pk.nameHtml(modelData.c) : ""
                           color: parent.on ? pk.t.fg : pk.t.soft
                           font { family: pk.t.font; pixelSize: pk.t.tLabel; weight: parent.on ? Font.Bold : Font.Normal } }
                    Text { anchors.left: sName.right; anchors.leftMargin: 10; anchors.right: sTag.left; anchors.rightMargin: 10
                           anchors.verticalCenter: parent.verticalCenter; elide: Text.ElideRight; maximumLineCount: 1
                           text: modelData.c ? String(modelData.c.description || "") + (modelData.c.argumentHint ? " · " + modelData.c.argumentHint : "") : ""
                           textFormat: Text.PlainText
                           color: parent.on ? pk.t.soft : pk.t.muted; font { family: pk.t.font; pixelSize: pk.t.tCaption } }
                    Text { id: sTag; anchors.right: parent.right; anchors.rightMargin: 10; anchors.verticalCenter: parent.verticalCenter
                           text: modelData.c ? pk.tagOf(modelData.c) : ""
                           color: parent.on ? pk.t.muted : pk.t.faint; font { family: pk.t.font; pixelSize: pk.t.tCaption } }
                    MouseArea { anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                                onPositionChanged: if (!parent.on) pk.hovered(modelData.i); onClicked: pk.chosen(modelData.i) }
                }
            }
        }
        }
        Row {
            x: 10; height: 24; spacing: 14
            Repeater {
                model: [["↑↓", "move"], ["Tab", "complete"], ["↵", "insert"], ["Esc", "keep typing"]]
                delegate: Text {
                    required property var modelData
                    anchors.verticalCenter: parent.verticalCenter
                    textFormat: Text.StyledText
                    text: "<font color=\"" + pk.t.soft + "\">" + modelData[0] + "</font> " + modelData[1]
                    color: pk.t.faint; font { family: pk.t.font; pixelSize: pk.t.tCaption }
                }
            }
        }
    }

    // ---------------------------------------------------------------- rich: short list + explanation
    Item {
        id: richBox
        visible: !pk.arg && pk.style !== "simple"
        x: pk.inset; y: pk.inset; width: pk.width - 2 * pk.inset; height: pk.height - 2 * pk.inset
        Item {
            id: richLeft
            width: Math.round(parent.width * 0.48); height: parent.height
            Item {
                width: parent.width; height: 24
                Text { x: 10; anchors.verticalCenter: parent.verticalCenter; text: "/" + pk.query
                       color: pk.t.muted; font { family: pk.t.font; pixelSize: pk.t.tCaption } }
                Text { anchors.right: parent.right; anchors.rightMargin: 10; anchors.verticalCenter: parent.verticalCenter
                       text: pk.picks.length + " of " + pk.total; color: pk.t.muted; font { family: pk.t.font; pixelSize: pk.t.tCaption } }
            }
            // v51: soft edges where the list scrolls on
            Rectangle { z: 2; y: richList.y; width: parent.width; height: 18; opacity: richList.contentY > 1 ? 1 : 0
                        gradient: Gradient { GradientStop { position: 0; color: pk.color } GradientStop { position: 1; color: Qt.rgba(pk.color.r, pk.color.g, pk.color.b, 0) } } }
            Rectangle { z: 2; width: parent.width; height: 18; y: richList.y + richList.height - height
                        opacity: richList.contentY < richList.contentHeight - richList.height - 1 ? 1 : 0
                        gradient: Gradient { GradientStop { position: 0; color: Qt.rgba(pk.color.r, pk.color.g, pk.color.b, 0) } GradientStop { position: 1; color: pk.color } } }
            ListView {
                id: richList
                y: 26; width: parent.width; height: parent.height - 26
                clip: true; boundsBehavior: Flickable.StopAtBounds
                cacheBuffer: 2000; reuseItems: true
                model: pk.picks

                delegate: Rectangle {
                    required property var modelData
                    required property int index
                    readonly property bool on: index === pk.index
                    width: richList.width; height: 30; radius: 15
                    color: "transparent"   // no white row (BUILD-SPEC): the picked one is bold and white
                    Text { x: 10; anchors.verticalCenter: parent.verticalCenter; width: pk.t.iXs; height: pk.t.iXs
                           horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
                           text: pk.glyph(modelData); font { family: pk.t.iconReg; pixelSize: pk.t.iXs }
                           color: parent.on ? pk.t.fg : pk.t.soft }
                    Text { x: 32; anchors.verticalCenter: parent.verticalCenter
                           width: parent.width - x - rTag.implicitWidth - 18; elide: Text.ElideRight
                           textFormat: Text.StyledText; text: pk.nameHtml(modelData)
                           color: parent.on ? pk.t.fg : pk.t.soft
                           font { family: pk.t.font; pixelSize: pk.t.tLabel; weight: parent.on ? Font.Bold : Font.Normal } }
                    Text { id: rTag; anchors.right: parent.right; anchors.rightMargin: 10; anchors.verticalCenter: parent.verticalCenter
                           visible: modelData.group === "skill"; text: "skill"
                           color: parent.on ? pk.t.muted : pk.t.faint; font { family: pk.t.font; pixelSize: pk.t.tCaption } }
                    MouseArea { anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                                onPositionChanged: if (!parent.on) pk.hovered(index); onClicked: pk.chosen(index) }
                }
            }
        }
        Rectangle {      // what the picked one does
            x: richLeft.width + 8; width: parent.width - x; height: parent.height
            radius: Math.max(8, pk.r - pk.inset)
            color: pk.t.surface
            clip: true
            Column {
                x: 12; y: 10; width: parent.width - 24; spacing: 6
                Text { width: parent.width; elide: Text.ElideRight; text: pk.cur ? "/" + pk.cur.name : ""
                       color: pk.t.fg; font { family: pk.t.font; pixelSize: pk.t.tEmph; weight: Font.DemiBold } }
                Text { width: parent.width; elide: Text.ElideRight
                       text: pk.cur ? pk.tagOf(pk.cur) + (pk.cur.argumentHint ? " · takes " + (/^[\[<]/.test(pk.cur.argumentHint) ? "arguments" : pk.cur.argumentHint) : "") : ""
                       color: pk.t.muted; font { family: pk.t.font; pixelSize: pk.t.tCaption } }
                Text { width: parent.width; wrapMode: Text.Wrap; maximumLineCount: pk.cur && pk.cur.argumentHint ? 3 : 5; elide: Text.ElideRight
                       textFormat: Text.PlainText; text: pk.cur ? String(pk.cur.description || "") : ""
                       color: pk.t.soft; lineHeight: 1.1; font { family: pk.t.font; pixelSize: pk.t.tCaption + 1 } }
                Rectangle {
                    visible: !!(pk.cur && pk.cur.argumentHint)
                    width: parent.width; height: usage.implicitHeight + 14; radius: Math.max(6, pk.r - pk.inset - 6)
                    color: pk.t.scrim
                    Text { id: usage; x: 9; y: 7; width: parent.width - 18; wrapMode: Text.WrapAnywhere; maximumLineCount: 2; elide: Text.ElideRight
                           textFormat: Text.PlainText; text: pk.cur ? "/" + pk.cur.name + " " + pk.cur.argumentHint : ""
                           color: pk.t.soft; font { family: pk.t.font; pixelSize: pk.t.tCaption } }
                }
            }
        }
    }
}
'''

V49_PanaceaClaudeSeg_qml = r'''import QtQuick
import "PanaceaClaudeSteps.js" as Steps

// written by chat-patch.py (panacea-claude-bridge)
// One stretch of a turn you wrote into while Claude worked: its work folded to a summary row,
// the reply Claude gave before your message (marked "Reply"), then your message as a bubble.
// The thread reads as the exchanges they were, not as one long run.
Column {
    id: sg
    property var sys
    property var seg: ({ steps: [], reply: "", you: { t: "", f: "" } })
    property real boxR: 20
    property real rInner: 14
    property var imageOpener: null
    readonly property var steps: seg.steps || []
    readonly property string reply: String(seg.reply || "")
    readonly property string you: String((seg.you || {}).t || "")
    readonly property var files: String((seg.you || {}).f || "").split("\n").filter(function (x) { return x.length > 0; })
    spacing: 10

    PanaceaClaudeActivity {
        visible: !empty
        width: sg.width; sys: sg.sys; r: sg.boxR
        imageOpener: sg.imageOpener; live: false
        steps: sg.steps
        secs: Steps.spanSecs(sg.steps)
    }
    Item {
        visible: sg.reply.length > 0
        width: sg.width; height: replyText.y + replyText.height + 12
        Row {
            visible: sg.steps.length > 0
            spacing: 6; height: 14
            Rectangle { width: 6; height: 6; radius: 3; color: sg.sys.pk.accentSubtle; anchors.verticalCenter: parent.verticalCenter }
            Text { text: "Reply"; color: sg.sys.pk.muted; anchors.verticalCenter: parent.verticalCenter
                   font { family: sg.sys.fontFam; pixelSize: 11 } }
        }
        PanaceaClaudeText {
            id: replyText
            y: sg.steps.length > 0 ? 22 : 0
            width: parent.width
            sys: sg.sys; r: sg.rInner; imageOpener: sg.imageOpener
            text: sg.reply
        }
    }
    Flow {
        visible: sg.files.length > 0
        width: sg.width; spacing: 6
        layoutDirection: Qt.RightToLeft
        Repeater { model: sg.files
                   delegate: PanaceaClaudeFile { required property var modelData
                       sys: sg.sys; path: String(modelData); r: sg.rInner; imageOpener: sg.imageOpener } }
    }
    Item {
        visible: sg.you.length > 0
        width: sg.width; height: bubble.height + 12
        Rectangle {
            id: bubble
            anchors.right: parent.right
            width: msg.width + 28; height: msg.implicitHeight + 20
            radius: sg.boxR
            color: sg.sys.pk.bubble
            Text { id: msg; x: 14; y: 10
                   width: Math.min(implicitWidth, sg.width * 0.78 - 28)
                   text: sg.you; color: sg.sys.colFg; wrapMode: Text.Wrap
                   textFormat: Text.PlainText; font.pixelSize: 13; lineHeight: 1.15 }
        }
    }
}
'''

V49_PanaceaClaudeBlock_qml = r'''import QtQuick
import "PanaceaClaudeSteps.js" as Steps

// written by chat-patch.py (panacea-claude-bridge)
// One piece of the thread (v54): Claude's remark as a message, your message as a bubble, or the
// tool steps between two remarks folded into one work line ("Worked · 5 steps ›"). All three
// are always here and only the matching one shows, so a piece never gets rebuilt when it changes.
Column {
    id: bk
    property var sys
    property var b: ({ k: "" })
    property real boxR: 20
    property real rInner: 14
    property var imageOpener: null
    readonly property string kind: String(b.k || "")
    readonly property var files: kind === "you" ? String(b.f || "").split("\n").filter(function (x) { return x.length > 0; }) : []
    spacing: 8

    PanaceaClaudeText {
        visible: bk.kind === "text"
        width: bk.width
        sys: bk.sys; r: bk.rInner; imageOpener: bk.imageOpener
        text: bk.kind === "text" ? String(bk.b.t || "") : ""
    }
    PanaceaClaudeActivity {
        visible: bk.kind === "work" && !empty
        width: bk.width; sys: bk.sys; r: bk.boxR
        imageOpener: bk.imageOpener; live: false
        steps: bk.kind === "work" ? (bk.b.steps || []) : []
        secs: Steps.spanSecs(steps)
    }
    Flow {
        visible: bk.files.length > 0
        width: bk.width; spacing: 6
        layoutDirection: Qt.RightToLeft
        Repeater { model: bk.files
                   delegate: PanaceaClaudeFile { required property var modelData
                       sys: bk.sys; path: String(modelData); r: bk.rInner; imageOpener: bk.imageOpener } }
    }
    Item {
        visible: bk.kind === "you"
        width: bk.width; height: bubble.height
        Rectangle {
            id: bubble
            anchors.right: parent.right
            width: msg.width + 28; height: msg.implicitHeight + 20
            radius: bk.boxR
            color: bk.sys.pk.bubble
            Text { id: msg; x: 14; y: 10
                   width: Math.min(implicitWidth, bk.width * 0.78 - 28)
                   text: bk.kind === "you" ? String(bk.b.t || "") : ""; color: bk.sys.colFg; wrapMode: Text.Wrap
                   textFormat: Text.PlainText; font.pixelSize: 13; lineHeight: 1.15 }
        }
    }
}
'''

V49_EXTRA = {
    "PanaceaClaudeSteps.js": V49_PanaceaClaudeSteps_js,
    "PanaceaClaudeShimmer.qml": V49_PanaceaClaudeShimmer_qml,
    "PanaceaClaudeTool.qml": V49_PanaceaClaudeTool_qml,
    "PanaceaClaudeAgent.qml": V49_PanaceaClaudeAgent_qml,
    "PanaceaClaudeActivity.qml": V49_PanaceaClaudeActivity_qml,
    "PanaceaClaudeShelf.qml": V49_PanaceaClaudeShelf_qml,
    "PanaceaClaudeViewer.qml": V49_PanaceaClaudeViewer_qml,
    "PanaceaClaudePicker.qml": V49_PanaceaClaudePicker_qml,
    "PanaceaClaudeSeg.qml": V49_PanaceaClaudeSeg_qml,
    "PanaceaClaudeBlock.qml": V49_PanaceaClaudeBlock_qml,
}

# the header as the earlier passes left it (UX: New chat also empties the queue), removed in v49
UX7_HEADER = HEADER.replace('                    onClicked: { view.sys.islandChatMessages = []; view.attachments = []; }',
                            '                    onClicked: { view.sys.islandChatMessages = []; view.attachments = []; view.queue = []; }')

UX7 = [
    (r'''    property bool restoring: false
''',
     r'''    property bool restoring: false
    // ---- v49: the chat's look (Settings > Claude > Chat): approval cards dark or white, the /
    // picker rich (list + explanation) or simple (one grouped list). Its own small file, so
    // nothing in the shell's settings has to know about it.
    FileView { id: chatUiFile; path: Quickshell.env("HOME") + "/.config/panacea-claude/chat-ui.json"
               watchChanges: true; printErrors: false; blockLoading: true
               onFileChanged: reload()
               adapter: JsonAdapter { id: chatUi; property string cardStyle: "dark"; property string pickerStyle: "rich" } }
    // ---- v49: every picture in the conversation, for the shelf and the viewer
    readonly property var imgRe: /\.(png|jpe?g|gif|webp|bmp|svg)$/i
    function urlOf(t) {
        t = String(t);
        if (/^[a-z][a-z0-9+.-]*:/i.test(t)) return t;
        if (t.indexOf("~/") === 0 || t === "~") t = Quickshell.env("HOME") + t.slice(1);
        if (t.charAt(0) === "/") return "file://" + encodeURI(t);
        return "https://" + t;
    }
    // v51: one key per picture, whatever form the link took (file://, ~/, %-encoded, ?query)
    function imgKey(u) {
        var t = view.urlOf(String(u)).split("#")[0];
        try { t = decodeURIComponent(t); } catch (e) { try { t = decodeURI(t); } catch (e2) {} }
        return t.replace(/^file:\/\//, "").replace(/\?.*$/, "");
    }
    function isImg(u) { return view.imgRe.test(view.imgKey(u)); }
    property var extraImages: []           // v51: pictures opened from somewhere the scan doesn't reach
    readonly property var images: {
        var m = view.sys.islandChatMessages, out = [], seen = {}, lastAt = 0;
        function hhmm(at) { if (!at) return ""; var d = new Date(at); return ("0" + d.getHours()).slice(-2) + ":" + ("0" + d.getMinutes()).slice(-2); }
        function add(u, who, at) { u = view.urlOf(u); var k = view.imgKey(u); if (seen[k] || !view.imgRe.test(k)) return; seen[k] = true; out.push({ url: u, who: who, time: hhmm(at) }); }
        // every picture in a bit of Claude's text: ![..](..), [..](..), <path>, and bare paths / file:// URLs
        function scan(c, at) {
            c = String(c || ""); var rx = /!?\[[^\]\n]*\]\(<?([^)>\n]+?)>?\)/g, mm;
            while ((mm = rx.exec(c)) !== null) add(mm[1].trim(), "Claude", at);
            var bare = /(?:^|[\s(`'"])((?:file:\/\/|~\/|\/)[^\s`'"()<>\]]+\.(?:png|jpe?g|gif|webp|bmp|svg))(?=$|[\s`'").,;:!?\]])/gim;
            while ((mm = bare.exec(c)) !== null) add(mm[1], "Claude", at);
        }
        for (var i = 0; i < m.length; i++) {
            var x = m[i] || {}, mine = x.role === "user";
            if (mine && x.at) lastAt = x.at;
            var fs = x.files || [];
            for (var j = 0; j < fs.length; j++) add(String(fs[j]), mine ? "You" : "Claude", x.at || lastAt);
            var tl = (x.timeline || []).concat(x.cards || []);
            for (var k = 0; k < tl.length; k++) {
                var s = tl[k] || {};
                if (s.k === "you" && s.f) {
                    var ff = String(s.f).split("\n");
                    for (var q = 0; q < ff.length; q++) add(ff[q], "You", lastAt);
                } else if (s.k === "text") scan(s.t, lastAt);
                var sf = s.files || [];
                for (var q2 = 0; q2 < sf.length; q2++) add(String(sf[q2]), "Claude", lastAt);
            }
            if (!mine) scan(x.content, lastAt);
        }
        var ls = view.live.steps || [];      // the run in progress
        for (var l = 0; l < ls.length; l++) if (ls[l] && ls[l].k === "text") scan(ls[l].t, Date.now());
        for (var e = 0; e < view.extraImages.length; e++) add(view.extraImages[e], "Claude", 0);
        return out;
    }
    property bool shelfOpen: false
    property int viewIdx: -1               // the picture on show over the thread (-1: none)
    onImagesChanged: if (view.viewIdx >= view.images.length) view.viewIdx = -1
    // a picture click never leaves the chat: one the list doesn't have yet joins it, then shows
    function openImage(u) {
        if (!u || !view.isImg(u)) return false;
        var k = view.imgKey(u);
        function find() { for (var i = 0; i < view.images.length; i++) if (view.imgKey(view.images[i].url) === k) return i; return -1; }
        var idx = find();
        if (idx < 0) { view.extraImages = view.extraImages.concat([view.urlOf(String(u))]); idx = find(); }
        if (idx < 0) return false;
        view.shelfOpen = true; view.viewIdx = idx;
        Qt.callLater(function () { viewer.forceActiveFocus(); });
        return true;
    }
    function closeViewer() { view.viewIdx = -1; input.forceActiveFocus(); }
    // ---- v49: the toolbar's model menu and context ring
    property bool modelMenu: false
    readonly property var models: [{ id: "opus", name: "Opus", note: "deepest, slowest" },
                                   { id: "sonnet", name: "Sonnet", note: "fast and capable" },
                                   { id: "haiku", name: "Haiku", note: "fastest, lightest" }]
    readonly property string modelName: { var id = view.sys.cfg.aiModel || "opus";
        for (var i = 0; i < view.models.length; i++) if (view.models[i].id === id) return view.models[i].name;
        return String(id).charAt(0).toUpperCase() + String(id).slice(1); }
    readonly property real ctxTokens: {
        if (view.busy && view.live && view.live.ctx) return view.live.ctx;
        var m = view.sys.islandChatMessages;
        for (var i = m.length - 1; i >= 0; i--) if (m[i] && m[i].role === "assistant" && m[i].ctx) return m[i].ctx;
        return 0;
    }
    readonly property real ctxMax: /1m/i.test(String(view.sys.cfg.aiModel || "")) ? 1000000 : 200000
    readonly property real ctxUsed: Math.max(0, Math.min(1, view.ctxTokens / view.ctxMax))
    property real runStarted: 0            // the run's start (bridge), for the summary's time
    property int liveRows: 0               // remarks, your messages and cards in the live run (the rest folds)
    // "/context" in your bubble in the red of commands
    function slashHtml(s) {
        function e(x) { return x.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/\n/g, "<br>"); }
        var m = /^(\/[\w:.-]+)([\s\S]*)$/.exec(s);
        return m ? '<font color="' + view.sys.pk.codeAccent + '">' + e(m[1]) + "</font>" + e(m[2]) : e(s);
    }
    // ---- v49: what kind of command it is (the picker groups and tags them)
    readonly property var builtins: ["agents", "autocompact", "clear", "color", "compact", "config", "context", "cost", "debug", "doctor",
        "effort", "export", "fast", "focus", "goal", "heapdump", "help", "hooks", "import", "init", "insights", "login", "logout", "mcp",
        "memory", "model", "output-style", "permissions", "recap", "release-notes", "reload-plugins", "reload-skills", "rename", "resume",
        "review", "rewind", "security-review", "skill-doctor", "status", "ultrareview", "upgrade", "usage", "usage-credits", "extra-usage",
        "advisor", "auto-mode-setup", "design", "design-consent", "design-revoke", "list-agents", "team-onboarding", "workflow-launch-exec",
        "batch", "loop", "schedule", "simplify", "stop", "new", "reset"]
    function cmdGroup(c) { return c.local ? "local" : view.builtins.indexOf(String(c.name)) >= 0 ? "command" : "skill"; }
    // ---- v49: commands with fixed choices (/model opus|sonnet|haiku, /fast on|off ...) pick them as chips
    function choicesOf(c) {
        if (c.name === "model") return ["opus", "sonnet", "haiku"];
        var mm = /^[\[<]([\w-]+(?:\s*\|\s*[\w-]+)+)[\]>]$/.exec(String(c.argumentHint || "").trim());
        return mm ? mm[1].split("|").map(function (x) { return x.trim(); }) : [];
    }
    readonly property var argMode: {
        if (view.pickToken || input.text === view.pickDismissed) return null;
        var before = input.text.slice(0, input.cursorPosition);
        var m = /(^|\s)\/([\w:.-]+)\s+([\w-]*)$/.exec(before); if (!m) return null;
        var name = m[2].toLowerCase(), c = null;
        for (var i = 0; i < view.allCommands.length; i++) if (String(view.allCommands[i].name).toLowerCase() === name) { c = view.allCommands[i]; break; }
        if (!c) return null;
        var ch = view.choicesOf(c); if (!ch.length) return null;
        var q = m[3].toLowerCase(), sel = ch.indexOf(q);
        if (sel < 0) for (var j = 0; j < ch.length; j++) if (ch[j].indexOf(q) === 0) { sel = j; break; }
        if (sel < 0) return null;                       // typed something else: out of the way
        if (sel < 0) sel = 0;
        var desc = c.name === "model" ? ({ opus: "Opus: deepest, slowest", sonnet: "Sonnet: fast and capable", haiku: "Haiku: fastest, lightest" })[ch[sel]] + " · applies from the next message"
                                      : String(c.description || "");
        return { cmd: c.name, choices: ch, sel: sel, q: q, start: before.length - m[3].length, desc: desc };
    }
    function setArg(i) {
        var a = view.argMode; if (!a) return;
        var tail = input.text.slice(input.cursorPosition);
        input.text = input.text.slice(0, a.start) + a.choices[i] + tail;
        input.cursorPosition = a.start + a.choices[i].length;
    }
    function cycleArg(d) { var a = view.argMode; if (!a) return; view.setArg((a.sel + (a.q === a.choices[a.sel] ? d : 0) + a.choices.length) % a.choices.length); }
    function takeArg() { var a = view.argMode; if (a && a.q !== a.choices[a.sel]) view.setArg(a.sel); }
    // ---- v49: the best match, in grey right after what you typed (Tab takes it)
    readonly property string ghost: {
        if (chatUi.pickerStyle === "simple" || !view.pickerShown || !view.pickToken) return "";
        var c = view.picks[view.pickIndex], q = view.pickToken.q; if (!c) return "";
        var n = String(c.name);
        if (n.toLowerCase().indexOf(q) !== 0) return "";
        var tail = input.text.slice(input.cursorPosition);
        if (tail.length && tail.charAt(0) !== "\n") return "";
        return n.slice(q.length);
    }
'''),
    (r'''    function buildTimeline() {
        var steps = view.live.steps || [], ap = view.approval || {}, an = view.answered || {};
''',
     r'''    function buildTimeline() {
        var steps = view.live.steps || [], ap = view.approval || {}, an = view.answered || {};
        if (view.live.busy && view.live.started) view.runStarted = view.live.started;   // v49
'''),
    (r'''        // its outcome is in: the answered card has done its job
''',
     r'''        view.liveRows = out.filter(function (o) { return o.k === "you" || o.k === "ask"; }).length;   // v51: remarks fold into the run
        // its outcome is in: the answered card has done its job
'''),
    (r'''    function finish(answer, cards, timeline) {
        if (view.awaiting()) { var a = view.sys.islandChatMessages.slice(); a.push({ role: "assistant", content: answer, cards: cards || [], timeline: timeline || [] }); view.sys.islandChatMessages = a; }
''',
     r'''    function finish(answer, cards, timeline, run) {
        // v49: with it, its run (plan, time, counts) for the summary row, and how full the context is
        run = run || {};
        var secs = run.secs !== undefined && run.secs !== null ? run.secs : (view.runStarted > 0 ? Math.round(Date.now() / 1000 - view.runStarted) : null);
        var r = { todos: run.todos || [], secs: secs };
        if (run.n !== undefined) { r.n = run.n; r.nerr = run.nerr || 0; r.agents = run.agents || 0; }
        if (view.awaiting()) { var a = view.sys.islandChatMessages.slice(); a.push({ role: "assistant", content: answer, cards: cards || [], timeline: timeline || [], run: r, ctx: run.ctx || 0 }); view.sys.islandChatMessages = a; }
        view.runStarted = 0;
'''),
    (r'''view.finish(l.last.answer || "Couldn't get a reply.", l.last.cards, l.last.timeline); return; }''',
     r'''view.finish(l.last.answer || "Couldn't get a reply.", l.last.cards, l.last.timeline, l.last.run); return; }'''),
    (r'''    function goBack() { if (sys.chatFilePickerOpen) { sys.chatFilePickerOpen = false; return true; } return false; }''',
     r'''    function goBack() {
        if (view.modelMenu) { view.modelMenu = false; return true; }   // v49
        if (view.viewIdx >= 0) { view.closeViewer(); return true; }
        if (view.shelfOpen) { view.shelfOpen = false; input.forceActiveFocus(); return true; }
        if (sys.chatFilePickerOpen) { sys.chatFilePickerOpen = false; return true; }
        return false;
    }'''),
    (r'''seen.push(c.name); }
        }
        return out;
    }''',
     r'''seen.push(c.name); }
        }
        return out.map(function (c) { return Object.assign({ group: view.cmdGroup(c) }, c); });   // v49
    }'''),
    (r'''        return a.concat(b).slice(0, 12);
''',
     r'''        // v49: every match (the list scrolls), the island's own first, then commands, then skills
        var rank = { local: 0, command: 1, skill: 2 };
        return a.concat(b).map(function (c, i) { return { c: c, i: i }; })
                .sort(function (x, y) { return (rank[x.c.group] - rank[y.c.group]) || (x.i - y.i); })
                .map(function (x) { return x.c; }).slice(0, 200);
'''),
    (UX7_HEADER,
     r'''        // v49: no header - the model, the context, new chat and the rest live in the message box
'''),
    (r'''                            animateIn: true
                            onChosen: c => view.answerApproval(c)
''',
     r'''                            animateIn: true
                            fold: true; cardStyle: chatUi.cardStyle; imageOpener: view.openImage   // v49
                            onChosen: c => view.answerApproval(c)
'''),
    (r'''                    Item { width: 1; height: timelineModel.count > 0 ? 14 : 0 }
                    Row {
                        spacing: 10
                        PanaceaClaudeCritter { px: 2; mood: view.statusMood; anchors.verticalCenter: parent.verticalCenter }
                        Text { text: ({ thinking: "Thinking", working: "Working", waiting: "Waiting for you" })[view.statusMood]
                               anchors.verticalCenter: parent.verticalCenter
                               color: view.sys.colMuted; font { pixelSize: 12; family: view.sys.fontBody } }
                    }
''',
     r'''                    // v49: every tool call folds into ONE live line (critter, the current action shimmering,
                    // steps, time, › for the history) - or into Claude's plan, its phases under the line
                    Item { width: 1; height: view.liveRows > 0 ? 12 : 0 }
                    PanaceaClaudeActivity {
                        width: parent.width; sys: view.sys; r: view.boxR
                        imageOpener: view.openImage; live: true
                        steps: view.live.steps || []
                        todos: view.live.todos || []
                        started: view.live.started || 0
                        mood: view.statusMood
                        nOverride: view.live.n !== undefined ? view.live.n : -1
                        errOverride: view.live.nerr !== undefined ? view.live.nerr : -1
                        agentsOverride: view.live.agents !== undefined ? view.live.agents : -1
                    }
'''),
    (r'''                        readonly property bool mine: modelData.role === "user"
''',
     r'''                        readonly property bool mine: modelData.role === "user"
                        // v49: a reply to a /command shows in a card under a red "/command" caption
                        readonly property bool cmdReply: !mine && n > 0 && String((view.sys.islandChatMessages[n - 1] || {}).content || "").charAt(0) === "/"
                        readonly property string cmdName: cmdReply ? String(view.sys.islandChatMessages[n - 1].content).split(/\s/)[0] : ""
                        readonly property var run: modelData.run || ({})
                        readonly property bool worked: !mine && (modelData.timeline || modelData.cards || []).length > 0   // v51
                        readonly property int remarks: (modelData.timeline || []).filter(function (s) { return s.k === "you"; }).length
'''),
    (r'''                                           detail: String(modelData.d || ""); output: String(modelData.out || ""); failed: !!modelData.err; files: String(modelData.f || "") } }
                        }
''',
     r'''                                           detail: String(modelData.d || ""); output: String(modelData.out || ""); failed: !!modelData.err; files: String(modelData.f || "")
                                           fold: true; imageOpener: view.openImage; cardStyle: chatUi.cardStyle } }
                            // v49: the run, folded to one summary row ("Worked 1m 20s · 10 steps · ● 1 warning ›")
                            Item { width: 1; height: msgAct.visible && msgItem.remarks > 0 ? 12 : 0 }
                            PanaceaClaudeActivity {
                                id: msgAct
                                visible: !empty
                                width: msgItem.width; sys: view.sys; r: view.boxR
                                imageOpener: view.openImage; live: false
                                steps: msgItem.steps
                                todos: msgItem.run.todos || []
                                secs: msgItem.run.secs !== undefined && msgItem.run.secs !== null ? msgItem.run.secs : -1
                                nOverride: msgItem.run.n !== undefined ? msgItem.run.n : -1
                                errOverride: msgItem.run.nerr !== undefined ? msgItem.run.nerr : -1
                                agentsOverride: msgItem.run.agents !== undefined ? msgItem.run.agents : -1
                            }
                        }
'''),
    (r'''                                       delegate: PanaceaClaudeFile { required property var modelData
                                           sys: view.sys; path: String(modelData); r: view.rInner } }
''',
     r'''                                       delegate: PanaceaClaudeFile { required property var modelData
                                           sys: view.sys; path: String(modelData); r: view.rInner; imageOpener: view.openImage } }
'''),
    (r'''                            height: msgItem.mine ? bubble.height : reply.height + 26
''',
     r'''                            height: msgItem.mine ? bubble.height : reply.y + reply.height + (msgItem.cmdReply ? 14 : 0) + 26
'''),
    (r'''                                       text: msgItem.mine ? msgBody.content : ""; color: view.sys.colFg; wrapMode: Text.Wrap
                                       textFormat: Text.PlainText; font.pixelSize: 13; lineHeight: 1.15 }
''',
     r'''                                       text: msgItem.mine ? (msgBody.content.charAt(0) === "/" ? view.slashHtml(msgBody.content) : msgBody.content) : ""; color: view.sys.colFg; wrapMode: Text.Wrap
                                       textFormat: msgItem.mine && msgBody.content.charAt(0) === "/" ? Text.StyledText : Text.PlainText; font.pixelSize: 13; lineHeight: 1.15 }
'''),
    (r'''                            PanaceaClaudeText {
                                id: reply
                                visible: !msgItem.mine
                                width: parent.width
                                sys: view.sys; r: view.rInner
                                text: msgItem.mine ? "" : msgBody.content
                            }
''',
     r'''                            Rectangle {   // v49: a /command's reply: a card, the command as its caption
                                visible: msgItem.cmdReply
                                width: parent.width; height: reply.height + 50; radius: view.boxR
                                color: chatUi.cardStyle === "light" ? view.sys.pk.on : view.sys.pk.surface
                                Text { x: 14; y: 12; text: msgItem.cmdName; color: chatUi.cardStyle === "light" ? (view.sys.pk.levelIndex > 0 ? Qt.darker(view.sys.pk.sysAccent, 1.35) : view.sys.pk.onInk) : view.sys.pk.codeAccent
                                       font { family: view.sys.fontFam; pixelSize: 11 } }
                            }
                            Row {   // v51: after the work, the reply - marked, so it's clear which block is the answer
                                visible: msgItem.worked && !msgItem.cmdReply
                                spacing: 6; height: 14
                                Rectangle { width: 6; height: 6; radius: 3; color: view.sys.pk.accentSubtle; anchors.verticalCenter: parent.verticalCenter }
                                Text { text: "Reply"; color: view.sys.pk.muted; anchors.verticalCenter: parent.verticalCenter
                                       font { family: view.sys.fontFam; pixelSize: 11 } }
                            }
                            PanaceaClaudeText {
                                id: reply
                                visible: !msgItem.mine
                                x: msgItem.cmdReply ? 14 : 0; y: msgItem.cmdReply ? 34 : msgItem.worked ? 22 : 0
                                width: parent.width - 2 * x
                                fg: msgItem.cmdReply && chatUi.cardStyle === "light" ? view.sys.pk.onInk : view.sys.colFg
                                sys: view.sys; r: view.rInner; imageOpener: view.openImage
                                text: msgItem.mine ? "" : msgBody.content
                            }
'''),
    (r'''                                y: msgItem.mine ? (bubble.height - height) / 2 : reply.height + 4
''',
     r'''                                y: msgItem.mine ? (bubble.height - height) / 2 : reply.y + reply.height + (msgItem.cmdReply ? 20 : 4)
'''),
    (r'''        Rectangle {
            id: picker
            Layout.fillWidth: true
            Layout.leftMargin: -3; Layout.rightMargin: -3
            visible: view.service === "chat" && view.pickerShown
            // concentric: rows are 24 px pills (radius 12), inset by the panel's radius minus 12
            readonly property real inset: Math.max(4, view.boxR - 12)
            Layout.preferredHeight: Math.min(pickList.contentHeight, 3 * 24) + 2 * inset     // 3 rows, like the CLI; arrows scroll
            radius: view.boxR
            color: Qt.tint(view.sys.colBg, Qt.rgba(1, 1, 1, 0.07))      // solid: nothing shows through
            ListView {
                id: pickList
                anchors.fill: parent; anchors.margins: picker.inset; clip: true
                model: view.picks
                currentIndex: view.pickIndex
                highlightMoveDuration: 90; highlightMoveVelocity: -1
                highlightResizeDuration: 0; highlightResizeVelocity: -1
                boundsBehavior: Flickable.StopAtBounds
                highlight: Rectangle { width: pickList.width; height: 24; radius: 12; color: Qt.rgba(1, 1, 1, 0.08) }
                delegate: Item {
                    required property var modelData
                    required property int index
                    width: pickList.width; height: 24
                    Text { id: pickName; x: 10; anchors.verticalCenter: parent.verticalCenter
                           text: "/" + modelData.name; color: view.sys.colFg; font { family: view.sys.fontFam; pixelSize: 11; bold: true } }
                    Text { anchors.left: pickName.right; anchors.leftMargin: 10; anchors.right: parent.right; anchors.rightMargin: 10
                           anchors.verticalCenter: parent.verticalCenter; elide: Text.ElideRight
                           text: modelData.description + (modelData.argumentHint ? "  ·  " + modelData.argumentHint : "")
                           color: view.sys.colMuted; font { pixelSize: 11; family: view.sys.fontBody } }
                    MouseArea {
                        anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                        onEntered: view.pickIndex = index
                        onClicked: { view.pickIndex = index; view.complete(true); input.forceActiveFocus(); }
                    }
                }
            }
        }
''',
     r'''        // v49: the / picker (rich: a short list + what the picked one does; simple: one grouped list),
        // and after a command with fixed choices, its choices as chips
        PanaceaClaudePicker {
            id: picker
            Layout.fillWidth: true
            Layout.leftMargin: -3; Layout.rightMargin: -3
            visible: view.service === "chat" && (view.pickerShown || !!view.argMode)
            Layout.preferredHeight: implicitHeight
            sys: view.sys; r: view.boxR
            style: chatUi.pickerStyle
            picks: view.picks; index: view.pickIndex
            query: view.pickToken ? view.pickToken.q : ""
            total: view.allCommands.length
            arg: view.pickerShown ? null : view.argMode
            onHovered: i => view.pickIndex = i
            onChosen: i => { view.pickIndex = i; view.complete(true); input.forceActiveFocus(); }
            onArgChosen: i => { view.setArg(i); view.send(); input.forceActiveFocus(); }
        }
'''),
    (r'''        Rectangle {
            Layout.fillWidth: true
            Layout.leftMargin: -3; Layout.rightMargin: -3   // 12 px from the island, like the bottom
            Layout.preferredHeight: Math.max(50, Math.min(110, input.contentHeight + 20))
            visible: view.service === "chat"
            // concentric with the island: its corner radius minus the 15 px the content sits inside it.
            // No outline; focus only lifts the fill a touch.
            radius: view.boxR
            color: input.activeFocus ? view.sys.pk.surfaceHover : view.sys.pk.surface
            Behavior on color { ColorAnimation { duration: 150 } }
            RowLayout {
                anchors.fill: parent; anchors.margins: 6; spacing: 8
                Rectangle {   // v39: drop the dictation
                    visible: view.voxHere
                    Layout.preferredWidth: 36; Layout.preferredHeight: 36; radius: view.rInner
                    color: voxDropMa.containsMouse ? view.sys.pk.hover : "transparent"
                    Behavior on color { ColorAnimation { duration: view.sys.pk.dFast } }
                    PkIcon { sys: view.sys; anchors.centerIn: parent; size: 18; name: "x"
                             color: voxDropMa.containsMouse ? view.sys.pk.fg : view.sys.pk.muted }
                    MouseArea { id: voxDropMa; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                                onClicked: view.sys.voxRun("cancel", "") }
                }
                Rectangle {
                    visible: !view.voxHere
                    Layout.preferredWidth: 36; Layout.preferredHeight: 36; radius: view.rInner
                    color: attachMouse.containsMouse ? view.sys.pk.hover : "transparent"
                    Behavior on color { ColorAnimation { duration: 150 } }
                    PanaceaClaudeIcon { anchors.centerIn: parent; width: 18; height: 18; kind: "attach"
                                        tint: attachMouse.containsMouse ? view.sys.colFg : view.sys.colMuted }
                    MouseArea { id: attachMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: view.sys.chatFilePickerOpen = true }
                }
                Item {
                    Layout.fillWidth: true; Layout.fillHeight: true
                    PkVoiceWave {   // v39
                        sys: view.sys; anchors.fill: parent; anchors.topMargin: 9; anchors.bottomMargin: 9
                        visible: view.voxHere
                        listening: view.voxHere && view.sys.voxState === "listening"
                        busy: view.voxHere && view.sys.voxState === "transcribing"
                    }
                    Flickable {
                        id: inputScroll; anchors.fill: parent; clip: true
                        visible: !view.voxHere
                        contentWidth: width; contentHeight: Math.max(height, input.contentHeight)
                        TextEdit {
                            id: input; focus: true; width: inputScroll.width; y: Math.max(0, (inputScroll.height - contentHeight) / 2); height: contentHeight
                            color: view.sys.colFg; font { family: view.sys.fontBody; pixelSize: 13 }
                            wrapMode: TextEdit.Wrap; selectByMouse: true
                            onCursorRectangleChanged: {
                                if (cursorRectangle.y + cursorRectangle.height > inputScroll.contentY + inputScroll.height) inputScroll.contentY = cursorRectangle.y + cursorRectangle.height - inputScroll.height;
                                else if (cursorRectangle.y < inputScroll.contentY) inputScroll.contentY = cursorRectangle.y;
                            }
                            Keys.onPressed: event => {
                                if ((event.modifiers & Qt.ControlModifier) && event.key === Qt.Key_N) { if (!view.busy) { view.sys.islandChatMessages = []; view.attachments = []; view.queue = []; input.text = ""; } event.accepted = true; }
                                else if ((event.modifiers & Qt.ControlModifier) && event.key === Qt.Key_V) { if (!pasteImage.running) pasteImage.running = true; event.accepted = true; }
                                else if (view.pickerShown && (event.key === Qt.Key_Down || event.key === Qt.Key_Up)) { view.pickIndex = (view.pickIndex + (event.key === Qt.Key_Down ? 1 : -1) + view.picks.length) % view.picks.length; event.accepted = true; }
                                else if (view.pickerShown && event.key === Qt.Key_Tab) { view.complete(false); event.accepted = true; }
                                else if (view.pickerShown && event.key === Qt.Key_Escape) { view.pickDismissed = input.text; event.accepted = true; }
                                else if ((event.key === Qt.Key_Return || event.key === Qt.Key_Enter) && !(event.modifiers & Qt.ShiftModifier)) { if (view.pickerShown) view.complete(true); else view.send(); event.accepted = true; }
                            }
                        }
                        Text { anchors.verticalCenter: parent.verticalCenter; visible: !input.text; text: "Message AI…"; color: view.sys.colMuted; font { family: view.sys.fontBody; pixelSize: 13 } }
                    }
                }
                Rectangle {   // v39: the mic; while it listens, a white check that ends it
                    readonly property bool rec: view.voxHere && view.sys.voxState === "listening"
                    readonly property bool wait: view.voxHere && view.sys.voxState === "transcribing"
                    Layout.preferredWidth: 36; Layout.preferredHeight: 36; radius: view.rInner
                    color: rec ? (micMa.containsMouse ? Qt.darker(view.sys.pk.on, 1.08) : view.sys.pk.on)
                               : (micMa.containsMouse ? view.sys.pk.hover : "transparent")
                    Behavior on color { ColorAnimation { duration: view.sys.pk.dFast } }
                    PkIcon { sys: view.sys; anchors.centerIn: parent; size: 18
                             name: parent.rec || parent.wait ? "check" : "microphone"   // Bold: Fill's check is a check-square
                             color: parent.rec ? view.sys.pk.onInk : micMa.containsMouse ? view.sys.pk.fg : view.sys.pk.muted
                             opacity: parent.wait ? 0.45 : 1 }
                    MouseArea { id: micMa; anchors.fill: parent; hoverEnabled: true; enabled: !parent.wait
                                cursorShape: Qt.PointingHandCursor; onClicked: view.sys.voxRun("toggle", "chat") }
                }
                Rectangle {
                    visible: !view.voxHere
                    readonly property bool ready: (input.text.trim().length || view.attachments.length) > 0
                    readonly property bool stop: view.busy && !ready
                    Layout.preferredWidth: 36; Layout.preferredHeight: 36; radius: view.rInner
                    color: ready ? view.sys.colFg : stop ? (stopMa.containsMouse ? Qt.rgba(1, 1, 1, 0.16) : Qt.rgba(1, 1, 1, 0.1)) : Qt.rgba(1, 1, 1, 0.06)
                    Behavior on color { ColorAnimation { duration: 150 } }
                    PanaceaClaudeIcon { anchors.centerIn: parent; width: 18; height: 18; kind: "send"; visible: !parent.stop
                                        tint: parent.ready ? view.sys.colBg : view.sys.colMuted }
                    Rectangle { anchors.centerIn: parent; visible: parent.stop; width: 10; height: 10; radius: 2.5; color: view.sys.colFg }
                    MouseArea { id: stopMa; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; enabled: parent.ready || parent.stop
                                onClicked: parent.stop ? view.interrupt() : view.send() }
                }
            }
        }
''',
     r'''        // v49: the chat's pictures on a shelf (the images chip in the box, or a click on any picture)
        Item {
            Layout.fillWidth: true
            Layout.leftMargin: -3; Layout.rightMargin: -3
            readonly property bool on: view.service === "chat" && view.shelfOpen && view.images.length > 0
            Layout.preferredHeight: on ? 60 : 0
            visible: Layout.preferredHeight > 0.5
            clip: true
            Behavior on Layout.preferredHeight { NumberAnimation { duration: view.sys.pk.dBase; easing.type: Easing.OutCubic } }
            PanaceaClaudeShelf {
                width: parent.width; height: 60
                y: parent.on ? 0 : 20
                Behavior on y { NumberAnimation { duration: view.sys.pk.dBase; easing.type: Easing.OutCubic } }
                sys: view.sys; r: view.boxR
                images: view.images; current: view.viewIdx
                onPicked: i => { view.viewIdx = i; viewer.forceActiveFocus(); }
                onClosed: { view.shelfOpen = false; view.closeViewer(); }
            }
        }
        // v49: composer-first - no header. The text on top; under it the box's own toolbar: files,
        // the model, the pictures, how full the context is, a new chat, the mic and send / Stop.
        Rectangle {
            id: composer
            Layout.fillWidth: true
            Layout.leftMargin: -3; Layout.rightMargin: -3   // 12 px from the island, like the bottom
            readonly property real inputH: Math.max(20, Math.min(92, input.contentHeight))
            Layout.preferredHeight: view.voxHere ? 7 + 34 + 7 : 12 + inputH + 4 + 34 + 7   // v55: dictation = one row
            visible: view.service === "chat"
            // concentric with the island: its corner radius minus the 15 px the content sits inside it.
            // No outline; focus only lifts the fill a touch.
            radius: view.boxR
            color: input.activeFocus ? view.sys.pk.surfaceHover : view.sys.pk.surface
            Behavior on color { ColorAnimation { duration: 150 } }
            Item {
                id: inputArea
                x: 15; y: 12; width: parent.width - 30; height: composer.inputH
                Flickable {
                    id: inputScroll; anchors.fill: parent; clip: true
                    visible: !view.voxHere
                    contentWidth: width; contentHeight: Math.max(height, input.contentHeight)
                    TextEdit {
                        id: input; focus: true; width: inputScroll.width; height: contentHeight
                        color: view.sys.colFg; font { family: view.sys.fontBody; pixelSize: 13 }
                        wrapMode: TextEdit.Wrap; selectByMouse: true
                        onCursorRectangleChanged: {
                            if (cursorRectangle.y + cursorRectangle.height > inputScroll.contentY + inputScroll.height) inputScroll.contentY = cursorRectangle.y + cursorRectangle.height - inputScroll.height;
                            else if (cursorRectangle.y < inputScroll.contentY) inputScroll.contentY = cursorRectangle.y;
                        }
                        Keys.onPressed: event => {
                            if ((event.modifiers & Qt.ControlModifier) && event.key === Qt.Key_N) { if (!view.busy) { view.sys.islandChatMessages = []; view.attachments = []; view.queue = []; view.extraImages = []; input.text = ""; } event.accepted = true; }
                            else if ((event.modifiers & Qt.ControlModifier) && event.key === Qt.Key_V) { if (!pasteImage.running) pasteImage.running = true; event.accepted = true; }
                            else if (view.pickerShown && (event.key === Qt.Key_Down || event.key === Qt.Key_Up)) { view.pickIndex = (view.pickIndex + (event.key === Qt.Key_Down ? 1 : -1) + view.picks.length) % view.picks.length; event.accepted = true; }
                            else if (view.pickerShown && event.key === Qt.Key_Tab) { view.complete(false); event.accepted = true; }
                            else if (view.argMode && (event.key === Qt.Key_Tab || event.key === Qt.Key_Backtab)) { view.cycleArg(event.key === Qt.Key_Backtab ? -1 : 1); event.accepted = true; }
                            else if ((view.pickerShown || view.argMode) && event.key === Qt.Key_Escape) { view.pickDismissed = input.text; event.accepted = true; }
                            else if (event.key === Qt.Key_Escape && (view.viewIdx >= 0 || view.shelfOpen || view.modelMenu)) { view.goBack(); event.accepted = true; }
                            else if ((event.key === Qt.Key_Return || event.key === Qt.Key_Enter) && !(event.modifiers & Qt.ShiftModifier)) {
                                if (view.pickerShown) view.complete(true);
                                else if (!input.text.trim() && view.approval && view.approval.id) view.answerApproval("allow");   // v53: ↵ allows once
                                else { view.takeArg(); view.send(); }
                                event.accepted = true;
                            }
                        }
                    }
                    Text { anchors.verticalCenter: parent.verticalCenter; visible: !input.text; text: "Message AI…  (/ for commands)"; color: view.sys.colMuted; font { family: view.sys.fontBody; pixelSize: 13 } }
                    // v49: the best command match in grey, right after what you typed (Tab takes it)
                    Text {
                        visible: view.ghost.length > 0
                        x: input.cursorRectangle.x + 1; y: input.y + input.cursorRectangle.y
                        height: input.cursorRectangle.height; verticalAlignment: Text.AlignVCenter
                        text: view.ghost; color: view.sys.pk.faint
                        font: input.font
                    }
                }
            }
            RowLayout {
                id: toolbar
                x: 7; width: parent.width - 14; y: parent.height - 7 - 34; height: 34
                spacing: 2
                Rectangle {   // v39: drop the dictation
                    visible: view.voxHere
                    Layout.preferredWidth: 34; Layout.preferredHeight: 34; radius: 17
                    color: voxDropMa.containsMouse ? view.sys.pk.hover : "transparent"
                    Behavior on color { ColorAnimation { duration: view.sys.pk.dFast } }
                    PkIcon { sys: view.sys; anchors.centerIn: parent; size: 18; name: "x"
                             color: voxDropMa.containsMouse ? view.sys.pk.fg : view.sys.pk.muted }
                    MouseArea { id: voxDropMa; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                                onClicked: view.sys.voxRun("cancel", "") }
                }
                Rectangle {   // files
                    visible: !view.voxHere
                    Layout.preferredWidth: 34; Layout.preferredHeight: 34; radius: 17
                    color: attachMouse.containsMouse ? view.sys.pk.hover : "transparent"
                    Behavior on color { ColorAnimation { duration: 150 } }
                    PanaceaClaudeIcon { anchors.centerIn: parent; width: 18; height: 18; kind: "attach"
                                        tint: attachMouse.containsMouse ? view.sys.colFg : view.sys.colMuted }
                    MouseArea { id: attachMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: view.sys.chatFilePickerOpen = true }
                }
                Rectangle {   // the model: a pill, a click opens the menu above it
                    id: modelPill
                    visible: !view.voxHere   // v55
                    Layout.preferredWidth: modelRow.implicitWidth + 22; Layout.preferredHeight: 28; radius: 14
                    color: view.modelMenu ? view.sys.pk.selected : modelMa.containsMouse ? view.sys.pk.surface : view.sys.pk.surfaceLow
                    Behavior on color { ColorAnimation { duration: view.sys.pk.dFast } }
                    Row {
                        id: modelRow; anchors.centerIn: parent; spacing: 5
                        Text { anchors.verticalCenter: parent.verticalCenter; text: view.modelName
                               color: modelMa.containsMouse || view.modelMenu ? view.sys.colFg : view.sys.pk.soft
                               font { family: view.sys.fontBody; pixelSize: 12; bold: true } }
                        PkIcon { anchors.verticalCenter: parent.verticalCenter; sys: view.sys; name: view.modelMenu ? "caret-up" : "caret-down"; size: 11
                                 color: view.sys.pk.muted }
                    }
                    MouseArea { id: modelMa; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                                onClicked: view.modelMenu = !view.modelMenu }
                }
                Item {   // v55: the spacer; while dictating, the voice wave between x and the check
                    Layout.fillWidth: true; Layout.fillHeight: true
                    PkVoiceWave {
                        sys: view.sys; anchors.fill: parent; anchors.leftMargin: 6; anchors.rightMargin: 6
                        anchors.topMargin: 7; anchors.bottomMargin: 7
                        visible: view.voxHere
                        listening: view.voxHere && view.sys.voxState === "listening"
                        busy: view.voxHere && view.sys.voxState === "transcribing"
                    }
                }
                Rectangle {   // v49: the chat's pictures - opens the shelf
                    visible: view.images.length > 0 && !view.voxHere
                    Layout.preferredWidth: imgRow.implicitWidth + 18; Layout.preferredHeight: 28; radius: 14
                    color: view.shelfOpen ? view.sys.pk.selected : imgMa.containsMouse ? view.sys.pk.hover : "transparent"
                    Behavior on color { ColorAnimation { duration: view.sys.pk.dFast } }
                    Row {
                        id: imgRow; anchors.centerIn: parent; spacing: 5
                        PkIcon { anchors.verticalCenter: parent.verticalCenter; sys: view.sys; name: "images"; size: 15
                                 color: view.shelfOpen || imgMa.containsMouse ? view.sys.colFg : view.sys.pk.muted }
                        Text { anchors.verticalCenter: parent.verticalCenter; text: view.images.length
                               color: view.shelfOpen || imgMa.containsMouse ? view.sys.colFg : view.sys.pk.muted
                               font { family: view.sys.fontBody; pixelSize: 11 } }
                    }
                    MouseArea { id: imgMa; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                                onClicked: { view.shelfOpen = !view.shelfOpen; if (!view.shelfOpen) view.closeViewer(); } }
                }
                Item {   // v49: how full the conversation is (from the last reply)
                    visible: view.ctxTokens > 0 && !view.voxHere
                    Layout.preferredWidth: ctxRow.implicitWidth + 12; Layout.preferredHeight: 28
                    Row {
                        id: ctxRow; anchors.centerIn: parent; spacing: 5
                        Canvas {
                            id: ctxRing
                            width: 14; height: 14; anchors.verticalCenter: parent.verticalCenter
                            property real used: view.ctxUsed
                            onUsedChanged: requestPaint()
                            onPaint: {
                                var c = getContext("2d"); c.reset();
                                var w = 2.2, r = (width - w) / 2;
                                c.lineWidth = w; c.lineCap = "round";
                                c.beginPath(); c.arc(width / 2, height / 2, r, 0, 2 * Math.PI); c.strokeStyle = view.sys.pk.track; c.stroke();
                                if (used > 0) { c.beginPath(); c.arc(width / 2, height / 2, r, -Math.PI / 2, -Math.PI / 2 + 2 * Math.PI * used);
                                                c.strokeStyle = used > 0.85 ? view.sys.pk.accent : view.sys.pk.on; c.stroke(); }
                            }
                        }
                        Text { anchors.verticalCenter: parent.verticalCenter; text: Math.round(view.ctxUsed * 100) + "%"
                               color: view.ctxUsed > 0.85 ? view.sys.pk.accentText : view.sys.pk.muted
                               font { family: view.sys.fontBody; pixelSize: 11 } }
                    }
                }
                Rectangle {   // v49: a new chat (was the header's broom)
                    visible: !view.voxHere
                    Layout.preferredWidth: 34; Layout.preferredHeight: 34; radius: 17
                    color: newMouse.containsMouse && !view.busy ? view.sys.pk.hover : "transparent"
                    opacity: view.busy ? 0.35 : 1
                    Behavior on color { ColorAnimation { duration: 150 } }
                    PkIcon { sys: view.sys; anchors.centerIn: parent; name: "note-pencil"; size: 18
                             color: newMouse.containsMouse ? view.sys.colFg : view.sys.colMuted }
                    MouseArea {
                        id: newMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                        enabled: !view.busy
                        onClicked: { view.sys.islandChatMessages = []; view.attachments = []; view.queue = []; view.extraImages = []; view.viewIdx = -1; view.shelfOpen = false; }
                    }
                }
                Rectangle {   // v39: the mic; while it listens, a white check that ends it
                    readonly property bool rec: view.voxHere && view.sys.voxState === "listening"
                    readonly property bool wait: view.voxHere && view.sys.voxState === "transcribing"
                    Layout.preferredWidth: 34; Layout.preferredHeight: 34; radius: 17
                    color: rec ? (micMa.containsMouse ? Qt.darker(view.sys.pk.on, 1.08) : view.sys.pk.on)
                               : (micMa.containsMouse ? view.sys.pk.hover : "transparent")
                    Behavior on color { ColorAnimation { duration: view.sys.pk.dFast } }
                    PkIcon { sys: view.sys; anchors.centerIn: parent; size: 18
                             name: parent.rec || parent.wait ? "check" : "microphone"   // Bold: Fill's check is a check-square
                             color: parent.rec ? view.sys.pk.onInk : micMa.containsMouse ? view.sys.pk.fg : view.sys.pk.muted
                             opacity: parent.wait ? 0.45 : 1 }
                    MouseArea { id: micMa; anchors.fill: parent; hoverEnabled: true; enabled: !parent.wait
                                cursorShape: Qt.PointingHandCursor; onClicked: view.sys.voxRun("toggle", "chat") }
                }
                Rectangle {   // send; while Claude works with nothing typed, a white Stop
                    visible: !view.voxHere
                    readonly property bool ready: (input.text.trim().length || view.attachments.length) > 0
                    readonly property bool stop: view.busy && !ready
                    Layout.preferredWidth: 34; Layout.preferredHeight: 34; radius: 17
                    color: ready || stop ? (stopMa.pressed ? Qt.darker(view.sys.pk.on, 1.12) : view.sys.colFg) : view.sys.pk.control
                    Behavior on color { ColorAnimation { duration: 150 } }
                    PanaceaClaudeIcon { anchors.centerIn: parent; width: 18; height: 18; kind: "send"; visible: !parent.stop
                                        tint: parent.ready ? view.sys.colBg : view.sys.colMuted }
                    Rectangle { anchors.centerIn: parent; visible: parent.stop; width: 11; height: 11; radius: 2.5; color: view.sys.colBg }
                    MouseArea { id: stopMa; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; enabled: parent.ready || parent.stop
                                onClicked: parent.stop ? view.interrupt() : view.send() }
                }
            }
        }
'''),
    (r'''    }
    Column {
        anchors.centerIn: parent
''',
     r'''    }
    // v51: the message list fades out at its edges, only where there is more to scroll to
    Rectangle {
        x: scroll.x - 2; y: scroll.y; width: scroll.width + 4; height: 26; z: 5
        visible: view.service === "chat"
        opacity: scroll.contentItem && scroll.contentItem.contentY > 2 ? 1 : 0
        Behavior on opacity { NumberAnimation { duration: view.sys.pk.dBase } }
        gradient: Gradient { GradientStop { position: 0; color: view.sys.colBg } GradientStop { position: 1; color: Qt.rgba(view.sys.colBg.r, view.sys.colBg.g, view.sys.colBg.b, 0) } }
    }
    Rectangle {
        x: scroll.x - 2; y: scroll.y + scroll.height - height; width: scroll.width + 4; height: 26; z: 5
        visible: view.service === "chat"
        opacity: scroll.contentItem && scroll.contentItem.contentY < scroll.contentHeight - scroll.height - 2 ? 1 : 0
        Behavior on opacity { NumberAnimation { duration: view.sys.pk.dBase } }
        gradient: Gradient { GradientStop { position: 0; color: Qt.rgba(view.sys.colBg.r, view.sys.colBg.g, view.sys.colBg.b, 0) } GradientStop { position: 1; color: view.sys.colBg } }
    }
    // v49: a picture over the thread only (the box and the shelf stay); × or Esc: back where you were
    PanaceaClaudeViewer {
        id: viewer
        x: scroll.x - 2; y: scroll.y; width: scroll.width + 4; height: scroll.height
        z: 20
        sys: view.sys
        images: view.images
        index: Math.max(0, view.viewIdx)
        opacity: view.viewIdx >= 0 ? 1 : 0
        visible: opacity > 0.01
        enabled: view.viewIdx >= 0
        Behavior on opacity { NumberAnimation { duration: view.sys.pk.dBase; easing.type: Easing.OutCubic } }
        onClosed: view.closeViewer()
        onMoved: i => view.viewIdx = i
    }
    // v49: the model menu, over the toolbar's pill
    MouseArea {
        anchors.fill: parent; z: 29
        visible: view.modelMenu
        onClicked: view.modelMenu = false
    }
    Rectangle {
        id: modelMenuBox
        z: 30
        visible: view.modelMenu
        readonly property point at: view.modelMenu ? modelPill.mapToItem(view, 0, 0) : Qt.point(0, 0)
        x: at.x; y: at.y - height - 8
        width: 220; height: menuCol.implicitHeight + 12
        radius: view.rInner
        color: view.sys.pk.raised
        Column {
            id: menuCol
            x: 6; y: 6; width: parent.width - 12
            Repeater {
                model: view.models
                delegate: Rectangle {
                    required property var modelData
                    readonly property bool on: (view.sys.cfg.aiModel || "opus") === modelData.id
                    width: menuCol.width; height: 40; radius: Math.max(6, view.rInner - 6)
                    color: mMa.containsMouse ? view.sys.pk.hover : "transparent"
                    Column {
                        x: 10; anchors.verticalCenter: parent.verticalCenter; spacing: 1
                        Text { text: modelData.name; color: view.sys.colFg; font { family: view.sys.fontBody; pixelSize: 12; bold: true } }
                        Text { text: modelData.note; color: view.sys.pk.muted; font { family: view.sys.fontBody; pixelSize: 11 } }
                    }
                    PkIcon { visible: parent.on; anchors.right: parent.right; anchors.rightMargin: 10; anchors.verticalCenter: parent.verticalCenter
                             sys: view.sys; name: "check"; size: 14; color: view.sys.colFg }
                    MouseArea { id: mMa; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                                onClicked: { view.sys.cfg.aiModel = parent.modelData.id; view.sys.saveCfg(); view.modelMenu = false; input.forceActiveFocus(); } }
                }
            }
        }
    }
    Column {
        anchors.centerIn: parent
'''),
    (r'''import Quickshell.Io
''',
     r'''import Quickshell.Io
import "PanaceaClaudeSteps.js" as Steps   // v52
'''),
    (r'''                        readonly property bool worked: !mine && (modelData.timeline || modelData.cards || []).length > 0   // v51
                        readonly property int remarks: (modelData.timeline || []).filter(function (s) { return s.k === "you"; }).length
''',
     r'''                        readonly property bool worked: false
                        // v54: the turn as it happened - every remark a message, the tools between them one work line
                        readonly property var blocks: mine ? [] : Steps.blocks(modelData.steps || modelData.timeline
                            || (modelData.cards || []).map(function (c) { return Object.assign({ k: "card" }, c); }), modelData.content)
                        readonly property int remarks: 0
'''),
    (r'''                        readonly property var steps: msgItem.modelData.timeline || (msgItem.modelData.cards''',
     r'''                        readonly property var steps: [] || (msgItem.modelData.cards'''),
    (r'''                        // the reply's timeline - remarks, the tools it ran''',
     r'''                        Repeater { model: msgItem.blocks   // v54
                                   delegate: PanaceaClaudeBlock { required property var modelData
                                       width: msgItem.width; sys: view.sys; b: modelData; boxR: view.boxR; rInner: view.rInner
                                       imageOpener: view.openImage } }
                        // the reply's timeline - remarks, the tools it ran'''),
    (r'''    function buildTimeline() {
        var steps = view.live.steps || [], ap''',
     r'''    function buildTimeline() {
        var steps = view.liveSeg.cur, ap'''),
    (r'''    property var live: ({ busy: false, steps: [] })
''',
     r'''    property var live: ({ busy: false, steps: [] })
    // ---- v54: the run as a thread, like Claude Code's own: each remark of Claude's a message, your
    // messages bubbles, the tool steps between two remarks one work line where they happened. Only
    // the work going on now is the live line, always last. Every step seen is kept in a small file
    // (the bridge only keeps its newest), and goes with the reply when it lands.
    property var midSteps: []
    property var midSeen: ({})          // when each piece began (epoch s), for the live line's time
    property real midAt: 0
    readonly property var allSteps: view.live.busy ? Steps.mergeSteps(view.midSteps, view.live.steps || []) : []
    readonly property var liveBlocks: Steps.blocks(view.allSteps)
    readonly property bool liveTailWork: liveBlocks.length > 0 && liveBlocks[liveBlocks.length - 1].k === "work"
    readonly property var liveSeg: ({ cur: view.liveTailWork ? view.liveBlocks[view.liveBlocks.length - 1].steps : [] })
    readonly property real segStart: {
        var st = view.live.started || 0, bl = view.liveBlocks;
        if (!bl.length) return st;
        var last = bl[bl.length - 1], first = last.k === "work" ? last.steps[0] : null;
        if (first && first.ts !== undefined) return st + first.ts;
        if (view.midSeen[last.key] !== undefined) return view.midSeen[last.key];
        return st;
    }
    ListModel { id: liveBlockModel }
    onLiveBlocksChanged: { Qt.callLater(view.keepMid); view.syncBlocks(); }
    // the pieces above the live line, row by row: a row only changes when its piece does
    function syncBlocks() {
        var bl = view.liveTailWork ? view.liveBlocks.slice(0, -1) : view.liveBlocks;
        for (var i = 0; i < bl.length; i++) {
            var j = JSON.stringify(bl[i]);
            if (i < liveBlockModel.count) { if (liveBlockModel.get(i).j !== j) liveBlockModel.setProperty(i, "j", j); }
            else liveBlockModel.append({ j: j });
        }
        while (liveBlockModel.count > bl.length) liveBlockModel.remove(liveBlockModel.count - 1);
    }
    FileView { id: midFile; path: Quickshell.env("HOME") + "/.local/state/panacea-claude/midrun2.json"
               blockLoading: true; printErrors: false }
    function stepsSig(a) { var d = 0; for (var i = 0; i < a.length; i++) if (a[i].done !== false) d++; return a.length + ":" + d + ":" + (a.length ? Steps.stepKey(a[a.length - 1]) : ""); }
    function keepMid() {
        var at = view.live.at;
        if (!view.live.busy || !at) return;
        if (view.midAt !== at) {
            view.midAt = at; var steps = [], seen = ({});
            midFile.reload();
            try { var o = JSON.parse(midFile.text() || "{}"); if (o && o.at === at) { steps = o.steps || []; seen = o.seen || ({}); } } catch (e) {}
            view.midSeen = seen; view.midSteps = steps;
            return;                       // the bindings run again with what was kept
        }
        var merged = view.allSteps, ch = view.stepsSig(merged) !== view.stepsSig(view.midSteps);
        var bl = view.liveBlocks;
        if (bl.length && view.midSeen[bl[bl.length - 1].key] === undefined) {
            var s2 = Object.assign({}, view.midSeen); s2[bl[bl.length - 1].key] = Date.now() / 1000; view.midSeen = s2; ch = true;
        }
        if (!ch) return;
        view.midSteps = merged;
        midFile.setText(JSON.stringify({ at: at, steps: merged.slice(-1500), seen: view.midSeen }));
    }
    function clearMid() {
        if (!view.midSteps.length && !view.midAt) return;
        view.midSteps = []; view.midSeen = ({}); view.midAt = 0;
        midFile.setText("{}");
    }
'''),
    (r'''                    Repeater {
                        model: timelineModel
''',
     r'''                    Repeater { model: liveBlockModel   // v54: the thread so far in this turn
                               delegate: PanaceaClaudeBlock { required property string j
                                   width: parent.width; sys: view.sys; b: JSON.parse(j); boxR: view.boxR; rInner: view.rInner
                                   imageOpener: view.openImage; bottomPadding: 14 } }
                    Repeater {
                        model: timelineModel
'''),
    (r'''                        steps: view.live.steps || []
                        todos: view.live.todos || []
                        started: view.live.started || 0
                        mood: view.statusMood
                        nOverride: view.live.n !== undefined ? view.live.n : -1
                        errOverride: view.live.nerr !== undefined ? view.live.nerr : -1
                        agentsOverride: view.live.agents !== undefined ? view.live.agents : -1
''',
     r'''                        steps: view.liveSeg.cur   // v54: the work going on now
                        todos: view.live.todos || []
                        started: view.segStart
                        mood: view.statusMood
'''),
    (r'''timeline: timeline || [], run: r, ctx: run.ctx || 0 }); view.sys.islandChatMessages = a; }
''',
     r'''timeline: timeline || [], run: r, ctx: run.ctx || 0,
                 steps: Steps.mergeSteps(view.midSteps, timeline || []) }); view.sys.islandChatMessages = a; }   // v54
        view.clearMid();
'''),
    (r'''            property real lastH: 0
''',
     r'''            property real lastH: 0
            property real lastAvail: 0
            onAvailableHeightChanged: {
                if (contentItem && lastAvail > 0 && contentItem.contentY >= contentHeight - lastAvail - 40)
                    contentItem.contentY = Math.max(0, contentHeight - availableHeight);
                lastAvail = availableHeight;
            }
'''),
    (r'''                        wrapMode: TextEdit.Wrap; selectByMouse: true
''',
     r'''                        wrapMode: TextEdit.Wrap; selectByMouse: true
                        selectionColor: view.sys.pk.selectionAccent; selectedTextColor: view.sys.pk.fg   // v91
'''),
]
# ==== v49 (end) ====


# ==== v80: every model speaks as itself (multi-lab bridge: panacea-claude-bridge docs/PROVIDERS.md) ====
# The bridge tags every run with lab / labName / model (live.json, approval.json, the reply's live.last with
# switched + err). The chat reads them: the model menu lists the connected labs' models (ids "lab:model"; a bare
# opus/sonnet/haiku stays Claude), each AI message carries its lab's static logo and a "Switched to X" line, the
# thinking line and the approval card show the lab's ANIMATED mark (PkLabMark; Claude keeps its critter) and say
# "Grok wants to run a command", and error cards name the lab and use the bridge's error kind.
V80_HELPERS = [
    ("V49", "PanaceaClaudeActivity.qml", "    property string mood: \"thinking\"  // thinking | working | waiting (a card needs you)\n",
     "    property string mood: \"thinking\"  // thinking | working | waiting (a card needs you)\n"
     "    property string lab: \"claude\"      // v80: who is working (the animated mark and the words follow it)\n"
     "    property string labName: \"Claude\"\n", 1),
    ("V49", "PanaceaClaudeActivity.qml", "(m.action || \"Thinking\")",
     "(m.action || (lab !== \"claude\" ? labName + \" is thinking\" : \"Thinking\"))", 1),
    ("V49", "PanaceaClaudeActivity.qml", "            PanaceaClaudeCritter {\n                id: critter\n                visible: ac.live\n",
     "            PkLabMark {   // v80: another lab's animated mark in its place (Claude keeps the critter)\n"
     "                visible: ac.live && (ac.lab !== \"claude\" || (ac.sys && ac.sys.pk && ac.sys.pk.prefs.adapter.aiOrbOnly))   // v94: Settings > AI orb for every model\n"
     "                x: head.lx; anchors.verticalCenter: parent.verticalCenter\n"
     "                sys: ac.sys; lab: ac.lab; size: 22\n"
     "                state: ac.mood === \"waiting\" ? \"needs\" : ac.mood\n"
     "            }\n"
     "            PanaceaClaudeCritter {\n                id: critter\n                visible: ac.live && ac.lab === \"claude\" && !(ac.sys && ac.sys.pk && ac.sys.pk.prefs.adapter.aiOrbOnly)\n", 1),
    ("EXTRA", "PanaceaClaudeStep.qml", "    property string answer: \"\"        // ask: \"\" while waiting, then allow | deny\n",
     "    property string answer: \"\"        // ask: \"\" while waiting, then allow | deny\n"
     "    property string lab: \"claude\"      // v80: who is asking (name + animated mark)\n"
     "    property string labName: \"AI\"\n", 1),
    ("EXTRA", "PanaceaClaudeStep.qml", "                PanaceaClaudeCritter { id: apCritter; y: 2; px: 2; mood: st.answer === \"\" ? \"asking\" : \"working\" }\n",
     "                PanaceaClaudeCritter { id: apCritter; y: 2; px: 2; mood: st.answer === \"\" ? \"asking\" : \"working\"; visible: st.lab === \"claude\" && !(st.sys && st.sys.pk && st.sys.pk.prefs.adapter.aiOrbOnly) }\n"
     "                PkLabMark { y: 0; sys: st.sys; lab: st.lab; size: 22; visible: st.lab !== \"claude\" || (st.sys && st.sys.pk && st.sys.pk.prefs.adapter.aiOrbOnly)   // v80, v94\n"
     "                            bgc: st.light ? st.t.on : st.t.surfaceSolid; state: st.answer === \"\" ? \"needs\" : \"working\" }\n", 1),
    ("EXTRA", "PanaceaClaudeStep.qml", "text: \"AI wants to \" + st.cardTitle", "text: st.labName + \" wants to \" + st.cardTitle", 1),
]


def apply_v80_helpers():
    for d, name, old, new, n in V80_HELPERS:
        tbl = V49_EXTRA if d == "V49" else EXTRA
        if tbl[name].count(old) != n:
            print(f"chat-patch: v80 helper anchor not found in {name}: {old[:50]!r} - untouched", file=sys.stderr)
            return False
        tbl[name] = tbl[name].replace(old, new)
    return True


V80 = [
    # the model menu: Claude's three exactly as ever, then every connected lab's models
    ('    readonly property var models: [{ id: "opus", name: "Opus", note: "deepest, slowest" },\n'
     '                                   { id: "sonnet", name: "Sonnet", note: "fast and capable" },\n'
     '                                   { id: "haiku", name: "Haiku", note: "fastest, lightest" }]\n',
     '    readonly property var models: {   // panacea-local chat patch v80: only a signed-in lab, or one with a key\n'
     '        var out = [], labs = ["claude", "openai", "gemini", "grok", "copilot", "openrouter"];\n'
     '        var claudeFallback = [{ id: "opus", name: "Opus 5.5", note: "deepest, slowest" },\n'
     '                              { id: "sonnet", name: "Sonnet 5.5", note: "fast and capable" },\n'
     '                              { id: "haiku", name: "Haiku 5.5", note: "fastest, lightest" }];\n'
     '        for (var i = 0; i < labs.length; i++) {\n'
     '            if (!aiBe.connected(labs[i])) continue;\n'
     '            var l = aiBe.modelList(labs[i]), nm = (aiBe.lab(labs[i]) || {}).name || labs[i];\n'
     '            if (labs[i] === "claude" && !l.length) l = claudeFallback;\n'
     '            for (var j = 0; j < l.length; j++) {\n'
     '                var id = labs[i] === "claude" ? l[j].id : labs[i] + ":" + l[j].id;\n'
     '                out.push({ id: id, name: l[j].name, note: labs[i] === "claude" ? (l[j].note || "") : nm, lab: labs[i] });\n'
     '            }\n'
     '        }\n'
     '        return out;\n'
     '    }\n', 1),
    ('    AiBackend { id: aiBe; polling: view.visible && view.service === "chat" }\n',
     '    AiBackend { id: aiBe; polling: view.visible && view.service === "chat"; onLoadedChanged: if (loaded) loadAllModels() }   // v80: the model menu\n', 1),
    # v81: the active lab (pill logo) and a name that understands "claude:opus" / "lab:model"
    ('    readonly property string modelName: { var id = view.sys.cfg.aiModel || "opus";\n',
     '    readonly property string modelLab: { var s = String(view.sys.cfg.aiModel || "opus"), k = s.indexOf(":"); return k > 0 ? s.slice(0, k) : "claude"; }   // v81\n'
     '    readonly property string modelName: { var id = String(view.sys.cfg.aiModel || "opus").replace(/^claude:/, "");\n', 1),
    ('        return String(id).charAt(0).toUpperCase() + String(id).slice(1); }\n',
     '        id = String(id).replace(/^[a-z]+:/, ""); return id.charAt(0).toUpperCase() + id.slice(1); }   // v81\n', 1),
    # who is working now (from the bridge's live.json)
    ('        : ((live.steps || []).length && live.steps[live.steps.length - 1].k === "tool") ? "working" : "thinking"\n',
     '        : ((live.steps || []).length && live.steps[live.steps.length - 1].k === "tool") ? "working" : "thinking"\n'
     '    // v82: who is working comes from the model the message was SENT with (set at send time), then the bridge, then the picker -\n'
     '    // never a default Claude, so no flash of the critter before the bridge reports a lab\n'
     '    property string runLab: ""\n'
     '    readonly property string liveLabId: view.runLab || (live && live.busy && live.lab) || view.modelLab\n'
     '    function labTitle(id) { var l = aiBe.lab(id); return (l && l.name) || (id === "claude" ? "Claude" : String(id).charAt(0).toUpperCase() + String(id).slice(1)); }\n'
     '    readonly property var liveLab: ({ id: view.liveLabId, name: (live && live.lab === view.liveLabId && live.labName) ? live.labName : view.labTitle(view.liveLabId), model: (live && live.model) || "" })   // panacea-local chat patch v82\n'
     '    Connections { target: view; function onBusyChanged() { if (!view.busy) view.runLab = ""; } }\n'
     '    // v82: "Switched to <model>" where consecutive turns use different models (known from each message, so it survives a reload)\n'
     '    function modelKey(lab, model) { return String(lab || "claude") + ":" + String(model || "").replace(/^[a-z]+:/, ""); }\n'
     '    function userKey(m, next) {\n'
     '        if (m.mdl) { var s = String(m.mdl), k = s.indexOf(":"); return k > 0 ? view.modelKey(s.slice(0, k), s.slice(k + 1)) : view.modelKey("claude", s); }\n'
     '        return next && next.role === "assistant" && next.lab ? view.modelKey(next.lab, next.model) : "";\n'
     '    }\n'
     '    function prettyModel(lab, mdl) {\n'
     '        var id = lab === "claude" ? mdl : lab + ":" + mdl, ms = view.models, nm = "";\n'
     '        for (var i = 0; i < ms.length; i++) if (ms[i].id === id) { nm = ms[i].name; break; }\n'
     '        var ln = view.labTitle(lab);\n'
     '        if (!nm) nm = String(mdl || "").split(/[-_ ]+/).map(function (w) { return w.charAt(0).toUpperCase() + w.slice(1); }).join(" ");\n'
     '        return nm.toLowerCase().indexOf(ln.toLowerCase()) === 0 ? nm : (ln + (nm ? " " + nm : ""));\n'
     '    }\n'
     '    function switchAt(n) {\n'
     '        var ms = view.sys.islandChatMessages, m = ms[n];\n'
     '        if (!m || m.role !== "user") return null;\n'
     '        var cur = view.userKey(m, ms[n + 1]);\n'
     '        if (!cur) return null;\n'
     '        for (var i = n - 1; i >= 0; i--) if (ms[i].role === "assistant" && ms[i].lab) {\n'
     '            if (view.modelKey(ms[i].lab, ms[i].model) === cur) return null;\n'
     '            var lab = cur.split(":")[0];\n'
     '            return { lab: lab, text: "Switched to " + view.prettyModel(lab, cur.slice(lab.length + 1)) };\n'
     '        }\n'
     '        return null;\n'
     '    }\n', 1),
    # v82: the message in flight remembers the model it was sent with
    ('        a.push({role:"user", content:msg, at:Date.now(), files:attachments.slice()});',
     '        view.runLab = view.modelLab;   // v82\n        a.push({role:"user", content:msg, at:Date.now(), mdl:String(view.sys.cfg.aiModel || "opus"), files:attachments.slice()});', 1),
    ('                        mood: view.statusMood\n',
     '                        mood: view.statusMood; lab: view.liveLab.id; labName: view.liveLab.name   // v80\n', 1),
    ('                            onChosen: c => view.answerApproval(c)\n',
     '                            lab: view.liveLab.id; labName: view.liveLab.name   // v80\n                            onChosen: c => view.answerApproval(c)\n', 1),
    # the reply keeps who answered; the bridge's error kind makes the card
    ('    function finish(answer, cards, timeline, run) {\n', '    function finish(answer, cards, timeline, run, meta) {   // v80: meta = live.last (lab, model, switched, err)\n        meta = meta || {};\n', 1),
    ('{ role: "assistant", content: answer, cards: cards || [], timeline: timeline || [], run: r, ctx: run.ctx || 0,',
     '{ role: "assistant", content: answer, cards: cards || [], timeline: timeline || [], run: r, ctx: run.ctx || 0,\n'
     '                 lab: meta.lab || "", labName: meta.labName || "", model: meta.model || "", switched: meta.switched || null,   // v80', 1),
    ('        view.aiErr = String(answer).indexOf("Error:") === 0 ? view.classifyErr(answer) : null;   // panacea-local chat patch v78\n',
     '        view.aiErr = meta.err ? view.errCard(meta.err) : (String(answer).indexOf("Error:") === 0 ? view.classifyErr(answer) : null);   // panacea-local chat patch v80\n', 1),
    ('view.finish(l.last.answer || "Couldn\'t get a reply.", l.last.cards, l.last.timeline, l.last.run);',
     'view.finish(l.last.answer || "Couldn\'t get a reply.", l.last.cards, l.last.timeline, l.last.run, l.last);', 1),
    ('    function classifyErr(a) {\n',
     '    // v80: the bridge says which lab failed and why (signedOut | badKey | credits | offline | notInstalled)\n'
     '    function errCard(e) {\n'
     '        var n = e.labName || "AI", l = e.lab || "claude";\n'
     '        if (e.kind === "signedOut") return { t: n + " signed you out", b: "Your " + n + " session ended. Sign in again to keep going.", f: "Sign in again", fi: "", k: "auth", lab: l };\n'
     '        if (e.kind === "badKey") return { t: "That " + n + " key was rejected", b: "Check the key in Settings > AI, or sign in with the account.", f: "Open AI settings", fi: "", k: "settings", lab: l };\n'
     '        if (e.kind === "credits") return { t: "Out of credits", b: n + " has used up its credits or hit its limit. Top up, or pick another model.", f: "Add credits", fi: "arrow-square-out", k: "credits", lab: l };\n'
     '        if (e.kind === "offline") return { t: n + " can\'t be reached", b: "It works again as soon as you\'re back online.", f: "Try again", fi: "", k: "offline", lab: l };\n'
     '        if (e.kind === "notInstalled") return { t: n + " isn\'t installed", b: "Install it from Settings > AI, then sign in.", f: "Open AI settings", fi: "", k: "settings", lab: l };\n'
     '        // v86: the rest of the bridge\'s kinds (providers.KINDS), each in the same card\n'
     '        if (e.kind === "rateLimited") return { t: n + " is rate limited", b: "Too many requests for now. Wait a minute and try again, or pick another model.", f: "Try again", fi: "", k: "retry", lab: l };\n'
     '        if (e.kind === "modelUnavailable") return { t: n + " doesn\'t have that model", b: "It isn\'t on your plan, or it was retired. Pick another model.", f: "Pick a model", fi: "", k: "models", lab: l };\n'
     '        if (e.kind === "contextTooLong") return { t: "This chat is too long for " + n, b: l === "claude" ? "Send /compact to trim it, or switch to a model with more room." : "Switch to a model with more room, or start a new chat.", f: "Pick a model", fi: "", k: "models", lab: l };\n'
     '        if (e.kind === "crashed") return { t: n + " stopped unexpectedly", b: "Its helper crashed or sent something unreadable. Try again; if it keeps happening, reinstall it in Settings > AI.", f: "Try again", fi: "", k: "retry", lab: l };\n'
     '        if (e.kind === "timeout") return { t: n + " took too long", b: "No answer came in time. Try again, or pick a faster model.", f: "Try again", fi: "", k: "retry", lab: l };\n'
     '        if (e.kind === "authExpired") return { t: n + " needs you to sign in again", b: "Your sign-in expired and couldn\'t be renewed. Sign in again to keep going.", f: "Sign in again", fi: "", k: "auth", lab: l };\n'
     '        return null;\n'
     '    }\n'
     '    function classifyErr(a) {\n', 1),
    ('        z: 40; sys: view.sys; lab: "claude"\n', '        z: 40; sys: view.sys; lab: view.aiErr && view.aiErr.lab ? view.aiErr.lab : "claude"   // v80\n', 1),
    ('            var k = view.aiErr.k; view.aiErr = null;\n            if (k === "auth") aiBe.login("claude");\n            else if (k === "credits") Quickshell.execDetached(["xdg-open", "https://console.anthropic.com/settings/billing"]);\n',
     '            var k = view.aiErr.k, el = view.aiErr.lab || "claude"; view.aiErr = null;   // v80: the lab that failed\n'
     '            if (k === "auth") aiBe.login(el);\n'
     '            else if (k === "settings") view.sys.openSettingsAt("ai");\n'
     '            else if (k === "models") view.modelMenu = true;   // v86\n'
     '            else if (k === "credits") Quickshell.execDetached(["xdg-open", el === "claude" ? "https://console.anthropic.com/settings/billing" : ((aiBe.lab(el) || {}).keyUrl || "https://google.com")]);\n', 1),
    # v82: the switch line (a full-width hairline with the new model's greyed logo and "Switched to X" centred) above the
    # message that was sent with another model; each AI reply carries its lab's greyed static logo in the left gutter
    ('                        Repeater { model: msgItem.blocks   // v54\n',
     '                        Item {   // panacea-local chat patch v82: "Switched to <model>"\n'
     '                            id: swLine\n'
     '                            readonly property var sw: msgItem.mine ? view.switchAt(msgItem.n) : null\n'
     '                            visible: !!sw; width: msgItem.width; height: visible ? 24 : 0\n'
     '                            Row {\n'
     '                                id: swRow; anchors.centerIn: parent; spacing: 6\n'
     '                                AiLogo { labId: swLine.sw ? swLine.sw.lab : "claude"; grey: true; size: 13; anchors.verticalCenter: parent.verticalCenter }\n'
     '                                Text { anchors.verticalCenter: parent.verticalCenter; text: swLine.sw ? swLine.sw.text : ""\n'
     '                                       color: view.sys.pk.muted; font { family: view.sys.fontFam; pixelSize: 11 } }\n'
     '                            }\n'
     '                            Rectangle { x: view.sys.pk.side - 8; width: Math.max(0, swRow.x - 10 - x); height: 1; anchors.verticalCenter: parent.verticalCenter; color: view.sys.pk.divider }\n'
     '                            Rectangle { x: swRow.x + swRow.width + 10; width: Math.max(0, swLine.width - (view.sys.pk.side - 8) - x); height: 1; anchors.verticalCenter: parent.verticalCenter; color: view.sys.pk.divider }\n'
     '                        }\n'
     '                        Repeater { model: msgItem.blocks   // v54\n', 1),
    ('                        readonly property int remarks: 0\n',
     '                        readonly property int remarks: 0\n'
     '                        readonly property bool logoOn: !mine && !cmdReply   // v82: the lab\'s greyed logo beside the reply\n', 1),
    ('                            PanaceaClaudeText {\n                                id: reply\n',
     '                            AiLogo { visible: msgItem.logoOn; labId: msgItem.modelData.lab || "claude"; grey: true; size: 16   // v82\n'
     '                                     x: view.sys.pk.side; y: reply.y + 2 }\n'
     '                            PanaceaClaudeText {\n                                id: reply\n', 1),
    ('                                x: view.sys.pk.side; y: msgItem.cmdReply ? 34 : msgItem.worked ? 22 : 0   ' + TAG + ': side rule\n'
     '                                width: parent.width - 2 * x\n',
     '                                x: view.sys.pk.side + (msgItem.logoOn ? 26 : 0); y: msgItem.cmdReply ? 34 : msgItem.worked ? 22 : 0   // panacea-local chat patch v82: side rule + the logo\n'
     '                                width: parent.width - x - view.sys.pk.side\n', 1),
    ('                                Rectangle { width: 6; height: 6; radius: 3; color: view.sys.pk.accentSubtle; anchors.verticalCenter: parent.verticalCenter }\n',
     '                                Rectangle { width: 6; height: 6; radius: 3; color: view.sys.pk.accentSubtle; anchors.verticalCenter: parent.verticalCenter }   // v91\n', 1),
    # notifications speak as the lab that answered
    ('        doneSay.command = ["notify-send", "--app-name", "Panacea Claude", "-h", "int:transient:1"]',
     '        doneSay.command = ["notify-send", "--app-name", "Panacea " + String(last.labName || "Claude"), "-h", "int:transient:1"]   // v82', 1),
    # v93: centre the empty-chat orb cleanly in the open canvas above the composer
    ('    Column {\n        anchors.centerIn: parent\n        width: parent.width - 60\n        spacing: 8\n        visible: view.service === "chat"',
     '    Column {\n        anchors.centerIn: parent\n        anchors.verticalCenterOffset: -46\n        width: parent.width - 60\n        spacing: 8\n        visible: view.service === "chat"', 1),
]


def apply_v80(out):
    for old, new, n in V80:
        if out.count(old) != n:
            print(f"chat-patch: v80 anchor not found ({old.strip()[:40]!r}) - untouched", file=sys.stderr)
            return None
        out = out.replace(old, new)
    return out
# ==== v80 (end) ====


def main() -> int:
    if not apply_v61_helpers() or not apply_v80_helpers():
        return 2
    patch_chat_py()
    patch_chat_files()
    try:
        cur = read(QML)
    except OSError as e:
        print(f"chat-patch: cannot read {QML}: {e}", file=sys.stderr)
        return 1
    ui = os.path.expanduser("~/.config/panacea-claude/chat-ui.json")   # v49: the chat's look (Settings > Claude > Chat)
    if not os.path.exists(ui):
        try:
            os.makedirs(os.path.dirname(ui), exist_ok=True)
            with open(ui, "w", encoding="utf-8") as f:
                f.write('{"cardStyle": "dark", "pickerStyle": "rich"}\n')
        except OSError:
            pass
    for name, text in {**EXTRA, **V49_EXTRA}.items():   # the helper types, kept current
        text = _zc(text)
        path = os.path.join(os.path.dirname(QML), name)
        try:
            same = read(path) == text
        except OSError:
            same = False
        if not same:
            write_atomic(path, text)
    if TAG in cur:
        return 0
    if TAG_PREFIX in cur:
        if not os.path.exists(PRISTINE):
            print("chat-patch: older patch but no pristine copy - leaving as is", file=sys.stderr)
            return 2
        src = read(PRISTINE)
    else:
        src = cur

    out = src
    a, b = out.find(ROW_START), out.find(ROW_END)
    if out.count(ROW_START) != 1 or out.count(ROW_END) != 1 or not 0 <= a < b:
        print("chat-patch: tab row anchor not found (Panacea changed ChatView.qml?) - untouched", file=sys.stderr)
        return 2
    out = out[:a] + HEADER + out[b:]
    for old, new in REPLACEMENTS:
        if out.count(old) != 1:
            print(f"chat-patch: anchor not found: {old[:50]!r} - untouched", file=sys.stderr)
            return 2
        out = out.replace(old, new, 1)
    for old, new in POST:
        if out.count(old) != 1:
            print(f"chat-patch: second-pass anchor not found: {old[:50]!r} - untouched", file=sys.stderr)
            return 2
        out = out.replace(old, new, 1)
    for old, new in UX:
        if out.count(old) != 1:
            print(f"chat-patch: UX-pass anchor not found: {old[:50]!r} - untouched", file=sys.stderr)
            return 2
        out = out.replace(old, new, 1)
    for old, new in UX2:
        if out.count(old) != 1:
            print(f"chat-patch: v33-pass anchor not found: {old[:50]!r} - untouched", file=sys.stderr)
            return 2
        out = out.replace(old, new, 1)
    for old, new in UX3:
        if out.count(old) != 1:
            print(f"chat-patch: v39-pass anchor not found: {old[:50]!r} - untouched", file=sys.stderr)
            return 2
        out = out.replace(old, new, 1)
    for old, new in UX4:
        if out.count(old) != 1:
            print(f"chat-patch: v41-pass anchor not found: {old[:50]!r} - untouched", file=sys.stderr)
            return 2
        out = out.replace(old, new, 1)
    for old, new in UX5:
        if out.count(old) != 1:
            print(f"chat-patch: v42-pass anchor not found: {old[:50]!r} - untouched", file=sys.stderr)
            return 2
        out = out.replace(old, new, 1)
    for old, new in UX6:
        if out.count(old) != 1:
            print(f"chat-patch: v46-pass anchor not found: {old[:50]!r} - untouched", file=sys.stderr)
            return 2
        out = out.replace(old, new, 1)
    for old, new in UX7:
        if out.count(old) != 1:
            print(f"chat-patch: v49-pass anchor not found: {old[:50]!r} - untouched", file=sys.stderr)
            return 2
        out = out.replace(old, new, 1)
    for old, new, n in UX8:
        if out.count(old) != n:
            print(f"chat-patch: v60-pass anchor not found: {old[:50]!r} - untouched", file=sys.stderr)
            return 2
        out = out.replace(old, new)
    for old, new, n in UX9:
        if out.count(old) != n:
            print(f"chat-patch: v61-pass anchor not found: {old[:50]!r} - untouched", file=sys.stderr)
            return 2
        out = out.replace(old, new)
    for old, new, n in UX10:
        if out.count(old) != n:
            print(f"chat-patch: v62-pass anchor not found: {old[:50]!r} - untouched", file=sys.stderr)
            return 2
        out = out.replace(old, new)
    out = apply_v63(out)   # v63: the composer (Grok-like)
    if out is None:
        return 2
    out = apply_v64(out)   # v64: concentric composer, hover washes, a finished reply says so
    if out is None:
        return 2
    out = apply_v65(out)   # v65: the side rule (reply text, marker, copy, header on 24 / w - 24)
    if out is None:
        return 2
    out = apply_v66(out)   # v66: no grey press
    if out is None:
        return 2
    out = apply_v67(out)   # v67: a reply that asks says so (the island's asks pill)
    if out is None:
        return 2
    out = apply_v68(out)   # v68: notify only when a reply has really finished
    if out is None:
        return 2
    out = apply_v69(out)   # v69: the model menu on the kit (PkMenuPanel)
    if out is None:
        return 2
    out = apply_v70(out)   # v70: the thread's scroll fade is the kit's PkScrollFade (a real mask)
    if out is None:
        return 2
    out = apply_v72(out)   # v72: the thread under the header
    if out is None:
        return 2

    out = apply_v78(out)   # v78: accounts - onboarding, error cards, the greyed static logo
    if out is None:
        return 2

    out = apply_v80(out)   # v80: every model speaks as itself (lab name + marks, switch line, error kinds, model menu)
    if out is None:
        return 2

    out = _zc(out)
    if TAG_PREFIX not in src:
        write_atomic(PRISTINE, src)
    write_atomic(QML, out)
    print(f"chat-patch: applied {VERSION}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
