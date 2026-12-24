import SwiftUI

struct Quota: Decodable {
  struct Reading: Decodable {
    let used: Double
    let reset: TimeInterval?
    let at: TimeInterval

    func remaining(_ now: Date) -> Double? {
      let t = now.timeIntervalSince1970
      guard t - at < 3600, reset.map({ $0 > t }) ?? true else { return nil }
      return 100 - used
    }

    func percent(_ now: Date) -> String? {
      guard let value = remaining(now) else { return nil }
      if value > 0 && value < 1 { return "<1%" }
      return "\(Int(value.rounded()))%"
    }
  }
  let five_hour, seven_day: Reading?

  func label(_ now: Date) -> String? {
    let short = five_hour?.percent(now)
    let week = seven_day?.percent(now)
    guard short != nil || week != nil else { return nil }
    return "5h \(short ?? "—") · 7d \(week ?? "—")"
  }
}

struct QuotaRow: View {
  let title: String
  let reading: Quota.Reading?
  let now: Date

  var body: some View {
    VStack(alignment: .leading, spacing: 4) {
      if let reading, let value = reading.remaining(now), let percent = reading.percent(now) {
        let color: Color = value < 10 ? .red : value < 20 ? .orange : .teal
        HStack {
          Text(title)
          Spacer()
          Text("剩余 \(percent)").bold().foregroundStyle(color)
        }
        ProgressView(value: value, total: 100).tint(color)
        HStack {
          if let reset = reading.reset {
            Text("\(stamp(reset)) 重置")
          } else {
            Text("重置时间未知")
          }
          Spacer()
          Text("\(stamp(reading.at)) 更新")
        }.font(.caption).foregroundStyle(.secondary)
      } else {
        HStack {
          Text(title)
          Spacer()
          Text(reading == nil ? "暂无数据" : "已过期").foregroundStyle(.secondary)
        }
        if let reading {
          Text("上次更新于 \(stamp(reading.at))").font(.caption).foregroundStyle(.secondary)
        }
      }
    }.monospacedDigit()
  }

  private func stamp(_ seconds: TimeInterval) -> String {
    let date = Date(timeIntervalSince1970: seconds)
    return date.formatted(
      date: Calendar.current.isDate(date, inSameDayAs: now) ? .omitted : .numeric, time: .shortened)
  }
}

struct QuotaPanel: View {
  @EnvironmentObject var monitor: Monitor
  let quota: Quota
  var body: some View {
    VStack(alignment: .leading, spacing: 10) {
      HStack {
        Text("Claude 订阅额度").font(.headline)
        Spacer()
        if monitor.fetchingQuota {
          ProgressView().controlSize(.small)
        } else {
          Button("刷新额度") { monitor.fetchQuota() }.buttonStyle(.borderless)
            .help("通过远端 Claude Code 查询订阅用量")
          Button("读缓存") { monitor.fetchQuota(cacheOnly: true) }.buttonStyle(.borderless)
            .help("仅读取远端缓存，不请求 Claude 服务")
        }
      }
      QuotaRow(title: "5 小时", reading: quota.five_hour, now: monitor.now)
      QuotaRow(title: "7 天", reading: quota.seven_day, now: monitor.now)
      if let error = monitor.quotaError {
        Text(error).foregroundStyle(.orange).font(.caption).fixedSize(
          horizontal: false, vertical: true)
      } else if let note = monitor.quotaNote {
        Text(note).foregroundStyle(.secondary).font(.caption).fixedSize(
          horizontal: false, vertical: true)
      } else if quota.label(monitor.now) == nil {
        Text("等待 Claude 返回用量。超过 1 小时或已重置的数据会隐藏。")
          .foregroundStyle(.secondary).font(.caption).fixedSize(horizontal: false, vertical: true)
      }
    }
  }
}
