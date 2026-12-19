import SwiftUI
import Foundation

enum TutorPage:String,CaseIterable,Identifiable {
    case home,course,talk,words,progress,profiles,settings,lesson
    var id:String { rawValue }
    var title:String {
        switch self {
        case .home:return "Главная"
        case .course:return "Уроки"
        case .talk:return "Разговорная практика"
        case .words:return "Словарь"
        case .progress:return "Прогресс"
        case .profiles:return "Профили"
        case .settings:return "Настройки"
        case .lesson:return "Урок"
        }
    }
    var icon:String {
        switch self {
        case .home:return "house"
        case .course:return "book"
        case .talk:return "bubble.left.and.bubble.right"
        case .words:return "text.book.closed"
        case .progress:return "chart.bar"
        case .profiles:return "person.crop.circle"
        case .settings:return "gearshape"
        case .lesson:return "mic"
        }
    }
}
struct TutorLesson:Decodable,Identifiable {
    let id,title,goal,status:String
    let steps,completed_steps:Int
}
struct TutorPhase:Decodable,Identifiable {
    let id,title:String
    let lessons:[TutorLesson]
}
struct TutorWord:Decodable,Identifiable {
    let id,expression,translation,status:String
}
struct TutorTopic:Decodable,Identifiable { let id,title:String }
struct TutorTotals:Decodable { let lessons,completed_lessons,steps,completed_steps,reduced_steps:Int }
struct TutorCurrent:Decodable { let lesson:TutorLesson?; let topics:[TutorTopic]? }
struct TutorProfile:Decodable,Identifiable { let id,name,language,study_level:String }
struct TutorLearningMode:Decodable,Identifiable {
    let id,title:String
    let verified,unverified,needs_review,recovery_due:Int
}
struct TutorLearning:Decodable {
    let introduced_skills:Int
    let modes:[TutorLearningMode]
}
struct TutorDashboard:Decodable {
    let version,level,phase:String
    let available_levels:[String]
    let profile:String?
    let profiles:[TutorProfile]
    let totals:TutorTotals
    let phases:[TutorPhase]
    let current:TutorCurrent
    let vocabulary:[TutorWord]
    let learning:TutorLearning?
}
@MainActor final class TutorCatalog:ObservableObject {
    @Published var value:TutorDashboard?
    @Published var search=""
    @Published var error:String?
    @Published private(set) var loading=false
    var filteredWords:[TutorWord] {
        let words=value?.vocabulary ?? []
        return search.isEmpty ? words : words.filter {
            $0.expression.localizedCaseInsensitiveContains(search) || $0.translation.localizedCaseInsensitiveContains(search)
        }
    }
    // Local view preference, not validated CEFR proficiency.
    var selectedLevel:String { value?.level ?? "A0" }
    func refresh() {
        execute([])
    }
    func selectLevel(_ level:String) {
        guard let id=value?.profile, value?.available_levels.contains(level)==true, level != selectedLevel else {return}
        changeProfile("set_level",id:id,level:level)
    }
    func changeProfile(_ action:String,id:String?=nil,name:String?=nil,level:String?=nil) {
        var args=["--action",action]
        if let id { args += ["--profile-id",id] }
        if let name { args += ["--name",name] }
        if let level { args += ["--level",level] }
        execute(args)
    }
    private func execute(_ args:[String]) {
        guard !loading,CommandLine.arguments.count>=3 else {return}
        loading=true;error=nil
        let root=URL(fileURLWithPath:CommandLine.arguments[1])
        let voice=URL(fileURLWithPath:CommandLine.arguments[2])
        DispatchQueue.global(qos:.userInitiated).async {
            let process=Process(),pipe=Pipe()
            process.executableURL=voice.appendingPathComponent(".venv/bin/python")
            process.arguments=[root.appendingPathComponent("scripts/course_ui.py").path]+args
            process.standardOutput=pipe
            process.standardError=FileHandle.standardError
            do {
                try process.run()
                let data=pipe.fileHandleForReading.readDataToEndOfFile()
                process.waitUntilExit()
                guard process.terminationStatus==0 else {throw CocoaError(.fileReadUnknown)}
                if let payload=try? JSONSerialization.jsonObject(with:data) as? [String:Any],let message=payload["error"] as? String {
                    DispatchQueue.main.async {self.error=message;self.loading=false}
                    return
                }
                let result=try JSONDecoder().decode(TutorDashboard.self,from:data)
                DispatchQueue.main.async {
                    self.value=result;self.loading=false
                }
            } catch {
                DispatchQueue.main.async {self.error="Не удалось загрузить учебную базу.";self.loading=false}
            }
        }
    }
}

// Use Combine's property wrappers rather than the SwiftUI.State macro.
// This also works with Command Line Tools SDKs lacking SwiftUIMacros.
@MainActor final class TutorViewState: ObservableObject {
    @Published var page: TutorPage = .home
    @Published var newProfileName: String = ""
    @Published var newProfileLevel: String = "A0"
    @Published var showingReview: Bool = false
    @Published var editingProfile: TutorProfile? = nil
    @Published var profileName: String = ""
    @Published var deletingProfile: TutorProfile? = nil
}
