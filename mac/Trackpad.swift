import Cocoa

// macOS presents trackpad taps, movement and scrolling as pointer events.
// Relative motion lets the PC reach any screen edge, irrespective of Mac size.
final class Trackpad {
    var output: (Data) -> Void = { _ in }
    var emergency: () -> Void = {}
    private var tap: CFMachPort?
    private var source: CFRunLoopSource?
    private var scrollEnd: DispatchWorkItem?
    private var watchdog: Timer?
    var active: Bool { tap != nil }

    static func vector(_ type: UInt8, _ x: Int64, _ y: Int64) -> Data {
        let a = UInt16(bitPattern: Int16(clamping: x))
        let b = UInt16(bitPattern: Int16(clamping: y))
        return Data([type, UInt8(a >> 8), UInt8(a & 255), UInt8(b >> 8), UInt8(b & 255)])
    }

    func start() -> Bool {
        guard !active else { return true }
        let types: [CGEventType] = [.mouseMoved, .leftMouseDragged, .rightMouseDragged,
            .otherMouseDragged, .leftMouseDown, .leftMouseUp, .rightMouseDown, .rightMouseUp,
            .otherMouseDown, .otherMouseUp, .scrollWheel]
        let mask = types.reduce(CGEventMask(0)) { $0 | (CGEventMask(1) << $1.rawValue) }
        guard let port = CGEvent.tapCreate(tap: .cgSessionEventTap, place: .headInsertEventTap,
            options: .defaultTap, eventsOfInterest: mask, callback: { _, type, event, ptr in
                guard let ptr = ptr else { return Unmanaged.passUnretained(event) }
                let pad = Unmanaged<Trackpad>.fromOpaque(ptr).takeUnretainedValue()
                if type == .tapDisabledByTimeout || type == .tapDisabledByUserInput {
                    pad.emergency()
                    return Unmanaged.passUnretained(event)
                }
                guard pad.active else { return Unmanaged.passUnretained(event) }
                pad.forward(type, event)
                return nil
            }, userInfo: Unmanaged.passUnretained(self).toOpaque()) else { return false }
        tap = port
        source = CFMachPortCreateRunLoopSource(kCFAllocatorDefault, port, 0)
        CFRunLoopAddSource(CFRunLoopGetMain(), source, .commonModes)
        CGEvent.tapEnable(tap: port, enable: true)
        let timer = Timer(timeInterval: 0.2, repeats: true) { [weak self] _ in
            if !CGEvent.tapIsEnabled(tap: port) { self?.emergency() }
        }
        watchdog = timer
        RunLoop.main.add(timer, forMode: .common)
        return true
    }

    private func forward(_ type: CGEventType, _ event: CGEvent) {
        switch type {
        case .mouseMoved, .leftMouseDragged, .rightMouseDragged, .otherMouseDragged:
            let x = event.getIntegerValueField(.mouseEventDeltaX)
            let y = event.getIntegerValueField(.mouseEventDeltaY)
            if x != 0 || y != 0 { output(Self.vector(68, x, y)) }
        case .scrollWheel:
            let x = event.getIntegerValueField(.scrollWheelEventPointDeltaAxis2)
            let y = event.getIntegerValueField(.scrollWheelEventPointDeltaAxis1)
            guard x != 0 || y != 0 else { return }
            output(Self.vector(87, -x, -y))
            scrollEnd?.cancel()
            let finish = DispatchWorkItem { [weak self] in
                if self?.active == true { self?.output(Self.vector(87, 0, 0)) }
            }
            scrollEnd = finish
            DispatchQueue.main.asyncAfter(deadline: .now() + .milliseconds(90), execute: finish)
        default:
            let button = event.getIntegerValueField(.mouseEventButtonNumber)
            guard (0...2).contains(button) else { return }
            let down = type == .leftMouseDown || type == .rightMouseDown || type == .otherMouseDown
            output(Data([76, UInt8(button), down ? 1 : 0]))
        }
    }

    func stop() {
        watchdog?.invalidate()
        watchdog = nil
        scrollEnd?.cancel()
        scrollEnd = nil
        if let port = tap {
            CGEvent.tapEnable(tap: port, enable: false)
            CFMachPortInvalidate(port)
        }
        if let source = source { CFRunLoopRemoveSource(CFRunLoopGetMain(), source, .commonModes) }
        source = nil
        tap = nil
    }
}
