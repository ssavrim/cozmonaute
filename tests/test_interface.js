const strictAssert = require('node:assert/strict');
// Typography is tested separately by the catalog test.
const normalize = value => typeof value === 'string' ? value.replaceAll('\u00a0', ' ') : Array.isArray(value) ? value.map(normalize) : value;
const assert = Object.assign(function (...args) { return strictAssert(...args); }, strictAssert, {
  equal(actual, expected, message) { strictAssert.equal(normalize(actual), normalize(expected), message); },
  deepEqual(actual, expected, message) { strictAssert.deepEqual(normalize(actual), normalize(expected), message); },
  match(actual, expected, message) { strictAssert.match(normalize(actual), expected, message); }
});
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
assert.match(html, /data-settings-tab="meeting"[^>]*>Meeting</);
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
  if (!elements.has(id)) elements.set(id, {id, focus(){this.focused = true}, children:[], style:{setProperty(name, value){this[name] = value}}, getAttribute(name){return this[name] ?? null}, setAttribute(name, value){this[name] = value}, value: '', dataset: {}, classList: {classes:new Set(), remove(){}, toggle(name, on){on ? this.classes.add(name) : this.classes.delete(name)}, contains(name){return this.classes.has(name)}}, replaceChildren(...items){this.children=items}, append(...items){this.children.push(...items)}, setPointerCapture(){}, width:320, height:240, drawn:0, getContext(){ const el=this; return {drawImage(){ el.drawn++; }}; }, addEventListener(name, fn){if (name === 'click') this.click = fn;}});
  return elements.get(id);
}
const context = {console, createImageBitmap: async () => ({width:320, height:240, close(){}}), clearTimeout(){}, setTimeout(){return 1}, setInterval(){return 1}, clearInterval(){}, URL, confirm(){return false},
 document: {documentElement:{}, getElementById: element,
   querySelector(selector){
     if (selector === '[data-drive="forward"]') {
       const drive = element('drive-forward');
       drive.tagName = 'BUTTON'; drive.dataset.drive = 'forward';
       drive.focus = () => { context.document.activeElement = drive; };
       return drive;
     }
     return this.querySelectorAll(selector)[0] || null;
   },
   querySelectorAll(selector){return selector === '[data-game]' ? gameChoices : selector === '.activity-nav [data-view]' ? views : selector === '[data-view]' ? [...views,element('workspace')] : selector === '[data-view-panel]' ? panels : []}, addEventListener(){}, createElement(){return {getAttribute(name){return this[name] ?? null},children:[], replaceChildren(...items){this.children=items}, dataset:{}, style:{setProperty(){}}, classList:{toggle(){}, add(){}}, setAttribute(name, value){this[name]=value}, append(...items){this.children.push(...items)}}}},
 window: {SpeechRecognition: LocalSpeech, addEventListener(name, fn){listeners[name] = fn}},
 fetch: async (url, opts) => {
   calls.push([url, opts]);
   if (url === '/api/locale/fr') return {ok:true,json:async()=>frenchCatalog};
   if (url === '/api/locale/en') return {ok:true,json:async()=>({})};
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
const frenchCatalog = JSON.parse(fs.readFileSync('cozmonaute/locales/fr/ui.json', 'utf8'));
vm.createContext(context);
vm.runInContext(fs.readFileSync('cozmonaute/static/i18n.js', 'utf8'), context);
vm.runInContext(fs.readFileSync('cozmonaute/static/app.js', 'utf8'), context);
setImmediate(async () => {
  assert.equal(vm.runInContext('uiLanguage', context), 'en');
  assert.equal(element('status').textContent, 'Connected');
  assert.equal(vm.runInContext("t('Uncatalogued {name}', {name:'Pixel'})", context), 'Uncatalogued Pixel');
  statusExtra = {language:'fr'};
  await vm.runInContext('poll()', context);
  assert.equal(vm.runInContext('uiLanguage', context), 'fr');
  statusExtra = {language:'en'};
  await vm.runInContext('poll()', context);
  assert.equal(vm.runInContext('uiLanguage', context), 'en');
  statusExtra = {};
  // The main behavioral regression exercises English, the default language.

  statusExtra = {voix:{vocalisations:true, stade:'prenoms', vocabulaire:2,
    mots:[{texte:'bonjour',depuis:'2026-11-22T10:00:00Z'},{texte:'Léa',depuis:null}],
    derniere_parole:{type:'word',texte:'bonjour',emotion:'joie'}}};
  await vm.runInContext('poll()', context);
  assert.match(element('voice-stage').textContent, /Known first names.*2 words/);
  assert.match(element('voice-words').children[0].textContent, /bonjour.*2026/);
  assert.match(element('voice-words').children[1].textContent, /Léa.*date unknown/);
  assert.match(element('voice-last').textContent, /"bonjour"/);
  element('voice-vocalizations').checked = false;
  const vocalSave = element('voice-vocalizations').onchange();
  assert.equal(element('voice-vocalizations').disabled, true);
  await vocalSave;
  const vocalCall = calls.find(([url]) => url === '/api/command/voice_settings');
  assert.deepEqual(JSON.parse(vocalCall[1].body), {vocalisations:false});
  statusExtra.voix.derniere_parole = {type:'babil',texte:'',emotion:'curiosité'};
  await vm.runInContext('poll()', context);
  assert.match(element('voice-last').textContent, /without words/);
  statusExtra = {};
  await vm.runInContext('poll()', context);
  assert.equal(element('voice-vocalizations').disabled, true);
  // Son journal lists only the skills measured by body discovery.
  statusExtra = {apprentissage:{competences:[{nom:'corps_head',depuis:1700000000},{nom:'corps_lift',depuis:null}]},
    regard:{follower:'driving',target_kind:'cube'}};
  await vm.runInContext('poll()', context);
  assert.deepEqual(element('journal-skills').children.map(item => item.textContent), ['Move his head', 'Move his arm']);
  assert.match(element('gaze-status').textContent, /a cube.*he follows by driving/);
  statusExtra = {phase:'disconnected', apprentissage:{competences:[{nom:'corps_head',depuis:1700000000}]}};
  await vm.runInContext('poll()', context);
  assert.match(element('journal-skills').children[0].textContent, /still discovering/);
  statusExtra = {apprentissage:{}};
  await vm.runInContext('poll()', context);
  assert.match(element('journal-skills').children[0].textContent, /still discovering/);

  // Personal hand learning never sends enrollment before explicit consent.
  vm.runInContext("renderHands({phase:'connected',mains:{dernier_signe:'BONJOUR'}})", context);
  assert.equal(element('hands-seen').textContent, 'Last sign recognized: BONJOUR.');
  assert.equal(element('hands-seen').hidden, false);
  const handsCalls = () => calls.filter(([url]) => url.startsWith('/api/hands/'));
  statusExtra = {mains:{disponible:false, raison:'Modèles absents.'}};
  await vm.runInContext('poll()', context);
  assert.match(element('hands-models').textContent, /Gestures are not available on this computer yet/);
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
  assert.match(element('hands-models').textContent, /Ready to learn/);
  assert.equal(element('hands-question').textContent, 'Tu as signé JOUER ?');
  await element('hands-yes').onclick(); await element('hands-no').onclick();
  assert.deepEqual(handsCalls().slice(-2).map(([, opts])=>JSON.parse(opts.body)), [{yes:true},{yes:false}]);
  element('hands-person').value = 'Léa'; element('hands-label').value = 'JOUER'; element('hands-kind').value = 'sign';
  element('hands-consent').checked = false;
  let beforeHands = handsCalls().length;
  await element('hands-start').onclick();
  assert.equal(handsCalls().length, beforeHands);
  assert.match(element('hands-feedback').textContent, /consent/);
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
  assert.equal(element('hands-vocabulary').children[1].children[0].textContent, 'A · Léa · just recognize it');
  await element('hands-vocabulary').children[1].children[1].onclick();
  assert.equal(handsCalls().at(-1)[0], '/api/hands/sign_delete');
  assert.deepEqual(JSON.parse(handsCalls().at(-1)[1].body), {person:'personne:Léa',label:'A'});
  element('hands-vocabulary').children[1].children[2].onclick();
  assert.equal(element('hands-kind').value, 'sign');
  assert.match(fs.readFileSync('cozmonaute/static/index.html', 'utf8'), /id="hands-colour-save"[^>]*>Show him the object<\/button>/);
  statusExtra = {phase:'disconnected'};
  await vm.runInContext('poll()', context);
  assert.equal(element('hands-start').disabled, true);
  assert.equal(element('hands-yes').disabled, true);
  statusExtra = {};
  await vm.runInContext('poll()', context);
  assert.equal(speech.starts, 0, 'no microphone before explicit activation');
  assert.match(element('listen-privacy').textContent, /on this device/);
  assert.match(fs.readFileSync('cozmonaute/static/index.html', 'utf8'), /Depending on your browser, transcription may be sent to an external service/);
  assert.equal(speech.processLocally, true, 'transcription must stay on the device');
  const heard = text => speech.onresult({results:[[{transcript:text}]]});
  const callCount = () => calls.filter(([url]) => url === '/api/command/called_by_name').length;
  await heard('Cozmo');
  assert.equal(callCount(), 0);
  statusExtra = {companion:{enabled:true}, life:{name:'Étoile'}, regard:{follower:'eyes',target_kind:'motion', point:[.2,.3]}};
  await vm.runInContext('poll()', context);
  assert.match(element('listen-help').textContent, /Étoile/);
  assert.match(element('gaze-status').textContent, /He's looking at: movement/);
  assert.match(element('gaze-status').textContent, /his eyes follow/);
  for (const [follower, label] of [['head', 'his head follows'], ['body', 'his body turns'], [null, 'a face']]) {
    vm.runInContext(`renderGaze({regard:{target_kind:'face',follower:${JSON.stringify(follower)}}})`, context);
    assert.ok(element('gaze-status').textContent.includes(label));
    assert.doesNotMatch(element('gaze-status').textContent, /non renseigné|cible des yeux/);
  }
  element('listen').onclick();
  assert.equal(speech.starts, 1);
  for (const text of ['ETOILE !', 'Come.', "Let's play?"]) await heard(text);
  assert.equal(callCount(), 3, 'custom name, accents, case and short invitations');
  assert.match(element('listen-status').textContent, /call sent to Étoile/);
  speech.onend();
  await vm.runInContext("setUILanguage('fr')", context);
  assert.match(element('listen-status').textContent, /^Entendu.*appel transmis à Étoile/);
  await vm.runInContext("setUILanguage('en')", context);
  assert.match(element('listen-status').textContent, /^Heard:.*call sent to Étoile/);
  element('listen').onclick();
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
  assert.match(element('listen-status').textContent, /command not sent/);
  speech.onend();
  await vm.runInContext("setUILanguage('fr')", context);
  assert.match(element('listen-status').textContent, /^Entendu.*commande non transmise/);
  await vm.runInContext("setUILanguage('en')", context);
  assert.match(element('listen-status').textContent, /^Heard:.*command not sent/);
  element('listen').onclick();
  callError = false;
  const beforeStop = callCount();
  element('listen').onclick();
  assert.equal(speech.stops, 1);
  assert.equal(element('listen').textContent, 'Enable microphone');
  await heard('Étoile');
  assert.equal(callCount(), beforeStop, 'late result after stopping is ignored');
  statusExtra = {companion:{enabled:false}, regard:{target_kind:'cube'}};
  await vm.runInContext('poll()', context);
  assert.match(element('gaze-status').textContent, /a cube/);
  element('listen').onclick();
  await heard('Cozmo');
  assert.equal(callCount(), beforeStop);
  assert.match(element('listen-status').textContent, /wait until his pause ends/);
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
  assert.match(element('listen-status').textContent, /install English/);
  assert.equal(element('listen').textContent, 'Enable microphone');
  speech.onend();
  assert.match(element('listen-status').textContent, /install English/, 'end must preserve the error');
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
    const privacyNote = 'Depending on your browser, transcription may be sent to an external service.';
    localElement('listen-privacy').textContent = privacyNote;
    vm.runInContext(fs.readFileSync('cozmonaute/static/i18n.js', 'utf8'), unsupportedContext);
    vm.runInContext(fs.readFileSync('cozmonaute/static/app.js', 'utf8'), unsupportedContext);
    await vm.runInContext('poll()', unsupportedContext);
    assert.equal(localElement('listen').disabled, !constructor);
    assert.equal(localElement('listen-privacy').textContent, privacyNote);
    if (!constructor) assert.match(localElement('listen-status').textContent, /unavailable/);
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
  assert.match(element('gaze-status').textContent, /no target/);
  calls.length = 0;
  assert.equal(element('workspace').dataset.online, 'true', 'connecté : les commandes remplacent les explications');
  assert.equal(element('hero-title').textContent, "He's finding his feet.");
  assert.equal(element('hero-action').textContent, '');
  assert.equal(element('hero-action').hidden, true);
  assert.equal(element('hero-eyes').dataset.state, 'happy');
  statusExtra = {companion:{enabled:false, stopped:true, wheels:false}};
  await vm.runInContext('poll()', context);
  assert.equal(element('hero-action').hidden, true, 'no separate Resume action: the Stop button becomes Play');
  assert.equal(element('hero-action').textContent, '');
  assert.equal(element('stop').dataset.state, 'stopped');
  assert.equal(element('stop').getAttribute('aria-label'), 'Resume');
  assert.equal(element('stop').getAttribute('title'), 'Resume');
  assert.equal(element('stop').disabled, false, 'Play is enabled while stopped and connected');
  assert.equal(element('companion-state').hidden, true);
  assert.equal(element('welcome-message').textContent, 'He stays still until you touch Play.');
  const stopCallsBefore = calls.filter(([url]) => url === '/api/command/stop').length;
  await element('stop').onclick();
  assert.equal(calls.filter(([url]) => url === '/api/command/resume').length, 1, 'Play uses the resume path');
  assert.equal(calls.filter(([url]) => url === '/api/command/stop').length, stopCallsBefore, 'Play never sends Stop');
  statusExtra = {companion:{enabled:true, stopped:false}};
  await vm.runInContext('poll()', context);
  assert.equal(element('stop').dataset.state, 'running');
  assert.equal(element('stop').getAttribute('aria-label'), 'Stop');
  assert.equal(element('stop').getAttribute('title'), 'Stop');
  assert.equal(element('stop').disabled, false);
  element('stop').onclick();
  assert.equal(calls.filter(([url]) => url === '/api/command/stop').length, stopCallsBefore + 1, 'Stop keeps its own path');
  assert.equal(calls.filter(([url]) => url === '/api/command/resume').length, 1);
  // Console becomes unreachable while stopped: the button must leave the Play state.
  statusExtra = {companion:{enabled:false, stopped:true}};
  await vm.runInContext('poll()', context);
  assert.equal(element('stop').dataset.state, 'stopped');
  assert.equal(element('stop').classList.contains('is-resume'), true);
  const realFetch = context.fetch;
  context.fetch = async () => { throw new Error('offline'); };
  await new Promise(resolve => setImmediate(resolve)); // let polls started by earlier clicks settle
  await vm.runInContext('poll()', context);
  context.fetch = realFetch;
  assert.equal(vm.runInContext('resumeMode', context), false, 'offline resets resumeMode');
  assert.equal(element('stop').dataset.state, 'running');
  assert.equal(element('stop').disabled, true, 'offline: Stop disabled');
  assert.equal(element('stop').classList.contains('is-resume'), false);
  assert.equal(element('stop').getAttribute('aria-label'), 'Stop');
  assert.equal(element('stop').getAttribute('title'), 'Stop');
  const resumeBefore = calls.filter(([url]) => url === '/api/command/resume').length;
  await element('stop').onclick();
  assert.equal(calls.filter(([url]) => url === '/api/command/resume').length, resumeBefore, 'offline click never resumes');
  statusExtra = {companion:{enabled:true, stopped:false}};
  await vm.runInContext('poll()', context);
  calls.length = 0;
  statusExtra = {companion:{enabled:true, stopped:false}};
  await vm.runInContext('poll()', context);
  assert.equal(element('companion-state').textContent, 'Companion active');
  assert.equal(element('companion-state').hidden, true);
  statusExtra = {companion:{enabled:true, wheels:false}};
  await vm.runInContext('poll()', context);
  assert.equal(element('companion-state').hidden, false);
  assert.equal(element('companion-state').textContent, 'Companion wheels disabled.');
  statusExtra = {companion:{wheels:false, pause_reason:'camera off'}};
  await vm.runInContext('poll()', context);
  assert.equal(element('companion-state').textContent, 'Companion wheels disabled. Companion paused: camera off');
  statusExtra = {companion:{enabled:false, stopped:false, pause_reason:'caméra désactivée'}};
  await vm.runInContext('poll()', context);
  assert.equal(element('companion-state').textContent, 'Companion paused: caméra désactivée');
  assert.equal(element('stop').dataset.state, 'running');
  assert.equal(calls.filter(([url]) => url === '/api/command/companion').length, 0);
  statusExtra = {};
  await vm.runInContext('poll()', context);
  const cameraFetch = context.fetch;
  context.fetch = async (url, opts) => url === '/api/camera' ? {ok:false} : cameraFetch(url, opts);
  vm.runInContext('camera = true; renderCamera()', context);
  await vm.runInContext('loadImage()', context);
  assert.match(element('camera')['aria-label'], /Disable camera/);
  assert.ok(element('camera')['aria-label'].includes(element('camera-status').textContent));
  await element('camera').onclick();
  assert.equal(JSON.parse(calls.filter(([url]) => url === '/api/command/camera').at(-1)[1].body).enabled, false);
  await element('camera-empty').onclick();
  assert.equal(JSON.parse(calls.filter(([url]) => url === '/api/command/camera').at(-1)[1].body).enabled, true);
  context.fetch = async (url, opts) => url === '/api/camera'
    ? {ok:true, blob:async()=>new Blob(['frame'])} : cameraFetch(url, opts);
  await vm.runInContext('loadImage()', context);
  assert.match(element('camera')['aria-label'], /Disable camera/);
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
  assert.equal(element('game-start').textContent, 'Stop game');
  assert.equal(vm.runInContext('active', context), null);
  assert.equal(element('hero-action').textContent, 'View game');
  views[2].click();
  assert.equal(element('hero-action').hidden, true, 'already in games: no redundant navigation');
  views[0].click();
  assert.equal(element('hero-action').hidden, true, 'Companion uses the controller instead of a main play button');
  element('mood-jeu').onclick();
  assert.equal(element('hero-action').hidden, true);
  assert.deepEqual(panels.map(panel => panel.hidden), [true, true, false, true, true, true]);
  await element('game-start').onclick();
  assert.equal(element('game-start').textContent, 'Play again');
  statusExtra = {telemetry:{status:0, battery_voltage:4, x_mm:0, y_mm:0, left_mmps:0, right_mmps:0}, vie:{jeux_debloques:[]}, cubes:[]};
  await vm.runInContext('poll()', context);
  await chooseGame('memoire_cubes');
  assert.equal(element('game-start').disabled, false, 'les cubes sont préparés automatiquement');
  assert.equal(element('game-title').textContent, 'Memory');
  assert.equal(element('game-status').textContent, 'À toi !');
  assert.match(element('game-score').textContent, /Round 1 of 3/);
  await element('game-start').onclick();
  for (const name of ['feu_vert']) {
    await chooseGame(name);
    assert.equal(JSON.parse(calls.filter(([url]) => url === '/api/command/game_play').at(-1)[1].body).name, name);
    assert.equal(element('game-list').hidden, true);
    await element('game-start').onclick();
  }
  game = {name:'feu_vert', active:false, state:'idle', preparation:{name:'feu_vert', state:'connecting', message:'Secoue le cube 2 pour le réveiller.'}};
  await vm.runInContext('poll()', context);
  assert.equal(element('game-start').textContent, 'Stop game');
  assert.equal(element('game-start').disabled, false);
  assert.equal(element('game-status').textContent, 'Secoue le cube 2 pour le réveiller.');
  assert.ok(gameChoices.every(button => button.disabled));
  await element('game-start').onclick();
  assert.equal(element('game-screen').hidden, true, 'Stop revient à la liste');
  assert.notEqual(element('hero-title').textContent, 'Preparation interrupted');
  game = {state:'cancelled', active:false, preparation:{name:'memoire_cubes', state:'cancelled', message:'Arrêt demandé.'}};
  await vm.runInContext('poll()', context);
  assert.equal(element('game-screen').hidden, true);
  assert.notEqual(element('hero-title').textContent, 'Preparation interrupted');
  game = {name:'memoire_cubes', state:'idle', active:false, preparation:{name:'memoire_cubes', state:'failed', message:'Le cube 3 dort. Secoue-le, puis touche Réessayer.'}};
  vm.runInContext("gameChoice = 'feu_vert'; dismissedGame = null", context);
  await vm.runInContext('poll()', context);
  assert.equal(element('game-title').textContent, 'Memory', 'l’échec suit le jeu après rechargement');
  assert.match(element('game-status').textContent, /cube 3/);
  assert.match(element('welcome-message').textContent, /cube 3/);
  assert.equal(element('game-start').textContent, 'Try again');
  assert.equal(element('game-check-cubes').hidden, false);
  game = {name:'feu_vert', state:'finished', active:false, score:2, total_rounds:6, best_ms:410,
    results:[{round:1,outcome:'hit',elapsed_ms:410},{round:2,outcome:'early'},{round:3,outcome:'miss'}]};
  statusExtra.progress = {level:0,levels:[{best_score:6}]};
  await vm.runInContext('poll()', context);
  assert.equal(element('game-list').hidden, true);
  assert.equal(element('game-score').textContent, '2 / 6');
  assert.equal(element('game-results').children.length, 3);
  assert.equal(element('game-results').children[0].className, 'success');
  assert.match(element('game-record').textContent, /0.41 s.*Best score 6 \/ 6/);
  statusExtra.progress = {level:0,levels:[{}]};
  await vm.runInContext('poll()', context);
  assert.equal(element('game-record').textContent, 'Best time 0.41 s');
  await element('game-start').onclick();
  assert.equal(JSON.parse(calls.filter(([url]) => url === '/api/command/game_play').at(-1)[1].body).name, 'feu_vert');
  await element('game-start').onclick();
  game = {name:'memoire_cubes', state:'finished', active:false, score:2, total_rounds:3};
  await vm.runInContext('poll()', context);
  assert.match(element('game-record').textContent, /2 sequences remembered/);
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
  assert.match(element('game-list-note').textContent, /Charge/);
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
  assert.equal(element('sense-day').textContent, 'Soirée calme · on holiday');
  assert.equal(element('mood-repos').dataset.level, 'ok');
  assert.match(element('mood-repos')['aria-label'], /Rest: rested$/);
  assert.equal(element('need-repos-icon').href, '#mood-sun');
  assert.equal(element('mood-jeu').dataset.level, 'mid');
  assert.match(element('mood-jeu').title, /Play: wants to play.*Open games/);
  vm.runInContext(`renderSenses({phase:'connected', besoins:{entretien:{valeur:.2,cause:'temps'}}})`, context);
  assert.equal(element('life-maintenance').dataset.level, 'low');
  assert.match(element('life-maintenance')['aria-label'], /Care: very dirty.*Mark him as cleaned/);
  const maintenanceCount = () => calls.filter(([url]) => url === '/api/memory/maintenance').length;
  const beforeCleaning = maintenanceCount();
  const cleaning = element('life-maintenance').onclick();
  assert.equal(element('life-maintenance').disabled, true);
  await element('life-maintenance').onclick();
  await cleaning;
  assert.equal(maintenanceCount(), beforeCleaning + 1);
  assert.equal(element('life-care-status').textContent, 'Cleaned');
  vm.runInContext(`renderSenses({phase:'connected', besoins:{entretien:{valeur:.9,cause:'nettoyage'}}})`, context);
  await element('life-maintenance').onclick();
  assert.equal(maintenanceCount(), beforeCleaning + 1, 'already clean: no repeated declaration');
  assert.equal(element('life-care-status').textContent, 'All clean');
  vm.runInContext("companionFeedback = ''", context);
  vm.runInContext(`renderSenses({phase:'disconnected'})`, context);
  assert.equal(element('sense-age').textContent, '—');
  assert.equal(element('sense-stage-next').textContent, '');
  assert.match(element('mood-repos')['aria-label'], /unknown state/);
  assert.equal(element('life-maintenance').disabled, true);
  vm.runInContext(`renderHero({phase:'connected', lifecycle:'awake', companion:{enabled:true},
    telemetry:{status:0,battery_voltage:3.5}, charger_search:{state:'failed',active:false}})`, context);
  assert.equal(element('welcome-message').textContent, "I couldn't find my charger. Put me on it.");
  // Sa vie : la naissance, son nom, l'invitation à faire connaissance.
  vm.runInContext(`renderHero({phase:'connected', lifecycle:'waking', lifecycle_variant:'birth', life:{name:null, newborn:true}})`, context);
  assert.equal(element('hero-title').textContent, 'Cozmo is being born…');
  assert.equal(element('hero-action').disabled, true, 'rien à lancer pendant la naissance ; Arrêt reste disponible');
  vm.runInContext(`renderHero({phase:'connected', lifecycle:'awake', telemetry:{status:0, battery_voltage:4, x_mm:0, y_mm:0, left_mmps:0, right_mmps:0}, companion:{enabled:false},
    life:{name:null, newborn:true}})`, context);
  assert.equal(element('welcome-message').textContent, "He's about to experience his birth.");
  const born = {name:null, born_at:'2026-11-27T10:00:00.000Z', newborn:false, first_face:true, known_faces:0, invite:true, reunion_days:null};
  vm.runInContext(`renderHero({phase:'connected', lifecycle:'awake', telemetry:{status:0, battery_voltage:4, x_mm:0, y_mm:0, left_mmps:0, right_mmps:0}, companion:{enabled:true}, life:${JSON.stringify(born)}})`, context);
  assert.equal(element('hero-action').textContent, 'Give him a name', 'après la naissance, l’accueil invite à le nommer');
  vm.runInContext(`renderHero({phase:'connected', lifecycle:'awake', telemetry:{status:0, battery_voltage:4, x_mm:0, y_mm:0, left_mmps:0, right_mmps:0}, companion:{enabled:true}, life:${JSON.stringify({...born, name:'Pixel'})}})`, context);
  assert.equal(element('hero-title').textContent, 'Pixel is with you', 'son nom remplace « Cozmo »');
  assert.equal(element('hero-action').textContent, 'Get acquainted');
  vm.runInContext(`renderLife({phase:'connected', life:${JSON.stringify({...born, name:'Pixel'})}})`, context);
  assert.equal(element('life-invite').hidden, false);
  assert.equal(element('life-invite-name').hidden, true, 'déjà nommé : seule la rencontre reste proposée');
  assert.equal(element('sense-birth').textContent, 'On November 27, 2026');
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
  assert.equal(vm.runInContext('moodSentence(lastStatus)', context), 'Confident and playful, a little restless.');
  assert.equal(element('events').children.length, 2, 'identical recent messages appear once');
  assert.equal(element('events').children[0].textContent, 'Neo est prêt');
  statusExtra.telemetry.battery_voltage = 3.4;
  await vm.runInContext('poll()', context);
  assert.equal(element('battery-badge').dataset.level, 'low');
  assert.equal(element('hero-context').textContent, 'Low battery');
  assert.match(element('game-status').textContent, /Charge Neo/);
  statusExtra.telemetry.status = 0x8;
  await vm.runInContext('poll()', context);
  assert.match(element('hero-context').textContent, /In your arms/);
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
  assert.match(element('memory-episodes').children[0].children[0].textContent, /Green Light.*person|Green Light.*1/);
  assert.match(element('memory-episodes').children[0].children[0].textContent, /Pixel lost.*Impression: calm/);
  assert.match(element('memory-episodes').children[0].children[1].textContent, /Incomplete memories/);
  assert.doesNotMatch(element('memory-episodes').children[0].children[1].textContent, /Déduction/);
  assert.match(element('memory-episodes').children[0].children[0].textContent, /Hide and Seek.*Color Sequence/);
  assert.equal(element('memory-reflections').children.length, 1);
  assert.match(element('memory-reflections').children[0].children[0].textContent, /Cache-cache.*Suite de couleurs/);
  assert.match(element('memory-reflections').children[0].children[1].textContent, /Interpretation$/);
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
    if (url === '/api/resources') return {ok:true,json:async()=>({installed:false,manual:false})};
    if (url === '/api/resources/remove') assert.fail('cancel must preserve installed resources');
    if (url === '/api/catalog') return {ok:true,json:async()=>({voices:[],animations:[]})};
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
  assert.equal(element('resource-remove').hidden, true);
  const uploads = [];
  let failUpload = false;
  context.FormData = class { constructor(form) { assert.equal(form, element('resource-form')); } };
  context.XMLHttpRequest = class {
    upload = {};
    open(method, url) { uploads.push([method, url]); }
    send() {
      this.upload.onprogress({lengthComputable:true,loaded:1,total:2});
      assert.match(element('resource-status').textContent, /50/);
      this.upload.onload();
      if (failUpload) return this.onerror();
      this.status = 200;
      this.response = {installed:true,manual:false,verified:false};
      this.onload();
    }
  };
  element('resource-form').reset = () => { element('resource-unverified').checked = false; };
  for (const checked of [false, true]) {
    if (checked) {
      await element('resource-form').onsubmit({preventDefault(){}});
      assert.equal(uploads.length, 1, 'cancelled replacement');
      context.confirm = () => true;
    }
    element('resource-unverified').checked = checked;
    await element('resource-form').onsubmit({preventDefault(){}});
    assert.equal(element('resource-remove').hidden, false);
    assert.equal(element('resource-unverified').checked, false);
  }
  assert.deepEqual(uploads, [['POST','/api/resources/install'], ['POST','/api/resources/install?unverified=1']]);
  failUpload = true;
  element('resource-unverified').checked = true;
  await element('resource-form').onsubmit({preventDefault(){}});
  assert.equal(uploads.length, 3);
  assert.equal(element('resource-unverified').checked, false);
  context.confirm = () => false;
  await element('resource-remove').onclick();
  assert.equal(element('resource-remove').hidden, false);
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
  context.document.createElement = () => ({getAttribute(name){return this[name] ?? null},children:[], style:{}, setAttribute(name,value){this[name]=value}, append(...items){this.children.push(...items)}});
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
  assert.match(element('editor-creations').children[0].textContent, /first animation/);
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
  assert.match(element('editor-feedback').textContent, /Another point/);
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
  assert.equal(element('editor-creations').children[0].children[1].textContent, 'Open');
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
  context.document.createElement = () => ({getAttribute(name){return this[name] ?? null},children:[],dataset:{},focus(){},classList:{toggle(){},add(){},remove(){}},
    setAttribute(name,value){this[name]=value},removeAttribute(){},append(...items){this.children.push(...items)}});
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
  assert.equal(creationActions()[2].textContent, 'Delete creation');
  vm.runInContext('uiLanguage = "fr"; uiCatalog = ' + JSON.stringify(frenchCatalog) + '; applyTranslations(); Array.from(i18nRenderers).at(-1)();', context);
  assert.equal(creationActions()[2].textContent, 'Supprimer');
  assert.equal(vm.runInContext("t('Delete')", context), 'Effacer', 'Memory keeps its own wording');
  vm.runInContext('uiLanguage = "en"; uiCatalog = {}; applyTranslations(); Array.from(i18nRenderers).at(-1)();', context);
  assert.equal(creationActions()[2].textContent, 'Delete creation');
  creationActions()[2].onclick();
  assert.match(element('studio-creations').children[0].children[0].textContent, /Delete/);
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
  assert.equal(element('llm-availability').textContent, 'No assistant is available on this computer.');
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
  console.log('Studio: suggestions, saving, bounded imports, escaped titles, export, deletion confirmation, playback, missing assistant and library verified.');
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
  assert.match(html, /id="camera-empty"[^>]+aria-label="Touch to see through his eyes/);
  snapshot.error = 'Une erreur identique.';
  await vm.runInContext('poll()', context);
  await element('hero-action').onclick();
  assert.equal(element('error').hidden, true);
  snapshot.error = null;
  await vm.runInContext('poll()', context);
  snapshot.error = 'Une erreur identique.';
  await vm.runInContext('poll()', context);
  assert.equal(element('hero-action').textContent, 'Close');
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
  assert.match(element('mood-repos')['aria-label'], /tired.*Return home to rest/);
  const moonCalls = () => calls.filter(([url]) => url === '/api/command/return_to_charger');
  const beforeMoon = moonCalls().length;
  const returning = element('mood-repos').onclick();
  assert.equal(element('camera-status').textContent, "He's going home to rest");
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
  assert.match(element('camera-status').textContent, /Touch Play/);
  assert.equal(moonCalls().length, beforeMoon + 1, 'moon never resumes a Stop');
  snapshot.phase = 'lost';
  snapshot.companion.stopped = false;
  await vm.runInContext('poll()', context);
  await element('mood-repos').onclick();
  assert.match(element('camera-status').textContent, /offline/);
  assert.equal(moonCalls().length, beforeMoon + 1);
  assert.equal(element('stop').disabled, true, 'connection lost: neither Stop nor Play is available');
  snapshot.companion.stopped = true;
  await vm.runInContext('poll()', context);
  assert.equal(element('stop').dataset.state, 'running', 'a stale stopped flag never offers Play while disconnected');
  assert.equal(element('stop').disabled, true);
  snapshot.companion.stopped = false;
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
  const beforeHang = element('image').drawn;
  watchdog();
  await hungTick(); await new Promise(resolve => setImmediate(resolve));
  assert.equal(hungFetches, 2, 'the watchdog frees the camera feed');
  assert.ok(element('image').drawn > beforeHang, 'a new frame is drawn after the watchdog');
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
  const beforeSlow = element('image').drawn;
  releaseSlow({ok:true,blob:async()=>new Blob(['slow frame'])});
  await slowFrame;
  await new Promise(resolve => setImmediate(resolve)); assert.ok(element('image').drawn > beforeSlow, 'a frame slower than 300 ms still updates');
  frameFetches = 0;
  const staleFrame = cameraTick();
  vm.runInContext('renderCamera()', context);
  const newFrame = cameraTick();
  assert.equal(frameFetches, 2, 'an old generation does not block the new one');
  const beforeStale = element('image').drawn;
  releaseSlow({ok:true,blob:async()=>new Blob(['stale frame'])});
  await staleFrame;
  await new Promise(resolve => setImmediate(resolve)); assert.equal(element('image').drawn, beforeStale, 'an obsolete frame is discarded');
  await cameraTick();
  assert.equal(frameFetches, 2, 'old completion does not unlock the new in-flight frame');
  releaseNew({ok:true,blob:async()=>new Blob(['new frame'])});
  await newFrame;
  await new Promise(resolve => setImmediate(resolve)); assert.ok(element('image').drawn > beforeStale);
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
  assert.equal(element('life-care-status').textContent, 'Cleaned');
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
    assert.equal(element('camera-status').textContent, kind === 'win' ? 'Won!' : "He's happy");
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
  assert.equal(element('camera-status').textContent, 'Dizzy');
  snapshot.companion.orientation = 'on_back';
  await vm.runInContext('poll()', context);
  assert.equal(feed.dataset.effect, 'back');
  assert.equal(element('camera-status').textContent, 'On his back');
  // Stop also rejects a frame whose request began before the button was pressed.
  const inFlightFetch = context.fetch;
  let releaseFrame, releaseStop;
  context.fetch = async (url, opts) => {
    if (url === '/api/camera') return new Promise(resolve => { releaseFrame = resolve; });
    if (url === '/api/command/stop') return new Promise(resolve => { releaseStop = resolve; });
    return inFlightFetch(url, opts);
  };
  const oldImage = element('image').drawn;
  const frameRequest = vm.runInContext('loadImage()', context);
  element('stop').onclick();
  releaseFrame({ok:true,blob:async()=>new Blob(['late frame'])});
  await frameRequest;
  await new Promise(resolve => setImmediate(resolve)); assert.equal(element('image').drawn, oldImage, 'a frame released after Stop is not drawn');
  // Stop pressed while a frame is still decoding: the decoded frame is discarded, not drawn.
  let releaseBitmap;
  const realBitmap = context.createImageBitmap;
  context.createImageBitmap = () => new Promise(resolve => { releaseBitmap = () => resolve({width:320, height:240, close(){}}); });
  const drawnBeforeDecode = element('image').drawn;
  const decoding = vm.runInContext("camera = true; cameraStopPending = false; showCameraBlob(new Blob(['decoding']))", context);
  vm.runInContext('cameraStopPending = true', context);
  releaseBitmap();
  await decoding;
  assert.equal(element('image').drawn, drawnBeforeDecode, 'a frame decoded after Stop is not drawn');
  context.createImageBitmap = realBitmap;
  vm.runInContext('cameraStopPending = false', context);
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
  console.log('Camera: review, moon, refusal, cleaning, twelve effects, freshness, priority and Explore verified without a browser.');
  console.log('Voice interface and editor: dated vocabulary, silence, points, curves, keyboard, sound, preview, saving, loading and Stop verified.');
  console.log('Interface: Workshop removal, journal skills, following while driving, hands, signs, consent, learned colours, episodes, interpretations, clearing, voluntary pairing, navigation, Stop, per-cube colours, two games, Studio requests, life, needs, care, holidays and journal verified.');
});

// Exercise the real language controller independently of robot and layout fixtures.
(async function testLanguageController() {
  const catalog = JSON.parse(fs.readFileSync('cozmonaute/locales/fr/ui.json', 'utf8'));
  const makeElement = (textContent = '', dataset = {}, attributes = {}) => ({
    textContent, dataset, attributes, value:'', disabled:false, isConnected:true,
    getAttribute(name) { return this.attributes[name] ?? null; },
    setAttribute(name, value) { this.attributes[name] = value; },
    hasAttribute(name) { return Object.hasOwn(this.attributes, name); },
    replaceChildren(...children) { this.children = children; }
  });
  const text = makeElement('Settings', {i18n:'Settings'});
  const robotCopy = makeElement('Connect Cozmo', {i18n:'Connect Cozmo'}, {'data-i18n-robot':''});
  const field = makeElement('', {i18nAttr:'placeholder'}, {placeholder:'Say hello, then look for a face…'});
  field.value = 'Unfinished request';
  const icon = makeElement('', {i18nAttr:'title,aria-label'}, {title:'Settings', 'aria-label':'Settings'});
  const select = makeElement(), status = makeElement(), serverMessage = makeElement();
  const requests = [];
  let savedLanguage = 'en', failCatalog = false;
  const languageContext = vm.createContext({console, robotName:()=>'Pixel',
    document: {documentElement:{}, addEventListener(){},
      getElementById(id) { return id === 'interface-language' ? select : status; },
      createElement() { return makeElement(); },
      querySelectorAll(selector) {
        return selector === '[data-i18n]' ? [text, robotCopy]
          : selector === '[data-i18n-attr]' ? [field, icon]
          : selector === '[data-i18n-robot]' ? [robotCopy]
          : selector === '#interface-language' ? [select] : [];
      }},
    fetch: async (url, options) => {
      requests.push([url, options]);
      if (url === '/api/language') {
        if (options?.method === 'POST') savedLanguage = JSON.parse(options.body).language;
        return {ok:true, json:async()=>({language:savedLanguage, supported:[{code:'en',name:'English'},{code:'fr',name:'Français'}]})};
      }
      return {ok:!failCatalog, json:async()=>url.endsWith('/fr') ? catalog : {}};
    }});
  languageContext.serverMessage = serverMessage;
  vm.runInContext(fs.readFileSync('cozmonaute/static/i18n.js', 'utf8'), languageContext);
  await vm.runInContext('initializeLanguage()', languageContext);
  assert.equal(text.textContent, 'Settings');
  assert.equal(languageContext.document.documentElement.lang, 'en');
  assert.equal(field.getAttribute('placeholder'), 'Say hello, then look for a face…');
  assert.equal(text.dataset.i18nOriginal, 'Settings');
  assert.equal(field.getAttribute('data-i18n-original-placeholder'), 'Say hello, then look for a face…');
  assert.deepEqual(select.children.map(option => option.value), ['en', 'fr']);
  select.value = 'fr';
  await select.onchange();
  assert.equal(savedLanguage, 'fr');
  assert.equal(text.textContent, 'Réglages');
  assert.equal(robotCopy.textContent, 'Connecter Pixel');
  assert.equal(icon.getAttribute('aria-label'), 'Réglages');
  assert.equal(icon.getAttribute('title'), 'Réglages');
  assert.equal(field.getAttribute('placeholder'), 'Dis bonjour, puis cherche un visage…');
  assert.equal(field.value, 'Unfinished request');
  assert.equal(languageContext.document.documentElement.lang, 'fr');
  assert.equal(vm.runInContext("t('Missing {name}', {name:'<b>Pixel</b>'})", languageContext), 'Missing <b>Pixel</b>');
  // Incoming server text is never reverse-translated by the controller.
  vm.runInContext("i18nText(serverMessage, () => t('Settings'))", languageContext);
  serverMessage.textContent = 'Server-owned message: Réglages';
  select.value = 'en';
  await select.onchange();
  assert.equal(text.textContent, 'Settings');
  assert.equal(icon.getAttribute('aria-label'), 'Settings');
  assert.equal(field.getAttribute('placeholder'), 'Say hello, then look for a face…');
  assert.equal(serverMessage.textContent, 'Server-owned message: Réglages');
  // Robot-name updates must preserve state rendered over an initial static message.
  robotCopy.textContent = 'Pixel is asleep';
  vm.runInContext('renderRobotCopies()', languageContext);
  assert.equal(robotCopy.textContent, 'Pixel is asleep');
  assert.equal(languageContext.document.documentElement.lang, 'en');
  assert.ok(requests.some(([url]) => url === '/api/locale/en'));
  assert.ok(requests.some(([url]) => url === '/api/locale/fr'));
  failCatalog = true;
  select.value = 'fr';
  await select.onchange();
  assert.equal(select.disabled, false);
  assert.equal(select.value, 'en');
  assert.equal(text.textContent, 'Settings');
  assert.equal(status.textContent, 'Could not load the language.');
  failCatalog = false;
  const workingFetch = languageContext.fetch;
  for (const failure of ['http', 'network']) {
    languageContext.fetch = async (url, options) => {
      if (url === '/api/language' && !options?.method) {
        if (failure === 'network') throw new Error('Offline');
        return {ok:false};
      }
      return workingFetch(url, options);
    };
    select.onchange = null;
    await vm.runInContext('initializeLanguage()', languageContext);
    assert.equal(typeof select.onchange, 'function', 'failed preference GET keeps the selector usable');
    select.value = 'fr';
    await select.onchange();
    assert.equal(text.textContent, 'Réglages');
    assert.equal(icon.getAttribute('aria-label'), 'Réglages');
    assert.equal(field.getAttribute('placeholder'), 'Dis bonjour, puis cherche un visage…');
    select.value = 'en';
    await select.onchange();
    assert.equal(text.textContent, 'Settings');
  }
  console.log('Language: English startup, persisted switching, French text and attributes, input preservation, English restoration, missing keys and catalog failures verified.');
})().catch(error => { console.error(error); process.exitCode = 1; });

// Realtime channel: pushed status and drive over the socket, Stop on two paths, polling as the fallback.
(async () => {
  class FakeSocket {
    static all = [];
    constructor(url) { this.url = url; this.readyState = 0; this.sent = []; FakeSocket.all.push(this); }
    send(data) { if (this.readyState !== 1) throw new Error('not open'); this.sent.push(JSON.parse(data)); }
    open() { this.readyState = 1; this.onopen?.(); }
    push(message) { return this.onmessage({data: JSON.stringify(message)}); }
    drop() { this.readyState = 3; this.onclose?.(); }
  }
  const requests = [], timers = [], liveElements = new Map();
  // Own elements: the other interface tests run concurrently on the shared ones.
  const liveElement = id => {
    if (!liveElements.has(id)) liveElements.set(id, {...element(id), children: [], dataset: {}, value: '', style: {setProperty(name, value) { this[name] = value; }}});
    return liveElements.get(id);
  };
  let tick, now = 1000000, fullExtra = {}, failStatus = false;
  const liveContext = vm.createContext({...context, WebSocket: FakeSocket,
    document: {...context.document, getElementById: liveElement, querySelectorAll() { return []; }, querySelector() { return null; }},
    window: {addEventListener(){}, location: {protocol: 'http:', host: '127.0.0.1:8766'}},
    setTimeout: (fn, delay) => { timers.push({fn, delay}); return timers.length; },
    setInterval: (fn, delay) => { if (delay === 800) tick = fn; return 1; },
    Date: class extends Date { static now() { return now; } },
    fetch: async (url, options) => {
      requests.push([url, options]);
      if (failStatus && url === '/api/status') throw new Error('slow refresh failed');
      return {ok: true, json: async () => url === '/api/status' ? {phase: 'connected', lifecycle: 'awake', camera: true, marker: 'polled', ...fullExtra} : {ok: true}};
    }});
  vm.runInContext(fs.readFileSync('cozmonaute/static/i18n.js', 'utf8'), liveContext);
  vm.runInContext(fs.readFileSync('cozmonaute/static/app.js', 'utf8'), liveContext);
  const statuses = () => requests.filter(([url]) => url === '/api/status').length;
  const settle = () => new Promise(resolve => setImmediate(resolve));
  await settle();
  assert.equal(FakeSocket.all.length, 1);
  assert.equal(FakeSocket.all[0].url, 'ws://127.0.0.1:8766/api/live');
  // Not open yet: the page polls.
  const before = statuses();
  tick(); await settle();
  assert.equal(statuses(), before + 1, 'polling while the channel is not open');
  const first = FakeSocket.all[0];
  first.open();
  assert.deepEqual(first.sent, [{type: 'camera', enabled: true}], 'the subscription follows the camera state on open');
  await first.push({type: 'status', data: {phase: 'connected', lifecycle: 'awake', camera: true, marker: 'pushed'}});
  assert.equal(vm.runInContext('lastStatus.marker', liveContext), 'pushed');
  const polled = statuses();
  tick(); await settle();
  assert.equal(statuses(), polled, 'no polling while pushed status is fresh');
  // A light pushed status is merged over the last known full one; a slow full refresh runs while the channel is fresh.
  fullExtra = {memory: {facts: ['a']}, world: {cube1: 1}, saved_cubes: {count: 2}, cube_diagnostics: [{id: 1}], events: new Array(40).fill({message: 'old'})};
  await vm.runInContext('poll()', liveContext);
  assert.deepEqual(vm.runInContext('lastStatus.memory', liveContext).facts, ['a'], 'a full status keeps its heavy fields');
  now += 100;
  await first.push({type: 'status', data: {phase: 'connected', lifecycle: 'awake', camera: true, marker: 'light', events: [{message: 'new'}]}});
  assert.equal(vm.runInContext('lastStatus.marker', liveContext), 'light');
  assert.equal(vm.runInContext('lastStatus.memory.facts[0]', liveContext), 'a', 'memory survives a light push');
  assert.equal(vm.runInContext('lastStatus.world.cube1', liveContext), 1);
  assert.equal(vm.runInContext('lastStatus.saved_cubes.count', liveContext), 2);
  assert.equal(vm.runInContext('lastStatus.cube_diagnostics.length', liveContext), 1);
  assert.equal(vm.runInContext('lastStatus.events.length', liveContext), 1, 'pushed events replace the list');
  const beforeSlow = statuses();
  now += 10000; await first.push({type: 'status', data: {phase: 'connected', lifecycle: 'awake', camera: true}});
  tick(); await settle();
  assert.equal(statuses(), beforeSlow, 'no full refresh before 30 s');
  fullExtra = {memory: {facts: ['b']}, world: {cube1: 2}, saved_cubes: {count: 3}, marker: 'old-answer'};
  now += 21000; await first.push({type: 'status', data: {phase: 'connected', lifecycle: 'awake', camera: true, marker: 'light2'}});
  tick(); now += 1; await first.push({type: 'status', data: {phase: 'connected', lifecycle: 'awake', camera: true, marker: 'light3'}}); await settle();
  assert.equal(statuses(), beforeSlow + 1, 'one slow full refresh while the channel is fresh');
  assert.equal(vm.runInContext('lastStatus.memory.facts[0]', liveContext), 'b', 'the slow refresh renews the heavy fields');
  assert.equal(vm.runInContext('lastStatus.marker', liveContext), 'light3', 'but never overwrites a newer pushed status');
  now += 1000;
  await first.push({type: 'status', data: {phase: 'connected', lifecycle: 'awake', camera: true, marker: 'newer'}});
  assert.equal(vm.runInContext('lastStatus.memory.facts[0]', liveContext), 'b');
  fullExtra = {};
  // A late answer to an older poll does not overwrite a newer pushed status.
  now += 1000;
  vm.runInContext("renderStatus(null)", liveContext);
  now += 10;
  await first.push({type: 'status', data: {phase: 'connected', lifecycle: 'awake', camera: true, marker: 'newer'}});
  await settle();
  assert.equal(vm.runInContext('lastStatus.marker', liveContext), 'newer');
  // A failed background full refresh while the channel is fresh neither marks the console unreachable nor disables Stop.
  failStatus = true;
  await vm.runInContext('poll()', liveContext); await settle();
  assert.equal(vm.runInContext('canStop', liveContext), true, 'Stop stays enabled when a slow refresh fails on a healthy channel');
  assert.equal(vm.runInContext('connected', liveContext), true);
  assert.notEqual(liveElement('status').textContent, 'Console unreachable');
  failStatus = false;
  // Drive goes over the socket, not over HTTP.
  liveElement('speed').value = '40';
  vm.runInContext("startDrive('forward')", liveContext);
  assert.deepEqual(first.sent.at(-1), {type: 'drive', left: 40, right: 40});
  assert.equal(requests.filter(([url]) => url === '/api/command/drive').length, 0);
  // Stop leaves by the socket and, independently, by HTTP.
  vm.runInContext('stop(true)', liveContext);
  assert.deepEqual(first.sent.at(-1), {type: 'stop'});
  assert.equal(requests.filter(([url]) => url === '/api/command/stop').length, 1);
  // Server-side refusals are shown like HTTP ones.
  await first.push({type: 'error', for: 'drive', message: 'Drop ahead: reverse first.'});
  assert.equal(liveElement('error').textContent, 'Drop ahead: reverse first.');
  // Camera frames pushed as binary messages replace the fetched image; the subscription follows the camera switch.
  vm.runInContext('camera = true; renderCamera()', liveContext);
  assert.deepEqual(first.sent.at(-1), {type: 'camera', enabled: true});
  await settle();
  await first.onmessage({data: new Blob(['frame'])}); await settle();
  assert.ok(liveElement('image').drawn > 0, 'pushed frame is drawn to the canvas, no blob URL');
  const fetchedBefore = requests.filter(([url]) => url === '/api/camera').length;
  await vm.runInContext('loadImage()', liveContext);
  assert.equal(requests.filter(([url]) => url === '/api/camera').length, fetchedBefore, 'no camera fetch while frames are pushed');
  // Silence from the channel: polling resumes by itself, camera included.
  now += 4000;
  const stale = statuses();
  tick(); await settle();
  assert.equal(statuses(), stale + 1, 'polling resumes when pushes stop');
  await vm.runInContext('loadImage()', liveContext);
  assert.equal(requests.filter(([url]) => url === '/api/camera').length, fetchedBefore + 1);
  // A half-open socket stays OPEN but silent: drive goes over HTTP, not into the dead socket.
  const sentBefore = first.sent.length, drivesBefore = requests.filter(([url]) => url === '/api/command/drive').length;
  vm.runInContext('active = null', liveContext);
  vm.runInContext("startDrive('forward')", liveContext); await settle();
  assert.equal(first.sent.length, sentBefore, 'no drive message into a silent socket');
  assert.equal(requests.filter(([url]) => url === '/api/command/drive').length, drivesBefore + 1, 'drive falls back to HTTP when the pushed status is stale');
  // Dropping the socket: immediate poll, reconnect scheduled with backoff, drive and Stop over HTTP.
  const beforeDrop = statuses();
  first.drop(); await settle();
  assert.equal(statuses(), beforeDrop + 1);
  const retry = timers.at(-1);
  assert.ok(retry.delay >= 500 && retry.delay <= 1000, 'first retry after about a second: ' + retry.delay);
  vm.runInContext('active = null', liveContext);
  vm.runInContext("startDrive('forward')", liveContext);
  await settle();
  assert.deepEqual(JSON.parse(requests.filter(([url]) => url === '/api/command/drive').at(-1)[1].body), {left: 40, right: 40});
  vm.runInContext('stop(true)', liveContext); await settle();
  assert.equal(requests.filter(([url]) => url === '/api/command/stop').length, 2);
  retry.fn();
  assert.equal(FakeSocket.all.length, 2, 'reconnects');
  FakeSocket.all[1].open();
  await FakeSocket.all[1].push({type: 'status', data: {phase: 'connected', lifecycle: 'awake', camera: true}});
  assert.equal(vm.runInContext('liveFailures', liveContext), 0, 'a delivered status resets the backoff');
  // Backoff grows, is jittered and is capped.
  const backoff = (failures, random) => vm.runInContext(`liveBackoff(${failures}, () => ${random})`, liveContext);
  assert.deepEqual([0, 1, 2, 3].map(n => backoff(n, 1)), [1000, 2000, 4000, 8000]);
  assert.equal(backoff(0, 0), 500);
  assert.equal(backoff(12, 1), 30000);
  // A browser without WebSocket stays on polling.
  const plain = vm.createContext({...liveContext, WebSocket: undefined});
  vm.runInContext(fs.readFileSync('cozmonaute/static/i18n.js', 'utf8'), plain);
  vm.runInContext(fs.readFileSync('cozmonaute/static/app.js', 'utf8'), plain);
  assert.equal(vm.runInContext('liveSocket', plain), null);
  console.log('Realtime channel: pushed status and camera, drive over the socket, Stop on both paths, polling fallback and backoff verified.');
})().catch(error => { console.error(error); process.exitCode = 1; });
