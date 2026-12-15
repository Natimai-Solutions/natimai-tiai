<template>
  <q-page padding>
    <MachinesToolbar
      class="no-print"
      :loading="loading"
      :last-refreshed-at="stale ? null : lastRefreshedAt"
      @columns="columnsOpen = true"
      @export="exportOpen = true"
      @refresh="reload"
    />

    <LoadErrorBanner
      v-if="lastError && (!lastRefreshedAt || stale)"
      :error="lastError"
      :loading="loading"
      @retry="reload"
    />

    <!-- A wrapper: the bar is a fragment, and a class set on it would land nowhere. -->
    <div class="no-print">
      <MachinesFiltersBar
        :model-value="filters"
        :options="fleetOptions"
        :can-read-rooms="canReadRooms"
        :usage-thresholds="usageThresholds"
        :usage-window-days="usageWindowDays"
        :list-empty="listEmpty"
        @update:model-value="onFilters"
      />
    </div>

    <MachinesBulkBar
      class="no-print"
      :count="selected.length"
      :can-reenroll="canReenroll"
      :can-place="canPlace"
      :can-check="auth.can('check', 'write')"
      :action-groups="actionGroups"
      :can-deploy="canDeploy"
      :can-schedule="auth.can('schedule', 'write')"
      @place="placeOpen = true"
      @schedule="scheduleSelection"
      @ask="askOpen = true"
      @deploy="deployOpen = true"
      @reenroll="reenrollSelection"
      @run="runBulk"
    />

    <MachinesTable
      v-model:selected="selected"
      v-model:pagination="pagination"
      :rows="rows"
      :columns="visibleColumns"
      :loading="loading"
      :agent-latest="agentLatest"
      :usage-window-days="usageWindowDays"
      :detail-route="detailRoute"
      :selectable="selectable"
      :low-disk-percent="lowDiskPercent"
      :revoke-stale="revokeStale"
      @request="onRequest"
      @revoke="confirmRevoke"
    />

    <CheckRequestDialog
      v-model="askOpen"
      :check="null"
      :machine-ids="selected.map((m) => m.id)"
      :subtitle="t('machines.selection.count', { count: selected.length }, selected.length)"
      :save="askSelection"
    />

    <PackageDeployDialog v-model="deployOpen" :machine-ids="selected.map((m) => m.id)" />

    <MachinePlaceDialog
      v-model="placeOpen"
      :count="selected.length"
      :rooms="rooms"
      :save="placeSelection"
    />

    <!-- The filtered fleet, columns at the reader's choice. It reads
         `filterParams` live, so opening it after a filter change exports what
         the table shows. -->
    <MachineExportDialog
      v-model="exportOpen"
      :params="filterParams"
      :count="pagination.rowsNumber"
    />

    <MachineColumnsDialog
      v-model:open="columnsOpen"
      :columns="columnOrder"
      :labels="MACHINE_COLUMN_LABELS"
      :save="saveColumns"
    />
  </q-page>
</template>

<script setup lang="ts">
import LoadErrorBanner from 'src/components/LoadErrorBanner.vue';
import { computed, onMounted, ref, watch } from 'vue';
import { t } from 'src/i18n';
import { useRoute, useRouter, type RouteLocationRaw } from 'vue-router';
import CheckRequestDialog from 'src/components/check/CheckRequestDialog.vue';
import MachineColumnsDialog from 'src/components/machine/MachineColumnsDialog.vue';
import MachineExportDialog from 'src/components/machine/MachineExportDialog.vue';
import MachinePlaceDialog from 'src/components/machines-list/MachinePlaceDialog.vue';
import MachinesBulkBar from 'src/components/machines-list/MachinesBulkBar.vue';
import PackageDeployDialog from 'src/components/package/PackageDeployDialog.vue';
import MachinesFiltersBar from 'src/components/machines-list/MachinesFiltersBar.vue';
import MachinesTable from 'src/components/machines-list/MachinesTable.vue';
import MachinesToolbar from 'src/components/machines-list/MachinesToolbar.vue';
import { useAutoRefresh } from 'src/composables/useAutoRefresh';
import { useMachineBulkActions } from 'src/composables/useMachineBulkActions';
import { useMachineColumnLayout } from 'src/composables/useMachineColumnLayout';
import { useFleetThresholds } from 'src/composables/useFleetThresholds';
import { useMachineFleetOptions } from 'src/composables/useMachineFleetOptions';
import { resetMachineNavigation } from 'src/composables/useMachineNavigation';
import { commandActionGroups } from 'src/services/commands';
import { useQuasar } from 'quasar';
import { apiErrorMessage } from 'src/services/errors';
import {
  listMachines,
  revokeToken,
  type ListMachinesParams,
  type Machine,
} from 'src/services/machines';
import { liveDialog } from 'src/utils/liveDialog';
import { notify } from 'src/utils/notify';
import { useAuthStore } from 'src/stores/auth';
import { DEFAULT_PAGE_SIZE } from 'src/utils/machineQuery';
import {
  emptyMachineFilters,
  machineFiltersFromQuery,
  machineFiltersToParams,
  machineFiltersToQuery,
  type MachineFilters,
} from 'src/utils/machineListFilters';
import {
  MACHINE_COLUMN_LABELS,
  initialMachinePagination,
  machinePaginationFromQuery,
  machinePaginationToQuery,
  sortFieldOf,
} from 'src/utils/machineListTable';
import type { UsageThresholds } from 'src/utils/usageFilter';

/**
 * The machine list. The pieces live in `components/machines-list/` and the
 * translations in `utils/machineListFilters.ts` / `utils/machineListTable.ts`;
 * what stays here is the wiring between the URL, the server and those pieces.
 */

const router = useRouter();
const route = useRoute();
const auth = useAuthStore();

const rows = ref<Machine[]>([]);
const selected = ref<Machine[]>([]);
const loading = ref(false);
const filters = ref<MachineFilters>(emptyMachineFilters());
const pagination = ref(initialMachinePagination());

// What the last list response said about the parc: the agent reference the
// rows are flagged against, the usage window and the thresholds the usage
// presets are drawn from.
const agentLatest = ref<string | null>(null);
const usageWindowDays = ref(7);
const usageThresholds = ref<UsageThresholds | null>(null);

const {
  options: fleetOptions,
  rooms,
  manualMode,
  loadAll: loadFleetOptions,
  loadRooms,
} = useMachineFleetOptions({
  canReadRooms: () => auth.can('room', 'read'),
  canPlaceRooms: () => auth.can('room', 'write'),
});
const canReadRooms = computed(() => auth.can('room', 'read'));
const { lowDiskPercent } = useFleetThresholds();

const { columnOrder, visibleColumns, saveColumns } = useMachineColumnLayout(usageWindowDays);
const columnsOpen = ref(false);
const exportOpen = ref(false);

// Moving postes by hand: the permission, and a server not in a directory mode.
const canPlace = computed(() => auth.can('room', 'write') && manualMode.value);

// Installing software: picking a package, and the risky commands it is.
const deployOpen = ref(false);
const canDeploy = computed(
  () =>
    auth.can('package', 'read') &&
    auth.can('command', 'execute') &&
    auth.can('risky_command', 'execute'),
);

// bulkOnly: the two diagnostics stay on the detail page. Their value is reading
// one machine's output; fired on a selection they queue a report per poste that
// nobody will open. Filtered on the profile's permissions, so the menu never
// offers what the backend would refuse — and disappears for an account that
// may run nothing.
const actionGroups = computed(() =>
  commandActionGroups({ bulkOnly: true, permissions: auth.permissions }),
);
// C2: allowing re-enrolment, from the selection.
const canReenroll = computed(() => auth.can('machine', 'write'));

// « Annuaire : périmé »: revoking the token of a poste whose computer object
// is disabled or gone, one click from the filter (plan-lecture-annuaire.md
// §4.3). Never automatic: the server proposes, a person decides.
const $q = useQuasar();
const revokeStale = computed(
  () => filters.value.directoryStatus === 'stale' && auth.can('machine', 'write'),
);

function confirmRevoke(row: Machine): void {
  const host = row.hostname ?? row.machine_uuid;
  liveDialog($q, () => ({
    title: t('directory.revoke.title'),
    message: t('directory.revoke.confirm', { host }),
    cancel: { flat: true, noCaps: true, label: t('directory.revoke.cancel') },
    ok: { color: 'negative', noCaps: true, label: t('directory.revoke.action') },
    persistent: true,
  })).onOk(() => {
    void (async () => {
      try {
        await revokeToken(row.id);
        notify($q, () => ({ type: 'positive', message: t('directory.revoke.done', { host }) }));
        await reload();
      } catch (e) {
        notify($q, () => ({
          type: 'negative',
          message: apiErrorMessage(e, t('directory.revoke.failed')),
        }));
      }
    })();
  });
}

// Rows are ticked for a bulk action, and only for one: an account that may do
// nothing with a selection got checkboxes that did nothing but pause the
// auto-refresh (item 4).
const selectable = computed(
  () =>
    actionGroups.value.length > 0 ||
    canPlace.value ||
    auth.can('check', 'write') ||
    canDeploy.value ||
    canReenroll.value,
);

/** Read the filters, sort and page from the URL. */
function applyQuery() {
  const next = machineFiltersFromQuery(route.query);
  // The URL carries the search trimmed; the box keeps what is being typed
  // (« PC 0 », space included) as long as it means the same search.
  if (filters.value.search.trim() === next.search) next.search = filters.value.search;
  filters.value = next;
  pagination.value = machinePaginationFromQuery(route.query, pagination.value);
}

/** The whole list state as URL query params. Shared by the address bar and
 * the links into a fiche. */
function buildQuery(): Record<string, string> {
  return {
    ...machineFiltersToQuery(filters.value),
    ...machinePaginationToQuery(pagination.value),
  };
}

// The URL is the single source of truth for the list state: widgets and the
// table push into it, and the reload happens in the route watcher — so a link
// from the dashboard, a pasted URL, a widget change and a page turn all take
// the same path.
function pushQuery() {
  // A filter change starts a new search: page 1 of it, sort kept — and no
  // selection carried over from the previous one, whose postes may no longer
  // be shown (audit B05).
  pagination.value = { ...pagination.value, page: 1 };
  selected.value = [];
  void router.replace({ query: buildQuery() });
}

function onFilters(next: MachineFilters) {
  filters.value = next;
  pushQuery();
}

/** Every page/sort/page-size interaction of the server-side table lands here. */
function onRequest(evt: {
  pagination: { sortBy?: string | null; descending?: boolean; page?: number; rowsPerPage?: number };
}) {
  const p = evt.pagination;
  // Another page or order shows other postes: a selection made on the rows
  // left behind would act on postes out of sight (audit B05).
  selected.value = [];
  pagination.value = {
    sortBy: p.sortBy ?? null,
    descending: p.descending ?? true,
    page: p.page ?? 1,
    rowsPerPage: p.rowsPerPage ?? DEFAULT_PAGE_SIZE,
    rowsNumber: pagination.value.rowsNumber,
  };
  void router.replace({ query: buildQuery() });
}

watch(
  () => route.query,
  () => {
    const before = JSON.stringify(buildQuery());
    applyQuery();
    // Whatever changed the search — a widget, a page turn, but also the
    // drawer's « Postes » link or Back, which reach here without going through
    // pushQuery — the selection belongs to the previous one: kept, the next
    // bulk action would include postes no longer shown, and the auto-refresh
    // would stay paused on it (audit B05).
    if (JSON.stringify(buildQuery()) !== before) selected.value = [];
    void reload();
  },
);

/** Where a poste's name links to: its fiche, carrying the whole list query
 * plus the row's absolute rank in it (`i`). The detail page uses the query to
 * come back to this exact search, and the rank to walk to the previous/next
 * result of it. */
function detailRoute(row: Machine, rowIndex: number): RouteLocationRaw {
  const p = pagination.value;
  const i = (p.page - 1) * p.rowsPerPage + rowIndex;
  return {
    name: 'machine-detail',
    params: { id: row.id },
    query: { ...buildQuery(), i: String(i) },
  };
}

/** The current filters as API params, for the list and the export alike. */
const filterParams = computed<ListMachinesParams>(() => machineFiltersToParams(filters.value));

// Which fetch is the current one. A background refresh started 90 s ago and a
// page turn issued just now are both in flight at once, and whichever answers
// last would otherwise win — putting page 1's rows under a table that says page
// 2, and writing its own stale page number back over the user's.
let requestId = 0;

/** Fetch the current page of the current query. */
async function fetchMachines() {
  const id = ++requestId;
  const p = pagination.value;
  const params: ListMachinesParams = {
    ...filterParams.value,
    page: p.page,
    page_size: p.rowsPerPage,
  };
  const field = sortFieldOf(p);
  if (field) {
    params.sort_by = field;
    params.sort_desc = p.descending;
  }
  const data = await listMachines(params);
  // Superseded while we waited: these rows answer a question nobody is asking
  // any more, and the fetch that replaced us will write its own.
  if (id !== requestId) return;
  if (!data.items.length && data.total > 0 && p.page > 1) {
    // The page evaporated under us — the fleet shrank, or a filter came from a
    // URL pointing past the end. Fall back on the last page that still exists.
    pagination.value = {
      ...pagination.value,
      page: Math.ceil(data.total / p.rowsPerPage),
      rowsNumber: data.total,
    };
    void router.replace({ query: buildQuery() });
    return;
  }
  rows.value = data.items;
  agentLatest.value = data.agent_latest_version;
  usageWindowDays.value = data.usage_days;
  usageThresholds.value = { low: data.usage_low_hours, high: data.usage_high_hours };
  // Merged into the *current* pagination, never the snapshot taken above: the
  // user may have turned the page while this request was in the air, and
  // writing the snapshot back would silently undo it.
  pagination.value = { ...pagination.value, rowsNumber: data.total };
}

// The machine list follows the fleet like the dashboard does: agents report
// every minute, so a page left open shows postes coming online without a
// keypress. Paused while rows are selected — a bulk action being composed must
// not have its rows shuffled underneath it.
const { lastRefreshedAt, lastError, refreshNow } = useAutoRefresh(fetchMachines, {
  paused: () => selected.value.length > 0,
});

// The rows on screen no longer answer the query in the URL: a load the user
// asked for (a filter, a page, « Actualiser ») failed after an earlier one had
// succeeded (audit B04).
const stale = ref(false);

/** The user-visible load: spinner on, and the auto-refresh countdown restarts
 * so the next background tick lands a full period away. Unlike a background
 * refresh, its failure is said, and the rows of the previous query go: left
 * under the new filter's chips, they would be acted upon as if they matched. */
async function reload() {
  loading.value = true;
  try {
    await refreshNow();
  } finally {
    loading.value = false;
  }
  stale.value = lastError.value !== null && lastRefreshedAt.value !== null;
  if (stale.value) {
    rows.value = [];
    selected.value = [];
    pagination.value = { ...pagination.value, rowsNumber: 0 };
  }
}

// A later success, background or not, brings the table back in line.
watch(lastRefreshedAt, () => {
  if (lastError.value === null) stale.value = false;
});

// The server answered this query with no poste — not « still loading », not
// « could not load »: when the filters bar may say that a value matched
// exactly is not one of the parc's.
const listEmpty = computed(
  () =>
    !loading.value &&
    !stale.value &&
    lastRefreshedAt.value !== null &&
    lastError.value === null &&
    pagination.value.rowsNumber === 0,
);

/** C3: the selection, planned — the page Planifications opens its form on it. */
function scheduleSelection(): void {
  void router.push({
    name: 'schedules',
    query: { machines: selected.value.map((m) => m.id).join(',') },
  });
}

const { askOpen, placeOpen, askSelection, placeSelection, runBulk, reenrollSelection } =
  useMachineBulkActions({
    selected,
    reload,
    onPlaced: () => void loadRooms(),
  });

onMounted(() => {
  // Back on the list: the next fiche opened walks this list as it is now.
  resetMachineNavigation();
  applyQuery();
  void reload();
  loadFleetOptions();
});
</script>
