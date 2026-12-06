"use strict";
(() => {
    const $ = (id) => document.getElementById(id);
    const input = (id) => $(id);
    const button = (id) => $(id);
    const select = (id) => $(id);
    let engine = null, status = { phase: 'disconnected' };
    let pending = false, saving = false, storing = false, saved = false, requestId = 0;
    let proposal = null, creations = [], deleting = null;
    async function api(path, data) {
        const response = await fetch(path, data === undefined ? {} : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) });
        const result = await response.json();
        if (!response.ok)
            throw new Error(result.error || 'La console n’a pas pu traiter la demande.');
        return result;
    }
    function busy() { return pending || !!status.llm?.running || !!status.program?.active || !!status.game?.active || !!status.navigation?.active; }
    function playable() { return status.phase === 'connected' && !busy() && !storing; }
    function controls() {
        const analyzing = pending || !!status.llm?.running;
        button('studio-run').disabled = !engine?.available || busy() || saving || !$('studio-request').value.trim();
        button('studio-run').textContent = analyzing ? 'Préparation des étapes…' : 'Proposer les étapes';
        $('studio-request').disabled = busy();
        for (const example of document.querySelectorAll('[data-studio-example]'))
            example.disabled = busy();
        $('studio-stop').hidden = !analyzing && !status.program?.active;
        button('llm-save').disabled = analyzing || saving;
        button('studio-launch').disabled = !proposal || !playable();
        button('studio-save').disabled = !proposal || storing || saved;
        button('studio-save').textContent = saved ? 'Enregistrée dans mes créations' : 'Enregistrer dans mes créations';
        button('studio-change').disabled = busy();
        button('studio-import').disabled = storing;
        for (const play of document.querySelectorAll('[data-studio-play]'))
            play.disabled = !playable();
        $('studio-request-form').setAttribute('aria-busy', String(analyzing));
    }
    function openTab(tab, focus = false) {
        for (const name of ['ask', 'expressions', 'creations']) {
            const active = name === tab;
            $('studio-tab-' + name).setAttribute('aria-selected', String(active));
            $('studio-tab-' + name).tabIndex = active ? 0 : -1;
            $('studio-panel-' + name).hidden = !active;
        }
        if (focus)
            $('studio-tab-' + tab).focus();
        if (tab === 'creations')
            void refreshCreations();
    }
    const tabs = ['ask', 'expressions', 'creations'];
    tabs.forEach((tab, index) => {
        $('studio-tab-' + tab).onclick = () => openTab(tab);
        $('studio-tab-' + tab).onkeydown = event => {
            const next = event.key === 'ArrowRight' ? (index + 1) % 3 : event.key === 'ArrowLeft' ? (index + 2) % 3 : event.key === 'Home' ? 0 : event.key === 'End' ? 2 : null;
            if (next !== null) {
                event.preventDefault();
                openTab(tabs[next], true);
            }
        };
    });
    function describe(step) {
        const colors = { red: 'rouge', green: 'vert', blue: 'bleu', white: 'blanc', off: 'éteint' };
        const cube = step.cube ? `cube ${step.cube}` : 'cube';
        switch (step.op) {
            case 'drive': return `${step.left === step.right ? step.left >= 0 ? 'Avancer' : 'Reculer' : step.left < step.right ? 'Tourner à gauche' : 'Tourner à droite'} · ${step.ms / 1000} s · roues ${step.left} / ${step.right} mm/s`;
            case 'head': return `Orienter la tête à ${step.degrees}°`;
            case 'lift': return `Placer le bras à ${step.mm} mm`;
            case 'speech': return `Dire « ${step.text} »`;
            case 'search_face': return `Chercher un visage · au plus ${step.ms / 1000} s`;
            case 'wait_face': return `Attendre un visage · au plus ${step.ms / 1000} s`;
            case 'wait_tap': return `Attendre un tapotement sur le ${cube} · au plus ${step.ms / 1000} s`;
            case 'wait': return `Attendre ${step.ms / 1000} s`;
            case 'backpack': return `Lumières du dos : ${colors[step.color]}`;
            case 'cube': return `Lumières du ${cube} : ${colors[step.color]}`;
            case 'face':
            case 'sound': return `Jouer ${step.op === 'face' ? 'l’expression' : 'le son'} « ${{ 'rea:bonjour': 'Bonjour', 'rea:curieux': 'Curieux', 'rea:reveil': 'Réveil', 'rea:sommeil': 'Sommeil' }[step.name] || step.name} »`;
            default: return step.op;
        }
    }
    function showPlan(program) {
        $('studio-plan-name').textContent = program.name;
        $('studio-plan-steps').replaceChildren();
        function append(steps) {
            for (const step of steps) {
                if (step.op === 'repeat') {
                    for (let i = 0; i < step.count; i++)
                        append(step.steps);
                }
                else {
                    const item = document.createElement('li');
                    item.textContent = describe(step);
                    $('studio-plan-steps').append(item);
                }
            }
        }
        append(program.steps);
        $('studio-plan').hidden = false;
        $('studio-plan-empty').hidden = true;
        $('studio-request-layout').classList.add('has-proposal');
        $('studio-plan-name').focus();
    }
    function invalidate() {
        proposal = null;
        saved = false;
        $('studio-message').textContent = '';
        $('studio-plan').hidden = true;
        $('studio-plan-empty').hidden = false;
        $('studio-request-layout').classList.remove('has-proposal');
        controls();
    }
    $('studio-request').oninput = invalidate;
    $('studio-change').onclick = () => { invalidate(); $('studio-request').focus(); };
    for (const example of document.querySelectorAll('[data-studio-example]'))
        example.onclick = () => {
            if (busy())
                return;
            $('studio-request').value = example.dataset.studioExample || '';
            invalidate();
            $('studio-request').focus();
        };
    function setEngine(result, fill = false) {
        engine = result;
        if (!result.available)
            invalidate();
        $('studio-request-form').hidden = !result.available;
        $('studio-plan-empty').hidden = !result.available || !!proposal;
        $('llm-availability').hidden = result.available;
        $('llm-availability').textContent = result.available ? '' : 'Aucun assistant n’est disponible sur cet ordinateur.';
        if (fill) {
            select('llm-provider').value = result.config.provider;
            select('llm-api-type').value = result.config.api_type;
            input('llm-base-url').value = result.config.base_url;
            input('llm-model').value = result.config.model;
            input('llm-api-key').value = '';
            input('llm-api-key').placeholder = result.has_api_key ? 'Clé enregistrée · laisse vide pour la conserver' : 'Facultative pour un serveur local';
            input('llm-clear-key').checked = false;
            apiFields();
        }
        controls();
    }
    function apiFields() { $('llm-api-fields').hidden = !['auto', 'api'].includes(select('llm-provider').value); }
    select('llm-provider').onchange = apiFields;
    $('llm-config-form').onsubmit = async (event) => {
        event.preventDefault();
        saving = true;
        controls();
        $('llm-config-status').textContent = 'Enregistrement…';
        const config = { provider: select('llm-provider').value, api_type: select('llm-api-type').value,
            base_url: input('llm-base-url').value, model: input('llm-model').value };
        if (input('llm-clear-key').checked)
            config.api_key = '';
        else if (input('llm-api-key').value)
            config.api_key = input('llm-api-key').value;
        try {
            setEngine(await api('/api/llm', config), true);
            $('llm-config-status').textContent = 'Réglages enregistrés.';
        }
        catch (error) {
            $('llm-config-status').textContent = error.message;
        }
        finally {
            saving = false;
            controls();
        }
    };
    $('studio-request-form').onsubmit = async (event) => {
        event.preventDefault();
        if (button('studio-run').disabled)
            return;
        const id = ++requestId;
        pending = true;
        invalidate();
        $('studio-message').textContent = `L’assistant prépare les étapes pour ${robotName()}…`;
        try {
            const result = await api('/api/studio/plan', { text: $('studio-request').value });
            if (id !== requestId)
                return;
            proposal = result.program;
            saved = false;
            showPlan(proposal);
            $('studio-message').textContent = 'Proposition prête. Vérifie les étapes avant de lancer.';
            status.llm = { running: false };
        }
        catch (error) {
            if (id === requestId)
                $('studio-message').textContent = error.message;
        }
        finally {
            if (id === requestId) {
                pending = false;
                controls();
            }
        }
    };
    button('studio-launch').onclick = async () => {
        if (button('studio-launch').disabled || !proposal)
            return;
        const id = ++requestId;
        pending = true;
        controls();
        try {
            await api('/api/command/program_start', { program: proposal });
            if (id !== requestId)
                return;
            status.program = { active: true };
            $('studio-message').textContent = 'Séquence lancée.';
        }
        catch (error) {
            if (id === requestId)
                $('studio-message').textContent = error.message;
        }
        finally {
            if (id === requestId) {
                pending = false;
                controls();
            }
        }
    };
    button('studio-save').onclick = async () => {
        if (!proposal || storing || saved)
            return;
        storing = true;
        controls();
        const program = proposal;
        try {
            const item = await api('/api/studio/creations/save', { program });
            if (program === proposal)
                saved = true;
            $('studio-message').textContent = `« ${item.name} » enregistrée dans mes créations.`;
            await refreshCreations();
        }
        catch (error) {
            $('studio-message').textContent = error.message;
        }
        finally {
            storing = false;
            controls();
        }
    };
    button('studio-stop').onclick = async () => {
        window.sequenceStudio?.cancelPending();
        try {
            await api('/api/command/program_stop', {});
            $('studio-message').textContent = 'Arrêt demandé. La demande en cours est annulée.';
        }
        catch (error) {
            $('studio-message').textContent = error.message;
        }
        controls();
    };
    function action(label, handler, primary = false) {
        const result = document.createElement('button');
        result.type = 'button';
        result.className = 'btn' + (primary ? ' btn-primary' : '');
        result.textContent = label;
        result.onclick = handler;
        return result;
    }
    function renderCreations() {
        const list = $('studio-creations');
        list.replaceChildren();
        if (!creations.length) {
            const item = document.createElement('li');
            item.className = 'note';
            item.textContent = 'Pas encore de création. Enregistre une proposition ou importe un fichier .json.';
            list.append(item);
        }
        for (const creation of creations) {
            const item = document.createElement('li');
            item.className = 'studio-creation panel card bg-base-100';
            const title = document.createElement('h3');
            title.textContent = deleting === creation.id ? `Supprimer « ${creation.name} » ?` : creation.name;
            const meta = document.createElement('p');
            meta.className = 'note';
            meta.textContent = deleting === creation.id ? 'Cette action est définitive.' : `${creation.step_count} étape${creation.step_count > 1 ? 's' : ''} · ${new Date(creation.created_at).toLocaleDateString('fr-FR')}`;
            const actions = document.createElement('div');
            actions.className = 'feature-actions';
            let focusTarget = null;
            if (deleting === creation.id) {
                const confirm = action('Supprimer', async () => {
                    if (storing)
                        return;
                    storing = true;
                    controls();
                    try {
                        await api('/api/studio/creations/delete', { id: creation.id });
                        deleting = null;
                        await refreshCreations();
                        $('studio-creations-message').textContent = 'Création supprimée.';
                        $('studio-import').focus();
                    }
                    catch (error) {
                        $('studio-creations-message').textContent = error.message;
                    }
                    finally {
                        storing = false;
                        controls();
                    }
                });
                const cancel = action('Annuler', () => { deleting = null; renderCreations(); });
                actions.append(confirm, cancel);
                focusTarget = cancel;
            }
            else {
                const play = action('Jouer', async () => {
                    if (!playable())
                        return;
                    const id = ++requestId;
                    pending = true;
                    controls();
                    try {
                        await api('/api/studio/creations/play', { id: creation.id });
                        if (id === requestId) {
                            status.program = { active: true };
                            $('studio-creations-message').textContent = 'Séquence lancée.';
                        }
                    }
                    catch (error) {
                        if (id === requestId)
                            $('studio-creations-message').textContent = error.message;
                    }
                    finally {
                        if (id === requestId) {
                            pending = false;
                            controls();
                        }
                    }
                }, true);
                play.dataset.studioPlay = creation.id;
                play.disabled = !playable();
                const download = document.createElement('a');
                download.className = 'btn';
                download.textContent = 'Exporter';
                download.href = '/api/studio/creations/' + encodeURIComponent(creation.id) + '.json';
                download.download = 'creation-' + creation.id + '.json';
                actions.append(play, download, action('Supprimer', () => { deleting = creation.id; renderCreations(); }));
            }
            item.append(title, meta, actions);
            list.append(item);
            focusTarget?.focus();
        }
    }
    async function refreshCreations() {
        try {
            creations = await api('/api/studio/creations');
            renderCreations();
        }
        catch (error) {
            $('studio-creations-message').textContent = error.message;
        }
    }
    $('studio-import').onclick = () => input('studio-import-file').click();
    input('studio-import-file').onchange = async () => {
        const file = input('studio-import-file').files?.[0];
        if (!file || storing)
            return;
        storing = true;
        controls();
        try {
            if (!file.name.toLowerCase().endsWith('.json'))
                throw new Error('Choisis un fichier .json.');
            if (file.size > 65536)
                throw new Error('Fichier trop volumineux (64 Kio au plus).');
            const item = await api('/api/studio/creations/import', { json: await file.text() });
            await refreshCreations();
            $('studio-creations-message').textContent = `« ${item.name} » importée. Rien n’a été lancé.`;
        }
        catch (error) {
            $('studio-creations-message').textContent = error.message;
        }
        finally {
            input('studio-import-file').value = '';
            storing = false;
            controls();
        }
    };
    window.sequenceStudio = {
        cancelPending() { requestId++; pending = false; status.llm = { running: false }; invalidate(); $('studio-message').textContent = 'Demande annulée.'; },
        renderStatus(next) {
            status = next;
            const run = next.program || {};
            $('studio-run-status').textContent = run.active ? `${run.reason || 'Séquence en cours.'}${run.step ? ` · Étape ${run.step} sur ${run.total_steps}` : ''}` : run.reason || '';
            [...$('studio-plan-steps').children].forEach((item, index) => {
                item.classList.toggle('studio-step-done', index < (run.results?.length || 0));
                if (run.active && index === (run.step || 1) - 1)
                    item.setAttribute('aria-current', 'step');
                else
                    item.removeAttribute('aria-current');
            });
            controls();
        },
        offline() { status = { phase: 'disconnected' }; controls(); }
    };
    api('/api/llm').then(result => setEngine(result, true)).catch(() => {
        $('llm-availability').textContent = 'Aucun assistant n’est disponible sur cet ordinateur.';
        controls();
    });
    void refreshCreations();
})();
