import AppKit
import Foundation

@MainActor
final class Launcher: NSObject, NSApplicationDelegate {
    private let testing = CommandLine.arguments.contains("--test")
    private let folder = Bundle.main.bundleURL.deletingLastPathComponent()
    private let server = Process()
    private let status = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
    private var ready = false
    private var closing = false
    private var port: Int { testing ? 18685 : 18681 }
    private var home: URL { URL(string: "http://127.0.0.1:\(port)/")! }

    func applicationDidFinishLaunching(_ notification: Notification) {
        status.button?.image = NSImage(systemSymbolName: "music.note.list", accessibilityDescription: "拾谱")
        status.button?.toolTip = "拾谱"
        let menu = NSMenu()
        for (title, action, key) in [("打开拾谱", #selector(show), "o"),
                                      ("打开曲谱文件夹", #selector(reveal), ""),
                                      ("退出拾谱", #selector(quit), "q")] {
            if key == "q" { menu.addItem(.separator()) }
            menu.addItem(withTitle: title, action: action, keyEquivalent: key).target = self
        }
        status.menu = menu
        Task { await boot() }
    }

    private func boot() async {
        let log = folder.appendingPathComponent(".shipu.log")
        do {
            server.executableURL = folder.appendingPathComponent(".venv/bin/python")
            server.arguments = ["-m", "uvicorn", "server:app", "--host", "127.0.0.1",
                                "--port", String(port), "--no-access-log"]
            server.currentDirectoryURL = folder
            FileManager.default.createFile(atPath: log.path, contents: nil)
            server.standardError = try FileHandle(forWritingTo: log)
            try server.run()
        } catch {
            fail("请保留拾谱.app 与项目文件在同一文件夹。\n" + error.localizedDescription)
            return
        }
        for _ in 0..<200 {
            guard server.isRunning else {
                fail("本机服务未能启动，请查看项目中的 .shipu.log。")
                return
            }
            if let (data, _) = try? await URLSession.shared.data(from: home.appendingPathComponent("api/health")),
               let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
               (json["app"] as? String) == "shipu" {
                ready = true
                if testing {
                    try? await Task.sleep(for: .seconds(2))
                    quit()
                } else {
                    show()
                }
                return
            }
            try? await Task.sleep(for: .milliseconds(180))
        }
        fail("本机服务启动超时，请退出后重试。")
    }

    private func fail(_ message: String) {
        if !testing && !closing {
            let alert = NSAlert()
            alert.messageText = "拾谱无法启动"
            alert.informativeText = message
            alert.runModal()
        }
        quit()
    }

    @objc private func show() {
        if ready { NSWorkspace.shared.open(home) }
    }

    @objc private func reveal() {
        let library = folder.appendingPathComponent("library")
        try? FileManager.default.createDirectory(at: library, withIntermediateDirectories: true)
        NSWorkspace.shared.open(library)
    }

    @objc private func quit() {
        NSApp.terminate(nil)
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        show()
        return true
    }

    func applicationWillTerminate(_ notification: Notification) {
        closing = true
        if server.isRunning { server.terminate() }
    }
}

let app = NSApplication.shared
let launcher = Launcher()
app.delegate = launcher
app.setActivationPolicy(.accessory)
app.run()
