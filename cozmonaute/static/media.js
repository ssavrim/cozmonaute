'use strict';
// Browsable catalog of expressions (animations) and sounds for the Studio.
// Loaded after app.js; app.js hands over the catalog and the connection state.
(function () {
    const PAGE = 60;
    const RECENT_KEY = 'cozmo.media.recent';
    const byId = (id) => document.getElementById(id);
    const state = { tab: 'animations', group: '__favorites', query: '', shown: PAGE, enabled: false, data: { animations: [], sounds: [] }, playing: null };
    function readRecent() {
        try {
            return JSON.parse(localStorage.getItem(RECENT_KEY) || '[]').slice(0, 24);
        }
        catch (_) {
            return [];
        }
    }
    function remember(tab, id) {
        const recent = readRecent().filter(r => !(r.tab === tab && r.id === id));
        recent.unshift({ tab, id });
        try {
            localStorage.setItem(RECENT_KEY, JSON.stringify(recent.slice(0, 24)));
        }
        catch (_) { }
    }
    function normalize(text) {
        return String(text || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase();
    }
    function items() { return state.data[state.tab] || []; }
    function filtered() {
        const words = normalize(state.query).split(/\s+/).filter(Boolean);
        let list = items();
        if (state.group === '__favorites' && !state.query.trim()) {
            const preferred = state.tab === 'animations'
                ? ['rea:bonjour', 'rea:joie', 'rea:curieux', 'rea:surpris', 'rea:reveil', 'rea:sommeil']
                : ['rea:bonjour', 'rea:reveil', 'rea:sommeil'];
            list = preferred.map(id => list.find(item => item.id === id)).filter((item) => Boolean(item));
            // Only select entries that actually exist in this installation's catalogue.
            const friendly = items().filter(item => /hello|happy|joy|curious|shy|wake|sleep|bonjour|joyeux|joie|curieux|timide|réveil|sommeil/i.test(item.name));
            list = [...list, ...friendly.filter(item => !list.some(known => known.id === item.id))].slice(0, 8);
            if (!list.length)
                list = items().slice(0, 8);
        }
        else if (state.group === '__recent') {
            const ids = readRecent().filter(r => r.tab === state.tab).map(r => r.id);
            list = ids.map(id => list.find(item => item.id === id)).filter((item) => Boolean(item));
        }
        else if (state.group && state.group !== '__favorites') {
            list = list.filter(item => item.group === state.group);
        }
        if (words.length) {
            list = list.filter(item => {
                const text = normalize(item.name + ' ' + item.group + ' ' + (item.source || item.id));
                return words.every(word => text.includes(word));
            });
        }
        return list;
    }
    function seconds(ms) {
        return ms == null ? '' : (ms / 1000).toLocaleString(uiLanguage, { maximumFractionDigits: 1 }) + ' s';
    }
    function badge(text, kind) {
        const span = document.createElement('span');
        span.className = 'badge badge-sm ' + (kind || 'badge-ghost');
        span.textContent = text;
        return span;
    }
    function renderGroups() {
        const box = byId('media-groups');
        box.replaceChildren();
        const counts = new Map();
        for (const item of items())
            counts.set(item.group, (counts.get(item.group) || 0) + 1);
        const chips = [['', t("All"), items().length], ['__recent', t("Recent"), null], ...[...counts].map(([g, n]) => [g, g, n])];
        for (const [value, label, count] of chips) {
            const chip = document.createElement('button');
            chip.type = 'button';
            chip.className = 'btn btn-xs media-chip' + (state.group === value ? ' btn-secondary' : '');
            chip.setAttribute('aria-pressed', String(state.group === value));
            chip.textContent = count == null ? label : `${label} · ${count}`;
            chip.onclick = () => { state.group = value; state.shown = PAGE; render(); };
            box.append(chip);
        }
    }
    function card(item) {
        const li = document.createElement('li');
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'media-card' + (state.playing === item.id ? ' playing' : '');
        button.disabled = !state.enabled;
        button.title = item.source || item.id;
        const name = document.createElement('span');
        name.className = 'media-name';
        name.textContent = item.name;
        const meta = document.createElement('span');
        meta.className = 'media-meta';
        if (state.tab === 'animations') {
            if (item.duration_ms != null)
                meta.append(document.createTextNode(seconds(item.duration_ms)));
            if (item.sound)
                meta.append(badge(t("sound"), 'badge-info'));
            if (item.moves_head)
                meta.append(badge(t("head and arm")));
            if (item.motion)
                meta.append(badge(byId('media-motion').checked ? t("wheels") : t("wheels off"), byId('media-motion').checked ? 'badge-warning' : 'badge-ghost'));
        }
        else {
            meta.append(document.createTextNode(item.group));
        }
        const play = document.createElement('span');
        play.className = 'media-play';
        play.setAttribute('aria-hidden', 'true');
        play.textContent = state.playing === item.id ? '♪' : '▶';
        button.append(play, name, meta);
        button.onclick = () => playItem(item);
        li.append(button);
        return li;
    }
    function render() {
        for (const tab of document.querySelectorAll('[data-media-tab]')) {
            const active = tab.dataset.mediaTab === state.tab;
            tab.classList.toggle('btn-active', active);
            tab.setAttribute('aria-selected', String(active));
            tab.tabIndex = active ? 0 : -1;
        }
        byId('media-motion-field').hidden = state.tab !== 'animations';
        const favorites = state.group === '__favorites' && !state.query.trim();
        byId('media-groups').hidden = favorites;
        i18nText(byId('media-all'), () => favorites ? t("See all") : t("Favorites"));
        i18nText(byId('media-list-title'), () => favorites ? t("Favorites") : state.query.trim() ? t("Results") : t("All expressions and sounds"));
        renderGroups();
        const list = filtered();
        const grid = byId('media-list');
        grid.replaceChildren(...list.slice(0, state.shown).map(card));
        byId('media-more').hidden = list.length <= state.shown;
        i18nText(byId('media-count'), () => list.length
            ? state.tab === 'animations' ? (list.length === 1 ? t('1 animation') : t('{count} animations', { count: list.length })) : (list.length === 1 ? t('1 sound') : t('{count} sounds', { count: list.length }))
            : (items().length ? t("No results.") : t("No items available.")));
    }
    async function playItem(item) {
        if (!state.enabled)
            return;
        const motion = state.tab === 'animations' && item.motion && byId('media-motion').checked;
        const path = state.tab === 'animations' ? '/api/command/animation' : '/api/command/voice';
        const body = state.tab === 'animations' ? { name: item.id, motion } : { id: item.id };
        state.playing = item.id;
        i18nText(byId('media-status'), () => t('Playing: {name}', { name: item.name }));
        render();
        try {
            await window.consolePost(path, body);
            remember(state.tab, item.id);
        }
        catch (err) {
            i18nText(byId('media-status'), () => t('Failed: {error}', { error: err.message }));
        }
        finally {
            const duration = state.tab === 'animations' ? (item.duration_ms || 1500) : 2500;
            setTimeout(() => { if (state.playing === item.id) {
                state.playing = null;
                render();
            } }, Math.min(duration, 8000));
        }
    }
    function load(data) {
        // Creations (ids "mine:…") stay out of the lists while their playback is being finished.
        const shown = (items) => (items || []).filter(item => !String(item.id).startsWith('mine:'));
        state.data = { animations: shown(data.animations), sounds: shown(data.voices) };
        state.shown = PAGE;
        render();
    }
    function setEnabled(enabled) {
        if (state.enabled === enabled)
            return;
        state.enabled = enabled;
        for (const button of document.querySelectorAll('.media-card'))
            button.disabled = !enabled;
    }
    for (const tab of document.querySelectorAll('[data-media-tab]')) {
        tab.onclick = () => { state.tab = tab.dataset.mediaTab; state.group = '__favorites'; state.shown = PAGE; render(); };
        tab.onkeydown = event => {
            if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key))
                return;
            event.preventDefault();
            state.tab = event.key === 'Home' ? 'animations' : event.key === 'End' ? 'sounds' : state.tab === 'animations' ? 'sounds' : 'animations';
            state.group = '__favorites';
            state.shown = PAGE;
            render();
            document.querySelector(`[data-media-tab="${state.tab}"]`)?.focus();
        };
    }
    byId('media-search').oninput = () => { state.query = byId('media-search').value; state.shown = PAGE; render(); };
    byId('media-all').onclick = () => { state.group = state.group === '__favorites' ? '' : '__favorites'; state.query = ''; byId('media-search').value = ''; state.shown = PAGE; render(); };
    byId('media-more').onclick = () => { state.shown += PAGE; render(); };
    byId('media-motion').onchange = render;
    onLanguageChange(render);
    window.mediaBrowser = { load, setEnabled };
    if (window.mediaCatalog)
        load(window.mediaCatalog);
})();
