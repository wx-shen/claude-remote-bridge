import AppKit

let destination = URL(fileURLWithPath: CommandLine.arguments[1])
for size in [16, 32, 128, 256, 512] {
  for scale in [1, 2] {
    let n = size * scale
    let rep = NSBitmapImageRep(
      bitmapDataPlanes: nil, pixelsWide: n, pixelsHigh: n, bitsPerSample: 8, samplesPerPixel: 4,
      hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
    let factor = CGFloat(n) / 1024
    NSGraphicsContext.current!.cgContext.scaleBy(x: factor, y: factor)
    let tile = NSBezierPath(
      roundedRect: NSRect(x: 100, y: 100, width: 824, height: 824), xRadius: 192, yRadius: 192)
    NSGradient(
      starting: NSColor(srgbRed: 0.045, green: 0.11, blue: 0.25, alpha: 1),
      ending: NSColor(srgbRed: 0.04, green: 0.52, blue: 0.56, alpha: 1))!.draw(in: tile, angle: 62)
    for i in 0..<2 {
      let y = CGFloat(i * 150 + 437)
      let start = NSPoint(x: 248, y: y)
      let end = NSPoint(x: 776, y: 1024 - y)
      let curve = NSBezierPath()
      curve.move(to: start)
      curve.curve(
        to: end, controlPoint1: NSPoint(x: 494, y: y), controlPoint2: NSPoint(x: 530, y: end.y))
      curve.lineWidth = 62
      (i == 0 ? NSColor(srgbRed: 0.29, green: 0.97, blue: 0.83, alpha: 1) : .white).set()
      curve.stroke()
      for point in [start, end] {
        NSBezierPath(ovalIn: NSRect(x: point.x - 61, y: point.y - 61, width: 122, height: 122))
          .fill()
      }
    }
    NSGraphicsContext.restoreGraphicsState()
    let name = "icon_\(size)x\(size)" + (scale == 2 ? "@2x" : "") + ".png"
    try rep.representation(using: .png, properties: [:])!.write(
      to: destination.appendingPathComponent(name))
  }
}
