import SwiftUI

enum Page: String, CaseIterable, Identifiable {
  case overview = "概览"
  case sync = "工作区同步"
  case plugins = "插件"
  case host = "远程主机"
  case skills = "Skills"
  case prompt = "系统提示词"
  case sessions = "Claude 会话"
  case approvals = "权限中心"
  case events = "运行日志"
  case checks = "环境检查"
  case preferences = "通用设置"
  var id: String { rawValue }
  var icon: String {
    switch self {
    case .overview: return "square.grid.2x2"
    case .sync: return "arrow.triangle.2.circlepath"
    case .plugins: return "puzzlepiece.extension"
    case .host: return "server.rack"
    case .skills: return "books.vertical"
    case .prompt: return "text.alignleft"
    case .sessions: return "bubble.left.and.bubble.right"
    case .approvals: return "lock.shield"
    case .events: return "list.bullet.rectangle"
    case .preferences: return "gearshape"
    case .checks: return "stethoscope"
    }
  }
}

struct Dashboard: View {
  @EnvironmentObject var monitor: Monitor
  @StateObject private var manager = Manager()
  @State private var page: Page? = .overview
  @State private var query = ""
  var body: some View {
    NavigationSplitView {
      List(Page.allCases, selection: $page) { item in
        Label(item.rawValue, systemImage: item.icon).tag(item).padding(.vertical, 4)
      }
      .navigationSplitViewColumnWidth(min: 170, ideal: 200, max: 255)
      .safeAreaInset(edge: .bottom) {
        VStack(alignment: .leading, spacing: 10) {
          Picker("刷新", selection: $monitor.interval) {
            Text("手动").tag(0)
            Text("每 10 秒").tag(10)
            Text("每 30 秒").tag(30)
            Text("每分钟").tag(60)
          }.controlSize(.small)
          Text(
            "CRB  ·  \(Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? "开发版")"
          ).font(.caption).foregroundStyle(.secondary)
        }.padding(16)
      }
    } detail: {
      Group {
        if let s = monitor.data {
          ScrollView {
            VStack(alignment: .leading, spacing: 20) {
              if let warning = s.warning {
                Label(warning, systemImage: "exclamationmark.triangle.fill").foregroundStyle(
                  .orange)
              }
              switch page ?? .overview {
              case .overview:
                Hero(snapshot: s)
                HStack(spacing: 12) {
                  metric(.sync, "\(s.active) / \(s.workspaces.count)", "同步在线", .teal)
                  metric(.plugins, "\(s.enabled) / \(s.plugins.count)", "启用插件", .indigo)
                  metric(
                    .checks, "\(s.passed) / \(s.checks.count)", "环境通过",
                    s.passed == s.checks.count ? .blue : .orange)
                }
                Workspaces(items: s.workspaces, detailed: false)
              case .sync:
                Workspaces(items: s.workspaces, detailed: true)
                Text("数据来自 Mutagen。监听中表示两端已连接并等待变化，文件数仅供参考。暂停的工作区将保留原状态。")
                  .font(.callout).foregroundStyle(.secondary)
              case .plugins:
                ExtensionFolders()
                PluginList(items: s.plugins, query: $query)
              case .host:
                ServerList()
                ConnectionEditor()
                CommandLinks()
                Button("重新打开设置向导") { manager.showSetup = true }
              case .skills: SkillSettings()
              case .prompt: PromptSettings()
              case .sessions: SessionList()
              case .approvals: ApprovalSettings()
              case .events: LogList()
              case .preferences: GeneralSettings()
              case .checks:
                CheckList(items: s.checks)
              }
            }.padding(24).frame(maxWidth: 1000, alignment: .leading).frame(maxWidth: .infinity)
          }.id(page)
        } else if let error = monitor.message {
          ContentUnavailableView {
            Label("暂时无法读取状态", systemImage: "exclamationmark.triangle")
          } description: {
            Text(error).textSelection(.enabled)
          } actions: {
            Button("重新检查") {
              monitor.refresh()
              Task { await manager.load() }
            }
            if manager.preferences != nil {
              CommandLinks()
              ExtensionFolders()
            }
          }
        } else {
          ProgressView("正在读取本机状态…")
        }
      }
      .safeAreaInset(edge: .bottom) { Feedback() }
      .navigationTitle((page ?? .overview).rawValue)
      .toolbar {
        ToolbarItemGroup {
          if let date = monitor.updated {
            Text(date, format: .dateTime.hour().minute().second()).foregroundStyle(.secondary).font(
              .caption.monospacedDigit()
            ).help("上次检查时间")
          }
          RefreshButton()
        }
      }
    }.frame(minWidth: 785, minHeight: 540).tint(.teal)
      .task {
        manager.reload = monitor.refresh
        await manager.load()
      }
      .sheet(isPresented: $manager.showSetup) { Setup() }
      .alert(
        item: Binding(
          get: { manager.showSetup ? nil : manager.pending }, set: { manager.pending = $0 })
      ) { pending in confirm(pending, manager) }
      .environmentObject(manager)
  }

  private func metric(_ target: Page, _ value: String, _ caption: String, _ color: Color)
    -> some View
  {
    Button {
      page = target
    } label: {
      VStack(alignment: .leading, spacing: 12) {
        HStack {
          Image(systemName: target.icon).foregroundStyle(color)
          Text(caption).foregroundStyle(.secondary)
          Spacer()
          Image(systemName: "chevron.right").font(.caption2).foregroundStyle(.tertiary)
        }
        Text(value).font(.system(size: 23, weight: .semibold, design: .rounded).monospacedDigit())
      }.padding(16).panel()
    }.buttonStyle(.plain)
  }
}

extension View {
  func panel() -> some View {
    background(Color(nsColor: .controlBackgroundColor), in: RoundedRectangle(cornerRadius: 14))
      .overlay(RoundedRectangle(cornerRadius: 14).stroke(.primary.opacity(0.08)))
  }
}

struct Badge: View {
  let text: String
  let color: Color
  var body: some View {
    HStack(spacing: 6) {
      Circle().fill(color).frame(width: 7, height: 7)
      Text(text).font(.callout.weight(.medium))
    }.padding(.horizontal, 10).padding(.vertical, 5).background(color.opacity(0.12), in: Capsule())
  }
}

struct Hero: View {
  let snapshot: Snapshot
  var body: some View {
    HStack {
      VStack(alignment: .leading, spacing: 12) {
        Text("CLAUDE REMOTE BRIDGE").font(.caption.weight(.semibold)).tracking(1.7).foregroundStyle(
          .white.opacity(0.75))
        Text(snapshot.host.isEmpty ? "本机工具" : snapshot.host).font(
          .system(size: 30, weight: .semibold, design: .rounded)
        ).lineLimit(1).minimumScaleFactor(0.65)
        Badge(
          text: snapshot.summary,
          color: snapshot.color == .teal ? .mint : snapshot.color == .orange ? .orange : .white)
      }
      Spacer()
      Canvas { context, size in
        let w = size.width
        let h = size.height
        for i in 0..<11 {
          let y = CGFloat(i) * 5
          var curve = Path()
          curve.move(to: CGPoint(x: 0, y: h * 0.32 + y))
          curve.addCurve(
            to: CGPoint(x: w, y: h * 0.32 + y),
            control1: CGPoint(x: w * 0.42, y: -h * 0.52 + y * 1.45),
            control2: CGPoint(x: w * 0.55, y: h * 1.42 - y * 0.65))
          context.stroke(
            curve, with: .color(.mint.opacity(0.23 + Double(i) * 0.035)), lineWidth: 1.2)
        }
      }.frame(width: 230, height: 110).overlay {
        HStack {
          endpoint("laptopcomputer")
          Spacer()
          endpoint("cloud")
        }
      }.accessibilityHidden(true)
    }.foregroundStyle(.white).padding(24).background(
      LinearGradient(
        colors: [
          Color(red: 0.055, green: 0.13, blue: 0.24), Color(red: 0.05, green: 0.32, blue: 0.36),
        ], startPoint: .topLeading, endPoint: .bottomTrailing),
      in: RoundedRectangle(cornerRadius: 18))
  }
  private func endpoint(_ symbol: String) -> some View {
    Image(systemName: symbol).font(.title2).frame(width: 50, height: 50).background(
      Color(red: 0.1, green: 0.29, blue: 0.36), in: Circle()
    ).overlay(Circle().stroke(.white.opacity(0.3)))
  }
}
