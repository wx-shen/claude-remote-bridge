import SwiftUI

struct ConnectionForm: Decodable {
  struct Mode: Decodable, Identifiable { let id, title, hint: String }
  struct Field: Decodable {
    let key, title, placeholder: String
    let kind, `default`: String?
    let required: Bool?
    let modes: [String]?
    func suggestion(_ values: [String: String]) -> String {
      var s = self.default ?? ""
      for (k, v) in values where !v.isEmpty { s = s.replacingOccurrences(of: "{\(k)}", with: v) }
      return s.contains("{") ? "" : s
    }
  }
  struct Group: Decodable {
    let title: String
    let fields: [Field]
  }
  let modes: [Mode]
  let sections: [Group]
  func resolved(_ input: [String: String]) -> [String: String] {
    let mode = input["mode"] ?? "cage"
    var output = ["mode": mode]
    for field in sections.flatMap(\.fields) where field.modes?.contains(mode) ?? true {
      let v = input[field.key]?.trimmingCharacters(in: .whitespaces) ?? ""
      output[field.key] = v.isEmpty ? field.suggestion(output) : v
    }
    return output
  }
}

struct ServerList: View {
  @EnvironmentObject var manager: Manager
  var body: some View {
    if let info = manager.preferences {
      VStack(alignment: .leading, spacing: 12) {
        HStack {
          Text("服务器").font(.title3.bold())
          Spacer()
          Button("添加服务器", systemImage: "plus") { manager.select("") }
        }
        ForEach(info.servers.keys.sorted(), id: \.self) { id in
          if let row = info.servers[id] {
            HStack {
              Button {
                manager.select(id)
              } label: {
                HStack {
                  Image(
                    systemName: manager.selectedServer == id
                      ? "checkmark.circle.fill" : "server.rack"
                  ).foregroundStyle(.teal)
                  VStack(alignment: .leading) {
                    Text(row["label"] ?? row["sshHost"] ?? id).bold()
                    Text(
                      [
                        row["sshHost"], row["port"],
                        info.connectionForm.modes.first { $0.id == (row["mode"] ?? "cage") }?.title,
                      ].compactMap { $0 }.joined(separator: " · ")
                    ).font(.caption).foregroundStyle(.secondary)
                  }
                  Spacer()
                }.contentShape(Rectangle())
              }.buttonStyle(.plain)
              if id == info.activeServer {
                Badge(text: "默认", color: .teal)
              } else {
                Button("设为默认") {
                  manager.ask(
                    "切换默认服务器？", "新启动的桥接将使用 \(row["sshHost"] ?? id)。正在运行的会话保持原连接，已绑定的工作树不会迁移。",
                    Request(action: "selectServer", name: id))
                }
                if id != "legacy" {
                  Button("移除", role: .destructive) {
                    manager.ask(
                      "移除此连接？", "仅移除本机连接配置，保留密钥和远端文件。", Request(action: "removeServer", name: id))
                  }
                }
              }
            }
          }
        }
        Text("默认服务器用于新桥接、工作区列表和额度查询。已有工作树需使用原服务器。").font(.caption).foregroundStyle(.secondary)
      }.padding(18).panel().disabled(manager.busy)
    }
  }
}

struct ConnectionEditor: View {
  @EnvironmentObject var manager: Manager
  private var mode: String { manager.fields["mode"] ?? "cage" }
  private var legacy: Bool { manager.selectedServer == "legacy" }
  private func binding(_ key: String) -> Binding<String> {
    Binding(
      get: { manager.fields[key] ?? (key == "mode" ? mode : "") },
      set: { value in
        if key == "mode" {
          for k in ["guestUser", "cageBin", "cageWorkdir", "remoteClaude"] {
            manager.fields.removeValue(forKey: k)
          }
        }
        manager.fields[key] = value
        manager.feedback = ""
      })
  }
  var body: some View {
    if let info = manager.preferences {
      let form = info.connectionForm
      let values = form.resolved(manager.fields)
      let incomplete = form.sections.flatMap(\.fields).contains {
        ($0.modes?.contains(mode) ?? true) && $0.required == true
          && values[$0.key, default: ""].isEmpty
      }
      VStack(alignment: .leading, spacing: 12) {
        HStack {
          Text(manager.selectedServer.isEmpty ? "新连接" : "连接设置").font(.headline)
          Spacer()
          Picker("运行模式", selection: binding("mode")) {
            ForEach(form.modes) { item in Text(item.title).tag(item.id) }
          }.labelsHidden().pickerStyle(.segmented).frame(width: 230).disabled(legacy)
        }
        Text(legacy ? "原有主机已保留。要修改连接目标，请添加新服务器。" : form.modes.first { $0.id == mode }?.hint ?? "")
          .font(.callout).foregroundStyle(.secondary)
        ForEach(form.sections, id: \.title) { section in
          Divider()
          Text(section.title).font(.subheadline.bold())
          Grid(alignment: .leading, horizontalSpacing: 12, verticalSpacing: 8) {
            ForEach(section.fields.filter { $0.modes?.contains(mode) ?? true }, id: \.key) {
              field in
              GridRow {
                Text(field.title + (field.required == true ? " *" : "")).frame(
                  width: 106, alignment: .leading)
                HStack {
                  if field.kind == "toggle" {
                    Toggle(
                      field.placeholder,
                      isOn: Binding(
                        get: { legacy || manager.fields[field.key] == "yes" },
                        set: { binding(field.key).wrappedValue = $0 ? "yes" : "" }))
                  } else {
                    let suggestion = field.suggestion(values)
                    TextField(
                      suggestion.isEmpty ? field.placeholder : suggestion, text: binding(field.key)
                    ).textFieldStyle(.roundedBorder).accessibilityLabel(field.title)
                  }
                  if field.kind == "file" {
                    Button("选择…") {
                      let picker = NSOpenPanel()
                      picker.canChooseDirectories = false
                      picker.showsHiddenFiles = true
                      picker.directoryURL = Reader.home.appendingPathComponent(".ssh")
                      if picker.runModal() == .OK, let path = picker.url?.path {
                        binding(field.key).wrappedValue = path
                      }
                    }
                  }
                }.disabled(legacy && field.key != "remoteClaude")
              }
            }
          }
        }
        Text("* 必填，灰色推导路径可覆盖。首次连接请复制终端命令并自行核对 SSH 指纹。私钥仅在 Mac 使用。").font(.caption).foregroundStyle(
          .secondary)
        HStack {
          Button("检查环境") { manager.execute(Request(action: "inspectServer", host: values)) }
            .disabled(incomplete)
          Menu("更多") {
            Button("复制终端命令") { manager.execute(Request(action: "terminalCommand", host: values)) }
            Button("复制 Claude 登录命令") {
              manager.execute(Request(action: "loginCommand", host: values))
            }
            Button("初始化环境…") {
              manager.ask(
                "初始化 \(values["sshHost"] ?? "")？",
                "下载并校验 Mutagen 0.18.1，补齐 Mac 客户端及远端同步代理。若缺少 Claude Code，将在远端运行官方安装脚本。保留已有程序，不安装 Cage，不自动登录。",
                Request(action: "initServer", host: values))
            }
          }.fixedSize().disabled(incomplete)
          Spacer()
          Button("还原") { manager.select(manager.selectedServer) }
          Button("保存连接") {
            manager.execute(
              Request(action: "saveServer", name: manager.selectedServer, host: values))
          }.buttonStyle(.borderedProminent).disabled(
            incomplete || manager.fields == info.servers[manager.selectedServer])
        }
      }.padding(18).panel().disabled(manager.busy)
    }
  }
}
