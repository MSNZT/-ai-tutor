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
    @Published var provider = UserDefaults.standard.string(forKey:"betaLLMProvider") == "local" ? "local" : "deepseek" {
        didSet { UserDefaults.standard.set(provider,forKey:"betaLLMProvider") }
    }
    @Published var shareTranscript = UserDefaults.standard.bool(forKey:"betaShareTranscriptWithDeepSeek") {
        didSet { UserDefaults.standard.set(shareTranscript,forKey:"betaShareTranscriptWithDeepSeek") }
    }
    @Published var activeProvider = ""
    @Published private(set) var activeLevel = "A0"
    @Published private(set) var activeProfileID: String?
    @Published var sessionSummary = ""
    @Published var confirm = false
    @Published var ttsBackend = UserDefaults.standard.string(forKey:"betaTTSBackend") == "voxcpm2" ? "voxcpm2" : "supertonic" {
        didSet { UserDefaults.standard.set(ttsBackend,forKey:"betaTTSBackend") }
    }
    @Published var voxVoice = UserDefaults.standard.string(forKey:"betaVoxVoice") == "puck" ? "puck" : "daniel-friendly" {
        didSet { UserDefaults.standard.set(voxVoice,forKey:"betaVoxVoice") }
    }
    @Published var voice = UserDefaults.standard.string(forKey:"betaTTSVoice") ?? "M1" { didSet { UserDefaults.standard.set(voice,forKey:"betaTTSVoice") } }
    @Published var speechSpeed = UserDefaults.standard.object(forKey:"betaSpeechSpeed") as? Double ?? 0.95 { didSet { UserDefaults.standard.set(speechSpeed,forKey:"betaSpeechSpeed") } }
    @Published var switchPause = UserDefaults.standard.object(forKey:"betaSwitchPause") as? Int ?? 50 { didSet { UserDefaults.standard.set(switchPause,forKey:"betaSwitchPause") } }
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
    @Published var transferWriting = false
    @Published var turns: [Turn] = []
    @Published var feedback = ""
    @Published var notice = ""
    @Published var error = ""
    @Published var report = ""
    @Published var readiness = ""
    @Published var version = ""
    @Published var requestKind = ""
    @Published var providerErrorText = ""
    @Published var actions: [String] = []
    @Published var running = false
    @Published var pendingControl = false
    private var requestID: Int?
    private var process: Process?
    private var input: FileHandle?
    private var output: FileHandle?
    private var outputEnded = false
    private var exitStatus: Int32?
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
            case "provider_error": return "Модель не ответила"
            case "guided_recovery": return "Не удалось завершить задание"
            case "free_topic": return "Выбор темы разговора"
            case "free_followup": return "Разговор после урока"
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
    var phaseHint: String {
        if pendingControl { return "Дождись завершения текущей операции." }
        if phase == "paused" { return "Нажми «Продолжить», когда будешь готов." }
        switch requestKind {
        case "answer","guided_answer": return options.isEmpty ? "Введи ответ на учебной доске." : "Выбери ответ на учебной доске."
        case "confirm": return "Проверь распознанный текст на учебной доске."
        case "teaching": return "Прочитай объяснение или задай вопрос, если что-то непонятно."
        case "guided_recovery","provider_error","retry": return "Выбери дальнейшее действие на учебной доске."
        case "free_topic","free_followup": return "Выбери, о чём хочешь поговорить."
        default: break
        }
        if phase == "listening" {
            return manualSend ? "Говори спокойно. Когда закончишь, отправь голос." : "Говори спокойно. Можно делать паузы до \(Double(silenceMS)/1000) с."
        }
        return phase == "speaking" ? "Послушай репетитора. Микрофон станет доступен после его реплики." : "Дождись следующего задания."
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
    func start(freeTalk: Bool = false, profileID:String?=nil, level:String="A0") {
        guard canStart else { return }
        guard !freeTalk || ["A0","A1","A2","B1","B2","C1"].contains(level) else {
            error = "Для этого уровня пока нет разговорных тем."; return
        }
        guard provider != "deepseek" || shareTranscript else {
            error = "Разреши передачу текста текущего урока, чтобы начать занятие с DeepSeek."
            return
        }
        guard CommandLine.arguments.count >= 3 else {
            error = "Запусти bash scripts/course_desktop.sh из проекта."; return
        }
        let root = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
        let voice = URL(fileURLWithPath: CommandLine.arguments[2], isDirectory: true)
        let selected = provider, shouldConfirm = confirm, share = shareTranscript
        error = ""; notice = ""; feedback = ""; report = ""; readiness = ""; activeProvider = ""
        activeLevel = level; activeProfileID = profileID; sessionSummary = ""
        title = "Подготовка урока"; lessonLines = []; details = []
        prompt = ""; stimulus = ""; options = []; turns = []; draft = ""; oral = false; transferWriting = false
        requestID = nil; requestKind = ""; providerErrorText = ""; actions = []; pendingControl = false; buffer = Data()
        outputEnded = false; exitStatus = nil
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
                self.launch(root: root, voice: voice, provider: selected, confirm: shouldConfirm,
                            shareTranscript: share, freeTalk: freeTalk, profileID:profileID, level:level, token: token)
            }
        }
    }
    private func launch(root: URL, voice: URL, provider: String, confirm: Bool,
                        shareTranscript: Bool, freeTalk: Bool, profileID:String?, level:String, token: UUID) {
        let p = Process(), inPipe = Pipe(), outPipe = Pipe()
        p.executableURL = voice.appendingPathComponent(".venv/bin/python")
        p.arguments = ["-u", root.appendingPathComponent("scripts/course_desktop_bridge.py").path,
                       "--voice-root", voice.path, "--provider", provider, "--silence-ms", String(silenceMS), "--level", level]
        p.arguments?.append(contentsOf:["--tts-backend",ttsBackend,"--vox-voice",voxVoice,
                                       "--tts-voice",self.voice,"--speech-speed",String(speechSpeed),"--switch-pause",String(switchPause)])
        if let profileID { p.arguments?.append(contentsOf:["--profile-id",profileID]) }
        if confirm { p.arguments?.append("--confirm") }
        if freeTalk { p.arguments?.append("--free-talk") }
        if shareTranscript { p.arguments?.append("--share-transcript") }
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
            if data.isEmpty { handle.readabilityHandler = nil }
            DispatchQueue.main.async {
                guard let self, self.generation == token else { return }
                if data.isEmpty {
                    self.outputEnded = true
                    self.finishAfterOutput()
                } else {
                    self.consume(data)
                }
            }
        }
        p.terminationHandler = { [weak self] proc in
            let status = proc.terminationStatus
            DispatchQueue.main.async {
                guard let self, self.generation == token else { return }
                self.exitStatus = status
                self.finishAfterOutput()
            }
        }
        do { try p.run(); process = p }
        catch {
            output?.readabilityHandler = nil; input = nil; output = nil
            self.error = error.localizedDescription; running = false; phase = "off"
        }
    }
    private func finishAfterOutput() {
        guard outputEnded, let status = exitStatus else { return }
        // The child's final error and lesson summary must reach the board
        // even if the process-exit callback arrives before the pipe EOF.
        input = nil; output = nil; process = nil
        running = false; pendingControl = false
        requestID = nil; requestKind = ""; actions = []; captureID = nil
        if status != 0 && error.isEmpty {
            error = "Ядро завершилось с кодом \(status). Прогресс сохранён. Подробности в терминале."
        }
        if status != 0 {
            sessionSummary = "Занятие прервано. Следующий запуск продолжит сохранённый маршрут."
        } else if sessionSummary.isEmpty {
            sessionSummary = "Занятие завершено. Можно вернуться к сохранённому маршруту."
        }
        phase = "finished"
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
                providerErrorText = requestKind == "provider_error" ? str(obj["text"]) : ""
                if requestKind == "start" { respond("start") }
                else if requestKind == "confirm" { draft = str(obj["text"]) }
                else if requestKind != "answer" && requestKind != "guided_answer" { draft = "" }
            case "request_expired":
                if requestID == obj["id"] as? Int { requestID = nil; requestKind = ""; actions = [] }
            case "lesson":
                title = str(obj["title"]); lessonLines = obj["lines"] as? [String] ?? []
                details = obj["details"] as? [String] ?? []
                prompt = ""; stimulus = ""; options = []; oral = false; transferWriting = false; feedback = ""; notice = ""; error = ""
            case "task":
                prompt = str(obj["prompt"]); stimulus = str(obj["stimulus"])
                options = obj["options"] as? [String] ?? []; oral = obj["oral"] as? Bool ?? false
                transferWriting = str(obj["id"]).hasPrefix("task.transfer.") && options.isEmpty && !oral && !(obj["has_audio"] as? Bool ?? false)
                feedback = ""; notice = ""; error = ""; draft = ""
            case "tutor": append("Репетитор",str(obj["text"]))
            case "transcript": append("Ты",str(obj["text"]))
            case "phoneme": notice = str(obj["text"])
            case "feedback":
                feedback = str(obj["text"])
                if transferWriting { draft = "" }
            case "notice": notice = str(obj["text"])
            case "error": error = str(obj["text"])
            case "report": report = str(obj["path"])
            case "summary":
                switch str(obj["reason"]) {
                case "guided_step_pending": notice = "Задание ещё не завершено. В следующий раз продолжишь с незавершённого шага."
                case "guided_lesson_complete": notice = "Урок завершён. Результаты сохранены. Можно перейти к следующему уроку."
                case "guided_route_complete": notice = "Подготовленные уроки завершены. Это не подтверждение уровня \(activeLevel)."
                case "provider_failed": notice = "Прогресс сохранён. Следующее занятие начнётся с незавершённого шага."
                case "free_talk_complete": notice = "Разговор завершён. Учебный прогресс не изменился."
                case "free_talk_unavailable": notice = "Сначала пройди несколько уроков выбранного уровня. Затем откроются знакомые разговорные темы."
                default: notice = "Занятие завершено. Можно вернуться к сохранённому маршруту."
                }
                sessionSummary = notice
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
        if ["answer","confirm"].contains(action) && text.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty { return }
        if send(["action": action,"id": id,"text": text]) {
            if action == "answer" { append("Ты",text) }
            requestID = nil; requestKind = ""; actions = []; error = ""
            // A length correction or unavailable writing evaluator asks again
            // on the same task. Keep the text until feedback or a new task.
            if transferWriting && action == "answer" { draft = text }
            else { draft = "" }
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
        // A microphone permission callback may still be pending before launch.
        // Invalidate it so closing the window cannot start a hidden lesson.
        guard process != nil else {
            generation = UUID()
            running = false; phase = "off"
            return
        }
        // Keep stdout draining until EOF/termination. Closing stdin is the
        // fallback cancellation signal if the finish command cannot be sent.
        if input != nil {
            _ = send(["action":"finish"])
            try? input?.close()
            input = nil
        }
        pendingControl = true
        requestID = nil; requestKind = ""; actions = []; captureID = nil
    }
    func revealReport() {
        if !report.isEmpty { NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: report)]) }
    }
}

@MainActor
struct BetaView: View {
    @StateObject private var client = BetaClient()
    @StateObject private var ui = TutorViewState()
    private var accent: Color { Color(red:0.03,green:0.56,blue:0.58) }

    @StateObject private var catalog = TutorCatalog()

    @StateObject private var vocabulary = TutorReviewClient()

    var body: some View {
        HStack(spacing:0) {
            sidebar
            VStack(spacing:0) {
                header
                Divider()
                if client.running || ui.page == .lesson {
                    HStack(spacing:14) {
                        callPanel.frame(minWidth:320,maxWidth:.infinity)
                            .background(.regularMaterial,in:RoundedRectangle(cornerRadius:20))
                        board.frame(minWidth:320,maxWidth:.infinity)
                            .background(.regularMaterial,in:RoundedRectangle(cornerRadius:20))
                    }.padding(16)
                } else {
                    ScrollView {
                        VStack(alignment:.leading,spacing:20) {
                            switch ui.page {
                            case .home: homePage
                            case .course: coursePage
                            case .talk: talkPage
                            case .words: wordsPage
                            case .progress: progressPage
                            case .profiles: profilesPage
                            case .settings: settingsPage
                            case .lesson: EmptyView()
                            }
                            if let error=catalog.error { Text(error).font(.callout).foregroundStyle(.secondary) }
                            if !client.error.isEmpty { Text(client.error).foregroundStyle(.red) }
                        }.frame(maxWidth:1100,alignment:.leading).padding(28)
                    }.frame(maxWidth:.infinity,maxHeight:.infinity)
                }
                Divider()
                footer
            }.frame(maxWidth:.infinity,maxHeight:.infinity)
        }
        .background(Color(nsColor:.windowBackgroundColor))
        .tint(accent)
        .frame(minWidth:950,minHeight:650)
        .onAppear { NSApp.setActivationPolicy(.regular); NSApp.activate(ignoringOtherApps:true); client.installShortcuts(); catalog.refresh() }
        .onDisappear { client.removeShortcuts(); client.close() }
        .onChange(of:client.running) { running in
            if !running { catalog.refresh(); ui.page = .home }
        }
    }

    private func launch(_ free:Bool=false) {
        guard !catalog.loading, let dashboard=catalog.value else {return}
        guard let id=dashboard.profile else {ui.page = .profiles;return}
        guard !free || !(dashboard.current.topics ?? []).isEmpty else {ui.page = .talk;return}
        client.start(freeTalk:free,profileID:id,level:dashboard.level)
        if client.running { ui.page = .lesson }
    }

    private var sidebar: some View {
        VStack(alignment:.leading,spacing:8) {
            HStack(spacing:10) {
                Image(systemName:"waveform").font(.title2.bold()).foregroundStyle(accent)
                Text("AI Tutor").font(.title2.bold())
            }.padding(.bottom,26)
            ForEach(TutorPage.allCases.filter { $0 != .lesson }) { item in
                Button {
                    if !client.running { ui.page=item }
                } label: {
                    Label(item.title,systemImage:item.icon)
                        .font(.system(size:14,weight:ui.page==item ? .semibold : .regular))
                        .frame(maxWidth:.infinity,alignment:.leading).padding(11)
                        .background(ui.page==item ? accent.opacity(0.13) : Color.clear,in:RoundedRectangle(cornerRadius:11))
                        .foregroundStyle(ui.page==item ? accent : Color.primary)
                }.buttonStyle(.plain).disabled(client.running)
            }
            Spacer()
            Divider()
            Label("Английский · \(client.running ? client.activeLevel : catalog.selectedLevel)",systemImage:"globe.europe.africa").font(.subheadline)
            Text("Локальная учебная база").font(.caption).foregroundStyle(.secondary)
        }.padding(18).frame(width:205)
            .background(accent.opacity(0.045))
    }
    private func heading(_ title:String,_ subtitle:String) -> some View {
        VStack(alignment:.leading,spacing:6) {
            Text(title).font(.system(size:29,weight:.bold))
            Text(subtitle).font(.subheadline).foregroundStyle(.secondary)
        }
    }
    private var homePage: some View {
        VStack(alignment:.leading,spacing:20) {
            heading("Добро пожаловать!","Продолжим английский в твоём темпе.")
            if !client.sessionSummary.isEmpty, let profile=client.activeProfileID,
               profile==catalog.value?.profile, client.activeLevel==catalog.selectedLevel {
                HStack(alignment:.top,spacing:12) {
                    VStack(alignment:.leading,spacing:5) {
                        Text("Последнее занятие").font(.headline)
                        Text(client.sessionSummary).foregroundStyle(.secondary)
                    }
                    Spacer()
                    Button("Закрыть") { client.sessionSummary = "" }.buttonStyle(.borderless)
                }.padding(16).background(.regularMaterial,in:RoundedRectangle(cornerRadius:16))
            }
            VStack(alignment:.leading,spacing:14) {
                Label("Твой следующий урок",systemImage:"sparkles").foregroundStyle(accent).font(.headline)
                Text(catalog.value?.current.lesson?.title ?? (catalog.value == nil ? "Загрузка курса" : catalog.value?.profile == nil ? "Выбери профиль" : "Повторение материала")).font(.largeTitle.bold())
                Text(catalog.value?.current.lesson?.goal ?? "Учебный маршрут \(catalog.selectedLevel)").foregroundStyle(.secondary)
                HStack {
                    Button { launch() } label: { Label(catalog.value?.profile == nil ? "Выбрать профиль" : catalog.value?.current.lesson == nil ? "Повторить материал" : (catalog.value?.current.lesson?.completed_steps ?? 0)>0 ? "Продолжить урок" : "Начать урок",systemImage:"play.fill").padding(5) }.buttonStyle(.borderedProminent).controlSize(.large).disabled(catalog.loading || catalog.value == nil)
                    Button { ui.page = .talk } label: { Label("Разговорная практика",systemImage:"bubble.left.and.bubble.right").padding(5) }.buttonStyle(.bordered).controlSize(.large)
                }
            }.frame(maxWidth:.infinity,alignment:.leading).padding(26)
             .background(LinearGradient(colors:[accent.opacity(0.17),Color.blue.opacity(0.06)],startPoint:.topLeading,endPoint:.bottomTrailing),in:RoundedRectangle(cornerRadius:24))
            progressCards
            if client.provider=="deepseek" && !client.shareTranscript {
                Toggle("Разрешить DeepSeek получать текст урока",isOn:$client.shareTranscript)
                Text("Голос обрабатывается локально.").font(.caption).foregroundStyle(.secondary)
            }
        }
    }
    private var progressCards: some View {
        HStack(spacing:12) {
            stat("Уроки",catalog.value.map{"\($0.totals.completed_lessons) / \($0.totals.lessons)"} ?? "—","book")
            stat("Учебные шаги",catalog.value.map{"\($0.totals.completed_steps) / \($0.totals.steps)"} ?? "—","checkmark.circle")
            stat("Представлено слов",catalog.value.map{String($0.vocabulary.count)} ?? "—","text.book.closed")
        }
    }
    private func stat(_ title:String,_ value:String,_ icon:String) -> some View {
        VStack(alignment:.leading,spacing:12) {
            Label(title,systemImage:icon).font(.subheadline).foregroundStyle(accent)
            Text(value).font(.system(size:26,weight:.bold,design:.rounded))
        }.frame(maxWidth:.infinity,alignment:.leading).padding(20)
            .background(.regularMaterial,in:RoundedRectangle(cornerRadius:18))
    }
    private var coursePage: some View {
        VStack(alignment:.leading,spacing:18) {
            heading("Курс английского","\(catalog.selectedLevel) · \(catalog.value?.phases.count ?? 0) этапов · последовательный учебный маршрут")
            Text("Выбор маршрута не подтверждает уровень владения языком.").font(.caption).foregroundStyle(.secondary)
            ForEach(catalog.value?.phases ?? []) { phase in
                VStack(alignment:.leading,spacing:8) {
                    Text(phase.title).font(.title3.bold()).padding(.bottom,5)
                    ForEach(phase.lessons) { lesson in
                        HStack(spacing:12) {
                            Image(systemName:lesson.status=="complete" ? "checkmark.circle.fill" : lesson.status=="current" ? "play.circle.fill" : "lock")
                                .foregroundStyle(lesson.status=="locked" ? Color.secondary : accent)
                            VStack(alignment:.leading,spacing:3) {
                                Text(lesson.title).font(.body.weight(.medium))
                                Text(lesson.goal).font(.caption).foregroundStyle(.secondary)
                            }
                            Spacer()
                            Text("\(lesson.completed_steps)/\(lesson.steps)").font(.caption.monospacedDigit()).foregroundStyle(.secondary)
                            if lesson.status=="current" { Button("Продолжить"){launch()}.buttonStyle(.borderedProminent).disabled(catalog.loading) }
                        }.padding(10)
                        Divider()
                    }
                }.padding(18).background(.regularMaterial,in:RoundedRectangle(cornerRadius:18))
            }
        }
    }
    private var talkPage: some View {
        VStack(alignment:.leading,spacing:18) {
            heading("Разговорная практика",["A1","A2","B1"].contains(catalog.selectedLevel) ? "Свободный разговор и дополнительные слова по пройденным темам." : "Общение без оценок и изменения учебного прогресса.")
            ForEach(catalog.value?.current.topics ?? []) { topic in
                Label(topic.title,systemImage:["a1_lexical_library","a2_lexical_library","b1_lexical_library"].contains(topic.id) ? "text.book.closed" : "bubble.left.and.bubble.right").padding(16)
                    .frame(maxWidth:.infinity,alignment:.leading)
                    .background(.regularMaterial,in:RoundedRectangle(cornerRadius:14))
            }
            if (catalog.value?.current.topics ?? []).isEmpty {
                if catalog.selectedLevel=="A0" {
                    Text("Первые темы откроются после знакомства с приветствиями.").foregroundStyle(.secondary)
                } else if ["A1","A2","B1"].contains(catalog.selectedLevel) {
                    Text("Темы свободного разговора откроются после соответствующих уроков выбранного уровня.").foregroundStyle(.secondary)
                    Button("Перейти к урокам") { ui.page = .course }.buttonStyle(.bordered)
                } else {
                    Text("Для этого уровня пока подготовлены разговоры внутри уроков. Отдельные темы появятся после разработки разговорного режима.").foregroundStyle(.secondary)
                    Button("Перейти к урокам") { ui.page = .course }.buttonStyle(.bordered)
                }
            }
            Button(["A1","A2","B1"].contains(catalog.selectedLevel) ? "Выбрать практику" : "Выбрать тему и поговорить"){launch(true)}.buttonStyle(.borderedProminent).controlSize(.large)
                .disabled(catalog.loading || (catalog.value?.current.topics ?? []).isEmpty)
        }
    }
    private var wordsPage: some View {
        VStack(alignment:.leading,spacing:18) {
            heading("Мой словарь","Слова и выражения, представленные в уроках и дополнительных блоках.")
            HStack {
                Button("Повторять без ИИ") {
                    if let id=catalog.value?.profile {ui.showingReview=true;vocabulary.send("next",profile:id)}
                }.buttonStyle(.borderedProminent).disabled((catalog.value?.vocabulary ?? []).isEmpty)
                Button("Экспорт в Anki") {
                    if let id=catalog.value?.profile {vocabulary.export(profile:id)}
                }.buttonStyle(.bordered).disabled((catalog.value?.vocabulary ?? []).isEmpty)
            }
            TextField("Поиск по словарю",text:$catalog.search).textFieldStyle(.roundedBorder)
            ForEach(catalog.filteredWords) { word in
                HStack {
                    VStack(alignment:.leading,spacing:4) {
                        Text(word.expression).font(.title3.bold())
                        Text(word.translation).foregroundStyle(.secondary)
                    }
                    Spacer()
                    Text("Изучалось").font(.caption).foregroundStyle(accent)
                }.padding(16).background(.regularMaterial,in:RoundedRectangle(cornerRadius:12))
            }
            if catalog.filteredWords.isEmpty { Text("Пока нет слов по этому запросу.").foregroundStyle(.secondary) }
            if let error=vocabulary.error {Text(error).foregroundStyle(.secondary)}
        }.sheet(isPresented:$ui.showingReview) {
            if let id=catalog.value?.profile {TutorReviewSheet(client:vocabulary,profile:id)}
        }
    }
    private var progressPage: some View {
        VStack(alignment:.leading,spacing:18) {
            heading("Прогресс","Фактическое прохождение курса, не подтверждение уровня.")
            progressCards
            if let learning=catalog.value?.learning, catalog.value?.profile != nil {
                VStack(alignment:.leading,spacing:12) {
                    Text("Учебные наблюдения").font(.headline)
                    Text("Введено в основных заданиях: \(learning.introduced_skills) навыков и выражений.")
                        .foregroundStyle(.secondary)
                    if learning.modes.allSatisfy({$0.verified+$0.unverified+$0.needs_review==0}) {
                        Text("После первых практических ответов здесь появятся сведения о самостоятельной работе.")
                            .foregroundStyle(.secondary)
                    }
                    ForEach(learning.modes) { mode in
                        VStack(alignment:.leading,spacing:5) {
                            Text(mode.title).font(.subheadline.bold())
                            Text("Самостоятельно проверено: \(mode.verified) · Без полной проверки: \(mode.unverified)")
                            Text("Требуют повторения: \(mode.needs_review) · Доступно сейчас: \(mode.recovery_due)")
                                .foregroundStyle(.secondary)
                        }.font(.callout)
                    }
                    Text("Один навык может учитываться в нескольких видах работы. Это не оценка владения языком или произношения.")
                        .font(.caption).foregroundStyle(.secondary)
                }.padding(18).background(.regularMaterial,in:RoundedRectangle(cornerRadius:14))
            }
            ForEach(catalog.value?.phases ?? []) { phase in
                VStack(alignment:.leading,spacing:10) {
                    Text(phase.title).font(.headline)
                    ProgressView(value:Double(phase.lessons.reduce(0){$0+$1.completed_steps}),total:Double(max(1,phase.lessons.reduce(0){$0+$1.steps})))
                }.padding(18).background(.regularMaterial,in:RoundedRectangle(cornerRadius:14))
            }
            Label("Оценка произношения пока не откалибрована",systemImage:"info.circle").foregroundStyle(.secondary)
        }
    }
    private var profilesPage: some View {
        VStack(alignment:.leading,spacing:18) {
            heading("Профили","Отдельный прогресс для каждого ученика.")
            if catalog.value?.profile == nil { Text("Выбери или создай профиль, чтобы начать занятие.").foregroundStyle(.secondary) }
            ForEach(catalog.value?.profiles ?? []) { profile in
                HStack(spacing:16) {
                    Image(systemName:"person.crop.circle.fill").font(.system(size:36)).foregroundStyle(accent)
                    VStack(alignment:.leading,spacing:5) {
                        Text(profile.name).font(.headline)
                        Text("Английский · \(profile.study_level)").font(.caption).foregroundStyle(.secondary)
                    }
                    Spacer()
                    if catalog.value?.profile==profile.id {
                        Label("Текущий",systemImage:"checkmark.circle.fill").foregroundStyle(accent)
                        Button("Выйти"){catalog.changeProfile("logout")}
                    } else {Button("Выбрать"){catalog.changeProfile("select",id:profile.id)}}
                    Button { ui.editingProfile=profile;ui.profileName=profile.name } label: { Image(systemName:"pencil") }
                    Button(role:.destructive) { ui.deletingProfile=profile } label: { Image(systemName:"trash") }
                }.padding(16).background(.regularMaterial,in:RoundedRectangle(cornerRadius:16))
            }
            HStack {
                TextField("Имя нового профиля",text:$ui.newProfileName).textFieldStyle(.roundedBorder)
                Picker("Начальный уровень",selection:$ui.newProfileLevel) {
                    ForEach(catalog.value?.available_levels ?? ["A0"],id:\.self) { level in Text(level).tag(level) }
                }.frame(width:180)
                Button("Создать") { catalog.changeProfile("create",name:ui.newProfileName,level:ui.newProfileLevel);ui.newProfileName="";ui.newProfileLevel="A0" }
                    .buttonStyle(.borderedProminent).disabled(ui.newProfileName.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty)
            }
            Text("Испанский пока не подключён к новому учебному маршруту.").font(.caption).foregroundStyle(.secondary)
        }.disabled(catalog.loading)
         .sheet(item:$ui.editingProfile) { profile in
             VStack(alignment:.leading,spacing:16) {
                 Text("Переименовать профиль").font(.title2.bold())
                 TextField("Имя",text:$ui.profileName)
                 HStack {
                     Button("Отмена"){ui.editingProfile=nil}
                     Button("Сохранить"){catalog.changeProfile("rename",id:profile.id,name:ui.profileName);ui.editingProfile=nil}
                         .buttonStyle(.borderedProminent)
                 }
             }.padding(25).frame(width:380)
         }
         .alert("Удалить профиль и его прогресс?",isPresented:Binding(get:{ui.deletingProfile != nil},set:{if !$0 {ui.deletingProfile=nil}})) {
             Button("Удалить",role:.destructive){if let profile=ui.deletingProfile {catalog.changeProfile("delete",id:profile.id)};ui.deletingProfile=nil}
             Button("Отмена",role:.cancel){ui.deletingProfile=nil}
         } message: {Text("Это действие нельзя отменить. Другие профили не затрагиваются.")}
    }
    private var settingsPage: some View {
        VStack(alignment:.leading,spacing:18) {
            heading("Настройки","Модель, голосовое взаимодействие и приватность.")
            GroupBox("Модель") {
                VStack(alignment:.leading,spacing:12) {
                    Picker("LLM",selection:$client.provider) {
                        Text("DeepSeek Flash").tag("deepseek")
                        Text("Gemma 12B · локально").tag("local")
                    }
                    if client.provider=="deepseek" { Toggle("Разрешить передачу текста урока",isOn:$client.shareTranscript) }
                }.padding(10)
            }
            GroupBox("Голос и управление") {
                VStack(alignment:.leading,spacing:12) {
                    Picker("Озвучивание",selection:$client.ttsBackend) {
                        Text("SuperTonic").tag("supertonic")
                        Text("VoxCPM2 · бета").tag("voxcpm2")
                    }.disabled(client.running)
                    if client.ttsBackend == "voxcpm2" {
                        Picker("Голос",selection:$client.voxVoice) {
                            Text("Daniel Friendly").tag("daniel-friendly")
                            Text("Puck").tag("puck")
                        }.disabled(client.running)
                    } else {
                        Picker("Голос SuperTonic",selection:$client.voice) {
                            ForEach(["M1","M2","M3","M4","M5","F1","F2","F3","F4","F5"],id:\.self) { Text($0).tag($0) }
                        }.disabled(client.running)
                    }
                    HStack { Text("Скорость"); Slider(value:$client.speechSpeed,in:0.8...1.3,step:0.05);Text(String(format:"%.2f×",client.speechSpeed)).monospacedDigit() }.disabled(client.running)
                    if client.ttsBackend == "voxcpm2" {
                        Text("При 1× — потоковая речь. При другой скорости звук обрабатывается целиком для сохранения интонации.")
                            .font(.caption).foregroundStyle(.secondary)
                    } else {
                        Picker("Пауза между языками",selection:$client.switchPause) { Text("0 мс").tag(0);Text("50 мс").tag(50);Text("100 мс").tag(100) }
                    }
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
                    Toggle("Показывать текст реплик",isOn:$client.transcriptVisible)
                }.padding(10)
            }
            GroupBox("Телефон") {
                Text("Веб-клиент подключается к этому же Mac через защищённую локальную сеть.").frame(maxWidth:.infinity,alignment:.leading).padding(10)
            }
        }
    }

    private var header: some View {
        HStack(spacing: 16) {
            VStack(alignment: .leading, spacing: 4) {
                Text(client.running ? "Учебная сессия" : ui.page.title).font(.title2.bold())
                Text("English · \(client.running ? client.activeLevel : catalog.selectedLevel)").font(.subheadline).foregroundStyle(.secondary)
            }
            Spacer()
            if !client.running {
                Picker("Уровень",selection:Binding(get:{catalog.selectedLevel},set:{catalog.selectLevel($0)})) {
                    ForEach(catalog.value?.available_levels ?? ["A0"],id:\.self) { level in
                        Text(level).tag(level)
                    }
                }.frame(width:120).disabled(catalog.loading || catalog.value?.profile == nil)
                Picker("Модель",selection: $client.provider) {
                    Text("DeepSeek Flash").tag("deepseek")
                    Text("Gemma 12B").tag("local")
                }.frame(width: 210)
            } else {
                Text(client.activeProvider.hasPrefix("deepseek:") || (client.activeProvider.isEmpty && client.provider == "deepseek")
                     ? "DeepSeek Flash" : "Gemma 12B")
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
                Text(client.phaseHint)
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
                    if client.provider == "deepseek" {
                        Toggle("Разрешить DeepSeek получать текст текущего урока",isOn: $client.shareTranscript)
                        Text("Аудио обрабатывается на Mac. В упражнениях используй вымышленные личные данные.")
                            .font(.caption).foregroundStyle(.secondary).multilineTextAlignment(.center)
                    }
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
                    Button { launch() } label: {
                        Label("Начать / продолжить урок",systemImage:"phone.fill")
                    }.buttonStyle(.borderedProminent).controlSize(.large)
                    Button { launch(true) } label: {
                        Label("Разговорная практика",systemImage:"bubble.left.and.bubble.right")
                    }.buttonStyle(.bordered).controlSize(.large)
                    Text("Без оценок, на уже изученные темы.").font(.caption).foregroundStyle(.secondary)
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
                if client.requestKind != "answer" && client.requestKind != "guided_answer" && client.requestKind != "free_topic" && !client.options.isEmpty {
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
        if client.requestKind == "free_followup" {
            HStack {
                Button("Поговорить") { client.respond("talk") }.buttonStyle(.borderedProminent)
                Button("Закончить урок") { client.respond("stop") }
            }
        } else if client.requestKind == "free_topic" {
            ForEach(Array(client.options.enumerated()),id: \.offset) { _, topic in
                Button(topic) { client.respond("answer",text:topic) }.buttonStyle(.bordered)
            }
            Button("Закончить") { client.respond("stop") }
        } else if client.requestKind == "teaching" {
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
                if client.transferWriting {
                    Text("Твой письменный ответ").font(.caption).foregroundStyle(.secondary)
                    TextEditor(text:$client.draft)
                        .font(.body).frame(minHeight:110,maxHeight:210)
                        .padding(4).overlay(RoundedRectangle(cornerRadius:8).strokeBorder(Color.secondary.opacity(0.25)))
                } else {
                    TextField("Ответ",text:$client.draft).textFieldStyle(.roundedBorder)
                        .onSubmit { client.respond("answer",text:client.draft) }
                }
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
                if client.actions.contains("skip") {
                    Button(client.requestKind == "guided_answer" ? "Продолжить позже" : "Пропустить") { client.respond("skip") }
                }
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
            if client.actions.contains("defer") {
                Text("Мы вернёмся к заданию до следующего урока.")
                    .font(.caption).foregroundStyle(.secondary)
            }
            VStack(alignment: .leading, spacing: 8) {
                if client.actions.contains("retry") {
                    Button("Попробовать ещё раз") { client.respond("retry") }.buttonStyle(.borderedProminent)
                }
                if client.actions.contains("defer") {
                    Button("Отложить до конца урока") { client.respond("defer") }.buttonStyle(.bordered)
                }
                if client.actions.contains("accept_model") {
                    Button("Продолжить после показа") { client.respond("accept_model") }.buttonStyle(.bordered)
                }
                if client.actions.contains("written_rehearsal") {
                    Button("Ответить текстом") { client.respond("written_rehearsal") }.buttonStyle(.bordered)
                }
                Button("Закончить занятие") { client.respond("stop") }
            }
        } else if client.requestKind == "provider_error" {
            Text(client.providerErrorText).font(.caption).foregroundStyle(.secondary)
            HStack {
                Button("Повторить запрос") { client.respond("retry_request") }.buttonStyle(.borderedProminent)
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
            .defaultSize(width: 1240,height: 810)
    }
}
