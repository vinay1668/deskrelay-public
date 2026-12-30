import AVFoundation

final class Speaker {
    private let engine = AVAudioEngine()
    private let player = AVAudioPlayerNode()
    private let format = AVAudioFormat(standardFormatWithSampleRate: 48000, channels: 2)!
    private var pendingFrames = 0
    private var generation = 0
    private var observer: NSObjectProtocol?
    private(set) var active = false
    var failed: () -> Void = {}

    init() {
        engine.attach(player)
        // The mixer accepts non-interleaved float. Convert explicitly when copying.
        engine.connect(player, to: engine.mainMixerNode,
                       format: format)
        observer = NotificationCenter.default.addObserver(forName: .AVAudioEngineConfigurationChange,
            object: engine, queue: .main) { [weak self] _ in
            self?.resetQueue()
        }
    }

    deinit {
        if let observer = observer { NotificationCenter.default.removeObserver(observer) }
    }

    func start() { active = true }

    func stop() {
        active = false
        resetQueue()
        engine.stop()
    }

    private func resetQueue() {
        generation += 1
        pendingFrames = 0
        player.stop()
    }

    func receive(_ data: Data) {
        guard active else { return }
        let frames = data.count / 4
        guard frames > 0, pendingFrames + frames <= 1920,
              let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(frames)),
              let channels = buffer.floatChannelData else { return }
        if !engine.isRunning {
            do { try engine.start() }
            catch { stop(); failed(); return }
        }
        buffer.frameLength = AVAudioFrameCount(frames)
        data.withUnsafeBytes { samples in
            for frame in 0..<frames {
                for channel in 0..<2 {
                    let offset = frame * 4 + channel * 2
                    let sample = UInt16(samples[offset]) | (UInt16(samples[offset + 1]) << 8)
                    channels[channel][frame] = Float(Int16(bitPattern: sample)) / 32768
                }
            }
        }
        let currentGeneration = generation
        pendingFrames += frames
        player.scheduleBuffer(buffer, completionCallbackType: .dataConsumed) { [weak self] _ in
            DispatchQueue.main.async {
                guard let self = self, self.generation == currentGeneration else { return }
                self.pendingFrames -= frames
            }
        }
        if !player.isPlaying && pendingFrames >= 960 { player.play() }
    }
}
