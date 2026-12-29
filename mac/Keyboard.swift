import Cocoa
import Carbon

// ANSI hardware positions to Linux evdev keycodes. Layout belongs to Ubuntu.
let evdev: [Int: UInt8] = [
    0:30,1:31,2:32,3:33,4:35,5:34,6:44,7:45,8:46,9:47,10:86,11:48,
    12:16,13:17,14:18,15:19,16:21,17:20,18:2,19:3,20:4,21:5,22:7,23:6,
    24:13,25:10,26:8,27:12,28:9,29:11,30:27,31:24,32:22,33:26,34:23,
    35:25,36:28,37:38,38:36,39:40,40:37,41:39,42:43,43:51,44:53,45:49,
    46:50,47:52,48:15,49:57,50:41,51:14,53:1,54:126,55:125,56:42,
    57:58,58:56,59:29,60:54,61:100,62:97,65:83,67:55,69:78,71:69,
    75:98,76:96,78:74,81:117,82:82,83:79,84:80,85:81,86:75,87:76,88:77,
    89:71,91:72,92:73,96:63,97:64,98:65,99:61,100:66,101:67,103:87,
    109:68,111:88,114:110,115:102,116:104,117:111,118:62,119:107,
    120:60,121:109,122:59,123:105,124:106,125:108,126:103
]

final class Keyboard {
    var toggle: (UInt32) -> Void = { _ in }
    var output: (UInt8, Bool) -> Void = { _,_ in }
    var emergency: () -> Void = {}
    private var tap: CFMachPort?
    private var source: CFRunLoopSource?
    private var pressed = Set<UInt8>()
    private var hotKeys = [EventHotKeyRef]()
    private(set) var padShortcut = false
    private var handler: EventHandlerRef?
    private var guardTimer: Timer?
    var active: Bool { tap != nil }

    func shortcuts() -> Bool {
        var spec = EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed))
        let owner = Unmanaged.passUnretained(self).toOpaque()
        let result = InstallEventHandler(GetApplicationEventTarget(), { _, event, user in
            guard let user = user else { return OSStatus(eventNotHandledErr) }
            var key = EventHotKeyID()
            let status = GetEventParameter(event, EventParamName(kEventParamDirectObject),
                EventParamType(typeEventHotKeyID), nil, MemoryLayout<EventHotKeyID>.size, nil, &key)
            guard status == noErr else { return status }
            Unmanaged<Keyboard>.fromOpaque(user).takeUnretainedValue().toggle(key.id)
            return noErr
        }, 1, &spec, owner, &handler)
        guard result == noErr else { return false }
        for (id, code) in [(6, kVK_F6), (7, kVK_F7), (8, kVK_F8), (9, kVK_F9)] {
            var ref: EventHotKeyRef?
            let key = EventHotKeyID(signature: 0x44524C59, id: UInt32(id))
            if RegisterEventHotKey(UInt32(code), 0, key, GetApplicationEventTarget(), 0, &ref) == noErr,
               let ref = ref {
                hotKeys.append(ref)
                if id == 8 { padShortcut = true }
            }
        }
        return hotKeys.count == 4
    }

    func removeShortcuts() {
        for key in hotKeys { UnregisterEventHotKey(key) }
        hotKeys.removeAll()
        padShortcut = false
        if let handler = handler { RemoveEventHandler(handler) }
        handler = nil
    }

    func start() -> Bool {
        guard !active, !IsSecureEventInputEnabled() else { return false }
        let mask = [CGEventType.keyDown, .keyUp, .flagsChanged].reduce(CGEventMask(0)) {
            $0 | (CGEventMask(1) << $1.rawValue)
        }
        guard let port = CGEvent.tapCreate(tap: .cgSessionEventTap, place: .headInsertEventTap,
            options: .defaultTap, eventsOfInterest: mask, callback: { _, type, event, ptr in
                guard let ptr = ptr else { return Unmanaged.passUnretained(event) }
                let keyboard = Unmanaged<Keyboard>.fromOpaque(ptr).takeUnretainedValue()
                return keyboard.filter(type, event) ? nil : Unmanaged.passUnretained(event)
            }, userInfo: Unmanaged.passUnretained(self).toOpaque()) else { return false }
        tap = port
        source = CFMachPortCreateRunLoopSource(kCFAllocatorDefault, port, 0)
        CFRunLoopAddSource(CFRunLoopGetMain(), source, .commonModes)
        CGEvent.tapEnable(tap: port, enable: true)
        guardTimer = Timer(timeInterval: 0.2, repeats: true) { [weak self] _ in
            if IsSecureEventInputEnabled() || !CGEvent.tapIsEnabled(tap: port) { self?.emergency() }
        }
        RunLoop.main.add(guardTimer!, forMode: .common)
        return true
    }

    func stop() {
        guardTimer?.invalidate()
        guardTimer = nil
        if let port = tap {
            CGEvent.tapEnable(tap: port, enable: false)
            CFMachPortInvalidate(port)
        }
        if let source = source { CFRunLoopRemoveSource(CFRunLoopGetMain(), source, .commonModes) }
        source = nil
        tap = nil
        pressed.removeAll()
    }

    private func filter(_ type: CGEventType, _ event: CGEvent) -> Bool {
        if type == .tapDisabledByTimeout || type == .tapDisabledByUserInput {
            emergency()
            return false
        }
        guard active else { return false }
        let mac = Int(event.getIntegerValueField(.keyboardEventKeycode))
        if mac == kVK_Escape && type == .keyDown &&
            event.flags.contains([.maskControl, .maskAlternate]) {
            emergency()
            return true
        }
        // While sharing, handle F6–F9 here before macOS hotkey processing.
        if let id = [kVK_F6: 6, kVK_F7: 7, kVK_F8: 8, kVK_F9: 9][mac] {
            if type == .keyDown && event.getIntegerValueField(.keyboardEventAutorepeat) == 0 {
                toggle(UInt32(id))
            }
            return true
        }
        guard let key = evdev[mac] else { return mac != kVK_Function }
        if type == .keyDown && event.getIntegerValueField(.keyboardEventAutorepeat) != 0 { return true }
        if mac == kVK_CapsLock {
            output(key, true)
            output(key, false)
            return true
        }
        let down = type == .flagsChanged ? !pressed.contains(key) : type == .keyDown
        if down {
            if pressed.insert(key).inserted { output(key, true) }
        } else if pressed.remove(key) != nil { output(key, false) }
        return true
    }
}
