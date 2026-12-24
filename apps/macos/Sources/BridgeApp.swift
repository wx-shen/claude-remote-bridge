import SwiftUI

@main struct BridgeApp: App {
  @StateObject private var monitor = Monitor()
  @AppStorage("pinQuota") private var pinQuota = false
  var body: some Scene {
    Window("Claude Remote Bridge", id: "dashboard") {
      Dashboard().environmentObject(monitor)
    }
    .defaultSize(width: 940, height: 620)
    .commands {
      CommandGroup(after: .toolbar) {
        Button("刷新状态") { monitor.refresh() }.keyboardShortcut("r")
      }
    }
    MenuBarExtra {
      Tray().environmentObject(monitor)
    } label: {
      let warning =
        monitor.message != nil || monitor.data?.warning != nil || (monitor.data?.problems ?? 0) > 0
      if pinQuota, let label = monitor.data?.quota?.label(monitor.now) {
        Text((warning ? "⚠︎ " : "") + label)
      } else {
        Image(systemName: warning ? "exclamationmark.icloud" : "arrow.left.arrow.right.circle")
          .accessibilityLabel("Claude Remote Bridge")
      }
    }.menuBarExtraStyle(.window)
  }
}

struct Tray: View {
  @EnvironmentObject var monitor: Monitor
  @Environment(\.openWindow) var openWindow
  var body: some View {
    VStack(alignment: .leading, spacing: 14) {
      HStack {
        Image(nsImage: NSApp.applicationIconImage).resizable().frame(width: 32, height: 32)
        Text("Claude Remote Bridge").font(.headline)
        Spacer()
        RefreshButton()
      }
      if let s = monitor.data {
        Badge(text: s.summary, color: s.color)
        if let quota = s.quota {
          Divider()
          QuotaPanel(quota: quota)
          Divider()
        }
        if !s.host.isEmpty { LabeledContent("配置主机", value: s.host) }
        LabeledContent("启用插件", value: "\(s.enabled) / \(s.plugins.count)")
        LabeledContent("环境检查", value: "\(s.passed) / \(s.checks.count)")
      } else {
        Text(monitor.message ?? "正在读取状态…").foregroundStyle(.secondary)
      }
      Divider()
      HStack {
        Button("打开控制面板") {
          NSApp.activate()
          openWindow(id: "dashboard")
        }.buttonStyle(.borderedProminent)
        Spacer()
        Button("退出面板") { NSApp.terminate(nil) }.buttonStyle(.borderless)
      }
    }.padding(18).frame(width: 310).onAppear { monitor.refresh() }
  }
}

struct RefreshButton: View {
  @EnvironmentObject var monitor: Monitor
  var body: some View {
    Button {
      monitor.refresh()
    } label: {
      if monitor.refreshing {
        ProgressView().controlSize(.small)
      } else {
        Label("刷新", systemImage: "arrow.clockwise").labelStyle(.iconOnly)
      }
    }.disabled(monitor.refreshing).help("刷新状态 (⌘R)")
  }
}
