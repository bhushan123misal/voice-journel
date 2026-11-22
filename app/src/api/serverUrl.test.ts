import { checkToken, normalizeServerUrl } from './serverUrl';

it.each([
  ['api.example.com', 'https://api.example.com'],
  ['https://api.example.com/', 'https://api.example.com'],
  ['https://API.example.com/v1/', 'https://api.example.com'],
  ['  https://api.example.com:8443/v1 ', 'https://api.example.com:8443'],
])('cleans up %s', (input, url) => {
  expect(normalizeServerUrl(input)).toEqual({ url });
});

it.each(['', 'http://api.example.com', 'ftp://x', 'https://user@evil.com', 'https://a b.com',
         'https://example.com/?q=1'])('refuses %p', (input) => {
  expect(normalizeServerUrl(input)).toHaveProperty('error');
});

it('wants a long token', () => {
  expect(checkToken('short')).toMatch(/32/);
  expect(checkToken('x'.repeat(64))).toBeNull();
});
