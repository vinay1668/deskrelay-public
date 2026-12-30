import Foundation
import Network
import CryptoKit
import Security

struct Peer: Codable {
    let pin: Data
    let key: Data
    static var file: URL {
        #if TESTING
        return URL(fileURLWithPath: ProcessInfo.processInfo.environment["TEST_PEER"]!)
        #else
        return FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("DeskRelay/peer.json")
        #endif
    }
    static func load() throws -> Peer? {
        guard FileManager.default.fileExists(atPath: file.path) else { return nil }
        return try JSONDecoder().decode(Peer.self, from: Data(contentsOf: file))
    }
    func save() throws {
        try FileManager.default.createDirectory(at: Self.file.deletingLastPathComponent(),
            withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        try JSONEncoder().encode(self).write(to: Self.file, options: .atomic)
        try FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: Self.file.path)
    }
}

final class Link {
    var status: (String) -> Void = { _ in }
    var pairing: (String) -> Void = { _ in }
    var changed: (Bool) -> Void = { _ in }
    var playback: (Data) -> Void = { _ in }
    var playbackStatus: (Bool) -> Void = { _ in }
    private(set) var playbackReady = false
    private(set) var reconnecting = false
    private var retry: DispatchWorkItem?
    private var target: String?
    private var delay: Double = 1
    private var paused = false
    private var attempt = UUID()
    private var pinMismatch = false
    var audioLost: () -> Void = {}
    private(set) var audioReady = false
    private(set) var pointerReady = false
    var latency: (Int) -> Void = { _ in }
    private(set) var online = false
    private(set) var busy = false
    private var socket: NWConnection?
    private var timer: Timer?
    private var certificate = Data()
    private var nonce = Data()
    private var known: Peer?
    private var accepted = false
    private var queued = 0
    private var audioQueued = 0
    private var ping: TimeInterval?
    private var deadline: TimeInterval = 0
    private var now: TimeInterval { ProcessInfo.processInfo.systemUptime }
    private var pin: Data { Data(SHA256.hash(data: certificate)) }

    func connect(_ address: String, peer: Peer?) {
        guard !busy else { return }
        retry?.cancel()
        retry = nil
        target = address
        known = peer
        let currentAttempt = UUID()
        attempt = currentAttempt
        pinMismatch = false
        busy = true
        accepted = false
        certificate = Data()
        nonce = Data((0..<32).map { _ in UInt8.random(in: 0...255) })
        let tls = NWProtocolTLS.Options()
        sec_protocol_options_set_min_tls_protocol_version(tls.securityProtocolOptions, .TLSv13)
        // First connection is verified on both screens before any key or audio can be sent.
        // Subsequent connections require the saved leaf certificate.
        sec_protocol_options_set_verify_block(tls.securityProtocolOptions, { [weak self] _, trust, complete in
            let trustRef = sec_trust_copy_ref(trust).takeRetainedValue()
            guard let self = self, self.attempt == currentAttempt, let chain = SecTrustCopyCertificateChain(trustRef) as? [SecCertificate],
                  let leaf = chain.first else { complete(false); return }
            self.certificate = SecCertificateCopyData(leaf) as Data
            self.pinMismatch = peer != nil && peer?.pin != self.pin
            complete(!self.pinMismatch)
        }, .main)
        let tcp = NWProtocolTCP.Options()
        tcp.noDelay = true
        let params = NWParameters(tls: tls, tcp: tcp)
        params.includePeerToPeer = false
        params.serviceClass = .interactiveVoice
        let connection = NWConnection(host: NWEndpoint.Host(address), port: 48521, using: params)
        socket = connection
        status("Connecting…")
        deadline = now + (reconnecting ? 2 : 8)
        timer = Timer(timeInterval: 0.4, repeats: true) { [weak self] _ in self?.tick() }
        RunLoop.main.add(timer!, forMode: .common)
        connection.stateUpdateHandler = { [weak self, weak connection] state in
            guard let self = self, self.socket === connection, self.busy else { return }
            switch state {
            case .ready:
                guard !self.certificate.isEmpty else { self.stop("Could not verify PC"); return }
                if let key = peer?.key {
                    self.send(Data([119]) + key)
                } else {
                    self.send(Data([118]) + self.nonce)
                }
                self.read(2, header: true)
            case .failed(let error):
                if self.pinMismatch { self.stop("Could not verify the receiver. Check pairing."); return }
                self.interrupted("Connection failed · \(error.localizedDescription)")
            case .waiting:
                self.status("Waiting for local network…")
            default: break
            }
        }
        connection.start(queue: .main)
    }

    func approve() {
        guard busy, !online, !accepted, known == nil else { return }
        accepted = true
        deadline = now + 62
        status("Waiting for Ubuntu approval…")
        send(Data([89]))
    }

    private func tick() {
        guard now < deadline else { interrupted("Timed out · control returned to Mac"); return }
        if online && ping == nil {
            ping = now
            send(Data([80]))
        }
    }

    private func read(_ count: Int, header: Bool) {
        socket?.receive(minimumIncompleteLength: count, maximumLength: count) {
            [weak self, weak socket] data, _, _, _ in
            guard let self = self, self.socket === socket, self.busy else { return }
            guard let bytes = data, bytes.count == count else {
                self.interrupted("PC disconnected · control returned to Mac"); return
            }
            if header {
                let size = Int(bytes[0]) * 256 + Int(bytes[1])
                guard (1...(self.online && self.playbackReady ? 1921 : 33)).contains(size) else { self.stop("Invalid response"); return }
                self.read(size, header: false)
            } else {
                self.handle(bytes)
                if self.busy { self.read(2, header: true) }
            }
        }
    }

    private func handle(_ msg: Data) {
        if online, playbackReady, msg.first == 72, msg.count > 1, (msg.count - 1) % 4 == 0 {
            playback(Data(msg.dropFirst()))
        } else if online, playbackReady, msg == Data("S1".utf8) || msg == Data("SF".utf8) {
            playbackStatus(msg.last == 49)
        } else if online, msg == Data([80]) {
            if let start = ping { latency(Int(((now - start) * 1000).rounded())) }
            deadline = now + 1.6
            ping = nil
        } else if !online, known == nil, !accepted, msg == Data([67]) {
            deadline = now + 60
            let bytes = SHA256.hash(data: certificate + nonce).prefix(8)
            let hex = bytes.map { String(format: "%02X", $0) }
            pairing(stride(from: 0, to: 8, by: 2).map { hex[$0] + hex[$0+1] }.joined(separator: " "))
        } else if !online, accepted, known == nil, msg.count == 33, msg.first == 84 {
            let peer = Peer(pin: pin, key: Data(msg.dropFirst()))
            do { try peer.save() } catch { stop("Could not save pairing"); return }
            known = peer
            send(Data([83]))
        } else if online, msg == Data([66]) {
            audioReady = false
            audioLost()
        } else if !online, known != nil, ["O", "B", "OT", "BT", "OS", "BS", "OTS", "BTS"].contains(String(decoding: msg, as: UTF8.self)) {
            audioReady = msg.first == 79
            pointerReady = msg.dropFirst().contains(84)
            playbackReady = msg.last == 83
            reconnecting = false
            delay = 1
            online = true
            deadline = now + 1.6
            changed(true)
            tick()
        } else if msg == Data([88]) {
            stop("Use DeskRelay 0.3.0 or later on Ubuntu and check pairing.")
        } else {
            stop("Unexpected reply · disconnected")
        }
    }

    func send(_ payload: Data, audio: Bool = false) {
        guard busy, let socket = socket else { return }
        if audio && audioQueued >= 3 { return }
        if queued > 40 { stop("Network stalled · control returned to Mac"); return }
        queued += 1
        if audio { audioQueued += 1 }
        let frame = Data([UInt8(payload.count >> 8), UInt8(payload.count & 255)]) + payload
        socket.send(content: frame, completion: .contentProcessed { [weak self, weak socket] error in
            guard let self = self, self.socket === socket, self.busy else { return }
            self.queued -= 1
            if audio { self.audioQueued -= 1 }
            if error != nil { self.interrupted("Network interrupted") }
        })
    }

    private func interrupted(_ message: String) {
        guard known != nil, target != nil else { stop(message); return }
        reconnecting = true
        closeConnection("Waiting for Ubuntu · reconnecting automatically")
        scheduleRetry()
    }

    private func scheduleRetry() {
        guard !paused, let target = target, let peer = known else { return }
        retry?.cancel()
        let item = DispatchWorkItem { [weak self] in self?.connect(target, peer: peer) }
        retry = item
        DispatchQueue.main.asyncAfter(deadline: .now() + delay, execute: item)
        delay = min(delay * 2, 5)
    }

    func pause() {
        guard !paused else { return }
        paused = true
        retry?.cancel()
        reconnecting = known != nil && target != nil
        closeConnection("Mac is locked or asleep")
    }

    func resume() {
        guard paused else { return }
        paused = false
        delay = 0
        if reconnecting { scheduleRetry() }
    }

    func stop(_ message: String = "Disconnected") {
        retry?.cancel()
        retry = nil
        reconnecting = false
        target = nil
        known = nil
        delay = 1
        closeConnection(message)
    }

    private func closeConnection(_ message: String) {
        attempt = UUID()
        timer?.invalidate()
        timer = nil
        socket?.cancel()
        socket = nil
        busy = false
        online = false
        pointerReady = false
        playbackReady = false
        audioReady = false
        queued = 0
        audioQueued = 0
        ping = nil
        changed(false)
        status(message)
    }
}
