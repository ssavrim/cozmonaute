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
let gameActive = false, programActive = false, gamePending = false, gameCubeSignature = '';
let listening = false;
let speechAvailable = false;
let cubeSignature = '';
let activeView = 'companion';
let connectionPending = false;
async function post(path, data = {}, options = {}) {
    try {
        const res = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) });
        const body = await res.json();
        if (!res.ok)
            throw Error(body.error || 'La commande a échoué.');
        return body;
    }
    catch (err) {
        if (!options.localError) {
            $('error').textContent = err.message;
            $('error').hidden = false;
        }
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
    const flags = s.telemetry?.status || 0, exit = s.charger_exit || {}, dock = s.docking || {};
    const busy = !!(exit.active || dock.active), onCharger = !!(flags & 0x1000), unsafe = !!(flags & (0x8 | 0x20));
    $button('charger-exit').disabled = !enabled || busy || !onCharger || unsafe;
    $button('charger-return').disabled = !enabled || busy || onCharger || unsafe || !dock.home_known;
    $('charger-status').textContent = exit.active ? 'Descente du chargeur…'
        : dock.active ? (dock.phase === 'reverse' ? 'Marche arrière vers le chargeur…' : 'Approche du chargeur…')
            : !onCharger && !dock.home_known && s.telemetry ? 'Retour impossible : position du chargeur inconnue (robot déplacé à la main ou parti d’ailleurs).'
                : (dock.reason && dock.state !== 'idle') ? 'Retour au chargeur : ' + dock.reason + '.'
                    : (exit.reason && exit.state !== 'idle') ? 'Descente : ' + exit.reason + '.' : '';
}
function stop(force = false) {
    const wasDriving = active !== null;
    active = null;
    clearInterval(driveTimer ?? undefined);
    driveTimer = null;
    document.querySelectorAll('[data-drive]').forEach(b => b.classList.remove('pressed'));
    if (canStop && (force === true || wasDriving))
        report(post('/api/command/stop').then(() => window.sequenceStudio?.cancelPending()));
}
function showView(view, updateUrl = true, settingsTab) {
    stop();
    activeView = view;
    configureWorkspace(activeView);
    document.querySelectorAll('.activity-nav [data-view]').forEach(item => {
        const selected = item.dataset.view === view;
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
        const path = view === 'settings' ? '/settings' + (settingsTab ? '#' + settingsTab : '') : '/';
        if (window.location.pathname !== path)
            window.history.pushState({ view }, '', path);
        else
            window.history.replaceState({ view }, '', path);
    }
    if (view === 'settings')
        window.connectionSettings?.openTab(settingsTab || window.location?.hash?.slice(1));
}
document.querySelectorAll('.activity-nav [data-view]').forEach(button => {
    button.addEventListener('click', () => showView(button.dataset.view ?? 'companion'));
});
document.querySelectorAll('[data-view-link]').forEach(link => {
    link.addEventListener('click', event => { event.preventDefault(); showView(link.dataset.viewLink ?? 'companion', true, link.dataset.settingsTarget); });
});
window.addEventListener('popstate', event => showView(window.location?.pathname === '/settings' ? 'settings' : event.state?.view || 'companion', false));
function configureWorkspace(view) {
    if (['companion', 'explore'].includes(view)) {
        $('camera-slot-' + view).append($('robot-panel'));
    }
    $('workspace').dataset.view = view;
}
configureWorkspace(activeView);
if (window.location?.pathname === '/settings')
    showView('settings', false);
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
window.addEventListener('keydown', e => {
    const focused = document.activeElement;
    const controlFocused = ['INPUT', 'TEXTAREA', 'SELECT', 'SUMMARY', 'A'].includes(focused?.tagName ?? '')
        || focused?.tagName === 'BUTTON' && !focused.dataset.drive;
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
$('camera').onclick = async () => { try {
    await post('/api/command/camera', { enabled: !camera });
    camera = !camera;
    renderCamera();
}
catch (_) { } };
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
function renderBattery(t, connected) {
    const badge = $('battery-badge');
    badge.hidden = !connected || !t;
    if (!t)
        return;
    const onCharger = !!(t.status & 0x1000), pct = t.battery_percent;
    $('battery-text').textContent = batteryLabel(t);
    badge.dataset.level = onCharger ? 'charging' : pct == null ? 'unknown' : pct <= 10 ? 'critical' : pct <= 25 ? 'low' : 'ok';
    $('battery-fill').style.width = (onCharger ? 100 : Math.max(4, pct ?? 0)) + '%';
    badge.title = `Batterie : ${t.battery_voltage.toFixed(2).replace('.', ',')} V` + (onCharger ? ' (chargeur)' : ' — pourcentage estimé');
}
$input('companion-wheels').onchange = () => report(post('/api/command/companion_settings', { wheels: $input('companion-wheels').checked }));
$input('companion-explore').onchange = () => report(post('/api/command/companion_settings', { explore: $input('companion-explore').checked }));
const MOOD_WORDS = { confiance: ['basse', 'moyenne', 'haute'], envie_de_jouer: ['faible', 'moyenne', 'grande'],
    sociabilite: ['faible', 'moyenne', 'forte'], calme: ['agité', 'normal', 'serein'] };
const CUBE_KNOWLEDGE = { observe: 'Devant moi', connu: 'Là où je l’ai vu',
    deplace: 'Il a bougé', inconnu: 'Pas encore vu' };
// Sa vie (docs/use_cases/a-naissance-quotidien.md) : son nom, sa naissance, l'invitation à faire connaissance.
function cozmoName(s) { return s.life?.name || 'Cozmo'; }
function birthDay(iso) { return new Date(iso).toLocaleDateString('fr-FR', { day: 'numeric', month: 'long', year: 'numeric' }); }
function openAcquaintance() {
    const details = $('face-enroll');
    details.open = true;
    $input('face-name').focus();
    $('life-invite-status').textContent = vision ? 'Regarde Cozmo bien en face, écris ton prénom, puis « Enregistrer le visage ».'
        : 'Active le mode compagnon ou la détection de visage, puis regarde Cozmo bien en face.';
}
function renderLife(s) {
    const life = s.life, invite = !!(connected && life?.invite);
    $('life-invite').hidden = !invite;
    $('senses-title').textContent = `Ce que ${cozmoName(s)} ressent`;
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
function renderSenses(s) {
    const c = s.companion || {}, t = s.telemetry || {}, flags = t.status || 0;
    const posture = { upright: 'Sur ses chenilles', upside_down: 'À l’envers', on_back: 'Sur le dos', on_face: 'Sur le nez',
        on_left: 'Sur le côté gauche', on_right: 'Sur le côté droit' }[c.orientation ?? ''] || '—';
    $('sense-posture').textContent = !s.telemetry ? '—' : (flags & 0x8) ? posture + ' · dans les bras' : posture;
    const v = t.battery_voltage, onCharger = !!(flags & 0x1000);
    $('sense-battery').textContent = !(v !== undefined && v > 0) ? '—' : onCharger ? batteryLabel(t)
        : batteryLabel(t) + ' · ' + (v < (c.battery_critical_voltage ?? NaN) ? 'très basse' : v < (c.battery_low_voltage ?? NaN) ? 'basse' : 'correcte');
    $('sense-charger').textContent = !s.telemetry ? '—' : onCharger ? 'Dessus' : c.charger_known ? 'Position connue' : 'Position inconnue';
    // Moods (docs/specs/etats-personnage.md): -1 to 1, a word, and what explains it.
    for (const [name, words] of Object.entries(MOOD_WORDS)) {
        const value = c.mood?.[name], known = !!s.telemetry && typeof value === 'number';
        $('mood-' + name).value = known ? value : 0;
        $('mood-' + name + '-text').textContent = !known ? '—' : value < -0.3 ? words[0] : value > 0.3 ? words[2] : words[1];
        $('mood-' + name + '-cause').textContent = known && c.mood_cause?.[name] ? '(' + c.mood_cause[name] + ')' : '';
    }
    // Cubes (docs/specs/modele-monde.md): what Cozmo really knows, never a place it has not seen.
    for (const name of ['cube1', 'cube2', 'cube3']) {
        const k = s.telemetry ? s.world?.[name] : undefined;
        $('world-' + name).textContent = !k ? '—' : CUBE_KNOWLEDGE[k.etat] ?? '—';
        $('world-' + name + '-why').textContent = k && k.etat !== 'inconnu' ? k.phrase : '';
    }
    $('companion-reacting').hidden = !c.reacting;
    if (document.activeElement !== $('companion-wheels') && typeof c.wheels === 'boolean')
        $input('companion-wheels').checked = c.wheels;
    if (document.activeElement !== $('companion-explore') && typeof c.explore === 'boolean')
        $input('companion-explore').checked = c.explore;
}
$button('companion').onclick = async () => {
    $button('companion').disabled = true;
    try {
        await post('/api/command/companion', { enabled: !companion });
        await poll();
    }
    catch (_) { /* post() displays the error */ }
    finally {
        $button('companion').disabled = !connected || gameActive || programActive;
    }
};
const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
const recognizer = SpeechRecognition ? new SpeechRecognition() : null;
if (recognizer) {
    recognizer.lang = 'fr-FR';
    recognizer.interimResults = false;
    recognizer.continuous = false;
    recognizer.onresult = async (event) => {
        const text = event.results[0][0].transcript;
        const normalized = text.toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '');
        $('listen-status').textContent = 'Entendu : ' + text;
        try {
            if (/\barrete\b|\bstop\b/.test(normalized))
                stop(true);
            else if (/\bcompagnon\b/.test(normalized))
                await post('/api/command/companion', { enabled: true });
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
            else
                $('listen-status').textContent += ' — commande non reconnue.';
        }
        catch (_) { /* post() displays the error */ }
    };
    recognizer.onerror = event => { $('listen-status').textContent = 'Micro indisponible : ' + event.error; };
    recognizer.onend = () => { listening = false; $('listen').textContent = 'Activer le micro'; };
}
$('listen').onclick = () => {
    if (!recognizer)
        return;
    if (listening) {
        recognizer.stop();
        return;
    }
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
// Faire connaissance (B3) : Cozmo étudie le visage quelques secondes, puis montre qu’il a retenu.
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
    $('enroll-status').textContent = companion ? 'Regarde Cozmo bien en face : il étudie ton visage…' : 'Regarde Cozmo bien en face…';
    try {
        await post('/api/command/enroll_face', { name }, { localError: true });
        $('enroll-status').textContent = `${name} : visage retenu. Cozmo te reconnaîtra quand il te verra.`;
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
$('speak').onclick = () => report(post('/api/command/speech', { text: $input('speech-text').value }));
$select('voice-variant').onchange = () => report(post('/api/command/voice_variant', { voice: $select('voice-variant').value }));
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
        $('error').textContent = error.message;
        $('error').hidden = false;
    }
    finally {
        button.disabled = false;
    }
};
$('game-start').onclick = async () => {
    if (gamePending || gameActive || programActive || !connected || !$select('game-cube').value)
        return;
    gamePending = true;
    $button('game-start').disabled = true;
    const chosen = $select('game-level').value || 'auto';
    try {
        await post('/api/command/game_start', { object_id: Number($select('game-cube').value), level: chosen === 'auto' ? 'auto' : Number(chosen) });
    }
    catch (_) { /* post() displays the error */ }
    finally {
        gamePending = false;
        await poll();
    }
};
$('game-stop').onclick = async () => {
    if (gamePending)
        return;
    gamePending = true;
    $button('game-stop').disabled = true;
    try {
        await post('/api/command/game_stop');
    }
    catch (_) { /* post() displays the error */ }
    finally {
        gamePending = false;
        await poll();
    }
};
function renderGame(game, cubes, status) {
    const signature = JSON.stringify(cubes.map(cube => [cube.object_id, cube.factory_id, cube.type]));
    const select = $select('game-cube');
    if (signature !== gameCubeSignature) {
        const previous = select.value;
        gameCubeSignature = signature;
        select.replaceChildren();
        if (!cubes.length) {
            const option = document.createElement('option');
            option.value = '';
            option.textContent = 'Connecte un cube pour jouer';
            select.append(option);
        }
        for (const cube of cubes) {
            const option = document.createElement('option');
            option.value = String(cube.object_id);
            option.textContent = cubeName(cube.type);
            select.append(option);
        }
        if (cubes.some(cube => String(cube.object_id) === previous))
            select.value = previous;
    }
    if (gameActive)
        select.value = String(game.object_id);
    select.disabled = !connected || gameActive || programActive || gamePending || !cubes.length;
    const flags = status.telemetry?.status || 0;
    const voltage = status.telemetry?.battery_voltage;
    const prerequisite = !connected ? 'Connecte Cozmo puis un cube pour jouer.'
        : !cubes.length ? 'Connecte un cube ci-dessous pour jouer.'
            : !status.telemetry ? 'Attends les informations du robot.'
                : status.lifecycle !== 'awake' ? 'Attends que Cozmo soit réveillé.'
                    : (flags & (0x8 | 0x20 | 0x4000)) ? 'Pose Cozmo à plat, loin des bords.'
                        : voltage !== undefined && voltage > 0 && voltage < (status.companion?.low_battery_voltage || 3.5) ? 'Batterie basse : recharge Cozmo avant de jouer.' : '';
    $('game-prerequisite').textContent = prerequisite;
    $('game-prerequisite').hidden = !prerequisite;
    $button('game-start').disabled = !!prerequisite || gameActive || programActive || gamePending;
    $button('game-start').textContent = ['finished', 'cancelled'].includes(game.state ?? '') ? 'Rejouer' : 'Démarrer la partie';
    $button('game-stop').disabled = !gameActive || gamePending;
    $('game-stop').hidden = !gameActive;
    const message = game.state === 'idle' && !prerequisite ? 'Prêt pour six essais.' : game.reason || 'Connecte un cube pour jouer.';
    if ($('game-status').textContent !== message)
        $('game-status').textContent = message;
    $('game-status').dataset.phase = game.state || 'idle';
    const progress = gameActive ? ` · Essai ${game.round} sur ${game.total_rounds}` : '';
    const best = game.best_ms == null ? '' : ` · Meilleur temps indicatif : ${Math.round(game.best_ms)} ms`;
    $('game-score').textContent = `${game.score || 0} / ${game.total_rounds || 6} réussis${progress}${best}`;
    const results = $('game-results');
    results.replaceChildren();
    for (const result of game.results || []) {
        const item = document.createElement('li');
        const outcome = { hit: `Réussi · ${Math.round(result.elapsed_ms)} ms`, early: 'Trop tôt', miss: 'Délai écoulé' }[result.outcome] || 'Interrompu';
        item.textContent = `Essai ${result.round} — ${outcome}`;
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
    $('game-level-note').textContent = gameActive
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
    const linked = cubes[0];
    if (linked) {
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
            button.setAttribute('aria-label', label);
            button.setAttribute('aria-pressed', String((linked.color || 'off') === color));
            button.disabled = busy;
            button.onclick = () => report(post('/api/command/cube_lights', { object_id: linked.object_id, color }));
            swatches.append(button);
        }
        container.append(swatches);
    }
}
async function loadCatalog() {
    try {
        const r = await fetch('/api/catalog');
        if (!r.ok)
            throw Error('Catalogue indisponible');
        const data = await r.json();
        speechAvailable = data.speech_available === true;
        $('speech-help').textContent = speechAvailable ? 'Cozmo prononce le texte avec sa voix de synthèse.'
            : 'La voix de texte n’est pas installée sur cet ordinateur. Les petits sons restent disponibles.';
        // media.js loads after app.js (both deferred); keep the data until it is ready.
        window.mediaCatalog = data;
        window.mediaBrowser?.load(data);
    }
    catch (_) {
        $('error').textContent = 'Impossible de charger les ressources.';
        $('error').hidden = false;
    }
}
function renderCamera() {
    $('camera-dot').classList.toggle('on', camera);
    $('camera').textContent = camera ? 'Désactiver' : 'Activer';
    $('camera-status').textContent = camera ? 'Connexion au flux…' : connected ? 'Caméra désactivée' : 'Robot déconnecté';
    $('image').hidden = true;
    $('camera-empty').hidden = false;
    clearInterval(cameraTimer ?? undefined);
    cameraTimer = camera ? setInterval(loadImage, 300) : null;
}
async function loadImage() {
    if (!camera || document.hidden)
        return;
    try {
        const res = await fetch('/api/camera');
        if (!res.ok)
            return;
        const blob = await res.blob();
        if (!camera)
            return;
        const next = URL.createObjectURL(blob);
        $('image').src = next;
        $('image').hidden = false;
        $('camera-empty').hidden = true;
        $('camera-status').textContent = 'En direct';
        if (imageUrl)
            URL.revokeObjectURL(imageUrl);
        imageUrl = next;
    }
    catch (_) { }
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
function renderMood(mood) { $('hero-eyes').dataset.state = mood; }
function heroState(s) {
    const t = s.telemetry || {}, flags = t.status || 0, c = s.companion || {};
    const v = s.vision || {};
    const autoConnect = !!(s.auto_connect?.enabled && !s.auto_connect.paused);
    if (s.phase === 'connecting')
        return { title: 'Connexion à Cozmo…', sub: 'Quelques secondes.', label: 'Connexion…' };
    if (s.phase === 'disconnecting')
        return { title: 'Cozmo s’endort…', sub: 'La liaison se ferme ensuite.', label: 'Déconnexion…' };
    if (s.phase !== 'connected') {
        return { title: { lost: 'Liaison perdue', error: 'Connexion impossible' }[s.phase] || 'Cozmo n’est pas connecté',
            sub: autoConnect ? 'Allume-le près de ce PC : la console se connecte dès qu’il répond sur son Wi-Fi.'
                : s.phase === 'lost' ? 'Vérifie le Wi-Fi de Cozmo avant de reconnecter.'
                    : 'Connecte ce PC au Wi-Fi de Cozmo, puis lance la connexion.',
            label: 'Connecter Cozmo', run: connectRobot };
    }
    const who = cozmoName(s), life = s.life;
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
    const toCubes = () => showView('cubes');
    if (s.game?.active)
        return { title: 'Partie en cours', sub: s.game.reason || 'Attends le vert, puis tapote le cube.', label: 'Voir la partie', run: toCubes };
    if (s.program?.active)
        return { title: 'Séquence en cours', sub: 'Le bouton Arrêt l’interrompt à tout moment.', label: 'Voir la séquence', run: () => showView('studio') };
    const onCharger = !!(flags & 0x1000), dock = s.docking || {};
    const voltage = t.battery_voltage ?? 0;
    const low = voltage > 0 && voltage < (c.low_battery_voltage || 3.5);
    const title = (flags & 0x8) ? `${who} est dans tes bras`
        : v.enabled && v.name ? `${who} a reconnu ${v.name} !`
            : v.enabled && (v.faces ?? 0) > 0 ? `${who} t’a vu !`
                : onCharger ? (t.charging ? `${who} se recharge` : `${who} est sur son chargeur`)
                    : low ? `${who} est fatigué`
                        : c.enabled ? `${who} est en mode compagnon` : `${who} est prêt`;
    const sub = c.enabled && c.reason ? c.reason
        : !c.enabled && life?.newborn ? 'Active le mode compagnon : il vivra sa naissance.'
            : low && !onCharger ? 'Sa batterie est basse : ramène-le à son chargeur.'
                : voltage > 0 ? 'Batterie : ' + batteryLabel(t) + '.' : 'Choisis une activité.';
    if (!c.enabled)
        return { title, sub, label: 'Activer le mode compagnon', run: () => report(post('/api/command/companion', { enabled: true })) };
    if (life?.invite && !life.name)
        return { title, sub, label: 'Lui donner un nom', run: () => $input('life-name').focus() };
    if (life?.invite && !life.known_faces)
        return { title, sub, label: 'Faire connaissance', run: openAcquaintance };
    if (low && !onCharger && dock.home_known && !dock.active)
        return { title, sub, label: 'Retour au chargeur', run: () => report(post('/api/command/return_to_charger')) };
    return { title, sub, label: 'Jouer avec lui', run: toCubes };
}
function renderHero(s) {
    const h = heroState(s);
    if ($('hero-title').textContent !== h.title)
        $('hero-title').textContent = h.title;
    if ($('welcome-message').textContent !== h.sub)
        $('welcome-message').textContent = h.sub;
    if ($('hero-action').textContent !== h.label)
        $('hero-action').textContent = h.label;
    heroRun = h.run || null;
    $button('hero-action').disabled = connectionPending || !h.run;
}
async function poll() {
    try {
        const s = await (await fetch('/api/status')).json();
        const was = connected;
        connected = s.phase === 'connected';
        $('workspace').dataset.online = String(connected);
        $('camera-placeholder').textContent = connected ? 'La caméra est désactivée' : 'Connecte Cozmo pour voir sa caméra.';
        if (!connected)
            $('camera-status').textContent = 'Robot déconnecté';
        renderMood(robotMood(s));
        gameActive = !!s.game?.active;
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
        $button('speak').disabled = !speechAvailable || !connected || gameActive || programActive;
        window.mediaBrowser?.setEnabled(connected && !gameActive && !programActive);
        $button('stop').disabled = !canStop;
        renderCharger(s, connected && !gameActive && !programActive);
        if (s.error) {
            $('error').textContent = s.error;
            $('error').hidden = false;
        }
        if (was && !connected) {
            clearInterval(driveTimer ?? undefined);
            active = null;
            camera = false;
            renderCamera();
            if (listening && recognizer)
                recognizer.stop();
        }
        if (connected && camera !== !!s.camera) {
            camera = !!s.camera;
            renderCamera();
        }
        $('firmware').textContent = 'Firmware ' + (s.firmware ?? '—');
        const firmware = s.firmware_details || {};
        $('firmware-detail').textContent = firmware.message || 'Métadonnées du firmware indisponibles.';
        $('firmware-build').textContent = firmware.build || 'Non annoncé';
        $('firmware-target').textContent = String(firmware.expected_version ?? '—');
        $('firmware-schema').textContent = { reference_match: 'Concordent avec la référence 2381', different: 'Diffèrent de la référence 2381', unknown: 'Non comparables' }[firmware.schema_relation ?? ''] || 'Non comparables';
        if (s.voice_variant && document.activeElement !== $('voice-variant'))
            $select('voice-variant').value = s.voice_variant;
        if (document.activeElement !== $('volume')) {
            $('volume-value').textContent = s.volume_percent == null ? 'Non réglé' : s.volume_percent + ' %';
            if (s.volume_percent != null)
                $input('volume').value = String(s.volume_percent);
        }
        vision = !!s.vision?.enabled;
        autonomy = !!s.vision?.autonomy;
        searching = !!s.vision?.searching;
        companion = !!s.companion?.enabled;
        $('companion').textContent = companion ? 'Désactiver' : 'Activer';
        $button('listen').disabled = !connected || gameActive || programActive || !recognizer;
        if (!recognizer)
            $('listen-status').textContent = 'Reconnaissance vocale indisponible dans ce navigateur.';
        $('companion-state').textContent = s.companion?.reason || 'Mode compagnon désactivé';
        renderSenses(s);
        renderLife(s);
        $('objects').textContent = s.objects?.length ? s.objects.map(o => `${o.type} · ${o.rssi} dBm`).join(' ; ') : 'Aucun objet détecté.';
        const detectedCubes = (s.objects || []).filter(item => [1, 2, 3].includes(item.type_value)).length;
        $('cube-summary').textContent = s.cubes?.length ? `${s.cubes.length} cube${s.cubes.length > 1 ? 's' : ''} connecté${s.cubes.length > 1 ? 's' : ''}.`
            : detectedCubes === 1 ? 'Un cube est détecté. Connecte-le pour jouer.'
                : detectedCubes ? `${detectedCubes} cubes détectés. Choisis lequel connecter.` : 'Tapote un cube pour le réveiller et le détecter.';
        renderCubes(s.objects || [], s.cubes || []);
        renderGame(s.game || {}, s.cubes || [], s);
        window.sequenceStudio?.renderStatus(s);
        window.connectionSettings?.renderStatus(s);
        const events = $('events');
        events.replaceChildren();
        for (const item of (s.events || []).slice().reverse()) {
            const li = document.createElement('li');
            li.textContent = item.message;
            events.append(li);
        }
        if (!s.events?.length) {
            const li = document.createElement('li');
            li.textContent = 'Rien à signaler pour le moment.';
            events.append(li);
        }
        $('vision').textContent = vision ? 'Désactiver la détection' : 'Activer la détection';
        $('autonomy').textContent = autonomy ? 'Arrêter le suivi' : 'Suivre le visage';
        $button('autonomy').disabled = !connected || gameActive || programActive || !vision;
        $button('search').textContent = searching ? 'Arrêter la recherche' : 'Rechercher un visage';
        $button('search').disabled = !connected || gameActive || programActive || !vision || !autonomy;
        $button('enroll').disabled = $button('clear-faces').disabled = !connected || gameActive || programActive || !vision;
        if (enrollPending)
            $button('enroll').disabled = true;
        const faces = s.vision?.faces ?? 0, faceName = s.vision?.name, visionError = s.vision?.error;
        $('face-count').textContent = vision ? (faces + (faces === 1 ? ' visage détecté' : ' visages détectés')) : 'Détection inactive';
        if (vision && faceName)
            $('face-count').textContent += ' · ' + faceName + ' ?';
        $('tracking-status').textContent = !vision ? 'Active d’abord la détection.' : visionError ? 'Erreur de vision : ' + visionError : searching ? 'Recherche active : Cozmo balaie son environnement.' : s.vision?.search_reason || (autonomy ? (faces ? 'Suivi actif : la tête suit le visage en hauteur.' : 'Suivi actif : en attente d’un visage.') : 'Suivi désactivé.');
        const t = connected ? s.telemetry ?? null : null;
        $('battery').innerHTML = (t ? batteryLabel(t).replace(' %', '') + (t.battery_percent != null && !(t.status & 0x1000) ? ' <small>%</small>' : '') + ' <small>· ' + t.battery_voltage.toFixed(2) + ' V</small>' : '— <small>V</small>');
        renderBattery(t, connected);
        $('x').innerHTML = (t ? t.x_mm.toFixed(0) : '—') + ' <small>mm</small>';
        $('y').innerHTML = (t ? t.y_mm.toFixed(0) : '—') + ' <small>mm</small>';
        $('wheels').innerHTML = (t ? t.left_mmps.toFixed(0) + ' / ' + t.right_mmps.toFixed(0) : '—') + ' <small>mm/s</small>';
    }
    catch (_) {
        renderMood('off');
        $('workspace').dataset.online = 'false';
        $('hero-title').textContent = 'Console inaccessible';
        $('welcome-message').textContent = 'Vérifie que la console tourne toujours sur ce PC, puis recharge la page.';
        $button('hero-action').disabled = true;
        heroRun = null;
        window.sequenceStudio?.offline();
        window.connectionSettings?.renderStatus({ phase: 'disconnected' });
        $('status').textContent = 'Console inaccessible';
        connected = false;
        canStop = false;
        clearInterval(driveTimer ?? undefined);
        active = null;
        document.querySelectorAll('[data-command], [data-drive], [data-color], #game-start, #game-stop, #game-cube, #charger-exit, #charger-return').forEach(el => el.disabled = true);
    }
}
poll();
loadCatalog();
setInterval(poll, 800);
