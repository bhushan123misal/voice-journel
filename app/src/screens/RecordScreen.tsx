import { useEffect, useState } from 'react';
import { Pressable, StyleSheet, Text, View } from 'react-native';

import { useDiary } from '../DiaryContext';
import { formatDuration } from '../lib/time';
import { Phase, useRecorder } from '../recording/useRecorder';
import { Banner, useColors } from '../ui/theme';

const LABELS: Record<Phase, string> = {
  idle: 'Hold to record',
  starting: 'Starting…',
  holding: 'Recording. Let go to stop',
  tapped: 'Tap again to keep recording hands-free',
  locked: 'Recording hands-free. Tap to stop',
  stopping: 'Saving…',
};

/**
 * The Record screen (SPEC sections 2.1 and 2.2). It stays mounted while other tabs are
 * shown, so a recording goes on. `startPending` is set when the quick trigger opens the
 * app, which starts a hands-free recording (step 3.7); `onStartHandled` clears it.
 */
export function RecordScreen({ startPending, onStartHandled }: {
  startPending: boolean;
  onStartHandled: () => void;
}) {
  const c = useColors();
  const diary = useDiary();
  const [message, setMessage] = useState<string | null>(null);
  const recorder = useRecorder({
    started: async (clip) => {
      setMessage(null);
      await diary.recordingStarted(clip);
    },
    finished: async (id, durationMs, note, uri) => {
      await diary.recordingFinished(id, durationMs, uri);
      setMessage(note ?? `Saved ${formatDuration(durationMs)}.`);
    },
    discarded: async (id, file, uri) => {
      await diary.recordingDiscarded(id, file, uri);
      setMessage('Too short to keep. Hold the button while you speak.');
    },
  });

  // Each request is used once, even if a clip is already being recorded.
  useEffect(() => {
    if (!startPending || !diary.ready) return;
    onStartHandled();
    if (recorder.phase === 'idle') void recorder.startLocked();
  }, [startPending, diary.ready, onStartHandled, recorder]);

  const waiting = diary.clips.filter((clip) => clip.state === 'queued').length;
  const parked = diary.clips.filter((clip) => clip.state === 'parked' || clip.state === 'missing').length;
  const active = recorder.phase !== 'idle' && recorder.phase !== 'stopping';
  const locked = recorder.phase === 'locked';

  return (
    <View style={styles.screen}>
      {diary.warning ? <Banner text={diary.warning} /> : null}
      {recorder.error ? <Banner text={recorder.error} /> : null}
      <View style={styles.center}>
        <Text style={[styles.timer, { color: active ? c.record : c.muted }]}
              accessibilityLiveRegion="polite">
          {formatDuration(recorder.elapsedMs)}
        </Text>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={LABELS[recorder.phase]}
          onPressIn={recorder.onPressIn}
          onPressOut={recorder.onPressOut}
          disabled={!diary.ready || recorder.phase === 'stopping'}
          style={[styles.button, {
            backgroundColor: active ? c.record : c.surface,
            borderColor: c.record,
            transform: [{ scale: recorder.phase === 'holding' ? 1.08 : 1 }],
          }]}>
          <View style={[styles.dot, locked ? styles.square : null,
                        { backgroundColor: active ? '#ffffff' : c.record }]} />
        </Pressable>
        {/* iOS may mute haptics while the microphone is on, so every change is also shown. */}
        <Text style={[styles.label, { color: c.text }]}>{LABELS[recorder.phase]}</Text>
        {locked ? <Text style={[styles.lockBadge, { color: c.record, borderColor: c.record }]}>LOCKED</Text> : null}
        {message ? <Text style={[styles.message, { color: c.muted }]}>{message}</Text> : null}
      </View>
      <Text style={[styles.footer, { color: c.muted }]}>
        {waiting ? `${waiting} ${waiting === 1 ? 'clip' : 'clips'} waiting to upload. ` : 'Everything is uploaded. '}
        {parked ? `${parked} refused or missing: see Settings.` : ''}
      </Text>
    </View>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, padding: 16 },
  center: { flex: 1, alignItems: 'center', justifyContent: 'center' },
  timer: { fontSize: 44, fontVariant: ['tabular-nums'], marginBottom: 28 },
  button: {
    width: 180, height: 180, borderRadius: 90, borderWidth: 4,
    alignItems: 'center', justifyContent: 'center',
  },
  dot: { width: 64, height: 64, borderRadius: 32 },
  square: { borderRadius: 10, width: 54, height: 54 },
  label: { marginTop: 28, fontSize: 18, fontWeight: '600', textAlign: 'center' },
  lockBadge: {
    marginTop: 10, borderWidth: 1.5, borderRadius: 6, paddingHorizontal: 8, paddingVertical: 2,
    fontWeight: '700', letterSpacing: 1,
  },
  message: { marginTop: 14, fontSize: 15, textAlign: 'center' },
  footer: { textAlign: 'center', fontSize: 14, paddingBottom: 8 },
});
