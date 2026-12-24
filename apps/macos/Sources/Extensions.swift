import SwiftUI

struct ExtensionFolders: View {
  @EnvironmentObject var manager: Manager
  var body: some View {
    VStack(alignment: .leading, spacing: 12) {
      HStack {
        Text("外部插件目录").font(.headline)
        Spacer()
        Button("添加目录…", systemImage: "folder.badge.plus") {
          let panel = NSOpenPanel()
          panel.canChooseDirectories = true
          panel.canChooseFiles = false
          panel.allowsMultipleSelection = false
          panel.prompt = "选择目录"
          if panel.runModal() == .OK, let path = panel.url?.path {
            manager.ask(
              "信任并加载此目录？", path + "\n\n插件可使用你的 Mac 账户权限执行代码。请只添加已审查的插件目录。",
              Request(action: "addDirectory", name: path))
          }
        }
      }
      ForEach(manager.preferences?.directories ?? [], id: \.self) { path in
        HStack {
          Text(path).font(.caption.monospaced()).textSelection(.enabled)
          Spacer()
          Button("移除", role: .destructive) {
            manager.ask(
              "移除外部插件目录？", path + "\n仅取消注册，所有源码保留。", Request(action: "removeDirectory", name: path))
          }
        }
      }
    }.padding(16).panel().disabled(manager.busy)
  }
}

struct SkillSettings: View {
  @EnvironmentObject var manager: Manager
  var body: some View {
    Text("通用 Skills").font(.title3.bold())
    Text("只向新会话发送已启用、已安装的通用技能。外部插件和派发技能由对应插件管理。")
      .foregroundStyle(.secondary)
    VStack(spacing: 0) {
      ForEach(manager.preferences?.skills ?? []) { skill in
        HStack {
          Text(skill.name).fontWeight(.medium)
          Spacer()
          if !skill.installed { Text("未安装").foregroundStyle(.secondary) }
          Toggle(
            skill.name,
            isOn: Binding(
              get: { skill.enabled == true },
              set: { value in
                manager.execute(Request(action: "skill", name: skill.name, enabled: value))
              })
          ).labelsHidden().toggleStyle(.switch).disabled(manager.busy || !skill.installed)
        }.padding(14)
      }
    }.panel()
  }
}

struct PromptSettings: View {
  @EnvironmentObject var manager: Manager
  var body: some View {
    Text("附加系统提示词").font(.title3.bold())
    Text("在默认提示词和启用的插件规则后追加。内容会随新会话发送至远端，请勿填写令牌或密码。清空并保存可恢复默认。")
      .foregroundStyle(.secondary)
    TextEditor(text: $manager.prompt).font(.system(.body, design: .monospaced))
      .scrollContentBackground(.hidden).padding(12).frame(minHeight: 320).panel().disabled(
        manager.busy)
    HStack {
      Text("\(manager.prompt.unicodeScalars.count) / 8000").foregroundStyle(.secondary)
      Spacer()
      Button("还原") { manager.prompt = manager.preferences?.prompt ?? "" }
      Button("保存提示词") { manager.execute(Request(action: "prompt", text: manager.prompt)) }
        .buttonStyle(.borderedProminent)
        .disabled(
          manager.prompt.unicodeScalars.count > 8000
            || manager.prompt == manager.preferences?.prompt || manager.preferences == nil)
    }.disabled(manager.busy)
  }
}

struct SyncActions: View {
  let item: Workspace
  @EnvironmentObject var manager: Manager
  var body: some View {
    HStack {
      if item.state == "paused" {
        Button("恢复同步", systemImage: "play") {
          manager.ask(
            "恢复双向同步？", item.path + "\n将校验远端目录并同步两端积累的改动。", Request(action: "resume", name: item.id))
        }
      } else {
        Button("立即同步", systemImage: "arrow.triangle.2.circlepath") {
          manager.ask(
            "立即同步两端文件？", item.path + "\n触发一次同步并检查冲突，不重置历史。", Request(action: "flush", name: item.id)
          )
        }
        Button("暂停", systemImage: "pause") {
          manager.ask(
            "暂停此工作区？", item.path + "\n先完成一次同步。暂停期间 Mac 和远端的改动不会互通，请先确认没有正在编辑的任务。",
            Request(action: "pause", name: item.id))
        }
      }
    }.padding(.top, 6).controlSize(.small).disabled(manager.busy || item.issue)
  }
}
