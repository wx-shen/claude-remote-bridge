import AppKit

// The parent passes a single request over stdin. No request content goes into argv or logs.
let app = NSApplication.shared
app.setActivationPolicy(.accessory)
let raw = FileHandle.standardInput.readDataToEndOfFile()
guard raw.count <= 6400, let message = String(data: raw, encoding: .utf8), !message.isEmpty else {
  exit(1)
}
let dialog = NSAlert()
let icon = URL(fileURLWithPath: CommandLine.arguments[0]).deletingLastPathComponent()
  .deletingLastPathComponent().appendingPathComponent("Resources/Bridge.icns")
if let image = NSImage(contentsOf: icon) { dialog.icon = image }
dialog.messageText = "允许在 Mac 上执行这次操作吗？"
dialog.informativeText = "Claude Remote Bridge · 请核对操作内容和返回范围。40 秒内未确认将自动拒绝。"
dialog.alertStyle = .warning
let cancel = dialog.addButton(withTitle: "拒绝")
let allow = dialog.addButton(withTitle: "允许一次")
allow.keyEquivalent = ""
cancel.keyEquivalent = "\r"
dialog.window.defaultButtonCell = cancel.cell as? NSButtonCell
let scroll = NSScrollView(frame: NSRect(x: 0, y: 0, width: 480, height: 210))
scroll.hasVerticalScroller = true
scroll.borderType = .bezelBorder
let text = NSTextView(frame: scroll.bounds)
text.isEditable = false
text.isSelectable = true
text.isRichText = false
text.font = .monospacedSystemFont(ofSize: 12, weight: .regular)
text.textContainerInset = NSSize(width: 8, height: 8)
text.autoresizingMask = [.width]
text.isVerticallyResizable = true
text.string = message
scroll.documentView = text
dialog.accessoryView = scroll
let expiry = Timer(timeInterval: 40, repeats: false) { _ in NSApplication.shared.abortModal() }
RunLoop.main.add(expiry, forMode: .modalPanel)
app.activate()
let answer = dialog.runModal()
expiry.invalidate()
if answer.rawValue == 1001 { print("allow") } else { print("deny") }
