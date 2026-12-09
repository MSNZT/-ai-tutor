import SwiftUI
import AppKit

private typealias Object = [String: Any]
private func object(_ value: Any?) -> Object { value as? Object ?? [:] }
private func strings(_ value: Any?) -> [String] { value as? [String] ?? [] }
private func string(_ value: Any?) -> String { value as? String ?? "" }

@MainActor
final class TutorClient: ObservableObject {
    @Published fileprivate var state: Object = [:]
    @Published var busy = true
    @Published var error = ""
    @Published var stream = ""
    @Published var sent = ""
    @Published fileprivate var result: Object = [:]
    // Keep view drafts in the existing StateObject, rather than @State.
    // The macOS 27 SDK implements State as a macro not shipped by some CLT builds.
    @Published var selectedProfile = ""
    @Published var profileName = ""
    @Published var selectedLanguage = "en"
    @Published var selectedLevel = "A0"
    @Published var chatDraft = ""
    @Published var answerDraft = ""
    @Published var openVoice = false
    @Published var confirmVoice = true
    @Published var speechRate: Double = {
        let saved = UserDefaults.standard.object(forKey: "tutor.speechRate") as? Double ?? 1.0
        return saved.isFinite && (0.8...1.3).contains(saved) ? saved : 1.0
    }() {
        didSet { UserDefaults.standard.set(speechRate, forKey: "tutor.speechRate") }
    }
    @Published var voiceDraft = ""
    @Published var voicePhase = "off"
    @Published var voiceStopRequested = false
    private var voiceDriveScheduled = false
    private var process: Process?
    private var writer: FileHandle?
    private var reader: FileHandle?
    private var buffer = Data()

    func start() {
        guard process == nil else { return }
        guard CommandLine.arguments.count > 1 else { error = "Запусти scripts/desktop.sh из проекта."; busy = false; return }
        let root = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
        let p = Process(), input = Pipe(), output = Pipe()
        p.executableURL = root.appendingPathComponent(".venv/bin/python")
        p.arguments = ["-u", "-m", "ai_tutor.desktop"]
        p.currentDirectoryURL = root
        p.standardInput = input; p.standardOutput = output; p.standardError = FileHandle.standardError
        var env = ProcessInfo.processInfo.environment
        env["AI_TUTOR_HOME"] = root.path
        env["AI_TUTOR_GUIDED"] = env["AI_TUTOR_GUIDED"] ?? "1"
        p.environment = env
        writer = input.fileHandleForWriting
        reader = output.fileHandleForReading
        reader?.readabilityHandler = { [weak self] handle in
            let data = handle.availableData
            if data.isEmpty { handle.readabilityHandler = nil; return }
            DispatchQueue.main.async { self?.consume(data) }
        }
        p.terminationHandler = { [weak self] proc in
            let status = proc.terminationStatus
            DispatchQueue.main.async {
                self?.busy = false
                self?.voiceStopRequested = false
                self?.error = "Ядро завершило работу (\(status)). Перезапусти приложение; подробности в терминале."
            }
        }
        do { try p.run(); process = p } catch { self.error = error.localizedDescription; busy = false }
    }

    func stop() {
        reader?.readabilityHandler = nil
        try? writer?.close()
        if process?.isRunning == true { process?.terminate() }
    }

    private func consume(_ data: Data) {
        buffer.append(data)
        while let end = buffer.firstIndex(of: 10) {
            let line = String(decoding: buffer[..<end], as: UTF8.self)
            buffer.removeSubrange(...end)
            guard let marker = line.range(of: "@AI_TUTOR@"),
                  let bytes = String(line[marker.upperBound...]).data(using: .utf8),
                  let message = (try? JSONSerialization.jsonObject(with: bytes)) as? Object else { continue }
            switch string(message["event"]) {
            case "ready", "state":
                state = object(message["data"]); busy = false; stream = ""; sent = ""
                voicePhase = string(voice["phase"])
                voiceDraft = string(voice["draft"])
                if !voiceActive { voiceStopRequested = false }
                scheduleVoice()
            case "profile_opened": state = object(message["data"])
            case "voice_status":
                voicePhase = string(message["phase"])
                state["voice"] = object(message["data"])
            case "text": stream += string(message["text"])
            case "result": result = object(message["data"])
            case "error": error = string(message["message"]); busy = false
            case "board":
                // An event is already validated by Python. The final snapshot is authoritative.
                let event = object(message["data"]), kind = string(event["type"]), payload = object(event["payload"])
                var board = object(state["board"])
                if kind.hasPrefix("show_") {
                    var cards = board["cards"] as? [Object] ?? []
                    cards.append(["type":kind,"id":string(payload["id"]),"payload":payload]); board["cards"] = cards
                } else if kind == "clear_board" { board["cards"] = [Object]() }
                else if kind == "exercise" { board["exercise"] = payload }
                else if kind == "exercise_result" || kind == "exercise_cancelled" { board.removeValue(forKey:"exercise") }
                state["board"] = board
            default: break
            }
        }
    }

    fileprivate func send(_ request: Object) {
        guard !busy, let writer, let process, process.isRunning else { return }
        if voiceActive && !string(request["action"]).hasPrefix("voice_") { return }
        do {
            var payload = request
            let action = string(request["action"])
            if action == "open" || action.hasPrefix("voice_") { payload["speech_rate"] = speechRate }
            var data = try JSONSerialization.data(withJSONObject: payload)
            data.append(10); busy = true; error = ""; stream = ""; sent = ""
            if string(request["action"]) == "chat" { sent = string(request["text"]) }
            if ["exercise", "accept_course_offer", "review", "practice_words", "stop_practice", "mode", "new"].contains(string(request["action"])) { result = [:] }
            try writer.write(contentsOf: data)
        } catch { self.error = error.localizedDescription; busy = false }
    }
    fileprivate var voice: Object { object(state["voice"]) }
    fileprivate var voiceActive: Bool { voice["active"] as? Bool ?? false }
    fileprivate var locked: Bool { busy || voiceActive }
    private func scheduleVoice() {
        guard voiceActive, !voiceDriveScheduled else { return }
        voiceDriveScheduled = true
        DispatchQueue.main.async { [weak self] in
            guard let self else { return }
            self.voiceDriveScheduled = false
            guard self.voiceActive, !self.busy else { return }
            if self.voiceStopRequested { self.send(["action":"voice_stop"]); return }
            guard self.error.isEmpty else { return }
            if self.voicePhase == "ready" { self.send(["action":"voice_listen"]) }
            else if self.voicePhase == "draft", self.voice["auto_send"] as? Bool == true {
                self.send(["action":"voice_submit","automatic":true])
            }
        }
    }
    func stopVoice() {
        voiceStopRequested = true
        if !busy && voiceActive { send(["action":"voice_stop"]) }
    }
    fileprivate var pending: Object { object(object(state["board"])["exercise"]) }
    fileprivate var study: Bool { string(state["mode"]) == "study" }
    fileprivate var paused: Bool { state["paused"] as? Bool ?? false }
    func exerciseAction(_ action: String, _ value: String = "") {
        guard let eid = pending["id"] as? Int, let cid = object(state["board"])["conversation_id"] as? Int else { return }
        send(["action": action, "value":value,"conversation_id":cid,"exercise_id":eid])
    }
}

@MainActor
struct DesktopView: View {
    @StateObject private var client = TutorClient()
    private var profile: Object { object(client.state["profile"]) }
    private var lesson: Object { object(client.state["lesson"]) }
    private var current: Object { object(lesson["current"]) }
    private var board: Object { object(client.state["board"]) }
    private var courseOffer: Object { object(board["course_offer"]) }
    private var cards: [Object] { board["cards"] as? [Object] ?? [] }
    private var practice: Object { object(client.state["practice"]) }
    private var practicing: Bool { string(practice["status"]) == "active" }
    private var available: Bool { client.study && client.pending.isEmpty && !client.locked && !client.paused }
    var body: some View {
        Group {
            if profile.isEmpty { profilePicker }
            else { workspace }
        }
        .frame(minWidth: 1000, minHeight: 650)
        .onAppear { client.start(); NSApp.setActivationPolicy(.regular); NSApp.activate(ignoringOtherApps: true) }
        .onDisappear { client.stop() }
    }

    private var profilePicker: some View {
        VStack(alignment: .leading, spacing: 18) {
            Text("AI Tutor").font(.largeTitle.bold())
            Text("Выбери профиль, чтобы продолжить обучение").foregroundStyle(.secondary)
            let profiles = client.state["profiles"] as? [Object] ?? []
            Picker("Существующий профиль", selection: $client.selectedProfile) {
                Text("Новый профиль").tag("")
                ForEach(Array(profiles.enumerated()), id: \.offset) { _, p in
                    Text("\(string(p["name"])) · \(string(p["target_language"]).uppercased()) \(string(p["level"]))").tag(string(p["name"]))
                }
            }
            if client.selectedProfile.isEmpty {
                TextField("Название профиля", text: $client.profileName)
                Picker("Язык", selection: $client.selectedLanguage) { Text("English").tag("en"); Text("Español").tag("es") }
                Picker("Уровень", selection: $client.selectedLevel) { ForEach(["A0","A1","A2","B1","B2","C1"], id: \.self) { Text($0) } }
            }
            Toggle("Начать голосовое занятие (A0)", isOn: $client.openVoice)
            if client.openVoice { Toggle("Подтверждать расшифровку", isOn: $client.confirmVoice); speechRateControl }
            Button("Открыть профиль") { client.send(["action":"open", "name":client.selectedProfile.isEmpty ? client.profileName : client.selectedProfile, "language":client.selectedLanguage,"level":client.selectedLevel,"voice":client.openVoice,"daily_voice":true,"confirm":client.confirmVoice]) }
                .buttonStyle(.borderedProminent).disabled(client.busy || (client.selectedProfile.isEmpty && client.profileName.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty))
            if client.busy { ProgressView("Загрузка…") }
            if !client.error.isEmpty { Text(client.error).foregroundStyle(.red).textSelection(.enabled) }
        }.frame(width: 440).padding(36)
    }

    private var speechRateControl: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack {
                Text("Темп речи").font(.caption)
                Spacer()
                Text(String(format: "%.2f×", client.speechRate)).font(.caption.monospacedDigit())
                Button("1×") { client.speechRate = 1.0 }.buttonStyle(.borderless)
            }
            Slider(value: $client.speechRate, in: 0.8...1.3, step: 0.05)
            Text("После текущего шага").font(.caption2).foregroundStyle(.secondary)
        }
    }
    private var workspace: some View {
        HStack(spacing: 0) {
            sidebar.frame(width: 230)
            Divider()
            conversation.frame(minWidth: 330, maxWidth: .infinity)
            Divider()
            teachingBoard.frame(minWidth: 360, idealWidth: 460, maxWidth: .infinity)
        }
    }
    private var sidebar: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("AI Tutor").font(.title2.bold())
            Text(string(profile["name"])).font(.headline)
            Text("\(string(profile["target_language"]).uppercased()) · \(string(current["level"] ?? profile["level"]))").foregroundStyle(.secondary)
            Divider()
            Text("Режим").font(.caption).foregroundStyle(.secondary)
            Button("Обучение") { client.send(["action":"mode","mode":"study"]) }.disabled(client.locked || client.study)
            Button("Свободный разговор") { client.send(["action":"mode","mode":"free"]) }.disabled(client.locked || !client.study)
            Divider()
            if client.study {
                Text("Текущий урок").font(.caption).foregroundStyle(.secondary)
                Text(current.isEmpty ? "Курс завершён" : string(current["title"])).font(.headline)
                Text(["intro":"Объяснение","practice":"Практика","check":"Проверка"][string(current["phase"])] ?? "").foregroundStyle(.secondary)
                ProgressView(value: (lesson["percent"] as? Double ?? 0) / 100)
                Text("\(lesson["completed"] as? Int ?? 0) / \(lesson["total"] as? Int ?? 0) тем").font(.caption)
                Button("Задание по уроку") { client.send(["action":"exercise"]) }.disabled(!available)
                let reviews = object(client.state["reviews"])
                Text("К повторению: \(reviews["due"] as? Int ?? 0)").font(.subheadline)
                Button("Повторить слова") { client.send(["action":"review"]) }.disabled(!available || (reviews["due"] as? Int ?? 0) == 0)
                if let error = client.state["reviews_error"] as? String { Text(error).font(.caption).foregroundStyle(.secondary) }
            }
            Divider()
            if client.voiceActive {
                if let activity = ["review":"Повторение", "lesson":"Новый материал и практика", "dialogue":"Разговорная практика"][string(client.voice["activity"])] { Text(activity).font(.subheadline) }
                Text(["loading":"Загрузка голоса…","preparing":"Подготовка материала…","speaking":"Репетитор говорит…","listening":"Слушаю…","thinking":"Проверяю…","routing":"Понимаю реплику…","draft":"Проверь расшифровку","silence":"Речь не распознана","ready":"Готов слушать"][client.voicePhase] ?? "Голосовой урок").font(.caption)
                Button(client.voiceStopRequested ? "Останавливаю…" : "Остановить голос") { client.stopVoice() }.disabled(client.voiceStopRequested)
                if !client.busy && !client.voiceStopRequested {
                    if client.voicePhase == "silence" || client.voicePhase == "ready" {
                        Button("Продолжить слушать") { client.send(["action":"voice_listen"]) }
                    }
                    Button(string(client.voice["stage"]) == "echo" ? "Повторить образец" : "Подсказка") { client.send(["action":"voice_hint"]) }
                    if string(client.voice["stage"]) == "echo" { Button("К проверке понимания") { client.send(["action":"voice_skip_echo"]) } }
                    if string(client.voice["activity"]) == "review" { Button("Отложить повторение") { client.send(["action":"voice_skip_reviews"]) } }
                }
            } else if client.study && (string(current["level"]) == "A0" || (string(current["level"]) == "A1" && (!object(client.state["conversation_practice"]).isEmpty || string(object(client.state["daily"])["phase"]) == "dialogue"))) {
                Toggle("Подтверждать расшифровку",isOn:$client.confirmVoice).disabled(client.busy)
                Button("Голосовое занятие") { client.send(["action":"voice_start","daily_voice":true,"confirm":client.confirmVoice]) }.disabled(client.locked || client.paused)
                if string(current["level"]) == "A0" { Button("Отдельный урок") { client.send(["action":"voice_start","confirm":client.confirmVoice]) }.disabled(client.locked || client.paused) }
            }
            if client.study { speechRateControl }
            Spacer()
            Button(client.paused ? "Продолжить" : "Пауза") { client.send(["action":client.paused ? "resume":"pause"]) }.disabled(client.locked)
            Button("Новая беседа") { client.send(["action":"new"]) }.disabled(client.locked || client.paused)
            Text(client.voiceActive ? "Локальный голосовой режим" : "Локальный текстовый режим").font(.caption).foregroundStyle(.secondary)
        }.padding(16).frame(maxHeight:.infinity,alignment:.topLeading).background(Color.gray.opacity(0.055))
    }
    private var conversation: some View {
        VStack(alignment:.leading,spacing:10) {
            HStack { Text("Разговор").font(.headline); Spacer(); if client.busy { ProgressView().controlSize(.small) } }
            ScrollViewReader { proxy in
                ScrollView {
                    VStack(alignment:.leading,spacing:16) {
                        let history = client.state["history"] as? [Object] ?? []
                        ForEach(Array(history.enumerated()),id:\.offset) { _, message in bubble(string(message["content"]), user:string(message["role"]) == "user") }
                        if !client.sent.isEmpty { bubble(client.sent,user:true) }
                        if !client.stream.isEmpty { bubble(client.stream,user:false) }
                        Color.clear.frame(height:1).id("end")
                    }.frame(maxWidth:.infinity,alignment:.leading)
                }.onChange(of:client.stream) { _ in proxy.scrollTo("end",anchor:.bottom) }
                 .onChange(of:(client.state["history"] as? [Object] ?? []).count) { _ in proxy.scrollTo("end",anchor:.bottom) }
            }
            if !client.error.isEmpty { Text(client.error).font(.callout).foregroundStyle(.red).textSelection(.enabled) }
            if !client.pending.isEmpty && !client.voiceActive { Text("Упражнение открыто. Здесь можно задавать вопросы — они не считаются ответами.").font(.caption).foregroundStyle(.secondary) }
            if client.voiceActive && client.voicePhase == "draft" && !client.busy {
                VStack(alignment:.leading,spacing:6) {
                    Text(string(client.voice["intent"]) == "uncertain" ? "Не удалось различить ответ и вопрос. Проверь расшифровку." : "Распознано (можно исправить)").font(.caption)
                    TextField("Расшифровка",text:$client.voiceDraft)
                    HStack {
                        Button("Ответить") { client.send(["action":"voice_submit","text":client.voiceDraft]) }.buttonStyle(.borderedProminent)
                        Button("Задать вопрос") { client.send(["action":"voice_ask","text":client.voiceDraft]) }
                        Button("Перезаписать") { client.send(["action":"voice_discard"]) }
                    }
                }.disabled(client.voiceStopRequested)
            }
            HStack {
                TextField("Напиши репетитору…",text:$client.chatDraft).onSubmit(sendChat)
                Button("Отправить",action:sendChat).buttonStyle(.borderedProminent).disabled(client.busy || client.paused || client.chatDraft.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty)
            }.disabled(client.locked || client.paused)
        }.padding(16)
    }
    private func sendChat() {
        guard !client.locked, !client.paused, !client.chatDraft.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty else { return }
        client.send(["action":"chat","text":client.chatDraft]); client.chatDraft = ""
    }
    private func bubble(_ value:String,user:Bool) -> some View {
        VStack(alignment:.leading,spacing:4) {
            Text(user ? "Ты" : "Репетитор").font(.caption.bold()).foregroundStyle(.secondary)
            Text((try? AttributedString(markdown: value, options: .init(interpretedSyntax: .inlineOnlyPreservingWhitespace))) ?? AttributedString(value)).textSelection(.enabled)
        }.padding(10).frame(maxWidth:.infinity,alignment:.leading).background(user ? Color.accentColor.opacity(0.10) : Color.gray.opacity(0.07),in:RoundedRectangle(cornerRadius:10))
    }
    private var teachingBoard: some View {
        VStack(alignment:.leading,spacing:10) {
            HStack { Text("Учебная доска").font(.headline); Spacer(); Button("Очистить заметки") { client.send(["action":"clear_board"]) }.disabled(client.locked || cards.isEmpty) }
            ScrollView {
                VStack(alignment:.leading,spacing:12) {
                    if !practice.isEmpty { practiceStatus }
                    if !client.result.isEmpty && !client.voiceActive {
                        VStack(alignment:.leading,spacing:6) {
                            Text(client.result["hint"] != nil ? "Подсказка" : "Результат предыдущего ответа").font(.caption.bold()).foregroundStyle(.secondary)
                            Text(string(client.result["feedback"] ?? client.result["hint"])).textSelection(.enabled)
                            let refs = strings(client.result["reference_answers"])
                            if !refs.isEmpty { Text("Возможные ответы: " + refs.joined(separator:", ")).font(.caption).foregroundStyle(.secondary) }
                        }.padding(12).frame(maxWidth:.infinity,alignment:.leading).background(Color.gray.opacity(0.09),in:RoundedRectangle(cornerRadius:10))
                    }
                    if !courseOffer.isEmpty && client.pending.isEmpty && client.study {
                        VStack(alignment:.leading,spacing:8) {
                            Text("Предложение репетитора").font(.caption.bold()).foregroundStyle(.secondary)
                            Text("Задание по уроку: " + string(courseOffer["title"])).font(.headline)
                            Text("Можно продолжить разговор без выполнения задания.").font(.caption).foregroundStyle(.secondary)
                            HStack {
                                Button("Начать задание") { courseOfferAction("accept_course_offer") }.buttonStyle(.borderedProminent)
                                Button("Не сейчас") { courseOfferAction("dismiss_course_offer") }
                            }
                        }.padding(12).frame(maxWidth:.infinity,alignment:.leading).background(Color.gray.opacity(0.08),in:RoundedRectangle(cornerRadius:10)).disabled(!available)
                    }
                    if client.voiceActive && string(client.voice["stage"]) == "echo" {
                        Text("Послушай и повтори").font(.caption).foregroundStyle(.secondary)
                        Text(string(client.voice["sample"])).font(.title2.bold()).textSelection(.enabled)
                    } else if !client.pending.isEmpty && !(client.voiceActive && string(client.voice["stage"]) == "teaching") { exerciseCard }
                    if cards.isEmpty && client.pending.isEmpty && courseOffer.isEmpty { Text("Здесь появятся правила, таблицы и упражнения.").foregroundStyle(.secondary) }
                    ForEach(Array(cards.reversed().enumerated()),id:\.offset) { _, card in
                        if !practicing || string(card["id"]) != string(practice["card_id"]) { boardCard(card) }
                    }
                }.frame(maxWidth:.infinity,alignment:.leading)
            }
        }.padding(16)
    }
    private func courseOfferAction(_ action: String) {
        guard let cid = courseOffer["conversation_id"] as? Int, let turn = courseOffer["turn_index"] as? Int else { return }
        client.send(["action":action,"conversation_id":cid,"turn_index":turn])
    }
    private var practiceStatus: some View {
        let completed = practice["completed"] as? Int ?? 0
        let total = practice["total"] as? Int ?? 0
        let status = string(practice["status"])
        return VStack(alignment:.leading,spacing:6) {
            Text(status == "finished" ? "Тренировка завершена" : status == "stopped" ? "Тренировка остановлена" : status == "interrupted" ? "Тренировка прервана" : "Практика слов").font(.headline)
            if total > 0 { ProgressView(value:Double(completed),total:Double(total)) }
            Text("Выполнено: \(completed) из \(total) · Верно: \(practice["correct"] as? Int ?? 0) · Ошибок: \(practice["incorrect"] as? Int ?? 0) · Пропущено: \(practice["skipped"] as? Int ?? 0)").font(.caption)
            if practicing { Text("Список слов скрыт до конца тренировки.").font(.caption).foregroundStyle(.secondary) }
            if practicing && !client.pending.isEmpty { Button("Завершить тренировку") { client.exerciseAction("stop_practice") }.disabled(client.locked || client.paused) }
            if let excluded = practice["excluded"] as? Int, excluded > 0 { Text("Исключено неоднозначных или повторных записей: \(excluded)").font(.caption).foregroundStyle(.secondary) }
        }.padding(12).frame(maxWidth:.infinity,alignment:.leading).background(Color.gray.opacity(0.08),in:RoundedRectangle(cornerRadius:10))
    }
    private var exerciseCard: some View {
        let task = client.pending, kind = string(task["kind"])
        return VStack(alignment:.leading,spacing:10) {
            Text(practicing ? "Слово \((practice["completed"] as? Int ?? 0)+1) из \(practice["total"] as? Int ?? 0)" : task["practice_only"] as? Bool == true ? "Тренировка слов" : "Упражнение").font(.caption.bold()).foregroundStyle(.secondary)
            Text(string(task["prompt"])).font(.headline).textSelection(.enabled)
            let items = strings(task["items"]), options = strings(task["options"])
            ForEach(Array(items.enumerated()),id:\.offset) { i,item in Text("\(i+1). \(item)") }
            if kind == "choice" {
                ForEach(Array(options.enumerated()),id:\.offset) { i,option in
                    Button { client.exerciseAction("answer",String(i+1)) } label: { Text(client.voiceActive ? "\(i+1). \(option)" : option).frame(maxWidth:.infinity,alignment:.leading) }.buttonStyle(.bordered)
                }
            } else {
                ForEach(Array(options.enumerated()),id:\.offset) { i,option in Text("\(kind == "match" ? String(UnicodeScalar(65+i)!) : String(i+1)). \(option)") }
                TextField(kind == "match" ? "Например: 1=B, 2=A" : "Ответ на задание",text:$client.answerDraft).onSubmit(submitAnswer)
                Button("Проверить",action:submitAnswer).buttonStyle(.borderedProminent).disabled(client.answerDraft.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty)
            }
            HStack { Button("Подсказка") { client.exerciseAction("hint") }; Button("Пропустить") { client.exerciseAction("cancel") } }
        }.padding(14).frame(maxWidth:.infinity,alignment:.leading).background(Color.accentColor.opacity(0.08),in:RoundedRectangle(cornerRadius:10)).disabled(client.locked || client.paused)
         .onChange(of:task["id"] as? Int) { _ in client.answerDraft = "" }
    }
    private func submitAnswer() {
        guard !client.busy, !client.paused, !client.answerDraft.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty else { return }
        client.exerciseAction("answer",client.answerDraft); client.answerDraft = ""
    }
    private func boardCard(_ card:Object) -> some View {
        let payload = object(card["payload"]), kind = string(card["type"])
        return VStack(alignment:.leading,spacing:8) {
            if let title = payload["title"] as? String { Text(title).font(.headline) }
            ForEach(["text","rule","front","back","original","corrected","explanation","past","present","future","example","ipa","note"],id:\.self) { key in
                if let value = payload[key] as? String { Text(value).textSelection(.enabled) }
            }
            ForEach(Array(strings(payload["examples"]).enumerated()),id:\.offset) { _, value in Text("• " + value).textSelection(.enabled) }
            let rows = payload["rows"] as? [[String]] ?? payload["entries"] as? [[String]] ?? payload["lines"] as? [[String]] ?? []
            let headers = strings(payload["headers"])
            if !rows.isEmpty {
                Grid(alignment:.leading,horizontalSpacing:12,verticalSpacing:8) {
                    if !headers.isEmpty { GridRow { ForEach(Array(headers.enumerated()),id:\.offset) { _,value in Text(value).font(.caption.bold()) } }; Divider() }
                    ForEach(Array(rows.enumerated()),id:\.offset) { _,row in GridRow { ForEach(Array(row.enumerated()),id:\.offset) { _,cell in Text(cell).textSelection(.enabled).frame(maxWidth:.infinity,alignment:.leading) } } }
                }
            }
            if kind == "show_vocabulary" {
                Button("Практиковать эти слова") { client.send(["action":"practice_words","card_id":string(card["id"])]) }.buttonStyle(.bordered).disabled(!available)
            }
        }.padding(12).frame(maxWidth:.infinity,alignment:.leading).background(Color.gray.opacity(0.08),in:RoundedRectangle(cornerRadius:10))
    }
}

@main
@MainActor
struct AITutorDesktop: App {
    var body: some Scene { Window("AI Tutor", id: "main") { DesktopView() }.defaultSize(width:1200,height:760) }
}
