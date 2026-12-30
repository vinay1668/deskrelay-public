import Cocoa
import AVFoundation

let jade = NSColor(srgbRed: 0.44, green: 0.91, blue: 0.77, alpha: 1)
func label(_ text: String, size: CGFloat = 13, weight: NSFont.Weight = .regular) -> NSTextField {
    let view = NSTextField(wrappingLabelWithString: text)
    view.font = .systemFont(ofSize: size, weight: weight)
    view.textColor = .secondaryLabelColor
    view.maximumNumberOfLines = 3
    return view
}

final class DeskApp: NSObject, NSApplicationDelegate, NSWindowDelegate {
    private let link = Link()
    private let keys = Keyboard()
    private let mic = Microphone()
    private let pad = Trackpad()
    private let speaker = Speaker()
    private let playbackSwitch = NSSwitch()
    private var playbackRequested = false
    private var resumeSharing: (keyboard: Bool, pointer: Bool, mic: Bool, playback: Bool)?
    private var canResumeSharing = true
    private var macAsleep = false
    private var macLocked = false
    private let trackpad = NSSwitch()
    private let master = NSSwitch()
    private var requestID = 0
    private var allOn: Bool { keys.active && pad.active && mic.active && (!link.playbackReady || playbackRequested) }
    private let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
    private let window = NSPanel(contentRect: NSRect(x: 0, y: 0, width: 360, height: 620),
        styleMask: [.titled, .closable, .fullSizeContentView, .nonactivatingPanel], backing: .buffered, defer: false)
    private let address = NSTextField()
    private let state = label("Connect to Ubuntu", size: 24, weight: .semibold)
    private let detail = label("Start DeskRelay on Ubuntu and enter its IP address.")
    private let keyboard = NSSwitch()
    private let microphone = NSSwitch()
    private let connect = NSButton()
    private let meter = label("", size: 12, weight: .medium)
    private let code = label("", size: 18, weight: .bold)
    private let approve = NSButton()
    private let forget = NSButton()
    private let note = label("Hold Fn if needed. F9 switches inputs and Ubuntu audio together.", size: 12)
    private var controls = [NSView]()
    private var pendingMic = false
    private var lastShortcut = Date.distantPast
    private var registered = false

    func applicationDidFinishLaunching(_ notification: Notification) {
        if NSRunningApplication.runningApplications(withBundleIdentifier: Bundle.main.bundleIdentifier ?? "").count > 1 {
            NSApp.terminate(nil)
            return
        }
        item.button?.target = self
        item.button?.action = #selector(showPanel)
        window.delegate = self
        window.title = "DeskRelay"
        window.titleVisibility = .hidden
        window.titlebarAppearsTransparent = true
        window.isMovableByWindowBackground = true
        window.isFloatingPanel = true
        window.hidesOnDeactivate = false
        window.isReleasedWhenClosed = false
        window.appearance = NSAppearance(named: .darkAqua)
        window.backgroundColor = NSColor(srgbRed: 0.063, green: 0.098, blue: 0.13, alpha: 1)
        window.collectionBehavior = [.moveToActiveSpace, .fullScreenAuxiliary]
        buildPanel()
        link.status = { [weak self] text in self?.detail.stringValue = text }
        link.pairing = { [weak self] match in
            self?.setPairing(true)
            self?.code.stringValue = match
            self?.detail.stringValue = "Compare all four groups. Confirm on both devices only if they match."
            self?.openPanel()
        }
        link.audioLost = { [weak self] in
            guard let self = self else { return }
            self.pendingMic = false
            if self.mic.active {
                self.mic.stop()
                self.link.send(Data("M0".utf8))
            }
            self.warn("Ubuntu audio unavailable. Check its sound server and restart DeskRelay.")
        }
        link.playback = { [weak self] pcm in self?.speaker.receive(pcm) }
        link.playbackStatus = { [weak self] ready in
            guard let self = self, self.playbackRequested else { return }
            if ready {
                self.speaker.start()
            } else {
                self.playbackRequested = false
                self.speaker.stop()
                self.warn("Ubuntu could not route sound to the Mac. Check Ubuntu Sound settings.")
            }
            self.refresh()
        }
        speaker.failed = { [weak self] in
            self?.setPlayback(false)
            self?.warn("Mac audio output is unavailable. Check Sound → Output.")
        }
        link.latency = { [weak self] ms in self?.meter.stringValue = "\(ms) ms RTT" }
        link.changed = { [weak self] connected in self?.updateLink(connected) }
        keys.output = { [weak self] key, down in self?.link.send(Data([69, key, down ? 1 : 0])) }
        keys.toggle = { [weak self] id in
            guard let self = self, self.link.online, Date().timeIntervalSince(self.lastShortcut) > 0.25 else { return }
            self.lastShortcut = Date()
            switch id {
            case 6: self.flipKeyboard()
            case 7: self.flipMic()
            case 8: self.flipPad()
            case 9: self.flipAll()
            default: break
            }
        }
        keys.emergency = { [weak self] in self?.link.stop("Sharing stopped · control returned to Mac") }
        pad.emergency = keys.emergency
        pad.output = { [weak self] event in self?.link.send(event) }
        mic.output = { [weak self] pcm in self?.link.send(Data([65]) + pcm, audio: true) }
        mic.failed = { [weak self] in
            self?.flipMic()
            self?.warn("Microphone interrupted. Select a working input in Sound settings.")
        }
        let workspace = NSWorkspace.shared.notificationCenter
        workspace.addObserver(self, selector: #selector(willSleep), name: NSWorkspace.willSleepNotification, object: nil)
        workspace.addObserver(self, selector: #selector(didWake), name: NSWorkspace.didWakeNotification, object: nil)
        workspace.addObserver(self, selector: #selector(didLock), name: NSWorkspace.sessionDidResignActiveNotification, object: nil)
        workspace.addObserver(self, selector: #selector(didUnlock), name: NSWorkspace.sessionDidBecomeActiveNotification, object: nil)
        let center = DistributedNotificationCenter.default()
        center.addObserver(self, selector: #selector(didLock),
            name: NSNotification.Name("com.apple.screenIsLocked"), object: nil)
        center.addObserver(self, selector: #selector(didUnlock),
            name: NSNotification.Name("com.apple.screenIsUnlocked"), object: nil)
        updateLink(false)
        openPanel()
    }

    private func add(_ view: NSView, _ x: CGFloat, _ y: CGFloat, _ w: CGFloat, _ h: CGFloat) {
        view.frame = NSRect(x: x, y: 620 - y - h, width: w, height: h)
        window.contentView!.addSubview(view)
    }

    private func button(_ view: NSButton, _ title: String, _ action: Selector) {
        view.title = title
        view.target = self
        view.action = action
        view.bezelStyle = .rounded
        view.setButtonType(.momentaryPushIn)
    }

    private func buildPanel() {
        let brand = label("D E S K R E L A Y", size: 11, weight: .bold)
        brand.textColor = jade
        add(brand, 24, 39, 180, 16)
        meter.alignment = .right
        meter.toolTip = "Network round trip. Audio buffering and application processing are separate."
        add(meter, 210, 39, 126, 17)
        state.textColor = .white
        add(state, 24, 65, 316, 35)
        add(detail, 24, 104, 316, 48)
        address.font = .monospacedSystemFont(ofSize: 14, weight: .medium)
        address.placeholderString = "Ubuntu IP address"
        address.stringValue = UserDefaults.standard.string(forKey: "address") ?? ""
        address.bezelStyle = .roundedBezel
        address.target = self
        address.action = #selector(toggleConnection)
        address.focusRingType = .none
        address.controlSize = .large
        add(address, 22, 153, 191, 34)
        button(connect, "Connect", #selector(toggleConnection))
        connect.controlSize = .large
        add(connect, 215, 149, 125, 40)
        let card = NSView()
        card.wantsLayer = true
        card.layer?.backgroundColor = NSColor.white.withAlphaComponent(0.06).cgColor
        card.layer?.cornerRadius = 14
        add(card, 22, 204, 316, 280)
        for (title, key, y, control, action) in [
            ("Share everything", "F9", 220, master, #selector(flipAll)),
            ("Keyboard", "F6", 277, keyboard, #selector(flipKeyboard)),
            ("Microphone", "F7", 332, microphone, #selector(flipMic)),
            ("Trackpad", "F8", 388, trackpad, #selector(flipPad)),
            ("Ubuntu audio", "", 442, playbackSwitch, #selector(flipPlayback))] {
            let row = label(title, size: 15, weight: .medium)
            row.textColor = control === master ? jade : .white
            let shortcut = label(key, size: 13, weight: .semibold)
            add(row, 42, CGFloat(y+4), 155, 22)
            add(shortcut, 239, CGFloat(y+5), 32, 20)
            control.target = self
            control.action = action
            control.setAccessibilityLabel(title)
            add(control, 275, CGFloat(y), 46, 28)
            controls += [row, shortcut, control]
        }
        code.alignment = .center
        code.textColor = jade
        code.font = .monospacedSystemFont(ofSize: 20, weight: .semibold)
        add(code, 25, 277, 310, 28)
        button(approve, "Codes match", #selector(confirm))
        add(approve, 85, 321, 190, 36)
        add(note, 24, 500, 312, 53)
        button(forget, "Forget PC", #selector(resetPeer))
        add(forget, 17, 564, 111, 32)
        let quit = NSButton()
        button(quit, "Quit", #selector(exitApp))
        add(quit, 260, 564, 82, 32)
    }

    @objc private func showPanel() {
        if window.isVisible { window.orderOut(nil) } else { openPanel() }
    }

    private func openPanel() {
        if let button = item.button, let host = button.window, let screen = host.screen {
            let rect = host.convertToScreen(button.convert(button.bounds, to: nil))
            let x = max(screen.visibleFrame.minX + 10, min(rect.midX - 180, screen.visibleFrame.maxX - 370))
            window.setFrameTopLeftPoint(NSPoint(x: x, y: screen.visibleFrame.maxY - 6))
        } else { window.center() }
        window.makeKeyAndOrderFront(nil)
        if !link.busy { window.makeFirstResponder(address) }
    }

    private func warn(_ message: String) {
        detail.stringValue = message
        refresh()
        openPanel()
    }

    private func setPairing(_ pairing: Bool) {
        code.isHidden = !pairing
        approve.isHidden = !pairing
        for control in controls { control.isHidden = pairing }
        if pairing { state.stringValue = "Check the code" }
    }

    private func updateLink(_ connected: Bool) {
        setPairing(false)
        if connected {
            registered = keys.shortcuts()
            if !link.pointerReady {
                detail.stringValue = "Pointer access unavailable. Update DeskRelay on Ubuntu and allow the pointer."
            } else if !keys.padShortcut {
                detail.stringValue = "F8 is in use. Free it and reconnect so you can always return the pointer."
            } else if !link.audioReady {
                detail.stringValue = "Ubuntu audio unavailable. Check its sound server and restart DeskRelay."
            } else {
                detail.stringValue = "Use F9 for everything, or switch each device separately. F8 returns the pointer."
            }
            note.stringValue = registered ? "Hold Fn if needed. Control + Option + Esc disconnects while the keyboard is shared." :
                "A shortcut is in use by another app. Use the available switches instead."
            if let previous = resumeSharing {
                resumeSharing = nil
                if previous.keyboard && AXIsProcessTrusted() { flipKeyboard() }
                if previous.pointer && AXIsProcessTrusted() { _ = setPad(true) }
                if previous.mic && link.audioReady && AVCaptureDevice.authorizationStatus(for: .audio) == .authorized {
                    flipMic()
                }
                if previous.playback { setPlayback(true) }
            }
        } else {
            if link.reconnecting && canResumeSharing {
                if keys.active || pad.active || mic.active || playbackRequested {
                    resumeSharing = (keys.active, pad.active, mic.active, playbackRequested)
                }
            } else {
                resumeSharing = nil
            }
            playbackRequested = false
            speaker.stop()
            note.stringValue = "Hold Fn if needed. F9 switches inputs and Ubuntu audio together."
            pad.stop()
            requestID += 1
            keys.stop()
            keys.removeShortcuts()
            pendingMic = false
            mic.stop()
            meter.stringValue = ""
        }
        refresh()
    }

    private func refresh() {
        let live = link.online
        let destination = keys.active ? "PC" : "Mac"
        item.button?.title = (live ? destination : "DeskRelay") + (pad.active ? " ↗" : "") + (mic.active ? "  ● MIC" : "") + (speaker.active ? "  ♫" : "")
        item.button?.image = NSImage(systemSymbolName: live ? "keyboard" : "keyboard.badge.ellipsis",
                                     accessibilityDescription: "DeskRelay")
        item.button?.imagePosition = .imageLeading
        state.stringValue = live ? "Typing on \(destination)" : (link.reconnecting ? "Waiting for Ubuntu" : (link.busy ? "Connecting…" : "Connect to Ubuntu"))
        keyboard.state = keys.active ? .on : .off
        microphone.state = mic.active ? .on : .off
        trackpad.state = pad.active ? .on : .off
        master.state = allOn ? .on : .off
        trackpad.isEnabled = live && link.pointerReady && keys.padShortcut && !pendingMic
        master.isEnabled = trackpad.isEnabled && link.audioReady
        playbackSwitch.state = playbackRequested ? .on : .off
        playbackSwitch.isEnabled = live && link.playbackReady
        keyboard.isEnabled = live
        microphone.isEnabled = live && link.audioReady && !pendingMic
        connect.title = live ? "Disconnect" : ((link.busy || link.reconnecting) ? "Cancel" : "Connect")
        address.isEnabled = !link.busy && !link.reconnecting
        forget.isEnabled = !link.busy && !link.reconnecting && FileManager.default.fileExists(atPath: Peer.file.path)
    }

    @objc private func toggleConnection() {
        if link.busy || link.reconnecting { link.stop(); return }
        let ip = address.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
        let parts = ip.split(separator: ".", omittingEmptySubsequences: false).compactMap { UInt8($0) }
        guard parts.count == 4, parts.map({ String($0) }).joined(separator: ".") == ip,
              parts[0] == 10 || (parts[0] == 172 && (16...31).contains(parts[1])) ||
                (parts[0] == 192 && parts[1] == 168) || (parts[0] == 169 && parts[1] == 254) else {
            warn("Enter your Ubuntu PC’s private IPv4 address, for example 192.168.1.20."); return
        }
        UserDefaults.standard.set(ip, forKey: "address")
        do { link.connect(ip, peer: try Peer.load()); refresh() }
        catch { warn("Pairing data is unreadable. Forget this PC and pair again.") }
    }

    @objc private func confirm() {
        setPairing(false)
        state.stringValue = "Pairing…"
        link.approve()
    }

    @objc private func flipKeyboard() {
        guard link.online else { return }
        if keys.active {
            keys.stop()
            link.send(Data("K0".utf8))
        } else {
            guard AXIsProcessTrustedWithOptions(["AXTrustedCheckOptionPrompt": true] as CFDictionary) else {
                warn("Allow DeskRelay in Privacy & Security → Accessibility. Then quit and reopen it."); return
            }
            guard keys.start() else {
                warn("Couldn’t switch. Leave any secure text field and check Accessibility access."); return
            }
            link.send(Data("K1".utf8))
        }
        refresh()
    }

    private func setPad(_ enabled: Bool) -> Bool {
        if pad.active == enabled { return true }
        if enabled {
            guard link.pointerReady && keys.padShortcut else {
                warn("Allow pointer access on Ubuntu and make sure F8 is available."); return false
            }
            guard AXIsProcessTrustedWithOptions(["AXTrustedCheckOptionPrompt": true] as CFDictionary),
                  pad.start() else {
                warn("Check DeskRelay’s Accessibility permission, then quit and reopen it."); return false
            }
            link.send(Data("T1".utf8))
            window.orderOut(nil)
        } else {
            pad.stop()
            link.send(Data("T0".utf8))
        }
        refresh()
        return true
    }

    @objc private func flipPad() {
        guard link.online, !pendingMic || pad.active else { return }
        _ = setPad(!pad.active)
    }

    private func setPlayback(_ on: Bool) {
        guard link.online, link.playbackReady, playbackRequested != on else { return }
        playbackRequested = on
        if !on { speaker.stop() }
        link.send(Data((on ? "S1" : "S0").utf8))
        refresh()
    }

    @objc private func flipPlayback() { setPlayback(!playbackRequested) }

    private func stopAll() {
        setPlayback(false)
        requestID += 1
        pendingMic = false
        if pad.active { _ = setPad(false) }
        if keys.active { keys.stop(); link.send(Data("K0".utf8)) }
        if mic.active { mic.stop(); link.send(Data("M0".utf8)) }
        refresh()
    }

    @objc private func flipAll() {
        guard link.online else { return }
        if allOn || pendingMic || (pad.active && !link.audioReady) { stopAll(); return }
        guard link.pointerReady, keys.padShortcut, link.audioReady else {
            warn("F9 needs Ubuntu pointer and mic access and a free F8 shortcut."); return
        }
        guard AXIsProcessTrustedWithOptions(["AXTrustedCheckOptionPrompt": true] as CFDictionary) else {
            warn("Allow DeskRelay in Privacy & Security → Accessibility, then reopen it."); return
        }
        if mic.active { completeAll() } else { requestMic(all: true) }
    }

    private func completeAll() {
        guard link.online else { return }
        if !keys.active {
            guard keys.start() else {
                stopAll()
                warn("Sharing stopped. Leave secure text fields and check Accessibility.")
                return
            }
            link.send(Data("K1".utf8))
        }
        if link.online && setPad(true) { setPlayback(true) } else { stopAll() }
        refresh()
    }

    @objc private func flipMic() {
        guard link.online, link.audioReady else { return }
        if pendingMic {
            pendingMic = false
            requestID += 1
            refresh()
        } else if mic.active {
            mic.stop()
            link.send(Data("M0".utf8))
            refresh()
        } else {
            requestMic(all: false)
        }
    }

    private func requestMic(all: Bool) {
        if pad.active && AVCaptureDevice.authorizationStatus(for: .audio) != .authorized {
            _ = setPad(false) // Keep the permission dialog clickable.
        }
        pendingMic = true
        requestID += 1
        let ticket = requestID
        refresh()
        AVCaptureDevice.requestAccess(for: .audio) { [weak self] allowed in
            DispatchQueue.main.async {
                guard let self = self, self.pendingMic, self.requestID == ticket,
                      self.link.online, self.link.audioReady else { return }
                self.pendingMic = false
                guard allowed else { self.warn("Allow DeskRelay in Privacy & Security → Microphone."); return }
                guard self.mic.start() else { self.warn("Check your Mac’s sound input and try again."); return }
                self.link.send(Data("M1".utf8))
                if all { self.completeAll() }
                self.refresh()
            }
        }
    }

    @objc private func resetPeer() {
        let alert = NSAlert()
        alert.messageText = "Forget this PC?"
        alert.informativeText = "You’ll also need to select Forget Mac on Ubuntu before pairing again."
        alert.addButton(withTitle: "Forget PC")
        alert.addButton(withTitle: "Cancel")
        if alert.runModal() == .alertFirstButtonReturn {
            do { try FileManager.default.removeItem(at: Peer.file); refresh() }
            catch { warn("Could not remove pairing data.") }
        }
    }

    private func pauseOnMac() {
        canResumeSharing = false
        resumeSharing = nil
        link.pause()
    }

    private func resumeOnMac() {
        guard !macAsleep && !macLocked else { return }
        canResumeSharing = true
        link.resume()
    }

    @objc private func willSleep() { macAsleep = true; pauseOnMac() }
    @objc private func didWake() { macAsleep = false; resumeOnMac() }
    @objc private func didLock() { macLocked = true; pauseOnMac() }
    @objc private func didUnlock() { macLocked = false; resumeOnMac() }
    @objc private func exitApp() { NSApp.terminate(nil) }
    func applicationWillTerminate(_ notification: Notification) { link.stop() }
}
let app = NSApplication.shared
let delegate = DeskApp()
app.delegate = delegate
app.setActivationPolicy(.accessory)
app.run()
