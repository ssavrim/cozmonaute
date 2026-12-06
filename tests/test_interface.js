const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const html = fs.readFileSync('cozmonaute/static/index.html', 'utf8');
assert.doesNotMatch(html, /id="companion(?:-wheels|-explore)?"/);
assert.doesNotMatch(html, /data-game="reveille_moi"/);
assert.doesNotMatch(html, /id="(?:animation-editor|speech-text|studio-cube|studio-editor-link)"/);
assert.doesNotMatch(html, /Configurer le moteur dans Réglages|src="\/editor.js"/);
assert.match(html, /id="settings-panel-voice"[\s\S]*id="volume"/);
// Lean variant: no workshop, no advanced mode and no measurement tools.
assert.doesNotMatch(html, /data-advanced|data-mode|id="mode-toggle"|Mode atelier|Atelier|settings-panel-workshop|data-settings-tab="workshop"/);
assert.doesNotMatch(html, /id="(?:cube-bench|bench-[a-z-]+|learning-[a-z-]+|stacking-[a-z-]+|motor-[a-z-]+|world-[a-z0-9-]+|teach-letter|hands-spelling|hands-letters|hands-clear|hands-install|hands-technical-status|hands-performance|gaze-latency|objects)"/);
assert.doesNotMatch(html, /src="\/bench\.js"|value="letter"/);
assert.match(html, /data-settings-tab="meeting">Rencontre</);
assert.ok(!fs.existsSync('cozmonaute/static/bench.js'), 'bench.js is gone');
const calls = [], elements = new Map(), listeners = {};
let statusExtra = {};
const gameChoices = ['feu_vert', 'memoire_cubes'].map(name => ({dataset:{game:name}, setAttribute(){}}));
function chooseGame(name) { return gameChoices.find(button => button.dataset.game === name).onclick(); }
let speech, callError = false;
class LocalSpeech {
  constructor() { speech = this; this.processLocally = false; this.starts = 0; this.stops = 0; }
  start() { this.starts++; }
  stop() { this.stops++; this.onend?.(); }
}
let game = {state:'idle', active:false, total_rounds:6};
const views = ['companion', 'explore', 'jeux', 'studio'].map(view => ({
  dataset:{view}, classList:{toggle(){}}, setAttribute(){}, removeAttribute(){},
  addEventListener(name, fn){if (name === 'click') this.click = fn;}
}));
const panels = [...views.map((view, index) => ({dataset:{viewPanel:view.dataset.view}, hidden:index !== 0})), ...['journal', 'teach'].map(view => ({dataset:{viewPanel:view}, hidden:true}))];
function element(id) {
  if (!elements.has(id)) elements.set(id, {id, focus(){this.focused = true}, children:[], style:{setProperty(name, value){this[name] = value}}, setAttribute(name, value){this[name] = value}, value: '', dataset: {}, classList: {remove(){}, toggle(){}}, replaceChildren(...items){this.children=items}, append(...items){this.children.push(...items)}, setPointerCapture(){}, addEventListener(name, fn){if (name === 'click') this.click = fn;}});
  return elements.get(id);
}
const context = {console, clearTimeout(){}, setTimeout(){return 1}, setInterval(){return 1}, clearInterval(){}, URL, confirm(){return false},
 document: {getElementById: element,
   querySelector(selector){
     if (selector === '[data-drive="forward"]') {
       const drive = element('drive-forward');
       drive.tagName = 'BUTTON'; drive.dataset.drive = 'forward';
       drive.focus = () => { context.document.activeElement = drive; };
       return drive;
     }
     return this.querySelectorAll(selector)[0] || null;
   },
   querySelectorAll(selector){return selector === '[data-game]' ? gameChoices : selector === '.activity-nav [data-view]' ? views : selector === '[data-view]' ? [...views,element('workspace')] : selector === '[data-view-panel]' ? panels : []}, addEventListener(){}, createElement(){return {children:[], replaceChildren(...items){this.children=items}, dataset:{}, style:{setProperty(){}}, classList:{toggle(){}, add(){}}, setAttribute(name, value){this[name]=value}, append(...items){this.children.push(...items)}}}},
 window: {SpeechRecognition: LocalSpeech, addEventListener(name, fn){listeners[name] = fn}},
 fetch: async (url, opts) => {
   calls.push([url, opts]);
   if (url === '/api/command/called_by_name' && callError) return {ok:false,json:async()=>({error:'Robot non connecté.'})};
   if (url === '/api/command/game_play' && JSON.parse(opts.body).name !== 'feu_vert') {
     const name = JSON.parse(opts.body).name;
     game = {name, active:true, object_id:7, state:name === 'memoire_cubes' ? 'input' : 'sleeping', round:1, total_rounds:3, score:0, phrase:'À toi !', colors:['red','green','blue']};
   }
   else if (url === '/api/command/game_play') game = {state:'waiting', active:true, object_id:7, round:1, total_rounds:6, level_label:'Rapide', response_s:1.2};
   if (url === '/api/command/stop' || url === '/api/command/game_stop') game = {state:'cancelled', active:false, total_rounds:6};
   return {ok:true,json:async()=>url === '/api/status' ? {phase:'connected', lifecycle:'awake', game, ...statusExtra, vision:{enabled:true,faces:1,autonomy:true}} : {voices:[],animations:[]}};
 }};
const baseCreateElement = context.document.createElement;
vm.createContext(context);
vm.runInContext(fs.readFileSync('cozmonaute/static/app.js', 'utf8'), context);
setImmediate(async () => {
  statusExtra = {voix:{vocalisations:true, stade:'prenoms', vocabulaire:2,
    mots:[{texte:'bonjour',depuis:'2026-11-22T10:00:00Z'},{texte:'Léa',depuis:null}],
    derniere_parole:{type:'word',texte:'bonjour',emotion:'joie'}}};
  await vm.runInContext('poll()', context);
  assert.match(element('voice-stage').textContent, /Prénoms connus.*2 mots/);
  assert.match(element('voice-words').children[0].textContent, /bonjour.*2026/);
  assert.match(element('voice-words').children[1].textContent, /Léa.*non renseignée/);
  assert.match(element('voice-last').textContent, /« bonjour »/);
  element('voice-vocalizations').checked = false;
  const vocalSave = element('voice-vocalizations').onchange();
  assert.equal(element('voice-vocalizations').disabled, true);
  await vocalSave;
  const vocalCall = calls.find(([url]) => url === '/api/command/voice_settings');
  assert.deepEqual(JSON.parse(vocalCall[1].body), {vocalisations:false});
  statusExtra.voix.derniere_parole = {type:'babil',texte:'',emotion:'curiosité'};
  await vm.runInContext('poll()', context);
  assert.match(element('voice-last').textContent, /sans mots/);
  statusExtra = {};
  await vm.runInContext('poll()', context);
  assert.equal(element('voice-vocalizations').disabled, true);
  // Son journal lists only the skills measured by body discovery.
  statusExtra = {apprentissage:{competences:[{nom:'corps_head',depuis:1700000000},{nom:'corps_lift',depuis:null}]},
    regard:{follower:'driving',target_kind:'cube'}};
  await vm.runInContext('poll()', context);
  assert.deepEqual(element('journal-skills').children.map(item => item.textContent), ['Bouger sa tête', 'Bouger son bras']);
  assert.match(element('gaze-status').textContent, /un cube.*il suit en roulant/);
  statusExtra = {phase:'disconnected', apprentissage:{competences:[{nom:'corps_head',depuis:1700000000}]}};
  await vm.runInContext('poll()', context);
  assert.match(element('journal-skills').children[0].textContent, /découvre encore/);
  statusExtra = {apprentissage:{}};
  await vm.runInContext('poll()', context);
  assert.match(element('journal-skills').children[0].textContent, /découvre encore/);

  // Personal hand learning never sends enrollment before explicit consent.
  vm.runInContext("renderHands({phase:'connected',mains:{dernier_signe:'BONJOUR'}})", context);
  assert.equal(element('hands-seen').textContent, 'Dernier signe reconnu : BONJOUR.');
  assert.equal(element('hands-seen').hidden, false);
  const handsCalls = () => calls.filter(([url]) => url.startsWith('/api/hands/'));
  statusExtra = {mains:{disponible:false, raison:'Modèles absents.'}};
  await vm.runInContext('poll()', context);
  assert.match(element('hands-models').textContent, /gestes ne sont pas encore disponibles/);
  assert.doesNotMatch(element('hands-models').textContent, /Atelier/);
  assert.equal(element('hands-seen').hidden, true);
  assert.equal(element('hands-start').disabled, true);
  const hands = {disponible:true, geste:'stop', dernier_signe:'BONJOUR',
    confirmation:'Tu as signé JOUER ?',
    gestes:[{nom:'stop',personne:'personne:Léa',action:'stop',type:'gesture'}],
    signes:[{nom:'A',personne:'personne:Léa',action:'recognize',type:'sign'}],
    couleurs:[{nom:'rouge',personne:'personne:Léa',confiance:.72}, {nom:'rouge',personne:'personne:Alice',confiance:.4}]};
  statusExtra = {mains:hands};
  await vm.runInContext('poll()', context);
  assert.match(element('hands-models').textContent, /Prêt à apprendre/);
  assert.equal(element('hands-question').textContent, 'Tu as signé JOUER ?');
  await element('hands-yes').onclick(); await element('hands-no').onclick();
  assert.deepEqual(handsCalls().slice(-2).map(([, opts])=>JSON.parse(opts.body)), [{yes:true},{yes:false}]);
  element('hands-person').value = 'Léa'; element('hands-label').value = 'JOUER'; element('hands-kind').value = 'sign';
  element('hands-consent').checked = false;
  let beforeHands = handsCalls().length;
  await element('hands-start').onclick();
  assert.equal(handsCalls().length, beforeHands);
  assert.match(element('hands-feedback').textContent, /consentement/);
  element('hands-consent').checked = true;
  hands.apprentissage = {type:'sign',nom:'JOUER',demonstrations:0,autoverifie:false};
  await element('hands-start').onclick();
  assert.equal(handsCalls().at(-1)[0], '/api/hands/sign_enroll_start');
  assert.equal(JSON.parse(handsCalls().at(-1)[1].body).consent, true);
  assert.equal(element('hands-finish').disabled, true);
  // Advance only the countdown timer, without waiting in the interface test.
  const originalTimeout = context.setTimeout;
  context.setTimeout = fn => {fn(); return 1;};
  for (let i=1; i<=3; i++) {
    hands.apprentissage.demonstrations = i;
    await element('hands-sample').onclick();
    assert.equal(handsCalls().at(-1)[0], '/api/hands/sign_enroll_sample');
    assert.equal(JSON.parse(handsCalls().at(-1)[1].body).self_check, false);
  }
  assert.equal(element('hands-check').disabled, false);
  assert.equal(element('hands-finish').disabled, true, 'sign requires self-check');
  hands.apprentissage.autoverifie = true;
  await element('hands-check').onclick();
  assert.equal(JSON.parse(handsCalls().at(-1)[1].body).self_check, true);
  assert.equal(element('hands-finish').disabled, false);
  await element('hands-finish').onclick();
  assert.equal(handsCalls().at(-1)[0], '/api/hands/sign_enroll_finish');
  context.setTimeout = originalTimeout;
  hands.apprentissage = null;
  await vm.runInContext('poll()', context);
  await element('hands-vocabulary').children[0].children[1].onclick();
  assert.equal(handsCalls().at(-1)[0], '/api/hands/gesture_delete');
  assert.equal(JSON.parse(handsCalls().at(-1)[1].body).person, 'personne:Léa');
  element('hands-colour').value = 'rouge'; element('colour-consent').checked = false;
  beforeHands = handsCalls().length;
  await element('hands-colour-save').onclick();
  assert.equal(handsCalls().length, beforeHands);
  element('colour-consent').checked = true;
  await element('hands-colour-save').onclick();
  assert.equal(handsCalls().at(-1)[0], '/api/hands/colour_learn');
  assert.equal(JSON.parse(handsCalls().at(-1)[1].body).consent, true);
  element('hands-person').value = 'Une autre personne';
  for (const [index, person, percent] of [[0, 'Léa', 72], [1, 'Alice', 40]]) {
    await element('hands-colours').children[index].children[1].onclick();
    assert.equal(handsCalls().at(-1)[0], '/api/hands/colour_delete');
    assert.deepEqual(JSON.parse(handsCalls().at(-1)[1].body), {person:'personne:' + person, label:'rouge'});
    assert.ok(element('hands-colours').children[index].children[0].textContent.includes(person));
    assert.ok(!element('hands-colours').children[index].children[0].textContent.includes('statistiques'));
    assert.ok(!element('hands-colours').children[index].children[0].textContent.includes(' %'));
  }
  assert.equal(element('hands-vocabulary').children[1].children[0].textContent, 'A · Léa · juste le reconnaître');
  await element('hands-vocabulary').children[1].children[1].onclick();
  assert.equal(handsCalls().at(-1)[0], '/api/hands/sign_delete');
  assert.deepEqual(JSON.parse(handsCalls().at(-1)[1].body), {person:'personne:Léa',label:'A'});
  element('hands-vocabulary').children[1].children[2].onclick();
  assert.equal(element('hands-kind').value, 'sign');
  assert.match(fs.readFileSync('cozmonaute/static/index.html', 'utf8'), /id="hands-colour-save"[^>]*>Montre-lui l’objet<\/button>/);
  statusExtra = {phase:'disconnected'};
  await vm.runInContext('poll()', context);
  assert.equal(element('hands-start').disabled, true);
  assert.equal(element('hands-yes').disabled, true);
  statusExtra = {};
  await vm.runInContext('poll()', context);
  assert.equal(speech.starts, 0, 'no microphone before explicit activation');
  assert.match(element('listen-privacy').textContent, /sur cet appareil/);
  assert.match(fs.readFileSync('cozmonaute/static/index.html', 'utf8'), /Selon ton navigateur, la transcription peut être envoyée à un service externe/);
  assert.equal(speech.processLocally, true, 'transcription must stay on the device');
  const heard = text => speech.onresult({results:[[{transcript:text}]]});
  const callCount = () => calls.filter(([url]) => url === '/api/command/called_by_name').length;
  await heard('Cozmo');
  assert.equal(callCount(), 0);
  statusExtra = {companion:{enabled:true}, life:{name:'Étoile'}, regard:{follower:'eyes',target_kind:'motion', point:[.2,.3]}};
  await vm.runInContext('poll()', context);
  assert.match(element('listen-help').textContent, /Étoile/);
  assert.match(element('gaze-status').textContent, /Il regarde : un mouvement/);
  assert.match(element('gaze-status').textContent, /les yeux suivent/);
  for (const [follower, label] of [['head', 'la tête suit'], ['body', 'le corps se tourne'], [null, 'un visage']]) {
    vm.runInContext(`renderGaze({regard:{target_kind:'face',follower:${JSON.stringify(follower)}}})`, context);
    assert.ok(element('gaze-status').textContent.includes(label));
    assert.doesNotMatch(element('gaze-status').textContent, /non renseigné|cible des yeux/);
  }
  element('listen').onclick();
  assert.equal(speech.starts, 1);
  for (const text of ['ETOILE !', 'Viens.', 'On joue ?']) await heard(text);
  assert.equal(callCount(), 3, 'custom name, accents, case and short invitations');
  assert.match(element('listen-status').textContent, /appel transmis à Étoile/);
  await heard('Bonjour étoile');
  assert.equal(calls.filter(([url]) => url === '/api/command/speech').length, 1, 'explicit greeting wins over name call');
  assert.equal(calls.find(([url]) => url === '/api/command/called_by_name')[1].body, '{}', 'no transcript sent');
  for (const text of ['Cozmo', 'étoiles', 'souviens', 'ceci est autre chose']) await heard(text);
  assert.equal(callCount(), 3, 'whole words and current name only');
  await heard('Étoile arrête');
  assert.equal(callCount(), 3, 'Stop takes priority over name calls');
  assert.equal(calls.filter(([url]) => url === '/api/command/stop').length, 1);
  callError = true;
  await heard('Étoile');
  assert.match(element('listen-status').textContent, /commande non transmise/);
  callError = false;
  const beforeStop = callCount();
  element('listen').onclick();
  assert.equal(speech.stops, 1);
  assert.equal(element('listen').textContent, 'Activer le micro');
  await heard('Étoile');
  assert.equal(callCount(), beforeStop, 'late result after stopping is ignored');
  statusExtra = {companion:{enabled:false}, regard:{target_kind:'cube'}};
  await vm.runInContext('poll()', context);
  assert.match(element('gaze-status').textContent, /un cube/);
  element('listen').onclick();
  await heard('Cozmo');
  assert.equal(callCount(), beforeStop);
  assert.match(element('listen-status').textContent, /attends la fin de sa pause/);
  await heard('Cozmo, active le compagnon');
  assert.equal(calls.filter(([url]) => url === '/api/command/companion').length, 0);
  await heard('Cozmo bonjour');
  assert.equal(calls.filter(([url]) => url === '/api/command/speech').length, 2);
  await heard('Cozmo cherche');
  assert.ok(calls.some(([url]) => url === '/api/command/search'));
  assert.equal(callCount(), beforeStop);
  // The microphone stop button stays usable when an activity begins.
  game.active = true;
  await vm.runInContext('poll()', context);
  assert.equal(element('listen').disabled, false);
  await heard('viens');
  assert.equal(callCount(), beforeStop);
  element('listen').onclick();
  game.active = false;
  speech.onerror({error:'language-not-supported'});
  assert.match(element('listen-status').textContent, /installe le français/);
  assert.equal(element('listen').textContent, 'Activer le micro');
  speech.onend();
  assert.match(element('listen-status').textContent, /installe le français/, 'end must preserve the error');
  statusExtra.life = {name:'Луна'};
  statusExtra.companion.enabled = true;
  await vm.runInContext('poll()', context);
  element('listen').onclick();
  await heard('ЛУНА !');
  assert.equal(callCount(), beforeStop + 1, 'Unicode names remain usable');
  speech.onend();
  await heard('Луна');
  assert.equal(callCount(), beforeStop + 1, 'late result after automatic end is ignored');
  for (const constructor of [undefined, class RemoteSpeech extends LocalSpeech { constructor() {super(); delete this.processLocally;} }]) {
    const localElements = new Map();
    const localElement = id => {
      if (!localElements.has(id)) localElements.set(id, {...element(id), children:[], dataset:{}, style:{setProperty(name, value){this[name] = value}}});
      return localElements.get(id);
    };
    const unsupportedContext = vm.createContext({...context,
      window:{SpeechRecognition:constructor, addEventListener(){}},
      document:{...context.document, getElementById:localElement, querySelectorAll(){return []}}
    });
    const privacyNote = 'Selon ton navigateur, la transcription peut être envoyée à un service externe.';
    localElement('listen-privacy').textContent = privacyNote;
    vm.runInContext(fs.readFileSync('cozmonaute/static/app.js', 'utf8'), unsupportedContext);
    await vm.runInContext('poll()', unsupportedContext);
    assert.equal(localElement('listen').disabled, !constructor);
    assert.equal(localElement('listen-privacy').textContent, privacyNote);
    if (!constructor) assert.match(localElement('listen-status').textContent, /indisponible/);
    else {
      assert.equal(vm.runInContext('localRecognition', unsupportedContext), false);
      localElement('listen').onclick();
      assert.equal(speech.starts, 1, 'legacy browsers keep voice commands');
      const before = calls.filter(([url]) => url === '/api/command/speech').length;
      await speech.onresult({results:[[{transcript:'bonjour'}]]});
      assert.equal(calls.filter(([url]) => url === '/api/command/speech').length, before + 1);
      await speech.onresult({results:[[{transcript:'Луна'}]]});
      assert.equal(callCount(), beforeStop + 2, 'name calls also work without local recognition');
      localElement('listen').onclick();
      assert.equal(speech.stops, 1);
    }
  }
  statusExtra = {};
  await vm.runInContext('poll()', context);
  assert.match(element('gaze-status').textContent, /aucune cible/);
  calls.length = 0;
  assert.equal(element('workspace').dataset.online, 'true', 'connecté : les commandes remplacent les explications');
  assert.equal(element('hero-title').textContent, 'Il prend ses marques.');
  assert.equal(element('hero-action').textContent, '');
  assert.equal(element('hero-action').hidden, true);
  assert.equal(element('hero-eyes').dataset.state, 'happy');
  statusExtra = {companion:{enabled:false, stopped:true}};
  await vm.runInContext('poll()', context);
  assert.equal(element('hero-action').textContent, 'Reprendre');
  assert.equal(element('companion-state').hidden, true);
  assert.equal(element('welcome-message').textContent, 'Il reste immobile jusqu’à ta reprise.');
  await element('hero-action').onclick();
  assert.equal(calls.filter(([url]) => url === '/api/command/resume').length, 1);
  statusExtra = {companion:{enabled:true, stopped:false}};
  await vm.runInContext('poll()', context);
  assert.equal(element('companion-state').textContent, 'Compagnon actif');
  statusExtra = {companion:{enabled:false, stopped:false, pause_reason:'caméra désactivée'}};
  await vm.runInContext('poll()', context);
  assert.equal(element('companion-state').textContent, 'Compagnon en pause : caméra désactivée');
  assert.notEqual(element('hero-action').textContent, 'Reprendre');
  assert.equal(calls.filter(([url]) => url === '/api/command/companion').length, 0);
  statusExtra = {};
  await vm.runInContext('poll()', context);
  const cameraFetch = context.fetch;
  context.fetch = async (url, opts) => url === '/api/camera' ? {ok:false} : cameraFetch(url, opts);
  vm.runInContext('camera = true; renderCamera()', context);
  await vm.runInContext('loadImage()', context);
  assert.match(element('camera')['aria-label'], /Désactiver la caméra/);
  assert.ok(element('camera')['aria-label'].includes(element('camera-status').textContent));
  await element('camera').onclick();
  assert.equal(JSON.parse(calls.filter(([url]) => url === '/api/command/camera').at(-1)[1].body).enabled, false);
  await element('camera-empty').onclick();
  assert.equal(JSON.parse(calls.filter(([url]) => url === '/api/command/camera').at(-1)[1].body).enabled, true);
  context.fetch = async (url, opts) => url === '/api/camera'
    ? {ok:true, blob:async()=>new Blob(['frame'])} : cameraFetch(url, opts);
  await vm.runInContext('loadImage()', context);
  assert.match(element('camera')['aria-label'], /Désactiver la caméra/);
  assert.ok(element('camera')['aria-label'].includes(element('camera-status').textContent));
  await element('camera').onclick();
  assert.equal(JSON.parse(calls.filter(([url]) => url === '/api/command/camera').at(-1)[1].body).enabled, false);
  context.fetch = cameraFetch;
  assert.equal(element('workspace').click, undefined, 'le contenu ne doit pas capter les clics de navigation : les panneaux gardent leur état et l’onglet son repère actif');
  vm.runInContext("showView('cubes')", context);
  assert.equal(element('workspace').dataset.view, 'jeux', 'the old space name redirects to Jeux');
  views[2].click();
  assert.deepEqual(panels.map(panel => panel.hidden), [true, true, false, true, true, true], 'un seul espace est visible');
  listeners.blur();
  assert.equal(calls.filter(([url]) => url === '/api/command/stop').length, 0, 'le flou sans conduite ne doit pas arrêter le suivi');
  element('stop').onclick();
  assert.equal(calls.filter(([url]) => url === '/api/command/stop').length, 1, 'le bouton arrêt doit toujours envoyer un arrêt');
  element('volume').value = '35';
  element('volume').oninput();
  element('volume').onchange();
  assert.equal(element('volume-value').textContent, '35 %');
  const volumeRequest = calls.find(([url]) => url === '/api/command/volume');
  assert.equal(JSON.parse(volumeRequest[1].body).percent, 35);
  statusExtra = {telemetry:{status:0, battery_voltage:4, x_mm:0, y_mm:0, left_mmps:0, right_mmps:0}, cubes:[{object_id:7, factory_id:11, type:'Block_LIGHTCUBE1'}]};
  await vm.runInContext('poll()', context);
  const gamesHtml = fs.readFileSync('cozmonaute/static/index.html', 'utf8').split('id="view-jeux"')[1].split('id="view-studio"')[0];
  assert.deepEqual([...gamesHtml.matchAll(/data-game="([^"]+)"/g)].map(match => match[1]),
    ['feu_vert', 'memoire_cubes']);
  assert.ok(!gamesHtml.includes('Cache-cache'));
  assert.ok(!gamesHtml.includes('Suite de couleurs'));
  assert.ok(!gamesHtml.includes('id="game-cube"'), 'aucun sélecteur de cube pour jouer');
  assert.ok(!gamesHtml.includes('id="game-stop"'), 'une seule commande de partie');
  assert.ok(!gamesHtml.includes('<details'), 'aucun sous-menu dans Jeux');
  assert.ok(!gamesHtml.includes('0 / 6'), 'aucun score avant la partie');
  const settingsHtml = fs.readFileSync('cozmonaute/static/index.html', 'utf8').split('id="view-settings"')[1];
  for (const id of ['game-options', 'cube-settings']) {
    assert.ok(settingsHtml.includes(`id="${id}"`), `${id} est dans les réglages`);
  }
  assert.ok(!settingsHtml.includes('id="game-learning"'));
  const settingsTabs = settingsHtml.split('class="settings-tabs"')[1].split('</div>')[0];
  assert.deepEqual([...settingsTabs.matchAll(/data-settings-tab="([^"]+)"/g)].map(match => match[1]),
    ['connection', 'voice', 'llm', 'memory', 'meeting', 'robot', 'games', 'cubes']);
  assert.ok(!gamesHtml.includes('reste à vérifier'));
  vm.runInContext("active = 'forward'; driveTimer = 2", context);
  await chooseGame('feu_vert');
  const gameRequest = calls.find(([url]) => url === '/api/command/game_play');
  assert.deepEqual(JSON.parse(gameRequest[1].body), {name:'feu_vert'});
  assert.equal(element('game-level').disabled, true);
  assert.equal(element('game-start').disabled, false, 'arrêter reste disponible');
  assert.equal(element('game-start').textContent, 'Arrêter la partie');
  assert.equal(vm.runInContext('active', context), null);
  assert.equal(element('hero-action').textContent, 'Voir la partie');
  views[2].click();
  assert.equal(element('hero-action').hidden, true, 'already in games: no redundant navigation');
  views[0].click();
  assert.equal(element('hero-action').hidden, true, 'Companion uses the controller instead of a main play button');
  element('mood-jeu').onclick();
  assert.equal(element('hero-action').hidden, true);
  assert.deepEqual(panels.map(panel => panel.hidden), [true, true, false, true, true, true]);
  await element('game-start').onclick();
  assert.equal(element('game-start').textContent, 'Rejouer');
  statusExtra = {telemetry:{status:0, battery_voltage:4, x_mm:0, y_mm:0, left_mmps:0, right_mmps:0}, vie:{jeux_debloques:[]}, cubes:[]};
  await vm.runInContext('poll()', context);
  await chooseGame('memoire_cubes');
  assert.equal(element('game-start').disabled, false, 'les cubes sont préparés automatiquement');
  assert.equal(element('game-title').textContent, 'Mémoire');
  assert.equal(element('game-status').textContent, 'À toi !');
  assert.match(element('game-score').textContent, /Manche 1 sur 3/);
  await element('game-start').onclick();
  for (const name of ['feu_vert']) {
    await chooseGame(name);
    assert.equal(JSON.parse(calls.filter(([url]) => url === '/api/command/game_play').at(-1)[1].body).name, name);
    assert.equal(element('game-list').hidden, true);
    await element('game-start').onclick();
  }
  game = {name:'feu_vert', active:false, state:'idle', preparation:{name:'feu_vert', state:'connecting', message:'Secoue le cube 2 pour le réveiller.'}};
  await vm.runInContext('poll()', context);
  assert.equal(element('game-start').textContent, 'Arrêter la partie');
  assert.equal(element('game-start').disabled, false);
  assert.equal(element('game-status').textContent, 'Secoue le cube 2 pour le réveiller.');
  assert.ok(gameChoices.every(button => button.disabled));
  await element('game-start').onclick();
  assert.equal(element('game-screen').hidden, true, 'Stop revient à la liste');
  assert.notEqual(element('hero-title').textContent, 'Préparation interrompue');
  game = {state:'cancelled', active:false, preparation:{name:'memoire_cubes', state:'cancelled', message:'Arrêt demandé.'}};
  await vm.runInContext('poll()', context);
  assert.equal(element('game-screen').hidden, true);
  assert.notEqual(element('hero-title').textContent, 'Préparation interrompue');
  game = {name:'memoire_cubes', state:'idle', active:false, preparation:{name:'memoire_cubes', state:'failed', message:'Le cube 3 dort. Secoue-le, puis touche Réessayer.'}};
  vm.runInContext("gameChoice = 'feu_vert'; dismissedGame = null", context);
  await vm.runInContext('poll()', context);
  assert.equal(element('game-title').textContent, 'Mémoire', 'l’échec suit le jeu après rechargement');
  assert.match(element('game-status').textContent, /cube 3/);
  assert.match(element('welcome-message').textContent, /cube 3/);
  assert.equal(element('game-start').textContent, 'Réessayer');
  assert.equal(element('game-check-cubes').hidden, false);
  game = {name:'feu_vert', state:'finished', active:false, score:2, total_rounds:6, best_ms:410,
    results:[{round:1,outcome:'hit',elapsed_ms:410},{round:2,outcome:'early'},{round:3,outcome:'miss'}]};
  statusExtra.progress = {level:0,levels:[{best_score:6}]};
  await vm.runInContext('poll()', context);
  assert.equal(element('game-list').hidden, true);
  assert.equal(element('game-score').textContent, '2 / 6');
  assert.equal(element('game-results').children.length, 3);
  assert.equal(element('game-results').children[0].className, 'success');
  assert.match(element('game-record').textContent, /0,41 s.*Record 6 \/ 6/);
  statusExtra.progress = {level:0,levels:[{}]};
  await vm.runInContext('poll()', context);
  assert.equal(element('game-record').textContent, 'Meilleur temps 0,41 s');
  await element('game-start').onclick();
  assert.equal(JSON.parse(calls.filter(([url]) => url === '/api/command/game_play').at(-1)[1].body).name, 'feu_vert');
  await element('game-start').onclick();
  game = {name:'memoire_cubes', state:'finished', active:false, score:2, total_rounds:3};
  await vm.runInContext('poll()', context);
  assert.match(element('game-record').textContent, /2 suites retrouvées/);
  await element('game-change').onclick();
  await vm.runInContext('poll()', context);
  assert.equal(element('game-screen').hidden, true, 'changer de jeu garde la liste ouverte au prochain état');
  game.preparation = {name:'memoire_cubes',state:'connecting',message:'Secoue le cube 3 pour le réveiller.'};
  await vm.runInContext('poll()', context);
  assert.equal(element('game-stage').dataset.ending, 'false', 'un ancien résultat ne masque pas une préparation');
  assert.equal(element('game-record').hidden, true);
  game = {state:'idle',active:false};
  statusExtra.telemetry.battery_voltage = 3.2;
  await vm.runInContext('poll()', context);
  assert.ok(gameChoices.every(button => button.disabled));
  assert.match(element('game-list-note').textContent, /Recharge/);
  statusExtra.telemetry.battery_voltage = 4;
  statusExtra.cubes = [{object_id:7, factory_id:11, type:'Block_LIGHTCUBE1', color:'blue'},
                       {object_id:8, factory_id:12, type:'Block_LIGHTCUBE2', color:'green'}];
  await vm.runInContext('poll()', context);
  const swatches = [];
  element('cube-controls').append = (...items) => swatches.push(...items);
  vm.runInContext('cubeSignature = null; renderCubes([], lastGameStatus.cubes)', context);
  const palettes = swatches.filter(item => item.className === 'cube-swatches');
  assert.equal(palettes.length, 2, 'chaque cube relié a son choix de couleur');
  assert.equal(palettes[0].children[2]['aria-pressed'], 'true');
  await palettes[1].children[0].onclick();
  await new Promise(resolve => setImmediate(resolve));
  const colorRequest = calls.find(([url]) => url === '/api/cubes/color');
  assert.deepEqual(JSON.parse(colorRequest[1].body), {object_id:8, color:'red'});
  // Memory starts with one command, even without confirmed or connected cubes.
  statusExtra.cubes_multi = {confirmed:false, diagnostic_running:false, last_result:'Non confirmé', cubes:[]};
  statusExtra.cubes = [];
  await vm.runInContext('poll()', context);
  assert.equal(element('game-start').disabled, false);
  await element('game-diagnose').onclick();
  assert.deepEqual(JSON.parse(calls.find(([url]) => url === '/api/command/cubes_diagnostic')[1].body), {explicit:true});
  await chooseGame('memoire_cubes');
  const memoryStart = JSON.parse(calls.filter(([url]) => url === '/api/command/game_play').at(-1)[1].body);
  assert.deepEqual(memoryStart, {name:'memoire_cubes'});
  await element('game-start').onclick();
  statusExtra = {};
  await vm.runInContext('poll()', context);
  views[1].click();
  assert.equal(context.document.activeElement.dataset.drive, 'forward', 'Explorer donne le focus au pilotage');
  context.document.activeElement = {tagName:'SUMMARY'};
  const drivesBefore = calls.filter(([url]) => url === '/api/command/drive').length;
  listeners.keydown({key:'ArrowUp',preventDefault(){}});
  assert.equal(calls.filter(([url]) => url === '/api/command/drive').length, drivesBefore, 'les flèches dans un panneau ne pilotent pas le robot');
  context.document.activeElement = {tagName:'BODY'};
  element('speed').value = '40';
  listeners.keydown({key:'ArrowUp',preventDefault(){}});
  listeners.keyup({key:'ArrowUp',preventDefault(){}});
  assert.equal(calls.filter(([url]) => url === '/api/command/drive').length, drivesBefore + 2);
  vm.runInContext(`renderSenses({phase:'connected', vie:{age:'4 jours', stade_label:'Enfant',
    explication:'Pour devenir un adulte, il lui manque 26 jours d’âge et 8 parties de jeu.', phase_label:'Soirée calme', vacances:true},
    besoins:{repos:{valeur:.8, cause:'sommeil sur le chargeur'}, jeu:{valeur:.3, cause:'temps écoulé'}, entretien:{valeur:.7, cause:'nettoyage'}}})`, context);
  assert.equal(element('sense-age').textContent, '4 jours');
  assert.equal(element('sense-stage').textContent, 'Enfant');
  assert.match(element('sense-stage-next').textContent, /26 jours d’âge et 8 parties/);
  assert.equal(element('sense-day').textContent, 'Soirée calme · en vacances');
  assert.equal(element('mood-repos').dataset.level, 'ok');
  assert.match(element('mood-repos')['aria-label'], /Repos : reposé$/);
  assert.equal(element('need-repos-icon').href, '#mood-sun');
  assert.equal(element('mood-jeu').dataset.level, 'mid');
  assert.match(element('mood-jeu').title, /Jeu : envie de jouer.*Ouvrir les jeux/);
  vm.runInContext(`renderSenses({phase:'connected', besoins:{entretien:{valeur:.2,cause:'temps'}}})`, context);
  assert.equal(element('life-maintenance').dataset.level, 'low');
  assert.match(element('life-maintenance')['aria-label'], /Soins : très sale.*déclarer nettoyé/);
  const maintenanceCount = () => calls.filter(([url]) => url === '/api/memory/maintenance').length;
  const beforeCleaning = maintenanceCount();
  const cleaning = element('life-maintenance').onclick();
  assert.equal(element('life-maintenance').disabled, true);
  await element('life-maintenance').onclick();
  await cleaning;
  assert.equal(maintenanceCount(), beforeCleaning + 1);
  assert.equal(element('life-care-status').textContent, 'Nettoyé');
  vm.runInContext(`renderSenses({phase:'connected', besoins:{entretien:{valeur:.9,cause:'nettoyage'}}})`, context);
  await element('life-maintenance').onclick();
  assert.equal(maintenanceCount(), beforeCleaning + 1, 'already clean: no repeated declaration');
  assert.equal(element('life-care-status').textContent, 'Tout propre');
  vm.runInContext("companionFeedback = ''", context);
  vm.runInContext(`renderSenses({phase:'disconnected'})`, context);
  assert.equal(element('sense-age').textContent, '—');
  assert.equal(element('sense-stage-next').textContent, '');
  assert.match(element('mood-repos')['aria-label'], /état inconnu/);
  assert.equal(element('life-maintenance').disabled, true);
  vm.runInContext(`renderHero({phase:'connected', lifecycle:'awake', companion:{enabled:true},
    telemetry:{status:0,battery_voltage:3.5}, charger_search:{state:'failed',active:false}})`, context);
  assert.equal(element('welcome-message').textContent, 'Je n’ai pas trouvé mon chargeur. Pose-moi dessus.');
  // Sa vie : la naissance, son nom, l'invitation à faire connaissance.
  vm.runInContext(`renderHero({phase:'connected', lifecycle:'waking', lifecycle_variant:'birth', life:{name:null, newborn:true}})`, context);
  assert.equal(element('hero-title').textContent, 'Cozmo vient au monde…');
  assert.equal(element('hero-action').disabled, true, 'rien à lancer pendant la naissance ; Arrêt reste disponible');
  vm.runInContext(`renderHero({phase:'connected', lifecycle:'awake', telemetry:{status:0, battery_voltage:4, x_mm:0, y_mm:0, left_mmps:0, right_mmps:0}, companion:{enabled:false},
    life:{name:null, newborn:true}})`, context);
  assert.equal(element('welcome-message').textContent, 'Il va vivre sa naissance.');
  const born = {name:null, born_at:'2026-11-27T10:00:00.000Z', newborn:false, first_face:true, known_faces:0, invite:true, reunion_days:null};
  vm.runInContext(`renderHero({phase:'connected', lifecycle:'awake', telemetry:{status:0, battery_voltage:4, x_mm:0, y_mm:0, left_mmps:0, right_mmps:0}, companion:{enabled:true}, life:${JSON.stringify(born)}})`, context);
  assert.equal(element('hero-action').textContent, 'Lui donner un nom', 'après la naissance, l’accueil invite à le nommer');
  vm.runInContext(`renderHero({phase:'connected', lifecycle:'awake', telemetry:{status:0, battery_voltage:4, x_mm:0, y_mm:0, left_mmps:0, right_mmps:0}, companion:{enabled:true}, life:${JSON.stringify({...born, name:'Pixel'})}})`, context);
  assert.equal(element('hero-title').textContent, 'Pixel est avec toi', 'son nom remplace « Cozmo »');
  assert.equal(element('hero-action').textContent, 'Faire connaissance');
  vm.runInContext(`renderLife({phase:'connected', life:${JSON.stringify({...born, name:'Pixel'})}})`, context);
  assert.equal(element('life-invite').hidden, false);
  assert.equal(element('life-invite-name').hidden, true, 'déjà nommé : seule la rencontre reste proposée');
  assert.equal(element('sense-birth').textContent, 'Le 27 novembre 2026');
  element('life-name').value = '  Nougat ';
  await element('life-name-save').onclick();
  const naming = calls.find(([url]) => url === '/api/memory/name');
  assert.equal(JSON.parse(naming[1].body).nom, 'Nougat');
  vm.runInContext("renderHero({phase:'lost'})", context);
  const beforeConnect = calls.filter(([url]) => url === '/api/connect').length;
  const firstConnect = element('hero-action').onclick();
  assert.equal(element('hero-action').disabled, true, 'un clic désactive immédiatement la connexion');
  element('hero-action').onclick();
  await firstConnect;
  assert.equal(calls.filter(([url]) => url === '/api/connect').length, beforeConnect + 1, 'un double clic envoie une seule demande');
  const beforeNavigation = calls.filter(([url, opts]) => opts?.method === 'POST').length;
  vm.runInContext("showView('journal')", context);
  assert.equal(element('workspace').dataset.view, 'journal');
  vm.runInContext('openAcquaintance()', context);
  assert.equal(element('workspace').dataset.view, 'teach');
  assert.equal(element('face-enroll').open, true);
  assert.equal(element('face-name').focused, true);
  assert.equal(calls.filter(([url, opts]) => opts?.method === 'POST').length, beforeNavigation);
  vm.runInContext("showView('companion')", context);
  statusExtra = {life:{name:'Neo'}, telemetry:{status:0, battery_voltage:3.6, battery_percent:9, x_mm:0, y_mm:0, left_mmps:0, right_mmps:0},
    companion:{enabled:true, low_battery_voltage:3.5, battery_low_voltage:3.7, mood:{confiance:.5, envie_de_jouer:.5, calme:-.5}},
    events:[{message:'Neo joue'}, {message:'Neo joue'}, {message:'Cozmo est prêt'}]};
  await vm.runInContext('poll()', context);
  assert.equal(element('battery-badge').dataset.level, 'ok', 'voltage uses the same server threshold as games and the greeting');
  assert.equal(element('hero-context').hidden, true, 'ordinary posture and battery stay quiet');
  assert.equal(element('hero-action').hidden, true);
  assert.equal(vm.runInContext('moodSentence(lastStatus)', context), 'Confiant et joueur, un peu agité.');
  assert.equal(element('events').children.length, 2, 'identical recent messages appear once');
  assert.equal(element('events').children[0].textContent, 'Neo est prêt');
  statusExtra.telemetry.battery_voltage = 3.4;
  await vm.runInContext('poll()', context);
  assert.equal(element('battery-badge').dataset.level, 'low');
  assert.equal(element('hero-context').textContent, 'Batterie basse');
  assert.match(element('game-status').textContent, /Recharge Neo/);
  statusExtra.telemetry.status = 0x8;
  await vm.runInContext('poll()', context);
  assert.match(element('hero-context').textContent, /Dans tes bras/);
  // Settings and the journal share memory data, including stages and birthdays.

  const memory = {state:'open', robot:'1234', souvenirs:[], personnes:[], partage_noms:false, partage_possible:true,
    vie:{naissance_a:'2026-11-21T10:00:00Z', nom:'Pixel'}, rythme:{vacances:false},
    episodes:[{kind:'jeu', activities:['feu_vert', 'cache_cache', 'suite_couleurs'], participants:['personne:1'], outcome:'lost', complete:false,
      started_at:'2026-12-01T10:00:00Z', ended_at:'2026-12-01T10:02:00Z', feeling:{label:'calme'}}],
    reflections:[{day:'2026-12-01',text:'J’ai perdu au Cache-cache et à la Suite de couleurs.',nature:'interprétation',complete:false,transient:true},
      {day:'2026-12-01',text:'Ne pas présenter ceci comme une réflexion.',nature:'observation'}],
    jalons:[{date:'2026-11-28T10:00:00Z', type:'anniversaire', texte:'Une semaine !'},
      {date:'2026-11-24T10:00:00Z', type:'stade', texte:'Cozmo devient enfant'}]};
  let holidayError = false;
  context.fetch = async (url, options) => {
    calls.push([url, options]);
    if (url === '/api/memory/erase') { memory.episodes = []; memory.reflections = []; }
    if (url === '/api/memory/holidays') {
      if (holidayError) return {ok:false, json:async()=>({error:'Connecte Cozmo pour préparer ses vacances.'})};
      memory.rythme.vacances = JSON.parse(options.body).enabled;
    }
    return {ok:true, json:async()=>memory};
  };
  element('memory-milestones').replaceChildren = (...items) => { element('memory-milestones').items = items; };
  element('settings-panel-memory').hidden = false;
  context.document.createElement = () => ({append(...children){this.children = children;}});
  vm.runInContext(fs.readFileSync('cozmonaute/static/memory.js', 'utf8'), context);
  await new Promise(resolve => setImmediate(resolve));
  assert.match(element('memory-episodes').children[0].children[0].textContent, /Feu vert.*personne|Feu vert.*1/);
  assert.match(element('memory-episodes').children[0].children[0].textContent, /Pixel a perdu.*Impression : calme/);
  assert.match(element('memory-episodes').children[0].children[1].textContent, /Souvenirs incomplets/);
  assert.doesNotMatch(element('memory-episodes').children[0].children[1].textContent, /Déduction/);
  assert.match(element('memory-episodes').children[0].children[0].textContent, /Cache-cache.*Suite de couleurs/);
  assert.equal(element('memory-reflections').children.length, 1);
  assert.match(element('memory-reflections').children[0].children[0].textContent, /Cache-cache.*Suite de couleurs/);
  assert.match(element('memory-reflections').children[0].children[1].textContent, /Interprétation$/);
  assert.equal(element('memory-holidays').checked, false);
  assert.equal(element('memory-holidays').disabled, false);
  assert.equal(element('memory-milestones').items.length, 2);
  assert.equal(element('memory-milestones').items[0].children[0].textContent, 'Une semaine !');
  assert.equal(element('memory-milestones').items[1].children[0].textContent, 'Pixel devient enfant');
  assert.equal(element('memory-milestones').hidden, false);
  assert.equal(element('memory-milestones-empty').hidden, true);
  for (const enabled of [true, false]) {
    element('memory-holidays').checked = enabled;
    const changing = element('memory-holidays').onchange();
    assert.equal(element('memory-holidays').disabled, true);
    await changing;
    assert.equal(element('memory-holidays').checked, enabled);
    assert.equal(element('memory-holidays').disabled, false);
  }
  holidayError = true;
  element('memory-holidays').checked = true;
  await element('memory-holidays').onchange();
  assert.equal(element('memory-holidays').checked, false, 'a failed command restores the saved setting');
  assert.match(element('memory-holidays-status').textContent, /Connecte Cozmo/);
  context.confirm = () => true;
  element('memory-erase-all').onclick();
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(JSON.parse(calls.find(([url]) => url === '/api/memory/erase')[1].body), {portee:'tout'});
  assert.equal(element('memory-episodes').children.length, 0, 'erasure refreshes episodes');
  assert.equal(element('memory-reflections').children.length, 0, 'erasure refreshes reflections');
  assert.equal(element('memory-erase-all').disabled, false);
  context.confirm = () => false;
  memory.state = 'closed'; memory.rythme = null; memory.jalons = [];
  await element('memory-holidays').onchange();
  assert.equal(element('memory-holidays').disabled, true);
  assert.equal(element('memory-milestones-empty').hidden, false);
  assert.equal(element('memory-episodes-empty').hidden, false);
  assert.equal(element('memory-reflections-empty').hidden, false);
  assert.equal(element('memory-episodes').children.length, 0, 'closed memory clears stale episodes');
  // Meeting is opt-in; settings never open a network endpoint on load.
  context.window.location = {pathname:'/settings', hash:'#meeting'};
  context.window.history = {replaceState(){}};
  let meeting = {enabled:false,paired:false,state:'off',meetings:0,familiar:false,visual_detection:false};
  let meetingError = false;
  const meetingCalls = [];
  context.fetch = async (url, options) => {
    if (url.startsWith('/api/meeting/')) {
      meetingCalls.push([url, JSON.parse(options.body)]);
      if (meetingError) return {ok:false,json:async()=>({error:'Les codes ne correspondent pas.'})};
      if (url.endsWith('/settings')) meeting = {...meeting, enabled:JSON.parse(options.body).enabled, state:'pairing'};
      if (url.endsWith('/pair')) meeting = {...meeting,local_confirmed:true};
      return {ok:true,json:async()=>meeting};
    }
    return {ok:true,json:async()=>({wifi:{state:'idle',available:false},robot_ip:'',wifi_ssid:''})};
  };
  element('connection-config-form').setAttribute = () => {};
  vm.runInContext(fs.readFileSync('cozmonaute/static/settings.js', 'utf8'), context);
  await new Promise(resolve => setImmediate(resolve));
  const meetingStatus = phase => context.window.connectionSettings.renderStatus({phase,rencontre:meeting});
  meetingStatus('connected');
  assert.equal(meetingCalls.length, 0);
  assert.equal(element('meeting-code').textContent, '—');
  assert.equal(element('meeting-seen').disabled, true);
  element('meeting-interface').value = '127.0.0.1'; element('meeting-port').value = '41080';
  element('meeting-peer').value = '127.0.0.1'; element('meeting-peer-port').value = '41081';
  const activating = element('meeting-config-form').onsubmit({preventDefault(){}});
  assert.equal(element('meeting-enable').disabled, true);
  await activating;
  assert.deepEqual(meetingCalls.at(-1), ['/api/meeting/settings', {enabled:true,interface:'127.0.0.1',port:41080,peer_address:'127.0.0.1',peer_port:41081}]);
  assert.equal(element('meeting-pair').disabled, true, 'wait for the actual comparison code');
  meeting.code = '123456'; meetingStatus('connected');
  assert.equal(element('meeting-code').textContent, '123456');
  element('meeting-code-entry').value = '654321'; meetingError = true;
  await element('meeting-pair-form').onsubmit({preventDefault(){}});
  assert.match(element('meeting-feedback').textContent, /ne correspondent pas/);
  assert.equal(element('meeting-seen').disabled, true);
  meetingError = false; element('meeting-code-entry').value = '123456';
  await element('meeting-pair-form').onsubmit({preventDefault(){}});
  assert.deepEqual(meetingCalls.at(-1), ['/api/meeting/pair', {code:'123456'}]);
  assert.equal(element('meeting-seen').disabled, true, 'local confirmation alone is insufficient');
  meeting.paired = true; meeting.state = 'waiting'; meetingStatus('connected');
  assert.equal(element('meeting-seen').disabled, false);
  await element('meeting-seen').onclick();
  assert.deepEqual(meetingCalls.at(-1), ['/api/meeting/seen', {}]);
  meetingStatus('disconnected'); assert.equal(element('meeting-seen').disabled, true);
  await element('meeting-disable').onclick();
  assert.deepEqual(meetingCalls.at(-1), ['/api/meeting/settings', {enabled:false}]);
  assert.equal(element('meeting-code-entry').value, '');
  context.window.connectionSettings.renderStatus({phase:'disconnected'});
  assert.equal(element('meeting-enable').disabled, true, 'unknown status disables actions');
  // The editor can prepare, preview, save and reload offline; robot playback stays gated.
  context.document.createElement = () => ({children:[], style:{}, setAttribute(name,value){this[name]=value}, append(...items){this.children.push(...items)}});
  element('studio-request-form').closest = () => ({hidden:false});
  const editorCalls = [], stored = [], revoked = [];
  context.Blob = Blob; context.Uint8Array = Uint8Array; context.atob = atob;
  context.performance = {now:()=>0};
  let objectId = 0;
  context.URL = {createObjectURL(){return 'blob:' + ++objectId},revokeObjectURL(url){revoked.push(url)}};
  element('editor-audio').pause = () => {};
  element('editor-audio').play = async () => {};
  for (const [id,value] of Object.entries({name:'mon_salut',label:'Mon salut',duration:'2000',track:'face',at:'0',ease:'doux',
    width:'1',height:'1',lid:'0',look:'0',angle:'0',mm:'32',color:'#00b5a8',emotion:'joie',intensity:'0.6',pitch:'430'})) element('editor-' + id).value = value;
  let deferredPreview = null;
  context.window.consolePost = async (url, data) => {
    editorCalls.push([url,JSON.parse(JSON.stringify(data))]);
    if (url.endsWith('/preview')) {
      if (deferredPreview) return deferredPreview;
      return {duration_ms:2000,messages:['Vitesse de tête limitée à 60 °/s.'],sounds:[],frames:[
        {at_ms:0,image:'iVBORw0KGgo=',head_deg:0,lift_mm:32,color:[0,0,0]},
        {at_ms:2000,image:'iVBORw0KGgo=',head_deg:15,lift_mm:50,color:[0,100,80]}]};
    }
    if (url.endsWith('/save')) { stored.push(JSON.parse(JSON.stringify(data.document))); return data.document; }
    if (url.endsWith('/load')) return stored[0];
    return {ok:true};
  };
  context.fetch = async (url, options) => {
    if (url === '/api/creations/sound') {editorCalls.push([url,JSON.parse(options.body)]); return {ok:true,blob:async()=>new Blob(['wav'])};}
    return {ok:true,json:async()=>({animations:stored,sounds:[]})};
  };
  vm.runInContext(fs.readFileSync('cozmonaute/static/editor.js', 'utf8'), context);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(element('editor-tracks').children.length, 5);
  assert.equal(element('editor-play').disabled, true);
  assert.match(element('editor-creations').children[0].textContent, /première animation/);
  const trackLine = index => element('editor-tracks').children[index].children[1];
  trackLine(0).children[0].onclick();
  assert.equal(element('editor-update').disabled, false);
  element('editor-at').value = '500'; element('editor-ease').value = 'rebond';
  element('editor-update').onclick();
  assert.equal(trackLine(0).children[0].textContent, '500 ms');
  let prevented = false;
  trackLine(0).children[0].onkeydown({key:'ArrowRight',shiftKey:true,preventDefault(){prevented=true}});
  assert.equal(prevented, true);
  assert.equal(trackLine(0).children[0].textContent, '510 ms');
  element('editor-at').value = '1000'; element('editor-update').onclick();
  assert.match(element('editor-feedback').textContent, /autre point/);
  trackLine(0).children[0].onkeydown({key:'Delete',preventDefault(){}});
  assert.equal(trackLine(0).children.length, 1);
  element('editor-track').value = 'sound'; element('editor-track').onchange();
  element('editor-at').value = '300'; element('editor-add').onclick();
  assert.equal(trackLine(4).children.length, 1);
  await element('editor-listen').onclick();
  assert.equal(editorCalls.at(-1)[0], '/api/creations/sound');
  assert.deepEqual(editorCalls.at(-1)[1], {emotion:'joie',intensity:.6,pitch_hz:430,seed:0});
  await element('editor-preview-run').onclick();
  assert.equal(element('editor-scrub').disabled, false);
  assert.match(element('editor-limits').children[0].textContent, /Vitesse/);
  element('editor-scrub').value = '2000'; element('editor-scrub').oninput();
  assert.equal(element('editor-head-gauge').value, 15);
  assert.equal(element('editor-lift-gauge').value, 50);
  await element('editor-save').onclick();
  assert.equal(stored.length, 1);
  assert.equal(stored[0].tracks.sound[0].voice.emotion, 'joie');
  assert.equal(element('editor-creations').children[0].children[1].textContent, 'Ouvrir');
  await element('editor-creations').children[0].children[1].onclick();
  assert.equal(element('editor-name').value, 'mon_salut');
  assert.equal(revoked.length, 2);
  const editor = context.window.animationEditor;
  editor.renderStatus({phase:'connected',lifecycle:'awake',telemetry:{age_s:0}});
  assert.equal(element('editor-play').disabled, false);
  await element('editor-play').onclick();
  assert.equal(editorCalls.at(-1)[0], '/api/creations/play');
  editor.renderStatus({phase:'connected',lifecycle:'awake',telemetry:{age_s:0},game:{active:true}});
  assert.equal(element('editor-play').disabled, true);
  await element('editor-stop').onclick();
  assert.equal(editorCalls.at(-1)[0], '/api/command/stop');
  let releasePreview;
  deferredPreview = new Promise(resolve => {releasePreview=resolve});
  const preparing = element('editor-preview-run').onclick();
  editor.cancel();
  releasePreview({duration_ms:2000,messages:[],frames:[],sounds:[]});
  await preparing;
  assert.equal(element('editor-scrub').disabled, true, 'Stop invalidates a pending preview');
  // The Studio prepares without commands and requires a separate explicit launch.
  const studioCalls = [], proposal = {format:'cozmo-rea.program',version:1,name:'Salut',steps:[
    {op:'face',name:'rea:bonjour'}, {op:'speech',text:'Bonjour !'}, {op:'sound',name:'rea:bonjour'}]};
  let engineAvailable = true, releasePlan = null;
  const studioSaved = [{id:'a'.repeat(32),name:'<img src=x onerror=alert(1)>',step_count:3,created_at:'2026-12-06T12:00:00Z'}];
  const requestPanel = {hidden:false};
  element('studio-request-form').closest = () => requestPanel;
  element('studio-request-form').setAttribute = () => {};
  context.document.createElement = () => ({children:[],dataset:{},focus(){},classList:{toggle(){},add(){},remove(){}},
    setAttribute(){},removeAttribute(){},append(...items){this.children.push(...items)}});
  element('studio-request-layout').classList = {add(){},remove(){}};
  element('studio-import-file').click = () => {};
  context.fetch = async (url, options) => {
    studioCalls.push([url,options?.body ? JSON.parse(options.body) : undefined]);
    if (url === '/api/llm') return {ok:true,json:async()=>({available:engineAvailable,selected:'api',
      config:{provider:'api',api_type:'openai',base_url:'http://localhost/v1',model:''}})};
    if (url === '/api/studio/plan') {
      if (releasePlan) return releasePlan;
      return {ok:true,json:async()=>({program:proposal,summary:{expanded_steps:3}})};
    }
    if (url === '/api/studio/creations') return {ok:true,json:async()=>studioSaved};
    if (url === '/api/studio/creations/save' || url === '/api/studio/creations/import') return {ok:true,json:async()=>studioSaved[0]};
    if (url === '/api/studio/creations/delete') {studioSaved.splice(0); return {ok:true,json:async()=>({deleted:true})};}
    return {ok:true,json:async()=>({ok:true})};
  };
  vm.runInContext(fs.readFileSync('cozmonaute/static/studio.js','utf8'),context);
  await new Promise(resolve => setImmediate(resolve));
  element('studio-request').value = 'Dis bonjour'; element('studio-request').oninput();
  assert.equal(element('studio-run').disabled,false,'a proposal can be prepared offline');
  await element('studio-request-form').onsubmit({preventDefault(){}});
  assert.equal(element('studio-plan-steps').children.length,3);
  assert.equal(element('studio-launch').disabled,true,'offline execution is unavailable');
  assert.equal(studioCalls.some(([url]) => url.includes('program_start')),false);
  context.window.sequenceStudio.renderStatus({phase:'connected',program:{active:false}});
  assert.equal(element('studio-launch').disabled,false);
  assert.equal(element('studio-plan-steps').children[0].children.length, 0, 'steps expose no editor');
  await element('studio-save').onclick();
  assert.deepEqual(studioCalls.find(([url]) => url.endsWith('/creations/save'))[1], {program:proposal});
  assert.equal(element('studio-save').disabled, true, 'one save per proposal prevents duplicate taps');
  assert.equal(element('studio-creations').children[0].children[0].textContent, studioSaved[0].name, 'hostile titles are text');
  const creationActions = () => element('studio-creations').children[0].children[2].children;
  assert.match(creationActions()[1].href, /a{32}\.json$/);
  creationActions()[2].onclick();
  assert.match(element('studio-creations').children[0].children[0].textContent, /Supprimer/);
  assert.equal(studioCalls.some(([url]) => url.endsWith('/creations/delete')), false, 'delete needs inline confirmation');
  creationActions()[1].onclick();
  await creationActions()[0].onclick();
  assert.deepEqual(studioCalls.find(([url]) => url.endsWith('/creations/play'))[1], {id:'a'.repeat(32)});
  context.window.sequenceStudio.renderStatus({phase:'connected',program:{active:false}});
  creationActions()[2].onclick();
  await creationActions()[0].onclick();
  assert.equal(element('studio-creations').children.length, 1, 'empty state after confirmed delete');
  element('studio-import-file').files = [{name:'salut.json',size:100,text:async()=>JSON.stringify(proposal)}];
  await element('studio-import-file').onchange();
  assert.deepEqual(studioCalls.find(([url]) => url.endsWith('/creations/import'))[1], {json:JSON.stringify(proposal)});
  const importCount = studioCalls.filter(([url]) => url.endsWith('/creations/import')).length;
  element('studio-import-file').files = [{name:'large.json',size:65537,text:async()=>''}];
  await element('studio-import-file').onchange();
  assert.equal(studioCalls.filter(([url]) => url.endsWith('/creations/import')).length, importCount);
  await element('studio-launch').onclick();
  assert.deepEqual(studioCalls.find(([url]) => url.includes('program_start'))[1],{program:proposal});
  context.window.sequenceStudio.renderStatus({phase:'connected',program:{active:false}});
  element('studio-request').oninput();
  assert.equal(element('studio-launch').disabled,true,'editing invalidates the plan');
  let finishPlan;
  releasePlan = new Promise(resolve => {finishPlan = resolve;});
  const analyzing = element('studio-request-form').onsubmit({preventDefault(){}});
  await element('studio-stop').onclick();
  assert.equal(studioCalls.at(-1)[0], '/api/command/program_stop');
  finishPlan({ok:true,json:async()=>({program:proposal,summary:{expanded_steps:3}})});
  await analyzing;
  assert.equal(element('studio-launch').disabled,true,'Stop discards late proposals');
  assert.equal(element('studio-plan').hidden,true);
  engineAvailable = false;
  vm.runInContext(fs.readFileSync('cozmonaute/static/studio.js','utf8'),context);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(element('studio-request-form').hidden,true);
  assert.equal(element('llm-availability').textContent, 'Aucun assistant n’est disponible sur cet ordinateur.');
  element('studio-tab-expressions').onclick();
  assert.equal(element('studio-panel-expressions').hidden, false, 'expressions remain reachable without an engine');
  element('studio-tab-creations').onclick();
  assert.equal(element('studio-panel-creations').hidden, false, 'saved sequences remain reachable without an engine');
  await new Promise(resolve => setImmediate(resolve));
  // Expressions work without an assistant and only expose available catalogue entries.
  const previousQueryAll = context.document.querySelectorAll;
  const previousPost = context.window.consolePost;
  const mediaTabs = ['animations','sounds'].map(tab => ({dataset:{mediaTab:tab},classList:{toggle(){}},setAttribute(){}}));
  context.document.querySelectorAll = selector => selector === '[data-media-tab]' ? mediaTabs
    : selector === '.media-card' ? element('media-list').children.map(item => item.children[0]) : previousQueryAll.call(context.document, selector);
  context.document.createTextNode = text => ({textContent:text});
  element('media-motion').checked = false;
  const mediaCalls = [];
  context.window.consolePost = async (...args) => {mediaCalls.push(JSON.parse(JSON.stringify(args)));};
  context.window.mediaCatalog = {animations:[
    {id:'rea:bonjour',name:'Bonjour',group:'Inclus',motion:false},
    {id:'rea:curieux',name:'Curieux',group:'Inclus',motion:false},
    {id:'other',name:'Autre expression',group:'Autres',motion:true},
    {id:'mine:old',name:'Ancienne création',group:'Créations',motion:false}],
    voices:[{id:'rea:bonjour',name:'Bonjour',group:'Inclus'}]};
  vm.runInContext(fs.readFileSync('cozmonaute/static/media.js','utf8'),context);
  assert.equal(element('media-list').children.length, 2, 'bundled favourites survive without original resources');
  assert.equal(element('media-list').children[0].children[0].disabled, true, 'offline browsing never plays');
  context.window.mediaBrowser.setEnabled(true);
  await element('media-list').children[0].children[0].onclick();
  assert.deepEqual(mediaCalls[0], ['/api/command/animation',{name:'rea:bonjour',motion:false}]);
  element('media-all').onclick();
  assert.equal(element('media-list').children.length, 3, 'all entries exclude old editor creations');
  element('media-search').value = 'autre'; element('media-search').oninput();
  assert.equal(element('media-list').children.length, 1);
  await element('media-list').children[0].children[0].onclick();
  assert.deepEqual(mediaCalls.at(-1), ['/api/command/animation',{name:'other',motion:false}], 'wheels require consent');
  element('media-search').value = ''; element('media-search').oninput();
  mediaTabs[1].onclick();
  await element('media-list').children[0].children[0].onclick();
  assert.deepEqual(mediaCalls.at(-1), ['/api/command/voice',{id:'rea:bonjour'}]);
  context.document.querySelectorAll = previousQueryAll;
  context.window.consolePost = previousPost;
  console.log('Studio : proposition, sauvegarde, import borné, titres échappés, export, confirmation de suppression, lecture, absence d’assistant et bibliothèque vérifiés.');
  // Camera review, moon action and effects use the same DOM shared with Explorer.
  const effectFetch = context.fetch;
  context.document.createElement = baseCreateElement;
  let snapshot = {phase:'connected', lifecycle:'awake', game:{active:false}, program:{active:false},
    companion:{enabled:true, stopped:false, orientation:'upright'},
    telemetry:{status:0, battery_voltage:4, head_deg:0,lift_mm:32,x_mm:0,y_mm:0,left_mmps:0,right_mmps:0}, camera:true,
    besoins:{repos:{valeur:.8},jeu:{valeur:.8},entretien:{valeur:.8}},
    vision:{enabled:true,faces:1,name:'Léa',boxes:[]}};
  context.fetch = async (url, opts) => {
    calls.push([url, opts]);
    if (url === '/api/status') return {ok:true,json:async()=>snapshot};
    if (url === '/api/camera') return {ok:true,blob:async()=>new Blob(['frame'])};
    return {ok:true,json:async()=>({message:'Il rentre se reposer'})};
  };
  vm.runInContext("companionFeedback = ''; restFeedback = ''; showView('explore', false)", context);
  await vm.runInContext('poll()', context);
  assert.equal(element('hero-eyes').dataset.state, 'happy', 'hero eyes also update outside Compagnon');
  assert.equal(element('camera-eyes').dataset.state, 'happy');
  assert.match(html, /id="hero-eyes"/);
  assert.match(html, /id="camera-eyes"/);
  assert.match(html, /id="camera-empty"[^>]+aria-label="Toucher pour voir par ses yeux/);
  snapshot.error = 'Une erreur identique.';
  await vm.runInContext('poll()', context);
  await element('hero-action').onclick();
  assert.equal(element('error').hidden, true);
  snapshot.error = null;
  await vm.runInContext('poll()', context);
  snapshot.error = 'Une erreur identique.';
  await vm.runInContext('poll()', context);
  assert.equal(element('hero-action').textContent, 'Fermer');
  assert.equal(element('error').hidden, false, 'a cleared then recurring error reappears');
  snapshot.error = null;
  await vm.runInContext('poll()', context);
  assert.equal(element('error').hidden, true, 'a status error disappears when status clears');
  const commandErrorFetch = context.fetch;
  context.fetch = async (url, opts) => url === '/api/command/stop'
    ? {ok:false,json:async()=>({error:'Arrêt indisponible.'})} : commandErrorFetch(url, opts);
  await assert.rejects(vm.runInContext("post('/api/command/stop')", context), /Arrêt indisponible/);
  for (let i = 0; i < 4; i++) await vm.runInContext('poll()', context);
  assert.equal(element('error').hidden, false, 'polls must preserve failed command feedback');
  assert.equal(element('error').textContent, 'Arrêt indisponible.');
  context.fetch = commandErrorFetch;
  vm.runInContext("showView('companion', false)", context);
  await vm.runInContext('poll()', context);
  assert.equal(element('mood-repos').hidden, true);
  assert.equal(element('mood-repos-info').hidden, false, 'sun is an informative span');
  assert.match(html, /<span id="mood-repos-info"/);
  snapshot.besoins.repos.valeur = .5;
  await vm.runInContext('poll()', context);
  assert.equal(element('mood-repos').hidden, false);
  assert.equal(element('mood-repos-info').hidden, true);
  assert.match(element('mood-repos')['aria-label'], /fatigué.*Rentrer se reposer/);
  const moonCalls = () => calls.filter(([url]) => url === '/api/command/return_to_charger');
  const beforeMoon = moonCalls().length;
  const returning = element('mood-repos').onclick();
  assert.equal(element('camera-status').textContent, 'Il rentre se reposer');
  await element('mood-repos').onclick();
  await returning;
  assert.equal(moonCalls().length, beforeMoon + 1);
  assert.deepEqual(JSON.parse(moonCalls().at(-1)[1].body), {purpose:'rest'});
  snapshot.companion.rest_return = {active:true};
  await vm.runInContext('poll()', context);
  await element('mood-repos').onclick();
  assert.equal(moonCalls().length, beforeMoon + 1, 'server active return ignores another tap');
  snapshot.companion.rest_return = {active:false,error:'Trajet bloqué.'};
  vm.runInContext("restFeedback = ''", context);
  await vm.runInContext('poll()', context);
  assert.equal(element('camera-status').textContent, 'Trajet bloqué.');
  snapshot.companion.rest_return = {active:false};
  snapshot.companion.stopped = true;
  await vm.runInContext('poll()', context);
  await element('mood-repos').onclick();
  assert.match(element('camera-status').textContent, /Reprendre/);
  assert.equal(moonCalls().length, beforeMoon + 1, 'moon never resumes a Stop');
  snapshot.phase = 'lost';
  snapshot.companion.stopped = false;
  await vm.runInContext('poll()', context);
  await element('mood-repos').onclick();
  assert.match(element('camera-status').textContent, /hors ligne/);
  assert.equal(moonCalls().length, beforeMoon + 1);
  snapshot.phase = 'connected';
  const normalEffectFetch = context.fetch;
  context.fetch = async (url, opts) => url === '/api/command/return_to_charger'
    ? {ok:false,json:async()=>({error:'Une partie est en cours.'})} : normalEffectFetch(url, opts);
  await vm.runInContext('poll()', context);
  await element('mood-repos').onclick();
  assert.match(element('camera-status').textContent, /partie est en cours/);
  context.fetch = normalEffectFetch;
  // A frame that never arrives is dropped by the watchdog and the image resumes.
  const hungInterval = context.setInterval, hungTimeout = context.setTimeout;
  let hungTick, watchdog, hungFetches = 0;
  context.setInterval = fn => { hungTick = fn; return 1; };
  vm.runInContext('renderCamera()', context);
  context.fetch = async (url, opts) => url !== '/api/camera' ? normalEffectFetch(url, opts)
    : ++hungFetches === 1 ? new Promise(() => {}) : {ok:true,blob:async()=>new Blob(['after hang'])};
  context.setTimeout = (fn, delay) => { if (delay === 5000 && !watchdog) watchdog = fn; return 1; };
  hungTick();
  await hungTick();
  assert.equal(hungFetches, 1);
  const beforeHang = element('image').src;
  watchdog();
  await hungTick();
  assert.equal(hungFetches, 2, 'the watchdog frees the camera feed');
  assert.notEqual(element('image').src, beforeHang);
  context.setInterval = hungInterval; context.setTimeout = hungTimeout;
  context.fetch = normalEffectFetch;
  // A slow frame survives later timer ticks; generations can fetch independently.
  const originalSetInterval = context.setInterval;
  let cameraTick;
  context.setInterval = fn => { cameraTick = fn; return 1; };
  vm.runInContext('renderCamera()', context);
  let releaseSlow, releaseNew;
  let frameFetches = 0;
  context.fetch = async (url, opts) => {
    if (url !== '/api/camera') return normalEffectFetch(url, opts);
    frameFetches++;
    return new Promise(resolve => {
      if (frameFetches === 1) releaseSlow = resolve;
      else releaseNew = resolve;
    });
  };
  const slowFrame = cameraTick();
  await new Promise(resolve => setTimeout(resolve, 350));
  await cameraTick();
  await cameraTick();
  assert.equal(frameFetches, 1, 'timer ticks do not overlap an in-flight frame');
  const beforeSlow = element('image').src;
  releaseSlow({ok:true,blob:async()=>new Blob(['slow frame'])});
  await slowFrame;
  assert.notEqual(element('image').src, beforeSlow, 'a frame slower than 300 ms still updates');
  frameFetches = 0;
  const staleFrame = cameraTick();
  vm.runInContext('renderCamera()', context);
  const newFrame = cameraTick();
  assert.equal(frameFetches, 2, 'an old generation does not block the new one');
  const beforeStale = element('image').src;
  releaseSlow({ok:true,blob:async()=>new Blob(['stale frame'])});
  await staleFrame;
  assert.equal(element('image').src, beforeStale, 'an obsolete frame is discarded');
  await cameraTick();
  assert.equal(frameFetches, 2, 'old completion does not unlock the new in-flight frame');
  releaseNew({ok:true,blob:async()=>new Blob(['new frame'])});
  await newFrame;
  assert.notEqual(element('image').src, beforeStale);
  context.fetch = normalEffectFetch;
  context.setInterval = originalSetInterval;
  vm.runInContext("restFeedback = ''; companionFeedback = ''", context);
  const feed = element('companion-feed');
  for (const [value, level] of [[.5,'mid'],[.2,'low'],[.8,'ok']]) {
    for (const need of ['repos','jeu','entretien']) snapshot.besoins[need].valeur = value;
    await vm.runInContext('poll().then(() => renderCameraFeed(true))', context);
    assert.equal(feed.dataset.rest, level);
    assert.equal(feed.dataset.play, level);
    assert.equal(feed.dataset.care, level);
  }
  snapshot.besoins.entretien.valeur = .2;
  await vm.runInContext('poll()', context);
  context.fetch = async (url, opts) => url === '/api/memory/maintenance'
    ? {ok:false,json:async()=>({error:'Mémoire indisponible.'})} : normalEffectFetch(url, opts);
  await element('life-maintenance').onclick();
  assert.equal(feed.dataset.care, 'low', 'failed cleaning keeps the blur');
  assert.match(element('life-care-status').textContent, /Mémoire indisponible/);
  context.fetch = async (url, opts) => {
    if (url === '/api/memory/maintenance') snapshot.besoins.entretien.valeur = 1;
    return normalEffectFetch(url, opts);
  };
  await element('life-maintenance').onclick();
  assert.equal(feed.dataset.care, 'ok');
  assert.equal(feed.dataset.wipe, 'true');
  assert.equal(element('life-care-status').textContent, 'Nettoyé');
  vm.runInContext('cameraWipeUntil = 0; renderCameraFeed(true)', context);
  assert.equal(feed.dataset.wipe, 'false');
  snapshot.vie = {phase:'soiree'};
  await vm.runInContext('poll()', context);
  assert.equal(feed.dataset.evening, 'true');
  snapshot.vie.phase = 'nuit';
  await vm.runInContext('poll()', context);
  assert.equal(feed.dataset.evening, 'true');
  snapshot.vie.phase = 'journee';
  for (const kind of ['win','hearts']) {
    snapshot.camera_effects = {shaken:false,reward:{kind,id:1,remaining_s:4}};
    await vm.runInContext('poll().then(() => renderCameraFeed(true))', context);
    assert.equal(feed.dataset.reward, kind);
    assert.equal(element('camera-status').textContent, kind === 'win' ? 'Gagné !' : 'Il est content');
    vm.runInContext('cameraStatusAt = Date.now() - 5000; renderCameraFeed(true)', context);
    assert.equal(feed.dataset.reward, '', 'reward expires without waiting for another server poll');
  }
  snapshot.vision.boxes = [{name:'Léa',x:.3,y:.1,width:.2,height:.3,remaining_s:2}];
  await vm.runInContext('poll().then(() => renderCameraFeed(true))', context);
  assert.equal(element('camera-faces').children[0].children[0].textContent, 'Léa');
  assert.equal(element('camera-faces').children[0].style.left, '30%');
  vm.runInContext('cameraStatusAt = Date.now() - 2100; renderCameraFeed(true)', context);
  assert.equal(element('camera-faces').children.length, 0);
  // Every higher state suppresses rewards, names, needs and evening tint.
  snapshot.telemetry.battery_voltage = 3.4;
  snapshot.vie.phase = 'soiree';
  snapshot.besoins.repos.valeur = .2;
  await vm.runInContext('poll().then(() => renderCameraFeed(false))', context);
  assert.equal(feed.dataset.effect, 'battery');
  assert.equal(feed.dataset.rest, 'ok');
  assert.equal(feed.dataset.reward, '');
  assert.equal(feed.dataset.evening, 'false');
  assert.equal(element('camera-faces').children.length, 0);
  snapshot.camera_effects.shaken = true;
  await vm.runInContext('poll()', context);
  assert.equal(feed.dataset.effect, 'shaken');
  assert.equal(element('camera-status').textContent, 'Étourdi');
  snapshot.companion.orientation = 'on_back';
  await vm.runInContext('poll()', context);
  assert.equal(feed.dataset.effect, 'back');
  assert.equal(element('camera-status').textContent, 'Sur le dos');
  // Stop also rejects a frame whose request began before the button was pressed.
  const inFlightFetch = context.fetch;
  let releaseFrame, releaseStop;
  context.fetch = async (url, opts) => {
    if (url === '/api/camera') return new Promise(resolve => { releaseFrame = resolve; });
    if (url === '/api/command/stop') return new Promise(resolve => { releaseStop = resolve; });
    return inFlightFetch(url, opts);
  };
  const oldImage = element('image').src;
  const frameRequest = vm.runInContext('loadImage()', context);
  element('stop').onclick();
  releaseFrame({ok:true,blob:async()=>new Blob(['late frame'])});
  await frameRequest;
  assert.equal(element('image').src, oldImage);
  snapshot.companion.stopped = true;
  releaseStop({ok:true,json:async()=>({})});
  await new Promise(resolve => setImmediate(resolve));
  context.fetch = inFlightFetch;
  snapshot.companion.stopped = true;
  await vm.runInContext('poll()', context);
  assert.equal(feed.dataset.effect, 'stopped');
  const beforeFrozen = calls.filter(([url]) => url === '/api/camera').length;
  await vm.runInContext('loadImage()', context);
  assert.equal(calls.filter(([url]) => url === '/api/camera').length, beforeFrozen);
  snapshot.companion.stopped = false;
  snapshot.companion.orientation = 'upright';
  snapshot.camera_effects = {shaken:false};
  snapshot.telemetry.battery_voltage = 4;
  await vm.runInContext('poll().then(loadImage)', context);
  assert.equal(feed.dataset.effect, 'normal', 'effects end with their real state');
  assert.equal(feed.dataset.rest, 'low');
  assert.equal(feed.dataset.evening, 'true');
  vm.runInContext("showView('explore', false)", context);
  assert.equal(feed.dataset.effect, 'normal');
  assert.equal(feed.dataset.rest, 'ok');
  assert.equal(feed.dataset.evening, 'false');
  assert.equal(element('camera-faces').children.length, 0);
  snapshot.companion.stopped = true;
  snapshot.companion.orientation = 'on_back';
  snapshot.camera_effects.shaken = true;
  snapshot.telemetry.battery_voltage = 3.4;
  await vm.runInContext('poll()', context);
  assert.equal(feed.dataset.effect, 'normal', 'even higher priority effects stay out of Explorer');
  assert.equal(feed.dataset.care, 'ok');
  const explorerFrames = calls.filter(([url]) => url === '/api/camera').length;
  await vm.runInContext('loadImage()', context);
  assert.equal(calls.filter(([url]) => url === '/api/camera').length, explorerFrames + 1, 'Explorer stays live under Stop');
  const css = fs.readFileSync('frontend/styles.css', 'utf8');
  assert.match(css, /--camera-blur: 1\.5px/);
  assert.match(css, /--camera-blur: 3\.5px/);
  assert.match(css, /\.camera-effects \{ display: none; pointer-events: none;/);
  assert.match(css, /@media \(prefers-reduced-motion: reduce\)[\s\S]*\.companion-layout \.camera-effects \*[\s\S]*animation: none !important/);
  context.fetch = effectFetch;
  console.log('Caméra : revue, lune, refus, nettoyage, douze effets, fraîcheur, priorité et Explorer vérifiés sans navigateur.');
  console.log('Interface voix et éditeur : vocabulaire daté, silence, points, courbes, clavier, son, aperçu, sauvegarde, chargement et Arrêt vérifiés.');
  console.log('Interface : sans Atelier, compétences du journal, suivi en roulant, mains, signes, consentement, couleurs apprises, épisodes, interprétations, effacement, appairage volontaire, navigation, arrêt, couleurs par cube, deux jeux, Studio sur demande, vie, besoins, soins, vacances et journal vérifiés.');
});
