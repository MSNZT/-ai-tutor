import SwiftUI
import AppKit
import Foundation

struct TutorReviewCard:Decodable {
    let id,direction,prompt:String
    let answer:String?
    let revealed:Bool
}
struct TutorReviewState:Decodable {
    let due,total_cards:Int?
    let card:TutorReviewCard?
    let message:String
}
@MainActor final class TutorReviewClient:ObservableObject {
    @Published var value:TutorReviewState?
    @Published var error:String?
    @Published var loading=false
    func send(_ action:String,profile:String,card:String?=nil,rating:String?=nil) {
        var args=["--vocab",action,"--profile-id",profile]
        if let card {args += ["--card-id",card]}
        if let rating {args += ["--rating",rating]}
        execute(args) { data in
            self.value=try JSONDecoder().decode(TutorReviewState.self,from:data)
        }
    }
    func export(profile:String) {
        execute(["--vocab","export","--profile-id",profile]) { data in
            struct Export:Decodable {let tsv:String}
            let output=try JSONDecoder().decode(Export.self,from:data)
            let panel=NSSavePanel()
            panel.nameFieldStringValue="ai-tutor-anki.tsv"
            if panel.runModal() == .OK,let url=panel.url {try output.tsv.write(to:url,atomically:true,encoding:.utf8)}
        }
    }
    private func execute(_ args:[String],finish:@escaping (Data)throws->Void) {
        guard !loading,CommandLine.arguments.count>=3 else{return}
        loading=true;error=nil
        let root=URL(fileURLWithPath:CommandLine.arguments[1]),voice=URL(fileURLWithPath:CommandLine.arguments[2])
        DispatchQueue.global(qos:.userInitiated).async {
            let process=Process(),pipe=Pipe()
            process.executableURL=voice.appendingPathComponent(".venv/bin/python")
            process.arguments=[root.appendingPathComponent("scripts/course_ui.py").path]+args
            process.standardOutput=pipe;process.standardError=FileHandle.standardError
            do {
                try process.run()
                let data=pipe.fileHandleForReading.readDataToEndOfFile()
                process.waitUntilExit()
                guard process.terminationStatus==0 else{throw CocoaError(.fileReadUnknown)}
                DispatchQueue.main.async {
                    defer {self.loading=false}
                    do {
                        if let obj=try? JSONSerialization.jsonObject(with:data) as? [String:Any],let msg=obj["error"] as? String {self.error=msg;return}
                        try finish(data)
                    } catch {self.error="Не удалось обработать ответ."}
                }
            }catch{DispatchQueue.main.async{self.error="Не удалось открыть повторение.";self.loading=false}}
        }
    }
}
struct TutorReviewSheet:View {
    @ObservedObject var client:TutorReviewClient
    let profile:String
    @Environment(\.dismiss) var dismiss
    var body:some View {
        VStack(alignment:.leading,spacing:20) {
            HStack {Text("Повторение без ИИ").font(.title2.bold());Spacer();Button("Закрыть"){dismiss()}}
            if client.loading {ProgressView().frame(maxWidth:.infinity)}
            if let msg=client.error {Text(msg).foregroundStyle(.secondary)}
            if let state=client.value {
                if let due=state.due {Text("К повторению: \(due)").font(.caption).foregroundStyle(.secondary)}
                Text(state.message).foregroundStyle(.secondary)
                if let card=state.card {
                    Text(card.prompt).font(.system(size:30,weight:.bold)).frame(maxWidth:.infinity,minHeight:100)
                    if let answer=card.answer {Text(answer).font(.title2).frame(maxWidth:.infinity).padding(18).background(.regularMaterial,in:RoundedRectangle(cornerRadius:12))}
                    if card.revealed {
                        HStack {
                            ForEach(["again","hard","good","easy"],id:\.self) { rating in
                                Button(["again":"Не помню","hard":"Трудно","good":"Помню","easy":"Легко"][rating] ?? rating){client.send("rate",profile:profile,card:card.id,rating:rating)}
                            }
                        }
                    } else {Button("Показать ответ"){client.send("reveal",profile:profile,card:card.id)}.buttonStyle(.borderedProminent)}
                    Button("Отложить"){client.send("skip",profile:profile,card:card.id)}
                }else{Button("Следующая карточка"){client.send("next",profile:profile)}}
            }
        }.padding(28).frame(width:520).frame(minHeight:380).disabled(client.loading)
    }
}
