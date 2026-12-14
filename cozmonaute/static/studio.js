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
            throw new Error(result.error || t("The console could not process the request."));
        return result;
    }
    function busy() { return pending || !!status.llm?.running || !!status.program?.active || !!status.game?.active || !!status.navigation?.active; }
    function playable() { return status.phase === 'connected' && !busy() && !storing; }
    function controls() {
        const analyzing = pending || !!status.llm?.running;
        button('studio-run').disabled = !engine?.available || busy() || saving || !$('studio-request').value.trim();
        i18nText(button('studio-run'), () => analyzing ? t("Preparing steps…") : t("Suggest steps"));
        $('studio-request').disabled = busy();
        for (const example of document.querySelectorAll('[data-studio-example]'))
            example.disabled = busy();
        $('studio-stop').hidden = !analyzing && !status.program?.active;
        button('llm-save').disabled = analyzing || saving;
        button('studio-launch').disabled = !proposal || !playable();
        button('studio-save').disabled = !proposal || storing || saved;
        i18nText(button('studio-save'), () => saved ? t("Saved to my creations") : t("Save to my creations"));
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
        const colors = { red: t("red"), green: t("green"), blue: t("blue"), white: t("white"), off: t("off") };
        const cube = step.cube ? `cube ${step.cube}` : 'cube';
        switch (step.op) {
            case 'drive': return t("{p0} · {p1} s · wheels {p2} / {p3} mm/s", { p0: step.left === step.right ? step.left >= 0 ? t("Move forward") : t("Move backward") : step.left < step.right ? t("Turn left") : t("Turn right"), p1: step.ms / 1000, p2: step.left, p3: step.right });
            case 'head': return t("Turn head to {p0}°", { p0: step.degrees });
            case 'lift': return t("Move arm to {p0} mm", { p0: step.mm });
            case 'speech': return t("Say \"{p0}\"", { p0: step.text });
            case 'search_face': return t("Search for a face · up to {p0} s", { p0: step.ms / 1000 });
            case 'wait_face': return t("Wait for a face · up to {p0} s", { p0: step.ms / 1000 });
            case 'wait_tap': return t("Wait for a tap on {cube} · up to {p1} s", { cube: cube, p1: step.ms / 1000 });
            case 'wait': return t("Wait {p0} s", { p0: step.ms / 1000 });
            case 'backpack': return t("Backpack lights: {p0}", { p0: colors[step.color] });
            case 'cube': return t("{cube} lights: {p1}", { cube: cube, p1: colors[step.color] });
            case 'face':
            case 'sound': return t("Play {p0} \"{p1}\"", { p0: step.op === 'face' ? t("the expression") : t("the sound"), p1: { 'rea:bonjour': t("Hello"), 'rea:curieux': t("Curious"), 'rea:reveil': t("Wake-up"), 'rea:sommeil': t("Sleep") }[step.name] || step.name });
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
        i18nText($('llm-availability'), () => result.available ? '' : t("No assistant is available on this computer."));
        if (fill) {
            select('llm-provider').value = result.config.provider;
            select('llm-api-type').value = result.config.api_type;
            input('llm-base-url').value = result.config.base_url;
            input('llm-model').value = result.config.model;
            input('llm-api-key').value = '';
            i18nAttribute(input('llm-api-key'), 'placeholder', () => result.has_api_key ? t("Saved key · leave empty to keep it") : t("Optional for a local server"));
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
        i18nText($('llm-config-status'), () => t("Saving…"));
        const config = { provider: select('llm-provider').value, api_type: select('llm-api-type').value,
            base_url: input('llm-base-url').value, model: input('llm-model').value };
        if (input('llm-clear-key').checked)
            config.api_key = '';
        else if (input('llm-api-key').value)
            config.api_key = input('llm-api-key').value;
        try {
            setEngine(await api('/api/llm', config), true);
            i18nText($('llm-config-status'), () => t("Settings saved."));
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
        i18nText($('studio-message'), () => t("The assistant is preparing steps for {p0}…", { p0: robotName() }));
        try {
            const result = await api('/api/studio/plan', { text: $('studio-request').value });
            if (id !== requestId)
                return;
            proposal = result.program;
            saved = false;
            showPlan(proposal);
            i18nText($('studio-message'), () => t("Proposal ready. Check the steps before running."));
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
            i18nText($('studio-message'), () => t("Sequence started."));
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
            i18nText($('studio-message'), () => t("\"{p0}\" saved to my creations.", { p0: item.name }));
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
            i18nText($('studio-message'), () => t("Stop requested. The current request is cancelled."));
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
            i18nText(item, () => t("No creations yet. Save a proposal or import a .json file."));
            list.append(item);
        }
        for (const creation of creations) {
            const item = document.createElement('li');
            item.className = 'studio-creation panel card bg-base-100';
            const title = document.createElement('h3');
            i18nText(title, () => deleting === creation.id ? t("Delete \"{p0}\"?", { p0: creation.name }) : creation.name);
            const meta = document.createElement('p');
            meta.className = 'note';
            i18nText(meta, () => deleting === creation.id ? t("This action is permanent.") : t('{steps} · {date}', { steps: creation.step_count === 1 ? t('1 step') : t('{count} steps', { count: creation.step_count }), date: new Date(creation.created_at).toLocaleDateString(uiLanguage) }));
            const actions = document.createElement('div');
            actions.className = 'feature-actions';
            let focusTarget = null;
            if (deleting === creation.id) {
                const confirm = action(t("Delete creation"), async () => {
                    if (storing)
                        return;
                    storing = true;
                    controls();
                    try {
                        await api('/api/studio/creations/delete', { id: creation.id });
                        deleting = null;
                        await refreshCreations();
                        i18nText($('studio-creations-message'), () => t("Creation deleted."));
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
                const cancel = action(t("Cancel"), () => { deleting = null; renderCreations(); });
                actions.append(confirm, cancel);
                focusTarget = cancel;
            }
            else {
                const play = action(t("Play"), async () => {
                    if (!playable())
                        return;
                    const id = ++requestId;
                    pending = true;
                    controls();
                    try {
                        await api('/api/studio/creations/play', { id: creation.id });
                        if (id === requestId) {
                            status.program = { active: true };
                            i18nText($('studio-creations-message'), () => t("Sequence started."));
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
                i18nText(download, () => t("Export"));
                download.href = '/api/studio/creations/' + encodeURIComponent(creation.id) + '.json';
                download.download = 'creation-' + creation.id + '.json';
                actions.append(play, download, action(t("Delete creation"), () => { deleting = creation.id; renderCreations(); }));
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
                throw new Error(t("Choose a .json file."));
            if (file.size > 65536)
                throw new Error(t("File too large (64 KiB maximum)."));
            const item = await api('/api/studio/creations/import', { json: await file.text() });
            await refreshCreations();
            i18nText($('studio-creations-message'), () => t("\"{p0}\" imported. Nothing was started.", { p0: item.name }));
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
        cancelPending() { requestId++; pending = false; status.llm = { running: false }; invalidate(); i18nText($('studio-message'), () => t("Request cancelled.")); },
        renderStatus(next) {
            status = next;
            const run = next.program || {};
            i18nText($('studio-run-status'), () => run.active ? `${run.reason || t("Sequence in progress.")}${run.step ? t(" · Step {p0} of {p1}", { p0: run.step, p1: run.total_steps }) : ''}` : run.reason || '');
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
        i18nText($('llm-availability'), () => t("No assistant is available on this computer."));
        controls();
    });
    onLanguageChange(() => { if (proposal)
        showPlan(proposal); renderCreations(); controls(); void refreshCreations(); });
    void refreshCreations();
})();
