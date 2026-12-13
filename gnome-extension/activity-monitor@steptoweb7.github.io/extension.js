// GNOME Shell extension (GNOME 45+ ES modules). EXPERIMENTAL: not yet tested on a real GNOME session.
// Sends the focused application's identity to the Activity Monitor collector every 2 seconds and on every focus change.
import GLib from 'gi://GLib';
import Gio from 'gi://Gio';
import Meta from 'gi://Meta';
import Shell from 'gi://Shell';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

const BUS = 'io.github.steptoweb7.ActivityMonitor.Collector';

export default class ActivityMonitorExtension extends Extension {
    enable() {
        this._seq = 0;
        this._focusId = global.display.connect('notify::focus-window', () => this._send());
        this._timer = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, 2, () => {
            this._send();
            return GLib.SOURCE_CONTINUE;
        });
        this._send();
    }

    disable() {
        if (this._focusId) {
            global.display.disconnect(this._focusId);
            this._focusId = 0;
        }
        if (this._timer) {
            GLib.source_remove(this._timer);
            this._timer = 0;
        }
    }

    _send() {
        const w = global.display.focus_window;
        let wmClass = '';
        let appId = '';
        let normal = false;
        if (w) {
            const app = Shell.WindowTracker.get_default().get_window_app(w);
            appId = app ? (app.get_id() || '').replace(/\.desktop$/, '') : '';
            wmClass = w.get_wm_class() || '';
            normal = w.get_window_type() === Meta.WindowType.NORMAL;
        }
        this._seq += 1;
        // Fire and forget; the collector may not be running (NO_AUTO_START keeps it from being launched from here).
        Gio.DBus.session.call(BUS, '/Collector', BUS, 'Focus',
            new GLib.Variant('(ibssb)', [this._seq, true, wmClass, appId, normal]),
            null, Gio.DBusCallFlags.NO_AUTO_START, -1, null, null);
    }
}
