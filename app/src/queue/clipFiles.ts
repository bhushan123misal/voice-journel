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

/** A file uri or path, spelled one way: no file://, decoded, no /private on iOS. */
function plainPath(uri: string): string {
  let path = uri.replace(/^file:\/\/(localhost)?/i, '');
  try {
    path = decodeURIComponent(path);
  } catch {
    // not encoded, or encoded badly: compare it as it is
  }
  // On iOS /var and /tmp are links into /private, and paths come back both ways.
  return path.replace(/\/{2,}/g, '/').replace(/^\/private(?=\/(var|tmp)\/)/, '').replace(/\/$/, '');
}

/** Whether two uris name the same file, however each is spelled. */
export function samePath(a: string, b: string): boolean {
  return plainPath(a) === plainPath(b);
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
    if (samePath(source.uri, destination.uri)) return destination.exists;
    // A clip of this name is already in the clips folder. It may well be the source
    // under another spelling of its path, so it is kept and nothing is deleted.
    if (destination.exists) return true;
    if (!source.exists) return false;
    const folder = clipsDirectory();
    if (!folder.exists) folder.create({ intermediates: true });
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
