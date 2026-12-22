"""App-only GitHub release feed and immutable-launcher update verification."""

import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

from .version import APP_VERSION

ABI = 'nachtzaal-app-1'
ZIP = f'marquee-{ABI}.zip'
SIG = ZIP + '.sig'
MAX_ZIP = 24 * 1024**2
MAX_EXPANDED = 64 * 1024**2
TRUST = Path('/opt/nachtzaal/share/marquee-updates')
STORE = Path('/storage/nachtzaal/app-updates')
REPO_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}')
TAG_RE = re.compile(r'v?[0-9][A-Za-z0-9.+-]{0,63}')
ID_RE = re.compile(r'[a-f0-9]{64}')
HOSTS = {'api.github.com', 'github.com', 'release-assets.githubusercontent.com', 'objects.githubusercontent.com'}


class UpdateError(Exception):
    pass


def trusted_url(url):
    p = urllib.parse.urlsplit(url)
    return p.scheme == 'https' and p.netloc in HOSTS and not p.fragment


class GitHubRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not trusted_url(newurl):
            raise UpdateError('GitHub redirected to an unexpected host')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, limit):
    if not trusted_url(url):
        raise UpdateError('Only official GitHub HTTPS hosts are allowed')
    opener = urllib.request.build_opener(GitHubRedirect)
    request = urllib.request.Request(
        url,
        headers={
            'User-Agent': 'Marquee-Nachtzaal',
            'Accept': 'application/vnd.github+json'
            if urllib.parse.urlsplit(url).netloc == 'api.github.com'
            else 'application/octet-stream',
        },
    )
    with opener.open(request, timeout=12) as result:
        body = result.read(limit + 1)
    if len(body) > limit:
        raise UpdateError('GitHub response exceeds the size limit')
    return body


def configured_repo(trust=TRUST):
    try:
        repo = (trust / 'repository').read_text().strip()
    except OSError:
        return ''
    if not REPO_RE.fullmatch(repo) or not (trust / 'release.pem').is_file():
        return ''
    # Older Nachtzaal images pin the repository name in a read-only system file.
    # Route only this exact historical repository to the renamed owner.
    if repo.casefold() == 'mikerwrs/nachtzaal-marquee':
        return 'MikeVLienden/Nachtzaal-Marquee'
    return repo


def versions(repo, reader=fetch, *, current_version=APP_VERSION):
    if not REPO_RE.fullmatch(repo):
        raise UpdateError('No update repository configured')
    rows = []
    for page in range(1, 21):
        data = json.loads(reader(f'https://api.github.com/repos/{repo}/releases?per_page=50&page={page}', 3 * 1024**2))
        if not isinstance(data, list):
            raise UpdateError('Invalid GitHub releases response')
        for record in data:
            tag = record.get('tag_name', '')
            if record.get('draft') or not TAG_RE.fullmatch(tag) or tag.removeprefix('v') == current_version:
                continue
            names = {x.get('name') for x in record.get('assets', []) if x.get('state') == 'uploaded'}
            if {ZIP, SIG} <= names:
                rows.append({'tag': tag, 'beta': bool(record.get('prerelease'))})
        if len(data) < 50:
            return rows
    raise UpdateError('Too many release pages')


def read_limited(path, limit):
    with path.open('rb') as file:
        data = file.read(limit + 1)
    if len(data) > limit:
        raise UpdateError('Oversized update file')
    return data


def verified_copy(folder, destination, trust=TRUST, tag=None):
    """Verify a private copy and unpack only regular files in the app tree."""
    archive = destination / ZIP
    signature = destination / SIG
    archive.write_bytes(read_limited(folder / ZIP, MAX_ZIP))
    signature.write_bytes(read_limited(folder / SIG, 64))
    if signature.stat().st_size != 64:
        raise UpdateError('Invalid release signature')
    key = trust / 'release.pem'
    result = subprocess.run(
        [
            '/usr/bin/openssl',
            'pkeyutl',
            '-verify',
            '-pubin',
            '-inkey',
            str(key),
            '-rawin',
            '-in',
            str(archive),
            '-sigfile',
            str(signature),
        ],
        capture_output=True,
        timeout=12,
    )
    if result.returncode:
        raise UpdateError('Update signature verification failed')
    with zipfile.ZipFile(archive) as package:
        members = package.infolist()
        if len(members) > 2500 or sum(x.file_size for x in members) > MAX_EXPANDED:
            raise UpdateError('Update is too large')
        paths = set()
        for item in members:
            path = PurePosixPath(item.filename)
            kind = stat.S_IFMT(item.external_attr >> 16)
            if (
                item.is_dir()
                or kind not in (0, stat.S_IFREG)
                or len(path.parts) > 15
                or str(path) != item.filename
                or any(not re.fullmatch(r'[A-Za-z0-9_.-]{1,150}', part) or part.startswith('.') for part in path.parts)
                or item.filename in paths
                or not (path.parts[0] == 'app' and len(path.parts) > 1 or item.filename == 'release.json')
            ):
                raise UpdateError('Unexpected update path')
            paths.add(item.filename)
        if not {'app/__init__.py', 'app/main.py', 'app/boot_ui.py', 'app/qml/Main.qml', 'release.json'} <= paths:
            raise UpdateError('Incomplete Marquee update')
        with package.open('release.json') as entry:
            manifest = json.loads(entry.read(4097))
        release = manifest.get('tag', '')
        if manifest.get('abi') != ABI or not TAG_RE.fullmatch(release) or (tag and tag != release):
            raise UpdateError('Update requires a different Nachtzaal image or version')
        for item in members:
            if item.filename != 'release.json':
                output = destination / item.filename
                output.parent.mkdir(exist_ok=True, parents=True)
                with package.open(item) as source, output.open('xb') as target:
                    shutil.copyfileobj(source, target)
    return release


def load_state(store=STORE):
    try:
        state = json.loads(read_limited(store / 'state.json', 2048))
        if not isinstance(state, dict):
            return {}
        return {
            key: value
            for key, value in state.items()
            if key in ('current', 'previous', 'pending', 'attempted')
            and isinstance(value, str)
            and ID_RE.fullmatch(value)
        }
    except (OSError, ValueError, UpdateError):
        return {}


def save_state(state, store=STORE):
    with tempfile.NamedTemporaryFile(dir=store, mode='w', delete=False, prefix='.state-') as file:
        tmp = Path(file.name)
        try:
            json.dump(state, file)
            file.flush()
            os.fsync(file.fileno())
            os.replace(tmp, store / 'state.json')
            fd = os.open(store, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        finally:
            tmp.unlink(missing_ok=True)


def stage(repo, tag, *, store=STORE, trust=TRUST, reader=fetch, current_version=APP_VERSION):
    if not REPO_RE.fullmatch(repo) or not TAG_RE.fullmatch(tag):
        raise UpdateError('Invalid release selection')
    if tag.removeprefix('v') == current_version:
        raise UpdateError('This Marquee version is already installed')
    store.mkdir(mode=0o700, parents=True, exist_ok=True)
    root = f'https://github.com/{repo}/releases/download/{urllib.parse.quote(tag, safe="")}/'
    with tempfile.TemporaryDirectory(dir=store, prefix='.download-') as tmp:
        work = Path(tmp)
        product = work / 'download'
        product.mkdir()
        archive = reader(root + ZIP, MAX_ZIP)
        for file, body in ((ZIP, archive), (SIG, reader(root + SIG, 64))):
            with (product / file).open('wb') as target:
                target.write(body)
                target.flush()
                os.fsync(target.fileno())
        dest = work / 'verify'
        dest.mkdir()
        verified_copy(product, dest, trust, tag)
        package_id = hashlib.sha256(archive).hexdigest()
        target = store / package_id
        if not target.exists():
            os.rename(product, target)
        state = load_state(store)
        previous_pending = state.get('pending')
        state['pending'] = package_id
        state.pop('attempted', None)
        save_state(state, store)
        if previous_pending and previous_pending not in state.values():
            shutil.rmtree(store / previous_pending, ignore_errors=True)
    return package_id
