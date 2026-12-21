Name:           activity-monitor
Version:        0.3.0
Release:        1%{?dist}
Summary:        Screen time, app usage, energy and productivity monitor for Linux
License:        MIT
URL:            https://github.com/steptoweb7/linux-activity-monitor
Source0:        %{name}-%{version}.tar.gz
BuildArch:      noarch
BuildRequires:  python3
Requires:       python3
Requires:       python3-pyside6
Requires:       systemd
Recommends:     libX11
Recommends:     libXScrnSaver

%description
An open-source activity monitor for Linux. Tracks screen time, app usage,
energy consumption, electricity costs, productivity and system activity in a
clean interface. All data stays on this computer: no telemetry, no accounts,
no network access. Runs as a normal user; no root privileges are needed.

%prep
%autosetup

%build

%install
packaging/stage.sh . %{buildroot} %{_prefix} %{_userunitdir}
python3 -m compileall -q %{buildroot}%{_datadir}/%{name}/activity_monitor || :

%files
%license LICENSE THIRD_PARTY_NOTICES.md
%doc README.md CHANGELOG.md
%{_bindir}/activity-monitor
%{_datadir}/%{name}/
%{_datadir}/applications/activity-monitor.desktop
%{_datadir}/icons/hicolor/*/apps/activity-monitor.png
%{_datadir}/gnome-shell/extensions/activity-monitor@steptoweb7.github.io/
%{_userunitdir}/activity-monitor.service
%{_userunitdir}/activity-monitor-collector.service

%post
cat <<MSG
Activity Monitor installed. Start it from the application menu.
Optional autostart at login (per user):  activity-monitor enable-autostart
MSG

%changelog
* Mon Dec 21 2026 Activity Monitor contributors - 0.3.0-1
- Top 5 browser tabs, hours-and-minutes durations, selection and coverage fixes; see CHANGELOG

* Sun Dec 13 2026 Activity Monitor contributors - 0.2.0-1
- Overview: Current Uptime and Daily/Weekly/Monthly Uptime

* Sun Dec 13 2026 Activity Monitor contributors - 0.1.2-1
- Power chart scale, integrated GPU no longer double counted, app icon fixes

* Sun Dec 13 2026 Activity Monitor contributors - 0.1.1-1
- Per-app power block in app detail view; see CHANGELOG
