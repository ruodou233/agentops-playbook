// stt.swift：macOS 26 系统离线转写（普通话），逐段输出「起-止秒 文本」。
// 编译：swiftc -parse-as-library -O stt.swift -o stt    用法：./stt <音频文件>
import Speech
import AVFoundation

@main struct STT {
  static func main() async throws {
    let url = URL(fileURLWithPath: CommandLine.arguments[1])
    let transcriber = SpeechTranscriber(locale: Locale(identifier: "zh_CN"), transcriptionOptions: [],
                                        reportingOptions: [], attributeOptions: [.audioTimeRange])
    let analyzer = SpeechAnalyzer(modules: [transcriber])
    let file = try AVAudioFile(forReading: url)
    let collector = Task { () -> String in
      var s = ""
      for try await r in transcriber.results {
        s += String(format: "%.2f-%.2f ", r.range.start.seconds, r.range.end.seconds) + String(r.text.characters) + "\n"
      }
      return s
    }
    if let last = try await analyzer.analyzeSequence(from: file) {
      try await analyzer.finalizeAndFinish(through: last)
    } else {
      await analyzer.cancelAndFinishNow()
    }
    print(try await collector.value, terminator: "")
  }
}
