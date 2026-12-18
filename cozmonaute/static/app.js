"use strict";
// Elements of the page, looked up by id; the type parameter identifies the element type.
const $ = (id) => document.getElementById(id);
const $button = (id) => $(id);
const $input = (id) => $(id);
const $select = (id) => $(id);
function cubeName(value) { return String(value || 'Cube').replace(/^Block_/i, '').replace(/LightCube\s*(\d+)/i, 'Cube $1'); }
let connected = false, camera = false, active = null;
let driveTimer = null, cameraTimer = null;
let cameraFrameSeq = 0;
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
            throw Error(String(body.error || t("The command failed.")).replace(/\bCozmo\b/g, () => currentName));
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
// Realtime channel (docs/specs/realtime-channel.md). The server pushes the status and the camera frames over one WebSocket and takes
// the drive and Stop messages. Without it, or whenever it stops delivering, the page polls the HTTP API as before.
const LIVE_FRESH_MS = 3000;
let liveSocket = null, liveStatusAt = 0, liveFrameAt = 0, liveFailures = 0, fullStatusAt = 0;
// The pushed status is light (no memory, world, saved_cubes, cube_diagnostics; last events only). It is merged over the
// last known full status, which a slower HTTP refresh keeps current while the channel is fresh.
const FULL_STATUS_MS = 30000;
const LIVE_STATUS_DROPPED = ['memory', 'world', 'saved_cubes', 'cube_diagnostics'];
function mergeLiveStatus(light, previous) {
    const merged = { ...light }, before = previous;
    for (const key of LIVE_STATUS_DROPPED)
        if (!(key in light) && key in before)
            merged[key] = before[key];
    return merged;
}
let liveReconnect = null;
function liveBackoff(failures, random = Math.random) {
    return Math.min(30000, 1000 * 2 ** failures) * (0.5 + random() / 2);
}
function liveOpen() { return liveSocket?.readyState === 1; }
function liveFresh() { return liveOpen() && Date.now() - liveStatusAt < LIVE_FRESH_MS; }
function liveSend(message) {
    if (!liveOpen())
        return false;
    try {
        liveSocket.send(JSON.stringify(message));
        return true;
    }
    catch (_) {
        return false;
    }
}
function syncLiveCamera() { liveSend({ type: 'camera', enabled: camera && !document.hidden }); }
function scheduleLive() {
    if (liveReconnect)
        return;
    liveReconnect = setTimeout(() => { liveReconnect = null; connectLive(); }, liveBackoff(liveFailures++));
}
function connectLive() {
    if (typeof WebSocket === 'undefined' || liveSocket || !window.location)
        return;
    let socket;
    try {
        socket = new WebSocket((window.location.protocol === 'https:' ? 'wss://' : 'ws://') + window.location.host + '/api/live');
    }
    catch (_) {
        scheduleLive();
        return;
    }
    liveSocket = socket;
    socket.onopen = () => syncLiveCamera();
    socket.onmessage = event => {
        if (typeof event.data !== 'string') {
            showLiveFrame(event.data);
            return;
        }
        let message;
        try {
            message = JSON.parse(event.data);
        }
        catch (_) {
            return;
        }
        if (message.type === 'status' && message.data) {
            liveFailures = 0;
            liveStatusAt = Date.now();
            report(renderStatus(mergeLiveStatus(message.data, lastStatus)));
        }
        else if (message.type === 'error' && message.message && message.for !== 'camera') {
            showCommandError(message.message.replace(/\bCozmo\b/g, () => currentName));
        }
    };
    socket.onclose = () => {
        if (liveSocket !== socket)
            return;
        liveSocket = null;
        scheduleLive();
        report(poll()); // the panel keeps working on polling until the channel is back
    };
}
function showLiveFrame(blob) {
    if (!camera || document.hidden || (activeView === 'companion' && (cameraStopPending || lastStatus.companion?.stopped)))
        return;
    liveFrameAt = Date.now();
    showCameraBlob(blob);
}
// Driving goes over the channel while it is open and its status is fresh, else over HTTP (a half-open socket
// stays open but delivers nothing); the server applies the same checks to both.
function sendDrive(left, right) {
    if (!liveFresh() || !liveSend({ type: 'drive', left, right }))
        report(post('/api/command/drive', { left, right }));
}
function pollTick() {
    if (!liveFresh()) {
        report(poll());
        return;
    }
    if (Date.now() - fullStatusAt >= FULL_STATUS_MS) {
        fullStatusAt = Date.now();
        report(poll());
    }
    // Pushed status is flowing. A camera that stopped delivering shows as paused, as a failed fetch would.
    if (camera && !$('image').hidden && Date.now() - liveFrameAt > LIVE_FRESH_MS)
        renderCameraFeed(false);
}
document.addEventListener('visibilitychange', syncLiveCamera);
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
// One button, two states: Stop while running, Play (resume) while Stop is latched.
// Resume uses the same request as the former hero Resume action.
let resumeMode = false;
$('stop').onclick = () => { if (resumeMode)
    report(post('/api/command/resume').then(poll));
else
    stop(true); };
function renderStopButton(s) {
    const button = $button('stop');
    resumeMode = !!s && s.phase === 'connected' && !!s.companion?.stopped;
    button.disabled = resumeMode ? false : !canStop;
    button.classList.toggle('is-resume', resumeMode);
    button.dataset.state = resumeMode ? 'stopped' : 'running';
    i18nAttribute(button, 'aria-label', () => resumeMode ? t("Resume") : t("Stop"));
    i18nAttribute(button, 'title', () => resumeMode ? t("Resume") : t("Stop"));
}
$('charger-exit').onclick = () => { $('error').hidden = true; report(post('/api/command/drive_off_charger')); };
$('charger-return').onclick = () => { $('error').hidden = true; report(post('/api/command/return_to_charger')); };
function renderCharger(s, enabled) {
    // Odometry-only charger moves: both buttons are disabled while one runs; Stop interrupts them.
    const flags = s.telemetry?.status || 0, exit = s.charger_exit || {}, dock = s.docking || {}, search = s.charger_search || {};
    const busy = !!(exit.active || dock.active || search.active), onCharger = !!(flags & 0x1000), unsafe = !!(flags & (0x8 | 0x20));
    $button('charger-exit').disabled = !enabled || busy || !onCharger || unsafe;
    $button('charger-return').disabled = !enabled || busy || onCharger || unsafe || !dock.home_known;
    i18nText($('charger-status'), () => exit.active ? t("Leaving the charger…")
        : search.active ? t("I'm looking for my charger…")
            : search.state === 'failed' && !onCharger ? t("I couldn't find my charger. Put me on it.")
                : dock.active ? (dock.phase === 'reverse' ? t("Reversing towards the charger…") : t("Approaching the charger…"))
                    : !onCharger && !dock.home_known && s.telemetry ? t("Cannot return: charger position unknown (robot moved by hand or started elsewhere).")
                        : (dock.reason && dock.state !== 'idle') ? t('Return to charger: {reason}.', { reason: dock.reason })
                            : (exit.reason && exit.state !== 'idle') ? t('Leaving: {reason}.', { reason: exit.reason }) : '');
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
        // Stop leaves by two independent paths, the channel and plain HTTP: neither waits for the other.
        liveSend({ type: 'stop' });
        report(post('/api/command/stop').then(() => { window.sequenceStudio?.cancelPending(); return poll(); }).finally(() => { cameraStopPending = false; }));
    }
    else if (canStop && wasDriving)
        sendDrive(0, 0);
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
    $('hero-action').hidden = !heroRun || (activeView === 'companion' && [t("View game"), t("View sequence")].includes($('hero-action').textContent || '')) || (activeView === 'jeux' && heroOpensGames);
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
        sendDrive(pairs[active][0], pairs[active][1]); };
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
function batteryLabel(telemetry) {
    if (!telemetry)
        return '—';
    if (telemetry.status & 0x1000)
        return telemetry.charging ? t("Charging") : t("On the charger");
    return telemetry.battery_percent == null ? '—' : '≈ ' + telemetry.battery_percent + ' %';
}
function lowBattery(s) {
    const voltage = s.telemetry?.battery_voltage ?? 0;
    return voltage > 0 && voltage < (s.companion?.low_battery_voltage ?? 3.5);
}
function renderBattery(telemetry, connected, s) {
    const badge = $('battery-badge');
    badge.hidden = !connected || !telemetry;
    if (!telemetry)
        return;
    const onCharger = !!(telemetry.status & 0x1000), pct = telemetry.battery_percent;
    $('battery-text').textContent = batteryLabel(telemetry);
    badge.dataset.level = onCharger ? 'charging' : lowBattery(s) ? 'low' : pct == null ? 'unknown' : 'ok';
    $('battery-fill').style.width = (onCharger ? 100 : Math.max(4, pct ?? 0)) + '%';
    i18nAttribute(badge, 'title', () => t('Battery: {voltage} V', { voltage: telemetry.battery_voltage.toLocaleString(uiLanguage, { minimumFractionDigits: 2, maximumFractionDigits: 2 }) }) + (onCharger ? t(" (charger)") : t(" — estimated percentage")));
}
function moodSentence(s) {
    const mood = s.companion?.mood;
    if (s.phase !== 'connected' || !mood)
        return t("He's finding his feet.");
    const words = [];
    if ((mood.confiance ?? 0) > .3)
        words.push(t("confident"));
    else if ((mood.confiance ?? 0) < -.3)
        words.push(t("a little hesitant"));
    if ((mood.envie_de_jouer ?? 0) > .3)
        words.push(t("playful"));
    else if ((mood.sociabilite ?? 0) > .3)
        words.push(t("sociable"));
    if ((mood.calme ?? 0) < -.3)
        words.push(t("a little restless"));
    else if ((mood.calme ?? 0) > .3)
        words.push(t("calm"));
    const phrase = words.length > 1 ? words.slice(0, 2).join(t(" and ")) + (words.length > 2 ? ', ' + words.slice(2).join(', ') : '') : words[0] || t("quiet, at his own pace");
    return phrase.charAt(0).toUpperCase() + phrase.slice(1) + '.';
}
// His life: name, birth and invitation to get acquainted.
function cozmoName(s) { return s.life?.name || (s.phase !== 'connected' ? currentName : 'Cozmo'); }
function birthDay(iso) { return new Date(iso).toLocaleDateString(uiLanguage, { day: 'numeric', month: 'long', year: 'numeric' }); }
function openAcquaintance() {
    showView('teach');
    const details = $('face-enroll');
    details.open = true;
    $input('face-name').focus();
    i18nText($('enroll-status'), () => vision ? t("Look straight at {currentName}, then save your face.", { currentName: currentName })
        : t("Detection must be on: open Explore to enable it again."));
}
function renderLife(s) {
    const life = s.life, invite = !!(connected && life?.invite);
    $('life-invite').hidden = !invite;
    i18nText($('sense-birth'), () => !life ? '—' : life.born_at ? t('On {date}', { date: birthDay(life.born_at) }) : t("Not born yet"));
    if (!invite || !life)
        return;
    i18nText($('life-invite-title'), () => life.name ? t("{p0} has just been born", { p0: life.name }) : t("Cozmo has just been born"));
    $('life-invite-name').hidden = !!life.name;
    $('life-invite-meet').hidden = !!life.known_faces;
}
$button('life-name-save').onclick = async () => {
    const name = $input('life-name').value.trim();
    if (!name) {
        i18nText($('life-invite-status'), () => t("Enter his name first."));
        $input('life-name').focus();
        return;
    }
    $button('life-name-save').disabled = true;
    try {
        await post('/api/memory/name', { nom: name }, { localError: true });
        i18nText($('life-invite-status'), () => t("His name is now {name}. Get acquainted: save your face.", { name: name }));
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
    i18nText($('life-care-status'), () => messageText(short));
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
        restMessage(() => t("He's offline. Connect him before sending him home."));
        return;
    }
    if (lastStatus.companion?.stopped) {
        restMessage(() => t("He's stopped. Touch Play before sending him home."));
        return;
    }
    restPending = true;
    restFeedback = '';
    renderCameraFeed(!$('image').hidden);
    try {
        const reply = await post('/api/command/return_to_charger', { purpose: 'rest' }, { localError: true });
        if (!lastStatus.companion?.stopped)
            restMessage(() => reply.message || t("He's going home to rest"));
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
        careFeedback(() => t("All clean"), () => t("{currentName} is already all clean.", { currentName: currentName }));
        return;
    }
    lifeActionPending = true;
    $button('life-maintenance').disabled = true;
    try {
        await post('/api/memory/maintenance', {}, { localError: true });
        cleanState = true;
        cameraWipeUntil = Date.now() + 700;
        await poll();
        careFeedback(() => t("Cleaned"), () => t("Thank you! {currentName} is all clean.", { currentName: currentName }));
    }
    catch (error) {
        careFeedback(() => t('Care not saved: {error}', { error: error.message }), error.message);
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
    i18nText($('sense-day'), () => life ? life.phase_label + (life.vacances ? t(" · on holiday") : '') : '—');
    for (const name of ['repos', 'jeu', 'entretien']) {
        const need = s.besoins?.[name], known = !!need && Number.isFinite(need.valeur);
        const value = known ? Math.max(0, Math.min(1, need.valeur)) : 0;
        const level = known ? (value < .3 ? 'low' : value < .7 ? 'mid' : 'ok') : 'unknown';
        const states = { repos: [t("exhausted"), t("tired"), t("rested")], jeu: [t("bored"), t("wants to play"), t("has played well")], entretien: [t("very dirty"), t("needs cleaning"), t("clean")] };
        const state = known ? states[name][value < .3 ? 0 : value < .7 ? 1 : 2] : t("unknown state");
        const action = { repos: (level === 'low' || level === 'mid') ? t("Return home to rest") : '', jeu: t("Open games"), entretien: level === 'ok' ? t("Check his care") : t("Mark him as cleaned") }[name];
        const button = $button(name === 'entretien' ? 'life-maintenance' : 'mood-' + name);
        button.dataset.level = level;
        const accessible = ({ repos: () => t('Rest: {state}{action}', { state, action: action ? '. ' + action : '' }), jeu: () => t('Play: {state}{action}', { state, action: action ? '. ' + action : '' }), entretien: () => t('Care: {state}{action}', { state, action: action ? '. ' + action : '' }) })[name]();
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
    i18nText($('listen-privacy'), () => t("Transcription stays on this device using the browser's local recognition."));
function normalizeCall(text) {
    return text.toLowerCase().normalize('NFD').replace(/\p{M}/gu, '')
        .replace(/[^\p{L}\p{N}]+/gu, ' ').trim();
}
function isNameCall(text) {
    const words = ' ' + normalizeCall(text) + ' ';
    const name = normalizeCall(currentName);
    return (name !== '' && words.includes(' ' + name + ' '))
        || (uiLanguage === 'fr' ? words.includes(' viens ') || words.includes(' on joue ') : words.includes(' come ') || words.includes(' let s play '));
}
function stopListening() {
    listening = false;
    recognizer?.stop();
    i18nText($('listen'), () => t("Enable microphone"));
    i18nText($('listen-status'), () => t("Microphone stopped."));
}
if (recognizer) {
    // Prefer local transcription when the browser supports it.
    if (localRecognition)
        recognizer.processLocally = true;
    recognizer.lang = uiLanguage;
    recognizer.interimResults = false;
    recognizer.continuous = false;
    recognizer.onresult = async (event) => {
        if (!listening || !connected)
            return;
        const text = event.results[0][0].transcript;
        const normalized = normalizeCall(text);
        const renderHeard = (suffix = () => '') => i18nText($('listen-status'), () => t('Heard: {text}', { text }) + suffix());
        renderHeard();
        try {
            if (/\barrete\b|\bstop\b/.test(normalized))
                stop(true);
            else if (gameActive || programActive)
                renderHeard(() => t(" — wait for the activity to finish."));
            else if (/\bcompagnon\b|\bcompanion\b/.test(normalized))
                renderHeard(() => t(" — he resumes on his own after the activity."));
            else if (/\bcherche\b|\brecherche\b|\bsearch\b/.test(normalized)) {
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
            else if (/\bbonjour\b|\bhello\b/.test(normalized))
                await post('/api/command/speech', { text: t("Hello!") });
            else if (isNameCall(text) && companion) {
                await post('/api/command/called_by_name');
                renderHeard(() => t(" — call sent to {currentName}.", { currentName: currentName }));
            }
            else if (isNameCall(text))
                renderHeard(() => t(" — wait until his pause ends to call him."));
            else
                renderHeard(() => t(" — command not recognized."));
        }
        catch (_) {
            renderHeard(() => t(" — command not sent."));
        }
    };
    recognizer.onerror = event => {
        listening = false;
        i18nText($('listen'), () => t("Enable microphone"));
        i18nText($('listen-status'), () => localRecognition && event.error === 'language-not-supported'
            ? t("Local recognition unavailable: install English in your browser, then try again.")
            : t('Microphone unavailable: {error}', { error: event.error }));
    };
    recognizer.onend = () => { listening = false; i18nText($('listen'), () => t("Enable microphone")); };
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
        i18nText($('listen'), () => t("Stop listening"));
        i18nText($('listen-status'), () => t("Listening…"));
    }
    catch (_) {
        i18nText($('listen-status'), () => t("Could not start the microphone."));
    }
};
// Face enrollment uses the existing local registration flow.
let enrollPending = false;
$('enroll').onclick = async () => {
    const name = $input('face-name').value.trim();
    if (!name) {
        i18nText($('enroll-status'), () => t("Enter your first name first."));
        $input('face-name').focus();
        return;
    }
    if (enrollPending)
        return;
    enrollPending = true;
    $button('enroll').disabled = true;
    i18nText($('enroll-status'), () => companion ? t("Look straight at {currentName}: he's studying your face…", { currentName: currentName }) : t("Look straight at {currentName}…", { currentName: currentName }));
    try {
        await post('/api/command/enroll_face', { name }, { localError: true });
        i18nText($('enroll-status'), () => t("{name}: face saved. {currentName} will recognize you when he sees you.", { name: name, currentName: currentName }));
    }
    catch (error) {
        $('enroll-status').textContent = error.message;
    }
    finally {
        enrollPending = false;
        await poll();
    }
};
$('clear-faces').onclick = () => { if (confirm(t("Delete all locally saved faces?")))
    report(post('/api/command/clear_faces')); };
$('export-diagnostics').onclick = async () => {
    const button = $button('export-diagnostics');
    button.disabled = true;
    try {
        const response = await fetch('/api/diagnostics');
        if (!response.ok)
            throw Error(t("Diagnostics unavailable. Try again after the next robot update."));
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
function gameRules() {
    return {
        feu_vert: [t("Green Light"), t("Wait for green, then tap the cube.")],
        memoire_cubes: [t("Memory"), t("Watch the lights, then tap the cubes in the same order.")],
    };
}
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
    if (!gamePending && screen && stateName && gameRules()[stateName])
        gameChoice = stateName;
    $('view-jeux').dataset.gameScreen = screen ? 'stage' : 'list';
    $('game-list').hidden = !!screen;
    $('game-screen').hidden = !screen;
    const name = selectedGame(), current = (game.name || 'feu_vert') === name;
    const shown = current && !(preparation && preparation.state !== 'ready') ? game : { state: 'idle' };
    $('game-stage').dataset.ending = String(!!finished && !(gameActive || gamePending || preparing));
    $('game-end-face').hidden = !finished || gamePending;
    $('game-title').textContent = gameRules()[name][0];
    $('game-rules').textContent = gameRules()[name][1];
    $('game-options').hidden = false;
    const multi = status.cubes_multi;
    $('game-cubes-diagnostic').textContent = multi?.last_result || '';
    $button('game-diagnose').disabled = !connected || gamePending || gameActive || programActive || !!multi?.diagnostic_running;
    const flags = status.telemetry?.status || 0;
    const who = cozmoName(status);
    const prerequisite = !connected ? t("Connect {who} to play.", { who: who })
        : status.companion?.stopped ? t("Touch Play to play after Stop.")
            : multi?.diagnostic_running ? t("Connection diagnostics in progress…")
                : !status.telemetry ? t("Wait for the robot's information.")
                    : status.lifecycle !== 'awake' ? t("Wait until {who} is awake.", { who: who })
                        : (flags & 0x20) ? t("Put {who} down to play.", { who: who })
                            : lowBattery(status) ? t("Charge {p0} before playing.", { p0: cozmoName(status) })
                                : programActive ? t("Stop the sequence before playing.") : '';
    i18nText($('game-list-note'), () => prerequisite || t("{p0} prepares the cubes on his own.", { p0: cozmoName(status) }));
    const busy = gameActive || gamePending || preparing;
    document.querySelectorAll('[data-game]').forEach(button => { button.disabled = busy || !!prerequisite; });
    $button('game-start').disabled = !busy && !!prerequisite;
    i18nText($button('game-start'), () => busy ? t("Stop game") : failed ? t("Try again") : t("Play again"));
    $('game-change').hidden = busy || failed;
    $('game-check-cubes').hidden = !failed || busy;
    $('game-rules').hidden = !!finished || !!failed;
    $('game-score').hidden = !finished && !game.active;
    $('game-results').hidden = !finished;
    $('game-record').hidden = !finished;
    const used = $('game-used-cubes');
    used.hidden = !!finished || !!failed;
    const linked = cubes.find(cube => cube.object_id === game.object_id);
    const cubeSignature = JSON.stringify([uiLanguage, name, preparing || gamePending, linked?.type]);
    if (used.dataset.cubes !== cubeSignature) {
        used.dataset.cubes = cubeSignature;
        used.replaceChildren();
        for (let index = 0; index < (name === 'memoire_cubes' ? 3 : 1); index++) {
            const cube = document.createElement('span');
            cube.className = preparing || gamePending ? 'blink' : '';
            const number = name === 'memoire_cubes' ? String(index + 1) : linked?.type?.match(/([123])$/)?.[1];
            cube.setAttribute('aria-label', number ? t('Cube {number}', { number }) : t("Cube in use"));
            used.append(cube);
        }
    }
    $button('game-start').classList.toggle('btn-error', busy);
    $button('game-start').classList.toggle('btn-primary', !busy);
    const message = current && preparation && (preparing || preparation.state === 'failed') ? preparation.message
        : gamePending ? t("Preparing cubes…") : shown.state === 'idle' ? prerequisite : shown.phrase || shown.reason || prerequisite;
    if ($('game-status').textContent !== message)
        $('game-status').textContent = message || '';
    $('game-status').dataset.phase = shown.state || 'idle';
    $('game-light-error').textContent = current ? game.light_error || '' : '';
    const progress = current && shown.round ? t(" · Round {p0} of {p1}", { p0: shown.round, p1: shown.total_rounds || 1 }) : '';
    const best = shown.best_ms == null ? '' : t("Best time {p0} s · ", { p0: (shown.best_ms / 1000).toLocaleString(uiLanguage, { minimumFractionDigits: 2, maximumFractionDigits: 2 }) });
    const record = status.progress?.levels?.[game.level ?? status.progress?.level ?? 0]?.best_score;
    i18nText($('game-record'), () => name === 'feu_vert' ? [best.replace(/ · $/, ''), record == null ? '' : t("Best score {record} / 6", { record: record })].filter(Boolean).join(' · ')
        : t("{p0} sequences remembered", { p0: shown.score || 0 }));
    i18nText($('game-score'), () => `${shown.score || 0} / ${shown.total_rounds || (name === 'feu_vert' ? 6 : 3)}${finished ? '' : t(" successful{progress}", { progress: progress })}`);
    const results = $('game-results');
    results.replaceChildren();
    for (const result of game.results || []) {
        const item = document.createElement('li');
        const outcome = { hit: t("Success · {p0} ms", { p0: Math.round(result.elapsed_ms) }), early: t("Too early"), miss: t("Time's up"), wrong: t("Wrong cube"), timeout: t("Time's up") }[result.outcome] || t("Interrupted");
        const success = ['hit', 'success'].includes(result.outcome);
        const label = t("Attempt {p0} — {p1}", { p0: result.round, p1: success && result.outcome !== 'hit' ? t("Success") : outcome });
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
    const signature = JSON.stringify([uiLanguage, levels, progress.level]);
    if (select.dataset.options !== signature) {
        const previous = select.value || 'auto';
        select.dataset.options = signature;
        select.replaceChildren();
        const auto = document.createElement('option');
        auto.value = 'auto';
        i18nText(auto, () => t("Automatic") + (current ? ' — ' + current.label : ''));
        select.append(auto);
        for (const level of levels) {
            const option = document.createElement('option');
            option.value = String(level.level);
            option.textContent = `${level.label} · ${level.response_s.toLocaleString(uiLanguage)} s`;
            select.append(option);
        }
        select.value = previous === 'auto' || levels.some(level => String(level.level) === previous) ? previous : 'auto';
    }
    select.disabled = gameActive || programActive || gamePending;
    i18nText($('game-level-note'), () => game.active
        ? t("Game {p0}: {p1} s to respond to green.", { p0: game.level_label, p1: game.response_s?.toLocaleString(uiLanguage) })
        : t("In automatic mode, two scores of 5 or 6 out of 6 shorten the time; two scores of 0 to 2 extend it. A manual choice does not change this level."));
    const record = progress.levels?.[progress.level || 0];
    const best = record?.best_score == null ? '' : t(" · Best score at this level: {p0}/6", { p0: record.best_score });
    i18nText($('game-progress'), () => progress.played
        ? t('{games} · Automatic: {level}{best}', { games: progress.played === 1 ? t('1 game completed') : t('{count} games completed', { count: progress.played }), level: current?.label || t('Discovery'), best })
        : t("No completed games. Interrupted games do not change the level."));
    i18nText($('game-storage'), () => ({ saved: t("Progress saved locally on this computer."), pending: t("Saving progress…"),
        memory: t("Results kept for this session."),
        error: t("Could not save: results kept for this session. Check access to the data folder; saving will be tried again after the next completed game."),
        blocked: t("Profile unavailable or already open: results kept for this session. Close other consoles and check the progress file before restarting.") }[progress.storage ?? ''] || t("Results kept for this session."))
        + (progress.recovered ? t(" An earlier copy was recovered.") : ''));
    const history = $('game-history');
    history.replaceChildren();
    const recent = (progress.recent || []).slice(-5).reverse();
    for (const [index, item] of recent.entries()) {
        const row = document.createElement('li');
        i18nText(row, () => t('Game {number} · {level}: {score}/6{choice}', { number: (progress.played ?? 0) - index, level: levels[item.level]?.label || t('Level {number}', { number: item.level }), score: item.score, choice: item.automatic ? '' : t(' · manual choice') }));
        history.append(row);
    }
    if (!recent.length) {
        const row = document.createElement('li');
        i18nText(row, () => t("No completed games."));
        history.append(row);
    }
}
function cubeColors() {
    return { red: [t("Red"), '#FF5A5F'], green: [t("Green"), '#2FA866'], blue: [t("Blue"), '#3B82F6'],
        white: [t("White"), '#FFFFFF'], off: [t("Off"), ''] };
}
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
    const signature = JSON.stringify([uiLanguage, connected, gameActive, programActive, objects.map(x => [x.factory_id, x.type_value, x.connected, Boolean(x.saved)]),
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
        name.textContent = t('Cube {number}', { number: slot.type });
        const state = document.createElement('span');
        state.className = 'cube-state';
        if (cube) {
            const color = cube.color && cubeColors()[cube.color] ? cube.color : 'off';
            const blinking = (cubeBlinking[cube.object_id] || 0) > now;
            tile.dataset.state = 'connected';
            if (cubeColors()[color][1])
                tile.style.setProperty('--cube-color', cubeColors()[color][1]);
            tile.classList.toggle('blinking', blinking);
            i18nText(state, () => blinking ? t("Blinking") : t("Connected · ") + cubeColors()[color][0].toLowerCase());
            i18nAttribute(tile, 'title', () => t('Blink cube {number}', { number: slot.type }));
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
            i18nText(state, () => t("Asleep · connect"));
            i18nAttribute(tile, 'title', () => t('Connect cube {number}{replacement}', { number: slot.type, replacement: cubes.length ? t(' (replaces the connected cube)') : '' }));
            tile.disabled = busy;
            tile.onclick = () => report(post('/api/command/cube_connect', { factory_id: object.factory_id }));
        }
        else {
            tile.dataset.state = 'absent';
            i18nText(state, () => t("Not connected"));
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
        swatches.setAttribute('aria-label', t('Color of {cube}', { cube: cubeName(linked.type).replace(/^Cube/, 'cube') }));
        for (const [color, [name, hex]] of Object.entries(cubeColors())) {
            const button = document.createElement('button');
            button.type = 'button';
            button.className = 'cube-swatch';
            if (hex)
                button.style.setProperty('--swatch', hex);
            else
                button.classList.add('cube-swatch-off');
            const label = color === 'off' ? t("Turn off") : name;
            button.title = label;
            button.setAttribute('aria-label', label + ' · ' + cubeName(linked.type));
            button.setAttribute('aria-pressed', String((linked.color || 'off') === color));
            button.disabled = busy;
            button.onclick = () => report(post('/api/cubes/color', { object_id: linked.object_id, color }).then(() => poll()));
            swatches.append(button);
        }
        const label = document.createElement('p');
        label.className = 'note';
        i18nText(label, () => t('{cube} · saved color', { cube: cubeName(linked.type) }));
        container.append(label, swatches);
    }
}
async function loadCatalog() {
    try {
        const r = await fetch('/api/catalog');
        if (!r.ok)
            throw Error(t("Catalog unavailable"));
        const data = await r.json();
        // media.js loads after app.js (both deferred); keep the data until it is ready.
        window.mediaCatalog = data;
        window.mediaBrowser?.load(data);
    }
    catch (_) {
        i18nText($('error'), () => t("Could not load resources."));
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
    const rest = messageText(restFeedback);
    const state = renderCameraEffects(live);
    $('camera-dot').classList.toggle('on', live);
    const returning = restPending || lastStatus.companion?.rest_return?.active;
    const status = !connected ? (rest || t("Offline"))
        : lastStatus.companion?.stopped ? (activeView === 'companion' && rest === t("He's stopped. Touch Play before sending him home.") ? rest : t("Stopped"))
            : state?.priority === 'back' ? t("On his back")
                : state?.priority === 'shaken' ? t("Dizzy")
                    : returning && activeView === 'companion' ? t("He's going home to rest")
                        : activeView === 'companion' && (lastStatus.companion?.rest_return?.error || rest) ? lastStatus.companion?.rest_return?.error || rest
                            : state?.priority === 'battery' ? t("Low battery")
                                : state?.reward === 'win' ? t("Won!") : state?.reward === 'hearts' ? t("He's happy")
                                    : lastStatus.lifecycle === 'asleep' ? t("Asleep") : live ? (lastStatus.vision?.name ? t('He sees {name}', { name: lastStatus.vision.name }) : t("Live")) : t("Paused");
    $('camera-status').textContent = status;
    const label = t("{status}. {p1} camera", { status: status, p1: camera ? t("Disable") : t("Enable") });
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
    syncLiveCamera();
}
async function showCameraBlob(blob) {
    // Frames are decoded off the main thread and drawn to canvases: no object URL per frame.
    const seq = ++cameraFrameSeq, generation = cameraFeedGeneration;
    let bitmap;
    try {
        bitmap = await createImageBitmap(blob);
    }
    catch (_) {
        return;
    }
    // Stop, a stopped status or a camera restart during the decode discards the frame:
    // the same guard loadImage and showLiveFrame apply before handing the frame over.
    if (seq !== cameraFrameSeq || generation !== cameraFeedGeneration || !camera || document.hidden
        || (activeView === 'companion' && (cameraStopPending || lastStatus.companion?.stopped))) {
        bitmap.close();
        return;
    }
    for (const id of ['image', 'camera-echo']) {
        const canvas = $(id);
        if (canvas.width !== bitmap.width || canvas.height !== bitmap.height) {
            canvas.width = bitmap.width;
            canvas.height = bitmap.height;
        }
        const context = canvas.getContext('2d');
        if (context) {
            context.imageSmoothingEnabled = true;
            context.imageSmoothingQuality = 'high';
            context.drawImage(bitmap, 0, 0);
        }
    }
    bitmap.close();
    renderCameraFeed(true);
}
async function loadImage() {
    if (!camera || document.hidden || (activeView === 'companion' && (cameraStopPending || lastStatus.companion?.stopped)))
        return;
    if (liveFresh())
        return; // the frames are pushed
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
        showCameraBlob(blob);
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
// The logo and Companion eyes reflect the robot's state.
function robotMood(s) {
    if (s.phase !== 'connected')
        return s.phase === 'connecting' ? 'sleep' : 'off';
    if (['asleep', 'sleeping'].includes(s.lifecycle ?? ''))
        return 'sleep';
    const telemetry = s.telemetry || {};
    if (((telemetry.status ?? 0) & 0x1000) && telemetry.charging)
        return 'charge';
    if (s.companion?.reacting || (s.vision?.enabled && s.vision.faces > 0))
        return 'happy';
    return 'awake';
}
function renderMood(mood) { for (const id of ['hero-eyes', 'camera-eyes'])
    $(id).dataset.state = mood; }
function heroState(s) {
    const who = cozmoName(s), life = s.life;
    const telemetry = s.telemetry || {}, flags = telemetry.status || 0, c = s.companion || {};
    const v = s.vision || {};
    const autoConnect = !!(s.auto_connect?.enabled && !s.auto_connect.paused);
    if (s.phase === 'connecting')
        return { title: t("Connecting to {who}…", { who: who }), sub: t("A few seconds."), label: t("Connecting…") };
    if (s.phase === 'disconnecting')
        return { title: t("{who} is falling asleep…", { who: who }), sub: t("The connection then closes."), label: t("Disconnecting…") };
    if (s.phase !== 'connected') {
        return { title: { lost: t("Connection lost"), error: t("Could not connect") }[s.phase] || t("{who} is not connected", { who: who }),
            sub: autoConnect ? t("Turn him on near this PC: the console connects as soon as he responds on his Wi-Fi.")
                : s.phase === 'lost' ? t("Check Cozmo's Wi-Fi before reconnecting.")
                    : t("Connect this PC to Cozmo's Wi-Fi, then start the connection."),
            label: s.phase === 'error' ? t("Try again") : t("Connect {who}", { who: who }), run: connectRobot };
    }
    if (c.stopped)
        return { title: t("{who} is stopped", { who: who }), sub: t("He stays still until you touch Play."), label: '' };
    if (s.error && s.error !== dismissedRobotError)
        return { title: s.error, sub: '', label: t("Close"), run: () => { dismissedRobotError = s.error || ''; $('error').hidden = true; renderHero(s); } };
    if (s.lifecycle === 'waking' && s.lifecycle_variant === 'birth')
        return { title: t("{who} is being born…", { who: who }), sub: t("He opens his eyes for the first time and discovers his head, then his arm, without driving. Stop interrupts his birth: he will experience it again later."), label: t("Being born…") };
    if (s.lifecycle === 'waking' && s.lifecycle_variant === 'reunion')
        return { title: t("{who} is gently waking up…", { who: who }), sub: life?.reunion_days ? t("After {p0} days of rest, he's taking his time.", { p0: Math.floor(life.reunion_days) }) : t("He's taking his time."), label: t("Waking up…") };
    if (s.lifecycle === 'waking')
        return { title: t("{who} is waking up…", { who: who }), sub: t("He'll be ready in a moment."), label: t("Waking up…") };
    if (s.lifecycle === 'sleeping')
        return { title: t("{who} is falling asleep…", { who: who }), sub: t("He's closing his eyes."), label: t("Falling asleep…") };
    if (s.lifecycle === 'asleep') {
        const charging = !!((s.telemetry?.status || 0) & 0x1000);
        return { title: t("{who} is asleep", { who: who }), sub: charging ? t("He's charging and will wake up when his battery is full, or if you pick him up.") : t("He wakes up if you pick him up."),
            label: t("Wake him"), run: () => report(post('/api/command/companion', { enabled: true })) };
    }
    const toCubes = () => showView('jeux');
    if (['searching', 'connecting', 'blinking'].includes(s.game?.preparation?.state || ''))
        return {
            title: t("Preparing game"), sub: s.game?.preparation?.message || '', label: t("View game"), opensGames: true, run: toCubes
        };
    if (s.game?.preparation?.state === 'failed')
        return { title: t("Preparation interrupted"), sub: s.game.preparation.message, label: t("Try again"), opensGames: true, run: toCubes };
    if (s.game?.active)
        return { title: t("Game in progress"), sub: s.game.reason || t("Wait for green, then tap the cube."), label: t("View game"), opensGames: true, run: toCubes };
    if (s.program?.active)
        return { title: t("Sequence in progress"), sub: t("The Stop button interrupts it at any time."), label: t("View sequence"), run: () => showView('studio') };
    const onCharger = !!(flags & 0x1000), dock = s.docking || {};
    const low = lowBattery(s);
    const title = (flags & 0x8) ? t("{who} is in your arms", { who: who })
        : v.enabled && v.name ? t("{who} recognized {p1}!", { who: who, p1: v.name })
            : v.enabled && (v.faces ?? 0) > 0 ? t("{who} saw you!", { who: who })
                : onCharger ? (telemetry.charging ? t("{who} is charging", { who: who }) : t("{who} is on his charger", { who: who }))
                    : low ? t("{who} is tired", { who: who })
                        : c.enabled ? t("{who} is with you", { who: who }) : t("{who} is ready", { who: who });
    const sub = s.charger_search?.state === 'failed' && !onCharger && !dock.active
        ? t("I couldn't find my charger. Put me on it.")
        : c.enabled && c.reason ? c.reason
            : !c.enabled && life?.newborn ? t("He's about to experience his birth.")
                : low && !onCharger ? t("His battery is low: bring him back to his charger.")
                    : t("He's ready to spend some time with you.");
    if (life?.invite && !life.name)
        return { title, sub, label: t("Give him a name"), run: () => { showView('teach'); $input('life-name').focus(); } };
    if (life?.invite && !life.known_faces)
        return { title, sub, label: t("Get acquainted"), run: openAcquaintance };
    if (low && !onCharger && dock.home_known && !dock.active)
        return { title, sub, label: t("Return to charger"), run: () => report(post('/api/command/return_to_charger')) };
    return { title, sub, label: '' };
}
function renderHero(s) {
    const h = heroState(s), who = cozmoName(s);
    const actionable = !!h.run && ![t("View game"), t("View sequence")].includes(h.label);
    if (activeView === 'companion') {
        if (!actionable && s.phase === 'connected' && s.lifecycle === 'awake' && !s.game?.active && !s.program?.active && !lowBattery(s) && !(s.telemetry?.status && s.telemetry.status & (0x8 | 0x1000))) {
            h.title = s.vision?.name ? t("{who} recognized {p1}! Touch the gamepad to play.", { who: who, p1: s.vision.name }) : moodSentence(s);
        }
        if (companionFeedback && !s.companion?.stopped && !actionable)
            h.title = messageText(companionFeedback);
    }
    h.title = h.title.replace(/\bCozmo\b/g, () => who);
    h.sub = h.sub.replace(/\bCozmo\b/g, () => who);
    const flags = s.telemetry?.status || 0;
    const orientation = s.companion?.orientation;
    const posture = flags & 0x8 ? t("In your arms") : { upside_down: t("Upside down"), on_back: t("On his back"), on_face: t("On his face"), on_left: t("On his side"), on_right: t("On his side") }[orientation || ''];
    const context = [posture, flags & 0x1000 ? batteryLabel(s.telemetry) : lowBattery(s) ? t("Low battery") : ''].filter(Boolean).join(' · ');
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
    $('hero-action').hidden = !heroRun || (activeView === 'companion' && [t("View game"), t("View sequence")].includes($('hero-action').textContent || '')) || (activeView === 'jeux' && heroOpensGames);
    $button('hero-action').disabled = connectionPending || !h.run;
}
// The status comes from polling, or already fetched from the realtime channel.
async function poll() { await renderStatus(null); }
$('fist-bump-ack').onclick = () => {
    const episode = lastStatus?.companion?.episode;
    if (episode?.can_ack && episode.id) {
        $button('fist-bump-ack').disabled = true;
        report(post('/api/command/fist_bump_ack', { episode: episode.id }).finally(poll));
    }
};
async function renderStatus(pushed) {
    try {
        const revision = languageRequest, requestedAt = Date.now();
        const s = pushed ?? await (await fetch('/api/status')).json();
        // A status pushed while this request was in flight is newer than its answer.
        if (!pushed && liveStatusAt > requestedAt) {
            // Only the fields the light status leaves out are taken from the slower full answer.
            const heavy = Object.fromEntries(LIVE_STATUS_DROPPED.filter(key => key in s).map(key => [key, s[key]]));
            lastStatus = { ...lastStatus, ...heavy };
            return;
        }
        if (s.language && revision === languageRequest && !languagePending) {
            try {
                await setUILanguage(s.language);
            }
            catch (_) { /* Keep status usable if a catalog request fails. */ }
        }
        if (!pushed)
            fullStatusAt = Date.now();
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
        i18nText($('camera-placeholder'), () => t("Touch to see through his eyes"));
        renderMood(robotMood(s));
        gameActive = !!s.game?.active || ['searching', 'connecting', 'blinking'].includes(s.game?.preparation?.state || '');
        programActive = !!s.program?.active;
        renderHero(s);
        const canAck = connected && !s.companion?.stopped && !!s.companion?.episode?.can_ack;
        $button('fist-bump-ack').hidden = !canAck;
        $button('fist-bump-ack').disabled = !canAck;
        // Display-only invitation: games start from the Games page, never from a cube tap.
        const offer = connected && !s.companion?.stopped ? s.companion?.episode?.offer : null;
        const offerGame = offer && gameRules()[offer.game] ? offer.game : null;
        $('game-offer').hidden = !offerGame;
        if (offerGame)
            i18nText($('game-offer'), () => t("Cozmo invites you to play {game}: start it from the Games page.", { game: gameRules()[offerGame][0] }));
        if ((gameActive || programActive) && active !== null) {
            active = null;
            clearInterval(driveTimer ?? undefined);
            driveTimer = null;
            document.querySelectorAll('[data-drive]').forEach(button => button.classList.remove('pressed'));
        }
        canStop = connected || s.phase === 'disconnecting';
        i18nText($('status'), () => s.phase === 'connected' && { waking: t("Waking up…"), sleeping: t("Falling asleep…"), asleep: t("Asleep") }[s.lifecycle ?? '']
            || { disconnected: t("Disconnected"), connecting: t("Connecting…"), disconnecting: t("Falling asleep…"), connected: t("Connected"), lost: t("Connection lost"), error: t("Could not connect") }[s.phase] || s.phase);
        $('dot').className = connected ? 'connected' : (s.phase === 'connecting' ? 'connecting' : '');
        $('dot').title = $('status').textContent;
        $('disconnect').hidden = !(connected || s.phase === 'connecting' || s.phase === 'error' || s.phase === 'lost');
        $input('ip').disabled = connected || s.phase === 'connecting' || s.phase === 'disconnecting';
        document.querySelectorAll('[data-command], [data-drive], [data-color]').forEach(el => el.disabled = !connected || gameActive || programActive);
        window.mediaBrowser?.setEnabled(connected && !gameActive && !programActive);
        renderStopButton(s);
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
        i18nText($('firmware'), () => t('Firmware {version}', { version: s.firmware ?? '—' }));
        const firmware = s.firmware_details || {};
        i18nText($('firmware-detail'), () => firmware.message || t("Firmware metadata unavailable."));
        i18nText($('firmware-build'), () => firmware.build || t("Not reported"));
        $('firmware-target').textContent = String(firmware.expected_version ?? '—');
        i18nText($('firmware-schema'), () => ({ reference_match: t("Match reference 2381"), different: t("Differ from reference 2381"), unknown: t("Not comparable") }[firmware.schema_relation ?? ''] || t("Not comparable")));
        if (document.activeElement !== $('volume')) {
            i18nText($('volume-value'), () => s.volume_percent == null ? t("Not set") : s.volume_percent + ' %');
            if (s.volume_percent != null)
                $input('volume').value = String(s.volume_percent);
        }
        vision = !!s.vision?.enabled;
        autonomy = !!s.vision?.autonomy;
        searching = !!s.vision?.searching;
        companion = !!s.companion?.enabled;
        currentName = cozmoName(s);
        renderRobotCopies();
        i18nText($('listen-help'), () => t("Say \"{currentName}\", \"come\" or \"let's play\" to call him in Companion mode. Also: \"hello\", \"search\", \"companion\" or \"stop\".", { currentName: currentName }));
        $button('listen').disabled = !listening && (!connected || gameActive || programActive || !recognizer);
        if (!recognizer)
            i18nText($('listen-status'), () => t("Speech recognition unavailable in this browser."));
        renderGaze(s);
        renderSkills(s);
        const wheelsDisabled = s.companion?.wheels === false;
        $('companion-state').hidden = !!s.companion?.stopped || (!wheelsDisabled && !s.companion?.pause_reason);
        i18nText($('companion-state'), () => {
            if (s.companion?.stopped)
                return t("Companion paused after Stop");
            const notice = wheelsDisabled ? t("Companion wheels disabled.") : '';
            if (!s.companion?.pause_reason && notice)
                return notice;
            const state = !connected ? t("Companion starts as soon as he connects")
                : s.lifecycle === 'asleep' ? t("Companion resting")
                    : s.companion?.pause_reason ? t("Companion paused: {p0}", { p0: s.companion.pause_reason })
                        : companion && !s.companion?.paused ? t("Companion active") : t("Companion paused during the activity");
            return notice ? `${notice} ${state}` : state;
        });
        renderSenses(s);
        renderLife(s);
        document.querySelectorAll('[data-robot-name]').forEach(el => { el.textContent = currentName; });
        renderHands(s);
        renderVoice(s);
        window.animationEditor?.renderStatus(s);
        const radioStates = Object.values(s.cube_states || {});
        const detectedCubes = (s.objects || []).filter(item => [1, 2, 3].includes(item.type_value)).length;
        i18nText($('cube-summary'), () => s.cubes?.length ? s.cubes.length === 1 ? t('1 cube connected.') : t('{count} cubes connected.', { count: s.cubes.length })
            : radioStates.includes("connecting") ? t("Connecting to the cube…")
                : radioStates.includes("failed") ? t("Cube connection failed. Tap the cube to retry.")
                    : !detectedCubes && radioStates.includes("saved_silent") ? t("Saved cube silent. Tap or move it to wake it.")
                        : detectedCubes ? t("{detectedCubes} cubes detected.", { detectedCubes: detectedCubes }) : t("Shake a cube to wake it up."));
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
            i18nText(li, () => t("Nothing to report yet."));
            events.append(li);
        }
        i18nText($('vision'), () => vision ? t("Disable detection") : t("Enable detection"));
        i18nText($('autonomy'), () => autonomy ? t("Stop tracking") : t("Track face"));
        $button('autonomy').disabled = !connected || gameActive || programActive || !vision;
        i18nText($button('search'), () => searching ? t("Stop searching") : t("Search for a face"));
        $button('search').disabled = !connected || gameActive || programActive || !vision || !autonomy;
        i18nText($('teach-face-status'), () => !connected ? t("Connect your companion to get acquainted.") : !vision ? t("Enable detection in Explore to save your face.") : '');
        $button('enroll').disabled = $button('clear-faces').disabled = !connected || gameActive || programActive || !vision;
        if (enrollPending)
            $button('enroll').disabled = true;
        const faces = s.vision?.faces ?? 0, faceName = s.vision?.name, visionError = s.vision?.error;
        i18nText($('face-count'), () => vision ? (faces + (faces === 1 ? t(" face detected") : t(" faces detected"))) : t("Detection off"));
        if (vision && faceName)
            $('face-count').textContent += ' · ' + faceName + ' ?';
        i18nText($('tracking-status'), () => !vision ? t("Enable detection first.") : visionError ? t('Vision error: {error}', { error: visionError }) : searching ? t("Searching: {currentName} is scanning his surroundings.", { currentName: currentName }) : s.vision?.search_reason || (autonomy ? (faces ? t("Tracking on: his head follows the face vertically.") : t("Tracking on: waiting for a face.")) : t("Tracking off.")));
        const telemetry = connected ? s.telemetry ?? null : null;
        $('battery').innerHTML = (telemetry ? batteryLabel(telemetry).replace(' %', '') + (telemetry.battery_percent != null && !(telemetry.status & 0x1000) ? ' <small>%</small>' : '') + ' <small>· ' + telemetry.battery_voltage.toFixed(2) + ' V</small>' : '— <small>V</small>');
        renderBattery(telemetry, connected, s);
        $('x').innerHTML = (telemetry ? telemetry.x_mm.toFixed(0) : '—') + ' <small>mm</small>';
        $('y').innerHTML = (telemetry ? telemetry.y_mm.toFixed(0) : '—') + ' <small>mm</small>';
        $('wheels').innerHTML = (telemetry ? telemetry.left_mmps.toFixed(0) + ' / ' + telemetry.right_mmps.toFixed(0) : '—') + ' <small>mm/s</small>';
    }
    catch (_) {
        // A failed background full refresh says nothing while the live channel still delivers fresh statuses.
        if (pushed === null && liveFresh())
            return;
        if (listening)
            stopListening();
        renderHands({ phase: 'disconnected' });
        renderGaze({ phase: 'disconnected' });
        renderSkills({ phase: 'disconnected' });
        renderMood('off');
        $('workspace').dataset.online = 'false';
        i18nText($('hero-title'), () => t("Console unreachable"));
        i18nText($('welcome-message'), () => t("Check that the console is still running on this PC, then reload the page."));
        $button('hero-action').disabled = true;
        heroRun = null;
        renderVoice({ phase: 'disconnected' });
        window.animationEditor?.renderStatus({ phase: 'disconnected' });
        window.animationEditor?.cancel();
        $button('fist-bump-ack').hidden = true;
        $('game-offer').hidden = true;
        window.sequenceStudio?.offline();
        window.connectionSettings?.renderStatus({ phase: 'disconnected' });
        i18nText($('status'), () => t("Console unreachable"));
        connected = false;
        canStop = false;
        renderStopButton(null);
        clearInterval(driveTimer ?? undefined);
        active = null;
        document.querySelectorAll('[data-command], [data-drive], [data-color], #game-start, [data-game], #charger-exit, #charger-return, #life-maintenance').forEach(el => el.disabled = true);
    }
}
// Acquisition dates are supplied by the measured protocol, never inferred from a score.
function motorLabels() {
    return {
        corps_head: t("Move his head"), corps_lift: t("Move his arm"), corps_wheels: t("Drive on familiar ground"),
    };
}
function renderSkills(s) {
    const list = $('journal-skills');
    list.replaceChildren();
    const skills = s.phase === 'connected' ? s.apprentissage?.competences || [] : [];
    for (const text of skills.length ? skills.map(row => motorLabels()[row.nom] || row.nom) : [t("He's still discovering what he can do.")]) {
        const li = document.createElement('li');
        li.textContent = text;
        list.append(li);
    }
}
function renderGaze(s) {
    const gaze = connected ? s.regard : undefined;
    const target = { face: t("a face"), motion: t("movement"), cube: t("a cube") }[gaze?.target_kind || ''];
    const follower = { eyes: t("his eyes follow"), head: t("his head follows"), body: t("his body turns"), driving: t("he follows by driving") }[gaze?.follower || ''];
    i18nText($('gaze-status'), () => t("He's looking at: ") + (target || t("no target reported")) + (follower ? ' · ' + follower : '') + '.');
}
// Hands use the session's enrollment state; only consent and command metadata leave the browser.
let handsState = {}, handsOnline = false, handsBusy = false;
let handsLesson = null;
function handActionLabel(value) {
    const labels = {
        recognize: t('Just recognize it'), stop: t('stop'), viens: t('come'), tourne: t('turn'),
        BONJOUR: t('HELLO'), JOUER: t('PLAY'), ENCORE: t('AGAIN'), FINI: t('FINISHED'),
        STOP: t('STOP'), OUI: t('YES'), NON: t('NO'), VIENS: t('COME'), DORMIR: t('SLEEP'), BRAVO: t('WELL DONE')
    };
    return labels[value] || value;
}
function handsActions() {
    const kind = $select('hands-kind').value;
    const select = $select('hands-action'), chosen = select.value;
    select.replaceChildren();
    const actions = kind === 'gesture' ? ['stop', 'viens', 'tourne']
        : ['BONJOUR', 'JOUER', 'ENCORE', 'FINI', 'STOP', 'OUI', 'NON', 'VIENS', 'DORMIR', 'BRAVO'];
    for (const value of ['recognize', ...actions]) {
        const option = document.createElement('option');
        option.value = value;
        i18nText(option, () => handActionLabel(value));
        select.append(option);
    }
    select.value = ['recognize', ...actions].includes(chosen) ? chosen : 'recognize';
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
        i18nText($(feedback), () => messageText(message));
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
        throw Error(t("Enter your first name and give your consent before teaching."));
    return { person, consent };
}
$button('hands-start').onclick = async () => {
    try {
        const identity = handsIdentity(), kind = $select('hands-kind').value;
        const label = $input('hands-label').value.trim();
        if (!label)
            throw Error(t("Enter the name to learn."));
        const lesson = { ...identity, label, prefix: kind === 'gesture' ? 'gesture' : 'sign' };
        if (await handsCommand(lesson.prefix + '_enroll_start', { ...lesson, action: $select('hands-action').value }, () => t("Ready: give a first demonstration.")))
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
            i18nText($('hands-feedback'), () => t("{p0}: make the movement… {seconds}", { p0: selfCheck ? t("Self-check") : t("Demonstration"), seconds: seconds }));
            await new Promise(resolve => setTimeout(resolve, 1000));
            if (!handsOnline || !handsState.apprentissage)
                throw Error(t("Learning interrupted. Start a new session."));
        }
        await post('/api/hands/' + lesson.prefix + '_enroll_sample', { ...lesson, consent: true, self_check: selfCheck }, { localError: true });
        i18nText($('hands-feedback'), () => selfCheck ? t("Self-check successful. You can finish.") : t("Demonstration saved. Relax your hand before the next one."));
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
    if (await handsCommand(handsLesson.prefix + '_enroll_finish', { ...handsLesson, consent: true }, () => t("Learning saved."))) {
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
            throw Error(t("Enter the color to learn."));
        if (await handsCommand('colour_learn', { ...identity, label }, () => t("Show him the object and hold it still. The vocabulary will appear after observation."), 'colour-feedback'))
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
    i18nText($('hands-models'), () => h.disponible ? t("Ready to learn with you.") : t("Gestures are not available on this computer yet."));
    i18nText($('hands-seen'), () => h.dernier_signe ? t("Last sign recognized: {p0}.", { p0: h.dernier_signe })
        : h.geste ? t("He sees the \"{p0}\" gesture.", { p0: h.geste })
            : h.mains_vues ? t("He sees your hands.") : '');
    $('hands-seen').hidden = !$('hands-seen').textContent;
    $('hands-confirmation').hidden = !handsOnline || !h.confirmation;
    $('hands-question').textContent = h.confirmation || '';
    if (h.apprentissage && !handsBusy)
        i18nText($('hands-feedback'), () => t("{p0}: {p1}/5 demonstrations (at least 3).", { p0: h.apprentissage.nom, p1: h.apprentissage.demonstrations }) + (h.apprentissage.autoverifie ? t(" Self-check successful.") : ''));
    const list = $('hands-vocabulary');
    list.replaceChildren();
    for (const [prefix, rows] of [['gesture', h.gestes || []], ['sign', h.signes || []]]) {
        for (const row of rows) {
            const li = document.createElement('li'), text = document.createElement('span');
            i18nText(text, () => `${row.nom} · ${row.personne.replace(/^personne:/, '')} · ${row.action === 'recognize' ? t("just recognize it") : handActionLabel(row.action)}`);
            const remove = document.createElement('button');
            remove.className = 'btn btn-sm';
            i18nText(remove, () => t('Delete {name}', { name: row.nom }));
            remove.disabled = !handsOnline || handsBusy;
            remove.onclick = () => handsCommand(prefix + '_delete', { person: row.personne, label: row.nom }, () => t("Model deleted."));
            const relearn = document.createElement('button');
            relearn.className = 'btn btn-sm';
            i18nText(relearn, () => t('Relearn {name}', { name: row.nom }));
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
        i18nText(list, () => t("No gestures or signs learned."));
    const colours = $('hands-colours');
    colours.replaceChildren();
    for (const row of h.couleurs || []) {
        const li = document.createElement('li'), text = document.createElement('span');
        text.textContent = `${row.nom} · ${row.personne.replace(/^personne:/, '')}`;
        const remove = document.createElement('button');
        remove.className = 'btn btn-sm';
        i18nText(remove, () => t('Delete {name}', { name: row.nom }));
        remove.disabled = !handsOnline || handsBusy;
        remove.onclick = () => handsCommand('colour_delete', { person: row.personne, label: row.nom }, () => t("Color deleted."), 'colour-feedback');
        li.append(text, remove);
        colours.append(li);
    }
    if (!colours.children.length)
        i18nText(colours, () => t("No colors learned."));
    handsControls();
}
poll();
loadCatalog();
connectLive();
setInterval(pollTick, 800);
// His available words are observations; the interface never infers understanding.
$input('voice-vocalizations').onchange = async () => {
    voiceSaving = true;
    $input('voice-vocalizations').disabled = true;
    try {
        await post('/api/command/voice_settings', { vocalisations: $input('voice-vocalizations').checked }, { localError: true });
        i18nText($('voice-feedback'), () => t("Voice setting saved."));
    }
    catch (error) {
        $('voice-feedback').textContent = error.message;
    }
    finally {
        voiceSaving = false;
        await poll();
    }
};
function voiceEmotionLabel(value) {
    const labels = {
        joie: t('joy'), tristesse: t('sadness'), surprise: t('surprise'), colere: t('anger'),
        peur: t('fear'), fatigue: t('tiredness'), curiosite: t('curiosity'),
        'curiosité': t('curiosity'), babil: t('babbling')
    };
    return labels[value] || value;
}
function renderVoice(s) {
    const v = s.voix, toggle = $input('voice-vocalizations');
    toggle.disabled = voiceSaving || !v;
    if (!voiceSaving && v)
        toggle.checked = v.vocalisations;
    i18nText($('journal-summary'), () => [s.vie?.age, v ? (v.vocabulaire === 1 ? t('1 word') : t('{count} words', { count: v.vocabulaire })) : ''].filter(Boolean).join(' · ') || t("His story and words"));
    const stages = { babillage: t("Babbling: sounds without words"), mots_simples: t("Simple words"), prenoms: t("Known first names"), phrases_courtes: t("Short phrases") };
    i18nText($('voice-stage'), () => v ? t('{stage} · {words}', { stage: stages[v.stade] || v.stade, words: v.vocabulaire === 1 ? t('1 word available') : t('{count} words available', { count: v.vocabulaire }) }) : t("Voice progress unavailable."));
    const last = v?.derniere_parole;
    i18nText($('voice-last'), () => last ? last.texte ? t("Last words: \"{p0}\"", { p0: last.texte }) : t("Last sound: {p0} (without words)", { p0: last.emotion ? voiceEmotionLabel(last.emotion) : t("vocalization") }) : t("No words reported."));
    const list = $('voice-words');
    list.replaceChildren();
    for (const word of v?.mots || []) {
        const li = document.createElement('li');
        const date = word.depuis ? new Date(word.depuis) : null;
        i18nText(li, () => `${word.texte} · ${date && Number.isFinite(date.getTime()) ? t('known since {date}', { date: date.toLocaleDateString(uiLanguage) }) : t("acquisition date unknown")}`);
        list.append(li);
    }
    if (!list.children.length) {
        const li = document.createElement('li');
        i18nText(li, () => v?.vocabulaire ? t("Vocabulary details unavailable.") : t("No words available yet."));
        list.append(li);
    }
}
onLanguageChange(() => {
    cubeSignature = null;
    if (recognizer) {
        if (listening)
            stopListening();
        recognizer.lang = uiLanguage;
    }
    renderHero(lastStatus);
    renderSenses(lastStatus);
    renderLife(lastStatus);
    handsActions();
    renderHands(lastStatus);
    renderVoice(lastStatus);
    renderSkills(lastStatus);
    renderGaze(lastStatus);
    renderGame(lastStatus.game || {}, lastStatus.cubes || [], lastStatus);
    renderCubes(lastStatus.objects || [], lastStatus.cubes || []);
    renderCameraFeed(camera && !$('image').hidden);
    renderRobotCopies();
    void poll();
});
