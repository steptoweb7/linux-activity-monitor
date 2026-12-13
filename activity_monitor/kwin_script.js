// Loaded into KWin (Plasma 6). Sends app identity + focus changes to the collector over the session bus.
// The window title is sent ONLY for browsers (it is the active tab's title) and is stored by the collector
// only when the user turned on 'Browser tabs'. Loading the script re-sends the current focus (snapshot).
var SVC = "io.github.steptoweb7.ActivityMonitor.Collector", PATH = "/Collector", IFACE = "io.github.steptoweb7.ActivityMonitor.Collector";
var seq = 0;
function send(w, snapshot) {
    seq += 1;
    callDBus(SVC, PATH, IFACE, "Focus", seq, snapshot ? true : false,
             w ? String(w.resourceClass || "") : "",
             w ? String(w.desktopFileName || "") : "",
             w ? !!w.normalWindow : false);
}
var BROWSER = /brave|chrom|firefox|vivaldi|opera|msedge|microsoft-edge|librewolf|zen|floorp|waterfox|epiphany|falkon/i;  // keep in sync with tabs.py
var watched = null;
function isBrowser(w) { return !!w && BROWSER.test(String(w.resourceClass || "") + " " + String(w.desktopFileName || "")); }
function sendTitle(w, snapshot) {
    if (!isBrowser(w)) { return; }
    seq += 1;
    callDBus(SVC, PATH, IFACE, "FocusTitle", seq, snapshot ? true : false, String(w.caption || ""));
}
function onCaption() { sendTitle(watched, false); }
function watch(w) {
    if (watched) { try { watched.captionChanged.disconnect(onCaption); } catch (e) {} }
    watched = w;
    if (w) { w.captionChanged.connect(onCaption); }
}
workspace.windowActivated.connect(function (w) { watch(w); send(w, false); sendTitle(w, false); });
watch(workspace.activeWindow);
send(workspace.activeWindow, true);
sendTitle(workspace.activeWindow, true);
