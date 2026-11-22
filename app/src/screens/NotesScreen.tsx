import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ActivityIndicator, Pressable, RefreshControl, SectionList, StyleSheet, Text, View }
  from 'react-native';

import { ApiError, listNotes, Note } from '../api/client';
import { useDiary } from '../DiaryContext';
import { dayLabel, deviceTimeZone, formatDuration, localDate, localTime } from '../lib/time';
import { Entry, groupByDay } from '../lib/days';
import { Banner, useColors } from '../ui/theme';

export type Selection = { kind: 'note' | 'clip'; id: string };

function describe(entry: Entry): { badge: string | null; text: string } {
  if (entry.kind === 'clip') {
    const { clip } = entry;
    if (clip.state === 'recording') return { badge: 'Recording', text: 'Recording now…' };
    if (clip.state === 'parked') return { badge: 'Refused', text: clip.lastError ?? 'The server refused this clip.' };
    if (clip.state === 'missing') return { badge: 'Missing', text: 'The file is gone from the phone.' };
    return { badge: 'On the phone', text: clip.attempts ? `Waiting to upload. ${clip.lastError ?? ''}` : 'Waiting to upload.' };
  }
  const { note } = entry;
  if (note.status === 'done') return { badge: null, text: note.text?.trim() || '(no speech)' };
  if (note.status === 'failed') return { badge: 'Failed', text: note.last_error ?? 'Transcription failed.' };
  return { badge: 'Transcribing', text: 'Transcribing…' };
}

/** The Notes list (implementation plan, step 4.1). */
export function NotesScreen({ onOpen }: { onOpen: (selection: Selection) => void }) {
  const c = useColors();
  const diary = useDiary();
  const [notes, setNotes] = useState<Note[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const settings = diary.settings;
  const busy = useRef(false);

  const loadFirst = useCallback(async () => {
    if (!settings || busy.current) return;
    busy.current = true;
    try {
      const page = await listNotes(settings);
      setNotes(page.notes);
      setCursor(page.next_cursor);
      setError(null);
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Could not load the notes.');
    } finally {
      busy.current = false;
    }
  }, [settings]);

  const pullToRefresh = useCallback(async () => {
    setRefreshing(true);
    await loadFirst();
    setRefreshing(false);
  }, [loadFirst]);

  const loadMore = useCallback(async () => {
    if (!settings || !cursor || busy.current) return;
    busy.current = true;
    setLoading(true);
    try {
      const page = await listNotes(settings, cursor);
      setNotes((old) => {
        const seen = new Set(old.map((n) => n.id));
        return [...old, ...page.notes.filter((n) => !seen.has(n.id))];
      });
      setCursor(page.next_cursor);
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : 'Could not load older notes.');
    } finally {
      busy.current = false;
      setLoading(false);
    }
  }, [settings, cursor]);

  useEffect(() => {
    const timer = setTimeout(() => void loadFirst(), 0);
    return () => clearTimeout(timer);
  }, [loadFirst, diary.revision]);

  // Notes still being transcribed are looked at again every few seconds.
  const unfinished = notes.some((n) => n.status === 'pending' || n.status === 'transcribing');
  useEffect(() => {
    if (!unfinished) return;
    const timer = setInterval(() => void loadFirst(), 5_000);
    return () => clearInterval(timer);
  }, [unfinished, loadFirst]);

  const today = localDate(new Date(), deviceTimeZone());
  const sections = useMemo(
    () => groupByDay(notes, diary.clips).map((d) => ({ title: d.day, data: d.entries })),
    [notes, diary.clips],
  );

  return (
    <View style={styles.screen}>
      {!settings ? <View style={styles.pad}><Banner text="Set the server address and token in Settings to see your notes." /></View> : null}
      {error ? <View style={styles.pad}><Banner text={error} /></View> : null}
      <SectionList
        sections={sections}
        keyExtractor={(entry) => `${entry.kind}:${entry.id}`}
        refreshControl={<RefreshControl refreshing={refreshing} onRefresh={() => void pullToRefresh()} />}
        onEndReached={() => void loadMore()}
        onEndReachedThreshold={0.5}
        stickySectionHeadersEnabled
        renderSectionHeader={({ section }) => (
          <Text style={[styles.day, { color: c.text, backgroundColor: c.background }]}>
            {dayLabel(section.title, today)}
          </Text>
        )}
        renderItem={({ item }) => {
          const { badge, text } = describe(item);
          const duration = item.kind === 'note' ? item.note.duration_ms : item.clip.durationMs;
          return (
            <Pressable
              accessibilityRole="button"
              onPress={() => onOpen({ kind: item.kind, id: item.id })}
              style={({ pressed }) => [styles.row, { backgroundColor: c.surface, borderColor: c.border,
                                                      opacity: pressed ? 0.7 : 1 }]}>
              <View style={styles.rowTop}>
                <Text style={[styles.time, { color: c.muted }]}>
                  {localTime(new Date(item.at), item.timeZone)} · {formatDuration(duration)}
                </Text>
                {badge ? <Text style={[styles.badge, { color: c.accent, borderColor: c.accent }]}>{badge}</Text> : null}
              </View>
              <Text style={{ color: c.text, fontSize: 16 }} numberOfLines={3}>{text}</Text>
            </Pressable>
          );
        }}
        ListEmptyComponent={settings && !refreshing ? (
          <Text style={[styles.empty, { color: c.muted }]}>No notes yet. Record one on the Record tab.</Text>
        ) : undefined}
        ListFooterComponent={loading ? <ActivityIndicator style={styles.pad} /> : undefined}
        contentContainerStyle={styles.list}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1 },
  pad: { paddingHorizontal: 16, paddingTop: 12 },
  list: { paddingHorizontal: 16, paddingBottom: 24 },
  day: { fontSize: 15, fontWeight: '700', paddingTop: 16, paddingBottom: 8 },
  row: { padding: 12, borderRadius: 12, borderWidth: StyleSheet.hairlineWidth, marginBottom: 8 },
  rowTop: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', marginBottom: 4 },
  time: { fontSize: 13, fontVariant: ['tabular-nums'] },
  badge: { fontSize: 12, borderWidth: 1, borderRadius: 6, paddingHorizontal: 6, overflow: 'hidden' },
  empty: { textAlign: 'center', marginTop: 48, fontSize: 15 },
});
