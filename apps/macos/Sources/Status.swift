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
    let short = home.appendingPathComponent(".local/bin/crb")
    return FileManager.default.isExecutableFile(atPath: short.path)
      ? short : home.appendingPathComponent(".local/bin/claude-remote-bridge")
  }
  static let config = home.appendingPathComponent(".config/claude-remote-bridge/config.json")
  static func read() throws -> Snapshot {
    let process = Process()
    let pipe = Pipe()
    process.executableURL = cli
    process.arguments = ["status", "--json"]
    process.currentDirectoryURL = home
    process.standardInput = FileHandle.nullDevice
    process.standardOutput = pipe
    process.standardError = FileHandle.nullDevice
    try process.run()
    DispatchQueue.global().asyncAfter(deadline: .now() + 12) {
      if process.isRunning { process.terminate() }
    }
    let data = pipe.fileHandleForReading.readDataToEndOfFile()
    process.waitUntilExit()
    guard process.terminationStatus == 0 else { throw CocoaError(.fileReadUnknown) }
    return try JSONDecoder().decode(Snapshot.self, from: data)
  }
}

@MainActor final class Monitor: ObservableObject {
  @Published var data: Snapshot?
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
        guard let self, self.interval > 0,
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
        updated = Date()
      }
      do {
        data = try await Task.detached(priority: .utility) { try Reader.read() }.value
        message = nil
      } catch {
        data = nil
        message =
          FileManager.default.isExecutableFile(atPath: Reader.cli.path)
          ? "读取失败，请在终端执行 crb status --json 检查配置与版本。" : "未找到 ~/.local/bin/crb。请在项目目录执行 make install。"
      }
    }
  }
}
