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
  @Published var prompt = ""
  @Published var showSetup = false
  @AppStorage("setupDismissed") var dismissed = false
  var reload: (() -> Void)?

  func load() async {
    do {
      let info = try await Reader.manage(Request(action: "describe"), as: Preferences.self)
      if preferences == nil {
        fields = info.host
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
        feedback = try await Reader.manage(request, as: String.self)
        if request.action != "testHost" {
          await load()
          reload?()
        }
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

struct HostForm: View {
  @EnvironmentObject var manager: Manager
  let fields = [
    ("sshHost", "SSH 别名", "my-server"),
    ("cageBin", "Cage 程序", "/home/operator/.claude-cage/cloud-host/bin/cage"),
    ("cageWorkdir", "宿主工作目录", "/home/operator/.claude-cage-downloads"),
    ("guestUser", "容器用户", "developer"),
    ("remoteClaude", "Claude 程序", "/home/developer/.local/bin/claude"),
  ]
  var body: some View {
    VStack(alignment: .leading, spacing: 16) {
      Label("远程主机", systemImage: "server.rack").font(.title3.bold())
      Text("使用本机 SSH 配置。测试只在指定 Cage 中读取 Claude 版本，不会同步文件。请先确认主机指纹。")
        .foregroundStyle(.secondary)
      Grid(alignment: .leading, horizontalSpacing: 18, verticalSpacing: 12) {
        ForEach(fields, id: \.0) { key, title, example in
          GridRow {
            Text(title)
            TextField(
              example,
              text: Binding(
                get: { manager.fields[key] ?? "" },
                set: {
                  manager.fields[key] = $0
                  manager.feedback = ""
                })
            ).textFieldStyle(
              .roundedBorder
            ).accessibilityLabel(title)
          }
        }
      }
      HStack {
        Button("测试连接") { manager.execute(Request(action: "testHost", host: manager.fields)) }
        Spacer()
        Button("还原") {
          manager.fields = manager.preferences?.host ?? [:]
          manager.feedback = ""
        }
        Button("保存主机") { manager.execute(Request(action: "saveHost", host: manager.fields)) }
          .buttonStyle(.borderedProminent).disabled(manager.fields == manager.preferences?.host)
      }
    }.padding(20).panel().disabled(manager.busy)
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
        Text("仅使用本地工具可以跳过设置。启用远程桥接前，请准备好 SSH、Cage、Claude Code 和 Mutagen。同步的代码、技能和工具返回结果会发送至受信任的远端。")
          .foregroundStyle(.secondary)
      } else if step == 1 {
        HostForm()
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
            && (manager.fields != manager.preferences?.host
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
