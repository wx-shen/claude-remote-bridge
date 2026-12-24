import ServiceManagement
import SwiftUI
import UserNotifications

@MainActor final class Recovery {
  private var previous = Set<String>()
  private var failures = [String: Int]()
  private var retryAfter = [String: Date]()
  private var running = false

  func observe(_ snapshot: Snapshot?) {
    let preferences = UserDefaults.standard
    let workspaces = snapshot?.workspaces ?? []
    var issues = Set(workspaces.filter(\.issue).map { $0.id + $0.state })
    if snapshot == nil || snapshot?.warning != nil { issues.insert("unavailable") }
    if !issues.subtracting(previous).isEmpty && preferences.bool(forKey: "syncNotifications") {
      let content = UNMutableNotificationContent()
      content.title = "Claude Remote Bridge"
      content.body = "工作区同步需要检查，请打开控制面板查看详情。"
      UNUserNotificationCenter.current().add(
        UNNotificationRequest(identifier: "crb.sync", content: content, trigger: nil),
        withCompletionHandler: nil)
    }
    previous = issues
    let disconnected = workspaces.filter { $0.state == "offline" }
    let ids = Set(disconnected.map(\.id))
    failures = failures.filter { ids.contains($0.key) }
    retryAfter = retryAfter.filter { ids.contains($0.key) }
    guard preferences.bool(forKey: "autoReconnect"), !running else { return }
    for item in disconnected {
      failures[item.id, default: 0] += 1
      guard failures[item.id, default: 0] >= 2, (retryAfter[item.id] ?? .distantPast) <= Date()
      else { continue }
      running = true
      Task {
        defer {
          retryAfter[item.id] = Date().addingTimeInterval(300)
          running = false
        }
        _ = try? await Reader.manage(Request(action: "reconnect", name: item.id), as: String.self)
      }
      break
    }
  }
}

struct GeneralSettings: View {
  @AppStorage("pinQuota") var pinQuota = false
  @AppStorage("autoReconnect") var reconnect = false
  @AppStorage("syncNotifications") var notifications = false
  @State private var login = SMAppService.mainApp.status
  @State private var message = ""
  @State private var changing = false
  @EnvironmentObject var monitor: Monitor
  var body: some View {
    VStack(alignment: .leading, spacing: 18) {
      UpdatePanel()
      Text("启动和提醒").font(.title3.bold())
      VStack(alignment: .leading, spacing: 12) {
        Toggle(
          "登录 Mac 时启动控制面板",
          isOn: Binding(
            get: { login == .enabled || login == .requiresApproval },
            set: { enable in
              changing = true
              Task { @MainActor in
                defer {
                  login = SMAppService.mainApp.status
                  changing = false
                }
                do {
                  if enable {
                    try SMAppService.mainApp.register()
                  } else {
                    try await SMAppService.mainApp.unregister()
                  }
                  message = ""
                } catch { message = "无法更改登录项，请检查应用签名和系统设置。" }
              }
            }))
        Toggle("在菜单栏常驻显示剩余额度", isOn: $pinQuota)
        if login == .requiresApproval {
          Button("在系统设置中允许登录项") { SMAppService.openSystemSettingsLoginItems() }
        }
        Divider()
        Toggle(
          "同步异常时发送通知",
          isOn: Binding(
            get: { notifications },
            set: { enable in
              if !enable {
                notifications = false
                return
              }
              changing = true
              Task { @MainActor in
                defer { changing = false }
                do {
                  notifications = try await UNUserNotificationCenter.current().requestAuthorization(
                    options: [.alert, .sound])
                  message = notifications ? "" : "通知未获允许，请检查系统设置。"
                } catch {
                  notifications = false
                  message = "无法申请通知权限。"
                }
              }
            }))
        Text("出现新的断连、冲突或读取异常时提醒一次。通知不包含主机和项目名称。")
          .foregroundStyle(.secondary)
        Divider()
        Toggle("自动重连离线工作区", isOn: $reconnect)
        Text("连续两次检查显示离线时尝试恢复双向同步。同一工作区重试间隔至少 5 分钟。跳过暂停、冲突和同步异常。")
          .foregroundStyle(.secondary)
      }.toggleStyle(.switch).disabled(changing).padding(18).panel()
      if !message.isEmpty {
        Label(message, systemImage: "exclamationmark.triangle").foregroundStyle(.orange)
      }
      if monitor.interval == 0 { Text("当前是手动刷新。提醒和重连只在检查状态时触发。") }
      Text("退出面板后不再检查状态，现有 Claude 会话及 Mutagen 自身的连接管理继续运行。")
        .font(.callout).foregroundStyle(.secondary)
    }.onAppear { login = SMAppService.mainApp.status }
  }
}
