import { AudioSource, setAudioModeAsync, useAudioPlayer, useAudioPlayerStatus } from 'expo-audio';
import { useCallback, useEffect, useState } from 'react';
import { ActivityIndicator, Alert, KeyboardAvoidingView, Platform, ScrollView, StyleSheet,
  Text, TextInput, View } from 'react-native';

import { ApiError, audioSource, deleteNote, editNote, getNote, Note, retryNote }
  from '../api/client';
import { useDiary } from '../DiaryContext';
import { formatDuration, localDate, localTime } from '../lib/time';
import { clipFile } from '../queue/clipFiles';
import { Banner, Button, Card, useColors } from '../ui/theme';
import { Selection } from './NotesScreen';

function Player({ source }: { source: AudioSource }) {
  const c = useColors();
  // A recording can go on behind this screen. Leaving the recording mode would stop it.
  const { recording } = useDiary();
  const player = useAudioPlayer(source);
  const status = useAudioPlayerStatus(player);
  useEffect(() => {
    if (!recording) void setAudioModeAsync({ playsInSilentMode: true, allowsRecording: false });
  }, [recording]);
  const toggle = () => {
    if (status.playing) {
      player.pause();
    } else {
      if (status.duration > 0 && status.currentTime >= status.duration - 0.1) void player.seekTo(0);
      player.play();
    }
  };
  return (
    <View style={styles.player}>
      <Button title={status.playing ? 'Pause' : 'Play'} onPress={toggle} kind="primary"
              disabled={!status.isLoaded || recording} style={styles.playButton} />
      <Text style={{ color: c.muted, fontVariant: ['tabular-nums'] }}>
        {recording ? 'Stop recording to play.'
          : `${formatDuration(status.currentTime * 1000)} / ${formatDuration(status.duration * 1000)}`}
      </Text>
    </View>
  );
}

/** Note detail (implementation plan, step 4.2): play, correct, delete, retry. */
export function NoteDetailScreen({ selection, onClose }: { selection: Selection; onClose: () => void }) {
  return selection.kind === 'note'
    ? <ServerNote id={selection.id} onClose={onClose} />
    : <PhoneClip id={selection.id} onClose={onClose} />;
}

function Header({ when, timeZone, durationMs, status }: {
  when: string; timeZone: string; durationMs: number; status: string;
}) {
  const c = useColors();
  const instant = new Date(when);
  return (
    <View style={styles.header}>
      <Text style={[styles.title, { color: c.text }]}>
        {localDate(instant, timeZone)} at {localTime(instant, timeZone)}
      </Text>
      <Text style={{ color: c.muted }}>{timeZone} · {formatDuration(durationMs)} · {status}</Text>
    </View>
  );
}

function ServerNote({ id, onClose }: { id: string; onClose: () => void }) {
  const c = useColors();
  const diary = useDiary();
  const settings = diary.settings;
  const [note, setNote] = useState<Note | null>(null);
  const [draft, setDraft] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!settings) return;
    try {
      const fresh = await getNote(settings, id);
      setNote(fresh);
      setDraft(fresh.text ?? '');
      setError(null);
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Could not load the note.');
    }
  }, [settings, id]);

  useEffect(() => {
    const timer = setTimeout(() => void load(), 0);
    return () => clearTimeout(timer);
  }, [load]);

  useEffect(() => {
    if (!note || (note.status !== 'pending' && note.status !== 'transcribing')) return;
    const timer = setInterval(() => void load(), 4_000);
    return () => clearInterval(timer);
  }, [note, load]);

  if (!settings) return <Banner text="Set the server in Settings first." />;
  if (!note) return error ? <Banner text={error} /> : <ActivityIndicator style={styles.loading} />;

  const run = async (label: string, action: () => Promise<void>) => {
    setBusy(label);
    try {
      await action();
      setError(null);
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : `Could not ${label}.`);
    } finally {
      setBusy(null);
    }
  };

  const save = () => run('save', async () => {
    const text = draft.trim();
    if (!text) throw new ApiError(422, 'A correction needs some text.');
    const saved = await editNote(settings, id, text);
    setNote(saved);
    setDraft(saved.text ?? '');
    diary.bump();
  });

  const remove = () => Alert.alert('Delete this note?',
    'The text, the audio and the search entry are removed from the server. This cannot be undone.', [
      { text: 'Cancel', style: 'cancel' },
      { text: 'Delete', style: 'destructive', onPress: () => void run('delete', async () => {
        await deleteNote(settings, id);
        diary.bump();
        onClose();
      }) },
    ]);

  const retry = () => run('retry', async () => {
    setNote(await retryNote(settings, id));
    diary.bump();
  });

  const statusText = note.status === 'done' ? (note.edited ? 'corrected' : 'transcribed')
    : note.status === 'failed' ? 'failed' : 'transcribing…';

  return (
    <KeyboardAvoidingView style={styles.fill} behavior={Platform.OS === 'ios' ? 'padding' : undefined}>
      <ScrollView contentContainerStyle={styles.content} keyboardShouldPersistTaps="handled">
        <Header when={note.recorded_at} timeZone={note.timezone} durationMs={note.duration_ms}
                status={statusText} />
        {error ? <Banner text={error} /> : null}
        <Card><Player source={audioSource(settings, id)} /></Card>
        {note.status === 'done' ? (
          <Card>
            <TextInput
              value={draft}
              onChangeText={setDraft}
              multiline
              accessibilityLabel="Transcript"
              placeholder="(no speech)"
              placeholderTextColor={c.muted}
              style={[styles.input, { color: c.text }]}
            />
            <Button title="Save correction" onPress={() => void save()} kind="primary"
                    busy={busy === 'save'} disabled={draft.trim() === (note.text ?? '').trim()} />
          </Card>
        ) : note.status === 'failed' ? (
          <Card>
            <Text style={{ color: c.text, marginBottom: 12 }}>{note.last_error ?? 'Transcription failed.'}</Text>
            <Button title="Try transcribing again" onPress={() => void retry()} kind="primary"
                    busy={busy === 'retry'} />
          </Card>
        ) : (
          <Card><Text style={{ color: c.muted }}>The server is transcribing this note.</Text></Card>
        )}
        <Button title="Delete note" onPress={remove} kind="danger" busy={busy === 'delete'} />
      </ScrollView>
    </KeyboardAvoidingView>
  );
}

function PhoneClip({ id, onClose }: { id: string; onClose: () => void }) {
  const c = useColors();
  const diary = useDiary();
  const clip = diary.clips.find((item) => item.id === id);
  if (!clip) {
    return <View style={styles.content}><Banner text="This clip has reached the server." />
      <Button title="Back to the list" onPress={onClose} /></View>;
  }
  const file = clipFile(clip.file);
  const discard = () => Alert.alert('Discard this clip?', 'It is deleted from the phone and never uploaded.', [
    { text: 'Cancel', style: 'cancel' },
    { text: 'Discard', style: 'destructive', onPress: () => void diary.queue?.discard(id).then(onClose) },
  ]);
  const stuck = clip.state === 'parked' || clip.state === 'missing';
  return (
    <ScrollView contentContainerStyle={styles.content}>
      <Header when={clip.startedAt} timeZone={clip.timeZone} durationMs={clip.durationMs}
              status={clip.state === 'parked' ? 'refused by the server' : clip.state === 'missing'
                ? 'file missing' : 'on the phone, not uploaded yet'} />
      {clip.lastError ? <Banner text={clip.lastError} /> : null}
      {file.exists && clip.state !== 'recording'
        ? <Card><Player source={{ uri: file.uri }} /></Card> : null}
      <Card>
        <Text style={{ color: c.muted, marginBottom: 12 }}>
          {stuck ? 'You can send it again or throw it away.'
                 : `It uploads by itself. Tries so far: ${clip.attempts}.`}
        </Text>
        {stuck && clip.state === 'parked' ? (
          <Button title="Send again" kind="primary" onPress={() => void diary.queue?.retryParked(id)} />
        ) : null}
        {!stuck ? <Button title="Try now" kind="primary" onPress={() => void diary.queue?.wakeUp()} /> : null}
      </Card>
      {stuck ? <Button title="Discard clip" kind="danger" onPress={discard} /> : null}
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  fill: { flex: 1 },
  content: { padding: 16, paddingBottom: 40 },
  loading: { marginTop: 40 },
  header: { marginBottom: 16 },
  title: { fontSize: 20, fontWeight: '700', marginBottom: 4 },
  player: { flexDirection: 'row', alignItems: 'center', gap: 16 },
  playButton: { minWidth: 96 },
  input: { fontSize: 17, minHeight: 120, textAlignVertical: 'top', marginBottom: 12 },
});
