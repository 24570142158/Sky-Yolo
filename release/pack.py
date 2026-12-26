"""Build the module and full Windows distributions from a Sky-Yolo checkout."""
from hashlib import sha256
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from model_assets import ORIGINAL, RGB_MODEL, RGB_SHA, SOURCE_SHA, model_path


def copy_file(source, dest):
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, dest)


def build_module(folder):
    for path, digest in [(ORIGINAL, SOURCE_SHA), (RGB_MODEL, RGB_SHA)]:
        if path == RGB_MODEL:
            model_path(path.name)
        if not path.is_file() or sha256(path.read_bytes()).hexdigest() != digest:
            raise SystemExit(f'Restore the matching eight-class model: {path.name}')
        copy_file(path, folder / path.name)
    for name in ('detect.py', 'dxgi.py', 'model_assets.py', 'targets.py', 'window.py',
                 'yolo_runtime.py', 'LICENSE'):
        copy_file(ROOT / name, folder / name)
    copy_file(ROOT / 'release/Module.md', folder / 'README.md')
    copy_file(ROOT / 'release/LICENSE-AGPL-3.0.txt', folder / 'LICENSE-AGPL-3.0.txt')
    deps = (ROOT / 'environment.yml').read_text(encoding='utf-8').splitlines(keepends=True)
    module_deps = ''.join(line for line in deps if not line.strip().startswith('- wgc-python=='))
    (folder / 'environment.yml').write_text(module_deps, encoding='utf-8')


def add_standalone(folder):
    # Copy only source-controlled inputs, then compile outside the checkout.
    tracked = subprocess.check_output(
        ['git', 'ls-files', '-z', '--', 'standalone', 'docs', 'start.bat', 'README.md', 'environment.yml'],
        cwd=ROOT).decode('utf-8').split('\0')
    for name in filter(None, tracked):
        copy_file(ROOT / name, folder / name)
    with tempfile.TemporaryDirectory() as temp:
        build = Path(temp) / 'standalone'
        shutil.copytree(folder / 'standalone', build)
        for project, output in [('ui', 'SkyYolo.exe'), ('trt', 'trt/capture.dll')]:
            subprocess.run(['cmd.exe', '/d', '/c', 'build.cmd'], cwd=build / project, check=True)
            copy_file(build / output, folder / 'standalone' / output)


def publish(package, out):
    # A Windows temporary directory can give its files an owner-only ACL.
    # Create the final copy under dist so the output inherits that folder's ACL.
    with tempfile.NamedTemporaryFile(dir=out, delete=False) as dest:
        with package.open('rb') as src:
            shutil.copyfileobj(src, dest)
    Path(dest.name).replace(out / package.name)


def pack(folder, name):
    path = folder.parent / f'SkyYolo-{name}.zip'
    with ZipFile(path, 'w', ZIP_DEFLATED, compresslevel=9) as archive:
        for file in sorted(folder.rglob('*')):
            if file.is_file():
                archive.write(file, file.relative_to(folder.parent))
    with ZipFile(path) as archive:
        if archive.testzip() is not None:
            raise RuntimeError(f'Invalid archive: {path.name}')
    return path


if __name__ == '__main__':
    out = ROOT / 'dist' / 'v2.0.0'
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as work:
        folder = Path(work) / 'yolo'
        build_module(folder)
        module = pack(folder, 'Module')
        add_standalone(folder)
        full = pack(folder, 'Full')
        for package in (module, full):
            print(sha256(package.read_bytes()).hexdigest(), package.name)
            publish(package, out)
