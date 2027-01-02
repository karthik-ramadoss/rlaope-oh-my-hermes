//! Serve the panel of a mod the person has allowed. The page is kept in memory
//! and answers on a scheme of its own. Its policy allows no address, file, storage
//! or Desktop command.
//!
//! This is not a wall against a hostile mod. It blocks the known ways to send data
//! out, and a web engine has more of them than a content policy covers: an early
//! connection is enough to carry a word in its host name. macOS switches those off
//! below. WebView2 and WebKitGTK have no such step. So the app tells the person
//! that a panel's code could still send what it reads, and to trust the author.
//!
//! The mod runs one frame further in. Its own frame may then show no other
//! address, and the window's policy never has to allow a mod anywhere else.
use std::{
    collections::HashMap,
    sync::{Mutex, PoisonError},
};
use tauri::{
    http::{header, Response, StatusCode},
    State, Url, Webview, Wry,
};

pub const SCHEME: &str = "omh-mod";
const MAX_PAGE: usize = 512 * 1024;
const POLICY: &str = "sandbox allow-scripts; default-src 'none'; script-src 'unsafe-inline'; \
    style-src 'unsafe-inline'; img-src data:; font-src data:; connect-src 'none'; frame-src 'none'; \
    child-src 'none'; worker-src 'none'; object-src 'none'; form-action 'none'; base-uri 'none'";

/// A content policy does not cover peer connections, and a page
/// inside the mod's page would get them back. Take them out of every frame that
/// is not a web address, before its first script.
pub const INIT: &str = r#"if (!/^(https?|tauri):$/.test(location.protocol))
  for (const name of ["RTCPeerConnection", "webkitRTCPeerConnection", "RTCDataChannel", "RTCIceTransport", "WebTransport"])
    try { delete window[name]; if (name in window) Object.defineProperty(window, name, { value: undefined }) } catch {}"#;

/// Connecting ahead asks no content policy. Turn it off in a window that may show a panel.
pub fn close_side_doors(view: &Webview<Wry>) {
    #[cfg(target_os = "macos")]
    {
        let asked = view.with_webview(|platform| {
            // SAFETY: Tauri hands over its live WKWebView on the main thread.
            let open = unsafe { crate::webkit::close_side_doors(platform.inner()) };
            if !open.is_empty() {
                eprintln!("omh-desktop: WebKit kept {} on. A mod's panel could use it to connect.", open.join(", "));
            }
        });
        if asked.is_err() {
            eprintln!("omh-desktop: WebKit features for mod panels were not changed.");
        }
    }
    #[cfg(not(target_os = "macos"))]
    let _ = view;
}

/// The one page each app window may show, under an address nobody can guess.
#[derive(Default)]
pub struct Panels(Mutex<HashMap<String, (String, String)>>);

impl Panels {
    fn set(&self, window: &str, token: String, page: String) {
        let mut panels = self.0.lock().unwrap_or_else(PoisonError::into_inner);
        panels.insert(window.into(), (token, page));
    }

    pub fn forget(&self, window: &str) {
        let mut panels = self.0.lock().unwrap_or_else(PoisonError::into_inner);
        panels.remove(window);
    }

    pub fn respond(&self, window: &str, path: &str) -> Response<Vec<u8>> {
        let panels = self.0.lock().unwrap_or_else(PoisonError::into_inner);
        let page = panels
            .get(window)
            .filter(|(token, _)| path.strip_prefix('/') == Some(token))
            .map(|(_, page)| frame(page));
        let status = if page.is_some() {
            StatusCode::OK
        } else {
            StatusCode::NOT_FOUND
        };
        Response::builder()
            .status(status)
            .header(header::CONTENT_TYPE, "text/html; charset=utf-8")
            .header(header::CONTENT_SECURITY_POLICY, POLICY)
            .header(header::CACHE_CONTROL, "no-store")
            .header(header::REFERRER_POLICY, "no-referrer")
            .header(header::X_CONTENT_TYPE_OPTIONS, "nosniff")
            .header(header::X_DNS_PREFETCH_CONTROL, "off")
            .body(page.unwrap_or_default().into_bytes())
            .expect("fixed headers are valid")
    }
}

fn frame(page: &str) -> String {
    let page = page.replace('&', "&amp;").replace('"', "&quot;");
    format!(
        "<!doctype html><meta charset=\"utf-8\"><style>html,body{{margin:0;height:100%;overflow:hidden}}\
         iframe{{display:block;border:0;width:100%;height:100%}}</style>\
         <iframe sandbox=\"allow-scripts\" srcdoc=\"{page}\"></iframe>"
    )
}

fn address(token: &str) -> String {
    if cfg!(any(windows, target_os = "android")) {
        format!("http://{SCHEME}.localhost/{token}")
    } else {
        format!("{SCHEME}://localhost/{token}")
    }
}

/// Where a frame of an app window may go for a mod: its panel and the page inside it.
pub fn panel_navigation(url: &Url) -> bool {
    let plain = url.port().is_none() && url.username().is_empty() && url.password().is_none();
    url.as_str() == "about:srcdoc"
        || plain
            && (url.scheme() == SCHEME && url.host_str() == Some("localhost")
                || cfg!(windows)
                    && url.scheme() == "http"
                    && url.host_str() == Some("omh-mod.localhost"))
}

// The main_only handler admits app windows only.
#[tauri::command]
pub fn desktop_mod_panel(
    webview: Webview<Wry>,
    panels: State<'_, Panels>,
    html: Option<String>,
) -> Result<String, String> {
    let Some(html) = html else {
        panels.forget(webview.label());
        return Ok(String::new());
    };
    if html.len() > MAX_PAGE {
        return Err("This mod's panel is too large.".into());
    }
    let token = crate::media_stream::generate_token()
        .map_err(|_| "Could not open this mod's panel.".to_string())?;
    let url = address(&token);
    panels.set(webview.label(), token, html);
    Ok(url)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::Value;

    #[test]
    fn a_panel_answers_only_its_own_window_and_address() {
        let panels = Panels::default();
        panels.set(
            "main",
            "abc".into(),
            "<p title=\"a&amp;b\">hi</p>\"></iframe><script>".into(),
        );
        let found = panels.respond("main", "/abc");
        assert_eq!(found.status(), StatusCode::OK);
        let body = String::from_utf8(found.body().clone()).unwrap();
        assert!(body.contains(
            "srcdoc=\"<p title=&quot;a&amp;amp;b&quot;>hi</p>&quot;></iframe><script>\"></iframe>"
        ));
        assert_eq!(
            body.matches('"').count(),
            6,
            "the page cannot leave its attribute"
        );
        for (window, path) in [
            ("omh-win-1", "/abc"),
            ("main", "/"),
            ("main", "/abcd"),
            ("main", "abc"),
        ] {
            let missing = panels.respond(window, path);
            assert_eq!(missing.status(), StatusCode::NOT_FOUND);
            assert!(missing.body().is_empty());
            assert!(missing
                .headers()
                .contains_key(header::CONTENT_SECURITY_POLICY));
        }
        panels.set("main", "next".into(), "new".into());
        assert_eq!(
            panels.respond("main", "/abc").status(),
            StatusCode::NOT_FOUND
        );
        panels.forget("main");
        assert_eq!(
            panels.respond("main", "/next").status(),
            StatusCode::NOT_FOUND
        );
    }

    #[test]
    fn a_panel_gets_scripts_and_styles_of_its_own_and_nothing_else() {
        let reply = Panels::default().respond("main", "/");
        let policy = reply.headers()[header::CONTENT_SECURITY_POLICY]
            .to_str()
            .unwrap();
        let rules: HashMap<_, _> = policy
            .split("; ")
            .map(|rule| rule.split_once(' ').unwrap())
            .collect();
        assert_eq!(rules["sandbox"], "allow-scripts");
        assert_eq!(rules["script-src"], "'unsafe-inline'");
        assert_eq!(rules["style-src"], "'unsafe-inline'");
        assert_eq!((rules["img-src"], rules["font-src"]), ("data:", "data:"));
        for closed in [
            "default-src",
            "connect-src",
            "frame-src",
            "child-src",
            "worker-src",
            "object-src",
            "form-action",
            "base-uri",
        ] {
            assert_eq!(rules[closed], "'none'", "{closed}");
        }
        assert_eq!(rules.len(), 13);
    }

    #[test]
    fn mods_loosen_only_the_frame_rule_of_the_window() {
        let config: Value = serde_json::from_str(include_str!("../tauri.conf.json")).unwrap();
        assert_eq!(
            config["app"]["security"]["csp"],
            "default-src 'self'; connect-src ipc: http://ipc.localhost; img-src 'self' data:; \
             media-src 'self' http://127.0.0.1:* blob:; style-src 'self' 'unsafe-inline'; \
             script-src 'self'; object-src 'none'; \
             frame-src http://127.0.0.1:* omh-mod: http://omh-mod.localhost; \
             frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
        );
    }

    #[test]
    fn a_frame_may_only_open_a_panel() {
        for url in ["about:srcdoc", "omh-mod://localhost/abc"] {
            let url = Url::parse(url).unwrap();
            assert!(panel_navigation(&url), "{url}");
            // The rule every app window uses, also the ones opened later.
            assert!(crate::links::app_navigation(&Default::default(), &url), "{url}");
        }
        for url in [
            "about:blank",
            "about:srcdoc#x",
            "omh-mod://elsewhere/abc",
            "omh-mod://localhost:1/abc",
            "omh-mod://a@localhost/abc",
            "http://127.0.0.1:8080/",
            "https://example.org/",
            "data:text/html,x",
            "javascript:1",
            "file:///etc/hosts",
        ] {
            assert!(!panel_navigation(&Url::parse(url).unwrap()), "{url}");
        }
        assert!(panel_navigation(&Url::parse(&address("abc")).unwrap()));
    }
}
