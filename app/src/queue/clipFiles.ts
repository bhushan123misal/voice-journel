import { Directory, File, Paths } from 'expo-file-system';

import { ClipFileInfo, ClipFiles, ClipMeta } from './types';

/**
 * expo-audio records straight into <documents>/ExpoAudio/<id>.m4a, so the clip is in
 * the documents folder from the start (implementation plan, step 3.3).
 */
export function clipsDirectory(): Directory {
  return new Directory(Paths.document, 'ExpoAudio');
}

export function clipFile(name: string): File {
  return new File(clipsDirectory(), name);
}

export class DocumentClipFiles implements ClipFiles {
  list(): ClipFileInfo[] {
    const folder = clipsDirectory();
    if (!folder.exists) return [];
    return folder
      .list()
      .filter((entry): entry is File => entry instanceof File && entry.name.endsWith('.m4a'))
      .map((file) => ({
        name: file.name,
        size: file.size ?? 0,
        modifiedAt: file.info().modificationTime ?? Date.now(),
      }));
  }

  exists(name: string): boolean {
    return clipFile(name).exists;
  }

  remove(name: string): void {
    const file = clipFile(name);
    if (file.exists) file.delete();
  }

  async writeMeta(id: string, meta: ClipMeta): Promise<void> {
    const folder = clipsDirectory();
    if (!folder.exists) folder.create({ intermediates: true });
    const file = clipFile(`${id}.json`);
    if (!file.exists) file.create();
    await file.write(JSON.stringify(meta));
  }

  readMeta(id: string): ClipMeta | null {
    const file = clipFile(`${id}.json`);
    if (!file.exists) return null;
    try {
      const meta = JSON.parse(file.textSync()) as Partial<ClipMeta>;
      return typeof meta.startedAt === 'string' && typeof meta.timeZone === 'string'
        ? { startedAt: meta.startedAt, timeZone: meta.timeZone } : null;
    } catch {
      return null;
    }
  }

  async adopt(uri: string | null, name: string): Promise<boolean> {
    const destination = clipFile(name);
    if (!uri) return destination.exists;
    const source = new File(uri);
    const same = (a: string, b: string) =>
      decodeURI(a).replace(/^file:\/\//, '') === decodeURI(b).replace(/^file:\/\//, '');
    if (same(source.uri, destination.uri)) return destination.exists;
    if (!source.exists) return destination.exists;
    const folder = clipsDirectory();
    if (!folder.exists) folder.create({ intermediates: true });
    if (destination.exists) destination.delete();
    await source.move(destination);
    return clipFile(name).exists;
  }

  removeMeta(id: string): void {
    this.remove(`${id}.json`);
  }

  listMeta(): string[] {
    const folder = clipsDirectory();
    if (!folder.exists) return [];
    return folder.list()
      .filter((entry): entry is File => entry instanceof File && entry.name.endsWith('.json'))
      .map((file) => file.name.slice(0, -'.json'.length));
  }
}
