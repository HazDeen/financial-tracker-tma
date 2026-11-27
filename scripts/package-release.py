#!/usr/bin/env python3
"""Package explicit release inputs only: never include credentials, databases, or signing keys."""
from pathlib import Path
import hashlib
import shutil
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
VERSION = '1.5.2'
APK = f'moi-finansy-{VERSION}.apk'
OUT = ROOT / 'output/releases' / VERSION
OUT.mkdir(parents=True, exist_ok=True)
shutil.copy2(ROOT / 'android' / f'RELEASE-{VERSION}.md', OUT / 'UPDATE.md')


def archive(name, paths):
    target = OUT / name
    with ZipFile(target, 'w', ZIP_DEFLATED) as bundle:
        for path in sorted(set(paths)):
            if path.is_file():
                assert path.name != '.env' and path.suffix not in {'.db', '.jks', '.pyc'}
                bundle.write(path, path.relative_to(ROOT))
        bundle.write(OUT / 'UPDATE.md', 'UPDATE.md')
    return target


index = ROOT / 'frontend/dist/index.html'
if not index.is_file() or '/__android__/' in index.read_text():
    raise SystemExit('Build the website (without ANDROID_BUILD) before packaging the release.')
release_apk = ROOT / 'output/android' / APK
apk_hash = hashlib.sha256(release_apk.read_bytes()).hexdigest()
if apk_hash != (ROOT / 'android' / f'SHA256SUMS-{VERSION}.txt').read_text().split()[0]:
    raise SystemExit('The signed APK does not match the release checksum.')
shutil.copy2(release_apk, index.parent / APK)
shutil.copy2(release_apk, index.parent / 'moi-finansy.apk')
frontend = list(index.parent.rglob('*'))
archive(f'frontend-{VERSION}.zip', frontend)
backend = [ROOT / 'backend/main.py', ROOT / 'backend/requirements.txt', ROOT / 'backend/alembic.ini']
backend += list((ROOT / 'backend/app').rglob('*.py'))
backend += list((ROOT / 'backend/alembic').rglob('*.py'))
backend += list((ROOT / 'backend/alembic').rglob('*.mako'))
source = list((ROOT / 'frontend/src').rglob('*'))
source += [p for p in (ROOT / 'frontend/public').rglob('*') if p.is_file() and p.suffix != '.apk']
source += [ROOT / 'frontend' / name for name in ['package.json', 'package-lock.json', 'index.html', 'vite.config.ts', 'tsconfig.json', 'tsconfig.app.json', 'tsconfig.node.json']]
deployment = [ROOT / 'scripts' / name for name in ['update-server.sh', 'configure-caddy.py', 'check-server.py']]
deployment += [ROOT / 'deploy/finance.Caddyfile', ROOT / 'deploy/README.md',
               ROOT / 'android' / f'SHA256SUMS-{VERSION}.txt', ROOT / 'android' / f'RELEASE-{VERSION}.md']
archive(f'site-update-{VERSION}.zip', frontend + backend + source + deployment)
shutil.copy2(release_apk, OUT / APK)
files = [OUT / name for name in [f'frontend-{VERSION}.zip', f'site-update-{VERSION}.zip', APK]]
(OUT / 'SHA256SUMS.txt').write_text(''.join(f'{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n' for path in files))
for path in files:
    print(path.name, path.stat().st_size, 'bytes')
