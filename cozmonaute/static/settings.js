"use strict";
(() => {
    const $ = (id) => document.getElementById(id);
    const input = (id) => $(id);
    const button = (id) => $(id);
    let saved = null, status = { phase: 'disconnected' }, saving = false, dirty = false, listing = false;
    let timer;
    const tabs = [...document.querySelectorAll('[role=tab][data-settings-tab]')];
    let selectedTab = 'connection';
    function openTab(name = selectedTab, focus = false) {
        if (!tabs.some(tab => tab.dataset.settingsTab === name)) {
            name = tabs.some(tab => tab.dataset.settingsTab === selectedTab) ? selectedTab : 'connection';
        }
        selectedTab = name;
        for (const tab of tabs) {
            const selected = tab.dataset.settingsTab === name;
            tab.setAttribute('aria-selected', String(selected));
            tab.tabIndex = selected ? 0 : -1;
            if (selected && focus)
                tab.focus();
        }
        document.querySelectorAll('[data-settings-panel]').forEach(panel => {
            panel.hidden = panel.dataset.settingsPanel !== name;
        });
        if (window.location.pathname === '/settings') {
            window.history.replaceState({ view: 'settings' }, '', '/settings#' + name);
        }
    }
    tabs.forEach(tab => {
        tab.onclick = () => openTab(tab.dataset.settingsTab);
        tab.onkeydown = event => {
            const index = tabs.indexOf(tab);
            const target = { ArrowRight: (index + 1) % tabs.length, ArrowLeft: (index + tabs.length - 1) % tabs.length,
                Home: 0, End: tabs.length - 1 }[event.key];
            if (target === undefined)
                return;
            event.preventDefault();
            openTab(tabs[target].dataset.settingsTab, true);
        };
    });
    openTab(window.location.hash.slice(1));
    async function api(path, data) {
        const response = await fetch(path, data === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) });
        const result = await response.json();
        if (!response.ok)
            throw new Error(result.error || t("Could not update settings."));
        return result;
    }
    const resourceForm = $('resource-form');
    const resourceStatus = $('resource-status');
    const removeResources = button('resource-remove');
    const installResources = button('resource-install');
    function showResources(state) {
        resourceForm.hidden = state.manual;
        $('resource-help').hidden = state.manual;
        removeResources.hidden = !state.installed;
        i18nText($('resource-state'), () => {
            const details = () => !state.counts ? '' : ' ' + t('Version {version} · {date} · {animations} animation files · {sounds} sound files', {
                version: state.version ?? '—', date: new Date(state.date).toLocaleDateString(),
                animations: state.counts.animations, sounds: state.counts.wem_files
            });
            const folder = state.path ? ' ' + t('Folder: {path}', { path: state.path }) : '';
            const notice = state.notice ? ' ' + state.notice : '';
            if (state.prepared)
                return t("Resources prepared from the command line are in use. Manage them with cozmonaute-resources.") + details() + folder + notice;
            if (state.manual)
                return t('This folder contains manual files. Choose an empty folder to install resources.') + folder + notice;
            if (!state.installed)
                return t('Original resources are not installed.') + folder + notice;
            const label = state.verified ? t('Verified resources installed.') : t('Unverified resources installed.');
            return label + details() + folder + notice;
        });
    }
    function uploadResources() {
        return new Promise((resolve, reject) => {
            const request = new XMLHttpRequest();
            request.open('POST', '/api/resources/install' + (input('resource-unverified').checked ? '?unverified=1' : ''));
            request.responseType = 'json';
            request.upload.onprogress = event => {
                if (event.lengthComputable)
                    i18nText(resourceStatus, () => t('Uploading… {percent}%', { percent: Math.floor(100 * event.loaded / event.total) }));
            };
            request.upload.onload = () => i18nText(resourceStatus, () => t('Checking and preparing resources…'));
            request.onerror = request.onabort = () => reject(new Error(t('Resource upload interrupted.')));
            request.onload = () => request.status === 200 && request.response
                ? resolve(request.response) : reject(new Error(request.response?.error || t('Resource upload interrupted.')));
            request.send(new FormData(resourceForm));
        });
    }
    async function changeResources(remove) {
        if (remove && !confirm(t('Delete the installed original resources from this computer?')))
            return;
        if (!remove && !removeResources.hidden && !confirm(t('Replace all files in the installed resources folder?')))
            return;
        installResources.disabled = removeResources.disabled = true;
        i18nText(resourceStatus, () => remove ? t('Removing resources…') : t('Uploading resources…'));
        try {
            showResources(await (remove ? api('/api/resources/remove', {}) : uploadResources()));
            resourceForm.reset();
            i18nText(resourceStatus, () => remove ? t('Resources removed.') : t('Resources ready.'));
            await loadCatalog();
        }
        catch (error) {
            i18nText(resourceStatus, () => error.message);
        }
        finally {
            if (!remove)
                input('resource-unverified').checked = false;
            installResources.disabled = removeResources.disabled = false;
        }
    }
    resourceForm.onsubmit = event => { event.preventDefault(); return changeResources(false); };
    removeResources.onclick = () => changeResources(true);
    api('/api/resources').then(showResources).catch(error => { resourceStatus.textContent = error.message; });
    function controls() {
        const busy = saving || saved?.wifi.state === 'connecting';
        button('connection-save').disabled = !saved || busy;
        button('wifi-refresh').disabled = busy || listing;
        document.querySelectorAll('#connection-config-form input').forEach(field => { field.disabled = busy; });
        const connected = ['connected', 'connecting', 'disconnecting'].includes(status.phase);
        button('wifi-connect').disabled = busy || !saved?.wifi.available || !saved.wifi_ssid || !saved.has_wifi_password || dirty || connected;
        i18nText(button('wifi-connect'), () => saved?.wifi.state === 'connecting' ? t("Connecting to Wi-Fi…") : t("Connect to Wi-Fi"));
        $('connection-config-form').setAttribute('aria-busy', String(saving));
        i18nText($('wifi-status'), () => (saved?.wifi.state === 'connecting' ? saved.wifi.message
            : connected ? t("Disconnect {p0} before changing Wi-Fi networks.", { p0: robotName() })
                : dirty ? t("Save changes before connecting to Wi-Fi.")
                    : !saved?.wifi.available ? t("Connecting to Wi-Fi from this page requires NetworkManager (nmcli). You can save the settings and join the network from this computer's settings.")
                        : saved.wifi.message || (!saved.wifi_ssid || !saved.has_wifi_password ? t("Save the network name and password to enable Wi-Fi connection.") : '')) ?? '');
    }
    function render(result, fill = false) {
        saved = result;
        if (fill) {
            input('ip').value = result.robot_ip;
            input('wifi-ssid').value = result.wifi_ssid;
            input('wifi-password').value = '';
            i18nAttribute(input('wifi-password'), 'placeholder', () => result.has_wifi_password ? t("Saved password") : t("Password displayed by {p0}", { p0: robotName() }));
            input('wifi-clear-password').checked = false;
            dirty = false;
            if (result.error)
                $('connection-config-status').textContent = result.error;
        }
        controls();
        if (result.wifi.state === 'connecting') {
            clearTimeout(timer);
            timer = setTimeout(refresh, 1000);
        }
    }
    async function refresh() {
        try {
            render(await api('/api/settings'));
        }
        catch (_) {
            i18nText($('wifi-status'), () => t("The console is not responding. Changing Wi-Fi may have interrupted access; join this computer's network then reload the page."));
            timer = setTimeout(refresh, 3000);
        }
    }
    async function loadNetworks() {
        if (listing)
            return;
        listing = true;
        controls();
        i18nText($('wifi-networks-status'), () => t("Looking for Cozmo networks visible from this computer…"));
        try {
            const result = await api('/api/settings/wifi/networks');
            const networks = result.networks || [];
            $('wifi-networks').replaceChildren();
            for (const network of networks) {
                const option = document.createElement('option');
                option.value = network.ssid;
                i18nAttribute(option, 'label', () => t('{connection}Signal {percent} %', { connection: network.active ? t('Connected · ') : '', percent: network.signal }));
                $('wifi-networks').append(option);
            }
            const active = networks.find(network => network.active);
            const suggested = active || (networks.length === 1 ? networks[0] : null);
            if (suggested && saved && !saved.wifi_ssid && !dirty && !input('wifi-ssid').value) {
                input('wifi-ssid').value = suggested.ssid;
                dirty = true;
            }
            i18nText($('wifi-networks-status'), () => result.error || (active
                ? t("Currently connected network: {p0}. Other detected networks are suggested in the field.", { p0: active.ssid })
                : networks.length ? networks.length === 1 ? t('1 Cozmo network detected, suggested in the field.') : t('{count} Cozmo networks detected, suggested in the field.', { count: networks.length })
                    : t("No Cozmo networks detected. Turn on the robot, refresh the list or enter his network manually.")));
        }
        catch (error) {
            $('wifi-networks-status').textContent = error.message;
        }
        finally {
            listing = false;
            controls();
        }
    }
    button('wifi-refresh').onclick = loadNetworks;
    document.querySelectorAll('#connection-config-form input').forEach(field => {
        field.addEventListener('input', () => { dirty = true; controls(); });
        field.addEventListener('change', () => { dirty = true; controls(); });
    });
    $('connection-config-form').onsubmit = async (event) => {
        event.preventDefault();
        saving = true;
        controls();
        i18nText($('connection-config-status'), () => t("Saving…"));
        const config = { robot_ip: input('ip').value, wifi_ssid: input('wifi-ssid').value };
        if (input('wifi-clear-password').checked)
            config.wifi_password = '';
        else if (input('wifi-password').value)
            config.wifi_password = input('wifi-password').value;
        try {
            render(await api('/api/settings', config), true);
            i18nText($('connection-config-status'), () => t("Connection saved. The address will be used the next time {p0} connects.", { p0: robotName() }));
        }
        catch (error) {
            $('connection-config-status').textContent = error.message;
        }
        finally {
            saving = false;
            controls();
        }
    };
    button('wifi-connect').onclick = async () => {
        if (button('wifi-connect').disabled)
            return;
        saving = true;
        controls();
        try {
            render(await api('/api/settings/wifi/connect', {}));
        }
        catch (error) {
            $('connection-config-status').textContent = error.message;
        }
        finally {
            saving = false;
            controls();
        }
    };
    let meetingBusy = false, meeting;
    function renderMeeting(next) {
        if (next?.code !== meeting?.code)
            input('meeting-code-entry').value = '';
        meeting = next;
        if (next?.enabled) {
            input('meeting-interface').value = next.interface || '';
            input('meeting-port').value = String(next.port ?? '');
            input('meeting-peer').value = next.peer || '';
            input('meeting-peer-port').value = String(next.peer_port ?? '');
        }
        const enabled = !!next?.enabled, paired = enabled && !!next?.paired;
        const states = { off: t("Meetings disabled."), pairing: t("Pairing…"),
            waiting: t("Paired: declare the other Cozmo's presence on both sides."), greeting: t("Greeting in progress."),
            cooldown: t("Greeting finished, a little rest before the next one."), stopped: t("Meeting interrupted.") };
        i18nText($('meeting-status'), () => !next ? t("Meeting status unavailable.")
            : (next.error || states[next.state] || t("Waiting for the other Cozmo."))
                + (enabled ? ' ' + (next.meetings === 1 ? t('1 meeting') : t('{count} meetings', { count: next.meetings })) + (next.familiar ? t(' · Familiar robot.') : '.') : ''));
        i18nText($('meeting-code'), () => enabled ? next?.code || t("Waiting for peer…") : '—');
        for (const id of ['meeting-interface', 'meeting-port', 'meeting-peer', 'meeting-peer-port'])
            input(id).disabled = meetingBusy || enabled || !next;
        button('meeting-enable').disabled = meetingBusy || enabled || !next;
        button('meeting-disable').disabled = meetingBusy || !enabled;
        button('meeting-pair').disabled = input('meeting-code-entry').disabled = meetingBusy || !enabled || !next?.code || !!next?.local_confirmed || paired;
        i18nText(button('meeting-pair'), () => next?.local_confirmed ? t("Code confirmed on this screen") : t("Confirm the compared code"));
        button('meeting-seen').disabled = meetingBusy || !paired || status.phase !== 'connected';
        if (!enabled)
            input('meeting-code-entry').value = '';
    }
    async function meetingAction(action, data, message) {
        if (meetingBusy)
            return;
        meetingBusy = true;
        renderMeeting(meeting);
        $('meeting-feedback').textContent = '';
        try {
            renderMeeting(await api('/api/meeting/' + action, data));
            i18nText($('meeting-feedback'), () => messageText(message));
        }
        catch (error) {
            $('meeting-feedback').textContent = error.message;
        }
        finally {
            meetingBusy = false;
            renderMeeting(meeting);
        }
    }
    $('meeting-config-form').onsubmit = event => {
        event.preventDefault();
        return meetingAction('settings', { enabled: true, interface: input('meeting-interface').value.trim(),
            port: Number(input('meeting-port').value), peer_address: input('meeting-peer').value.trim(),
            peer_port: Number(input('meeting-peer-port').value) }, () => t("Compare the codes on both screens."));
    };
    button('meeting-disable').onclick = () => meetingAction('settings', { enabled: false }, () => t("Meetings disabled."));
    $('meeting-pair-form').onsubmit = event => {
        event.preventDefault();
        return meetingAction('pair', { code: input('meeting-code-entry').value.trim() }, () => t("Code confirmed here. The other screen must confirm it too."));
    };
    button('meeting-seen').onclick = () => meetingAction('seen', {}, () => t("Presence declared briefly. Declare it on the other screen too."));
    onLanguageChange(() => { renderMeeting(meeting); if (saved) {
        controls();
        i18nAttribute(input('wifi-password'), 'placeholder', () => saved.has_wifi_password ? t('Saved password') : t('Password displayed by {name}', { name: robotName() }));
    } });
    renderMeeting();
    window.connectionSettings = {
        openTab,
        renderStatus(next) {
            status = next;
            renderMeeting(next.rencontre);
            i18nText($('robot-info-status'), () => next.phase === 'connected'
                ? (next.telemetry?.age_s ?? 0) >= 3 ? t("Telemetry is old: wait for the connection to resume.") : t("Information updated while {p0} is connected.", { p0: robotName() })
                : t("Connect {p0} to receive his telemetry. Console diagnostics remain available.", { p0: robotName() }));
            if (saved)
                controls();
        }
    };
    // Links with the access key, given only to the computer that runs the console.
    api('/api/access').then(({ links }) => {
        if (!links?.length)
            return;
        $('access-links').replaceChildren(...links.map(link => {
            const item = document.createElement('li'), anchor = document.createElement('a');
            anchor.href = anchor.textContent = link;
            item.append(anchor);
            return item;
        }));
        $('access-section').hidden = false;
    }).catch(() => { });
    api('/api/settings').then(result => { render(result, true); loadNetworks(); }).catch(error => { $('connection-config-status').textContent = error.message; });
})();
