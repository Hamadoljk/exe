import SwiftUI
import WebKit
@main struct CyperApp: App {
    var body: some Scene { WindowGroup { Dashboard().preferredColorScheme(.dark) } }
}
struct Dashboard: UIViewRepresentable {
    func makeCoordinator() -> Bridge { Bridge() }
    func makeUIView(context: Context) -> WKWebView {
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        config.userContentController.addScriptMessageHandler(context.coordinator, contentWorld: .page, name: "railway")
        let web = WKWebView(frame: .zero, configuration: config)
        web.navigationDelegate = context.coordinator
        web.isOpaque = false
        web.backgroundColor = UIColor(red: 0.02, green: 0.04, blue: 0.07, alpha: 1)
        if let url = Bundle.main.url(forResource: "index", withExtension: "html") { web.loadFileURL(url, allowingReadAccessTo: url.deletingLastPathComponent()) }
        return web
    }
    func updateUIView(_ web: WKWebView, context: Context) {}
    static func dismantleUIView(_ web: WKWebView, coordinator: Bridge) {
        web.configuration.userContentController.removeScriptMessageHandler(forName: "railway", contentWorld: .page)
        coordinator.invalidate()
    }
}
final class Bridge: NSObject, WKScriptMessageHandlerWithReply, WKNavigationDelegate, URLSessionTaskDelegate {
    private let origin = URL(string: "https://loishere.up.railway.app")!
    private lazy var session = URLSession(configuration: .ephemeral, delegate: self, delegateQueue: nil)
    func invalidate() { session.invalidateAndCancel() }
    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage, replyHandler: @escaping (Any?, String?) -> Void) {
        guard message.frameInfo.isMainFrame, message.frameInfo.request.url?.isFileURL == true,
              let data = message.body as? [String: Any], let path = data["path"] as? String,
              let method = data["method"] as? String, allowed(path, method),
              let url = URL(string: path, relativeTo: origin)?.absoluteURL, url.host == origin.host else {
            replyHandler(nil, "Invalid request"); return
        }
        var request = URLRequest(url: url, timeoutInterval: 25)
        request.httpMethod = method
        if method == "POST" {
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = try? JSONSerialization.data(withJSONObject: data["body"] as? [String: Any] ?? [:])
        }
        session.dataTask(with: request) { data, response, error in
            DispatchQueue.main.async {
                if error != nil { replyHandler(nil, "Connection unavailable"); return }
                guard let http = response as? HTTPURLResponse else { replyHandler(nil, "Invalid response"); return }
                let result = data.flatMap { try? JSONSerialization.jsonObject(with: $0) } ?? NSNull()
                replyHandler(["status": http.statusCode, "data": result], nil)
            }
        }.resume()
    }
    private func allowed(_ path: String, _ method: String) -> Bool {
        let get = ["^/api/assets$", "^/api/research$", "^/api/validation/[0-9]+$", "^/api/chart/[0-9]+$", "^/api/studio-snapshot/[0-9]+[?]lang=(ar|en)$"]
        let post = ["^/login$", "^/logout$", "^/api/watch/[0-9]+$", "^/api/studio-ai/[0-9]+$"]
        return (method == "GET" ? get : method == "POST" ? post : []).contains { path.range(of: $0, options: .regularExpression) != nil }
    }
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse, newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) { completionHandler(nil) }
    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) { decisionHandler(navigationAction.request.url?.isFileURL == true ? .allow : .cancel) }
}
