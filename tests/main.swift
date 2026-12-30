import Foundation

let link = Link()
var online = false
var count = 0
var connections = 0
let testReconnect = ProcessInfo.processInfo.environment["TEST_RECONNECT"] != nil
link.status = { print($0) }
link.pairing = { code in
    print("PAIR " + code)
    link.approve()
}
link.changed = { ready in
    if testReconnect {
        if ready {
            connections += 1
            if connections == 2 { exit(0) }
        }
        return
    }
    guard ready else { exit(2) }
    precondition(link.pointerReady && link.audioReady && link.playbackReady)
    online = true
    link.send(Data("T1".utf8))
    link.send(Data([76, 0, 1]))
    link.send(Data("K1".utf8))
    link.send(Data("M1".utf8))
    func synthesize() {
        if count == 100 {
            link.send(Data([76, 0, 0]))
            link.send(Trackpad.vector(87, 0, -9))
            link.send(Data("T0".utf8))
            link.send(Data("M0".utf8))
            link.send(Data("K0".utf8))
            return
        }
        link.send(Trackpad.vector(68, -14, 320))
        link.send(Data([69, 30, 1]))
        link.send(Data([65]) + Data(repeating: 42, count: 960), audio: true)
        link.send(Data([69, 30, 0]))
        count += 1
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.01, execute: synthesize)
    }
    synthesize()
}
link.latency = { print("Loopback RTT \($0) ms") }
link.connect("127.0.0.1", peer: try Peer.load())
DispatchQueue.main.asyncAfter(deadline: .now() + (testReconnect ? 12 : 2.5)) {
    exit(online && count == 100 ? 0 : 1)
}
RunLoop.main.run()
