import SwiftUI

struct UpdatePanel: View {
  private let version =
    Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "0.0.0"
  @State private var checking = false
  @State private var message = ""
  @State private var newer = false
  private struct Release: Decodable { let tag_name: String }
  var body: some View {
    VStack(alignment: .leading, spacing: 12) {
      HStack {
        Label("Claude Remote Bridge \(version)", systemImage: "shippingbox").font(.headline)
        Spacer()
        Button(checking ? "正在检查…" : "检查更新") { Task { await check() } }.disabled(checking)
      }
      Text("仅在点击后查询 GitHub 公开版本，不发送工作区、插件或会话信息。不会自动安装。")
        .font(.callout).foregroundStyle(.secondary)
      if !message.isEmpty { Text(message) }
      if newer {
        Link(
          "在 GitHub 查看发行版",
          destination: URL(
            string: "https://github.com/wx-shen/claude-remote-bridge/releases/latest")!)
      }
    }.padding(18).panel()
  }
  @MainActor private func check() async {
    checking = true
    newer = false
    message = ""
    defer { checking = false }
    let config = URLSessionConfiguration.ephemeral
    config.timeoutIntervalForRequest = 10
    config.timeoutIntervalForResource = 15
    config.httpCookieStorage = nil
    config.urlCredentialStorage = nil
    let session = URLSession(configuration: config)
    defer { session.invalidateAndCancel() }
    do {
      var request = URLRequest(
        url: URL(
          string: "https://api.github.com/repos/wx-shen/claude-remote-bridge/releases/latest")!)
      request.setValue("Claude-Remote-Bridge", forHTTPHeaderField: "User-Agent")
      let (data, response) = try await session.data(for: request)
      guard let http = response as? HTTPURLResponse, http.statusCode == 200 else {
        throw URLError(.badServerResponse)
      }
      let tag = try JSONDecoder().decode(Release.self, from: data).tag_name
      guard tag.range(of: #"^v[0-9]+\.[0-9]+\.[0-9]+$"#, options: .regularExpression) != nil else {
        throw URLError(.cannotDecodeContentData)
      }
      newer = version.compare(String(tag.dropFirst()), options: .numeric) == .orderedAscending
      message = newer ? "发现新版本 \(tag)" : "已是最新或更高版本。GitHub 最新发行版为 \(tag)。"
    } catch { message = "未能取得版本信息，请检查网络或稍后重试。" }
  }
}
