// Generate all Finder and Dock sizes with the same vector artwork.
import CoreGraphics
import Foundation
import ImageIO
import UniformTypeIdentifiers

let space = CGColorSpace(name: CGColorSpace.sRGB)!
let folder = URL(fileURLWithPath: CommandLine.arguments[1])
try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)

func rgb(_ n: Int, _ alpha: CGFloat = 1) -> CGColor {
    CGColor(colorSpace: space, components: [CGFloat((n >> 16) & 255) / 255,
        CGFloat((n >> 8) & 255) / 255, CGFloat(n & 255) / 255, alpha])!
}

func draw(_ c: CGContext, _ size: Int) {
    c.scaleBy(x: CGFloat(size) / 1024, y: CGFloat(size) / 1024)
    func gradient(_ colors: [Int], top: CGFloat, bottom: CGFloat, mask: CGPath) {
        let fill = CGGradient(colorsSpace: space, colors: colors.map { rgb($0) } as CFArray, locations: nil)!
        c.saveGState()
        c.addPath(mask)
        c.clip()
        c.drawLinearGradient(fill, start: CGPoint(x: 512, y: top), end: CGPoint(x: 512, y: bottom),
                             options: [.drawsBeforeStartLocation, .drawsAfterEndLocation])
        c.restoreGState()
    }
    func shape(_ points: [(Int, Int)]) -> CGPath {
        let path = CGMutablePath()
        path.addLines(between: points.map { CGPoint(x: $0.0, y: $0.1) })
        path.closeSubpath()
        return path
    }
    let tile = CGPath(roundedRect: CGRect(x: 96, y: 96, width: 832, height: 832),
                      cornerWidth: 187, cornerHeight: 187, transform: nil)
    c.saveGState()
    c.setShadow(offset: CGSize(width: 0, height: -12), blur: 24, color: rgb(0, 0.42))
    c.setFillColor(rgb(0x151619))
    c.addPath(tile)
    c.fillPath()
    c.restoreGState()
    gradient([0x38393e, 0x191a1f, 0x101114], top: 930, bottom: 96, mask: tile)
    c.addPath(tile)
    c.setStrokeColor(rgb(0xd6c8b2, 0.25))
    c.setLineWidth(5)
    c.strokePath()

    c.saveGState()
    c.addPath(tile)
    c.clip()
    let halo = CGGradient(colorsSpace: space, colors: [rgb(0xff7522, 0.38), rgb(0xeb4a1e, 0)] as CFArray,
                          locations: nil)!
    c.drawRadialGradient(halo, startCenter: CGPoint(x: 553, y: 570), startRadius: 12,
                         endCenter: CGPoint(x: 553, y: 560), endRadius: 405, options: [.drawsBeforeStartLocation])
    c.restoreGState()

    let anvil = CGMutablePath()
    anvil.move(to: CGPoint(x: 176, y: 555))
    anvil.addLine(to: CGPoint(x: 798, y: 555))
    anvil.addLine(to: CGPoint(x: 784, y: 470))
    anvil.addCurve(to: CGPoint(x: 630, y: 395),
                   control1: CGPoint(x: 696, y: 466), control2: CGPoint(x: 646, y: 460))
    anvil.addCurve(to: CGPoint(x: 756, y: 306),
                   control1: CGPoint(x: 616, y: 342), control2: CGPoint(x: 688, y: 311))
    anvil.addLine(to: CGPoint(x: 770, y: 245))
    anvil.addLine(to: CGPoint(x: 315, y: 245))
    anvil.addLine(to: CGPoint(x: 329, y: 306))
    anvil.addCurve(to: CGPoint(x: 435, y: 407),
                   control1: CGPoint(x: 422, y: 321), control2: CGPoint(x: 464, y: 370))
    anvil.addCurve(to: CGPoint(x: 176, y: 555),
                   control1: CGPoint(x: 409, y: 440), control2: CGPoint(x: 267, y: 399))
    anvil.closeSubpath()
    gradient([0xffffb9, 0xff9e37, 0xef5023], top: 557, bottom: 238, mask: anvil)
    let face = shape([(389, 635), (812, 635), (805, 584), (380, 584)])
    gradient([0xffe584, 0xff9834], top: 640, bottom: 576, mask: face)
    if size >= 48 {
        let foot = shape([(337, 306), (752, 306), (759, 282), (331, 282)])
        gradient([0xffbb5e, 0xff8132], top: 306, bottom: 278, mask: foot)
    }
    for spark in [[(501, 668), (421, 735), (427, 792), (480, 775)],
                  [(581, 684), (572, 813), (627, 846), (646, 786)],
                  [(684, 667), (741, 767), (800, 778), (786, 724)]] {
        gradient([0xffdf73, 0xff7327], top: 835, bottom: 660, mask: shape(spark))
    }
}

for points in [16, 32, 128, 256, 512] {
    for scale in [1, 2] {
        let side = points * scale
        let c = CGContext(data: nil, width: side, height: side, bitsPerComponent: 8,
                          bytesPerRow: 4 * side, space: space,
                          bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
        draw(c, side)
        let suffix = scale == 1 ? "" : "@2x"
        let file = folder.appendingPathComponent("icon_\(points)x\(points)\(suffix).png")
        let dest = CGImageDestinationCreateWithURL(file as CFURL, UTType.png.identifier as CFString, 1, nil)!
        CGImageDestinationAddImage(dest, c.makeImage()!, nil)
        precondition(CGImageDestinationFinalize(dest))
    }
}
