//! Turn off the WebKit features that connect to another computer without asking the
//! page's content policy. They have no public setting, so this is best effort: every
//! step checks that WebKit still has the call, and the caller logs what stayed on.
use std::ffi::{c_char, c_void, CStr};

pub type Id = *mut c_void;
type Selector = *const c_void;

#[link(name = "objc")]
extern "C" {
    fn objc_getClass(name: *const c_char) -> Id;
    fn object_getClass(object: Id) -> Id;
    fn class_respondsToSelector(class: Id, selector: Selector) -> bool;
    fn sel_registerName(name: *const c_char) -> Selector;
    fn objc_msgSend();
}

/// The function to call for a message, or nothing when the object does not know it.
///
/// # Safety
/// `F` must be the message's own signature, with the object and the selector first.
unsafe fn known<F: Copy>(object: Id, name: &CStr) -> Option<(F, Selector)> {
    let selector = sel_registerName(name.as_ptr());
    if object.is_null() || !class_respondsToSelector(object_getClass(object), selector) {
        return None;
    }
    let send = objc_msgSend as unsafe extern "C" fn();
    Some((std::mem::transmute_copy(&send), selector))
}

unsafe fn get(object: Id, name: &CStr) -> Option<Id> {
    let (send, selector) = known::<unsafe extern "C" fn(Id, Selector) -> Id>(object, name)?;
    Some(send(object, selector)).filter(|found| !found.is_null())
}

const CONNECTING: [&str; 3] = [
    "LinkPreconnect",
    "LinkPreconnectEarlyHintsEnabled",
    "LinkDNSPrefetchEnabled",
];

/// Switch the features off for this web view and return the ones that could not be.
///
/// # Safety
/// `view` must be a live `WKWebView`, and this must run on the main thread.
pub unsafe fn close_side_doors(view: Id) -> Vec<&'static str> {
    let mut open = CONNECTING.to_vec();
    let _ = switch_off(view, &mut open);
    open
}

unsafe fn switch_off(view: Id, open: &mut Vec<&'static str>) -> Option<()> {
    let preferences = get(get(view, c"configuration")?, c"preferences")?;
    let (set, set_name) = known::<unsafe extern "C" fn(Id, Selector, bool, Id)>(
        preferences,
        c"_setEnabled:forFeature:",
    )?;
    let (enabled, enabled_name) = known::<unsafe extern "C" fn(Id, Selector, Id) -> bool>(
        preferences,
        c"_isEnabledForFeature:",
    )?;
    let features = get(objc_getClass(c"WKPreferences".as_ptr()), c"_features")?;
    let (count, count_name) =
        known::<unsafe extern "C" fn(Id, Selector) -> usize>(features, c"count")?;
    let (at, at_name) =
        known::<unsafe extern "C" fn(Id, Selector, usize) -> Id>(features, c"objectAtIndex:")?;
    for index in 0..count(features, count_name) {
        let feature = at(features, at_name, index);
        let Some(key) = get(feature, c"key").and_then(|key| get(key, c"UTF8String")) else {
            continue;
        };
        let key = CStr::from_ptr(key as *const c_char);
        let Some(place) = open.iter().position(|name| key.to_bytes() == name.as_bytes()) else {
            continue;
        };
        set(preferences, set_name, false, feature);
        if !enabled(preferences, enabled_name, feature) {
            open.remove(place);
        }
    }
    Some(())
}
