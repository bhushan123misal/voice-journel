import * as SecureStore from 'expo-secure-store';

/** The server address and token, in the iOS keychain (SPEC section 2.2). */
export type ServerSettings = { serverUrl: string; token: string };

// Readable after the first unlock, so an upload that starts while the phone is locked
// can still read the token (implementation plan, step 3.2).
const OPTIONS: SecureStore.SecureStoreOptions = {
  keychainAccessible: SecureStore.AFTER_FIRST_UNLOCK,
};
const URL_KEY = 'serverUrl';
const TOKEN_KEY = 'appToken';

export async function loadSettings(): Promise<ServerSettings | null> {
  const [serverUrl, token] = await Promise.all([
    SecureStore.getItemAsync(URL_KEY, OPTIONS),
    SecureStore.getItemAsync(TOKEN_KEY, OPTIONS),
  ]);
  return serverUrl && token ? { serverUrl, token } : null;
}

export async function saveSettings(settings: ServerSettings): Promise<void> {
  await SecureStore.setItemAsync(URL_KEY, settings.serverUrl, OPTIONS);
  await SecureStore.setItemAsync(TOKEN_KEY, settings.token, OPTIONS);
}
