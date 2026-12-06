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
            throw new Error(result.error || 'Impossible de mettre à jour les réglages.');
        return result;
    }
    function controls() {
        const busy = saving || saved?.wifi.state === 'connecting';
        button('connection-save').disabled = !saved || busy;
        button('wifi-refresh').disabled = busy || listing;
        document.querySelectorAll('#connection-config-form input').forEach(field => { field.disabled = busy; });
        const connected = ['connected', 'connecting', 'disconnecting'].includes(status.phase);
        button('wifi-connect').disabled = busy || !saved?.wifi.available || !saved.wifi_ssid || !saved.has_wifi_password || dirty || connected;
        button('wifi-connect').textContent = saved?.wifi.state === 'connecting' ? 'Connexion au Wi-Fi…' : 'Se connecter au Wi-Fi';
        $('connection-config-form').setAttribute('aria-busy', String(saving));
        $('wifi-status').textContent = (saved?.wifi.state === 'connecting' ? saved.wifi.message
            : connected ? `Déconnecte ${robotName()} avant de changer de réseau Wi-Fi.`
                : dirty ? 'Enregistre les modifications avant de te connecter au Wi-Fi.'
                    : !saved?.wifi.available ? 'La connexion Wi-Fi depuis cette page nécessite NetworkManager (nmcli). Tu peux enregistrer les paramètres et rejoindre le réseau depuis les réglages de cet ordinateur.'
                        : saved.wifi.message || (!saved.wifi_ssid || !saved.has_wifi_password ? 'Enregistre le nom du réseau et son mot de passe pour activer la connexion Wi-Fi.' : '')) ?? '';
    }
    function render(result, fill = false) {
        saved = result;
        if (fill) {
            input('ip').value = result.robot_ip;
            input('wifi-ssid').value = result.wifi_ssid;
            input('wifi-password').value = '';
            input('wifi-password').placeholder = result.has_wifi_password ? 'Mot de passe enregistré' : `Mot de passe affiché par ${robotName()}`;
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
            $('wifi-status').textContent = 'La console ne répond plus. Le changement de Wi-Fi peut avoir coupé cet accès ; rejoins le réseau de cet ordinateur puis recharge la page.';
            timer = setTimeout(refresh, 3000);
        }
    }
    async function loadNetworks() {
        if (listing)
            return;
        listing = true;
        controls();
        $('wifi-networks-status').textContent = 'Recherche des réseaux Cozmo visibles depuis cet ordinateur…';
        try {
            const result = await api('/api/settings/wifi/networks');
            const networks = result.networks || [];
            $('wifi-networks').replaceChildren();
            for (const network of networks) {
                const option = document.createElement('option');
                option.value = network.ssid;
                option.label = `${network.active ? 'Connecté · ' : ''}Signal ${network.signal} %`;
                $('wifi-networks').append(option);
            }
            const active = networks.find(network => network.active);
            const suggested = active || (networks.length === 1 ? networks[0] : null);
            if (suggested && saved && !saved.wifi_ssid && !dirty && !input('wifi-ssid').value) {
                input('wifi-ssid').value = suggested.ssid;
                dirty = true;
            }
            $('wifi-networks-status').textContent = result.error || (active
                ? `Réseau actuellement connecté : ${active.ssid}. Les autres réseaux détectés sont proposés dans le champ.`
                : networks.length ? `${networks.length} réseau${networks.length > 1 ? 'x' : ''} Cozmo détecté${networks.length > 1 ? 's' : ''}, proposé${networks.length > 1 ? 's' : ''} dans le champ.`
                    : 'Aucun réseau Cozmo détecté. Allume le robot, actualise la liste ou saisis son réseau manuellement.');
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
        $('connection-config-status').textContent = 'Enregistrement…';
        const config = { robot_ip: input('ip').value, wifi_ssid: input('wifi-ssid').value };
        if (input('wifi-clear-password').checked)
            config.wifi_password = '';
        else if (input('wifi-password').value)
            config.wifi_password = input('wifi-password').value;
        try {
            render(await api('/api/settings', config), true);
            $('connection-config-status').textContent = `Connexion enregistrée. L’adresse sera utilisée à la prochaine connexion de ${robotName()}.`;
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
        const states = { off: 'Rencontres désactivées.', pairing: 'Appairage en cours…',
            waiting: 'Appairés : déclare la présence de l’autre Cozmo des deux côtés.', greeting: 'Salut en cours.',
            cooldown: 'Salut terminé, un peu de repos avant le suivant.', stopped: 'Rencontre interrompue.' };
        $('meeting-status').textContent = !next ? 'État de rencontre indisponible.'
            : (next.error || states[next.state] || 'En attente de l’autre Cozmo.')
                + (enabled ? ` ${next.meetings} rencontre${next.meetings > 1 ? 's' : ''}${next.familiar ? ' · Robot familier.' : '.'}` : '');
        $('meeting-code').textContent = enabled ? next?.code || 'En attente du pair…' : '—';
        for (const id of ['meeting-interface', 'meeting-port', 'meeting-peer', 'meeting-peer-port'])
            input(id).disabled = meetingBusy || enabled || !next;
        button('meeting-enable').disabled = meetingBusy || enabled || !next;
        button('meeting-disable').disabled = meetingBusy || !enabled;
        button('meeting-pair').disabled = input('meeting-code-entry').disabled = meetingBusy || !enabled || !next?.code || !!next?.local_confirmed || paired;
        button('meeting-pair').textContent = next?.local_confirmed ? 'Code confirmé sur cet écran' : 'Confirmer le code comparé';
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
            $('meeting-feedback').textContent = message;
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
            peer_port: Number(input('meeting-peer-port').value) }, 'Compare les codes sur les deux écrans.');
    };
    button('meeting-disable').onclick = () => meetingAction('settings', { enabled: false }, 'Rencontres désactivées.');
    $('meeting-pair-form').onsubmit = event => {
        event.preventDefault();
        return meetingAction('pair', { code: input('meeting-code-entry').value.trim() }, 'Code confirmé ici. L’autre écran doit aussi le confirmer.');
    };
    button('meeting-seen').onclick = () => meetingAction('seen', {}, 'Présence déclarée brièvement. Déclare-la aussi sur l’autre écran.');
    renderMeeting();
    window.connectionSettings = {
        openTab,
        renderStatus(next) {
            status = next;
            renderMeeting(next.rencontre);
            $('robot-info-status').textContent = next.phase === 'connected'
                ? (next.telemetry?.age_s ?? 0) >= 3 ? 'Télémétrie ancienne : attends la reprise de la liaison.' : `Informations actualisées pendant la connexion de ${robotName()}.`
                : `Connecte ${robotName()} pour recevoir sa télémétrie. Le diagnostic de la console reste disponible.`;
            if (saved)
                controls();
        }
    };
    api('/api/settings').then(result => { render(result, true); loadNetworks(); }).catch(error => { $('connection-config-status').textContent = error.message; });
})();
