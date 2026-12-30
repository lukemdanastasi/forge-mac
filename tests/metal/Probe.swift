// Manual, bounded Metal telemetry check. Only the probe's own window is drawn.
import AppKit
import MetalKit

// Metal drawable callbacks use host time. FramePacing signposts use a clock
// that advances during sleep. Bound the offset independently of the frames.
func clockOffset() -> ClosedRange<Int64>? {
    var low: Int64 = 0
    var high = Int64.max
    for _ in 0..<256 {
        let before = Int64(mach_absolute_time())
        let continuous = Int64(mach_continuous_time())
        let after = Int64(mach_absolute_time())
        low = max(low, continuous - after)
        high = min(high, continuous - before)
    }
    guard low <= high, high - low <= 2 else { return nil }
    return low...high
}

struct Calibration: Encodable {
    let samples: [Double]
    let offset: Int64
}

final class Probe: NSObject, MTKViewDelegate {
    let queue: MTLCommandQueue
    let pause: TimeInterval?
    let started = CACurrentMediaTime()
    var submitted = 0
    var displayed = 0
    var invalid = 0
    var beforeFirst = 0
    var last = 0.0
    var longest = 0.0
    var held = 0
    var callbackTimes = [Double]()

    init(queue: MTLCommandQueue, pause: TimeInterval?) {
        self.queue = queue
        self.pause = pause
    }
    func mtkView(_ view: MTKView, drawableSizeWillChange size: CGSize) {}

    func draw(in view: MTKView) {
        // Withhold submissions from our own layer only. Keep the window and
        // event loop active throughout the requested presentation pause.
        let elapsed = CACurrentMediaTime() - started
        let delay = paired ? 35.0 : 6.0
        if let pause, elapsed >= delay, elapsed < delay + pause {
            held += 1
            return
        }
        guard let drawable = view.currentDrawable, let pass = view.currentRenderPassDescriptor,
              let command = queue.makeCommandBuffer(),
              let encoder = command.makeRenderCommandEncoder(descriptor: pass) else { return }
        encoder.endEncoding()
        submitted += 1
        let index = submitted
        drawable.addPresentedHandler { drawable in
            let time = drawable.presentedTime
            DispatchQueue.main.async {
                if verifyEvents { self.callbackTimes.append(time) }
                if self.pause != nil, time == 0, self.displayed == 0, index == self.beforeFirst + 1 {
                    // A newly opened window can initially return zero before
                    // its first presentation. No interval exists yet.
                    self.beforeFirst += 1
                } else if time > self.last {
                    if self.last > 0 { self.longest = max(self.longest, time - self.last) }
                    self.displayed += 1
                    self.last = time
                } else { self.invalid += 1 }
            }
        }
        command.present(drawable)
        command.commit()
    }
}

let args = Array(CommandLine.arguments.dropFirst())
let pause: TimeInterval?
switch args {
case [], ["--full"]: pause = nil
case ["--pause-ms", "0"]: pause = 0
case ["--pause-ms", "200"]: pause = 0.2
case ["--pause-ms", "1600"]: pause = 1.6
default: exit(2)
}
// The calibration driver reads only this fixture's presentation times through
// a private pipe. No application or game clock enters the displayed report.
let verifyEvents = ProcessInfo.processInfo.environment["FORGE_COMPARE_GLASS"] == "1"
let paired = ProcessInfo.processInfo.environment["FORGE_PAIRED_LISTENERS"] == "1"
if paired && !verifyEvents { exit(2) }
if verifyEvents && (pause == nil || isatty(STDOUT_FILENO) != 0) { exit(2) }
let initialOffset = verifyEvents ? clockOffset() : nil
let app = NSApplication.shared
app.setActivationPolicy(.accessory)
guard let device = MTLCreateSystemDefaultDevice(), let queue = device.makeCommandQueue() else {
    print("No Metal device available")
    exit(1)
}
let probe = Probe(queue: queue, pause: pause)
let frame = NSRect(x: 0, y: 0, width: 320, height: 180)
let window = NSWindow(contentRect: frame, styleMask: [.titled], backing: .buffered, defer: false)
let view = MTKView(frame: frame, device: device)
if paired {
    view.autoResizeDrawable = false
    view.drawableSize = CGSize(width: 2560, height: 1440)
}
view.layer?.name = "ForgeProbe"
view.clearColor = MTLClearColorMake(0.025, 0.08, 0.12, 1)
view.preferredFramesPerSecond = 60
view.delegate = probe
window.title = "Forge · Metal telemetry check"
window.contentView = view
window.center()
window.orderFrontRegardless()
let duration = paired ? 84 : (pause == nil ? (args == ["--full"] ? 80 : 7) : 14)
DispatchQueue.main.asyncAfter(deadline: .now() + .seconds(duration)) {
    view.isPaused = true
    DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) {
        if let pause {
            if verifyEvents {
                guard probe.callbackTimes.count == probe.submitted, probe.submitted >= 2,
                      (probe.held > 0) == (pause > 0),
                      let initialOffset, let finalOffset = clockOffset(), initialOffset.overlaps(finalOffset)
                else { exit(3) }
                let low = max(initialOffset.lowerBound, finalOffset.lowerBound)
                let high = min(initialOffset.upperBound, finalOffset.upperBound)
                let calibration = Calibration(samples: probe.callbackTimes, offset: low + (high - low) / 2)
                guard let data = try? JSONEncoder().encode(calibration) else { exit(3) }
                FileHandle.standardOutput.write(data)
                exit(0)
            }
            guard probe.displayed >= 2, probe.displayed + probe.beforeFirst == probe.submitted,
                  probe.invalid == 0, probe.longest > 0, (probe.held > 0) == (pause > 0)
            else {
                print(probe.submitted, probe.displayed, probe.held, probe.beforeFirst, probe.invalid)
                exit(3)
            }
            print(probe.displayed, probe.held, probe.beforeFirst, 1000 * probe.longest)
            exit(0)
        }
        print("Probe submitted \(probe.submitted), displayed \(probe.displayed), invalid \(probe.invalid)")
        exit(probe.displayed > 0 ? 0 : 1)
    }
}
app.run()
