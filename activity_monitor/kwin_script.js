// Loaded into KWin (Plasma 6). Sends only app identity + focus changes to the collector over the
// session bus: no titles, no content. Loading the script re-sends the current focus (snapshot).
var SVC = "io.github.steptoweb7.ActivityMonitor.Collector", PATH = "/Collector", IFACE = "io.github.steptoweb7.ActivityMonitor.Collector";
var seq = 0;
function send(w, snapshot) {
    seq += 1;
    callDBus(SVC, PATH, IFACE, "Focus", seq, snapshot ? true : false,
             w ? String(w.resourceClass || "") : "",
             w ? String(w.desktopFileName || "") : "",
             w ? !!w.normalWindow : false);
}
workspace.windowActivated.connect(function (w) { send(w, false); });
send(workspace.activeWindow, true);
