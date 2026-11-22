import * as SecureStore from 'expo-secure-store';

/** The server address and token, in the iOS keychain (SPEC section 2.2). */
export type ServerSettings = { serverUrl: string; token: string };

// Readable after the first unlock, so an upload that starts while the phone is locked
// can still read the token (implementation plan, step 3.2).
const OPTIONS: SecureStore.SecureStoreOptions = {
  keychainAccessible: SecureStore.AFTER_FIRST_UNLOCK,
};
// One entry, so the address and the token are always saved together.
const KEY = 'server';

export async function loadSettings(): Promise<ServerSettings | null> {
  const saved = await SecureStore.getItemAsync(KEY, OPTIONS);
  if (!saved) return null;
  try {
    const parsed = JSON.parse(saved) as Partial<ServerSettings>;
    return typeof parsed.serverUrl === 'string' && typeof parsed.token === 'string'
      ? { serverUrl: parsed.serverUrl, token: parsed.token } : null;
  } catch {
    return null;
  }
}

export async function saveSettings(settings: ServerSettings): Promise<void> {
  await SecureStore.setItemAsync(KEY, JSON.stringify(settings), OPTIONS);
}
