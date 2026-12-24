import SwiftUI

struct Preferences: Decodable {
  struct Item: Decodable, Identifiable {
    var id: String { name }
    let name: String
    let installed: Bool
    let enabled: Bool?
  }
  let nativeApproval: Bool
  let blocked: [String]
  let host: [String: String]
  let servers: [String: [String: String]]
  let activeServer: String
  let connectionForm: ConnectionForm
  let directories: [String]
  let prompt: String
  let skills, commands: [Item]
}

struct Request: Encodable {
  let action: String
  var name: String? = nil
  var enabled: Bool? = nil
  var host: [String: String]? = nil
  var text: String? = nil
}

struct Reply<T: Decodable>: Decodable {
  let ok: Bool
  let result: T?
  let error: String?
}

extension Reader {
  static func manage<T: Decodable & Sendable>(_ request: Request, as: T.Type) async throws -> T {
    if ["events", "sessions"].contains(request.action) {
      return try await StatusChannel.shared.read(request.action, as: T.self)
    }
    return try await Task.detached(priority: .userInitiated) {
      let input = Pipe()
      let output = Pipe()
      let process = Process()
      process.executableURL = cli
      process.currentDirectoryURL = home
      process.arguments = ["manage"]
      process.standardInput = input
      process.standardOutput = output
      process.standardError = FileHandle.nullDevice
      let payload = try JSONEncoder().encode(request)
      try process.run()
      try input.fileHandleForWriting.write(contentsOf: payload)
      try input.fileHandleForWriting.close()
      let raw = output.fileHandleForReading.readDataToEndOfFile()
      process.waitUntilExit()
      let reply = try JSONDecoder().decode(Reply<T>.self, from: raw)
      guard reply.ok, let result = reply.result else {
        throw NSError(
          domain: "CRB", code: 1, userInfo: [NSLocalizedDescriptionKey: reply.error ?? "无法完成请求。"])
      }
      return result
    }.value
  }
}

struct Pending: Identifiable {
  let id = UUID()
  let title, detail: String
  let request: Request
}

@MainActor final class Manager: ObservableObject {
  @Published var preferences: Preferences?
  @Published var pending: Pending?
  @Published var busy = false
  @Published var feedback = ""
  @Published var failed = false
  @Published var fields: [String: String] = [:]
  @Published var selectedServer = ""
  func select(_ id: String) {
    selectedServer = id
    fields = preferences?.servers[id] ?? ["mode": "ssh"]
    feedback = ""
  }
  @Published var prompt = ""
  @Published var showSetup = false
  @AppStorage("setupDismissed") var dismissed = false
  var reload: (() -> Void)?

  func load() async {
    do {
      let info = try await Reader.manage(Request(action: "describe"), as: Preferences.self)
      if preferences == nil {
        selectedServer = info.servers[info.activeServer] == nil ? "" : info.activeServer
        fields = info.servers[selectedServer] ?? ["mode": "ssh"]
        prompt = info.prompt
        if !dismissed && fields["sshHost", default: ""].isEmpty { showSetup = true }
      }
      preferences = info
    } catch {
      failed = true
      feedback = "无法加载设置。请检查 crb 版本和配置文件。"
    }
  }
  func ask(_ title: String, _ detail: String, _ request: Request) {
    pending = Pending(title: title, detail: detail, request: request)
  }
  func execute(_ request: Request) {
    guard !busy else { return }
    busy = true
    feedback = ""
    failed = false
    Task {
      defer { busy = false }
      do {
        let result = try await Reader.manage(request, as: String.self)
        if ["loginCommand", "terminalCommand"].contains(request.action) {
          NSPasteboard.general.clearContents()
          NSPasteboard.general.setString(result, forType: .string)
          feedback = "已复制命令，请在 Mac 终端中核对并运行。"
          return
        }
        let previous = Set(preferences?.servers.keys.map { $0 } ?? [])
        if !["testHost", "inspectServer"].contains(request.action) {
          await load()
          if let info = preferences {
            if request.action == "saveServer" {
              select(info.servers.keys.first { !previous.contains($0) } ?? selectedServer)
            } else if ["selectServer", "removeServer"].contains(request.action) {
              select(info.activeServer)
            }
          }
          reload?()
        }
        feedback = result
      } catch {
        failed = true
        feedback =
          (error as NSError).domain == "CRB"
          ? error.localizedDescription : "没有取得操作结果，请检查本机状态，避免重复操作。"
      }
    }
  }
}

struct Feedback: View {
  @EnvironmentObject var manager: Manager
  var body: some View {
    if manager.busy || !manager.feedback.isEmpty {
      HStack {
        if manager.busy {
          ProgressView().controlSize(.small)
          Text("正在执行，请稍候…")
        } else {
          Image(
            systemName: manager.failed ? "exclamationmark.triangle.fill" : "checkmark.circle.fill"
          ).foregroundStyle(manager.failed ? .orange : .teal)
          Text(manager.feedback).textSelection(.enabled)
          Spacer()
          Button {
            manager.feedback = ""
          } label: {
            Image(systemName: "xmark")
          }.buttonStyle(.plain)
        }
      }.padding(12).frame(maxWidth: .infinity, alignment: .leading).background(.regularMaterial)
    }
  }
}

struct Setup: View {
  @EnvironmentObject var manager: Manager
  @State private var step = 0
  @Environment(\.dismiss) var dismiss
  var body: some View {
    VStack(alignment: .leading, spacing: 20) {
      HStack {
        Text("设置 Claude Remote Bridge").font(.title2.bold())
        Spacer()
        Text("\(step+1) / 3").foregroundStyle(.secondary)
      }
      ProgressView(value: Double(step + 1), total: 3)
      if step == 0 {
        Text("在 Mac 上使用 Git 和开发工具，通过 SSH 在远端运行 Claude Code。")
        Text("准备好 SSH 登录和 Linux 普通用户。可直连或使用已有 Cage。下一步可在「更多」中初始化环境和复制登录命令。仅向可信服务器同步代码、技能和工具结果。")
          .foregroundStyle(.secondary)
      } else if step == 1 {
        ScrollView { ConnectionEditor() }.frame(height: 400)
      } else {
        Text("主机已保存。安装需要的 CLI 入口后，即可从 Git 工作树启动。安装不会替换已有的其他程序。")
        CommandLinks()
      }
      Feedback()
      HStack {
        Button("稍后设置") {
          manager.dismissed = true
          dismiss()
        }
        Spacer()
        if step > 0 { Button("上一步") { step -= 1 } }
        Button(step == 2 ? "完成" : "下一步") {
          if step == 2 {
            manager.dismissed = true
            dismiss()
          } else {
            step += 1
          }
        }.buttonStyle(.borderedProminent).disabled(
          step == 1
            && (manager.fields != manager.preferences?.servers[manager.selectedServer]
              || manager.fields["sshHost", default: ""].isEmpty)
        )
      }.disabled(manager.busy)
    }.padding(26).frame(width: 620).interactiveDismissDisabled(manager.busy)
      .alert(item: $manager.pending) { pending in confirm(pending, manager) }
  }
}

@MainActor func confirm(_ pending: Pending, _ manager: Manager) -> Alert {
  Alert(
    title: Text(pending.title), message: Text(pending.detail),
    primaryButton: .default(Text("确认")) { manager.execute(pending.request) },
    secondaryButton: .cancel(Text("取消")))
}

struct CommandLinks: View {
  @EnvironmentObject var manager: Manager
  var body: some View {
    VStack(alignment: .leading, spacing: 14) {
      Label("命令行入口", systemImage: "terminal").font(.headline)
      ForEach(manager.preferences?.commands ?? []) { item in
        HStack {
          Text("~/.local/bin/" + item.name).font(.system(.body, design: .monospaced))
          Spacer()
          if item.installed {
            Badge(text: "已就绪", color: .teal)
          } else {
            Button("安装或修复") {
              manager.ask(
                "安装 \(item.name)？", "仅创建缺少的软链或修复本项目失效的入口，保留其他程序。",
                Request(action: "repair", name: item.name))
            }.disabled(manager.busy)
          }
        }
      }
    }.padding(16).panel()
  }
}
