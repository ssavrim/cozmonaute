const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const calls = [], elements = new Map(), listeners = {};
let game = {state:'idle', active:false, total_rounds:6};
let finishFirstEnrollment;
const views = ['companion', 'explore', 'cubes', 'studio'].map(view => ({
  dataset:{view}, classList:{toggle(){}}, setAttribute(){}, removeAttribute(){},
  addEventListener(name, fn){if (name === 'click') this.click = fn;}
}));
const panels = views.map((view, index) => ({dataset:{viewPanel:view.dataset.view}, hidden:index !== 0}));
function element(id) {
  if (!elements.has(id)) elements.set(id, {id, value: '', dataset: {}, classList: {remove(){}, toggle(){}}, replaceChildren(){}, append(){}, setPointerCapture(){}, addEventListener(name, fn){if (name === 'click') this.click = fn;}});
  return elements.get(id);
}
const context = {console, setInterval(){return 1}, clearInterval(){}, URL, confirm(){return false},
 document: {getElementById: element, querySelectorAll(selector){return selector === '.activity-nav [data-view]' ? views : selector === '[data-view]' ? [...views,element('workspace')] : selector === '[data-view-panel]' ? panels : []}, addEventListener(){}, createElement(){return {dataset:{}, style:{setProperty(){}}, classList:{toggle(){}, add(){}}, setAttribute(){}, append(){}}}},
 window: {addEventListener(name, fn){listeners[name] = fn}},
 fetch: async (url, opts) => {
   calls.push([url, opts]);
   if (url === '/api/command/enroll_face' && !finishFirstEnrollment)
     return new Promise(resolve => { finishFirstEnrollment = resolve; });
   if (url === '/api/command/game_start') game = {state:'waiting', active:true, object_id:7, round:1, total_rounds:6, level_label:'Rapide', response_s:1.2};
   if (url === '/api/command/game_stop') game = {state:'cancelled', active:false, total_rounds:6};
   return {ok:true,json:async()=>url === '/api/status' ? {phase:'connected', lifecycle:'awake', game, vision:{enabled:true,faces:1,autonomy:true}} : {voices:[],animations:[]}};
 }};
vm.createContext(context);
vm.runInContext(fs.readFileSync('cozmonaute/static/app.js', 'utf8'), context);
setImmediate(async () => {
  assert.equal(element('workspace').dataset.online, 'true', 'connecté : les commandes remplacent les explications');
  assert.equal(element('hero-title').textContent, 'Cozmo t’a vu !');
  assert.equal(element('hero-action').textContent, 'Activer le mode compagnon', 'une seule action principale, selon la situation');
  assert.equal(element('hero-eyes').dataset.state, 'happy');
  element('face-name').value = 'Léa';
  const enrollment = element('enroll').onclick();
  assert.equal(element('enroll').disabled, true, 'une capture en cours ne se lance pas deux fois');
  assert.match(element('enroll-status').textContent, /Regarde la caméra/);
  const retryMessage = 'Visage non enregistré. Place-toi bien en face de la caméra, avec le visage éclairé, puis réessaie.';
  finishFirstEnrollment({ok:false, json:async()=>({error:retryMessage})});
  await enrollment;
  assert.equal(element('enroll-status').textContent, retryMessage);
  assert.equal(element('face-name').value, 'Léa', 'le prénom reste disponible pour réessayer');
  assert.equal(element('enroll').disabled, false);
  await element('enroll').onclick();
  assert.equal(element('enroll-status').textContent, 'Léa : visage enregistré.');

  await element('hero-action').onclick();
  assert.equal(calls.filter(([url]) => url === '/api/command/companion').length, 1);
  assert.equal(element('workspace').click, undefined, 'le contenu ne doit pas capter les clics de navigation : les panneaux gardent leur état et l’onglet son repère actif');
  views[2].click();
  assert.deepEqual(panels.map(panel => panel.hidden), [true, true, false, true], 'un seul espace est visible');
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
  element('game-cube').value = '7';
  element('game-level').value = '3';
  vm.runInContext("active = 'forward'; driveTimer = 2", context);
  await element('game-start').onclick();
  const gameRequest = calls.find(([url]) => url === '/api/command/game_start');
  assert.equal(JSON.parse(gameRequest[1].body).object_id, 7);
  assert.equal(JSON.parse(gameRequest[1].body).level, 3);
  assert.equal(element('game-level').disabled, true);
  assert.equal(element('game-start').disabled, true);
  assert.equal(element('game-stop').disabled, false);
  assert.equal(vm.runInContext('active', context), null, 'une partie externe termine les renouvellements de conduite sans arrêter le jeu');
  assert.equal(calls.filter(([url]) => url === '/api/command/stop').length, 1);
  assert.equal(element('hero-action').textContent, 'Voir la partie');
  views[0].click();
  element('hero-action').onclick();
  assert.deepEqual(panels.map(panel => panel.hidden), [true, true, false, true], 'l’accueil ramène à la partie en cours');
  assert.equal(calls.filter(([url]) => url === '/api/command/stop').length, 1, 'changer d’espace sans conduite n’envoie pas d’arrêt');
  await element('game-stop').onclick();
  assert.equal(element('game-stop').disabled, true);
  assert.equal(element('game-stop').hidden, true, 'l’arrêt de partie n’encombre pas l’écran au repos');
  views[1].click();
  context.document.activeElement = {tagName:'SUMMARY'};
  const drivesBefore = calls.filter(([url]) => url === '/api/command/drive').length;
  listeners.keydown({key:'ArrowUp',preventDefault(){}});
  assert.equal(calls.filter(([url]) => url === '/api/command/drive').length, drivesBefore, 'les flèches dans un panneau ne pilotent pas le robot');
  context.document.activeElement = {tagName:'BODY'};
  element('speed').value = '40';
  listeners.keydown({key:'ArrowUp',preventDefault(){}});
  listeners.keyup({key:'ArrowUp',preventDefault(){}});
  assert.equal(calls.filter(([url]) => url === '/api/command/drive').length, drivesBefore + 1);
  vm.runInContext(`renderSenses({phase:'connected', telemetry:{status:0}, companion:{}, world:{
    cube1:{etat:'deplace', repere_valide:true, depuis_s:120, raison:'il a bougé depuis',
           phrase:'Je l’ai vu là il y a 2 min ; il a bougé depuis ; je dois le chercher.'},
    cube2:{etat:'inconnu', repere_valide:false, depuis_s:null, raison:'', phrase:'Je ne l’ai pas vu.'}}})`, context);
  assert.equal(element('world-cube1').textContent, 'Il a bougé');
  assert.equal(element('world-cube1-why').textContent, 'Je l’ai vu là il y a 2 min ; il a bougé depuis ; je dois le chercher.');
  assert.equal(element('world-cube2').textContent, 'Pas encore vu');
  assert.equal(element('world-cube2-why').textContent, '', 'rien à expliquer pour un cube jamais vu');
  assert.equal(element('world-cube3').textContent, '—', 'un cube absent de l’état reste sans réponse');
  // Sa vie : la naissance, son nom, l'invitation à faire connaissance.
  vm.runInContext(`renderHero({phase:'connected', lifecycle:'waking', lifecycle_variant:'birth', life:{name:null, newborn:true}})`, context);
  assert.equal(element('hero-title').textContent, 'Cozmo vient au monde…');
  assert.equal(element('hero-action').disabled, true, 'rien à lancer pendant la naissance ; Arrêt reste disponible');
  vm.runInContext(`renderHero({phase:'connected', lifecycle:'awake', telemetry:{status:0, battery_voltage:4}, companion:{enabled:false},
    life:{name:null, newborn:true}})`, context);
  assert.equal(element('welcome-message').textContent, 'Active le mode compagnon : il vivra sa naissance.');
  const born = {name:null, born_at:'2026-11-27T10:00:00.000Z', newborn:false, first_face:true, known_faces:0, invite:true, reunion_days:null};
  vm.runInContext(`renderHero({phase:'connected', lifecycle:'awake', telemetry:{status:0, battery_voltage:4}, companion:{enabled:true}, life:${JSON.stringify(born)}})`, context);
  assert.equal(element('hero-action').textContent, 'Lui donner un nom', 'après la naissance, l’accueil invite à le nommer');
  vm.runInContext(`renderHero({phase:'connected', lifecycle:'awake', telemetry:{status:0, battery_voltage:4}, companion:{enabled:true}, life:${JSON.stringify({...born, name:'Pixel'})}})`, context);
  assert.equal(element('hero-title').textContent, 'Pixel est en mode compagnon', 'son nom remplace « Cozmo »');
  assert.equal(element('hero-action').textContent, 'Faire connaissance');
  vm.runInContext(`renderLife({phase:'connected', life:${JSON.stringify({...born, name:'Pixel'})}})`, context);
  assert.equal(element('life-invite').hidden, false);
  assert.equal(element('life-invite-name').hidden, true, 'déjà nommé : seule la rencontre reste proposée');
  assert.equal(element('senses-title').textContent, 'Ce que Pixel ressent');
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
  console.log('Interface : arrêt explicite, navigation et protection contre les connexions en double vérifiés.');
});
