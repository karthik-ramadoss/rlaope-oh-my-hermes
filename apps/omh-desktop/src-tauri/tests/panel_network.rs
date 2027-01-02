//! A page in a closed frame asks WebKit to connect ahead to a listener here. It needs the main
//! thread, so this file has its own `main`. It opens no window.
#[cfg(not(target_os = "macos"))]
fn main() {}

#[cfg(target_os = "macos")]
#[path = "../src/webkit.rs"]
mod webkit;

#[cfg(target_os = "macos")]
fn main() {
    // Without the change WebKit connects, so silence below is not a broken test.
    assert!(mac::connects(false), "WebKit no longer connects ahead. Is the change still needed?");
    assert!(!mac::connects(true), "A panel could still reach another computer");
    println!("test a_panel_cannot_connect_ahead ... ok");
}

#[cfg(target_os = "macos")]
mod mac {
    use super::webkit::{close_side_doors, Id};
    use std::{
        ffi::{c_char, c_void, CStr, CString},
        net::TcpListener,
        time::{Duration, Instant},
    };

    #[repr(C)]
    struct Rect(f64, f64, f64, f64);

    #[link(name = "WebKit", kind = "framework")]
    extern "C" {}
    #[link(name = "CoreFoundation", kind = "framework")]
    extern "C" {
        static kCFRunLoopDefaultMode: *const c_void;
        fn CFRunLoopRunInMode(mode: *const c_void, seconds: f64, once: u8) -> i32;
    }
    extern "C" {
        fn objc_getClass(name: *const c_char) -> Id;
        fn sel_registerName(name: *const c_char) -> *const c_void;
        fn objc_msgSend();
    }

    macro_rules! send {
        ($to:expr, $name:literal $(, $value:expr => $kind:ty)*) => {{
            let call: unsafe extern "C" fn(Id, *const c_void $(, $kind)*) -> Id =
                std::mem::transmute(objc_msgSend as unsafe extern "C" fn());
            call($to, sel_registerName($name.as_ptr()) $(, $value)*)
        }};
    }

    unsafe fn text(value: &str) -> Id {
        let value = CString::new(value).unwrap();
        send!(objc_getClass(c"NSString".as_ptr()), c"stringWithUTF8String:", value.as_ptr() => *const c_char)
    }

    fn macos() -> u32 {
        let version = std::process::Command::new("/usr/bin/sw_vers").arg("-productVersion").output().unwrap();
        String::from_utf8(version.stdout).unwrap().split('.').next().unwrap().parse().unwrap()
    }

    /// Whether the listener heard from the page. The view exists before the change, as in the app.
    pub fn connects(closed: bool) -> bool {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        listener.set_nonblocking(true).unwrap();
        let port = listener.local_addr().unwrap().port();
        let page = format!(
            "<meta http-equiv='Content-Security-Policy' content=\"default-src 'none'; script-src 'unsafe-inline'; frame-src 'none'\">\
             <iframe sandbox='allow-scripts' srcdoc=\"<script>const l = document.createElement('link'); l.rel = 'preconnect'; \
             l.href = 'http://127.0.0.1:{port}'; document.head.append(l); parent.postMessage('asked', '*')</script>\"></iframe>\
             <script>addEventListener('message', event => document.title = event.data)</script>"
        );
        // SAFETY: public AppKit and WebKit calls with their documented signatures, on the main thread.
        unsafe {
            send!(objc_getClass(c"NSAutoreleasePool".as_ptr()), c"new");
            let settings = send!(objc_getClass(c"WKWebViewConfiguration".as_ptr()), c"new");
            let store = send!(objc_getClass(c"WKWebsiteDataStore".as_ptr()), c"nonPersistentDataStore");
            send!(settings, c"setWebsiteDataStore:", store => Id);
            let view = send!(send!(objc_getClass(c"WKWebView".as_ptr()), c"alloc"), c"initWithFrame:configuration:",
                Rect(0., 0., 400., 300.) => Rect, settings => Id);
            if closed {
                let mut open = close_side_doors(view);
                // WebKit before macOS 26 looks names up ahead without a setting to stop it. See DESKTOP.md.
                if macos() < 26 {
                    open.retain(|name| *name != "LinkDNSPrefetchEnabled");
                }
                assert_eq!(open, Vec::<&str>::new(), "WebKit renamed a feature");
            }
            let (start, mut loaded, mut asked) = (Instant::now(), None, None);
            loop {
                // A web view without a window can be put to sleep while it starts. Load again then.
                if asked.is_none() && loaded.is_none_or(|at: Instant| at.elapsed() > Duration::from_secs(10)) {
                    loaded = Some(Instant::now());
                    send!(view, c"loadHTMLString:baseURL:", text(&page) => Id, std::ptr::null_mut() => Id);
                }
                CFRunLoopRunInMode(kCFRunLoopDefaultMode, 0.05, 0);
                if listener.accept().is_ok() {
                    return true;
                }
                let title = send!(send!(view, c"title"), c"UTF8String") as *const c_char;
                if !title.is_null() && CStr::from_ptr(title).to_bytes() == b"asked" {
                    asked = asked.or(Some(Instant::now()));
                }
                if asked.is_some_and(|at| at.elapsed() > Duration::from_secs(3)) {
                    return false;
                }
                assert!(start.elapsed() < Duration::from_secs(120), "The page never ran");
            }
        }
    }
}
