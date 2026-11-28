import {
  AudioQuality,
  type AudioRecorder,
  IOSOutputFormat,
  RecordingOptions,
  requestRecordingPermissionsAsync,
  setAudioModeAsync,
  useAudioRecorder,
  useAudioRecorderState,
} from 'expo-audio';
import * as Crypto from 'expo-crypto';
import * as Haptics from 'expo-haptics';
import { useCallback, useEffect, useRef, useState } from 'react';

import { deviceTimeZone, toIso } from '../lib/time';
import { MAX_CLIP_MS, MIN_CLIP_MS } from '../queue/types';

/** AAC in .m4a, mono, 16 kHz, 32 kbps (SPEC section 2.2), straight into documents. */
export const RECORDING_OPTIONS: RecordingOptions = {
  extension: '.m4a',
  sampleRate: 16_000,
  numberOfChannels: 1,
  bitRate: 32_000,
  directory: 'document',
  android: { outputFormat: 'mpeg4', audioEncoder: 'aac' },
  ios: {
    outputFormat: IOSOutputFormat.MPEG4AAC,
    audioQuality: AudioQuality.MEDIUM,
    linearPCMBitDepth: 16,
    linearPCMIsBigEndian: false,
    linearPCMIsFloat: false,
  },
  web: { mimeType: 'audio/webm', bitsPerSecond: 32_000 },
};

/** A press shorter than this is a tap. Two taps within DOUBLE_TAP_MS lock recording. */
const TAP_MS = 250;
const DOUBLE_TAP_MS = 350;
/** The recorder stopped on its own for this long while we were recording: a call. */
const INTERRUPTION_MS = 1_500;

export type Phase = 'idle' | 'starting' | 'holding' | 'tapped' | 'locked' | 'stopping';

/** Where the recorder put its file. A recorder already released may throw. */
function uriOf(recorder: AudioRecorder): string | null {
  try {
    return recorder.uri ?? null;
  } catch {
    return null;
  }
}

export type NewClip = { id: string; file: string; startedAt: string; timeZone: string };

export type RecorderCallbacks = {
  /** Called before recording starts: the queue row is written first (step 3.4). */
  started: (clip: NewClip) => Promise<void>;
  /** A clip long enough to keep. `uri` is where the recorder says it wrote the file. */
  finished: (id: string, durationMs: number, note: string | null, uri: string | null) => Promise<void>;
  /** Shorter than 500 ms, or recording failed to start. Remove its row and file. */
  discarded: (id: string, file: string, uri: string | null) => Promise<void>;
};

/**
 * Hold to record, release to stop. Double-tap locks recording for long notes, and a
 * tap then stops it (SPEC section 2.1). Recording stops by itself at 30 minutes.
 */
export function useRecorder(callbacks: RecorderCallbacks) {
  const recorder = useAudioRecorder(RECORDING_OPTIONS);
  const state = useAudioRecorderState(recorder, 250);
  const [phase, setPhaseState] = useState<Phase>('idle');
  const [error, setError] = useState<string | null>(null);
  const phaseRef = useRef<Phase>('idle');
  const clipRef = useRef<NewClip | null>(null);
  const pressedAt = useRef(0);
  const tapTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const lastDuration = useRef(0);
  const releasedEarly = useRef(false);
  const callbacksRef = useRef(callbacks);
  useEffect(() => {
    callbacksRef.current = callbacks;
  });

  const setPhase = (next: Phase) => {
    phaseRef.current = next;
    setPhaseState(next);
  };

  const finish = useCallback(async (note: string | null = null) => {
    const clip = clipRef.current;
    if (!clip || phaseRef.current === 'stopping' || phaseRef.current === 'idle') return;
    setPhase('stopping');
    if (tapTimer.current) clearTimeout(tapTimer.current);
    // iOS reports 0 after the stop, so the length is read first (step 3.3).
    const durationMs = Math.max(recorder.getStatus().durationMillis, lastDuration.current);
    const startUri = uriOf(recorder);
    try {
      await recorder.stop();
    } catch {
      // already stopped: by the 30-minute limit or by an interruption
    }
    await setAudioModeAsync({ allowsRecording: false, allowsBackgroundRecording: false })
      .catch(() => undefined);
    // Where the file really is. Expo Go, for one, keeps its own documents folder.
    const uri = uriOf(recorder) ?? startUri;
    clipRef.current = null;
    lastDuration.current = 0;
    setPhase('idle');
    if (durationMs < MIN_CLIP_MS) {
      await callbacksRef.current.discarded(clip.id, clip.file, uri);
      return;
    }
    await callbacksRef.current.finished(clip.id, Math.min(durationMs, MAX_CLIP_MS), note, uri);
    void Haptics.notificationAsync(Haptics.NotificationFeedbackType.Success);
  }, [recorder]);

  const start = useCallback(async (locked: boolean) => {
    if (phaseRef.current !== 'idle') return;
    setError(null);
    setPhase('starting');
    releasedEarly.current = false;
    const permission = await requestRecordingPermissionsAsync();
    if (!permission.granted) {
      setPhase('idle');
      setError('Voice diary needs the microphone. Allow it in the iOS Settings app.');
      return;
    }
    const id = Crypto.randomUUID().toLowerCase();
    const clip: NewClip = { id, file: `${id}.m4a`, startedAt: toIso(new Date()),
                            timeZone: deviceTimeZone() };
    try {
      await setAudioModeAsync({ allowsRecording: true, playsInSilentMode: true,
                                allowsBackgroundRecording: true, interruptionMode: 'doNotMix' });
      await callbacksRef.current.started(clip);
      clipRef.current = clip;
      await recorder.prepareToRecordAsync({ ...RECORDING_OPTIONS, fileName: id });
      recorder.record({ forDuration: MAX_CLIP_MS / 1000 });
    } catch (cause) {
      clipRef.current = null;
      setPhase('idle');
      setError(`Recording did not start: ${cause instanceof Error ? cause.message : cause}`);
      await callbacksRef.current.discarded(clip.id, clip.file, null);
      return;
    }
    void Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Medium);
    if (locked) {
      setPhase('locked');
    } else if (releasedEarly.current) {
      // The finger came up while recording was still starting: treat it as a tap.
      setPhase('tapped');
      tapTimer.current = setTimeout(() => void finish(), DOUBLE_TAP_MS);
    } else {
      setPhase('holding');
    }
  }, [recorder, finish]);

  const onPressIn = useCallback(() => {
    const current = phaseRef.current;
    if (current === 'idle') {
      pressedAt.current = Date.now();
      void start(false);
    } else if (current === 'tapped') {
      // The second tap of a double-tap: keep recording without holding.
      if (tapTimer.current) clearTimeout(tapTimer.current);
      setPhase('locked');
      void Haptics.impactAsync(Haptics.ImpactFeedbackStyle.Heavy);
    } else if (current === 'locked') {
      void finish();
    }
  }, [start, finish]);

  const onPressOut = useCallback(() => {
    const current = phaseRef.current;
    const held = Date.now() - pressedAt.current;
    if (current === 'starting') {
      // Starting takes a moment. A release before then counts as a tap.
      releasedEarly.current = true;
      return;
    }
    if (current !== 'holding') return;
    if (held < TAP_MS) {
      setPhase('tapped');
      tapTimer.current = setTimeout(() => void finish(), DOUBLE_TAP_MS);
    } else {
      void finish();
    }
  }, [finish]);

  // Keep the last length seen, and notice when the recorder stops by itself: at the
  // 30-minute limit, or when a phone call takes the microphone. What was recorded so
  // far is kept (step 3.3).
  useEffect(() => {
    if (state.isRecording) {
      lastDuration.current = Math.max(lastDuration.current, state.durationMillis);
      return;
    }
    const current = phaseRef.current;
    if (current !== 'holding' && current !== 'locked' && current !== 'tapped') return;
    const reachedLimit = lastDuration.current >= MAX_CLIP_MS - 1_000;
    const timer = setTimeout(() => {
      void finish(reachedLimit ? 'Stopped at the 30-minute limit.'
                               : 'Recording was interrupted, so it was saved up to that point.');
    }, reachedLimit ? 0 : INTERRUPTION_MS);
    return () => clearTimeout(timer);
  }, [state.isRecording, state.durationMillis, finish]);

  // If the screen goes away during a clip, the clip is still saved. The recorder is
  // released only after this cleanup, so it can still be stopped here.
  const finishRef = useRef(finish);
  useEffect(() => {
    finishRef.current = finish;
  });
  useEffect(() => () => {
    if (tapTimer.current) clearTimeout(tapTimer.current);
    void finishRef.current();
  }, []);

  return {
    phase,
    error,
    elapsedMs: phase === 'idle' ? 0 : state.durationMillis,
    onPressIn,
    onPressOut,
    /** For the quick trigger: start without holding (step 3.7). */
    startLocked: () => start(true),
    stop: () => finish(),
  };
}
