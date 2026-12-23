<template>
  <div class="col-12 col-md-6">
    <q-card flat bordered class="full-height">
      <q-card-section class="row items-start no-wrap">
        <div class="col">
          <div class="text-subtitle1">{{ t('assets.peripherals.title') }}</div>
          <div class="text-caption text-muted">{{ t('assets.peripherals.caption') }}</div>
        </div>
        <q-btn-dropdown
          v-if="canWrite && loaded"
          flat
          dense
          no-caps
          size="sm"
          color="primary"
          icon="add"
          :label="t('assets.peripherals.add')"
        >
          <q-list dense>
            <q-item v-close-popup clickable @click="create">
              <q-item-section>{{ t('assets.peripherals.addNew') }}</q-item-section>
            </q-item>
            <q-item v-close-popup clickable @click="openPicker">
              <q-item-section>{{ t('assets.peripherals.addExisting') }}</q-item-section>
            </q-item>
          </q-list>
        </q-btn-dropdown>
      </q-card-section>
      <q-separator />

      <q-card-section v-if="failed" class="q-pa-sm">
        <CardLoadError :what="t('assets.peripherals.what')" :loading="loading" @retry="load" />
      </q-card-section>
      <q-card-section v-else-if="loaded && !items.length" class="text-caption text-muted">
        {{ t('assets.peripherals.none') }}
      </q-card-section>
      <q-list v-else dense separator>
        <q-item v-for="p in items" :key="p.id" data-test="peripheral">
          <q-item-section>
            <q-item-label>
              {{ p.display_name ?? '—' }}
              <q-badge outline color="blue-grey" class="q-ml-xs">
                {{ assetKindLabel(p.kind) }}
              </q-badge>
              <q-badge :color="assetStatusColor(p.status)" class="q-ml-xs">
                {{ assetStatusLabel(p.status) }}
              </q-badge>
              <q-badge v-if="p.condition" :color="assetConditionColor(p.condition)" class="q-ml-xs">
                {{ assetConditionLabel(p.condition) }}
              </q-badge>
            </q-item-label>
            <q-item-label v-if="details(p)" caption>{{ details(p) }}</q-item-label>
            <q-item-label v-if="p.detected_at" caption>
              {{ t('assets.peripherals.detected', { date: formatInstantDate(p.detected_at) }) }}
            </q-item-label>
          </q-item-section>
          <q-item-section v-if="canWrite" side>
            <div class="row no-wrap">
              <q-btn
                flat
                dense
                round
                size="sm"
                icon="edit"
                :aria-label="t('assets.peripherals.edit')"
                @click="edit(p)"
              >
                <q-tooltip>{{ t('assets.peripherals.edit') }}</q-tooltip>
              </q-btn>
              <q-btn
                flat
                dense
                round
                size="sm"
                icon="link_off"
                :aria-label="t('assets.peripherals.detach')"
                @click="detach(p)"
              >
                <q-tooltip>{{ t('assets.peripherals.detach') }}</q-tooltip>
              </q-btn>
            </div>
          </q-item-section>
        </q-item>
      </q-list>
    </q-card>

    <AssetEditDialog
      v-model="editing"
      :asset="edited"
      :host-machine-id="machineId"
      :host-name="hostname"
      :subtitle="hostname ?? undefined"
      @saved="() => void load()"
    />

    <q-dialog v-model="picking">
      <q-card style="width: 520px; max-width: 95vw">
        <q-card-section class="text-h6">{{ t('assets.peripherals.pickTitle') }}</q-card-section>
        <q-card-section>
          <q-select
            v-model="picked"
            :options="candidates"
            option-value="id"
            :option-label="candidateLabel"
            use-input
            input-debounce="300"
            clearable
            outlined
            dense
            autofocus
            :label="t('assets.peripherals.pickLabel')"
            :hint="t('assets.peripherals.pickHint')"
            @filter="search"
          >
            <template #no-option>
              <q-item>
                <q-item-section class="text-muted">
                  {{ t('assets.peripherals.pickNone') }}
                </q-item-section>
              </q-item>
            </template>
          </q-select>
        </q-card-section>
        <q-card-actions align="right">
          <q-btn v-close-popup flat no-caps :label="t('assets.form.cancel')" />
          <q-btn
            unelevated
            no-caps
            color="primary"
            :label="t('assets.peripherals.attach')"
            :disable="!picked"
            :loading="attaching"
            @click="attach"
          />
        </q-card-actions>
      </q-card>
    </q-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { useQuasar } from 'quasar';
import CardLoadError from 'src/components/CardLoadError.vue';
import AssetEditDialog from 'src/components/asset/AssetEditDialog.vue';
import { t } from 'src/i18n';
import {
  assetConditionColor,
  assetConditionLabel,
  assetKindLabel,
  assetStatusColor,
  assetStatusLabel,
  listAssets,
  updateAsset,
  type Asset,
} from 'src/services/assets';
import { apiErrorMessage } from 'src/services/errors';
import { useAuthStore } from 'src/stores/auth';
import { formatDate, formatInstantDate } from 'src/utils/format';
import { liveDialog } from 'src/utils/liveDialog';
import { notify } from 'src/utils/notify';

/**
 * The equipment plugged into a poste: screens, a dock, a webcam. Each is an
 * asset of its own (page Matériels) attached here, so it keeps its label, its
 * warranty and its history when it moves to another poste. The screens an
 * agent sees connected attach themselves; the rest is attached by hand.
 */
const props = defineProps<{ machineId: string; hostname?: string | null }>();

const $q = useQuasar();
const auth = useAuthStore();
const canWrite = computed(() => auth.can('asset', 'write'));
const items = ref<Asset[]>([]);
const loaded = ref(false);
const loading = ref(false);
const failed = ref(false);

const editing = ref(false);
const edited = ref<Asset | null>(null);

const picking = ref(false);
const picked = ref<Asset | null>(null);
const candidates = ref<Asset[]>([]);
const attaching = ref(false);

/** Make, model, serial and age on one line: what tells two screens apart. */
function details(p: Asset): string {
  const hardware = [p.manufacturer, p.model].filter(Boolean).join(' ');
  return [
    hardware !== p.display_name ? hardware : '',
    p.serial_number ? t('assets.peripherals.serial', { serial: p.serial_number }) : '',
    p.commissioning_date
      ? t('assets.peripherals.since', { date: formatDate(p.commissioning_date) })
      : p.manufacture_year
        ? t('assets.peripherals.year', { year: p.manufacture_year })
        : '',
  ]
    .filter(Boolean)
    .join(' · ');
}

function candidateLabel(a: Asset): string {
  return [a.display_name, assetKindLabel(a.kind), a.serial_number ?? a.inventory_number]
    .filter(Boolean)
    .join(' — ');
}

async function load(): Promise<void> {
  loading.value = true;
  try {
    items.value = (await listAssets({ host_machine_id: props.machineId, page_size: 200 })).items;
    failed.value = false;
    loaded.value = true;
  } catch {
    failed.value = true;
  } finally {
    loading.value = false;
  }
}

function create(): void {
  edited.value = null;
  editing.value = true;
}

function edit(p: Asset): void {
  edited.value = p;
  editing.value = true;
}

function failedNotice(e: unknown): void {
  notify($q, () => ({
    type: 'negative',
    message: apiErrorMessage(e, t('assets.peripherals.failed')),
  }));
}

function detach(p: Asset): void {
  liveDialog($q, () => ({
    message: t('assets.peripherals.detachConfirm', { name: p.display_name ?? '' }),
    cancel: { flat: true, noCaps: true, label: t('assets.form.cancel') },
    ok: { color: 'primary', noCaps: true, label: t('assets.peripherals.detach') },
  })).onOk(() => {
    void (async () => {
      try {
        await updateAsset(p.id, { host_machine_id: null });
        notify($q, () => ({ type: 'positive', message: t('assets.peripherals.detached') }));
        await load();
      } catch (e) {
        failedNotice(e);
      }
    })();
  });
}

function openPicker(): void {
  picked.value = null;
  candidates.value = [];
  picking.value = true;
}

/** The equipment plugged into no poste, by what was typed. */
function search(text: string, update: (fn: () => void) => void): void {
  void (async () => {
    let found: Asset[] = [];
    try {
      const params = { with_machine: false, attached: false, page_size: 50 };
      const needle = text.trim();
      found = (await listAssets(needle ? { ...params, search: needle } : params)).items;
    } catch {
      found = [];
    }
    update(() => {
      candidates.value = found;
    });
  })();
}

async function attach(): Promise<void> {
  if (!picked.value) return;
  attaching.value = true;
  try {
    await updateAsset(picked.value.id, { host_machine_id: props.machineId });
    notify($q, () => ({ type: 'positive', message: t('assets.peripherals.attached') }));
    picking.value = false;
    await load();
  } catch (e) {
    failedNotice(e);
  } finally {
    attaching.value = false;
  }
}

watch(
  () => props.machineId,
  () => void load(),
  { immediate: true },
);
</script>
