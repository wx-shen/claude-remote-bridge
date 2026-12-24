import SwiftUI

struct Workspace: Decodable, Identifiable {
  let id, path, state: String
  let local, remote: Bool
  let files, remoteFiles: Int?
  var name: String { URL(fileURLWithPath: path).lastPathComponent }
  var active: Bool { state == "watching" || state == "busy" }
  var issue: Bool { !active && state != "paused" }
  var label: String {
    switch state {
    case "watching": return "监听中"
    case "busy": return "同步中"
    case "paused": return "已暂停"
    case "conflict": return "有冲突"
    case "offline": return "未连接"
    default: return "同步异常"
    }
  }
  var color: Color { active ? .teal : issue ? .orange : .secondary }
}

struct Plugin: Decodable, Identifiable {
  let name, kind: String
  let enabled, external: Bool
  let server: String?
  var id: String { name }
  var category: String { ["mcp": "本地 MCP", "relay": "MCP 中继", "bridge": "桥接组件"][kind] ?? kind }
}

struct Check: Decodable, Identifiable {
  let path: String
  let available: Bool
  var id: String { path }
  var name: String {
    path.hasSuffix("transport/ssh") ? "Mutagen SSH" : URL(fileURLWithPath: path).lastPathComponent
  }
}

struct Snapshot: Decodable {
  let quota: Quota?
  let host: String
  let warning: String?
  let workspaces: [Workspace]
  let plugins: [Plugin]
  let checks: [Check]
  var enabled: Int { plugins.filter(\.enabled).count }
  var passed: Int { checks.filter(\.available).count }
  var active: Int { workspaces.filter(\.active).count }
  var problems: Int { workspaces.filter(\.issue).count }
  var summary: String {
    if warning != nil { return "同步状态未知" }
    if problems > 0 { return "\(problems) 个工作区需要检查" }
    if active > 0 { return "\(active) 个工作区同步在线" }
    if host.isEmpty { return "本地模式" }
    return workspaces.isEmpty ? "暂无同步工作区" : "同步已暂停"
  }
  var color: Color { warning != nil || problems > 0 ? .orange : active > 0 ? .teal : .secondary }
}

enum Reader {
  static let home = FileManager.default.homeDirectoryForCurrentUser
  static var cli: URL {
    if Bundle.main.bundleURL.pathExtension == "app" {
      return Bundle.main.bundleURL.appendingPathComponent("Contents/Helpers/crb")
    }
    return home.appendingPathComponent(".local/bin/crb")
  }
  static let config = home.appendingPathComponent(".config/claude-remote-bridge/config.json")
}

@MainActor final class Monitor: ObservableObject {
  @Published var data: Snapshot?
  @Published var fetchingQuota = false
  @Published var quotaError: String?
  @Published var now = Date()
  private var pendingRefresh = false

  private var quotaFeedbackAt: Date?
  @Published var quotaNote: String?
  func fetchQuota(cacheOnly: Bool = false) {
    guard !fetchingQuota else { return }
    fetchingQuota = true
    quotaError = nil
    quotaNote = nil
    Task {
      defer { fetchingQuota = false }
      do {
        quotaNote = try await Reader.manage(
          Request(action: cacheOnly ? "quota" : "refreshQuota"), as: String.self)
        if refreshing { pendingRefresh = true } else { refresh() }
      } catch { quotaError = error.localizedDescription }
      let completed = Date()
      quotaFeedbackAt = completed
      Task {
        try? await Task.sleep(for: .seconds(12))
        if quotaFeedbackAt == completed {
          quotaNote = nil
          quotaError = nil
        }
      }
    }
  }
  @Published var message: String?
  @Published var refreshing = false
  @Published var updated: Date?
  @AppStorage("pollSeconds") var interval = 30
  private var timer: Timer?
  private let recovery = Recovery()
  init() {
    refresh()
    timer = Timer.scheduledTimer(withTimeInterval: 10, repeats: true) { [weak self] _ in
      Task { @MainActor in
        guard let self else { return }
        if self.data?.quota != nil { self.now = Date() }
        guard self.interval > 0,
          Date().timeIntervalSince(self.updated ?? .distantPast) >= Double(self.interval) - 1
        else { return }
        self.refresh()
      }
    }
  }
  func refresh() {
    guard !refreshing else { return }
    refreshing = true
    Task {
      defer {
        recovery.observe(data)
        refreshing = false
        now = Date()
        updated = now
        if pendingRefresh {
          pendingRefresh = false
          refresh()
        }
      }
      do {
        data = try await StatusChannel.shared.read("status", as: Snapshot.self)
        message = nil
      } catch {
        data = nil
        message =
          FileManager.default.isExecutableFile(atPath: Reader.cli.path)
          ? "读取失败，请检查本机 Python 3、Git 和插件配置。" : "未找到应用运行时，请重新安装。"
      }
    }
  }
}
