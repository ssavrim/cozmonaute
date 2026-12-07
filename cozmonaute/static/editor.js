"use strict";
// Timeline editing stays local until explicit validation, saving or robot playback.
(() => {
    const $ = (id) => document.getElementById(id);
    const field = (id) => $('editor-' + id);
    const btn = (id) => $('editor-' + id);
    const tracks = ['face', 'head', 'lift', 'lights', 'sound'];
    const labels = () => ({ face: t("Face"), head: t("Head"), lift: t("Arm"), lights: t("Lights"), sound: t("Sound") });
    const fresh = () => ({ version: 2, kind: 'animation', name: 'mon_salut', label: t("My greeting"), duration_ms: 2000,
        tracks: { face: [{ at_ms: 0, ease: 'doux', params: { height: 1, width: 1, lid: 0, look: 0 } }, { at_ms: 1000, ease: 'doux', params: { height: .7, width: 1, lid: .2, look: 0 } }],
            head: [{ at_ms: 1000, ease: 'doux', angle_deg: 15 }], lift: [], lights: [], sound: [] } });
    let doc = fresh(), selected = null;
    let preview = null, revision = 0, serial = 0, busy = false, status = { phase: 'disconnected' };
    let timer = null, imageUrls = [], audioUrl = null;
    let audioGeneration = 0;
    const audio = () => $('editor-audio');
    const say = (message) => { i18nText($('editor-feedback'), () => messageText(message)); };
    const number = (id) => {
        const value = field(id).value.trim(), n = Number(value);
        if (!value || !Number.isFinite(n))
            throw Error(t("Enter finite numeric values."));
        return n;
    };
    const track = () => field('track').value;
    const voice = () => ({ emotion: field('emotion').value, intensity: number('intensity'), pitch_hz: number('pitch'), seed: 0 });
    const post = (action, data) => window.consolePost('/api/creations/' + action, data, { localError: true });
    function controls() {
        const ready = status.phase === 'connected' && status.lifecycle === 'awake' && !!status.telemetry && status.telemetry.age_s <= 2
            && !status.game?.active && !status.program?.active && !status.navigation?.active;
        btn('play').disabled = busy || !ready;
        for (const input of document.querySelectorAll('#animation-editor input:not(#editor-scrub), #animation-editor select'))
            input.disabled = busy;
        for (const id of ['save', 'preview-run', 'listen', 'new', 'add'])
            btn(id).disabled = busy;
        btn('update').disabled = busy || !selected;
        btn('remove').disabled = busy || !selected;
        i18nText($('editor-play-help'), () => ready ? t("{p0} is ready. Movements use his shared safety protection.", { p0: robotName() })
            : t("Playback is available when {p0} is awake, with recent telemetry, outside a game, program or navigation.", { p0: robotName() }));
    }
    function halt() {
        serial++;
        audioGeneration++;
        if (timer !== null)
            clearInterval(timer);
        timer = null;
        audio().pause();
    }
    function discardPreview() {
        halt();
        preview = null;
        for (const url of imageUrls)
            URL.revokeObjectURL(url);
        imageUrls = [];
        $('editor-image').hidden = true;
        field('scrub').disabled = true;
    }
    function changed() { revision++; discardPreview(); $('editor-limits').replaceChildren(); say(() => t("Local changes. Preview to check the limits.")); }
    function header() {
        doc.name = field('name').value;
        doc.label = field('label').value;
        doc.duration_ms = number('duration');
        if (!/^[a-z0-9_]{1,40}$/.test(doc.name))
            throw Error(t("File name: 1 to 40 lowercase letters, digits or underscores."));
        if (!doc.label || doc.label.length > 60)
            throw Error(t("Enter a title of 1 to 60 characters."));
        if (!Number.isInteger(doc.duration_ms) || doc.duration_ms < 67 || doc.duration_ms > 30000)
            throw Error(t("Duration must be between 67 and 30,000 ms."));
        return doc;
    }
    function fields() {
        for (const name of tracks)
            $('editor-' + name).hidden = track() !== name;
    }
    function choose(trackName, key) {
        if (busy)
            return;
        selected = { track: trackName, key };
        field('track').value = trackName;
        field('at').value = String(key.at_ms);
        field('ease').value = key.ease;
        if (trackName === 'face') {
            const p = key.parameters;
            field('width').value = String(p ? p[7] : key.params?.width ?? 1);
            field('height').value = String(p ? p[8] : key.params?.height ?? 1);
            field('lid').value = String(p ? p[18] : key.params?.lid ?? 0);
            field('look').value = String(p ? p[5] / 12 : key.params?.look ?? 0);
        }
        if (trackName === 'head')
            field('angle').value = String(key.angle_deg);
        if (trackName === 'lift')
            field('mm').value = String(key.height_mm);
        if (trackName === 'lights')
            field('color').value = '#' + key.color.map(v => Math.round(v).toString(16).padStart(2, '0')).join('');
        if (trackName === 'sound' && key.voice) {
            field('emotion').value = key.voice.emotion;
            field('intensity').value = String(key.voice.intensity);
            field('pitch').value = String(key.voice.pitch_hz);
        }
        fields();
        render();
        if (trackName === 'sound' && key.sound)
            say(() => t("Existing sound: {p0}. Editing keeps this sound; change tracks then add a point to use the generator.", { p0: key.sound }));
    }
    function render(focus) {
        const box = $('editor-tracks');
        box.replaceChildren();
        for (const trackName of tracks) {
            const row = document.createElement('div');
            row.className = 'editor-track';
            const label = document.createElement('span');
            label.textContent = labels()[trackName];
            const line = document.createElement('div');
            line.className = 'editor-line';
            line.setAttribute('role', 'group');
            line.setAttribute('aria-label', labels()[trackName]);
            for (const key of doc.tracks[trackName] || []) {
                const b = document.createElement('button');
                b.type = 'button';
                b.className = 'btn btn-xs editor-key';
                b.style.left = `${Math.max(0, Math.min(100, key.at_ms / doc.duration_ms * 100))}%`;
                b.textContent = `${key.at_ms} ms`;
                b.setAttribute('aria-label', t("{p0} at {p1} ms, {p2}", { p0: labels()[trackName], p1: key.at_ms, p2: key.ease }));
                b.setAttribute('aria-pressed', String(selected?.key === key));
                b.setAttribute('aria-describedby', 'editor-key-help');
                b.onclick = () => choose(trackName, key);
                b.onkeydown = event => {
                    if (busy)
                        return;
                    if (event.key === 'Delete' || event.key === 'Backspace') {
                        event.preventDefault();
                        selected = { track: trackName, key };
                        remove();
                        field('track').focus();
                    }
                    else if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
                        event.preventDefault();
                        const at = Math.max(0, Math.min(doc.duration_ms, key.at_ms + (event.key === 'ArrowLeft' ? -1 : 1) * (event.shiftKey ? 10 : 100)));
                        if (collision(trackName, at, key)) {
                            say(() => t("Another point already occupies this frame."));
                            return;
                        }
                        key.at_ms = at;
                        selected = { track: trackName, key };
                        field('at').value = String(at);
                        changed();
                        render(key);
                    }
                };
                line.append(b);
                if (focus === key)
                    setTimeout(() => b.focus(), 0);
            }
            row.append(label, line);
            box.append(row);
        }
        controls();
    }
    function collision(trackName, at, except) {
        return trackName !== 'sound' && (doc.tracks[trackName] || []).some(k => k !== except && Math.round(k.at_ms * .03) === Math.round(at * .03));
    }
    function readKey() {
        const at = number('at');
        if (!Number.isInteger(at) || at < 0 || at > doc.duration_ms)
            throw Error(t("The time must be an integer within the duration."));
        const key = { at_ms: at, ease: field('ease').value };
        switch (track()) {
            case 'face': {
                // Preserve all unedited face parameters when opening a canonical document.
                if (selected?.track === 'face' && selected.key.parameters) {
                    key.parameters = [...selected.key.parameters];
                    for (const offset of [5, 24]) {
                        key.parameters[offset] = number('look') * 12;
                        key.parameters[offset + 2] = number('width');
                        key.parameters[offset + 3] = number('height');
                        key.parameters[offset + 13] = number('lid');
                    }
                }
                else
                    key.params = { width: number('width'), height: number('height'), lid: number('lid'), look: number('look') };
                break;
            }
            case 'head':
                key.angle_deg = number('angle');
                break;
            case 'lift':
                key.height_mm = number('mm');
                break;
            case 'lights':
                key.color = [1, 3, 5].map(i => parseInt(field('color').value.slice(i, i + 2), 16));
                break;
            case 'sound':
                if (selected?.track === 'sound' && selected.key.sound)
                    key.sound = selected.key.sound;
                else
                    key.voice = { ...(selected?.track === 'sound' ? selected.key.voice : {}), ...voice(),
                        seed: selected?.track === 'sound' ? selected.key.voice?.seed ?? 0 : 0 };
                key.volume = selected?.track === 'sound' ? selected.key.volume ?? .6 : .6;
                break;
        }
        return key;
    }
    function mutate(update) {
        try {
            header();
            const trackName = track(), key = readKey();
            if (collision(trackName, key.at_ms, update ? selected?.key : undefined))
                throw Error(t("Another point already occupies this frame. Move it or choose another time."));
            if (update && selected)
                doc.tracks[selected.track] = doc.tracks[selected.track].filter(k => k !== selected.key);
            (doc.tracks[trackName] ||= []).push(key);
            doc.tracks[trackName].sort((a, b) => a.at_ms - b.at_ms);
            selected = { track: trackName, key };
            changed();
            render();
        }
        catch (error) {
            say(error.message);
        }
    }
    function remove() {
        if (!selected)
            return;
        doc.tracks[selected.track] = doc.tracks[selected.track].filter(k => k !== selected.key);
        selected = null;
        changed();
        render();
    }
    function showFrame(at) {
        if (!preview)
            return;
        const index = Math.max(0, preview.frames.findIndex((f, i, a) => f.at_ms >= at || i === a.length - 1));
        const f = preview.frames[index];
        $('editor-image').src = imageUrls[index];
        $('editor-image').hidden = false;
        $('editor-time').textContent = `${Math.round(at)} ms / ${preview.duration_ms} ms`;
        for (const [id, value, unit] of [['head', f.head_deg, '°'], ['lift', f.lift_mm, ' mm']]) {
            $('editor-' + id + '-gauge').value = value;
            $('editor-' + id + '-value').textContent = `${value.toLocaleString(uiLanguage, { maximumFractionDigits: 1 })}${unit}`;
        }
        i18nText($('editor-light-value'), () => f.color.every(v => v === 0) ? t("off") : t("RGB {p0}", { p0: f.color.join(', ') }));
        field('scrub').value = String(at);
    }
    async function runPreview() {
        try {
            header();
            discardPreview();
            const id = serial, rev = revision;
            busy = true;
            controls();
            say(() => t("Preparing preview…"));
            const result = await post('preview', { document: doc });
            if (id !== serial || rev !== revision)
                return;
            preview = result;
            imageUrls = result.frames.map(f => URL.createObjectURL(new Blob([Uint8Array.from(atob(f.image), c => c.charCodeAt(0))], { type: 'image/png' })));
            $('editor-limits').replaceChildren(...result.messages.map(message => { const li = document.createElement('li'); li.textContent = message; return li; }));
            field('scrub').disabled = false;
            field('scrub').max = String(result.duration_ms);
            showFrame(0);
            say(() => result.messages.length ? t("Preview ready, with the limits shown below.") : t("Preview ready. No additional limits reported."));
            const start = performance.now();
            timer = setInterval(() => {
                const at = Math.min(result.duration_ms, performance.now() - start);
                showFrame(at);
                if (at >= result.duration_ms && timer !== null) {
                    clearInterval(timer);
                    timer = null;
                }
            }, 33);
        }
        catch (error) {
            say(error.message);
        }
        finally {
            busy = false;
            controls();
        }
    }
    async function list() {
        const response = await fetch('/api/creations');
        const data = await response.json();
        if (!response.ok)
            throw Error(data.error || t("Could not load creations."));
        $('editor-creations').replaceChildren();
        for (const item of [...(data.animations || []), ...(data.sounds || [])]) {
            const li = document.createElement('li');
            const title = document.createElement('span');
            i18nText(title, () => `${item.label || item.name} · ${item.kind === 'sound' ? t("sound") : 'animation'} `);
            li.append(title);
            if (item.version === 2 && item.kind === 'animation') {
                const open = document.createElement('button');
                open.type = 'button';
                open.className = 'btn btn-sm';
                i18nText(open, () => t("Open"));
                open.setAttribute('aria-label', t('Open {name}', { name: item.label || item.name }));
                open.onclick = async () => {
                    if (busy)
                        return;
                    $('studio-tools').hidden = false;
                    $('studio-saved').hidden = true;
                    $('studio-editor-link').hidden = true;
                    $('studio-request-form').closest('section').hidden = true;
                    $('studio-back').focus();
                    busy = true;
                    controls();
                    try {
                        const loaded = await post('load', { kind: item.kind, name: item.name });
                        install(loaded);
                        say(() => t("Creation loaded."));
                    }
                    catch (error) {
                        say(error.message);
                    }
                    finally {
                        busy = false;
                        controls();
                    }
                };
                li.append(open);
            }
            const play = document.createElement('button');
            play.type = 'button';
            play.className = 'btn btn-sm';
            i18nText(play, () => t("Play"));
            play.onclick = async () => {
                try {
                    const loaded = await post('load', { kind: item.kind, name: item.name });
                    await post('play', { document: loaded });
                    say(() => t("Creation sent to {p0}.", { p0: robotName() }));
                }
                catch (error) {
                    say(error.message);
                }
            };
            li.append(play);
            const download = document.createElement('a');
            download.className = 'btn btn-ghost btn-sm';
            download.textContent = 'JSON';
            download.href = `/api/creations/${item.kind}/${item.name}.json`;
            download.setAttribute('aria-label', t('Download {name}', { name: item.label || item.name }));
            li.append(download);
            $('editor-creations').append(li);
        }
        if (!$('editor-creations').children.length) {
            const li = document.createElement('li');
            i18nText(li, () => t("Save your first animation to find it here."));
            $('editor-creations').append(li);
        }
    }
    function install(value) {
        doc = value;
        selected = null;
        revision++;
        discardPreview();
        field('name').value = doc.name;
        field('label').value = doc.label;
        field('duration').value = String(doc.duration_ms);
        $('editor-limits').replaceChildren();
        render();
    }
    btn('new').onclick = () => { install(fresh()); say(() => t("New animation. Choose a unique name before saving.")); };
    btn('add').onclick = () => mutate(false);
    btn('update').onclick = () => mutate(true);
    btn('remove').onclick = remove;
    field('track').onchange = () => { selected = null; fields(); render(); };
    for (const id of ['name', 'label', 'duration'])
        field(id).oninput = () => { changed(); };
    btn('preview-run').onclick = runPreview;
    btn('pause').onclick = halt;
    field('scrub').oninput = () => { halt(); showFrame(number('scrub')); };
    btn('save').onclick = async () => {
        try {
            header();
            busy = true;
            controls();
            const validated = await post('preview', { document: doc });
            const result = await post('save', { document: doc });
            install(result);
            $('editor-limits').replaceChildren(...validated.messages.map(message => { const li = document.createElement('li'); li.textContent = message; return li; }));
            await list();
            say(() => t("Creation saved.") + (validated.messages.length ? t(" The listed limits have been applied.") : ''));
        }
        catch (error) {
            say(error.message);
        }
        finally {
            busy = false;
            controls();
        }
    };
    btn('play').onclick = async () => {
        if (btn('play').disabled)
            return;
        try {
            header();
            busy = true;
            controls();
            halt();
            await post('play', { document: doc });
            say(() => t("Animation sent to {p0}.", { p0: robotName() }));
        }
        catch (error) {
            say(error.message);
        }
        finally {
            busy = false;
            controls();
        }
    };
    btn('stop').onclick = async () => {
        halt();
        try {
            await window.consolePost('/api/command/stop', {}, { localError: true });
            window.sequenceStudio?.cancelPending();
            say(() => t("Stop requested."));
        }
        catch (error) {
            say(error.message);
        }
    };
    btn('listen').onclick = async () => {
        try {
            halt();
            const id = audioGeneration;
            busy = true;
            controls();
            const response = await fetch('/api/creations/sound', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(voice()) });
            if (!response.ok)
                throw Error((await response.json()).error || t("Could not generate this sound."));
            const blob = await response.blob();
            if (id !== audioGeneration)
                return;
            if (audioUrl)
                URL.revokeObjectURL(audioUrl);
            audioUrl = URL.createObjectURL(blob);
            audio().src = audioUrl;
            await audio().play();
            say(() => t("Playing the generated sound on this device."));
        }
        catch (error) {
            say(error.message);
        }
        finally {
            busy = false;
            controls();
        }
    };
    window.animationEditor = { async fromProposal(step) {
            if (busy || (step.op !== 'face' && step.op !== 'sound'))
                return;
            busy = true;
            controls();
            try {
                const response = await fetch('/api/studio/asset', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name: step.name, op: step.op }) });
                const loaded = await response.json();
                if (!response.ok)
                    throw Error(loaded.error);
                install(loaded);
                say(() => t("Editable copy of the proposal. Eyes and lights may look different. Saving keeps an independent creation; the proposal stays unchanged."));
            }
            catch (error) {
                say(error.message);
            }
            finally {
                busy = false;
                controls();
            }
        }, renderStatus(next) { status = next; controls(); }, cancel: halt };
    onLanguageChange(() => { render(); controls(); });
    fields();
    render();
    list().catch(error => say(error.message));
})();
