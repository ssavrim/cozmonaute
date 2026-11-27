// Shapes of the console API as the interface reads them, and what the scripts share through `window`.
// Only the fields the interface uses are listed; the server may send more.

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
  // Moods from -1 to 1, and a short explanation of each (docs/specs/etats-personnage.md).
  mood?: Partial<Record<string, number>>;
  mood_cause?: Partial<Record<string, string | null>>;
}

interface VisionStatus {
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
  state?: string;
  active?: boolean;
  reason?: string;
  object_id?: number;
  round?: number;
  total_rounds?: number;
  score?: number;
  best_ms?: number | null;
  results?: GameRoundResult[];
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

interface Status {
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
  navigation?: {active?: boolean};
  llm?: {running?: boolean};
  auto_connect?: {enabled?: boolean; paused?: boolean};
  camera?: boolean;
  firmware?: number | string | null;
  firmware_details?: FirmwareDetails;
  voice_variant?: string;
  volume_percent?: number | null;
  objects?: RobotObject[];
  cubes?: CubeLink[];
  world?: Partial<Record<'cube1' | 'cube2' | 'cube3', CubeKnowledge>>;
  events?: {message: string}[];
}

/** What Cozmo knows about one cube (cozmonaute/monde.py, `where`). */
interface CubeKnowledge {
  etat: 'observe' | 'connu' | 'deplace' | 'inconnu';
  repere_valide: boolean;
  depuis_s: number | null;
  raison: string;
  phrase: string;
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
  sequenceStudio?: {cancelPending(): void; renderStatus(status: Status): void; offline(): void};
  connectionSettings?: {openTab(name?: string, focus?: boolean): void; renderStatus(status: Status): void};
}
