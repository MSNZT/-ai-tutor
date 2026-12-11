import SwiftUI
import AppKit
import AVFoundation

private typealias JSON = [String: Any]
private func str(_ x: Any?) -> String { x as? String ?? "" }

struct Turn: Identifiable {
    let id = UUID()
    let role: String
    let text: String
}

@MainActor
final class BetaClient: ObservableObject {
    @Published var phase = "off"
    @Published var provider = ProcessInfo.processInfo.environment["DEEPSEEK_API_KEY"]?.isEmpty == false ? "deepseek" : "local"
    @Published var activeProvider = ""
    @Published var confirm = false
    @Published var manualSend = UserDefaults.standard.object(forKey:"betaManualSend") as? Bool ?? true {
        didSet { UserDefaults.standard.set(manualSend,forKey:"betaManualSend") }
    }
    @Published var sendKey = UserDefaults.standard.string(forKey:"betaSendKey") ?? "space" {
        didSet { UserDefaults.standard.set(sendKey,forKey:"betaSendKey") }
    }
    @Published var captureID: Int?
    @Published var guidedProgress = ""
    private var keyMonitor: Any?
    @Published var silenceMS = 2500
    @Published var transcriptVisible = true
    @Published var draft = ""
    @Published var title = "Знакомство и первые реплики"
    @Published var lessonLines: [String] = []
    @Published var details: [String] = []
    @Published var prompt = ""
    @Published var stimulus = ""
    @Published var options: [String] = []
    @Published var oral = false
    @Published var turns: [Turn] = []
    @Published var feedback = ""
    @Published var notice = ""
    @Published var error = ""
    @Published var report = ""
    @Published var readiness = ""
    @Published var version = ""
    @Published var requestKind = ""
    @Published var actions: [String] = []
    @Published var running = false
    @Published var pendingControl = false
    private var requestID: Int?
    private var process: Process?
    private var input: FileHandle?
    private var output: FileHandle?
    private var buffer = Data()
    private var generation = UUID()

    var canStart: Bool { !running }
    var canSendVoice: Bool { running && phase == "listening" && captureID != nil && !pendingControl }
    var sendKeyLabel: String { sendKey == "enter" ? "Enter" : sendKey == "cmd-enter" ? "⌘ Enter" : "Space" }
    var canPause: Bool { running && !pendingControl && phase != "paused" && phase != "finished" }
    var canResume: Bool { running && phase == "paused" && !pendingControl }
    var phaseLabel: String {
        if pendingControl { return "Завершение текущей операции…" }
        if !requestKind.isEmpty {
            switch requestKind {
            case "teaching": return "Объяснение завершено"
            case "answer", "guided_answer": return "Твой ответ"
            case "confirm": return "Проверь распознавание"
            case "retry": return "Нужно повторить попытку"
            case "guided_recovery": return "Не удалось завершить задание"
            default: break
            }
        }
        switch phase {
        case "off": return "Готов к занятию"
        case "loading": return "Загрузка голосовых моделей"
        case "speaking": return "Репетитор говорит"
        case "listening": return "Микрофон слушает"
        case "sending": return "Отправляю запись"
        case "recognizing": return "Распознаю речь"
        case "thinking": return "Репетитор думает"
        case "confirming": return "Проверка распознавания"
        case "paused": return "Пауза"
        case "finished": return "Занятие завершено"
        default: return "Подготовка занятия"
        }
    }
    var phaseIcon: String {
        switch phase {
        case "listening": return "mic.fill"
        case "speaking": return "waveform"
        case "paused": return "pause.fill"
        case "finished": return "checkmark"
        default: return "bubble.left.and.bubble.right"
        }
    }
    func start() {
        guard canStart else { return }
        guard CommandLine.arguments.count >= 3 else {
            error = "Запусти bash scripts/course_desktop.sh из проекта."; return
        }
        let root = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
        let voice = URL(fileURLWithPath: CommandLine.arguments[2], isDirectory: true)
        let selected = provider, shouldConfirm = confirm
        error = ""; notice = ""; feedback = ""; report = ""; readiness = ""
        title = "Знакомство и первые реплики"; lessonLines = []; details = []
        prompt = ""; stimulus = ""; options = []; turns = []; draft = ""; oral = false
        requestID = nil; requestKind = ""; actions = []; pendingControl = false; buffer = Data()
        captureID = nil; guidedProgress = ""
        running = true; phase = "loading"
        let token = UUID(); generation = token
        // Explicit permission belongs to the native host, not a terminal prompt.
        // PortAudio opens the actual microphone in the child process.
        AVCaptureDevice.requestAccess(for: .audio) { [weak self] granted in
            DispatchQueue.main.async {
                guard let self, self.running, self.generation == token else { return }
                if !granted {
                    self.error = "Разреши доступ к микрофону в Системных настройках → Конфиденциальность и безопасность → Микрофон."
                    self.running = false; self.phase = "off"; return
                }
                self.launch(root: root, voice: voice, provider: selected, confirm: shouldConfirm, token: token)
            }
        }
    }
    private func launch(root: URL, voice: URL, provider: String, confirm: Bool, token: UUID) {
        let p = Process(), inPipe = Pipe(), outPipe = Pipe()
        p.executableURL = voice.appendingPathComponent(".venv/bin/python")
        p.arguments = ["-u", root.appendingPathComponent("scripts/course_desktop_bridge.py").path,
                       "--voice-root", voice.path, "--provider", provider, "--silence-ms", String(silenceMS)]
        if confirm { p.arguments?.append("--confirm") }
        if !manualSend { p.arguments?.append("--auto-send") }
        let audio = root.appendingPathComponent("data/course-beta-audio45")
        let index = audio.appendingPathComponent("reviewed.json")
        if FileManager.default.fileExists(atPath: index.path) {
            p.arguments?.append(contentsOf: ["--asset-root",audio.path,"--reviewed-index",index.path])
        }
        p.currentDirectoryURL = root
        p.standardInput = inPipe; p.standardOutput = outPipe
        p.standardError = FileHandle.standardError
        p.environment = ProcessInfo.processInfo.environment
        input = inPipe.fileHandleForWriting; output = outPipe.fileHandleForReading
        output?.readabilityHandler = { [weak self] handle in
            let data = handle.availableData
            if data.isEmpty { handle.readabilityHandler = nil; return }
            DispatchQueue.main.async {
                guard let self, self.generation == token else { return }
                self.consume(data)
            }
        }
        p.terminationHandler = { [weak self] proc in
            let status = proc.terminationStatus
            DispatchQueue.main.async {
                guard let self, self.generation == token else { return }
                self.output?.readabilityHandler = nil
                self.input = nil; self.output = nil; self.process = nil
                self.running = false; self.pendingControl = false
                self.requestID = nil; self.requestKind = ""; self.actions = []; self.captureID = nil
                if status != 0 && self.error.isEmpty { self.error = "Ядро завершилось с кодом \(status). Попытка не сброшена. Подробности в терминале." }
                self.phase = "finished"
            }
        }
        do { try p.run(); process = p }
        catch {
            output?.readabilityHandler = nil; input = nil; output = nil
            self.error = error.localizedDescription; running = false; phase = "off"
        }
    }
    private func consume(_ data: Data) {
        buffer.append(data)
        while let end = buffer.firstIndex(of: 10) {
            let line = Data(buffer[..<end])
            buffer.removeSubrange(...end)
            guard let obj = (try? JSONSerialization.jsonObject(with: line)) as? JSON else { continue }
            switch str(obj["event"]) {
            case "ready":
                version = str(obj["version"]); activeProvider = str(obj["provider"])
                if let r = obj["readiness"] as? JSON, let phases = r["phases"] as? [JSON], let p = phases.first {
                    readiness = "Доступно \(p["ready_targets"] ?? 0) из \(p["practice_targets"] ?? 0) целей практики"
                    if (p["blocked_requirements"] as? JSON)?["reviewed_audio"] != nil {
                        readiness += " · аудирование ожидает записей"
                    }
                }
            case "phase":
                phase = str(obj["phase"])
                if phase == "paused" || phase == "finished" {
                    pendingControl = false; requestID = nil; requestKind = ""; actions = []; captureID = nil
                }
            case "capture":
                captureID = obj["id"] as? Int
            case "capture_closed":
                if captureID == obj["id"] as? Int { captureID = nil }
            case "guided_progress":
                if let done = obj["completed"] as? Int, let total = obj["total"] as? Int {
                    let deferred = obj["deferred"] as? Int ?? 0
                    guidedProgress = "Пройдено шагов: \(done) / \(total)" + (deferred > 0 ? " · Отложено: \(deferred)" : "")
                    readiness = guidedProgress + " · учебная практика, не экзамен"
                }
            case "request":
                requestID = obj["id"] as? Int; requestKind = str(obj["kind"])
                actions = obj["actions"] as? [String] ?? []
                if requestKind == "start" { respond("start") }
                else if requestKind == "confirm" { draft = str(obj["text"]) }
                else if requestKind != "answer" && requestKind != "guided_answer" { draft = "" }
            case "request_expired":
                if requestID == obj["id"] as? Int { requestID = nil; requestKind = ""; actions = [] }
            case "lesson":
                title = str(obj["title"]); lessonLines = obj["lines"] as? [String] ?? []
                details = obj["details"] as? [String] ?? []
                prompt = ""; stimulus = ""; options = []; oral = false; feedback = ""; notice = ""; error = ""
            case "task":
                prompt = str(obj["prompt"]); stimulus = str(obj["stimulus"])
                options = obj["options"] as? [String] ?? []; oral = obj["oral"] as? Bool ?? false
                feedback = ""; notice = ""; error = ""; draft = ""
            case "tutor": append("Репетитор",str(obj["text"]))
            case "transcript": append("Ты",str(obj["text"]))
            case "phoneme": notice = str(obj["text"])
            case "feedback": feedback = str(obj["text"])
            case "notice": notice = str(obj["text"])
            case "error": error = str(obj["text"])
            case "provider": activeProvider = str(obj["name"])
            case "report": report = str(obj["path"])
            case "summary":
                switch str(obj["reason"]) {
                case "guided_step_pending": notice = "Шаг сохранён. Продолжи его в следующем занятии."
                case "guided_route_complete": notice = "Подготовленные уроки завершены. Это не подтверждение уровня A0."
                default: notice = "На сегодня достаточно. Прогресс сохранён. Можно начать следующее занятие."
                }
            default: break
            }
        }
        if buffer.count > 1_000_000 { buffer = Data(); error = "Нарушение протокола ядра." }
    }
    private func append(_ role: String, _ text: String) {
        guard !text.isEmpty else { return }
        turns.append(Turn(role: role,text: text))
        if turns.count > 100 { turns.removeFirst(turns.count - 100) }
    }
    private func send(_ payload: JSON) -> Bool {
        guard let input, process?.isRunning == true else { return false }
        do {
            var bytes = try JSONSerialization.data(withJSONObject: payload); bytes.append(10)
            try input.write(contentsOf: bytes)
            return true
        } catch { self.error = error.localizedDescription; return false }
    }
    func respond(_ action: String, text: String = "") {
        guard let id = requestID, actions.contains(action), !pendingControl else { return }
        if send(["action": action,"id": id,"text": text]) {
            if action == "answer" { append("Ты",text) }
            requestID = nil; requestKind = ""; actions = []; draft = ""; error = ""
        }
    }
    func sendVoice() {
        guard canSendVoice, let id = captureID else { return }
        if send(["action":"submit_voice","id":id]) {
            captureID = nil
            phase = "sending"
        }
    }
    func installShortcuts() {
        guard keyMonitor == nil else { return }
        keyMonitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
            guard let self, self.canSendVoice, !event.isARepeat else { return event }
            if let responder = event.window?.firstResponder,
               responder is NSTextView || responder is NSTextField { return event }
            let flags = event.modifierFlags.intersection(.deviceIndependentFlagsMask)
            let enter = event.keyCode == 36 || event.keyCode == 76
            let hit: Bool
            switch self.sendKey {
            case "enter": hit = enter && flags.isEmpty
            case "cmd-enter": hit = enter && flags == .command
            default: hit = event.keyCode == 49 && flags.isEmpty
            }
            if hit { self.sendVoice(); return nil }
            return event
        }
    }
    func removeShortcuts() {
        if let keyMonitor { NSEvent.removeMonitor(keyMonitor); self.keyMonitor = nil }
    }
    func pause() {
        guard canPause else { return }
        if send(["action":"pause"]) { pendingControl = true; requestID = nil; requestKind = ""; actions = []; captureID = nil }
    }
    func resume() {
        guard canResume else { return }
        if send(["action":"resume"]) { phase = "thinking" }
    }
    func finish() {
        if process == nil { generation = UUID(); running = false; phase = "off"; return }
        if send(["action":"finish"]) { pendingControl = true; requestID = nil; requestKind = ""; actions = []; captureID = nil }
    }
    func close() {
        _ = send(["action":"finish"])
        try? input?.close()
        // Close stdin requests cooperative cancellation even if window closes.
        output?.readabilityHandler = nil
    }
    func revealReport() {
        if !report.isEmpty { NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: report)]) }
    }
}

@MainActor
struct BetaView: View {
    @StateObject private var client = BetaClient()
    private var accent: Color { Color.accentColor }

    var body: some View {
        VStack(spacing: 0) {
            header
            Divider()
            HStack(spacing: 0) {
                callPanel.frame(minWidth: 340, idealWidth: 420, maxWidth: .infinity)
                Divider()
                board.frame(minWidth: 390, idealWidth: 500, maxWidth: .infinity)
            }
            Divider()
            footer
        }
        .frame(minWidth: 850, minHeight: 620)
        .onAppear { NSApp.setActivationPolicy(.regular); NSApp.activate(ignoringOtherApps: true); client.installShortcuts() }
        .onDisappear { client.removeShortcuts(); client.close() }
    }

    private var header: some View {
        HStack(spacing: 16) {
            VStack(alignment: .leading, spacing: 4) {
                Text("AI Tutor · V2 Beta").font(.title2.bold())
                Text("English · A0 · Знакомство").font(.subheadline).foregroundStyle(.secondary)
            }
            Spacer()
            if !client.running {
                Picker("Модель",selection: $client.provider) {
                    Text("DeepSeek Flash").tag("deepseek")
                    Text("Gemma 12B").tag("local")
                }.frame(width: 210)
            } else {
                Text(client.activeProvider.contains("deepseek") ? "DeepSeek Flash" : "Gemma 12B")
                    .font(.subheadline.weight(.medium))
            }
            Toggle("Текст",isOn: $client.transcriptVisible).toggleStyle(.switch)
        }.padding(18)
    }

    private var callPanel: some View {
        VStack(spacing: 16) {
            VStack(spacing: 12) {
                ZStack {
                    Circle().fill(accent.opacity(0.10)).frame(width: 112,height: 112)
                    Image(systemName: client.phaseIcon).font(.system(size: 42,weight: .medium)).foregroundStyle(accent)
                }
                Text(client.phaseLabel).font(.title3.bold())
                Text(client.phase == "listening" ? (client.manualSend ? "Говори спокойно. Когда закончишь, отправь голос." : "Говори спокойно. Можно делать паузы до \(Double(client.silenceMS)/1000) с.") :
                        "Полудуплексный режим · микрофон после реплики репетитора")
                    .font(.caption).foregroundStyle(.secondary).multilineTextAlignment(.center)
                if ["loading","sending","recognizing","thinking"].contains(client.phase) && client.requestKind.isEmpty {
                    ProgressView().controlSize(.small)
                }
                if client.canSendVoice {
                    Button { client.sendVoice() } label: {
                        Label("Отправить голос · \(client.sendKeyLabel)",systemImage:"paperplane.fill")
                    }.buttonStyle(.borderedProminent).controlSize(.large)
                }
                if client.canStart {
                    VStack(alignment:.leading,spacing:9) {
                        Toggle("Ручная отправка",isOn:$client.manualSend)
                        if client.manualSend {
                            Picker("Клавиша отправки",selection:$client.sendKey) {
                                Text("Space").tag("space")
                                Text("Enter").tag("enter")
                                Text("⌘ Enter").tag("cmd-enter")
                            }
                        } else {
                            Picker("Пауза речи",selection:$client.silenceMS) {
                                Text("1,5 с").tag(1500)
                                Text("2,5 с").tag(2500)
                                Text("4 с").tag(4000)
                            }
                        }
                        Toggle("Проверять расшифровку",isOn:$client.confirm)
                    }.frame(maxWidth:270)
                    Button { client.start() } label: {
                        Label("Начать / продолжить урок",systemImage:"phone.fill")
                    }.buttonStyle(.borderedProminent).controlSize(.large)
                }
            }.padding(.top,22).padding(.horizontal,16)
            if client.transcriptVisible {
                ScrollViewReader { proxy in
                    ScrollView {
                        LazyVStack(alignment: .leading,spacing: 12) {
                            ForEach(client.turns) { turn in
                                VStack(alignment: .leading,spacing: 4) {
                                    Text(turn.role).font(.caption.weight(.semibold)).foregroundStyle(.secondary)
                                    Text(turn.text).textSelection(.enabled).frame(maxWidth:.infinity,alignment:.leading)
                                }
                                .padding(12)
                                .background(turn.role == "Ты" ? accent.opacity(0.10) : Color(nsColor:.controlBackgroundColor))
                                .clipShape(RoundedRectangle(cornerRadius:12))
                                .id(turn.id)
                            }
                        }.padding(.horizontal,16).padding(.bottom,12)
                    }
                    .onChange(of: client.turns.count) { _ in
                        if let last = client.turns.last { proxy.scrollTo(last.id,anchor:.bottom) }
                    }
                }
            } else { Spacer() }
        }
    }

    private var board: some View {
        ScrollView {
            VStack(alignment: .leading,spacing: 18) {
                Text("Учебная доска").font(.caption.weight(.semibold)).foregroundStyle(.secondary)
                Text(client.title).font(.title2.bold())
                if client.lessonLines.isEmpty && client.prompt.isEmpty {
                    Text("Здесь появятся объяснения, примеры и текущие задания. Начни занятие слева.")
                        .foregroundStyle(.secondary)
                }
                ForEach(Array(client.lessonLines.enumerated()),id: \.offset) { _, line in
                    Text(line).font(.body).textSelection(.enabled)
                }
                if !client.prompt.isEmpty {
                    VStack(alignment:.leading,spacing:10) {
                        Label(client.oral ? "Устная практика" : "Задание",systemImage:client.oral ? "mic" : "pencil")
                            .font(.caption.weight(.semibold)).foregroundStyle(accent)
                        if !client.stimulus.isEmpty { Text(client.stimulus).foregroundStyle(.secondary).textSelection(.enabled) }
                        Text(client.prompt).font(.title3.weight(.medium)).textSelection(.enabled)
                    }.padding(16).frame(maxWidth:.infinity,alignment:.leading)
                     .background(Color(nsColor:.controlBackgroundColor)).clipShape(RoundedRectangle(cornerRadius:14))
                }
                if client.requestKind != "answer" && client.requestKind != "guided_answer" && !client.options.isEmpty {
                    ForEach(Array(client.options.enumerated()),id: \.offset) { i, option in
                        Text("\(i+1). \(option)").frame(maxWidth:.infinity,alignment:.leading)
                    }
                }
                controls
                if !client.feedback.isEmpty {
                    VStack(alignment:.leading,spacing:6) {
                        Text("Обратная связь").font(.caption.weight(.semibold)).foregroundStyle(.secondary)
                        Text(client.feedback).textSelection(.enabled)
                    }.padding(14).frame(maxWidth:.infinity,alignment:.leading)
                    .background(accent.opacity(0.08)).clipShape(RoundedRectangle(cornerRadius:12))
                }
                if !client.notice.isEmpty { Text(client.notice).font(.callout).foregroundStyle(.secondary).textSelection(.enabled) }
                if !client.error.isEmpty { Text(client.error).foregroundStyle(.red).textSelection(.enabled) }
            }.frame(maxWidth:.infinity,alignment:.leading).padding(24)
        }
    }

    @ViewBuilder private var controls: some View {
        if client.requestKind == "teaching" {
            HStack {
                Button("Продолжить") { client.respond("continue") }.buttonStyle(.borderedProminent)
                if !client.details.isEmpty && client.actions.contains("more") { Button("Подробнее") { client.respond("more") } }
                if client.actions.contains("replay") { Button("Повторить аудио") { client.respond("replay") } }
            }
        } else if client.requestKind == "answer" || client.requestKind == "guided_answer" {
            if !client.options.isEmpty {
                ForEach(Array(client.options.enumerated()),id: \.offset) { _, option in
                    Button { client.respond("answer",text:option) } label: {
                        Text(option).frame(maxWidth:.infinity,alignment:.leading).padding(5)
                    }.buttonStyle(.bordered)
                }
            } else {
                TextField("Ответ",text:$client.draft).textFieldStyle(.roundedBorder)
                    .onSubmit { client.respond("answer",text:client.draft) }
                HStack {
                    Button("Отправить") { client.respond("answer",text:client.draft) }
                        .buttonStyle(.borderedProminent).disabled(client.draft.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty)
                    if client.actions.contains("dictate") {
                        Button { client.respond("dictate") } label: { Label("Ответить голосом",systemImage:"mic") }
                    }
                }
            }
            HStack {
                if client.actions.contains("replay") { Button("Повторить аудио") { client.respond("replay") } }
                Button(client.requestKind == "guided_answer" ? "Продолжить позже" : "Пропустить") { client.respond("skip") }
            }
        } else if client.requestKind == "confirm" {
            Text("Проверь, что было распознано. Можно исправить только расшифровку, не сам ответ.")
                .font(.caption).foregroundStyle(.secondary)
            TextField("Распознанная речь",text:$client.draft).textFieldStyle(.roundedBorder)
                .onSubmit { client.respond("confirm",text:client.draft) }
            HStack {
                Button("Подтвердить") { client.respond("confirm",text:client.draft) }
                    .keyboardShortcut(.return,modifiers:[])
                    .buttonStyle(.borderedProminent).disabled(client.draft.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty)
                Button("Перезаписать") { client.respond("discard") }
            }
        } else if client.requestKind == "guided_recovery" {
            Text("Можно отложить только тренировочное задание. Мы вернёмся к нему до следующего урока.")
                .font(.caption).foregroundStyle(.secondary)
            HStack {
                Button("Отложить до конца урока") { client.respond("defer") }.buttonStyle(.borderedProminent)
                Button("Закончить занятие") { client.respond("stop") }
            }
        } else if client.requestKind == "retry" {
            HStack {
                Button("Повторить") { client.respond("retry") }.buttonStyle(.borderedProminent)
                if client.actions.contains("skip") { Button("Пропустить") { client.respond("skip") } }
            }
        }
        if client.actions.contains("question") {
            Button { client.respond("question") } label: { Label("Задать вопрос голосом",systemImage:"question.bubble") }
        }
        if client.actions.contains("local") && client.requestKind != "start" {
            HStack {
                Button("Gemma") { client.respond("local") }.disabled(client.activeProvider.hasPrefix("local:"))
                Button("DeepSeek") { client.respond("deepseek") }.disabled(client.activeProvider.hasPrefix("deepseek:"))
            }.font(.caption)
        }
    }

    private var footer: some View {
        HStack(spacing: 12) {
            if client.running {
                Button { client.canResume ? client.resume() : client.pause() } label: {
                    Label(client.canResume ? "Продолжить" : "Пауза",systemImage:client.canResume ? "play.fill" : "pause.fill")
                }.disabled(!client.canPause && !client.canResume)
                Button(role:.destructive) { client.finish() } label: { Label("Завершить",systemImage:"phone.down.fill") }
                    .disabled(client.pendingControl)
            }
            Text(client.readiness.isEmpty ? "Экспериментальный курс · оценка произношения пока предварительная" : client.readiness)
                .font(.caption).foregroundStyle(.secondary).lineLimit(2)
            Spacer()
            if !client.report.isEmpty { Button("Журнал теста") { client.revealReport() } }
        }.padding(14)
    }
}

@main
struct CourseBetaApp: App {
    var body: some Scene {
        WindowGroup("AI Tutor · Beta") { BetaView() }
            .defaultSize(width: 1040,height: 710)
    }
}
