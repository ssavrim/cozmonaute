"use strict";
(() => {
    const $ = (id) => document.getElementById(id);
    const select = (id) => $(id);
    let data = null, current = 'fr', connected = false, busy = false;
    let timer;
    let uiEngine = null, waiting = false; // moteur affiché (peut précéder le moteur utilisé) ; téléchargement attendu
    async function api(path, body) {
        const response = await fetch(path, body === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
        const result = await response.json();
        if (!response.ok)
            throw new Error(result.error || 'Opération impossible.');
        return result;
    }
    const say = (text) => { $('voice-status').textContent = text || ''; };
    const option = (value, label) => Object.assign(document.createElement('option'), { value, textContent: label });
    const installed = (data) => data.catalog.filter(voice => voice.installed);
    function parse(id) {
        const piper = /^piper:([a-z]+):([a-z]+)$/.exec(id || '');
        if (piper)
            return { engine: 'piper', voice: piper[1], preset: piper[2] };
        return { engine: 'espeak', variant: (id || 'fr').replace(/^espeak:/, '') };
    }
    function compose() {
        return select('voice-engine').value === 'piper'
            ? `piper:${select('voice-piper').value}:${select('voice-preset').value}` : 'espeak:' + select('voice-espeak').value;
    }
    function fillStudio() {
        const variant = select('voice-variant');
        if (!variant || !data)
            return;
        const voices = data;
        variant.replaceChildren(...data.espeak.map(v => option(v.id, 'eSpeak · ' + v.name)), ...installed(voices).flatMap(voice => voices.presets.map(p => option(`piper:${voice.id}:${p.id}`, `${voice.name} · ${p.name}`))));
        variant.value = current;
    }
    const ICONS = {
        download: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4v11m0 0-4-4m4 4 4-4M5 19h14"/></svg>',
        retry: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20 12a8 8 0 1 1-2.4-5.7M20 4v5h-5"/></svg>',
        trash: '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h16M10 11v6m4-6v6M6 7l1 12h10l1-12M9 7V4h6v3"/></svg>',
    };
    function iconButton(icon, label, className = '') {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'btn btn-sm icon-btn ' + className;
        button.innerHTML = ICONS[icon];
        button.title = label;
        button.setAttribute('aria-label', label);
        return button;
    }
    function row(voice) {
        const item = document.createElement('li'), name = document.createElement('span'), action = document.createElement('span');
        item.className = 'voice-row';
        name.innerHTML = '<strong></strong> <small></small>';
        name.querySelector('strong').textContent = voice.name;
        name.querySelector('small').textContent = voice.detail;
        const d = voice.download || {};
        const downloading = !!data?.catalog.some(v => v.download?.state === 'downloading');
        if (d.state === 'downloading') {
            const bar = Object.assign(document.createElement('progress'), { max: d.total || 1, value: d.done || 0 });
            bar.setAttribute('aria-label', 'Téléchargement de ' + voice.name);
            action.append(bar);
        }
        else if (voice.installed) {
            const label = document.createElement('span');
            label.textContent = 'Installée ';
            const remove = iconButton('trash', `Supprimer la voix ${voice.name}`, 'btn-ghost');
            remove.disabled = downloading;
            remove.onclick = () => erase(voice);
            action.append(label, remove);
        }
        else {
            const button = iconButton(d.state === 'error' ? 'retry' : 'download', (d.state === 'error' ? 'Réessayer le téléchargement de ' : 'Télécharger la voix ') + voice.name);
            button.disabled = downloading;
            button.onclick = () => install(voice.id);
            action.append(button);
            if (d.state === 'error') {
                const err = document.createElement('small');
                err.textContent = ' ' + (d.error ?? '');
                action.append(err);
            }
        }
        item.append(name, action);
        return item;
    }
    function render() {
        if (!data)
            return;
        const state = parse(current), hasPiper = data.engines.piper.available, voices = installed(data);
        const engine = uiEngine || (state.engine === 'piper' && hasPiper && voices.length ? 'piper' : 'espeak');
        select('voice-engine').querySelector('[value=piper]').disabled = !hasPiper;
        select('voice-engine').querySelector('[value=espeak]').disabled = !data.engines.espeak.available;
        select('voice-engine').value = engine;
        select('voice-espeak').replaceChildren(...data.espeak.map(v => option(v.id.replace('espeak:', ''), v.name)));
        select('voice-espeak').value = state.engine === 'espeak' ? state.variant : 'fr';
        const chosen = select('voice-piper').value, chosenPreset = select('voice-preset').value;
        select('voice-piper').replaceChildren(...voices.map(v => option(v.id, `${v.name} · ${v.detail}`)));
        select('voice-preset').replaceChildren(...data.presets.map(p => option(p.id, p.name)));
        if (state.engine === 'piper') {
            select('voice-piper').value = state.voice;
            select('voice-preset').value = state.preset;
        }
        else if (chosen && voices.some(v => v.id === chosen)) {
            select('voice-piper').value = chosen;
            select('voice-preset').value = chosenPreset;
        }
        $('voice-espeak-field').hidden = engine !== 'espeak';
        $('voice-piper-fields').hidden = engine !== 'piper' || !voices.length;
        $('voice-piper-empty').hidden = engine !== 'piper' || voices.length > 0;
        $('voice-download').hidden = engine !== 'piper';
        $('voice-engine-status').textContent =
            (data.engines.espeak.available ? 'eSpeak NG : disponible. ' : 'eSpeak NG : non installé sur cet ordinateur. ')
                + (!hasPiper ? 'Piper : module absent, réinstalle Cozmonaute pour l’obtenir.'
                    : voices.length ? 'Piper : disponible.' : 'Piper : disponible, aucune voix téléchargée.');
        $('voice-test').disabled = !connected || busy;
        $('voice-catalog').replaceChildren(...data.catalog.map(row));
        fillStudio();
    }
    async function refresh() {
        try {
            const voices = data = await api('/api/voices');
            const status = await api('/api/status');
            current = status.voice_variant || current;
            connected = status.phase === 'connected';
            const downloading = voices.catalog.some(v => v.download?.state === 'downloading');
            if (waiting && !downloading) { // un téléchargement vient de se terminer : adopter la voix si Piper est demandé
                waiting = false;
                if (uiEngine === 'piper' && parse(current).engine !== 'piper' && installed(voices).length) {
                    render();
                    select('voice-piper').value = installed(voices)[0].id;
                    return choose();
                }
            }
            render();
            clearTimeout(timer);
            if (downloading)
                timer = setTimeout(refresh, 1000);
        }
        catch (error) {
            say(error.message);
        }
    }
    async function install(id) {
        say('Téléchargement lancé…');
        waiting = true;
        try {
            await api('/api/voices/install', { voice: id });
        }
        catch (error) {
            say(error.message);
            waiting = false;
        }
        refresh();
    }
    async function erase(voice) {
        const shared = voice.shared_with?.length ? ` Elle partage son modèle avec ${voice.shared_with.join(', ')}, qui sera aussi supprimée.` : '';
        if (!window.confirm(`Supprimer la voix ${voice.name} ?${shared} Tu pourras la télécharger de nouveau.`))
            return;
        try {
            await api('/api/voices/delete', { voice: voice.id });
            say('Voix supprimée.');
        }
        catch (error) {
            say(error.message);
        }
        refresh();
    }
    async function choose() {
        const id = compose();
        try {
            await api('/api/voices/select', { voice: id });
            current = id;
            say('Voix enregistrée.');
        }
        catch (error) {
            say(error.message);
        }
        refresh();
    }
    for (const id of ['voice-espeak', 'voice-piper', 'voice-preset'])
        select(id).onchange = choose;
    select('voice-engine').onchange = () => {
        uiEngine = select('voice-engine').value;
        if (!data)
            return; // liste pas encore chargée
        if (uiEngine === 'piper' && !installed(data).length)
            return render(); // rien à choisir avant un téléchargement
        choose();
    };
    $('voice-test').onclick = async () => {
        busy = true;
        $('voice-test').disabled = true;
        say('Cozmo prépare sa voix…');
        try {
            await api('/api/command/speech', { text: 'Coucou ! Je suis Cozmo. Tu veux jouer avec moi ?' });
            say('');
        }
        catch (error) {
            say(error.message);
        }
        busy = false;
        refresh();
    };
    document.querySelectorAll('[data-settings-tab=voice]').forEach(tab => tab.addEventListener('click', refresh));
    refresh();
})();
