import AVFoundation

// Audio Queue delivers 10 ms PCM buffers on its own thread. Limit outstanding
// buffers rather than growing a queue while the UI or the link is congested.
final class Microphone {
    var output: (Data) -> Void = { _ in }
    var failed: () -> Void = {}
    private var queue: AudioQueueRef?
    private let slots = DispatchSemaphore(value: 3)
    var active: Bool { queue != nil }

    func start() -> Bool {
        guard !active else { return true }
        var format = AudioStreamBasicDescription(mSampleRate: 48000,
            mFormatID: kAudioFormatLinearPCM,
            mFormatFlags: kLinearPCMFormatFlagIsSignedInteger | kLinearPCMFormatFlagIsPacked,
            mBytesPerPacket: 2, mFramesPerPacket: 1, mBytesPerFrame: 2,
            mChannelsPerFrame: 1, mBitsPerChannel: 16, mReserved: 0)
        let result = AudioQueueNewInput(&format, { user, q, buf, _, _, _ in
            guard let user = user else { return }
            let mic = Unmanaged<Microphone>.fromOpaque(user).takeUnretainedValue()
            if buf.pointee.mAudioDataByteSize > 0, mic.slots.wait(timeout: .now()) == .success {
                let data = Data(bytes: buf.pointee.mAudioData, count: Int(buf.pointee.mAudioDataByteSize))
                DispatchQueue.main.async {
                    defer { mic.slots.signal() }
                    if mic.queue == q { mic.output(data) }
                }
            }
            if AudioQueueEnqueueBuffer(q, buf, 0, nil) != noErr {
                DispatchQueue.main.async { if mic.queue == q { mic.failed() } }
            }
        }, Unmanaged.passUnretained(self).toOpaque(), nil, nil, 0, &queue)
        guard result == noErr, let q = queue else { stop(); return false }
        for _ in 0..<4 {
            var buffer: AudioQueueBufferRef?
            guard AudioQueueAllocateBuffer(q, 960, &buffer) == noErr, let buf = buffer,
                  AudioQueueEnqueueBuffer(q, buf, 0, nil) == noErr else { stop(); return false }
        }
        if AudioQueueStart(q, nil) != noErr { stop(); return false }
        return true
    }

    func stop() {
        if let q = queue {
            queue = nil
            AudioQueueStop(q, true)
            AudioQueueDispose(q, true)
        }
    }
}
