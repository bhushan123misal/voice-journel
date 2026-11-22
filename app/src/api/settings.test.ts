import * as SecureStore from 'expo-secure-store';

import { loadSettings, saveSettings } from './settings';

jest.mock('expo-secure-store', () => {
  const items = new Map<string, string>();
  return {
    AFTER_FIRST_UNLOCK: 'AFTER_FIRST_UNLOCK',
    getItemAsync: jest.fn(async (key: string) => items.get(key) ?? null),
    setItemAsync: jest.fn(async (key: string, value: string) => { items.set(key, value); }),
  };
});

it('saves the address and token together, readable after the first unlock', async () => {
  const settings = { serverUrl: 'https://api.example.com', token: 'x'.repeat(40) };
  await saveSettings(settings);
  expect(SecureStore.setItemAsync).toHaveBeenCalledTimes(1);
  expect(SecureStore.setItemAsync).toHaveBeenCalledWith('server', JSON.stringify(settings),
    { keychainAccessible: 'AFTER_FIRST_UNLOCK' });
  await expect(loadSettings()).resolves.toEqual(settings);
});

it('a damaged entry reads as no settings', async () => {
  await SecureStore.setItemAsync('server', '{not json');
  await expect(loadSettings()).resolves.toBeNull();
});
