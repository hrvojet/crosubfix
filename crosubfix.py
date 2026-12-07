#!/usr/bin/env python3
"""Conservative CP1250-to-UTF-8 subtitle converter and local backup organizer.

Backups are stored in a hidden .srt-backups directory beside each SRT file.
Dry run by default. Nothing in MKV files is modified.
"""
import argparse
import os
import shutil
import stat
import tempfile
from pathlib import Path

VERSION = '1.0.0'
LETTERS = set('čćžšđČĆŽŠĐ')
BACKUP_DIRECTORY = '.srt-backups'
BACKUP_SUFFIX = '.cp1250.bak'


def backup_path(srt):
    return srt.parent / BACKUP_DIRECTORY / (srt.name + BACKUP_SUFFIX)


def legacy_path(srt):
    return srt.with_name(srt.name + BACKUP_SUFFIX)


def target_name(path):
    if any(tag in {'hr', 'hrv', 'cro', 'croatian'} for tag in path.stem.lower().split('.')):
        return path
    return path.with_name(path.stem + '.hr' + path.suffix)


def classify(raw):
    try:
        raw.decode('utf-8-sig')
        return 'UTF-8', None
    except UnicodeDecodeError:
        pass
    try:
        text = raw.decode('cp1250', errors='strict')
    except UnicodeDecodeError:
        return 'unknown encoding', None
    if not (LETTERS & set(text)):
        return 'no Croatian letters found', None
    if any((ord(ch) < 32 and ch not in '\t\r\n\f') or 127 <= ord(ch) <= 159 for ch in text):
        return 'suspicious control characters', None
    return 'CP1250 candidate', text.encode('utf-8')


def find_backup(path):
    candidates = [backup_path(path), legacy_path(path)]
    if target_name(path) != path:
        tagged = target_name(path)
        candidates += [backup_path(tagged), legacy_path(tagged)]
    for candidate in candidates:
        if candidate.is_symlink():
            raise RuntimeError(f'backup is a symlink: {candidate}')
        if candidate.is_file():
            return candidate
    return None


def verified_conversion(path, contents):
    backup = find_backup(path)
    if backup is None:
        return False, 'no matching CP1250 backup'
    try:
        source = backup.read_bytes().decode('cp1250')
        current = contents.decode('utf-8-sig')
    except UnicodeError:
        return False, 'invalid encoding in current file or backup'
    if not (LETTERS & set(source)) or source != current:
        return False, 'UTF-8 content does not match CP1250 backup'
    return True, ''


def safe_backup_folder(path):
    folder = path.parent / BACKUP_DIRECTORY
    if folder.is_symlink():
        raise RuntimeError('backup directory is a symlink')
    folder.mkdir(exist_ok=True)
    if not folder.is_dir() or folder.is_symlink():
        raise RuntimeError('invalid backup directory')
    return folder


def write_backup(source, data):
    dest = backup_path(source)
    safe_backup_folder(source)
    if dest.exists() or dest.is_symlink():
        raise RuntimeError(f'backup already exists: {dest}')
    with dest.open('xb') as file:
        file.write(data)
        file.flush()
        os.fsync(file.fileno())
    shutil.copystat(source, dest, follow_symlinks=False)
    if dest.read_bytes() != data:
        raise RuntimeError('backup verification failed')
    return dest


def move_backup(old):
    source = old.with_name(old.name[:-len(BACKUP_SUFFIX)])
    dest = backup_path(source)
    if dest.exists() or dest.is_symlink():
        raise RuntimeError(f'backup destination exists: {dest}')
    if old.is_symlink():
        raise RuntimeError('backup source is a symlink')
    raw = old.read_bytes()
    safe_backup_folder(source)
    with dest.open('xb') as file:
        file.write(raw)
        file.flush()
        os.fsync(file.fileno())
    shutil.copystat(old, dest, follow_symlinks=False)
    if dest.read_bytes() != raw or old.read_bytes() != raw:
        raise RuntimeError('backup copy verification failed; source retained')
    old.unlink()
    return dest


def write_converted(path, raw, data, dest):
    if dest != path and (dest.exists() or dest.is_symlink()):
        raise RuntimeError('destination SRT exists')
    original_stat = path.stat()
    if os.geteuid() != 0 and original_stat.st_uid != os.geteuid():
        raise RuntimeError('file is owned by a different user')
    if path.read_bytes() != raw:
        raise RuntimeError('SRT changed during processing')
    fd, temporary = tempfile.mkstemp(prefix='.emby-srt-', suffix='.tmp', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, stat.S_IMODE(original_stat.st_mode))
        if os.geteuid() == 0:
            os.chown(temporary, original_stat.st_uid, original_stat.st_gid)
        if Path(temporary).read_bytes() != data or data.decode('utf-8') != raw.decode('cp1250'):
            raise RuntimeError('output verification failed')
        if path.read_bytes() != raw:
            raise RuntimeError('SRT changed during processing')
        if dest == path:
            os.replace(temporary, path)
        else:
            os.link(temporary, dest)
            path.unlink()
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def rename_file(source, contents, target):
    if target.exists() or target.is_symlink():
        raise RuntimeError('destination SRT exists')
    st = source.stat()
    if os.geteuid() != 0 and st.st_uid != os.geteuid():
        raise RuntimeError('file is owned by a different user')
    if source.read_bytes() != contents:
        raise RuntimeError('SRT changed during processing')
    os.link(source, target)
    source.unlink()


def run():
    parser = argparse.ArgumentParser(description='Convert CP1250 subtitles to UTF-8 and organize local backups.')
    parser.add_argument('folder', nargs='?', default='.', type=Path, help='Folder to scan recursively (default: current directory)')
    parser.add_argument('--apply', action='store_true', help='Apply changes; default is dry run')
    parser.add_argument('--rename-hr', action='store_true', help='Add .hr to newly or previously converted subtitles')
    parser.add_argument('--version', action='version', version=f'crosubfix {VERSION}')
    args = parser.parse_args()
    root = args.folder.resolve()
    if not root.is_dir():
        parser.error('Folder does not exist')
    print('VERSION:', VERSION)
    print('MODE:', 'APPLY' if args.apply else 'DRY RUN (no changes)')
    print('BACKUPS: .srt-backups/ beside each subtitle')
    counts = dict(utf8=0, candidate=0, converted=0, rename_candidate=0, renamed=0,
                  backups_to_move=0, backups_moved=0, skipped=0, errors=0)

    # Move legacy backups first so subsequent checks work with either layout.
    old_backups = sorted(p for p in root.rglob('*' + BACKUP_SUFFIX)
                         if p.parent.name != BACKUP_DIRECTORY and p.name.endswith('.srt' + BACKUP_SUFFIX))
    for old in old_backups:
        if old.is_symlink() or not old.is_file():
            print('SKIP BACKUP:', old, '(not a regular file)')
            counts['skipped'] += 1
            continue
        dest = backup_path(old.with_name(old.name[:-len(BACKUP_SUFFIX)]))
        if dest.exists() or dest.is_symlink():
            print('ERROR BACKUP:', old, '-- target already exists:', dest)
            counts['errors'] += 1
            continue
        counts['backups_to_move'] += 1
        if args.apply:
            try:
                result = move_backup(old)
                counts['backups_moved'] += 1
                print('BACKUP MOVED:', old, '->', result)
            except Exception as exc:
                counts['errors'] += 1
                print('ERROR BACKUP:', old, '--', exc)
        else:
            print('BACKUP MOVE CANDIDATE:', old, '->', dest)

    for path in sorted(root.rglob('*.srt')):
        if BACKUP_DIRECTORY in path.parts or path.is_symlink() or not path.is_file():
            continue
        try:
            raw = path.read_bytes()
            label, converted = classify(raw)
            if converted is None:
                if label != 'UTF-8':
                    counts['skipped'] += 1
                    print('SKIP:', path, '--', label)
                    continue
                counts['utf8'] += 1
                if args.rename_hr and target_name(path) != path:
                    valid, why = verified_conversion(path, raw)
                    if valid:
                        counts['rename_candidate'] += 1
                        if args.apply:
                            rename_file(path, raw, target_name(path))
                            counts['renamed'] += 1
                            print('RENAMED:', path, '->', target_name(path))
                        else:
                            print('RENAME CANDIDATE:', path, '->', target_name(path))
                    else:
                        print('KEEP:', path, '--', why)
                continue
            counts['candidate'] += 1
            dest = target_name(path) if args.rename_hr else path
            if find_backup(path) is not None:
                raise RuntimeError('backup already exists; refusing to repeat conversion')
            if dest != path and (dest.exists() or dest.is_symlink()):
                raise RuntimeError('destination SRT exists')
            if args.apply:
                backup = write_backup(path, raw)
                if backup.read_bytes() != raw:
                    raise RuntimeError('backup verification failed')
                write_converted(path, raw, converted, dest)
                counts['converted'] += 1
                print('CONVERTED:', path, '->', dest)
            else:
                print('CONVERSION CANDIDATE:', path, '->', dest, '(backup:', backup_path(path), ')')
        except Exception as exc:
            counts['errors'] += 1
            print('ERROR:', path, '--', exc)
    print('\nSUMMARY:', ', '.join(f'{name}={num}' for name, num in counts.items()))
    if not args.apply:
        print('No files changed. Review candidates before using --apply.')


if __name__ == '__main__':
    run()
