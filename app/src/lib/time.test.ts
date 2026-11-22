import { dayLabel, formatDuration, localDate, localTime } from './time';

it('works out the local date and time where a note was recorded', () => {
  const instant = new Date('2026-11-22T04:30:00.000Z');
  expect(localDate(instant, 'America/New_York')).toBe('2026-11-21');
  expect(localTime(instant, 'America/New_York')).toBe('23:30');
  expect(localDate(instant, 'Asia/Kolkata')).toBe('2026-11-22');
  expect(localTime(instant, 'Asia/Kolkata')).toBe('10:00');
});

it('labels days', () => {
  expect(dayLabel('2026-11-22', '2026-11-22')).toBe('Today');
  expect(dayLabel('2026-11-21', '2026-11-22')).toBe('Yesterday');
  expect(dayLabel('2026-11-01', '2026-11-22')).toBe('Sun 1 Nov');
  expect(dayLabel('2025-12-31', '2026-01-02')).toMatch(/2025/);
});

it('formats durations', () => {
  expect(formatDuration(7_400)).toBe('0:07');
  expect(formatDuration(272_000)).toBe('4:32');
  expect(formatDuration(3_725_000)).toBe('1:02:05');
});
