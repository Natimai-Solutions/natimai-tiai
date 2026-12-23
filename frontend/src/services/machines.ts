import { api } from 'boot/axios';
import { currentLocale, t } from 'src/i18n';
import { wakeDetailText } from 'src/services/commands';

export type MachineStatus = 'up_to_date' | 'outdated' | 'needs_verification' | 'inactive';

/**
 * Windows Update facet of the machine list. A separate axis from
 * `MachineStatus` (an antivirus axis): the two filters combine.
 */
export type WindowsUpdateFilter = 'pending' | 'reboot_required';

/**
 * Scan-freshness facet of the machine list: which Defender scan is overdue.
 * A third axis next to the antivirus and Windows Update ones — the filters
 * combine. 'both' selects postes where quick *and* full scans are overdue.
 */
export type ScanFilter = 'quick' | 'full' | 'both';

export interface Machine {
  id: string;
  machine_uuid: string;
  hostname: string | null;
  domain: string | null;
  /**
   * The site, as the agent's configuration names it ("Lycée de Tamanui").
   * null = the agent reports none, which is the default. What a multi-site
   * parc filters by — and what the Wake-on-LAN relay picks a neighbour with.
   */
  location: string | null;
  /**
   * Where the console placed the poste (`services/rooms`): its room, the
   * room's building, and the site those resolve to. All null for a poste
   * nobody filed.
   */
  room_id: string | null;
  room_name: string | null;
  building_id: string | null;
  building_name: string | null;
  room_location: string | null;
  /**
   * The agent and the room disagree on the site. A finding, not an error: a
   * GPO aimed at the wrong OU, or a poste moved without its room.
   */
  location_mismatch: boolean;
  /** A verification somebody asked for is open on this poste, and for whom. */
  check_open: boolean;
  check_assigned_to: string | null;
  /** The compliance summary the worker keeps (C5): « 7 sur 9 ». */
  /** What the directory read says of the agent's word: verified, mismatch,
   * unknown, stale; null when not read. */
  directory_status?: string | null;
  compliance_passed?: number | null;
  compliance_total?: number | null;
  /**
   * Maintenance as it resolves for this poste (`services/maintenance`): when
   * it is due, where it stands, who owns it. null due = excluded.
   */
  last_maintenance_at: string | null;
  maintenance_due_at: string | null;
  maintenance_state: string | null;
  maintenance_owner: string | null;
  /** Primary address elected by the agent; null = never reported. */
  ip_address: string | null;
  os_version: string | null;
  agent_version: string | null;
  is_up_to_date: boolean | null;
  needs_verification: boolean;
  signature_version: string | null;
  /**
   * Antivirus registered with the Windows Security Center — the only source that
   * sees a third-party product. null = never reported (agent too old, or a host
   * with no Security Center); '' = read and empty, i.e. no antivirus at all.
   */
  av_product_name: string | null;
  av_product_enabled: boolean | null;
  av_product_signatures_up_to_date: boolean | null;
  /** Whether the product above is Defender itself (decided by the agent). */
  av_product_is_defender: boolean | null;
  /** null = never reported (agent older than the feature, or a failed read). */
  session_user_present: boolean | null;
  /** null while present = the agent reports presence only (privacy setting). */
  session_username: string | null;
  /**
   * Pending Windows updates. null = never reported — an agent older than the
   * feature, or one whose Windows Update search failed — which the console
   * shows as unknown rather than as "nothing to install".
   */
  wu_pending_count: number | null;
  /** Never null: a machine that has not reported is not awaiting a restart. */
  wu_reboot_required: boolean;
  /**
   * Three inventory fields in the list and not the twenty-five the fiche shows:
   * this payload serves a thousand rows, and what a list is scanned for is
   * "quel modèle" and "lequel n'a plus de place".
   */
  hw_model: string | null;
  ram_total_mb: number | null;
  system_volume_total_mb: number | null;
  system_volume_free_mb: number | null;
  last_seen: string;
  /**
   * Hours the poste was on over the usage window (`usage_days` of the list,
   * the console's setting on the fiche), to the tenth. null = enrolled inside
   * the window, so it has not had one to be used in; 0 = never seen on in it.
   */
  usage_hours: number | null;
  /**
   * Powered on with its agent reaching the server, i.e. `last_seen` is younger
   * than the server's online window (a few agent poll intervals). Computed
   * server-side on each read — a snapshot, like every other field here, that
   * goes stale until the next refresh.
   */
  is_online: boolean;
  /**
   * The poste presented the fleet secret while it still held a live token,
   * and waits for an administrator (« Autoriser le ré-enrôlement »). Optional:
   * an older server does not send it.
   */
  reenroll_requested?: boolean;
  /** Its token was revoked: it is cut off until re-enrolment is allowed. Optional likewise. */
  token_revoked?: boolean;
}

/** An update Windows Update reports as applicable and not yet installed. */
export interface PendingUpdate {
  id: number;
  /** WUA's UpdateID and revision — the server's dedup key, not for display. */
  update_id: string;
  kb: string | null;
  title: string;
  /** MSRC rating, lowercased server-side: critical / important / moderate / low. */
  severity: string | null;
  type: 'software' | 'driver' | (string & {});
  categories: string | null;
  is_downloaded: boolean;
  size_mb: number | null;
  /** When this machine first reported the update — how long it has been behind. */
  first_seen: string;
  last_seen: string;
}

/** One physical memory stick. */
export interface MemoryModule {
  id: number;
  /** The bank/slot label ("DIMM A1") — the server's key for this row. */
  slot: string;
  capacity_mb: number | null;
  type: string | null;
  speed_mhz: number | null;
  manufacturer: string | null;
  serial: string | null;
  form_factor: string | null;
}

/** One physical drive. */
export interface Disk {
  id: number;
  device_id: string;
  model: string | null;
  serial: string | null;
  firmware: string | null;
  /**
   * SSD / HDD / NVMe / unknown. 'unknown' is a real answer: the WMI class that
   * always responds cannot tell the two apart, and a host without the Storage
   * namespace falls back to it.
   */
  media_type: string | null;
  bus_type: string | null;
  size_mb: number | null;
  health_status: string | null;
  is_removable: boolean;
}

/** One fixed logical volume. No `used_mb`: it is `total - free`, and two figures
 * that can contradict each other about one number is what deriving avoids. */
export interface Volume {
  id: number;
  letter: string;
  label: string | null;
  filesystem: string | null;
  total_mb: number | null;
  free_mb: number | null;
  is_system: boolean;
  /** BitLocker. null = not read, which is *not* "not encrypted". */
  encryption_status: string | null;
}

/** One network adapter. The elected address lives on the machine itself
 * (`ip_address`, `mac_address`) and is re-read every heartbeat; this list is a
 * day old. */
export interface Nic {
  id: number;
  name: string | null;
  mac: string | null;
  type: string | null;
  speed_mbps: number | null;
  is_up: boolean;
  is_virtual: boolean;
  ip_address: string | null;
  ip_prefix_length: number | null;
  is_dhcp: boolean | null;
  gateway: string | null;
  driver_version: string | null;
}

/** One display adapter. Two is the common case: an iGPU and a card. */
export interface Gpu {
  id: number;
  name: string;
  chipset: string | null;
  memory_mb: number | null;
  driver_version: string | null;
  driver_date: string | null;
  resolution: string | null;
}

/** One program installed on a machine, with its catalogue identity. */
export interface InstalledSoftware {
  /** The parc-wide handle: what "qui d'autre a ce logiciel" is asked with. */
  software_id: number;
  name: string;
  version: string;
  publisher: string;
  install_date: string | null;
  arch: string | null;
  source: string | null;
  install_location: string | null;
  first_seen: string;
}

/** Whether the hardware can take Windows 11, from the inventory. */
export interface ComplianceCheckResult {
  check: string;
  state: 'pass' | 'fail' | 'unknown' | 'not_applicable';
  detail: Record<string, unknown>;
}

export interface LocalAdmin {
  name: string;
  sid?: string | null;
}

export interface WingetPackage {
  winget_id: string;
  name: string | null;
  version: string | null;
  available: string | null;
}

export interface Windows11Readiness {
  verdict: 'already' | 'ready' | 'check' | 'blocked' | 'unknown';
  tpm: 'ok' | 'fail' | 'check' | 'unknown';
  ram: 'ok' | 'fail' | 'check' | 'unknown';
  disk: 'ok' | 'fail' | 'check' | 'unknown';
  architecture: 'ok' | 'fail' | 'check' | 'unknown';
  secure_boot: 'ok' | 'fail' | 'check' | 'unknown';
  processor: 'ok' | 'fail' | 'check' | 'unknown';
}

export interface MachineDetail extends Machine {
  /** Null when the poste carries no date at all; absent from an older server. */
  hardware_age?: HardwareAge | null;
  /** Absent from an older server. */
  windows11?: Windows11Readiness | null;
  /** C5: the compliance checks, live, and the readings behind the new ones. */
  compliance?: ComplianceCheckResult[];
  firewall_domain?: boolean | null;
  firewall_private?: boolean | null;
  firewall_public?: boolean | null;
  local_admins?: LocalAdmin[] | null;
  winget_reported_at?: string | null;
  winget_packages?: WingetPackage[];
  /** The directory as a reader read it (plan-lecture-annuaire.md). */
  dir_distinguished_name?: string | null;
  dir_ou?: string | null;
  dir_location?: string | null;
  directory_reader?: boolean;
  directory_reader_since?: string | null;
  directory_mode?: 'off' | 'relay' | 'ldap';
  /** The window `usage_hours` covers on the fiche: the console's setting. */
  usage_days: number;
  /**
   * Hardware address of the adapter holding `ip_address`, canonicalised
   * server-side. null = never reported, and a poste without one cannot be woken:
   * the magic packet has nothing to name.
   */
  mac_address: string | null;
  /**
   * Mask reported for `ip_address` by the poste's own adapter — 16 for a machine
   * in 10.4.0.0/16. It is what the wake broadcasts to. null = never reported (an
   * agent older than the feature), and the server then falls back on its
   * configured default.
   */
  ip_prefix_length: number | null;
  rtp_enabled: boolean | null;
  av_enabled: boolean | null;
  signature_last_updated: string | null;
  signature_age_days: number | null;
  last_quick_scan: string | null;
  last_full_scan: string | null;
  /** Defender's AMRunningMode: Normal / Passive / SxS Passive Mode / EDR Block Mode. */
  running_mode: string | null;
  session_state: string | null;
  session_is_remote: boolean | null;
  wu_last_search: string | null;
  wu_last_install: string | null;
  /** Sorted critical-first by the server; empty when nothing is pending. */
  pending_updates: PendingUpdate[];
  /**
   * What the domain says about the poste, as its agent last read it: the
   * computer object's DN, the OU holding it, the object's location attribute.
   * All null on a workgroup poste or an older agent.
   */
  ad_distinguished_name: string | null;
  ad_ou: string | null;
  ad_ou_dn: string | null;
  ad_location: string | null;
  /** The open verification request, if any: the banner of the fiche. */
  open_check: {
    id: string;
    requested_by: string;
    assigned_to_id: string | null;
    assigned_to_name: string | null;
    /** false when the assignee no longer reaches the poste: « à prendre » again. */
    assignee_reachable?: boolean;
    instructions: string | null;
    instructions_code?: string | null;
    instructions_params?: Record<string, unknown> | null;
    created_at: string;
  } | null;
  machine_guid: string | null;
  smbios_uuid: string | null;
  tpm_ek_hash: string | null;
  /**
   * The kill-switch state. A revoked poste is cut off for good — even the
   * fleet-wide secret cannot re-enroll it — until an admin allows it back.
   */
  token_revoked: boolean;
  /** A re-enrollment held for approval: when, and from which address. */
  reenroll_requested_at: string | null;
  reenroll_requested_ip: string | null;
  first_seen: string;
  created_at: string;
  updated_at: string;

  // --- Inventory. Cardinality-one facts as fields, the rest as lists.
  hw_manufacturer: string | null;
  hw_serial: string | null;
  hw_chassis_type: string | null;
  hw_is_virtual: boolean;
  hw_hypervisor: string | null;
  mb_manufacturer: string | null;
  mb_model: string | null;
  mb_serial: string | null;
  bios_vendor: string | null;
  bios_version: string | null;
  bios_date: string | null;
  secure_boot: boolean | null;
  tpm_version: string | null;
  cpu_model: string | null;
  cpu_manufacturer: string | null;
  cpu_cores: number | null;
  cpu_threads: number | null;
  cpu_speed_mhz: number | null;
  cpu_count: number | null;
  ram_slots_total: number | null;
  ram_slots_used: number | null;
  os_architecture: string | null;
  os_install_date: string | null;
  last_boot_time: string | null;
  /**
   * When the inventory was taken — deliberately not `last_seen`. A poste seen a
   * minute ago whose inventory is three weeks old is an anomaly to show.
   */
  inventory_last_seen: string | null;
  memory_modules: MemoryModule[];
  disks: Disk[];
  volumes: Volume[];
  nics: Nic[];
  gpus: Gpu[];
  software: InstalledSoftware[];
  /**
   * True when the server stopped short of the poste's full software list: the
   * daily cap on software new to the catalogue was reached. The poste sends
   * the rest by itself on its next inventories. Absent from an older server.
   */
  software_truncated?: boolean;
  /**
   * The agent version this poste is measured against: the highest one on the
   * parc, or the one pinned server-side. null on an empty parc. What turns
   * "0.4.1" into "behind 0.5.0" (see utils/agentVersion).
   */
  agent_latest_version: string | null;
}

/** What a poste's age was read from: a person's entry on the asset, else an estimate. */
export type HardwareAgeSource = 'commissioning' | 'purchase' | 'bios' | 'os_install' | 'first_seen';

/**
 * The date a poste's age counts from — the one the « Matériel à renouveler »
 * filter reads. `estimated` when no one wrote a date on the asset: the
 * earliest day the poste is known to have existed at.
 */
export interface HardwareAge {
  reference_date: string;
  source: HardwareAgeSource;
  estimated: boolean;
}

export interface MachineList {
  items: Machine[];
  total: number;
  page: number;
  page_size: number;
  /** Same reference as on the fiche, once per page: the list flags the rows below it. */
  agent_latest_version: string | null;
  /** The window `usage_hours` was counted over, in days: the URL's, else the setting. */
  usage_days: number;
  /** The console's usage thresholds, for the list's own « Utilisation » filter. */
  usage_low_hours: number;
  usage_high_hours: number;
}

/** Sortable columns of the machine list, named after the API's own fields. */
export type MachineSortField =
  | 'hostname'
  | 'domain'
  | 'location'
  /** The console's placement, off the joined tables. */
  | 'building'
  | 'room'
  /** When the poste is next due for maintenance; excluded ones last. */
  | 'maintenance_due_at'
  | 'av_product_name'
  | 'wu_pending_count'
  | 'session_user_present'
  | 'last_seen'
  | 'hw_model'
  | 'ram_total_mb'
  /** Free space as a *percentage*: 40 Go left on a 4 To disk and on a 128 Go SSD
   * are not the same news. Derived server-side from two columns. */
  | 'disk_free_percent'
  /** Ordered as a version, not a string: "0.10.0" after "0.9.0". */
  | 'agent_version'
  /** Hours on over the usage window; postes enrolled inside it last. */
  | 'usage_hours'
  /** Compliance checks failed (C5); postes not evaluated last. */
  | 'compliance_failed';

export interface ListMachinesParams {
  /** Free search: hostname, UUID, IP, antivirus name — and MAC in any notation. */
  search?: string;
  domain?: string;
  /** Site, matched exactly (the dropdown feeds fleet values). */
  location?: string;
  /** The console's placement: one room, one building, or the postes nobody filed. */
  room_id?: string;
  building_id?: string;
  without_room?: boolean;
  /** true = agent and room disagree on the site; false = the rest. */
  location_mismatch?: boolean;
  /** true = a verification request is open; false = none. */
  check_open?: boolean;
  /** Where the poste stands on its maintenance cycle. */
  maintenance_state?: 'excluded' | 'overdue' | 'due_soon' | 'ok';
  /** Antivirus name, matched as a substring server-side. */
  antivirus?: string;
  /** OS version, matched as a substring server-side ("Windows 10" = every build). */
  os_version?: string;
  status?: MachineStatus;
  /** true = only postes on right now (heartbeat within the online window). */
  online?: boolean;
  wu_status?: WindowsUpdateFilter;
  /** Only machines whose scan(s) of `scan_type` predate `scan_older_than_days`. */
  scan_type?: ScanFilter;
  /** Age threshold for `scan_type`, in days; the server defaults to 7. */
  scan_older_than_days?: number;
  /** true = only machines with at least one active threat. */
  with_active_threats?: boolean;
  /** Hardware model, matched as a substring ("OptiPlex" gathers 7010 and 7020). */
  hw_model?: string;
  hw_manufacturer?: string;
  /** Processor model, matched as a substring ("i5-8" gathers a generation). */
  cpu_model?: string;
  /** Chassis kind as the agent normalises it: desktop, laptop, tablet… (exact). */
  hw_chassis_type?: string;
  /**
   * Memory bounds in whole GiB, inclusive — the *nominal* size (16 for a poste
   * Windows reports as 16 289 Mio), rounded up server-side.
   */
  ram_min_gb?: number;
  ram_max_gb?: number;
  /** Only machines whose system volume is below this percentage of free space. */
  disk_free_below?: number;
  /** Only machines carrying this catalogue entry — the software drill-down. */
  software_id?: number;
  /** Exact agent version, as the fleet listing names it. */
  agent_version?: string;
  /** true = only postes whose agent is below the reference — the ones a deployment missed. */
  agent_outdated?: boolean;
  /** The usage window in days (1–90); the console's setting when absent. */
  usage_days?: number;
  /**
   * Strictly fewer / strictly more hours on than this over the window. Both
   * combine (« entre 10 et 30 h »); the lower bound leaves out the postes
   * enrolled inside the window.
   */
  usage_hours_below?: number;
  usage_hours_above?: number;
  /**
   * Enrolment state: `pending` = a re-enrolment waits for approval, `revoked`
   * = the token was revoked. Ignored by a server older than the filter.
   */
  enrollment?: 'pending' | 'revoked';
  /** Hardware past the parc's renewal age (`hardware_aging_years`). */
  hardware_aging?: boolean;
  /** Postes with an open alert: a rule of the catalogue, or `any`. */
  alert?: string;
  /** The status of a poste's asset, or `none` for a poste without one. */
  asset_status?: string;
  /** Postes the inventory says cannot take Windows 11. */
  win11_blocked?: boolean;
  /** C5: failing / passing / unknown, one failed check, a winget update. */
  compliance?: string;
  compliance_check?: string;
  winget_outdated?: string;
  /** C6: postes carrying a program a licence covers. */
  license_id?: string;
  directory_status?: string;
  /** true: the retired postes left out (the dashboard's links). */
  in_parc?: boolean;
  /**
   * Comma-separated facets matched exactly rather than as a substring:
   * antivirus, os_version, hw_model, hw_manufacturer, cpu_model.
   */
  exact?: string;
  /** Server-side sort; omitted = freshest contact first. */
  sort_by?: MachineSortField;
  sort_desc?: boolean;
  page?: number;
  page_size?: number;
}

export async function listMachines(params: ListMachinesParams = {}): Promise<MachineList> {
  const { data } = await api.get<MachineList>('/machines', { params });
  return data;
}

/** A poste next to the open one in the list it was opened from. */
export interface MachineNeighbour {
  id: string;
  hostname: string | null;
  machine_uuid: string;
  /** Where it stands in the list: sent back when the walk reaches it. */
  cursor: string;
}

/** The open poste's place in a list: `GET /machines/{id}/neighbours`. */
export interface MachineNeighbours {
  previous: MachineNeighbour | null;
  next: MachineNeighbour | null;
  /** 0-based; null (and no neighbours) when the poste has left the list. */
  rank: number | null;
  total: number;
  /** Where this poste stands, to send back on a later visit. */
  cursor: string | null;
}

export type MachineNeighboursParams = ListMachinesParams & { cursor?: string };

/**
 * The postes before and after `id` in the list `params` describe — same
 * filters, sort and scope as `listMachines` — worked out by the server on the
 * list's own order (audit T31).
 */
export async function getMachineNeighbours(
  id: string,
  params: MachineNeighboursParams = {},
): Promise<MachineNeighbours> {
  const { data } = await api.get<MachineNeighbours>(`/machines/${id}/neighbours`, { params });
  return data;
}

/** One antivirus present in the fleet, with how many machines report it. */
export interface AntivirusProduct {
  name: string;
  count: number;
}

/**
 * Antivirus products found across the fleet, most widespread first. Feeds the
 * machine list's filter dropdown: which products are installed is fleet data, not
 * something the console can hardcode.
 */
export async function listAntivirusProducts(): Promise<AntivirusProduct[]> {
  const { data } = await api.get<AntivirusProduct[]>('/machines/antivirus-products');
  return data;
}

/** One OS version present in the fleet, with how many machines report it. */
export interface OsVersion {
  name: string;
  count: number;
}

/**
 * OS versions found across the fleet, most widespread first. Feeds the machine
 * list's OS filter dropdown, and the counts double as a migration progress bar
 * ("how many postes are still on Windows 10").
 */
export async function listOsVersions(): Promise<OsVersion[]> {
  const { data } = await api.get<OsVersion[]>('/machines/os-versions');
  return data;
}

/** One agent version present in the fleet, with how many postes run it. */
export interface AgentVersion {
  name: string;
  count: number;
  /** Below the reference — what makes the dropdown a deployment progress bar. */
  outdated: boolean;
}

export interface AgentVersions {
  /** The reference: the highest version on the parc, or the pinned one. */
  latest: string | null;
  /** Pinned in the server's configuration rather than derived from the fleet. */
  pinned: boolean;
  /** Newest first. */
  versions: AgentVersion[];
}

/**
 * Agent versions across the fleet, each flagged against the reference. Feeds
 * the agent filter, and the counts are the deployment's progress bar
 * ("combien restent sur 0.4.1").
 */
export async function listAgentVersions(): Promise<AgentVersions> {
  const { data } = await api.get<AgentVersions>('/machines/agent-versions');
  return data;
}

/** One distinct inventory value present in the fleet, with its count. */
export interface FleetValue {
  name: string;
  count: number;
}

/**
 * Hardware models present in the fleet, most widespread first. Feeds the model
 * filter, and the renewal plan is read off it top-down.
 */
export async function listModels(): Promise<FleetValue[]> {
  const { data } = await api.get<FleetValue[]>('/machines/models');
  return data;
}

/** Hardware manufacturers present in the fleet, most widespread first. */
export async function listManufacturers(): Promise<FleetValue[]> {
  const { data } = await api.get<FleetValue[]>('/machines/manufacturers');
  return data;
}

/** Processor models present in the fleet, most widespread first. */
export async function listProcessors(): Promise<FleetValue[]> {
  const { data } = await api.get<FleetValue[]>('/machines/processors');
  return data;
}

/** Chassis kinds present in the fleet (desktop, laptop…), most common first. */
export async function listChassisTypes(): Promise<FleetValue[]> {
  const { data } = await api.get<FleetValue[]>('/machines/chassis-types');
  return data;
}

/**
 * Sites the agents report, most populated first. Feeds the location filter;
 * postes whose agent names no site are not listed — they are reached by
 * clearing the filter.
 */
export async function listLocations(): Promise<FleetValue[]> {
  const { data } = await api.get<FleetValue[]>('/machines/locations');
  return data;
}

/** One column the fleet export can produce, as the server's catalogue lists it. */
export interface ExportColumn {
  key: string;
  label: string;
  /** identity / antivirus / windows_update / hardware — the picker's sections. */
  group: string;
  group_label: string;
  kind: string;
  /** Part of the set exported when the reader picks nothing. */
  default: boolean;
}

/**
 * The language of an export's words — headers, sheet, values — as the
 * console shows them; nothing in French, the server's default, so the
 * request stays the one an older console sent.
 */
function exportLanguage(): { lang?: string } {
  const lang = currentLocale();
  return lang === 'fr' ? {} : { lang };
}

/**
 * The export's column catalogue, in the order the picker shows it. Served
 * rather than hardcoded: the catalogue is what the export reads, and a picker
 * offering a column the server does not know would fail at the click. Its
 * labels are in the language shown.
 */
export async function listExportColumns(): Promise<ExportColumn[]> {
  const params = exportLanguage();
  const { data } = params.lang
    ? await api.get<ExportColumn[]>('/machines/export-columns', { params })
    : await api.get<ExportColumn[]>('/machines/export-columns');
  return data;
}

export type ExportFormat = 'xlsx' | 'csv';

export interface ExportOptions {
  format: ExportFormat;
  /** Catalogue keys, in the order the columns should appear; empty = defaults. */
  columns?: string[];
  /** IANA zone the timestamps are written in; omitted = UTC. */
  tz?: string;
}

/**
 * The filtered fleet as a spreadsheet — Excel or CSV, with chosen columns.
 *
 * Fetched as a blob and handed to the browser rather than linked to: the API
 * needs the Authorization header, which a plain `<a href>` would not carry.
 */
export async function exportMachines(
  params: ListMachinesParams,
  options: ExportOptions,
): Promise<Blob> {
  const query: Record<string, unknown> = { ...params };
  if (options.columns?.length) query.columns = options.columns.join(',');
  if (options.tz) query.tz = options.tz;
  Object.assign(query, exportLanguage());
  const { data } = await api.get<Blob>(`/machines/export.${options.format}`, {
    params: query,
    responseType: 'blob',
  });
  return data;
}

export async function getMachine(id: string): Promise<MachineDetail> {
  const { data } = await api.get<MachineDetail>(`/machines/${id}`);
  return data;
}

/** Hours on during one calendar day, in the reader's zone. */
export interface UsageDay {
  /** `YYYY-MM-DD`, a local calendar day. */
  date: string;
  hours: number;
}

/** One poste's hours on, day by day — the fiche's histogram. */
export interface MachineUsage {
  days: number;
  /** The zone the days were cut in: the one asked for, or UTC if it was unknown. */
  tz: string;
  total_hours: number;
  /** Oldest first, today last, one entry per day (zeros included). */
  daily: UsageDay[];
  first_seen: string;
  /** The first hour the server ever counted, parc-wide; null before any. */
  usage_since: string | null;
}

/**
 * Hours on per day over the last `days` days, cut in the browser's own zone —
 * the server keeps hourly counters precisely so a day can be the reader's.
 */
export async function getMachineUsage(id: string, days = 28): Promise<MachineUsage> {
  const tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
  const { data } = await api.get<MachineUsage>(`/machines/${id}/usage`, {
    params: { days, tz },
  });
  return data;
}

export async function revokeToken(id: string): Promise<void> {
  await api.post(`/machines/${id}/revoke-token`);
}

/**
 * Lift a revocation: the old token stays dead, the poste comes back on its
 * next enrollment attempt (its agent retries by itself, within its back-off).
 */
export async function allowReenroll(id: string): Promise<void> {
  await api.post(`/machines/${id}/allow-reenroll`);
}

/**
 * The administrator vouches for the poste's identity after a fingerprint
 * divergence (a hardware swap, a re-image): « Identité à confirmer » is lifted
 * without merging anything. Answers the updated fiche.
 */
export async function confirmIdentity(id: string): Promise<MachineDetail> {
  const { data } = await api.post<MachineDetail>(`/machines/${id}/confirm-identity`);
  return data;
}

export interface ApproveReenrollResponse {
  /** Postes whose re-enrolment was allowed. */
  approved: number;
  /** Postes with nothing to approve (no request pending, token not revoked). */
  skipped: number;
}

/** Allow the re-enrolment of several postes at once (the list's bulk action). */
export async function approveReenroll(ids: string[]): Promise<ApproveReenrollResponse> {
  const { data } = await api.post<ApproveReenrollResponse>('/machines/approve-reenroll', {
    machine_ids: ids,
  });
  return data;
}

/** What the bulk approval did, as a notification. */
export function approveReenrollNotification(res: ApproveReenrollResponse): {
  type: 'positive' | 'warning';
  message: string;
} {
  if (res.approved === 0) {
    return { type: 'warning', message: t('machines.reenroll.none') };
  }
  const done = t('machines.reenroll.done', { count: res.approved }, res.approved);
  return {
    type: 'positive',
    message:
      res.skipped > 0
        ? t('machines.reenroll.doneSkipped', { done, skipped: res.skipped }, res.skipped)
        : done,
  };
}

/** What makes a record a candidate duplicate, strongest evidence first. */
export type MatchReason = 'smbios_uuid' | 'tpm_ek_hash' | 'hostname';

export interface DuplicateCandidate extends Machine {
  /** When this record was first enrolled — what tells two records of the same
   * poste apart, since they share its hostname. */
  first_seen: string;
  match_reason: MatchReason;
}

/**
 * Candidate duplicates of a machine: other records that may be the same
 * physical poste, matched on its SMBIOS anchor, its TPM key, or — as a lead and
 * not as proof — its hostname. Sorted with the hardware evidence first.
 */
export async function getDuplicates(id: string): Promise<DuplicateCandidate[]> {
  const { data } = await api.get<DuplicateCandidate[]>(`/machines/${id}/duplicates`);
  return data;
}

/** What the server did about one machine when asked to wake it. */
export interface WakeResult {
  machine_id: string;
  hostname: string | null;
  ok: boolean;
  /**
   * The server's own sentence, in French: the destination the packet went to,
   * or why none could be found — the only thing that explains a poste that
   * did not come back. Worded in the reader's language from `detail_code`
   * and `detail_params` (`wakeDetailText`); absent from an older server.
   */
  detail: string;
  detail_code?: string | null;
  detail_params?: Record<string, unknown> | null;
}

export interface WakeResponse {
  results: WakeResult[];
  woken: number;
  failed: number;
  /**
   * The server handed the wake to a poste of the target's site to emit,
   * rather than emitting itself (WOL_RELAY_ENABLED). Nothing has left any
   * wire yet when this answer arrives; the notification says so. Optional so
   * an older server reads as the emitting one.
   */
  relayed?: boolean;
}

/**
 * Wake machines with a Wake-on-LAN magic packet emitted by the *server*.
 *
 * The one action in this console that does not go through the poste's agent,
 * and it could not: the machine is off. It therefore has no command to queue and
 * no result to wait for — the server emits, records the attempt in the machine's
 * command history, and answers here with what it did.
 *
 * Never partially fails as a request: a poste with no known MAC comes back as a
 * failed entry among the others, not as an HTTP error.
 */
export async function wakeMachines(ids: string[]): Promise<WakeResponse> {
  const { data } = await api.post<WakeResponse>('/machines/wake', { machine_ids: ids });
  return data;
}

/**
 * What a wake actually did, as a notification.
 *
 * Three outcomes rather than two, because "rien n'a été émis" and "tout est
 * parti" are not the same news, and neither is the mixed case an admin has to
 * act on. Nothing here promises a poste came back: Wake-on-LAN is
 * unacknowledged, and the console learns of a wake only when the agent reports.
 */
export function wakeNotification(res: WakeResponse): {
  type: 'positive' | 'warning' | 'negative';
  message: string;
} {
  if (res.woken === 0) {
    // One poste failing has a reason worth quoting; thirty have thirty, and the
    // detail of each is in its own line of the machine's command history.
    const only = res.failed === 1 ? res.results.find((r) => !r.ok) : undefined;
    return {
      type: 'negative',
      message: only
        ? t('machines.wake.failedOne', {
            detail: wakeDetailText(only.detail, only.detail_code, only.detail_params),
          })
        : t('machines.wake.failedAll', { count: res.failed }, res.failed),
    };
  }
  // In relay mode the packet has not left anywhere yet: a poste of the site
  // will emit it on its next contact with the server, and the sentence must
  // not claim more than that.
  const sent = t(
    res.relayed ? 'machines.wake.relayed' : 'machines.wake.sent',
    { count: res.woken },
    res.woken,
  );
  if (res.failed > 0) {
    const left = res.relayed ? 'machines.wake.leftRelayed' : 'machines.wake.leftDirect';
    return { type: 'warning', message: t(left, { sent, failed: res.failed }) };
  }
  return { type: 'positive', message: t('machines.wake.done', { sent }) };
}

/** Merge `sourceId` into `targetId` (kept); returns the updated target. */
export async function mergeMachines(targetId: string, sourceId: string): Promise<MachineDetail> {
  const { data } = await api.post<MachineDetail>(`/machines/${targetId}/merge`, {
    source_id: sourceId,
  });
  return data;
}
