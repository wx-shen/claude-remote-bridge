import AppKit
import SwiftUI

// The action and its scope arrive over stdin. Preserve every line, including for older bridges.
struct ApprovalDetails {
  let title: String
  let symbol: String
  let path: String?
  let body: String
  let risk: String?
  let command: Bool

  init(_ message: String, category: String) {
    var lines = message.components(separatedBy: "\n")
    let firstIsPath = lines.count > 1 && lines[0].hasPrefix("/")
    let secondIsPath = lines.count > 2 && lines[1].hasPrefix("/")
    path = firstIsPath ? lines.removeFirst() : secondIsPath ? lines.remove(at: 1) : nil
    let header = lines.first ?? ""
    let isCheck = category == "checks" || (firstIsPath && header.hasPrefix("执行 "))
    let isDispatch = category == "dispatch" || (firstIsPath && header.hasPrefix("来源 "))
    var warning: String?
    var isCommand = false
    if isCheck {
      title = "允许在本机运行命令吗？"
      symbol = "terminal"
      if lines.count == 1, header.hasPrefix("执行 "), let split = header.range(of: "？项目脚本"),
        header[split.lowerBound...].count <= 90
      {
        let cmd = String(header.dropFirst(3).prefix { $0 != "？" })
        if !cmd.isEmpty, "执行 " + cmd == String(header[..<split.lowerBound]) {
          lines = [cmd]
          warning = String(header[header.index(after: split.lowerBound)...])
          isCommand = true
        }
      }
    } else if isDispatch {
      title = "允许派发这项任务吗？"
      symbol = "paperplane"
      if lines.count > 1 && lines[1].hasSuffix("目标可执行本机操作。") {
        lines[1].removeLast("目标可执行本机操作。".count)
        warning = "目标可执行本机操作。"
      }
    } else if firstIsPath && header.hasPrefix("读取 ") {
      title = "允许读取会话回复吗？"
      symbol = "bubble.left.and.text.bubble.right"
    } else if secondIsPath && message.contains("查询") {
      title = "允许在本机查询吗？"
      symbol = "magnifyingglass"
      if let last = lines.last, last.count <= 90, last.hasPrefix("允许在 Mac 上执行这次查询") {
        warning = lines.removeLast()
        if lines.last == "" { lines.removeLast() }
      }
    } else {
      title = "允许这次本机操作吗？"
      symbol = "lock.shield"
    }
    command = isCommand
    risk = warning
    body = lines.joined(separator: "\n")
  }
}

final class ApprovalPanel: NSPanel {
  override var canBecomeKey: Bool { true }
  override func sendEvent(_ event: NSEvent) {
    // Never make Return an approval shortcut, even when the action button has focus.
    if event.type == .keyDown && [36, 76, 53].contains(event.keyCode) {
      NSApp.abortModal()
      return
    }
    super.sendEvent(event)
  }
  override func cancelOperation(_ sender: Any?) { NSApp.abortModal() }
}

final class Countdown: ObservableObject {
  @Published var remaining = 40
  let deadline = ContinuousClock.now + .seconds(40)
  var expired: Bool { ContinuousClock.now >= deadline }
  func tick() {
    let parts = ContinuousClock.now.duration(to: deadline).components
    remaining = max(0, Int(parts.seconds) + (parts.attoseconds > 0 ? 1 : 0))
    if expired { NSApp.abortModal() }
  }
}

private let accent = Color(red: 0.05, green: 0.53, blue: 0.51)
private let detailWidth: CGFloat = 448

struct DetailsView: View {
  let details: ApprovalDetails
  var body: some View {
    VStack(alignment: .leading, spacing: 14) {
      if let path = details.path {
        HStack(alignment: .top, spacing: 8) {
          Image(systemName: "folder").foregroundStyle(.secondary).frame(width: 16)
          Text(verbatim: path).font(.system(size: 12)).foregroundStyle(.secondary)
            .textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
        }
      }
      HStack(alignment: .top, spacing: 10) {
        Image(systemName: details.symbol).font(.system(size: 14, weight: .semibold))
          .foregroundStyle(.teal).frame(width: 17, height: 18)
        Text(verbatim: details.body)
          .font(
            details.command
              ? .system(size: 13, weight: .medium, design: .monospaced) : .system(size: 14)
          )
          .lineSpacing(4).textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
          .frame(maxWidth: .infinity, alignment: .leading)
      }
      .padding(14)
      .background(Color.primary.opacity(0.045), in: RoundedRectangle(cornerRadius: 12))
      .overlay(RoundedRectangle(cornerRadius: 12).strokeBorder(.primary.opacity(0.09)))
    }.frame(width: detailWidth, alignment: .leading).fixedSize(horizontal: false, vertical: true)
  }
}

struct ActionStyle: ButtonStyle {
  let primary: Bool
  @State private var hover = false
  func makeBody(configuration: Configuration) -> some View {
    configuration.label.font(.system(size: 14, weight: .semibold))
      .frame(width: primary ? 108 : 86, height: 36)
      .foregroundStyle(primary ? Color.white : Color.primary)
      .background(
        primary ? accent : .primary.opacity(hover ? 0.12 : 0.065),
        in: RoundedRectangle(cornerRadius: 10)
      )
      .brightness(primary && hover ? 0.06 : 0).opacity(configuration.isPressed ? 0.65 : 1)
      .contentShape(Rectangle()).onHover { hover = $0 }
  }
}

struct ApprovalView: View {
  let details: ApprovalDetails
  let icon: NSImage?
  let heightLimit: CGFloat
  let contentHeight: CGFloat
  @ObservedObject var clock: Countdown

  var body: some View {
    VStack(alignment: .leading, spacing: 0) {
      HStack(spacing: 12) {
        if let icon {
          Image(nsImage: icon).resizable().frame(width: 52, height: 52).accessibilityHidden(true)
        } else {
          Image(systemName: "lock.shield.fill").font(.largeTitle).foregroundStyle(.teal).frame(
            width: 52)
        }
        VStack(alignment: .leading, spacing: 4) {
          Text("Claude Remote Bridge").font(.system(size: 12, weight: .medium)).foregroundStyle(
            .secondary)
          Text(details.title).font(.system(size: 19, weight: .semibold))
        }
        Spacer()
      }.padding(.bottom, 18)
      if contentHeight > heightLimit {
        ScrollView { DetailsView(details: details) }
          .frame(width: detailWidth + 16, height: heightLimit)
      } else {
        DetailsView(details: details)
      }
      if let warning = details.risk {
        HStack(alignment: .top, spacing: 8) {
          Image(systemName: "exclamationmark.shield").foregroundStyle(.orange)
          Text(verbatim: warning).font(.system(size: 12)).lineSpacing(3).foregroundStyle(.secondary)
            .fixedSize(horizontal: false, vertical: true)
        }.frame(width: detailWidth, alignment: .leading).padding(.top, 14)
      }
      Divider().padding(.vertical, 18)
      HStack(spacing: 10) {
        ZStack {
          Circle().stroke(.secondary.opacity(0.16), lineWidth: 2.5)
          Circle().trim(from: 0, to: CGFloat(clock.remaining) / 40)
            .stroke(
              clock.remaining > 10 ? Color.teal : .orange,
              style: StrokeStyle(lineWidth: 2.5, lineCap: .round)
            )
            .rotationEffect(.degrees(-90))
        }.frame(width: 15, height: 15).accessibilityHidden(true)
        Text("\(clock.remaining) 秒后自动拒绝").font(.system(size: 12)).monospacedDigit().foregroundStyle(
          .secondary)
        Spacer()
        Button("拒绝") { NSApp.abortModal() }.buttonStyle(ActionStyle(primary: false)).help("Esc 或回车")
        Button("允许一次") {
          if !clock.expired { NSApp.stopModal(withCode: .OK) }
        }.buttonStyle(ActionStyle(primary: true))
      }
    }.frame(width: detailWidth, alignment: .leading).padding(.horizontal, 24).padding(.vertical, 22)
      .background(Color(nsColor: .windowBackgroundColor))
  }
}

let app = NSApplication.shared
app.setActivationPolicy(.accessory)
let raw = FileHandle.standardInput.readDataToEndOfFile()
guard raw.count <= 6400, let message = String(data: raw, encoding: .utf8), !message.isEmpty else {
  exit(1)
}
let details = ApprovalDetails(
  message, category: ProcessInfo.processInfo.environment["CRB_CATEGORY"] ?? "")
let iconURL = URL(fileURLWithPath: CommandLine.arguments[0]).deletingLastPathComponent()
  .deletingLastPathComponent().appendingPathComponent("Resources/Bridge.icns")
let clock = Countdown()
let limit = max(130, min(330, (NSScreen.main?.visibleFrame.height ?? 740) - 320))
let measured = NSHostingView(rootView: DetailsView(details: details)).fittingSize.height
let view = ApprovalView(
  details: details, icon: NSImage(contentsOf: iconURL), heightLimit: limit, contentHeight: measured,
  clock: clock)
let host = NSHostingView(rootView: view)
host.safeAreaRegions = []
let panel = ApprovalPanel(
  contentRect: NSRect(origin: .zero, size: host.fittingSize),
  styleMask: [.titled, .fullSizeContentView], backing: .buffered, defer: false)
panel.title = "Claude Remote Bridge · 本机授权"
panel.titleVisibility = .hidden
panel.titlebarAppearsTransparent = true
panel.isMovableByWindowBackground = true
panel.hidesOnDeactivate = false
panel.isReleasedWhenClosed = false
panel.contentView = host
panel.setContentSize(host.fittingSize)
panel.center()
#if PREVIEW
  panel.appearance = NSAppearance(
    named: CommandLine.arguments.contains("light") ? .aqua : .darkAqua)
  host.layoutSubtreeIfNeeded()
  let rep = host.bitmapImageRepForCachingDisplay(in: host.bounds)!
  host.cacheDisplay(in: host.bounds, to: rep)
  try rep.representation(using: .png, properties: [:])!.write(
    to: URL(fileURLWithPath: CommandLine.arguments[1]))
#else
  let timer = Timer(timeInterval: 0.25, repeats: true) { _ in clock.tick() }
  RunLoop.main.add(timer, forMode: .modalPanel)
  app.activate()
  let answer = app.runModal(for: panel)
  timer.invalidate()
  print(answer == .OK && !clock.expired ? "allow" : "deny")
#endif
