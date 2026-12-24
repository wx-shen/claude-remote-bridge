import SwiftUI

struct BridgeSession: Decodable, Identifiable {
  let id, workspace, state: String
  let model, server: String?
  let localHistory: Bool?
  let used, window, threshold, pid: Int?
  let services: [String]
}

struct SessionList: View {
  @EnvironmentObject var manager: Manager
  @EnvironmentObject var monitor: Monitor
  @State private var sessions: [BridgeSession]?
  @State private var error = false
  var body: some View {
    VStack(alignment: .leading, spacing: 14) {
      Text("本机 Orca · Claude Chat").font(.title3.bold())
      Text("上下文取自 Orca 最近一次记录。空闲桥接释放后，下次在原会话发消息时重新加载配置和插件。")
        .foregroundStyle(.secondary)
      if error {
        Label("无法读取会话，请检查本机 Orca。", systemImage: "exclamationmark.triangle")
      } else if let sessions {
        if sessions.isEmpty {
          ContentUnavailableView("暂无 Claude 会话", systemImage: "bubble.left.and.bubble.right")
        }
        ForEach(sessions) { s in
          VStack(alignment: .leading, spacing: 12) {
            HStack {
              Text(s.workspace).font(.headline).lineLimit(2)
              Spacer()
              Badge(
                text: s.state == "done" ? "空闲" : s.state == "working" ? "执行中" : "状态未知",
                color: s.state == "working" ? .teal : .secondary)
            }
            Text(s.id).font(.caption.monospaced()).foregroundStyle(.secondary).textSelection(
              .enabled)
            if let server = s.server {
              Label(server, systemImage: "server.rack").foregroundStyle(.teal)
              if s.localHistory == true {
                Text("迁移前的历史仅在 Mac 保留。远端缺少原生记录时，下次发送将从新上下文开始。")
                  .font(.caption).foregroundStyle(.orange)
              }
            }
            if let model = s.model { Text(model).font(.callout.monospaced()) }
            if let used = s.used, let window = s.window, window > 0 {
              let ratio = Double(used) / Double(window)
              HStack {
                Text("上下文  \(used.formatted()) / \(window.formatted())").monospacedDigit()
                Spacer()
                Text(ratio.formatted(.percent.precision(.fractionLength(1)))).bold()
              }
              ProgressView(value: min(max(0, ratio), 1)).tint(ratio > 0.85 ? .orange : .teal)
              if let threshold = s.threshold {
                Text("自动压缩阈值  \(threshold.formatted())").font(.caption).foregroundStyle(.secondary)
              }
            }
            if let pid = s.pid {
              if !s.services.isEmpty {
                Text("已列出工具的服务  ·  " + s.services.joined(separator: "、")).font(.callout)
                  .foregroundStyle(.secondary)
              }
              HStack {
                Text("桥接 PID \(String(pid))").font(.caption.monospaced())
                Spacer()
                Button("重载桥接", systemImage: "arrow.clockwise") {
                  manager.ask(
                    "释放空闲桥接？",
                    "\(s.workspace)\n\(s.id)\n将结束当前桥接进程。不会清空对话或发送消息。下次使用原会话时由 Orca 恢复，进程内的验证记录和等待回执不会保留。",
                    Request(action: "reload", name: s.id, text: String(pid)))
                }.disabled(manager.busy || s.state != "done")
              }
            } else {
              Text("未匹配到运行中的桥接进程").font(.caption).foregroundStyle(.secondary)
            }
          }.padding(16).panel()
        }
      } else {
        ProgressView()
      }
    }.task(id: monitor.updated) {
      do {
        let result = try await Reader.manage(Request(action: "sessions"), as: [BridgeSession].self)
        guard !Task.isCancelled else { return }
        sessions = result
        error = false
      } catch { self.error = true }
    }
  }
}

struct Event: Decodable {
  let time, ms: Int?
  let pid: Int
  let category, action, state: String
  var failed: Bool {
    ["rpc-error", "failed", "error", "denied", "blocked"].contains(state)
      || (action == "exit" && state != "0") || (Int(state) ?? 0) >= 400
  }
}

struct LogList: View {
  @EnvironmentObject var monitor: Monitor
  @State private var items: [Event] = []
  @State private var failures = false
  @State private var query = ""
  @State private var error = false
  var body: some View {
    let rows = items.filter {
      (!failures || $0.failed)
        && (query.isEmpty
          || "\($0.category) \($0.action) \($0.pid) \($0.state)".localizedCaseInsensitiveContains(
            query))
    }
    VStack(alignment: .leading, spacing: 14) {
      HStack {
        TextField("搜索服务、操作、状态或 PID", text: $query).textFieldStyle(.roundedBorder).controlSize(
          .large)
        Toggle("仅异常", isOn: $failures).toggleStyle(.switch)
      }
      Text("最近的本机事件，不展示参数、对话或返回正文。旧版记录没有时间和耗时，HTTP 200 只表示通信成功。")
        .font(.callout).foregroundStyle(.secondary)
      if error {
        Text("日志读取失败").foregroundStyle(.orange)
      } else if rows.isEmpty {
        ContentUnavailableView("暂无匹配事件", systemImage: "list.bullet.rectangle")
      }
      LazyVStack(spacing: 0) {
        ForEach(Array(rows.enumerated()), id: \.offset) { _, row in
          HStack(spacing: 12) {
            Image(systemName: row.failed ? "exclamationmark.circle.fill" : "checkmark.circle")
              .foregroundStyle(row.failed ? Color.orange : .teal)
            VStack(alignment: .leading, spacing: 4) {
              Text(row.category + " · " + row.action).fontWeight(.medium).textSelection(.enabled)
              HStack {
                if let t = row.time {
                  Text(
                    Date(timeIntervalSince1970: Double(t)),
                    format: .dateTime.month().day().hour().minute().second())
                } else {
                  Text("旧版记录")
                }
                Text("PID " + String(row.pid))
              }.font(.caption).foregroundStyle(.secondary)
            }
            Spacer()
            if let ms = row.ms {
              Text("\(ms) ms").font(.caption.monospacedDigit()).foregroundStyle(.secondary)
            }
            Text(row.state).font(.callout.monospaced())
          }.padding(12)
          Divider()
        }
      }.panel()
    }.task(id: monitor.updated) {
      do {
        items = try await Reader.manage(Request(action: "events"), as: [Event].self)
        error = false
      } catch { self.error = true }
    }
  }
}

struct ApprovalSettings: View {
  @EnvironmentObject var manager: Manager
  private let policies = [
    ("checks", "本地验证", "类型检查、测试和构建"), ("dispatch", "会话派发", "新建会话及发送任务"),
    ("other", "其他受控请求", "外部插件申请的受控查询，以及读取未委派的会话"),
  ]
  var body: some View {
    VStack(alignment: .leading, spacing: 16) {
      Label(
        manager.preferences?.nativeApproval == true ? "原生审批助手已安装" : "使用系统对话框",
        systemImage: "lock.shield.fill"
      ).font(.title3.bold())
      Text("每次询问仅授权一次，40 秒未确认自动拒绝。策略只影响通过 CRB 确认接口发起的请求，旧桥接需要重载。")
        .foregroundStyle(.secondary)
      ForEach(policies, id: \.0) { key, title, description in
        HStack {
          VStack(alignment: .leading, spacing: 6) {
            Text(title).font(.headline)
            Text(description).font(.callout).foregroundStyle(.secondary)
          }
          Spacer()
          Picker(
            title,
            selection: Binding(
              get: { !(manager.preferences?.blocked.contains(key) ?? false) },
              set: { value in
                manager.execute(Request(action: "approval", name: key, enabled: value))
              })
          ) {
            Text("每次询问").tag(true)
            Text("始终拒绝").tag(false)
          }.labelsHidden().frame(width: 130).disabled(manager.busy || manager.preferences == nil)
        }.padding(16).panel()
      }
      Text("只读 Git、会话列表和已授权任务的状态查询无需弹窗。中继服务和第三方插件仍需各自执行权限校验。")
        .font(.callout).foregroundStyle(.secondary)
    }
  }
}
