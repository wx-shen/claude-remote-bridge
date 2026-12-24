import Foundation

/// A single private pair of pipes. Writes always go through the one-shot management path.
actor StatusChannel {
  static let shared = StatusChannel()
  private var worker: Process?
  private var input: FileHandle?
  private var output: FileHandle?

  private func connect() throws {
    let process = Process()
    let incoming = Pipe()
    let outgoing = Pipe()
    process.executableURL = Reader.cli
    process.currentDirectoryURL = Reader.home
    process.arguments = ["monitor"]
    process.standardInput = incoming
    process.standardOutput = outgoing
    process.standardError = FileHandle.nullDevice
    try process.run()
    input = incoming.fileHandleForWriting
    output = outgoing.fileHandleForReading
    worker = process
  }

  private func reset() {
    try? input?.close()
    try? output?.close()
    if let worker, worker.isRunning { worker.terminate() }
    worker = nil
    input = nil
    output = nil
  }

  func read<T: Decodable & Sendable>(_ op: String, as: T.Type) throws -> T {
    guard ["status", "sessions", "events"].contains(op) else {
      throw CocoaError(.fileReadNoPermission)
    }
    if worker?.isRunning != true {
      reset()
      try connect()
    }
    guard let worker, let input, let output else { throw CocoaError(.fileReadUnknown) }
    let timeout = DispatchWorkItem { if worker.isRunning { worker.terminate() } }
    DispatchQueue.global().asyncAfter(deadline: .now() + 15, execute: timeout)
    defer { timeout.cancel() }
    do {
      try input.write(contentsOf: Data((op + "\n").utf8))
      var buffer = Data()
      while buffer.last != 10 {
        let chunk = output.availableData
        guard !chunk.isEmpty, buffer.count + chunk.count <= 4_194_304
        else { throw CocoaError(.fileReadCorruptFile) }
        buffer.append(chunk)
      }
      let reply = try JSONDecoder().decode(Reply<T>.self, from: buffer)
      guard reply.ok, let value = reply.result else { throw CocoaError(.fileReadUnknown) }
      return value
    } catch {
      reset()
      throw error
    }
  }
}
