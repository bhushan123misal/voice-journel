import { File } from 'expo-file-system';

import { makeClip } from '../queue/testing';
import { ApiError, audioSource, deleteNote, editNote, listNotes, testConnection, uploadClip }
  from './client';

const settings = { serverUrl: 'https://api.example.com', token: 't'.repeat(40) };

type Call = { url: string; init: RequestInit };
let calls: Call[] = [];

function answer(...responses: (Response | Error)[]) {
  calls = [];
  globalThis.fetch = jest.fn(async (url: string | URL | Request, init: RequestInit = {}) => {
    calls.push({ url: String(url), init });
    const next = responses.shift();
    if (!next || next instanceof Error) throw next ?? new Error('no more answers');
    return next;
  }) as typeof fetch;
}

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });

it('lists notes with the token and the cursor', async () => {
  answer(json(200, { notes: [], next_cursor: null }));
  await listNotes(settings, 'abc==');
  expect(calls[0]!.url).toBe('https://api.example.com/v1/notes?limit=50&cursor=abc%3D%3D');
  expect((calls[0]!.init.headers as Record<string, string>).Authorization)
    .toBe(`Bearer ${settings.token}`);
});

it('sends a correction as JSON with PATCH, and turns the server detail into the error', async () => {
  answer(json(409, { detail: 'Only a done note can be edited' }));
  await expect(editNote(settings, 'n1', 'Bench 45 kg')).rejects.toEqual(
    new ApiError(409, 'Only a done note can be edited'));
  expect(calls[0]!.init.method).toBe('PATCH');
  expect(calls[0]!.init.body).toBe(JSON.stringify({ text: 'Bench 45 kg' }));
});

it('a delete answers 204 with no body', async () => {
  answer(new Response(null, { status: 204 }));
  await expect(deleteNote(settings, 'n1')).resolves.toBeUndefined();
  expect(calls[0]!.init.method).toBe('DELETE');
});

it('testConnection checks the address first, then the token', async () => {
  answer(json(200, { status: 'ok' }), json(200, { notes: [] }));
  await expect(testConnection(settings)).resolves.toMatch(/accepts this token/);
  expect((calls[0]!.init.headers as Record<string, string>).Authorization).toBeUndefined();

  answer(json(200, { status: 'ok' }), json(401, { detail: 'Missing or wrong bearer token' }));
  await expect(testConnection(settings)).rejects.toThrow(/does not accept this token/);

  answer(new TypeError('Network request failed'));
  await expect(testConnection(settings)).rejects.toThrow(/Cannot reach the server/);
});

it('plays audio with the token in a header', () => {
  expect(audioSource(settings, 'n1')).toEqual({
    uri: 'https://api.example.com/v1/notes/n1/audio',
    headers: { Authorization: `Bearer ${settings.token}` },
  });
});

it('uploads a clip in the app\'s own session with the queue\'s abort signal', async () => {
  const upload = jest.spyOn(File.prototype, 'upload')
    .mockResolvedValue({ status: 201, body: '{}', headers: {} });
  const clip = makeClip();
  const controller = new AbortController();
  await expect(uploadClip(settings, clip, controller.signal)).resolves.toEqual({ status: 201, body: '{}' });
  expect(upload).toHaveBeenCalledWith('https://api.example.com/v1/notes', expect.objectContaining({
    httpMethod: 'POST', fieldName: 'audio', sessionType: 'foreground', signal: controller.signal,
    parameters: expect.objectContaining({ id: clip.id }),
  }));
  upload.mockRestore();
});
