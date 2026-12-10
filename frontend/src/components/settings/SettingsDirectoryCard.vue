<template>
  <!-- Reading the directory (plan-lecture-annuaire.md): the mode, the domains
       read and by whom, the readers, the moves waiting for a confirmation. -->
  <q-card flat bordered style="max-width: 640px" class="q-mb-md" data-test="directory-card">
    <q-card-section class="text-subtitle1">
      {{ t('directory.title') }}
      <div class="text-caption text-muted">{{ t('directory.caption') }}</div>
    </q-card-section>
    <q-separator />
    <q-card-section v-if="loadError" class="text-negative">
      {{ t('directory.loadFailed') }}
    </q-card-section>
    <q-card-section v-else-if="state?.restricted" class="text-muted">
      {{ t('directory.restricted') }}
    </q-card-section>
    <q-card-section v-else-if="state" class="q-gutter-sm">
      <div data-test="directory-mode">
        {{
          state.mode === 'off'
            ? t('directory.mode.off')
            : t(`directory.mode.${state.mode}`, {
                minutes: state.sync_minutes,
                hours: state.stale_hours,
              })
        }}
      </div>
      <!-- Mode ldap: where the server reads, how its last attempt went, and
           « Tester la connexion ». Never the password. -->
      <div v-if="state.mode === 'ldap' && state.ldap" class="text-caption" data-test="ldap">
        <div>{{ t('directory.ldap.servers', { urls: state.ldap.urls.join(', ') }) }}</div>
        <div>{{ t('directory.ldap.account', { dn: state.ldap.bind_dn }) }}</div>
        <div>{{ t('directory.ldap.base', { dn: state.ldap.base_dn }) }}</div>
        <div>{{ state.ldap.ca_file ? t('directory.ldap.ca') : t('directory.ldap.systemCa') }}</div>
        <div v-if="state.ldap.plaintext_allowed" class="text-warn">
          {{ t('directory.ldap.plaintext') }}
        </div>
        <div data-test="ldap-last">
          {{
            state.ldap.last_success_at
              ? t('directory.ldap.lastSuccess', {
                  date: formatDateTime(state.ldap.last_success_at),
                  count: state.ldap.objects_read ?? 0,
                })
              : t('directory.ldap.never')
          }}
        </div>
        <div v-if="state.ldap.error" class="text-negative" data-test="ldap-error">
          {{
            t('directory.ldap.lastError', {
              date: formatDateTime(state.ldap.last_attempt_at),
              reason: ldapReason(state.ldap.error),
            })
          }}
        </div>
        <q-btn
          v-if="canWrite"
          class="q-mt-sm"
          outline
          no-caps
          dense
          color="primary"
          icon="cable"
          :label="t('directory.ldap.test')"
          :loading="testing"
          data-test="ldap-test"
          @click="runTest"
        />
      </div>
      <div class="text-caption text-muted" data-test="relays">{{ relaysText }}</div>
      <template v-if="state.mode !== 'off'">
        <div class="text-caption">
          {{
            t('directory.counts', {
              verified: state.status_counts.verified ?? 0,
              mismatch: state.status_counts.mismatch ?? 0,
              unknown: state.status_counts.unknown ?? 0,
              stale: state.status_counts.stale ?? 0,
              contested: state.status_counts.contested ?? 0,
            })
          }}
          <router-link
            v-if="state.status_counts.mismatch"
            :to="{ name: 'machines', query: { directory_status: 'mismatch' } }"
            class="q-ml-sm"
          >
            {{ t('directory.status.mismatch') }}
          </router-link>
          <router-link
            v-if="state.status_counts.stale"
            :to="{ name: 'machines', query: { directory_status: 'stale' } }"
            class="q-ml-sm"
            data-test="stale-link"
          >
            {{ t('directory.staleLink') }}
          </router-link>
        </div>
        <div v-if="!state.domains.length" class="text-muted">{{ t('directory.noDomain') }}</div>
        <q-list bordered separator class="rounded-borders">
          <q-item v-for="d in state.domains" :key="d.sid" :data-test="`domain-${d.netbios_name}`">
            <q-item-section>
              <q-item-label class="text-weight-medium">
                {{ d.name }} <span class="text-muted">({{ d.netbios_name }})</span>
              </q-item-label>
              <q-item-label caption>
                {{
                  d.last_read_at
                    ? t('directory.domain.lastRead', {
                        date: formatDateTime(d.last_read_at),
                        reader: d.last_reader ?? '—',
                        count: d.objects_read,
                      })
                    : t('directory.domain.neverRead')
                }}
              </q-item-label>
              <q-item-label v-if="state.mode === 'relay'" caption>
                {{
                  d.readers.length
                    ? t('directory.domain.readers', { names: names(d.readers) })
                    : t('directory.domain.noReader')
                }}
              </q-item-label>
              <q-banner v-if="d.disagreement_at" dense rounded class="surface-red q-mt-sm">
                {{
                  t('directory.domain.disagreement', {
                    names: d.disagreement.map((o) => o.sam).join(', '),
                  })
                }}
              </q-banner>
              <div v-if="d.pending_count" class="q-mt-sm" data-test="pending">
                <q-banner dense rounded class="surface-orange">
                  {{
                    t('directory.domain.pending', {
                      count: d.pending_count,
                      limit: state.confirm_moves,
                    })
                  }}
                </q-banner>
                <ul class="q-my-xs text-caption">
                  <li v-for="m in d.pending_moves.slice(0, 10)" :key="m.machine_id">
                    {{
                      t('directory.domain.move', {
                        host: m.hostname ?? '—',
                        from: m.from_room ?? t('directory.domain.noRoom'),
                        to: m.to_room ?? t('directory.domain.noRoom'),
                      })
                    }}
                  </li>
                </ul>
                <div v-if="canWrite" class="row q-gutter-sm">
                  <q-btn
                    color="primary"
                    no-caps
                    dense
                    :label="t('directory.domain.confirm')"
                    :loading="busy"
                    @click="act(() => confirmMoves(d.sid, d))"
                  />
                  <q-btn
                    flat
                    no-caps
                    dense
                    :label="t('directory.domain.discard')"
                    :loading="busy"
                    @click="act(() => discardMoves(d.sid, d))"
                  />
                </div>
              </div>
            </q-item-section>
            <q-item-section v-if="canWrite" side top>
              <q-btn
                flat
                round
                dense
                icon="delete_outline"
                :aria-label="t('directory.domain.forget')"
                @click="forget(d)"
              >
                <q-tooltip>{{ t('directory.domain.forget') }}</q-tooltip>
              </q-btn>
            </q-item-section>
          </q-item>
        </q-list>
        <div v-if="state.mode === 'relay' && state.readers_waiting.length" class="text-caption">
          {{ t('directory.waiting', { names: names(state.readers_waiting) }) }}
        </div>
        <div
          v-if="state.mode === 'relay' && state.domains_without_reader.length"
          class="text-caption text-warn"
        >
          {{ t('directory.withoutReader', { names: state.domains_without_reader.join(', ') }) }}
        </div>
      </template>
    </q-card-section>
  </q-card>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
import { useQuasar } from 'quasar';
import { t } from 'src/i18n';
import {
  confirmMoves,
  discardMoves,
  forgetDomain,
  getDirectoryState,
  testLdap,
  type DirectoryDomain,
  type DirectoryReader,
  type DirectoryState,
} from 'src/services/directory';
import { apiErrorMessage } from 'src/services/errors';
import { useAuthStore } from 'src/stores/auth';
import { formatDateTime } from 'src/utils/format';
import { liveDialog } from 'src/utils/liveDialog';
import { notify } from 'src/utils/notify';

const $q = useQuasar();
const auth = useAuthStore();
const canWrite = computed(() => auth.can('settings', 'write'));
const state = ref<DirectoryState | null>(null);
const loadError = ref<unknown>(null);
const busy = ref(false);
const testing = ref(false);

/** The sentence of a failure code (mode ldap); the code itself for one this
 * console does not know. */
function ldapReason(code: string): string {
  const key = `directory.ldap.errors.${code.replace(/^directory\./, '')}`;
  const text = t(key);
  return text === key ? code : text;
}

/** What the wake relays rest on (plan-lecture-annuaire.md §4.2). */
const relaysText = computed(() => {
  const s = state.value;
  if (!s?.wol_relay) return t('directory.relays.off');
  if (s.mode === 'off') return t('directory.relays.declared');
  return s.wol_relay_verified_only
    ? t('directory.relays.verifiedOnly')
    : t('directory.relays.verified');
});

async function runTest(): Promise<void> {
  testing.value = true;
  try {
    const r = await testLdap();
    notify($q, () =>
      r.ok
        ? {
            type: 'positive',
            message: t('directory.ldap.testOk', {
              domain: r.domain ?? '—',
              netbios: r.netbios_name ?? '—',
            }),
          }
        : {
            type: 'negative',
            message: t('directory.ldap.testFailed', { reason: ldapReason(r.code ?? 'error') }),
          },
    );
  } catch (e) {
    notify($q, () => ({
      type: 'negative',
      message: apiErrorMessage(e, t('directory.domain.failed')),
    }));
  } finally {
    testing.value = false;
  }
}

function names(readers: DirectoryReader[]): string {
  return readers.map((r) => r.hostname ?? r.id).join(', ');
}

async function load(): Promise<void> {
  try {
    state.value = await getDirectoryState();
    loadError.value = null;
  } catch (e) {
    loadError.value = e;
  }
}

async function act(run: () => Promise<unknown>): Promise<void> {
  busy.value = true;
  try {
    await run();
    notify($q, () => ({ type: 'positive', message: t('directory.domain.done') }));
    await load();
  } catch (e) {
    notify($q, () => ({
      type: 'negative',
      message: apiErrorMessage(e, t('directory.domain.failed')),
    }));
  } finally {
    busy.value = false;
  }
}

function forget(domain: DirectoryDomain): void {
  liveDialog($q, () => ({
    title: t('directory.domain.forget'),
    message: t('directory.domain.forgetConfirm', { name: domain.name }),
    cancel: { flat: true, noCaps: true, label: t('directory.domain.cancel') },
    ok: { color: 'negative', noCaps: true, label: t('directory.domain.forget') },
    persistent: true,
  })).onOk(() => void act(() => forgetDomain(domain.sid)));
}

onMounted(load);
</script>
