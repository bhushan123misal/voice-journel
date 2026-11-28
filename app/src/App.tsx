import { useCallback, useEffect, useState } from 'react';
import { ActivityIndicator, Linking, Pressable, SafeAreaView, StatusBar, StyleSheet, Text,
  useColorScheme, View } from 'react-native';

import { DiaryProvider, useDiary } from './DiaryContext';
import { NoteDetailScreen } from './screens/NoteDetailScreen';
import { NotesScreen, Selection } from './screens/NotesScreen';
import { RecordScreen } from './screens/RecordScreen';
import { SettingsScreen } from './screens/SettingsScreen';
import { useColors } from './ui/theme';

type Tab = 'record' | 'notes' | 'settings';
const TABS: { key: Tab; title: string }[] = [
  { key: 'record', title: 'Record' },
  { key: 'notes', title: 'Notes' },
  { key: 'settings', title: 'Settings' },
];

/** voicediary://record opens the app straight into recording (SPEC 2.1, step 3.7). */
export function isRecordLink(url: string | null | undefined): boolean {
  return !!url && /^voicediary:\/\/record\/?(\?.*)?$/i.test(url);
}

function Shell() {
  const c = useColors();
  const dark = useColorScheme() === 'dark';
  const { ready } = useDiary();
  const [tab, setTab] = useState<Tab>('record');
  const [selection, setSelection] = useState<Selection | null>(null);
  // Set by the quick trigger, and cleared by the Record screen when it starts the clip,
  // so each link starts one recording.
  const [startPending, setStartPending] = useState(false);
  const startHandled = useCallback(() => setStartPending(false), []);

  useEffect(() => {
    const open = (url: string | null | undefined) => {
      if (!isRecordLink(url)) return;
      setSelection(null);
      setTab('record');
      setStartPending(true);
    };
    void Linking.getInitialURL().then(open);
    const subscription = Linking.addEventListener('url', (event) => open(event.url));
    return () => subscription.remove();
  }, []);

  const title = selection ? 'Note' : TABS.find((t) => t.key === tab)!.title;
  const showRecord = !selection && tab === 'record';

  return (
    <SafeAreaView style={[styles.fill, { backgroundColor: c.background }]}>
      <StatusBar barStyle={dark ? 'light-content' : 'dark-content'} />
      <View style={[styles.top, { borderColor: c.border }]}>
        {selection ? (
          <Pressable onPress={() => setSelection(null)} accessibilityRole="button" hitSlop={12}>
            <Text style={[styles.back, { color: c.accent }]}>‹ Back</Text>
          </Pressable>
        ) : <View style={styles.backSpace} />}
        <Text style={[styles.title, { color: c.text }]}>{title}</Text>
        <View style={styles.backSpace} />
      </View>
      <View style={styles.fill}>
        {!ready ? (
          <ActivityIndicator style={styles.loading} />
        ) : (
          <>
            {/* Always mounted, only hidden: it holds the recorder, and unmounting it
                would stop a recording when I open another tab. */}
            <View style={showRecord ? styles.fill : styles.hidden}>
              <RecordScreen startPending={startPending} onStartHandled={startHandled} />
            </View>
            {selection ? (
              <NoteDetailScreen key={`${selection.kind}:${selection.id}`} selection={selection}
                                onClose={() => setSelection(null)} />
            ) : tab === 'notes' ? (
              <NotesScreen onOpen={setSelection} />
            ) : tab === 'settings' ? (
              <SettingsScreen onOpen={setSelection} />
            ) : null}
          </>
        )}
      </View>
      <View style={[styles.tabs, { borderColor: c.border, backgroundColor: c.surface }]}
            accessibilityRole="tablist">
        {TABS.map((item) => {
          const active = item.key === tab && !selection;
          return (
            <Pressable key={item.key} style={styles.tab} accessibilityRole="tab"
                       accessibilityState={{ selected: active }}
                       onPress={() => { setSelection(null); setTab(item.key); }}>
              <Text style={[styles.tabText, { color: active ? c.accent : c.muted }]}>{item.title}</Text>
            </Pressable>
          );
        })}
      </View>
    </SafeAreaView>
  );
}

export default function App() {
  return (
    <DiaryProvider>
      <Shell />
    </DiaryProvider>
  );
}

const styles = StyleSheet.create({
  fill: { flex: 1 },
  hidden: { display: 'none' },
  loading: { marginTop: 48 },
  top: {
    flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between',
    paddingHorizontal: 16, paddingVertical: 10, borderBottomWidth: StyleSheet.hairlineWidth,
  },
  back: { fontSize: 17, width: 64 },
  backSpace: { width: 64 },
  title: { fontSize: 17, fontWeight: '700' },
  tabs: { flexDirection: 'row', borderTopWidth: StyleSheet.hairlineWidth },
  tab: { flex: 1, alignItems: 'center', paddingVertical: 12 },
  tabText: { fontSize: 15, fontWeight: '600' },
});
