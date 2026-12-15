import { api } from 'boot/axios';

/** The verdicts on a poste (plan-lecture-annuaire.md). */
export const DIRECTORY_STATUSES = [
  'verified',
  'mismatch',
  'unknown',
  'stale',
  'contested',
] as const;
export type DirectoryStatus = (typeof DIRECTORY_STATUSES)[number];

export function isDirectoryStatus(value: string): value is DirectoryStatus {
  return (DIRECTORY_STATUSES as readonly string[]).includes(value);
}

export interface DirectoryReader {
  id: string;
  hostname: string | null;
  domain: string | null;
  since: string | null;
  last_seen: string;
}

export interface PendingMove {
  machine_id: string;
  hostname: string | null;
  from_room: string | null;
  to_room: string | null;
}

export interface DirectoryDomain {
  sid: string;
  name: string;
  netbios_name: string;
  last_read_at: string | null;
  last_reader: string | null;
  objects_read: number;
  disagreement_at: string | null;
  disagreement: { object_guid: string; sam: string }[];
  pending_count: number;
  pending_since: string | null;
  pending_moves: PendingMove[];
  readers: DirectoryReader[];
}

/** Mode ldap: where the server reads, and how its last attempt went. */
export interface LdapState {
  urls: string[];
  bind_dn: string;
  base_dn: string;
  ca_file: boolean;
  plaintext_allowed: boolean;
  last_attempt_at: string | null;
  last_success_at: string | null;
  objects_read: number | null;
  error: string | null;
}

export interface LdapTest {
  ok: boolean;
  code: string | null;
  domain: string | null;
  netbios_name: string | null;
}

export type DirectoryMode = 'off' | 'relay' | 'ldap';

export interface DirectoryState {
  mode: DirectoryMode;
  sync_minutes: number;
  stale_hours: number;
  confirm_moves: number;
  room_source: string;
  domains: DirectoryDomain[];
  readers_waiting: DirectoryReader[];
  domains_without_reader: string[];
  status_counts: Record<string, number>;
  /** The account is confined to some places: the parc's state is not shown. */
  restricted?: boolean;
  ldap?: LdapState | null;
  /** The wake relays: on, and whether unverified relays are left out. */
  wol_relay?: boolean;
  wol_relay_verified_only?: boolean;
}

/** The pending moves as they were shown: confirmed or discarded only while
 * they are still those. */
export type PendingRef = Pick<DirectoryDomain, 'pending_since' | 'pending_count'>;

export async function getDirectoryState(): Promise<DirectoryState> {
  const { data } = await api.get<DirectoryState>('/directory');
  return data;
}

/** « Tester la connexion » (mode ldap): reach a DC, bind, find the base. */
export async function testLdap(): Promise<LdapTest> {
  const { data } = await api.post<LdapTest>('/directory/test');
  return data;
}

export async function designateReader(machineId: string): Promise<DirectoryReader> {
  const { data } = await api.post<DirectoryReader>(`/directory/readers/${machineId}`);
  return data;
}

export async function revokeReader(machineId: string): Promise<void> {
  await api.delete(`/directory/readers/${machineId}`);
}

function pendingRef(seen: PendingRef) {
  return { pending_since: seen.pending_since, pending_count: seen.pending_count };
}

export async function confirmMoves(sid: string, seen: PendingRef): Promise<{ moved: number }> {
  const { data } = await api.post<{ moved: number }>(
    `/directory/domains/${encodeURIComponent(sid)}/confirm`,
    pendingRef(seen),
  );
  return data;
}

export async function discardMoves(sid: string, seen: PendingRef): Promise<void> {
  await api.post(`/directory/domains/${encodeURIComponent(sid)}/discard`, pendingRef(seen));
}

/** Forget a domain the server read (rebuilt under another SID). */
export async function forgetDomain(sid: string): Promise<void> {
  await api.delete(`/directory/domains/${encodeURIComponent(sid)}`);
}
