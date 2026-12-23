import { flushPromises, mount } from '@vue/test-utils';
import { createPinia, setActivePinia } from 'pinia';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('src/services/assets', async (importOriginal) => ({
  ...(await importOriginal<typeof import('src/services/assets')>()),
  listAssets: vi.fn(),
  updateAsset: vi.fn(),
}));

import { setLocale } from 'src/i18n';
import { listAssets, updateAsset, type Asset } from 'src/services/assets';
import { useAuthStore } from 'src/stores/auth';
import MachinePeripheralsCard from './MachinePeripheralsCard.vue';

function asset(overrides: Partial<Asset>): Asset {
  return {
    id: 'a-1',
    machine_id: null,
    kind: 'screen',
    display_name: 'DELL P2419H',
    name: 'DELL P2419H',
    manufacturer: 'Dell',
    model: 'DELL P2419H',
    serial_number: '7XK2Q93',
    status: 'in_service',
    host_machine_id: 'm-1',
    host_hostname: 'PC-1',
    ...overrides,
  } as Asset;
}

async function card(items: Asset[], permissions: string[] = ['asset:read', 'asset:write']) {
  vi.mocked(listAssets).mockResolvedValue({ items, total: items.length, page: 1, page_size: 200 });
  const auth = useAuthStore();
  auth.user = { permissions } as unknown as typeof auth.user;
  const wrapper = mount(MachinePeripheralsCard, {
    props: { machineId: 'm-1', hostname: 'PC-1' },
  });
  await flushPromises();
  return wrapper;
}

describe('MachinePeripheralsCard', () => {
  beforeEach(() => {
    setActivePinia(createPinia());
    vi.mocked(listAssets).mockReset();
    vi.mocked(updateAsset)
      .mockReset()
      .mockResolvedValue({} as Asset);
  });
  afterEach(() => setLocale('fr'));

  it('lists the poste’s peripherals with what tells them apart', async () => {
    const wrapper = await card([
      asset({
        condition: 'worn',
        manufacture_year: 2019,
        detected_at: '2026-12-20T10:00:00Z',
      }),
      asset({
        id: 'a-2',
        kind: 'dock',
        display_name: 'Station',
        manufacturer: null,
        model: null,
        serial_number: null,
        commissioning_date: '2022-09-01',
      }),
    ]);
    expect(listAssets).toHaveBeenCalledWith({ host_machine_id: 'm-1', page_size: 200 });
    const [screen, dock] = wrapper.findAll('[data-test="peripheral"]').map((r) => r.text());
    expect(screen).toContain('DELL P2419H');
    expect(screen).toContain('Écran');
    expect(screen).toContain('En service');
    expect(screen).toContain('Usé');
    expect(screen).toContain('Dell DELL P2419H · S/N 7XK2Q93 · fabriqué en 2019');
    expect(screen).toContain('Détecté par l’agent le 20/12/2026');
    expect(dock).toContain('Station d’accueil');
    expect(dock).toContain('en service depuis le 01/09/2022');
    expect(dock).not.toContain('Détecté');
  });

  it('says so when there is none, in the language shown', async () => {
    const wrapper = await card([]);
    expect(wrapper.text()).toContain('Aucun périphérique rattaché à ce poste.');
    setLocale('en');
    await flushPromises();
    expect(wrapper.text()).toContain('No peripheral attached to this computer.');
  });

  it('detaches after confirmation, and reloads', async () => {
    const onOk = vi.fn();
    const chain = { onOk, onDismiss: vi.fn(), update: vi.fn() };
    onOk.mockReturnValue(chain);
    chain.onDismiss.mockReturnValue(chain);
    const wrapper = await card([asset({})]);
    const dialog = vi.spyOn(wrapper.vm.$q, 'dialog').mockReturnValue(chain as never);
    await wrapper.find('button[aria-label="Détacher"]').trigger('click');
    expect(dialog.mock.calls[0]![0].message as string).toContain(
      'Détacher « DELL P2419H » de ce poste',
    );
    expect(updateAsset).not.toHaveBeenCalled();
    (onOk.mock.calls[0]![0] as () => void)();
    await flushPromises();
    expect(updateAsset).toHaveBeenCalledWith('a-1', { host_machine_id: null });
    expect(listAssets).toHaveBeenCalledTimes(2);
    dialog.mockRestore();
  });

  it('only reads without the right to write', async () => {
    const wrapper = await card([asset({})], ['asset:read']);
    expect(wrapper.text()).toContain('DELL P2419H');
    expect(wrapper.find('button[aria-label="Détacher"]').exists()).toBe(false);
    expect(wrapper.text()).not.toContain('Ajouter');
  });

  it('admits a list it could not read', async () => {
    vi.mocked(listAssets).mockRejectedValue(new Error('down'));
    const wrapper = mount(MachinePeripheralsCard, { props: { machineId: 'm-1' } });
    await flushPromises();
    expect(wrapper.find('[role="alert"]').exists()).toBe(true);
    expect(wrapper.text()).not.toContain('Aucun périphérique');
  });
});
