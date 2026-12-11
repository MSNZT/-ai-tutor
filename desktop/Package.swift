// swift-tools-version: 5.9
import PackageDescription
let package = Package(name: "AITutorDesktop", platforms: [.macOS(.v13)], targets: [.executableTarget(name: "AITutorDesktop"), .executableTarget(name: "AITutorCourseBeta")])
