import SwiftUI

struct Workspaces: View {
  let items: [Workspace]
  let detailed: Bool
  var body: some View {
    Text("工作区同步").font(.title3.bold())
    if items.isEmpty {
      ContentUnavailableView(
        "暂无同步记录", systemImage: "folder", description: Text("启动已配置的 Claude 桥接会话后，这里会显示工作区。"))
    } else {
      VStack(spacing: 0) {
        let sorted = items.sorted { $0.name < $1.name }
        ForEach(sorted) { item in
          HStack(spacing: 14) {
            Image(systemName: "folder.fill").font(.title2).foregroundStyle(.teal)
            VStack(alignment: .leading, spacing: 5) {
              Text(item.name).font(.headline).lineLimit(1).truncationMode(.middle)
              Text(item.path).font(.caption).foregroundStyle(.secondary).lineLimit(detailed ? 3 : 1)
                .truncationMode(.middle).textSelection(.enabled).help(item.path)
              if detailed {
                HStack(spacing: 16) {
                  side("Mac", item.local, item.files)
                  side("远端", item.remote, item.remoteFiles)
                }.padding(.top, 5)
                SyncActions(item: item)
              }
            }.frame(maxWidth: .infinity, alignment: .leading)
            Badge(text: item.label, color: item.color)
            Button {
              NSWorkspace.shared.selectFile(nil, inFileViewerRootedAtPath: item.path)
            } label: {
              Label("在 Finder 打开", systemImage: "arrow.up.right.square").labelStyle(.iconOnly)
            }.buttonStyle(.borderless).help("在 Finder 打开")
          }.padding(16)
          if item.id != sorted.last?.id { Divider().padding(.leading, 54) }
        }
      }.panel()
    }
  }
  private func side(_ name: String, _ connected: Bool, _ files: Int?) -> some View {
    let count = files.map { " · \($0) 个文件" } ?? ""
    return Text(name + (connected ? " 已连接" : " 未连接") + count).font(.caption.monospacedDigit())
      .foregroundStyle(.secondary)
  }
}

struct PluginList: View {
  @EnvironmentObject var manager: Manager
  let items: [Plugin]
  @Binding var query: String
  var body: some View {
    let filtered = items.filter {
      query.isEmpty
        || ($0.name + " " + $0.category + " " + ($0.server ?? "")).localizedCaseInsensitiveContains(
          query)
    }
    TextField("按名称、类型或服务名搜索", text: $query).textFieldStyle(.roundedBorder).controlSize(.large)
    if filtered.isEmpty { ContentUnavailableView.search(text: query) }
    ForEach([false, true], id: \.self) { external in
      let group = filtered.filter { $0.external == external }
      if !group.isEmpty {
        Text((external ? "外部插件" : "内置插件") + " · \(group.count)").font(.headline)
        VStack(spacing: 0) {
          ForEach(group) { plugin in
            HStack(spacing: 12) {
              Image(
                systemName: plugin.kind == "relay"
                  ? "arrow.triangle.branch"
                  : plugin.kind == "bridge" ? "cable.connector" : "wrench.and.screwdriver"
              ).frame(width: 24).foregroundStyle(.teal)
              VStack(alignment: .leading, spacing: 3) {
                Text(plugin.name).fontWeight(.medium)
                if let server = plugin.server, server != plugin.name {
                  Text(server).font(.caption).foregroundStyle(.secondary)
                }
              }
              Spacer()
              Text(plugin.category).foregroundStyle(.secondary)
              Toggle(
                plugin.name,
                isOn: Binding(
                  get: { plugin.enabled },
                  set: { value in
                    let caution =
                      ["claude-gcp", "mirror"].contains(plugin.name) && !value
                      ? "停用后无法启动新的远程会话。" : "新启动的进程生效。"
                    manager.ask(
                      (value ? "启用 " : "停用 ") + plugin.name + "？", caution,
                      Request(action: "plugin", name: plugin.name, enabled: value))
                  })
              ).labelsHidden().toggleStyle(.switch).disabled(manager.busy)
            }.padding(12)
            if plugin.id != group.last?.id { Divider().padding(.leading, 48) }
          }
        }.panel()
      }
    }
    Text("启用状态来自面板进程读取的配置。实际可用工具取决于会话身份、工作区和连接。")
      .font(.callout).foregroundStyle(.secondary)
  }
}

struct CheckList: View {
  let items: [Check]
  var body: some View {
    Text("本机依赖 · \(items.filter(\.available).count) / \(items.count)").font(.title3.bold())
    VStack(spacing: 0) {
      ForEach(Array(items.enumerated()), id: \.offset) { offset, item in
        HStack(spacing: 14) {
          Image(
            systemName: item.available ? "checkmark.circle.fill" : "exclamationmark.triangle.fill"
          ).foregroundStyle(item.available ? Color.teal : .orange).font(.title3)
          VStack(alignment: .leading, spacing: 4) {
            Text(item.name).font(.headline)
            Text(item.path).font(.caption.monospaced()).foregroundStyle(.secondary).textSelection(
              .enabled)
          }
          Spacer()
          Text(item.available ? "可执行" : "缺失或不可执行").foregroundStyle(.secondary)
        }.padding(14)
        if offset < items.count - 1 { Divider().padding(.leading, 48) }
      }
    }.panel()
    Text("这里只检查本机可执行文件。远程登录和服务权限需要在对应会话里确认。")
      .font(.callout).foregroundStyle(.secondary)
    Button("在 Finder 中显示配置文件") { NSWorkspace.shared.activateFileViewerSelecting([Reader.config]) }
      .disabled(!FileManager.default.fileExists(atPath: Reader.config.path))
  }
}
