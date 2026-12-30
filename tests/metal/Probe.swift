// Manual, bounded Metal telemetry check. Only the probe's own window is drawn.
import AppKit
import MetalKit

final class Probe: NSObject, MTKViewDelegate {
    let queue: MTLCommandQueue
    var submitted = 0
    var displayed = 0
    var invalid = 0
    var last = 0.0

    init(queue: MTLCommandQueue) { self.queue = queue }
    func mtkView(_ view: MTKView, drawableSizeWillChange size: CGSize) {}

    func draw(in view: MTKView) {
        guard let drawable = view.currentDrawable, let pass = view.currentRenderPassDescriptor,
              let command = queue.makeCommandBuffer(),
              let encoder = command.makeRenderCommandEncoder(descriptor: pass) else { return }
        encoder.endEncoding()
        submitted += 1
        drawable.addPresentedHandler { drawable in
            let time = drawable.presentedTime
            DispatchQueue.main.async {
                if time > self.last { self.displayed += 1; self.last = time }
                else { self.invalid += 1 }
            }
        }
        command.present(drawable)
        command.commit()
    }
}

let app = NSApplication.shared
app.setActivationPolicy(.accessory)
guard let device = MTLCreateSystemDefaultDevice(), let queue = device.makeCommandQueue() else {
    print("No Metal device available")
    exit(1)
}
let probe = Probe(queue: queue)
let frame = NSRect(x: 0, y: 0, width: 320, height: 180)
let window = NSWindow(contentRect: frame, styleMask: [.titled], backing: .buffered, defer: false)
let view = MTKView(frame: frame, device: device)
view.layer?.name = "ForgeProbe"
view.clearColor = MTLClearColorMake(0.025, 0.08, 0.12, 1)
view.preferredFramesPerSecond = 60
view.delegate = probe
window.title = "Forge · Metal telemetry check"
window.contentView = view
window.center()
window.orderFrontRegardless()
let duration = CommandLine.arguments.dropFirst() == ["--full"] ? 80 : 7
DispatchQueue.main.asyncAfter(deadline: .now() + .seconds(duration)) {
    view.isPaused = true
    DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) {
        print("Probe submitted \(probe.submitted), displayed \(probe.displayed), invalid \(probe.invalid)")
        exit(probe.displayed > 0 ? 0 : 1)
    }
}
app.run()
