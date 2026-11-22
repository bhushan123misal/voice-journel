import { useState } from 'react';
import { KeyboardAvoidingView, Platform, Pressable, ScrollView, StyleSheet, Text, TextInput,
  View } from 'react-native';

import { ApiError, testConnection } from '../api/client';
import { checkToken, normalizeServerUrl } from '../api/serverUrl';
import { useDiary } from '../DiaryContext';
import { formatDuration, localDate, localTime } from '../lib/time';
import { Banner, Button, Card, useColors } from '../ui/theme';
import { Selection } from './NotesScreen';

/** Settings (SPEC section 2.2): the server address and token, and the parked clips. */
export function SettingsScreen({ onOpen }: { onOpen: (selection: Selection) => void }) {
  const c = useColors();
  const diary = useDiary();
  const [url, setUrl] = useState(diary.settings?.serverUrl ?? '');
  const [token, setToken] = useState(diary.settings?.token ?? '');
  const [result, setResult] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState<'save' | 'test' | null>(null);

  const read = () => {
    const normalized = normalizeServerUrl(url);
    if ('error' in normalized) return { error: normalized.error };
    const tokenProblem = checkToken(token);
    if (tokenProblem) return { error: tokenProblem };
    return { settings: { serverUrl: normalized.url, token: token.trim() } };
  };

  const save = async () => {
    const parsed = read();
    if ('error' in parsed) return setResult({ ok: false, text: parsed.error ?? '' });
    setBusy('save');
    try {
      await diary.updateSettings(parsed.settings);
      setUrl(parsed.settings.serverUrl);
      setResult({ ok: true, text: 'Saved.' });
    } finally {
      setBusy(null);
    }
  };

  const test = async () => {
    const parsed = read();
    if ('error' in parsed) return setResult({ ok: false, text: parsed.error ?? '' });
    setBusy('test');
    try {
      setResult({ ok: true, text: await testConnection(parsed.settings) });
    } catch (error) {
      setResult({ ok: false, text: error instanceof ApiError ? error.message : 'The test failed.' });
    } finally {
      setBusy(null);
    }
  };

  const stuck = diary.clips.filter((clip) => clip.state === 'parked' || clip.state === 'missing');
  const inputStyle = [styles.input, { color: c.text, borderColor: c.border, backgroundColor: c.surface }];

  return (
    <KeyboardAvoidingView style={styles.fill} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
      <ScrollView contentContainerStyle={styles.content} keyboardShouldPersistTaps="handled">
        <Text style={[styles.heading, { color: c.text }]}>Server</Text>
        <Card>
          <Text style={[styles.label, { color: c.muted }]}>Address</Text>
          <TextInput value={url} onChangeText={setUrl} placeholder="https://api.example.com"
                     placeholderTextColor={c.muted} autoCapitalize="none" autoCorrect={false}
                     keyboardType="url" textContentType="URL" style={inputStyle} />
          <Text style={[styles.label, { color: c.muted }]}>Token</Text>
          <TextInput value={token} onChangeText={setToken} placeholder="APP_TOKEN from the server"
                     placeholderTextColor={c.muted} autoCapitalize="none" autoCorrect={false}
                     secureTextEntry textContentType="password" style={inputStyle} />
          {result ? (
            <Text style={{ color: result.ok ? c.accent : c.danger, marginBottom: 12 }}>{result.text}</Text>
          ) : null}
          <View style={styles.row}>
            <Button title="Test connection" onPress={() => void test()} busy={busy === 'test'} style={styles.grow} />
            <Button title="Save" onPress={() => void save()} kind="primary" busy={busy === 'save'} style={styles.grow} />
          </View>
        </Card>

        <Text style={[styles.heading, { color: c.text }]}>Clips that need me</Text>
        {stuck.length === 0 ? (
          <Text style={{ color: c.muted, marginBottom: 16 }}>None. Every clip was uploaded or is on its way.</Text>
        ) : stuck.map((clip) => (
          <Pressable key={clip.id} onPress={() => onOpen({ kind: 'clip', id: clip.id })}
                     accessibilityRole="button">
            <Card>
              <Text style={{ color: c.text, fontWeight: '600' }}>
                {localDate(new Date(clip.startedAt), clip.timeZone)} at {localTime(new Date(clip.startedAt), clip.timeZone)} · {formatDuration(clip.durationMs)}
              </Text>
              <Text style={{ color: c.muted }}>{clip.lastError ?? clip.state}</Text>
            </Card>
          </Pressable>
        ))}
        {diary.warning ? <Banner text={diary.warning} /> : null}
        <Text style={[styles.small, { color: c.muted }]}>
          The address and token are kept in the iOS keychain. Clips are uploaded one at a
          time, oldest first, and deleted from the phone only after the server has them.
        </Text>
      </ScrollView>
    </KeyboardAvoidingView>
  );
}

const styles = StyleSheet.create({
  fill: { flex: 1 },
  content: { padding: 16, paddingBottom: 40 },
  heading: { fontSize: 17, fontWeight: '700', marginBottom: 8, marginTop: 8 },
  label: { fontSize: 13, marginBottom: 6 },
  input: {
    borderWidth: StyleSheet.hairlineWidth, borderRadius: 10, paddingHorizontal: 12,
    paddingVertical: 10, fontSize: 16, marginBottom: 12,
  },
  row: { flexDirection: 'row', gap: 12 },
  grow: { flex: 1 },
  small: { fontSize: 13, lineHeight: 18 },
});
