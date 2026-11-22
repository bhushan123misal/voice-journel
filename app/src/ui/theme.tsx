import { ReactNode } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, Text, useColorScheme, View, ViewStyle }
  from 'react-native';

export type Colors = {
  background: string;
  surface: string;
  text: string;
  muted: string;
  border: string;
  accent: string;
  record: string;
  danger: string;
  warningBg: string;
  warningText: string;
};

const light: Colors = {
  background: '#f6f5f2',
  surface: '#ffffff',
  text: '#1d1c1a',
  muted: '#6b6862',
  border: '#e2dfd8',
  accent: '#2f5fd0',
  record: '#d9363e',
  danger: '#b3261e',
  warningBg: '#fff4d6',
  warningText: '#6a4b00',
};

const dark: Colors = {
  background: '#141413',
  surface: '#1f1e1c',
  text: '#f2f0ea',
  muted: '#a19d94',
  border: '#34322e',
  accent: '#7ea2ff',
  record: '#ff5a5f',
  danger: '#ff8a80',
  warningBg: '#3b3014',
  warningText: '#ffe08a',
};

export function useColors(): Colors {
  return useColorScheme() === 'dark' ? dark : light;
}

export function Banner({ text }: { text: string }) {
  const c = useColors();
  return (
    <View style={[styles.banner, { backgroundColor: c.warningBg }]} accessibilityRole="alert">
      <Text style={{ color: c.warningText }}>{text}</Text>
    </View>
  );
}

export function Button({ title, onPress, kind = 'plain', busy = false, disabled = false,
  style }: {
  title: string;
  onPress: () => void;
  kind?: 'plain' | 'primary' | 'danger';
  busy?: boolean;
  disabled?: boolean;
  style?: ViewStyle;
}) {
  const c = useColors();
  const background = kind === 'primary' ? c.accent : c.surface;
  const color = kind === 'primary' ? '#ffffff' : kind === 'danger' ? c.danger : c.accent;
  return (
    <Pressable
      accessibilityRole="button"
      onPress={onPress}
      disabled={disabled || busy}
      style={({ pressed }) => [styles.button, { backgroundColor: background, borderColor: c.border,
        opacity: disabled ? 0.5 : pressed ? 0.7 : 1 }, style]}>
      {busy ? <ActivityIndicator color={color} /> : <Text style={[styles.buttonText, { color }]}>{title}</Text>}
    </Pressable>
  );
}

export function Card({ children }: { children: ReactNode }) {
  const c = useColors();
  return <View style={[styles.card, { backgroundColor: c.surface, borderColor: c.border }]}>{children}</View>;
}

const styles = StyleSheet.create({
  banner: { padding: 12, borderRadius: 10, marginBottom: 12 },
  button: {
    minHeight: 44, paddingHorizontal: 16, borderRadius: 10, borderWidth: StyleSheet.hairlineWidth,
    alignItems: 'center', justifyContent: 'center',
  },
  buttonText: { fontSize: 16, fontWeight: '600' },
  card: { padding: 14, borderRadius: 12, borderWidth: StyleSheet.hairlineWidth, marginBottom: 12 },
});
