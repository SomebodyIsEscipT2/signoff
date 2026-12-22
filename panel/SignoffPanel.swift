// The native window for signoff's panel: a borderless, frosted-glass panel that floats on top
// and shows the local panel page. The page draws its own title bar and talks to this window
// through the "signoff" message handler (close, minimize, pin, height).
// Usage: SignoffPanel <url> [title]
import AppKit
import WebKit

let headerHeight: CGFloat = 52
let cornerRadius: CGFloat = 18
let panelWidth: CGFloat = 380

final class KeyPanel: NSPanel {
    override var canBecomeKey: Bool { true }   // so the message bar can take typing
}

/// Drags the window from the page's header, except over its buttons.
final class PanelWebView: WKWebView {
    override func mouseDown(with event: NSEvent) {
        let p = convert(event.locationInWindow, from: nil)
        let fromTop = isFlipped ? p.y : bounds.height - p.y
        let overButtons = p.x < 90 || p.x > bounds.width - 120
        if fromTop <= headerHeight && !overButtons {
            window?.performDrag(with: event)
            return
        }
        super.mouseDown(with: event)
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKScriptMessageHandler {
    var panel: KeyPanel!
    let url: URL
    let title: String

    init(url: URL, title: String) {
        self.url = url
        self.title = title
    }

    func applicationDidFinishLaunching(_ note: Notification) {
        let size = NSSize(width: panelWidth, height: 520)
        let screen = NSScreen.main?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1440, height: 900)
        let origin = NSPoint(x: screen.maxX - size.width - 16, y: screen.maxY - size.height - 16)
        panel = KeyPanel(contentRect: NSRect(origin: origin, size: size),
                         styleMask: [.borderless, .nonactivatingPanel, .fullSizeContentView],
                         backing: .buffered, defer: false)
        panel.title = title
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.hasShadow = true
        panel.level = .floating
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]
        panel.hidesOnDeactivate = false
        panel.isReleasedWhenClosed = false
        panel.setFrameAutosaveName("SignoffAgentPanel")   // remembers where you put it

        // Frosted glass behind the page.
        let glass = NSVisualEffectView(frame: NSRect(origin: .zero, size: size))
        glass.material = .hudWindow
        glass.blendingMode = .behindWindow
        glass.state = .active
        glass.appearance = NSAppearance(named: .darkAqua)
        glass.wantsLayer = true
        glass.layer?.cornerRadius = cornerRadius
        glass.layer?.masksToBounds = true
        glass.autoresizingMask = [.width, .height]

        let config = WKWebViewConfiguration()
        config.userContentController.add(self, name: "signoff")
        let web = PanelWebView(frame: glass.bounds, configuration: config)
        web.autoresizingMask = [.width, .height]
        web.navigationDelegate = self
        web.setValue(false, forKey: "drawsBackground")
        if #available(macOS 12.0, *) { web.underPageBackgroundColor = .clear }
        glass.addSubview(web)
        panel.contentView = glass
        web.load(URLRequest(url: url))

        panel.orderFrontRegardless()
        panel.makeKey()
    }

    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        guard let body = message.body as? [String: Any], let type = body["type"] as? String else { return }
        switch type {
        case "close":
            NSApp.terminate(nil)
        case "minimize":
            panel.miniaturize(nil)
        case "pin":
            let on = (body["value"] as? Bool) ?? true
            panel.level = on ? .floating : .normal
        case "height":
            guard let h = body["value"] as? Double, h > 80 else { return }
            var f = panel.frame
            let newH = min(CGFloat(h), (panel.screen ?? NSScreen.main)?.visibleFrame.height ?? CGFloat(h))
            f.origin.y += f.size.height - newH   // keep the top edge where it is
            f.size = NSSize(width: f.size.width, height: newH)
            panel.setFrame(f, display: true, animate: false)
        default:
            break
        }
    }

    // Links (other than the panel itself) open in the normal browser.
    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        if let target = action.request.url, target.host != url.host || target.port != url.port {
            NSWorkspace.shared.open(target)
            decisionHandler(.cancel)
            return
        }
        decisionHandler(.allow)
    }
}

let args = CommandLine.arguments
guard args.count >= 2, let url = URL(string: args[1]) else {
    FileHandle.standardError.write("usage: SignoffPanel <url> [title]\n".data(using: .utf8)!)
    exit(2)
}
let app = NSApplication.shared
app.setActivationPolicy(.accessory)   // no Dock icon
let delegate = AppDelegate(url: url, title: args.count >= 3 ? args[2] : "Agent")
app.delegate = delegate
app.run()
