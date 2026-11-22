import { Directory, File, Paths } from 'expo-file-system';

import { ClipFileInfo, ClipFiles } from './types';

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
}
