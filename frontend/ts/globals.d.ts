// Shapes of the API fields used by the interface and globals shared between page scripts.
interface Telemetry {
  battery_voltage: number;
  battery_percent: number | null;
  charging: boolean;
  status: number;
  age_s: number;
  x_mm: number;
  y_mm: number;
  left_mmps: number;
  right_mmps: number;
}

interface CompanionStatus {
  episode?: { id: string | null; can_ack?: boolean; offer?: { game: string; remaining_ms: number } | null } | null;
  rest_return?: {active: boolean; error?: string | null};
  pause_reason?: string | null;
  stopped?: boolean;
  paused?: boolean;
  enabled?: boolean;
  reason?: string;
  reacting?: boolean;
  wheels?: boolean;
  explore?: boolean;
  orientation?: string;
  charger_known?: boolean;
  low_battery_voltage?: number;
  battery_low_voltage?: number;
  battery_critical_voltage?: number;
  // Moods from -1 to 1, and a short explanation of each (docs/specs/character-states.md).
  mood?: Partial<Record<string, number>>;
  mood_cause?: Partial<Record<string, string | null>>;
}

interface VisionStatus {
  boxes?: {name: string; x: number; y: number; width: number; height: number; remaining_s: number}[];
  enabled: boolean;
  faces: number;
  name?: string | null;
  autonomy: boolean;
  searching: boolean;
  search_reason?: string | null;
  error?: string;
}

interface GameRoundResult {
  round: number;
  outcome: 'hit' | 'early' | 'miss' | string;
  elapsed_ms: number;
}

interface GameStatus {
  preparation?: {name: string; state: string; message: string} | null;
  name?: string;
  phrase?: string;
  light_error?: string | null;
  colors?: string[];
  state?: string;
  active?: boolean;
  reason?: string;
  object_id?: number;
  round?: number;
  total_rounds?: number;
  score?: number;
  best_ms?: number | null;
  results?: GameRoundResult[];
  level?: number;
  level_label?: string;
  response_s?: number;
}

interface LevelOption {
  level: number;
  label: string;
  response_s: number;
}

interface ProgressStatus {
  level?: number;
  level_options?: LevelOption[];
  levels?: {best_score?: number | null}[];
  played?: number;
  storage?: string;
  recovered?: boolean;
  recent?: {level: number; score: number; automatic: boolean}[];
}

interface ProgramStep {
  op: string;
  [field: string]: any;
}

interface ProgramStatus {
  active?: boolean;
  step?: number;
  total_steps?: number;
  reason?: string;
  results?: unknown[];
}

interface MoveStatus {
  active?: boolean;
  state?: string;
  reason?: string;
  phase?: string;
  home_known?: boolean;
}

interface RobotObject {
  factory_id: number;
  type: string;
  type_value: number;
  rssi: number;
  connected?: boolean;
  saved?: boolean;
}

interface CubeLink {
  object_id: number;
  factory_id: number;
  type?: string;
  color?: string;
}

interface FirmwareDetails {
  message?: string;
  build?: string;
  expected_version?: number | string;
  schema_relation?: string;
}

/** Its life (cozmonaute/robot.py, `_life_status`): name, birth, invitation to meet. */
interface LifeStatus {
  name: string | null;
  born_at: string | null;
  newborn: boolean;
  first_face: boolean;
  known_faces: number | null;
  invite: boolean;
  reunion_days: number | null;
}

interface LifeRhythm {
  phase?: string;
  age: string;
  stade_label: string;
  explication: string;
  phase_label: string;
  vacances: boolean;
  jeux_debloques?: string[];
}
interface NeedsStatus {
  repos?: {valeur: number; cause: string};
  jeu?: {valeur: number; cause: string};
  entretien?: {valeur: number; cause: string};
}
interface HandsStatus {
  disponible?: boolean; raison?: string; mains_vues?: number; geste?: string | null;
  dernier_signe?: string | null;
  confirmation?: string | null;
  apprentissage?: {type: string; nom: string; demonstrations: number; autoverifie: boolean} | null;
  gestes?: {nom: string; action: string; personne: string; type: 'gesture' | 'sign'}[];
  signes?: {nom: string; action: string; personne: string; type: 'gesture' | 'sign'}[];
  couleurs?: {nom: string; personne: string; confiance: number}[];
}
interface KnownMotorSkill { nom: string; depuis?: number | null; }
/** Skills shown in His journal; acquisition dates come from measured body discovery. */
interface LearningStatus { competences?: KnownMotorSkill[]; }
interface VoiceStatus {
  vocalisations: boolean; stade: string; vocabulaire: number;
  mots?: {texte: string; depuis?: string | null; premiere_parole?: number | null}[];
  derniere_parole?: {type: string; texte?: string; emotion?: string} | null;
}
interface MeetingStatus {
  enabled: boolean; paired: boolean; state: string; code?: string | null;
  local_confirmed?: boolean; interface?: string | null; port?: number | null;
  peer?: string | null; peer_port?: number | null; meetings: number;
  familiar: boolean; error?: string | null; visual_detection: false;
}
interface Status {
  language?: string;
  camera_effects?: {shaken: boolean; reward?: {kind: 'win' | 'hearts'; id: number; remaining_s: number} | null};
  cubes_multi?: {confirmed: boolean; diagnostic_running: boolean; last_result: string; cubes: {number: number; connected: boolean; state: string}[]};
  rencontre?: MeetingStatus;
  voix?: VoiceStatus | null;
  apprentissage?: LearningStatus;
  mains?: HandsStatus;
  regard?: {follower?: 'eyes' | 'head' | 'body' | 'driving' | null; target_kind?: string | null; point?: number[]};
  vie?: LifeRhythm | null;
  besoins?: NeedsStatus | null;
  phase: string;
  lifecycle?: string;
  lifecycle_variant?: 'wake' | 'reunion' | 'birth' | 'sleep' | null;
  life?: LifeStatus | null;
  error?: string | null;
  telemetry?: Telemetry | null;
  companion?: CompanionStatus;
  vision?: VisionStatus;
  game?: GameStatus;
  program?: ProgramStatus;
  progress?: ProgressStatus;
  docking?: MoveStatus;
  charger_exit?: MoveStatus;
  charger_search?: MoveStatus;
  navigation?: {active?: boolean};
  llm?: {running?: boolean};
  auto_connect?: {enabled?: boolean; paused?: boolean};
  camera?: boolean;
  firmware?: number | string | null;
  firmware_details?: FirmwareDetails;
  voice_variant?: string;
  volume_percent?: number | null;
  cube_states?: Record<string, string>;
  objects?: RobotObject[];
  cubes?: CubeLink[];
  events?: {message: string}[];
}

interface MediaItem {
  id: string;
  name: string;
  group: string;
  source?: string;
  duration_ms?: number | null;
  sound?: boolean;
  moves_head?: boolean;
  motion?: boolean;
}

interface Catalog {
  speech_available?: boolean;
  animations?: MediaItem[];
  voices?: MediaItem[];
}

interface PostOptions {
  localError?: boolean;
}

// Speech recognition is not part of the standard DOM typings.
interface SpeechRecognitionResultEvent extends Event {
  results: ArrayLike<ArrayLike<{transcript: string}>>;
}

interface SpeechRecognizer {
  processLocally?: boolean;
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  onresult: ((event: SpeechRecognitionResultEvent) => void) | null;
  onerror: ((event: Event & {error: string}) => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
}

interface InstallPromptEvent extends Event {
  prompt(): Promise<void>;
  userChoice: Promise<unknown>;
}

interface Window {
  SpeechRecognition?: new () => SpeechRecognizer;
  webkitSpeechRecognition?: new () => SpeechRecognizer;
  // Shared between the scripts of the page (app.js loads first, the others are deferred after it).
  consolePost(path: string, data?: unknown, options?: PostOptions): Promise<any>;
  mediaCatalog?: Catalog;
  mediaBrowser?: {load(data: Catalog): void; setEnabled(enabled: boolean): void};
  animationEditor?: {renderStatus(status: Status): void; cancel(): void; fromProposal(step: ProgramStep): void};
  sequenceStudio?: {cancelPending(): void; renderStatus(status: Status): void; offline(): void};
  memoryJournal?: {refresh(): void};
  connectionSettings?: {openTab(name?: string, focus?: boolean): void; renderStatus(status: Status): void};
}
