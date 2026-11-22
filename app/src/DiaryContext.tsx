import { createContext, ReactNode, useCallback, useContext, useEffect, useMemo, useRef,
  useState } from 'react';
import { File } from 'expo-file-system';
import { AppState } from 'react-native';

import { uploadClip } from './api/client';
import { loadSettings, saveSettings, ServerSettings } from './api/settings';
import { deviceTimeZone } from './lib/time';
import { DocumentClipFiles } from './queue/clipFiles';
import { UploadQueue } from './queue/queue';
import { SqliteClipStore } from './queue/sqliteStore';
import { Clip } from './queue/types';
import { NewClip } from './recording/useRecorder';

type Diary = {
  ready: boolean;
  settings: ServerSettings | null;
  updateSettings: (settings: ServerSettings) => Promise<void>;
  /** Clips still on the phone: waiting, parked or missing. */
  clips: Clip[];
  /** Shown on the Record screen when the server's answers suggest wrong settings. */
  warning: string | null;
  /** Bumped whenever the server may have new notes, so lists refresh. */
  revision: number;
  bump: () => void;
  queue: UploadQueue | null;
  recordingStarted: (clip: NewClip) => Promise<void>;
  recordingFinished: (id: string, durationMs: number, uri: string | null) => Promise<void>;
  recordingDiscarded: (id: string, file: string, uri: string | null) => Promise<void>;
};

const DiaryContext = createContext<Diary | null>(null);

export function useDiary(): Diary {
  const diary = useContext(DiaryContext);
  if (!diary) throw new Error('useDiary outside DiaryProvider');
  return diary;
}

export function DiaryProvider({ children }: { children: ReactNode }) {
  const [ready, setReady] = useState(false);
  const [settings, setSettings] = useState<ServerSettings | null>(null);
  const [clips, setClips] = useState<Clip[]>([]);
  const [warning, setWarning] = useState<string | null>(null);
  const [revision, setRevision] = useState(0);
  const [queue, setQueue] = useState<UploadQueue | null>(null);
  const storeRef = useRef<SqliteClipStore | null>(null);
  const settingsRef = useRef<ServerSettings | null>(null);
  const files = useMemo(() => new DocumentClipFiles(), []);
  const recordingNow = useRef<string | null>(null);

  const refresh = useCallback(async () => {
    if (storeRef.current) setClips(await storeRef.current.all());
  }, []);

  useEffect(() => {
    let cancelled = false;
    let made: UploadQueue | null = null;
    (async () => {
      const [store, saved] = await Promise.all([SqliteClipStore.open(), loadSettings()]);
      if (cancelled) return;
      storeRef.current = store;
      settingsRef.current = saved;
      setSettings(saved);
      made = new UploadQueue(store, files, async (clip) => {
        const current = settingsRef.current;
        if (!current) throw new Error('No server is set in Settings.');
        return uploadClip(current, clip);
      }, {
        changed: () => {
          void refresh();
          setRevision((r) => r + 1);
        },
        settingsWarning: setWarning,
      });
      await made.reconcile(deviceTimeZone(), recordingNow.current);
      setQueue(made);
      await refresh();
      setReady(true);
      void made.run();
    })();
    return () => {
      cancelled = true;
      made?.stop();
    };
  }, [files, refresh]);

  // When the app comes back, waiting clips are tried at once (step 3.5).
  useEffect(() => {
    const subscription = AppState.addEventListener('change', (next) => {
      if (next === 'active' && queue) void queue.wakeUp();
    });
    return () => subscription.remove();
  }, [queue]);

  const updateSettings = useCallback(async (next: ServerSettings) => {
    await saveSettings(next);
    settingsRef.current = next;
    setSettings(next);
    setWarning(null);
    setRevision((r) => r + 1);
    if (queue) void queue.wakeUp();
  }, [queue]);

  const recordingStarted = useCallback(async (clip: NewClip) => {
    const store = storeRef.current;
    // Throwing makes the recorder give up before it records anything.
    if (!store) throw new Error('The queue is not open yet.');
    recordingNow.current = clip.id;
    // The row, and the start time and zone next to the file, are written before
    // anything else happens to the clip (step 3.4).
    await files.writeMeta(clip.id, { startedAt: clip.startedAt, timeZone: clip.timeZone });
    await store.insert({ ...clip, durationMs: 0, state: 'recording', attempts: 0,
                         nextAttemptAt: 0, lastError: null });
    await refresh();
  }, [files, refresh]);

  const recordingFinished = useCallback(async (id: string, durationMs: number,
                                             uri: string | null) => {
    recordingNow.current = null;
    let kept = false;
    let problem = '';
    try {
      kept = await files.adopt(uri, `${id}.m4a`);
    } catch (error) {
      problem = error instanceof Error ? ` ${error.message}` : '';
    }
    if (!kept) {
      await storeRef.current?.update(id, {
        state: 'missing', durationMs,
        lastError: `The recording could not be saved.${problem} The recorder said: ${uri ?? 'no file'}`,
      });
      await refresh();
      return;
    }
    await storeRef.current?.update(id, { state: 'queued', durationMs, nextAttemptAt: Date.now() });
    await refresh();
    if (queue) void queue.run();
  }, [files, queue, refresh]);

  const recordingDiscarded = useCallback(async (id: string, file: string, uri: string | null) => {
    recordingNow.current = null;
    if (files.exists(file)) files.remove(file);
    if (uri) {
      try {
        const left = new File(uri);
        if (left.exists) left.delete();
      } catch {
        // nothing to clean up
      }
    }
    files.removeMeta(id);
    await storeRef.current?.remove(id);
    await refresh();
  }, [files, refresh]);

  const value: Diary = {
    ready,
    settings,
    updateSettings,
    clips,
    warning: settings ? warning : 'Set the server address and token in Settings.',
    revision,
    bump: () => setRevision((r) => r + 1),
    queue,
    recordingStarted,
    recordingFinished,
    recordingDiscarded,
  };
  return <DiaryContext.Provider value={value}>{children}</DiaryContext.Provider>;
}
