/**
 * Cleans up what I type as the server address: "api.example.com/v1/" becomes
 * "https://api.example.com". Only HTTPS is accepted, because the token travels with
 * every request. (A regular expression, because React Native's URL class is partial.)
 */
export function normalizeServerUrl(input: string): { url: string } | { error: string } {
  let text = input.trim();
  if (!text) return { error: 'Enter the server address, such as https://api.example.com' };
  if (!/^[a-z][a-z0-9+.-]*:\/\//i.test(text)) text = `https://${text}`;
  const match = /^([a-z][a-z0-9+.-]*):\/\/([^/?#\s@]+)(\/[^?#\s]*)?$/i.exec(text);
  if (!match) return { error: 'That is not a web address.' };
  const [, scheme, host, rawPath = ''] = match;
  if (scheme!.toLowerCase() !== 'https') return { error: 'The address must start with https://' };
  if (!/^[a-z0-9.-]+(:\d{1,5})?$/i.test(host!)) return { error: 'The host name is not valid.' };
  const path = rawPath.replace(/\/+$/, '').replace(/\/v1$/, '');
  return { url: `https://${host!.toLowerCase()}${path}` };
}

export function checkToken(token: string): string | null {
  return token.trim().length >= 32 ? null : 'The token is at least 32 characters long.';
}
