"use strict";
// Elements of the page, looked up by id; the type parameter says what kind of element it is.
const $ = (id) => document.getElementById(id);
const $button = (id) => $(id);
const $input = (id) => $(id);
const $select = (id) => $(id);
function cubeName(value) { return String(value || 'Cube').replace(/^Block_/i, '').replace(/LightCube\s*(\d+)/i, 'Cube $1'); }
let connected = false, camera = false, active = null;
let driveTimer = null, cameraTimer = null;
let imageUrl = null;
let canStop = false;
let vision = false, autonomy = false, searching = false;
let companion = false;
let gameActive = false, programActive = false, gamePending = false;
let listening = false;
let currentName = 'Cozmo';
function robotName() { return currentName; }
let dismissedRobotError = '';
let errorSource = null;
let lastStatus = { phase: 'disconnected' };
let restFeedbackTimer = null;
let restFeedback = '';
let restPending = false;
let restWasActive = false;
let cameraFeedGeneration = 0;
let cameraFeedInFlight = null;
let cameraStopPending = false;
let cameraEffectsTimer = null;
let cameraWipeUntil = 0;
let cameraStatusAt = 0;
let voiceSaving = false;
let cubeSignature = '';
let activeView = 'companion';
let heroOpensGames = false;
let connectionPending = false;
let errorTimer = null;
// A refused command is shown for a moment, never until the page is reloaded.
function showCommandError(message) {
    errorSource = 'command';
    $('error').textContent = message;
    $('error').hidden = false;
    if (errorTimer)
        clearTimeout(errorTimer);
    errorTimer = setTimeout(() => { if (errorSource === 'command') {
        $('error').hidden = true;
        errorSource = null;
    } }, 8000);
}
async function post(path, data = {}, options = {}) {
    try {
        const res = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) });
        const body = await res.json();
        if (!res.ok)
            throw Error(String(body.error || 'La commande a échoué.').replace(/\bCozmo\b/g, () => currentName));
        return body;
    }
    catch (err) {
        if (!options.localError)
            showCommandError(err.message);
        throw err;
    }
}
function report(promise) { promise.catch(() => { }); }
window.consolePost = post;
async function connectRobot() {
    if (connectionPending)
        return;
    connectionPending = true;
    $('error').hidden = true;
    $button('hero-action').disabled = true;
    try {
        await post('/api/connect');
        await poll();
    }
    catch (_) { /* post displays the connection error. */ }
    finally {
        connectionPending = false;
    }
}
let heroRun = connectRobot;
$('hero-action').onclick = () => { if (!connectionPending && heroRun)
    return heroRun(); };
$('disconnect').onclick = () => { stop(); report(post('/api/disconnect').then(() => window.sequenceStudio?.cancelPending())); };
$('stop').onclick = () => stop(true);
$('charger-exit').onclick = () => { $('error').hidden = true; report(post('/api/command/drive_off_charger')); };
$('charger-return').onclick = () => { $('error').hidden = true; report(post('/api/command/return_to_charger')); };
function renderCharger(s, enabled) {
    // Odometry-only charger moves: both buttons are disabled while one runs; Arrêt interrupts them.
    const flags = s.telemetry?.status || 0, exit = s.charger_exit || {}, dock = s.docking || {}, search = s.charger_search || {};
    const busy = !!(exit.active || dock.active || search.active), onCharger = !!(flags & 0x1000), unsafe = !!(flags & (0x8 | 0x20));
    $button('charger-exit').disabled = !enabled || busy || !onCharger || unsafe;
    $button('charger-return').disabled = !enabled || busy || onCharger || unsafe || !dock.home_known;
    $('charger-status').textContent = exit.active ? 'Descente du chargeur…'
        : search.active ? 'Je cherche mon chargeur…'
            : search.state === 'failed' && !onCharger ? 'Je n’ai pas trouvé mon chargeur. Pose-moi dessus.'
                : dock.active ? (dock.phase === 'reverse' ? 'Marche arrière vers le chargeur…' : 'Approche du chargeur…')
                    : !onCharger && !dock.home_known && s.telemetry ? 'Retour impossible : position du chargeur inconnue (robot déplacé à la main ou parti d’ailleurs).'
                        : (dock.reason && dock.state !== 'idle') ? 'Retour au chargeur : ' + dock.reason + '.'
                            : (exit.reason && exit.state !== 'idle') ? 'Descente : ' + exit.reason + '.' : '';
}
function stop(force = false) {
    if (force)
        window.animationEditor?.cancel();
    const wasDriving = active !== null;
    active = null;
    clearInterval(driveTimer ?? undefined);
    driveTimer = null;
    document.querySelectorAll('[data-drive]').forEach(b => b.classList.remove('pressed'));
    if (canStop && force) {
        cameraStopPending = true;
        ++cameraFeedGeneration;
        report(post('/api/command/stop').then(() => { window.sequenceStudio?.cancelPending(); return poll(); }).finally(() => { cameraStopPending = false; }));
    }
    else if (canStop && wasDriving)
        report(post('/api/command/drive', { left: 0, right: 0 }));
}
function showView(view, updateUrl = true, settingsTab) {
    const oldCubes = view === 'cubes';
    if (oldCubes)
        view = 'jeux';
    if (!['companion', 'journal', 'teach', 'explore', 'jeux', 'studio', 'settings'].includes(view))
        view = 'companion';
    stop();
    activeView = view;
    configureWorkspace(activeView);
    $('hero-action').hidden = !heroRun || (activeView === 'companion' && ['Voir la partie', 'Voir la séquence'].includes($('hero-action').textContent || '')) || (activeView === 'jeux' && heroOpensGames);
    document.querySelectorAll('.activity-nav [data-view]').forEach(item => {
        const selected = item.dataset.view === (['journal', 'teach'].includes(view) ? 'companion' : view);
        item.classList.toggle('active', selected);
        if (selected)
            item.setAttribute('aria-current', 'page');
        else
            item.removeAttribute('aria-current');
    });
    document.querySelectorAll('[data-view-panel]').forEach(panel => {
        panel.hidden = panel.dataset.viewPanel !== view;
    });
    const link = $('settings-open');
    if (view === 'settings')
        link.setAttribute('aria-current', 'page');
    else
        link.removeAttribute?.('aria-current');
    if (updateUrl && window.history && window.location) {
        const path = view === 'settings' ? '/settings' + (settingsTab ? '#' + settingsTab : '') : '/#' + view;
        if (oldCubes)
            window.history.replaceState({ view }, '', path);
        else if (window.location.pathname + window.location.hash !== path)
            window.history.pushState({ view }, '', path);
        else
            window.history.replaceState({ view }, '', path);
    }
    if (view === 'settings')
        window.connectionSettings?.openTab(settingsTab || window.location?.hash?.slice(1));
    if (view === 'journal')
        window.memoryJournal?.refresh();
    if (lastStatus.phase !== 'disconnected') {
        renderHero(lastStatus);
        renderCameraFeed(!$('image').hidden);
    }
    if (updateUrl) {
        window.scrollTo?.({ top: 0 });
        document.querySelector('#view-' + view + ' h1')?.focus?.({ preventScroll: true });
    }
}
document.querySelectorAll('.activity-nav [data-view]').forEach(button => {
    button.addEventListener('click', () => {
        showView(button.dataset.view ?? 'companion');
        // Entering manual control should hand the keyboard to the drive pad.
        // Otherwise the focused navigation button correctly blocks shortcuts.
        if (activeView === 'explore') {
            document.querySelector('[data-drive="forward"]')?.focus?.({ preventScroll: true });
        }
    });
});
document.querySelectorAll('[data-view-link]').forEach(link => {
    link.addEventListener('click', event => { event.preventDefault(); showView(link.dataset.viewLink ?? 'companion', true, link.dataset.settingsTarget); });
});
window.addEventListener('popstate', event => showView(window.location?.pathname === '/settings' ? 'settings' : event.state?.view || window.location?.hash?.slice(1) || 'companion', false));
window.addEventListener('hashchange', () => {
    if (window.location.pathname !== '/settings') {
        const view = window.location.hash.slice(1);
        if (['companion', 'journal', 'teach', 'explore', 'cubes', 'jeux', 'studio'].includes(view))
            showView(view);
    }
});
function configureWorkspace(view) {
    $(view === 'companion' ? 'hero-slot-companion' : 'hero-slot-default').append($('robot-hero'));
    if (['companion', 'explore'].includes(view)) {
        $('camera-slot-' + view).append($('robot-panel'));
    }
    $('workspace').dataset.view = view;
}
configureWorkspace(activeView);
if (window.location?.pathname === '/settings')
    showView('settings', false);
else if (['companion', 'journal', 'teach', 'explore', 'cubes', 'jeux', 'studio'].includes(window.location?.hash?.slice(1)))
    showView(window.location.hash.slice(1));
function startDrive(direction) {
    if (!connected || gameActive || programActive || active === direction)
        return;
    clearInterval(driveTimer ?? undefined);
    active = direction;
    document.querySelectorAll('[data-drive]').forEach(b => b.classList.toggle('pressed', b.dataset.drive === direction));
    const send = () => { const v = Number($input('speed').value); const pairs = { forward: [v, v], backward: [-v, -v], left: [-v, v], right: [v, -v] }; if (active)
        report(post('/api/command/drive', { left: pairs[active][0], right: pairs[active][1] })); };
    send();
    driveTimer = setInterval(send, 180);
}
document.querySelectorAll('[data-drive]').forEach(button => {
    button.onpointerdown = event => { event.preventDefault(); button.setPointerCapture(event.pointerId); startDrive(button.dataset.drive); };
    button.onpointerup = () => stop();
    button.onpointercancel = () => stop();
    button.onlostpointercapture = () => stop();
});
const keys = { ArrowUp: 'forward', ArrowDown: 'backward', ArrowLeft: 'left', ArrowRight: 'right' };
// The microphone panel closes when touching anywhere else, like on Escape.
document.addEventListener('pointerdown', e => {
    const help = document.querySelector('.camera .voice-help');
    if (help?.open && e.target instanceof Node && !help.contains(e.target))
        help.open = false;
});
window.addEventListener('keydown', e => {
    const focused = document.activeElement;
    const controlFocused = ['INPUT', 'TEXTAREA', 'SELECT', 'SUMMARY', 'A'].includes(focused?.tagName ?? '')
        || focused?.tagName === 'BUTTON' && !focused.dataset.drive;
    if (e.key === 'Escape') {
        const help = document.querySelector('.camera .voice-help');
        if (help?.open) {
            help.open = false;
            help.querySelector('summary')?.focus();
        }
    }
    if (activeView === 'explore' && keys[e.key] && !controlFocused) {
        e.preventDefault();
        startDrive(keys[e.key]);
    }
});
window.addEventListener('keyup', e => { if (keys[e.key] === active) {
    e.preventDefault();
    stop();
} });
window.addEventListener('blur', () => stop());
document.addEventListener('visibilitychange', () => { if (document.hidden)
    stop(); });
for (const id of ['speed', 'head', 'lift'])
    $input(id).oninput = () => { $(id + '-value').textContent = $input(id).value; };
$input('volume').oninput = () => { $('volume-value').textContent = $input('volume').value + ' %'; };
$input('volume').onchange = () => report(post('/api/command/volume', { percent: Number($input('volume').value) }));
$input('head').onchange = () => report(post('/api/command/head', { degrees: Number($input('head').value) }));
$input('lift').onchange = () => report(post('/api/command/lift', { mm: Number($input('lift').value) }));
document.querySelectorAll('[data-color]').forEach(b => b.onclick = () => report(post('/api/command/lights', { color: b.dataset.color })));
$('camera').onclick = async () => {
    const enabled = !camera;
    try {
        await post('/api/command/camera', { enabled });
        camera = enabled;
        renderCamera();
    }
    catch (_) { }
};
$('camera-empty').onclick = async () => {
    if (!connected) {
        await connectRobot();
        return;
    }
    try {
        await post('/api/command/camera', { enabled: true });
        camera = true;
        renderCamera();
    }
    catch (_) { }
};
$('vision').onclick = async () => { try {
    await post('/api/command/vision', { enabled: !vision });
    if (!vision && !camera) {
        camera = true;
        renderCamera();
    }
}
catch (_) { } };
$button('autonomy').onclick = async () => {
    $button('autonomy').disabled = true;
    try {
        await post('/api/command/autonomy', { enabled: !autonomy });
        await poll();
    }
    catch (_) { /* post() displays the error */ }
    finally {
        $button('autonomy').disabled = !connected || gameActive || programActive || !vision;
    }
};
$button('search').onclick = async () => {
    $button('search').disabled = true;
    try {
        await post('/api/command/search', { enabled: !searching });
        await poll();
    }
    catch (_) { /* post() displays the error */ }
    finally {
        $button('search').disabled = !connected || gameActive || programActive || !vision || !autonomy;
    }
};
function batteryLabel(t) {
    if (!t)
        return '—';
    if (t.status & 0x1000)
        return t.charging ? 'En charge' : 'Sur le chargeur';
    return t.battery_percent == null ? '—' : '≈ ' + t.battery_percent + ' %';
}
function lowBattery(s) {
    const voltage = s.telemetry?.battery_voltage ?? 0;
    return voltage > 0 && voltage < (s.companion?.low_battery_voltage ?? 3.5);
}
function renderBattery(t, connected, s) {
    const badge = $('battery-badge');
    badge.hidden = !connected || !t;
    if (!t)
        return;
    const onCharger = !!(t.status & 0x1000), pct = t.battery_percent;
    $('battery-text').textContent = batteryLabel(t);
    badge.dataset.level = onCharger ? 'charging' : lowBattery(s) ? 'low' : pct == null ? 'unknown' : 'ok';
    $('battery-fill').style.width = (onCharger ? 100 : Math.max(4, pct ?? 0)) + '%';
    badge.title = `Batterie : ${t.battery_voltage.toFixed(2).replace('.', ',')} V` + (onCharger ? ' (chargeur)' : ' — pourcentage estimé');
}
function moodSentence(s) {
    const mood = s.companion?.mood;
    if (s.phase !== 'connected' || !mood)
        return 'Il prend ses marques.';
    const words = [];
    if ((mood.confiance ?? 0) > .3)
        words.push('confiant');
    else if ((mood.confiance ?? 0) < -.3)
        words.push('un peu hésitant');
    if ((mood.envie_de_jouer ?? 0) > .3)
        words.push('joueur');
    else if ((mood.sociabilite ?? 0) > .3)
        words.push('sociable');
    if ((mood.calme ?? 0) < -.3)
        words.push('un peu agité');
    else if ((mood.calme ?? 0) > .3)
        words.push('serein');
    const phrase = words.length > 1 ? words.slice(0, 2).join(' et ') + (words.length > 2 ? ', ' + words.slice(2).join(', ') : '') : words[0] || 'tranquille, à son rythme';
    return phrase.charAt(0).toUpperCase() + phrase.slice(1) + '.';
}
// Sa vie (docs/use_cases/a-naissance-quotidien.md) : son nom, sa naissance, l'invitation à faire connaissance.
function cozmoName(s) { return s.life?.name || (s.phase !== 'connected' ? currentName : 'Cozmo'); }
function birthDay(iso) { return new Date(iso).toLocaleDateString('fr-FR', { day: 'numeric', month: 'long', year: 'numeric' }); }
function openAcquaintance() {
    showView('teach');
    const details = $('face-enroll');
    details.open = true;
    $input('face-name').focus();
    $('enroll-status').textContent = vision ? `Regarde ${currentName} bien en face, puis enregistre ton visage.`
        : 'La détection doit être active : ouvre Explorer pour la réactiver.';
}
function renderLife(s) {
    const life = s.life, invite = !!(connected && life?.invite);
    $('life-invite').hidden = !invite;
    $('sense-birth').textContent = !life ? '—' : life.born_at ? 'Le ' + birthDay(life.born_at) : 'Pas encore né';
    if (!invite || !life)
        return;
    $('life-invite-title').textContent = life.name ? `${life.name} vient de naître` : 'Cozmo vient de naître';
    $('life-invite-name').hidden = !!life.name;
    $('life-invite-meet').hidden = !!life.known_faces;
}
$button('life-name-save').onclick = async () => {
    const name = $input('life-name').value.trim();
    if (!name) {
        $('life-invite-status').textContent = 'Écris d’abord son nom.';
        $input('life-name').focus();
        return;
    }
    $button('life-name-save').disabled = true;
    try {
        await post('/api/memory/name', { nom: name }, { localError: true });
        $('life-invite-status').textContent = `Il s’appelle maintenant ${name}. Fais connaissance : enregistre ton visage.`;
        await poll();
    }
    catch (error) {
        $('life-invite-status').textContent = error.message;
    }
    finally {
        $button('life-name-save').disabled = false;
    }
};
$button('life-meet').onclick = openAcquaintance;
let lifeActionPending = false;
let careFeedbackTimer = null;
let companionFeedback = '';
let cleanState = false;
function careFeedback(short, sentence) {
    companionFeedback = sentence;
    $('life-care-status').textContent = short;
    clearTimeout(careFeedbackTimer ?? undefined);
    renderHero(lastStatus);
    careFeedbackTimer = setTimeout(() => {
        companionFeedback = '';
        $('life-care-status').textContent = '';
        renderHero(lastStatus);
    }, 3500);
}
function restMessage(message) {
    restFeedback = message;
    careFeedback('', message);
    clearTimeout(restFeedbackTimer ?? undefined);
    restFeedbackTimer = setTimeout(() => { restFeedback = ''; renderCameraFeed(!$('image').hidden); }, 5000);
    renderCameraFeed(!$('image').hidden);
}
$button('mood-repos').onclick = async () => {
    const need = lastStatus.besoins?.repos?.valeur;
    if (need == null || need >= .7 || restPending || lastStatus.companion?.rest_return?.active)
        return;
    if (!connected) {
        restMessage('Il est hors ligne. Relie-le avant de le faire rentrer.');
        return;
    }
    if (lastStatus.companion?.stopped) {
        restMessage('Il est arrêté. Touche Reprendre avant de le faire rentrer.');
        return;
    }
    restPending = true;
    restFeedback = '';
    renderCameraFeed(!$('image').hidden);
    try {
        const reply = await post('/api/command/return_to_charger', { purpose: 'rest' }, { localError: true });
        if (!lastStatus.companion?.stopped)
            restMessage(reply.message || 'Il rentre se reposer');
        await poll();
    }
    catch (error) {
        if (!lastStatus.companion?.stopped)
            restMessage(error.message);
    }
    finally {
        restPending = false;
        renderCameraFeed(!$('image').hidden);
    }
};
$button('mood-jeu').onclick = () => showView('jeux');
$button('life-maintenance').onclick = async () => {
    if (lifeActionPending)
        return;
    if (cleanState) {
        careFeedback('Tout propre', `${currentName} est déjà tout propre.`);
        return;
    }
    lifeActionPending = true;
    $button('life-maintenance').disabled = true;
    try {
        await post('/api/memory/maintenance', {}, { localError: true });
        cleanState = true;
        cameraWipeUntil = Date.now() + 700;
        await poll();
        careFeedback('Nettoyé', `Merci ! ${currentName} est tout propre.`);
    }
    catch (error) {
        careFeedback('Soin non enregistré : ' + error.message, error.message);
    }
    finally {
        lifeActionPending = false;
        $button('life-maintenance').disabled = !connected;
    }
};
function renderSenses(s) {
    const life = s.vie;
    $('sense-age').textContent = life?.age ?? '—';
    $('sense-stage').textContent = life?.stade_label ?? '—';
    $('sense-stage-next').textContent = life?.explication ?? '';
    $('sense-day').textContent = life ? life.phase_label + (life.vacances ? ' · en vacances' : '') : '—';
    for (const name of ['repos', 'jeu', 'entretien']) {
        const need = s.besoins?.[name], known = !!need && Number.isFinite(need.valeur);
        const value = known ? Math.max(0, Math.min(1, need.valeur)) : 0;
        const level = known ? (value < .3 ? 'low' : value < .7 ? 'mid' : 'ok') : 'unknown';
        const states = { repos: ['épuisé', 'fatigué', 'reposé'], jeu: ['s’ennuie', 'envie de jouer', 'a bien joué'], entretien: ['très sale', 'à nettoyer', 'tout propre'] };
        const label = { repos: 'Repos', jeu: 'Jeu', entretien: 'Soins' }[name];
        const state = known ? states[name][value < .3 ? 0 : value < .7 ? 1 : 2] : 'état inconnu';
        const action = { repos: (level === 'low' || level === 'mid') ? 'Rentrer se reposer' : '', jeu: 'Ouvrir les jeux', entretien: level === 'ok' ? 'Vérifier ses soins' : 'Le déclarer nettoyé' }[name];
        const button = $button(name === 'entretien' ? 'life-maintenance' : 'mood-' + name);
        button.dataset.level = level;
        const accessible = `${label} : ${state}${action ? '. ' + action : ''}`;
        if (name === 'repos') {
            const moon = level === 'low' || level === 'mid';
            button.hidden = !moon;
            $('mood-repos-info').hidden = moon;
            $('mood-repos-info').setAttribute('aria-label', accessible);
            $('mood-repos-info').title = accessible;
            $('mood-repos-info').dataset.level = level;
        }
        button.setAttribute('aria-label', accessible);
        button.title = accessible;
        const symbol = name === 'repos' ? (level === 'low' ? 'sleep' : level === 'mid' ? 'moon' : 'sun') : name === 'jeu' ? 'game' : level === 'ok' ? 'clean' : 'drop';
        $('need-' + name + '-icon').setAttribute('href', '#mood-' + symbol);
    }
    cleanState = (s.besoins?.entretien?.valeur ?? 0) >= .7;
    $button('life-maintenance').disabled = lifeActionPending || s.phase !== 'connected' || !s.besoins;
}
const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
const recognizer = SpeechRecognition ? new SpeechRecognition() : null;
const localRecognition = !!recognizer && 'processLocally' in recognizer;
if (localRecognition)
    $('listen-privacy').textContent = 'La transcription reste sur cet appareil grâce à la reconnaissance locale du navigateur.';
function normalizeCall(text) {
    return text.toLowerCase().normalize('NFD').replace(/\p{M}/gu, '')
        .replace(/[^\p{L}\p{N}]+/gu, ' ').trim();
}
function isNameCall(text) {
    const words = ' ' + normalizeCall(text) + ' ';
    const name = normalizeCall(currentName);
    return (name !== '' && words.includes(' ' + name + ' '))
        || words.includes(' viens ') || words.includes(' on joue ');
}
function stopListening() {
    listening = false;
    recognizer?.stop();
    $('listen').textContent = 'Activer le micro';
    $('listen-status').textContent = 'Micro arrêté.';
}
if (recognizer) {
    // Prefer local transcription when the browser supports it.
    if (localRecognition)
        recognizer.processLocally = true;
    recognizer.lang = 'fr-FR';
    recognizer.interimResults = false;
    recognizer.continuous = false;
    recognizer.onresult = async (event) => {
        if (!listening || !connected)
            return;
        const text = event.results[0][0].transcript;
        const normalized = normalizeCall(text);
        $('listen-status').textContent = 'Entendu : ' + text;
        try {
            if (/\barrete\b|\bstop\b/.test(normalized))
                stop(true);
            else if (gameActive || programActive)
                $('listen-status').textContent += ' — attends la fin de l’activité.';
            else if (/\bcompagnon\b/.test(normalized))
                $('listen-status').textContent += ' — il reprend seul après l’activité.';
            else if (/\bcherche\b|\brecherche\b/.test(normalized)) {
                if (!vision)
                    await post('/api/command/vision', { enabled: true });
                if (!autonomy)
                    await post('/api/command/autonomy', { enabled: true });
                for (let i = 0; i < 12; i++) {
                    const frame = await fetch('/api/camera');
                    if (frame.ok)
                        break;
                    await new Promise(resolve => setTimeout(resolve, 500));
                }
                await post('/api/command/search', { enabled: true });
            }
            else if (/\bbonjour\b/.test(normalized))
                await post('/api/command/speech', { text: 'Bonjour !' });
            else if (isNameCall(text) && companion) {
                await post('/api/command/called_by_name');
                $('listen-status').textContent += ` — appel transmis à ${currentName}.`;
            }
            else if (isNameCall(text))
                $('listen-status').textContent += ' — attends la fin de sa pause pour l’appeler.';
            else
                $('listen-status').textContent += ' — commande non reconnue.';
        }
        catch (_) {
            $('listen-status').textContent += ' — commande non transmise.';
        }
    };
    recognizer.onerror = event => {
        listening = false;
        $('listen').textContent = 'Activer le micro';
        $('listen-status').textContent = localRecognition && event.error === 'language-not-supported'
            ? 'Reconnaissance locale indisponible : installe le français dans ton navigateur, puis réessaie.'
            : 'Micro indisponible : ' + event.error;
    };
    recognizer.onend = () => { listening = false; $('listen').textContent = 'Activer le micro'; };
}
$('listen').onclick = () => {
    if (listening) {
        stopListening();
        return;
    }
    if (!recognizer || !connected || gameActive || programActive)
        return;
    try {
        recognizer.start();
        listening = true;
        $('listen').textContent = 'Arrêter l’écoute';
        $('listen-status').textContent = 'À l’écoute…';
    }
    catch (_) {
        $('listen-status').textContent = 'Impossible de démarrer le micro.';
    }
};
// Face enrollment uses the existing local registration flow.
let enrollPending = false;
$('enroll').onclick = async () => {
    const name = $input('face-name').value.trim();
    if (!name) {
        $('enroll-status').textContent = 'Écris d’abord ton prénom.';
        $input('face-name').focus();
        return;
    }
    if (enrollPending)
        return;
    enrollPending = true;
    $button('enroll').disabled = true;
    $('enroll-status').textContent = companion ? `Regarde ${currentName} bien en face : il étudie ton visage…` : `Regarde ${currentName} bien en face…`;
    try {
        await post('/api/command/enroll_face', { name }, { localError: true });
        $('enroll-status').textContent = `${name} : visage retenu. ${currentName} te reconnaîtra quand il te verra.`;
    }
    catch (error) {
        $('enroll-status').textContent = error.message;
    }
    finally {
        enrollPending = false;
        await poll();
    }
};
$('clear-faces').onclick = () => { if (confirm('Effacer tous les visages enregistrés localement ?'))
    report(post('/api/command/clear_faces')); };
$('export-diagnostics').onclick = async () => {
    const button = $button('export-diagnostics');
    button.disabled = true;
    try {
        const response = await fetch('/api/diagnostics');
        if (!response.ok)
            throw Error('Diagnostic indisponible. Réessaie après le prochain état du robot.');
        const report = await response.json();
        const url = URL.createObjectURL(new Blob([JSON.stringify(report, null, 2)], { type: 'application/json' }));
        const link = document.createElement('a');
        link.href = url;
        link.download = 'cozmo-rea-diagnostic.json';
        link.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
    }
    catch (error) {
        showCommandError(error.message);
    }
    finally {
        button.disabled = false;
    }
};
const GAME_RULES = {
    feu_vert: ['Feu vert', 'Attends le vert, puis tapote le cube.'],
    memoire_cubes: ['Mémoire', 'Observe les lumières, puis tapote les cubes dans le même ordre.'],
};
let lastGameStatus = { phase: 'disconnected' };
let gameChoice = 'feu_vert';
let dismissedGame = null;
function gameSignature(game) {
    return JSON.stringify([game.name, game.state, game.preparation, game.results, game.score]);
}
async function leaveGame() {
    if (gameActive || gamePending) {
        try {
            await post('/api/command/game_stop');
            await poll();
        }
        catch (_) {
            return;
        }
    }
    dismissedGame = lastGameStatus.game || {};
    renderGame(lastGameStatus.game || {}, lastGameStatus.cubes || [], lastGameStatus);
}
$('game-back').onclick = leaveGame;
$('game-change').onclick = leaveGame;
function selectedGame() { return gameChoice; }
document.querySelectorAll('[data-game]').forEach(button => {
    button.onclick = () => {
        if (button.disabled || gameActive || gamePending)
            return;
        gameChoice = button.dataset.game || 'feu_vert';
        return startGame();
    };
});
async function startGame() {
    if (gameActive || gamePending) {
        // Stop remains available while the play request is in flight.
        try {
            await post('/api/command/game_stop');
        }
        catch (_) { /* post displays the error. */ }
        finally {
            await poll();
        }
        return;
    }
    if (programActive || !connected || $button('game-start').disabled)
        return;
    dismissedGame = null;
    gamePending = true;
    renderGame(lastGameStatus.game || {}, lastGameStatus.cubes || [], lastGameStatus);
    const level = $select('game-level').value;
    try {
        await post('/api/command/game_play', { name: selectedGame(),
            ...(selectedGame() === 'feu_vert' && level && level !== 'auto' ? { level: Number(level) } : {}) });
    }
    catch (_) { /* post displays the error. */ }
    finally {
        gamePending = false;
        await poll();
    }
}
$('game-start').onclick = startGame;
$('game-diagnose').onclick = async () => {
    if ($button('game-diagnose').disabled)
        return;
    gamePending = true;
    renderGame(lastGameStatus.game || {}, lastGameStatus.cubes || [], lastGameStatus);
    try {
        await post('/api/command/cubes_diagnostic', { explicit: true });
    }
    catch (_) { /* post displays the error. */ }
    finally {
        gamePending = false;
        await poll();
    }
};
function renderGame(game, cubes, status) {
    lastGameStatus = status;
    const preparation = game.preparation;
    const preparing = !!preparation && ['searching', 'connecting', 'blinking'].includes(preparation.state);
    const failed = preparation?.state === 'failed';
    const dismissed = dismissedGame && gameSignature(dismissedGame) === gameSignature(game);
    const finished = game.state === 'finished' && !preparing && !failed && !gamePending;
    const screen = gameActive || gamePending || preparing || (!dismissed && (failed || finished));
    const stateName = preparation?.name || game.name;
    if (!gamePending && screen && stateName && GAME_RULES[stateName])
        gameChoice = stateName;
    $('view-jeux').dataset.gameScreen = screen ? 'stage' : 'list';
    $('game-list').hidden = !!screen;
    $('game-screen').hidden = !screen;
    const name = selectedGame(), current = (game.name || 'feu_vert') === name;
    const shown = current && !(preparation && preparation.state !== 'ready') ? game : { state: 'idle' };
    $('game-stage').dataset.ending = String(!!finished && !(gameActive || gamePending || preparing));
    $('game-end-face').hidden = !finished || gamePending;
    $('game-title').textContent = GAME_RULES[name][0];
    $('game-rules').textContent = GAME_RULES[name][1];
    $('game-options').hidden = false;
    const multi = status.cubes_multi;
    $('game-cubes-diagnostic').textContent = multi?.last_result || '';
    $button('game-diagnose').disabled = !connected || gamePending || gameActive || programActive || !!multi?.diagnostic_running;
    const flags = status.telemetry?.status || 0;
    const who = cozmoName(status);
    const prerequisite = !connected ? `Relie ${who} pour jouer.`
        : status.companion?.stopped ? 'Touche Reprendre pour jouer après Arrêt.'
            : multi?.diagnostic_running ? 'Diagnostic de connexion en cours…'
                : !status.telemetry ? 'Attends les informations du robot.'
                    : status.lifecycle !== 'awake' ? `Attends que ${who} soit réveillé.`
                        : (flags & 0x20) ? `Pose ${who} pour jouer.`
                            : lowBattery(status) ? `Recharge ${cozmoName(status)} avant de jouer.`
                                : programActive ? 'Arrête la séquence avant de jouer.' : '';
    $('game-list-note').textContent = prerequisite || `${cozmoName(status)} prépare les cubes tout seul.`;
    const busy = gameActive || gamePending || preparing;
    document.querySelectorAll('[data-game]').forEach(button => { button.disabled = busy || !!prerequisite; });
    $button('game-start').disabled = !busy && !!prerequisite;
    $button('game-start').textContent = busy ? 'Arrêter la partie' : failed ? 'Réessayer' : 'Rejouer';
    $('game-change').hidden = busy || failed;
    $('game-check-cubes').hidden = !failed || busy;
    $('game-rules').hidden = !!finished || !!failed;
    $('game-score').hidden = !finished && !game.active;
    $('game-results').hidden = !finished;
    $('game-record').hidden = !finished;
    const used = $('game-used-cubes');
    used.hidden = !!finished || !!failed;
    const linked = cubes.find(cube => cube.object_id === game.object_id);
    const cubeSignature = JSON.stringify([name, preparing || gamePending, linked?.type]);
    if (used.dataset.cubes !== cubeSignature) {
        used.dataset.cubes = cubeSignature;
        used.replaceChildren();
        for (let index = 0; index < (name === 'memoire_cubes' ? 3 : 1); index++) {
            const cube = document.createElement('span');
            cube.className = preparing || gamePending ? 'blink' : '';
            const number = name === 'memoire_cubes' ? String(index + 1) : linked?.type?.match(/([123])$/)?.[1];
            cube.setAttribute('aria-label', number ? `Cube ${number}` : 'Cube utilisé');
            used.append(cube);
        }
    }
    $button('game-start').classList.toggle('btn-error', busy);
    $button('game-start').classList.toggle('btn-primary', !busy);
    const message = current && preparation && (preparing || preparation.state === 'failed') ? preparation.message
        : gamePending ? 'Préparation des cubes…' : shown.state === 'idle' ? prerequisite : shown.phrase || shown.reason || prerequisite;
    if ($('game-status').textContent !== message)
        $('game-status').textContent = message || '';
    $('game-status').dataset.phase = shown.state || 'idle';
    $('game-light-error').textContent = current ? game.light_error || '' : '';
    const progress = current && shown.round ? ` · Manche ${shown.round} sur ${shown.total_rounds || 1}` : '';
    const best = shown.best_ms == null ? '' : `Meilleur temps ${(shown.best_ms / 1000).toLocaleString('fr-FR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })} s · `;
    const record = status.progress?.levels?.[game.level ?? status.progress?.level ?? 0]?.best_score;
    $('game-record').textContent = name === 'feu_vert' ? [best.replace(/ · $/, ''), record == null ? '' : `Record ${record} / 6`].filter(Boolean).join(' · ')
        : `${shown.score || 0} suites retrouvées`;
    $('game-score').textContent = `${shown.score || 0} / ${shown.total_rounds || (name === 'feu_vert' ? 6 : 3)}${finished ? '' : ` réussis${progress}`}`;
    const results = $('game-results');
    results.replaceChildren();
    for (const result of game.results || []) {
        const item = document.createElement('li');
        const outcome = { hit: `Réussi · ${Math.round(result.elapsed_ms)} ms`, early: 'Trop tôt', miss: 'Délai écoulé', wrong: 'Autre cube', timeout: 'Délai écoulé' }[result.outcome] || 'Interrompu';
        const success = ['hit', 'success'].includes(result.outcome);
        const label = `Essai ${result.round} — ${success && result.outcome !== 'hit' ? 'Réussi' : outcome}`;
        item.className = success ? 'success' : 'miss';
        item.setAttribute('aria-label', label);
        item.title = label;
        item.textContent = success ? '✓' : '–';
        results.append(item);
    }
    renderProgress(status.progress || {}, game);
}
function renderProgress(progress, game) {
    const select = $select('game-level'), levels = progress.level_options || [];
    const current = levels[progress.level || 0];
    const signature = JSON.stringify([levels, progress.level]);
    if (select.dataset.options !== signature) {
        const previous = select.value || 'auto';
        select.dataset.options = signature;
        select.replaceChildren();
        const auto = document.createElement('option');
        auto.value = 'auto';
        auto.textContent = 'Automatique' + (current ? ' — ' + current.label : '');
        select.append(auto);
        for (const level of levels) {
            const option = document.createElement('option');
            option.value = String(level.level);
            option.textContent = `${level.label} · ${level.response_s.toLocaleString('fr-FR')} s`;
            select.append(option);
        }
        select.value = previous === 'auto' || levels.some(level => String(level.level) === previous) ? previous : 'auto';
    }
    select.disabled = gameActive || programActive || gamePending;
    $('game-level-note').textContent = game.active
        ? `Partie ${game.level_label} : ${game.response_s?.toLocaleString('fr-FR')} s pour répondre au vert.`
        : 'En automatique, deux scores de 5 ou 6 sur 6 raccourcissent le délai ; deux scores de 0 à 2 le prolongent. Le choix manuel ne modifie pas ce niveau.';
    const record = progress.levels?.[progress.level || 0];
    const best = record?.best_score == null ? '' : ` · Record à ce niveau : ${record.best_score}/6`;
    $('game-progress').textContent = progress.played
        ? `${progress.played} ${progress.played === 1 ? 'partie terminée' : 'parties terminées'} · Automatique : ${current?.label || 'Découverte'}${best}`
        : 'Aucune partie terminée. Les parties interrompues ne changent pas le niveau.';
    $('game-storage').textContent = ({ saved: 'Progression locale sur cet ordinateur.', pending: 'Enregistrement de la progression…',
        memory: 'Résultats conservés pour cette session.',
        error: 'Enregistrement impossible : résultats conservés pour cette session. Vérifie l’accès au dossier de données ; une nouvelle partie terminée réessaiera l’enregistrement.',
        blocked: 'Profil indisponible ou déjà ouvert : résultats conservés pour cette session. Ferme les autres consoles et vérifie le fichier de progression avant de relancer.' }[progress.storage ?? ''] || 'Résultats conservés pour cette session.')
        + (progress.recovered ? ' Une copie antérieure a été récupérée.' : '');
    const history = $('game-history');
    history.replaceChildren();
    const recent = (progress.recent || []).slice(-5).reverse();
    for (const [index, item] of recent.entries()) {
        const row = document.createElement('li');
        row.textContent = `Partie ${(progress.played ?? 0) - index} · ${levels[item.level]?.label || 'Niveau ' + item.level} : ${item.score}/6${item.automatic ? '' : ' · choix manuel'}`;
        history.append(row);
    }
    if (!recent.length) {
        const row = document.createElement('li');
        row.textContent = 'Aucune partie terminée.';
        history.append(row);
    }
}
const CUBE_COLORS = { red: ['Rouge', '#FF5A5F'], green: ['Vert', '#2FA866'], blue: ['Bleu', '#3B82F6'],
    white: ['Blanc', '#FFFFFF'], off: ['Éteint', ''] };
let cubeBlinking = {};
function cubeSlots(objects, cubes) {
    // Three slots, cube 1 to 3: connected, detected (asleep until connected) or not found.
    return [1, 2, 3].map(type => {
        const found = objects.filter(item => item.type_value === type)
            .sort((a, b) => Number(Boolean(b.saved)) - Number(Boolean(a.saved)));
        const link = cubes.find(cube => found.some(item => item.factory_id === cube.factory_id))
            || cubes.find(cube => String(cube.type || '').endsWith(String(type)));
        return { type, object: found[0], cube: link };
    });
}
function renderCubes(objects, cubes) {
    const now = Date.now();
    const signature = JSON.stringify([connected, gameActive, programActive, objects.map(x => [x.factory_id, x.type_value, x.connected, Boolean(x.saved)]),
        cubes, Object.keys(cubeBlinking).filter(id => cubeBlinking[Number(id)] > now)]);
    if (signature === cubeSignature)
        return;
    cubeSignature = signature;
    const busy = !connected || gameActive || programActive;
    const container = $('cube-controls');
    container.replaceChildren();
    const tiles = document.createElement('div');
    tiles.className = 'cube-tiles';
    for (const slot of cubeSlots(objects, cubes)) {
        const cube = slot.cube, object = slot.object;
        const tile = document.createElement('button');
        tile.type = 'button';
        tile.className = 'cube-tile';
        const face = document.createElement('i');
        face.className = 'cube-face';
        face.setAttribute('aria-hidden', 'true');
        // The cube's own symbol, drawn by the console from the local marker catalog (nothing shown without it).
        const symbol = document.createElement('b');
        symbol.className = 'cube-symbol';
        symbol.style.setProperty('--symbol', `url(/api/cube-symbol/${slot.type}.png)`);
        face.append(symbol);
        const name = document.createElement('span');
        name.className = 'cube-name';
        name.textContent = 'Cube ' + slot.type;
        const state = document.createElement('span');
        state.className = 'cube-state';
        if (cube) {
            const color = cube.color && CUBE_COLORS[cube.color] ? cube.color : 'off';
            const blinking = (cubeBlinking[cube.object_id] || 0) > now;
            tile.dataset.state = 'connected';
            if (CUBE_COLORS[color][1])
                tile.style.setProperty('--cube-color', CUBE_COLORS[color][1]);
            tile.classList.toggle('blinking', blinking);
            state.textContent = blinking ? 'Clignote' : 'Relié · ' + CUBE_COLORS[color][0].toLowerCase();
            tile.title = 'Faire clignoter le cube ' + slot.type;
            tile.disabled = busy;
            tile.onclick = () => {
                cubeBlinking[cube.object_id] = Date.now() + 2000;
                cubeSignature = null;
                renderCubes(objects, cubes);
                setTimeout(() => { cubeSignature = null; renderCubes(objects, cubes); }, 2100);
                report(post('/api/command/cube_blink', { object_id: cube.object_id }));
            };
        }
        else if (object) {
            tile.dataset.state = 'asleep';
            state.textContent = 'En veille · relier';
            tile.title = 'Relier le cube ' + slot.type + (cubes.length ? ' (remplace le cube relié)' : '');
            tile.disabled = busy;
            tile.onclick = () => report(post('/api/command/cube_connect', { factory_id: object.factory_id }));
        }
        else {
            tile.dataset.state = 'absent';
            state.textContent = 'Non relié';
            tile.disabled = true;
        }
        tile.append(face, name, state);
        tiles.append(tile);
    }
    container.append(tiles);
    for (const linked of cubes) {
        const swatches = document.createElement('div');
        swatches.className = 'cube-swatches';
        swatches.setAttribute('role', 'group');
        swatches.setAttribute('aria-label', 'Couleur du ' + cubeName(linked.type).replace(/^Cube/, 'cube'));
        for (const [color, [name, hex]] of Object.entries(CUBE_COLORS)) {
            const button = document.createElement('button');
            button.type = 'button';
            button.className = 'cube-swatch';
            if (hex)
                button.style.setProperty('--swatch', hex);
            else
                button.classList.add('cube-swatch-off');
            const label = color === 'off' ? 'Éteindre' : name;
            button.title = label;
            button.setAttribute('aria-label', label + ' · ' + cubeName(linked.type));
            button.setAttribute('aria-pressed', String((linked.color || 'off') === color));
            button.disabled = busy;
            button.onclick = () => report(post('/api/cubes/color', { object_id: linked.object_id, color }).then(() => poll()));
            swatches.append(button);
        }
        const label = document.createElement('p');
        label.className = 'note';
        label.textContent = cubeName(linked.type) + ' · couleur mémorisée';
        container.append(label, swatches);
    }
}
async function loadCatalog() {
    try {
        const r = await fetch('/api/catalog');
        if (!r.ok)
            throw Error('Catalogue indisponible');
        const data = await r.json();
        // media.js loads after app.js (both deferred); keep the data until it is ready.
        window.mediaCatalog = data;
        window.mediaBrowser?.load(data);
    }
    catch (_) {
        $('error').textContent = 'Impossible de charger les ressources.';
        $('error').hidden = false;
    }
}
function needLevel(value) {
    return value == null || !Number.isFinite(value) || value >= .7 ? 'ok' : value < .3 ? 'low' : 'mid';
}
function cameraEffectState(s, now = Date.now()) {
    const elapsed = Math.max(0, (now - cameraStatusAt) / 1000);
    const priority = s.companion?.stopped ? 'stopped'
        : ['on_back', 'upside_down'].includes(s.companion?.orientation || '') ? 'back'
            : s.camera_effects?.shaken ? 'shaken' : lowBattery(s) ? 'battery' : 'normal';
    const reward = s.camera_effects?.reward;
    const available = s.phase === 'connected' && priority === 'normal';
    return {
        priority: s.companion?.stopped ? 'stopped' : s.phase === 'connected' ? priority : 'normal',
        rest: available ? needLevel(s.besoins?.repos?.valeur) : 'ok',
        play: available ? needLevel(s.besoins?.jeu?.valeur) : 'ok',
        care: available ? needLevel(s.besoins?.entretien?.valeur) : 'ok',
        evening: available && ['soiree', 'nuit'].includes(s.vie?.phase || ''),
        reward: available && reward && reward.remaining_s > elapsed ? reward.kind : '',
        boxes: available && s.vision?.enabled ? (s.vision.boxes || []).filter(box => box.name && box.remaining_s > elapsed) : [],
        wipe: available && now < cameraWipeUntil,
    };
}
function renderCameraEffects(live) {
    const state = cameraEffectState(lastStatus);
    const on = activeView === 'companion';
    const feed = $('companion-feed');
    feed.dataset.effect = on ? state.priority : 'normal';
    feed.dataset.rest = on ? state.rest : 'ok';
    feed.dataset.play = on ? state.play : 'ok';
    feed.dataset.care = on ? state.care : 'ok';
    feed.dataset.evening = String(on && state.evening);
    feed.dataset.reward = on ? state.reward : '';
    feed.dataset.wipe = String(on && state.wipe);
    feed.dataset.live = String(live);
    const frames = $('camera-faces');
    frames.replaceChildren();
    if (on && live)
        for (const box of state.boxes) {
            if (![box.x, box.y, box.width, box.height].every(Number.isFinite))
                continue;
            const frame = document.createElement('span');
            frame.className = 'camera-face';
            frame.style.left = `${100 * box.x}%`;
            frame.style.top = `${100 * box.y}%`;
            frame.style.width = `${100 * box.width}%`;
            frame.style.height = `${100 * box.height}%`;
            const name = document.createElement('span');
            name.textContent = box.name;
            frame.append(name);
            frames.append(frame);
        }
    clearTimeout(cameraEffectsTimer ?? undefined);
    const remaining = [lastStatus.camera_effects?.reward?.remaining_s, ...(lastStatus.vision?.boxes || []).map(box => box.remaining_s)]
        .filter((value) => value != null)
        .map(value => value * 1000 - (Date.now() - cameraStatusAt));
    if (state.wipe)
        remaining.push(cameraWipeUntil - Date.now());
    const next = remaining.filter(value => value > 0);
    if (next.length)
        cameraEffectsTimer = setTimeout(() => renderCameraFeed(!$('image').hidden), Math.min(...next) + 10);
    return on ? state : null;
}
function renderCameraFeed(live) {
    const state = renderCameraEffects(live);
    $('camera-dot').classList.toggle('on', live);
    const returning = restPending || lastStatus.companion?.rest_return?.active;
    const status = !connected ? (restFeedback || 'Hors ligne')
        : lastStatus.companion?.stopped ? (activeView === 'companion' && restFeedback.includes('Reprendre') ? restFeedback : 'Arrêté')
            : state?.priority === 'back' ? 'Sur le dos'
                : state?.priority === 'shaken' ? 'Étourdi'
                    : returning && activeView === 'companion' ? 'Il rentre se reposer'
                        : activeView === 'companion' && (lastStatus.companion?.rest_return?.error || restFeedback) ? lastStatus.companion?.rest_return?.error || restFeedback
                            : state?.priority === 'battery' ? 'Batterie faible'
                                : state?.reward === 'win' ? 'Gagné !' : state?.reward === 'hearts' ? 'Il est content'
                                    : lastStatus.lifecycle === 'asleep' ? 'Endormi' : live ? (lastStatus.vision?.name ? 'Il voit ' + lastStatus.vision.name : 'En direct') : 'En pause';
    $('camera-status').textContent = status;
    const label = `${status}. ${camera ? 'Désactiver' : 'Activer'} la caméra`;
    $('camera').setAttribute('aria-label', label);
    $('camera').title = label;
    $('image').hidden = !live;
    $('camera-empty').hidden = live;
}
function renderCamera() {
    ++cameraFeedGeneration;
    renderCameraFeed(false);
    clearInterval(cameraTimer ?? undefined);
    cameraTimer = camera ? setInterval(loadImage, 300) : null;
}
async function loadImage() {
    if (!camera || document.hidden || (activeView === 'companion' && (cameraStopPending || lastStatus.companion?.stopped)))
        return;
    const generation = cameraFeedGeneration;
    if (cameraFeedInFlight === generation)
        return;
    cameraFeedInFlight = generation;
    // A request that never settles must not freeze the image: drop it and start afresh.
    const watchdog = setTimeout(() => { if (cameraFeedInFlight === generation) {
        ++cameraFeedGeneration;
        cameraFeedInFlight = null;
    } }, 5000);
    try {
        const res = await fetch('/api/camera');
        if (!camera || generation !== cameraFeedGeneration || (activeView === 'companion' && (cameraStopPending || lastStatus.companion?.stopped)))
            return;
        if (!res.ok) {
            renderCameraFeed(false);
            return;
        }
        const blob = await res.blob();
        if (!camera || generation !== cameraFeedGeneration || (activeView === 'companion' && (cameraStopPending || lastStatus.companion?.stopped)))
            return;
        const next = URL.createObjectURL(blob);
        $('image').src = next;
        $('camera-echo').src = next;
        renderCameraFeed(true);
        if (imageUrl)
            URL.revokeObjectURL(imageUrl);
        imageUrl = next;
    }
    catch (_) {
        if (camera && generation === cameraFeedGeneration && !cameraStopPending && !(activeView === 'companion' && lastStatus.companion?.stopped))
            renderCameraFeed(false);
    }
    finally {
        clearTimeout(watchdog);
        if (cameraFeedInFlight === generation)
            cameraFeedInFlight = null;
    }
}
// Les yeux du logo et du mode compagnon reprennent l'état du robot.
function robotMood(s) {
    if (s.phase !== 'connected')
        return s.phase === 'connecting' ? 'sleep' : 'off';
    if (['asleep', 'sleeping'].includes(s.lifecycle ?? ''))
        return 'sleep';
    const t = s.telemetry || {};
    if (((t.status ?? 0) & 0x1000) && t.charging)
        return 'charge';
    if (s.companion?.reacting || (s.vision?.enabled && s.vision.faces > 0))
        return 'happy';
    return 'awake';
}
function renderMood(mood) { for (const id of ['hero-eyes', 'camera-eyes'])
    $(id).dataset.state = mood; }
function heroState(s) {
    const who = cozmoName(s), life = s.life;
    const t = s.telemetry || {}, flags = t.status || 0, c = s.companion || {};
    const v = s.vision || {};
    const autoConnect = !!(s.auto_connect?.enabled && !s.auto_connect.paused);
    if (s.phase === 'connecting')
        return { title: `Connexion à ${who}…`, sub: 'Quelques secondes.', label: 'Connexion…' };
    if (s.phase === 'disconnecting')
        return { title: `${who} s’endort…`, sub: 'La liaison se ferme ensuite.', label: 'Déconnexion…' };
    if (s.phase !== 'connected') {
        return { title: { lost: 'Liaison perdue', error: 'Connexion impossible' }[s.phase] || `${who} n’est pas connecté`,
            sub: autoConnect ? 'Allume-le près de ce PC : la console se connecte dès qu’il répond sur son Wi-Fi.'
                : s.phase === 'lost' ? 'Vérifie le Wi-Fi de Cozmo avant de reconnecter.'
                    : 'Connecte ce PC au Wi-Fi de Cozmo, puis lance la connexion.',
            label: s.phase === 'error' ? 'Réessayer' : `Relier ${who}`, run: connectRobot };
    }
    if (c.stopped)
        return { title: `${who} est arrêté`, sub: 'Il reste immobile jusqu’à ta reprise.', label: 'Reprendre', run: () => report(post('/api/command/resume').then(poll)) };
    if (s.error && s.error !== dismissedRobotError)
        return { title: s.error, sub: '', label: 'Fermer', run: () => { dismissedRobotError = s.error || ''; $('error').hidden = true; renderHero(s); } };
    if (s.lifecycle === 'waking' && s.lifecycle_variant === 'birth')
        return { title: `${who} vient au monde…`, sub: 'Il ouvre les yeux pour la première fois et découvre sa tête, puis son bras, sans rouler. Arrêt l’interrompt : il la revivra plus tard.', label: 'Naissance…' };
    if (s.lifecycle === 'waking' && s.lifecycle_variant === 'reunion')
        return { title: `${who} se réveille doucement…`, sub: life?.reunion_days ? `Après ${Math.floor(life.reunion_days)} jours de repos, il prend son temps.` : 'Il prend son temps.', label: 'Réveil…' };
    if (s.lifecycle === 'waking')
        return { title: `${who} se réveille…`, sub: 'Il sera prêt dans un instant.', label: 'Réveil…' };
    if (s.lifecycle === 'sleeping')
        return { title: `${who} s’endort…`, sub: 'Il ferme les yeux.', label: 'Endormissement…' };
    if (s.lifecycle === 'asleep') {
        const charging = !!((s.telemetry?.status || 0) & 0x1000);
        return { title: `${who} dort`, sub: charging ? 'Il se recharge et se réveillera batterie pleine, ou si tu le soulèves.' : 'Il se réveille si tu le soulèves.',
            label: 'Le réveiller', run: () => report(post('/api/command/companion', { enabled: true })) };
    }
    const toCubes = () => showView('jeux');
    if (['searching', 'connecting', 'blinking'].includes(s.game?.preparation?.state || ''))
        return {
            title: 'Préparation du jeu', sub: s.game?.preparation?.message || '', label: 'Voir la partie', opensGames: true, run: toCubes
        };
    if (s.game?.preparation?.state === 'failed')
        return { title: 'Préparation interrompue', sub: s.game.preparation.message, label: 'Réessayer', opensGames: true, run: toCubes };
    if (s.game?.active)
        return { title: 'Partie en cours', sub: s.game.reason || 'Attends le vert, puis tapote le cube.', label: 'Voir la partie', opensGames: true, run: toCubes };
    if (s.program?.active)
        return { title: 'Séquence en cours', sub: 'Le bouton Arrêt l’interrompt à tout moment.', label: 'Voir la séquence', run: () => showView('studio') };
    const onCharger = !!(flags & 0x1000), dock = s.docking || {};
    const low = lowBattery(s);
    const title = (flags & 0x8) ? `${who} est dans tes bras`
        : v.enabled && v.name ? `${who} a reconnu ${v.name} !`
            : v.enabled && (v.faces ?? 0) > 0 ? `${who} t’a vu !`
                : onCharger ? (t.charging ? `${who} se recharge` : `${who} est sur son chargeur`)
                    : low ? `${who} est fatigué`
                        : c.enabled ? `${who} est avec toi` : `${who} est prêt`;
    const sub = s.charger_search?.state === 'failed' && !onCharger && !dock.active
        ? 'Je n’ai pas trouvé mon chargeur. Pose-moi dessus.'
        : c.enabled && c.reason ? c.reason
            : !c.enabled && life?.newborn ? 'Il va vivre sa naissance.'
                : low && !onCharger ? 'Sa batterie est basse : ramène-le à son chargeur.'
                    : 'Il est prêt à passer un moment avec toi.';
    if (life?.invite && !life.name)
        return { title, sub, label: 'Lui donner un nom', run: () => { showView('teach'); $input('life-name').focus(); } };
    if (life?.invite && !life.known_faces)
        return { title, sub, label: 'Faire connaissance', run: openAcquaintance };
    if (low && !onCharger && dock.home_known && !dock.active)
        return { title, sub, label: 'Retour au chargeur', run: () => report(post('/api/command/return_to_charger')) };
    return { title, sub, label: '' };
}
function renderHero(s) {
    const h = heroState(s), who = cozmoName(s);
    const actionable = !!h.run && !['Voir la partie', 'Voir la séquence'].includes(h.label);
    if (activeView === 'companion') {
        if (!actionable && s.phase === 'connected' && s.lifecycle === 'awake' && !s.game?.active && !s.program?.active && !lowBattery(s) && !(s.telemetry?.status && s.telemetry.status & (0x8 | 0x1000))) {
            h.title = s.vision?.name ? `${who} a reconnu ${s.vision.name} ! Touche la manette pour jouer.` : moodSentence(s);
        }
        if (companionFeedback && !s.companion?.stopped && !actionable)
            h.title = companionFeedback;
    }
    h.title = h.title.replace(/\bCozmo\b/g, () => who);
    h.sub = h.sub.replace(/\bCozmo\b/g, () => who);
    const flags = s.telemetry?.status || 0;
    const orientation = s.companion?.orientation;
    const posture = flags & 0x8 ? 'Dans tes bras' : { upside_down: 'À l’envers', on_back: 'Sur le dos', on_face: 'Sur le nez', on_left: 'Sur le côté', on_right: 'Sur le côté' }[orientation || ''];
    const context = [posture, flags & 0x1000 ? batteryLabel(s.telemetry) : lowBattery(s) ? 'Batterie basse' : ''].filter(Boolean).join(' · ');
    $('hero-context').textContent = context;
    $('hero-context').hidden = !context;
    $('robot-hero').hidden = ['journal', 'teach'].includes(activeView) && !s.companion?.stopped;
    if ($('hero-title').textContent !== h.title)
        $('hero-title').textContent = h.title;
    if ($('welcome-message').textContent !== h.sub)
        $('welcome-message').textContent = h.sub;
    if ($('hero-action').textContent !== h.label)
        $('hero-action').textContent = h.label;
    heroRun = h.run || null;
    heroOpensGames = !!h.opensGames;
    $('hero-action').hidden = !heroRun || (activeView === 'companion' && ['Voir la partie', 'Voir la séquence'].includes($('hero-action').textContent || '')) || (activeView === 'jeux' && heroOpensGames);
    $button('hero-action').disabled = connectionPending || !h.run;
}
async function poll() {
    try {
        const s = await (await fetch('/api/status')).json();
        lastStatus = s;
        const was = connected;
        connected = s.phase === 'connected';
        if (!s.error) {
            dismissedRobotError = '';
            if (errorSource === 'status') {
                $('error').hidden = true;
                errorSource = null;
            }
        }
        cameraStatusAt = Date.now();
        const restActive = !!s.companion?.rest_return?.active;
        if (restActive || restWasActive)
            restFeedback = '';
        restWasActive = restActive;
        $('workspace').dataset.online = String(connected);
        $('workspace').dataset.stopped = String(!!s.companion?.stopped);
        $('camera-placeholder').textContent = 'Toucher pour voir par ses yeux';
        renderMood(robotMood(s));
        gameActive = !!s.game?.active || ['searching', 'connecting', 'blinking'].includes(s.game?.preparation?.state || '');
        programActive = !!s.program?.active;
        renderHero(s);
        if ((gameActive || programActive) && active !== null) {
            active = null;
            clearInterval(driveTimer ?? undefined);
            driveTimer = null;
            document.querySelectorAll('[data-drive]').forEach(button => button.classList.remove('pressed'));
        }
        canStop = connected || s.phase === 'disconnecting';
        $('status').textContent = s.phase === 'connected' && { waking: 'Réveil…', sleeping: 'Endormissement…', asleep: 'Endormi' }[s.lifecycle ?? '']
            || { disconnected: 'Déconnecté', connecting: 'Connexion…', disconnecting: 'Endormissement…', connected: 'Connecté', lost: 'Liaison perdue', error: 'Connexion impossible' }[s.phase] || s.phase;
        $('dot').className = connected ? 'connected' : (s.phase === 'connecting' ? 'connecting' : '');
        $('dot').title = $('status').textContent;
        $('disconnect').hidden = !(connected || s.phase === 'connecting' || s.phase === 'error' || s.phase === 'lost');
        $input('ip').disabled = connected || s.phase === 'connecting' || s.phase === 'disconnecting';
        document.querySelectorAll('[data-command], [data-drive], [data-color]').forEach(el => el.disabled = !connected || gameActive || programActive);
        window.mediaBrowser?.setEnabled(connected && !gameActive && !programActive);
        $button('stop').disabled = !canStop;
        renderCharger(s, connected && !gameActive && !programActive);
        if (s.error && s.error !== dismissedRobotError) {
            errorSource = 'status';
            $('error').textContent = s.error;
            $('error').hidden = false;
        }
        if (was && !connected) {
            clearInterval(driveTimer ?? undefined);
            active = null;
            camera = false;
            renderCamera();
            if (listening)
                stopListening();
        }
        if (connected && camera !== !!s.camera) {
            camera = !!s.camera;
            renderCamera();
        }
        renderCameraFeed(camera && !$('image').hidden);
        $('firmware').textContent = 'Firmware ' + (s.firmware ?? '—');
        const firmware = s.firmware_details || {};
        $('firmware-detail').textContent = firmware.message || 'Métadonnées du firmware indisponibles.';
        $('firmware-build').textContent = firmware.build || 'Non annoncé';
        $('firmware-target').textContent = String(firmware.expected_version ?? '—');
        $('firmware-schema').textContent = { reference_match: 'Concordent avec la référence 2381', different: 'Diffèrent de la référence 2381', unknown: 'Non comparables' }[firmware.schema_relation ?? ''] || 'Non comparables';
        if (document.activeElement !== $('volume')) {
            $('volume-value').textContent = s.volume_percent == null ? 'Non réglé' : s.volume_percent + ' %';
            if (s.volume_percent != null)
                $input('volume').value = String(s.volume_percent);
        }
        vision = !!s.vision?.enabled;
        autonomy = !!s.vision?.autonomy;
        searching = !!s.vision?.searching;
        companion = !!s.companion?.enabled;
        currentName = cozmoName(s);
        $('listen-help').textContent = `Dis « ${currentName} », « viens » ou « on joue ? » pour l’appeler en mode compagnon. Aussi : « bonjour », « cherche », « compagnon » ou « arrête ».`;
        $button('listen').disabled = !listening && (!connected || gameActive || programActive || !recognizer);
        if (!recognizer)
            $('listen-status').textContent = 'Reconnaissance vocale indisponible dans ce navigateur.';
        renderGaze(s);
        renderSkills(s);
        $('companion-state').hidden = !!s.companion?.stopped || !s.companion?.pause_reason;
        $('companion-state').textContent = s.companion?.stopped ? 'Compagnon en pause après Arrêt'
            : !connected ? 'Le compagnon démarre dès la connexion'
                : s.lifecycle === 'asleep' ? 'Compagnon au repos'
                    : s.companion?.pause_reason ? `Compagnon en pause : ${s.companion.pause_reason}`
                        : companion && !s.companion?.paused ? 'Compagnon actif' : 'Compagnon en pause pendant l’activité';
        renderSenses(s);
        renderLife(s);
        document.querySelectorAll('[data-robot-name]').forEach(el => { el.textContent = currentName; });
        renderHands(s);
        renderVoice(s);
        window.animationEditor?.renderStatus(s);
        const detectedCubes = (s.objects || []).filter(item => [1, 2, 3].includes(item.type_value)).length;
        $('cube-summary').textContent = s.cubes?.length ? `${s.cubes.length} cube${s.cubes.length > 1 ? 's' : ''} connecté${s.cubes.length > 1 ? 's' : ''}.`
            : detectedCubes ? `${detectedCubes} cubes détectés.` : 'Secoue un cube pour le réveiller.';
        renderCubes(s.objects || [], s.cubes || []);
        renderGame(s.game || {}, s.cubes || [], s);
        window.sequenceStudio?.renderStatus(s);
        window.connectionSettings?.renderStatus(s);
        const events = $('events');
        events.replaceChildren();
        const seen = new Set();
        for (const item of (s.events || []).slice().reverse()) {
            const message = item.message.replace(/\bCozmo\b/g, () => currentName).trim();
            if (!message || seen.has(message))
                continue;
            seen.add(message);
            const li = document.createElement('li');
            li.textContent = message;
            events.append(li);
            if (seen.size >= 8)
                break;
        }
        if (!seen.size) {
            const li = document.createElement('li');
            li.textContent = 'Rien à signaler pour le moment.';
            events.append(li);
        }
        $('vision').textContent = vision ? 'Désactiver la détection' : 'Activer la détection';
        $('autonomy').textContent = autonomy ? 'Arrêter le suivi' : 'Suivre le visage';
        $button('autonomy').disabled = !connected || gameActive || programActive || !vision;
        $button('search').textContent = searching ? 'Arrêter la recherche' : 'Rechercher un visage';
        $button('search').disabled = !connected || gameActive || programActive || !vision || !autonomy;
        $('teach-face-status').textContent = !connected ? 'Relie ton compagnon pour faire connaissance.' : !vision ? 'Active la détection dans Explorer pour enregistrer ton visage.' : '';
        $button('enroll').disabled = $button('clear-faces').disabled = !connected || gameActive || programActive || !vision;
        if (enrollPending)
            $button('enroll').disabled = true;
        const faces = s.vision?.faces ?? 0, faceName = s.vision?.name, visionError = s.vision?.error;
        $('face-count').textContent = vision ? (faces + (faces === 1 ? ' visage détecté' : ' visages détectés')) : 'Détection inactive';
        if (vision && faceName)
            $('face-count').textContent += ' · ' + faceName + ' ?';
        $('tracking-status').textContent = !vision ? 'Active d’abord la détection.' : visionError ? 'Erreur de vision : ' + visionError : searching ? `Recherche active : ${currentName} balaie son environnement.` : s.vision?.search_reason || (autonomy ? (faces ? 'Suivi actif : la tête suit le visage en hauteur.' : 'Suivi actif : en attente d’un visage.') : 'Suivi désactivé.');
        const t = connected ? s.telemetry ?? null : null;
        $('battery').innerHTML = (t ? batteryLabel(t).replace(' %', '') + (t.battery_percent != null && !(t.status & 0x1000) ? ' <small>%</small>' : '') + ' <small>· ' + t.battery_voltage.toFixed(2) + ' V</small>' : '— <small>V</small>');
        renderBattery(t, connected, s);
        $('x').innerHTML = (t ? t.x_mm.toFixed(0) : '—') + ' <small>mm</small>';
        $('y').innerHTML = (t ? t.y_mm.toFixed(0) : '—') + ' <small>mm</small>';
        $('wheels').innerHTML = (t ? t.left_mmps.toFixed(0) + ' / ' + t.right_mmps.toFixed(0) : '—') + ' <small>mm/s</small>';
    }
    catch (_) {
        if (listening)
            stopListening();
        renderHands({ phase: 'disconnected' });
        renderGaze({ phase: 'disconnected' });
        renderSkills({ phase: 'disconnected' });
        renderMood('off');
        $('workspace').dataset.online = 'false';
        $('hero-title').textContent = 'Console inaccessible';
        $('welcome-message').textContent = 'Vérifie que la console tourne toujours sur ce PC, puis recharge la page.';
        $button('hero-action').disabled = true;
        heroRun = null;
        renderVoice({ phase: 'disconnected' });
        window.animationEditor?.renderStatus({ phase: 'disconnected' });
        window.animationEditor?.cancel();
        window.sequenceStudio?.offline();
        window.connectionSettings?.renderStatus({ phase: 'disconnected' });
        $('status').textContent = 'Console inaccessible';
        connected = false;
        canStop = false;
        clearInterval(driveTimer ?? undefined);
        active = null;
        document.querySelectorAll('[data-command], [data-drive], [data-color], #game-start, [data-game], #charger-exit, #charger-return, #life-maintenance').forEach(el => el.disabled = true);
    }
}
// Acquisition dates are supplied by the measured protocol, never inferred from a score.
const MOTOR_LABELS = {
    corps_head: 'Bouger sa tête', corps_lift: 'Bouger son bras', corps_wheels: 'Rouler sur un sol connu',
};
function renderSkills(s) {
    const list = $('journal-skills');
    list.replaceChildren();
    const skills = s.phase === 'connected' ? s.apprentissage?.competences || [] : [];
    for (const text of skills.length ? skills.map(row => MOTOR_LABELS[row.nom] || row.nom) : ['Il découvre encore ce qu’il sait faire.']) {
        const li = document.createElement('li');
        li.textContent = text;
        list.append(li);
    }
}
function renderGaze(s) {
    const gaze = connected ? s.regard : undefined;
    const target = { face: 'un visage', motion: 'un mouvement', cube: 'un cube' }[gaze?.target_kind || ''];
    const follower = { eyes: 'les yeux suivent', head: 'la tête suit', body: 'le corps se tourne', driving: 'il suit en roulant' }[gaze?.follower || ''];
    $('gaze-status').textContent = 'Il regarde : ' + (target || 'aucune cible signalée') + (follower ? ' · ' + follower : '') + '.';
}
// Hands use the session's enrollment state; only consent and command metadata leave the browser.
let handsState = {}, handsOnline = false, handsBusy = false;
let handsLesson = null;
function handsActions() {
    const kind = $select('hands-kind').value;
    const select = $select('hands-action');
    select.replaceChildren();
    const actions = kind === 'gesture' ? ['stop', 'viens', 'tourne']
        : ['BONJOUR', 'JOUER', 'ENCORE', 'FINI', 'STOP', 'OUI', 'NON', 'VIENS', 'DORMIR', 'BRAVO'];
    for (const value of ['recognize', ...actions]) {
        const option = document.createElement('option');
        option.value = value;
        option.textContent = value === 'recognize' ? 'Juste le reconnaître' : value;
        select.append(option);
    }
    select.value = 'recognize';
}
$select('hands-kind').onchange = handsActions;
handsActions();
function handsControls() {
    const ready = handsOnline && !handsBusy;
    const n = handsState.apprentissage?.demonstrations ?? 0;
    const lesson = !!handsLesson && !!handsState.apprentissage;
    for (const id of ['hands-person', 'hands-kind', 'hands-label', 'hands-action', 'hands-consent'])
        $input(id).disabled = handsBusy || lesson;
    $button('hands-start').disabled = !ready || !handsState.disponible || lesson;
    $button('hands-sample').disabled = !ready || !lesson || n >= 5;
    $button('hands-check').disabled = !ready || !lesson || n < 3 || handsState.apprentissage?.type !== 'sign';
    $button('hands-finish').disabled = !ready || !lesson || n < 3 ||
        (handsState.apprentissage?.type === 'sign' && !handsState.apprentissage.autoverifie);
    for (const id of ['hands-yes', 'hands-no'])
        $button(id).disabled = !ready;
    $button('hands-colour-save').disabled = !ready || !handsState.disponible || lesson;
}
async function handsCommand(action, data, message = '', feedback = 'hands-feedback') {
    if (handsBusy)
        return false;
    handsBusy = true;
    handsControls();
    try {
        await post('/api/hands/' + action, data, { localError: true });
        $(feedback).textContent = message;
        await poll();
        return true;
    }
    catch (error) {
        $(feedback).textContent = error.message;
        return false;
    }
    finally {
        handsBusy = false;
        handsControls();
    }
}
function handsIdentity(colour = false) {
    const person = $input('hands-person').value.trim();
    const consent = $input(colour ? 'colour-consent' : 'hands-consent').checked;
    if (!person || !consent)
        throw Error('Indique ton prénom et coche ton consentement avant l’apprentissage.');
    return { person, consent };
}
$button('hands-start').onclick = async () => {
    try {
        const identity = handsIdentity(), kind = $select('hands-kind').value;
        const label = $input('hands-label').value.trim();
        if (!label)
            throw Error('Indique le nom à apprendre.');
        const lesson = { ...identity, label, prefix: kind === 'gesture' ? 'gesture' : 'sign' };
        if (await handsCommand(lesson.prefix + '_enroll_start', { ...lesson, action: $select('hands-action').value }, 'Prêt : fais une première démonstration.'))
            handsLesson = lesson;
        handsControls();
    }
    catch (error) {
        $('hands-feedback').textContent = error.message;
    }
};
async function handsCapture(selfCheck) {
    if (handsBusy || !handsLesson)
        return;
    handsBusy = true;
    handsControls();
    const lesson = handsLesson;
    try {
        for (let seconds = 3; seconds > 0; seconds--) {
            $('hands-feedback').textContent = `${selfCheck ? 'Autovérification' : 'Démonstration'} : fais le mouvement… ${seconds}`;
            await new Promise(resolve => setTimeout(resolve, 1000));
            if (!handsOnline || !handsState.apprentissage)
                throw Error('Apprentissage interrompu. Recommence une séance.');
        }
        await post('/api/hands/' + lesson.prefix + '_enroll_sample', { ...lesson, consent: true, self_check: selfCheck }, { localError: true });
        $('hands-feedback').textContent = selfCheck ? 'Autovérification réussie. Tu peux terminer.' : 'Démonstration enregistrée. Relâche la main avant la suivante.';
        await poll();
    }
    catch (error) {
        $('hands-feedback').textContent = error.message;
    }
    finally {
        handsBusy = false;
        handsControls();
    }
}
$button('hands-sample').onclick = () => handsCapture(false);
$button('hands-check').onclick = () => handsCapture(true);
$button('hands-finish').onclick = async () => {
    if (!handsLesson)
        return;
    if (await handsCommand(handsLesson.prefix + '_enroll_finish', { ...handsLesson, consent: true }, 'Apprentissage mémorisé.')) {
        handsLesson = null;
        $input('hands-consent').checked = false;
        handsControls();
    }
};
for (const [id, yes] of [['hands-yes', true], ['hands-no', false]])
    $button(id).onclick = () => handsCommand('sign_confirm', { yes });
$button('hands-colour-save').onclick = async () => {
    try {
        const identity = handsIdentity(true), label = $input('hands-colour').value.trim();
        if (!label)
            throw Error('Indique la couleur à apprendre.');
        if (await handsCommand('colour_learn', { ...identity, label }, 'Montre-lui l’objet et garde-le immobile. Le vocabulaire apparaîtra après observation.', 'colour-feedback'))
            $input('colour-consent').checked = false;
    }
    catch (error) {
        $('colour-feedback').textContent = error.message;
    }
};
function renderHands(s) {
    handsOnline = s.phase === 'connected';
    handsState = s.mains || {};
    const h = handsState;
    if (!handsOnline || !h.apprentissage)
        handsLesson = null;
    $('hands-models').textContent = h.disponible ? 'Prêt à apprendre avec toi.' : 'Les gestes ne sont pas encore disponibles sur cet ordinateur.';
    $('hands-seen').textContent = h.dernier_signe ? `Dernier signe reconnu : ${h.dernier_signe}.`
        : h.geste ? `Il voit le geste « ${h.geste} ».`
            : h.mains_vues ? 'Il voit tes mains.' : '';
    $('hands-seen').hidden = !$('hands-seen').textContent;
    $('hands-confirmation').hidden = !handsOnline || !h.confirmation;
    $('hands-question').textContent = h.confirmation || '';
    if (h.apprentissage && !handsBusy)
        $('hands-feedback').textContent = `${h.apprentissage.nom} : ${h.apprentissage.demonstrations}/5 démonstrations (3 minimum).` + (h.apprentissage.autoverifie ? ' Autovérification réussie.' : '');
    const list = $('hands-vocabulary');
    list.replaceChildren();
    for (const [prefix, rows] of [['gesture', h.gestes || []], ['sign', h.signes || []]]) {
        for (const row of rows) {
            const li = document.createElement('li'), text = document.createElement('span');
            text.textContent = `${row.nom} · ${row.personne.replace(/^personne:/, '')} · ${row.action === 'recognize' ? 'juste le reconnaître' : row.action}`;
            const remove = document.createElement('button');
            remove.className = 'btn btn-sm';
            remove.textContent = 'Effacer ' + row.nom;
            remove.disabled = !handsOnline || handsBusy;
            remove.onclick = () => handsCommand(prefix + '_delete', { person: row.personne, label: row.nom }, 'Modèle effacé.');
            const relearn = document.createElement('button');
            relearn.className = 'btn btn-sm';
            relearn.textContent = 'Réapprendre ' + row.nom;
            relearn.disabled = !handsOnline || handsBusy || !!h.apprentissage;
            relearn.onclick = () => {
                $input('hands-person').value = row.personne.replace(/^personne:/, '');
                $input('hands-label').value = row.nom;
                $select('hands-kind').value = prefix;
                handsActions();
                $select('hands-action').value = row.action;
                $input('hands-consent').checked = false;
                $('hands-teach').open = true;
                $input('hands-consent').focus();
            };
            li.append(text, remove, relearn);
            list.append(li);
        }
    }
    if (!list.children.length)
        list.textContent = 'Aucun geste ni signe appris.';
    const colours = $('hands-colours');
    colours.replaceChildren();
    for (const row of h.couleurs || []) {
        const li = document.createElement('li'), text = document.createElement('span');
        text.textContent = `${row.nom} · ${row.personne.replace(/^personne:/, '')}`;
        const remove = document.createElement('button');
        remove.className = 'btn btn-sm';
        remove.textContent = 'Effacer ' + row.nom;
        remove.disabled = !handsOnline || handsBusy;
        remove.onclick = () => handsCommand('colour_delete', { person: row.personne, label: row.nom }, 'Couleur effacée.', 'colour-feedback');
        li.append(text, remove);
        colours.append(li);
    }
    if (!colours.children.length)
        colours.textContent = 'Aucune couleur apprise.';
    handsControls();
}
poll();
loadCatalog();
setInterval(poll, 800);
// His available words are observations; the interface never infers understanding.
$input('voice-vocalizations').onchange = async () => {
    voiceSaving = true;
    $input('voice-vocalizations').disabled = true;
    try {
        await post('/api/command/voice_settings', { vocalisations: $input('voice-vocalizations').checked }, { localError: true });
        $('voice-feedback').textContent = 'Réglage vocal enregistré.';
    }
    catch (error) {
        $('voice-feedback').textContent = error.message;
    }
    finally {
        voiceSaving = false;
        await poll();
    }
};
function renderVoice(s) {
    const v = s.voix, toggle = $input('voice-vocalizations');
    toggle.disabled = voiceSaving || !v;
    if (!voiceSaving && v)
        toggle.checked = v.vocalisations;
    $('journal-summary').textContent = [s.vie?.age, v ? `${v.vocabulaire} mot${v.vocabulaire > 1 ? 's' : ''}` : ''].filter(Boolean).join(' · ') || 'Son histoire et ses mots';
    const stages = { babillage: 'Babillage : des sons sans mots', mots_simples: 'Mots simples', prenoms: 'Prénoms connus', phrases_courtes: 'Phrases courtes' };
    $('voice-stage').textContent = v ? `${stages[v.stade] || v.stade} · ${v.vocabulaire} mot${v.vocabulaire > 1 ? 's' : ''} disponible${v.vocabulaire > 1 ? 's' : ''}` : 'Progression vocale indisponible.';
    const last = v?.derniere_parole;
    $('voice-last').textContent = last ? last.texte ? `Dernière parole : « ${last.texte} »` : `Dernier son : ${last.emotion || 'vocalisation'} (sans mots)` : 'Aucune parole signalée.';
    const list = $('voice-words');
    list.replaceChildren();
    for (const word of v?.mots || []) {
        const li = document.createElement('li');
        const date = word.depuis ? new Date(word.depuis) : null;
        li.textContent = `${word.texte} · ${date && Number.isFinite(date.getTime()) ? 'connu depuis le ' + date.toLocaleDateString('fr-FR') : 'date d’acquisition non renseignée'}`;
        list.append(li);
    }
    if (!list.children.length) {
        const li = document.createElement('li');
        li.textContent = v?.vocabulaire ? 'Détail du vocabulaire indisponible.' : 'Aucun mot disponible pour le moment.';
        list.append(li);
    }
}
