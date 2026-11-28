import { DocumentClipFiles, samePath } from './clipFiles';

// A tiny disk. Like iOS, it knows that /private/var is /var, and it can be told that
// one more folder is another name for the documents folder.
jest.mock('expo-file-system', () => {
  const disk = new Set<string>();
  const aliases = new Map<string, string>();
  const real = (uri: string) => {
    let path = decodeURIComponent(uri.replace(/^file:\/\//, '')).replace(/^\/private\/var\//, '/var/');
    for (const [from, to] of aliases) if (path.startsWith(from)) path = to + path.slice(from.length);
    return path;
  };
  const join = (parts: unknown[]) =>
    parts.map((part) => (typeof part === 'string' ? part : (part as { uri: string }).uri)).join('/');
  class File {
    uri: string;
    constructor(...parts: unknown[]) {
      this.uri = join(parts);
    }
    get exists() {
      return disk.has(real(this.uri));
    }
    delete() {
      if (!disk.delete(real(this.uri))) throw new Error('no such file');
    }
    async move(to: File) {
      if (!disk.delete(real(this.uri))) throw new Error('no such file');
      disk.add(real(to.uri));
      this.uri = to.uri;
    }
  }
  class Directory {
    uri: string;
    constructor(...parts: unknown[]) {
      this.uri = join(parts);
    }
    get exists() {
      return true;
    }
    create() {}
  }
  const Paths = { document: new Directory('file:///var/mobile/Containers/Data/Application/A1/Documents') };
  return { File, Directory, Paths, disk, aliases };
});

const { disk, aliases } = jest.requireMock('expo-file-system') as {
  disk: Set<string>;
  aliases: Map<string, string>;
};

const DOCS = '/var/mobile/Containers/Data/Application/A1/Documents';
const NAME = '6a5550bc-f704-4370-bed1-727524d1fb03.m4a';
const CLIP = `${DOCS}/ExpoAudio/${NAME}`;

beforeEach(() => {
  disk.clear();
  aliases.clear();
});

describe('samePath', () => {
  it.each([
    [`file://${CLIP}`, CLIP],
    [`file:///private${CLIP}`, `file://${CLIP}`],
    ['file://localhost/var/a/b.m4a', 'file:///var/a/b.m4a'],
    ['file:///var/a//b.m4a', 'file:///var/a/b.m4a'],
    ['file:///var/My%20Clips/b.m4a', 'file:///var/My Clips/b.m4a'],
    ['file:///var/a%23b/c.m4a', 'file:///var/a#b/c.m4a'],
  ])('%s is %s', (a, b) => {
    expect(samePath(a, b)).toBe(true);
  });

  it('tells different files apart, and does not throw on bad encoding', () => {
    expect(samePath(CLIP, `${DOCS}/Other/${NAME}`)).toBe(false);
    expect(samePath('/private/data/a.m4a', '/data/a.m4a')).toBe(false);
    expect(samePath('file:///var/a%E0%A4%A/b.m4a', 'file:///var/a%E0%A4%A/b.m4a')).toBe(true);
  });
});

describe('adopt', () => {
  const files = new DocumentClipFiles();

  it('keeps the clip when the recorder names the same file with /private in front', async () => {
    disk.add(CLIP);
    expect(await files.adopt(`file:///private${CLIP}`, NAME)).toBe(true);
    expect(files.exists(NAME)).toBe(true);
  });

  it('never deletes the clip when the same file has a spelling it cannot match', async () => {
    aliases.set('/var/mobile/Alias/Documents', DOCS);
    disk.add(CLIP);
    expect(await files.adopt(`file:///var/mobile/Alias/Documents/ExpoAudio/${NAME}`, NAME)).toBe(true);
    expect(files.exists(NAME)).toBe(true);
  });

  it('moves a clip the recorder wrote elsewhere into the clips folder (Expo Go)', async () => {
    const elsewhere = `/var/mobile/Containers/Data/Application/B2/Documents/ExpoAudio/${NAME}`;
    disk.add(elsewhere);
    expect(await files.adopt(`file://${elsewhere}`, NAME)).toBe(true);
    expect(files.exists(NAME)).toBe(true);
    expect(disk.has(elsewhere)).toBe(false);
  });

  it('says so when there is no file at either place', async () => {
    expect(await files.adopt(`file:///var/elsewhere/${NAME}`, NAME)).toBe(false);
    expect(await files.adopt(null, NAME)).toBe(false);
  });
});
