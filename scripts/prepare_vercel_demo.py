"""Build one allowlisted, self-contained Vercel demo deployment.

Run from anywhere: python scripts/prepare_vercel_demo.py
Deploy the resulting ignored .deploy/vercel-demo directory, never the repo root.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / '.deploy' / 'vercel-demo'
FILES = ('pyproject.toml', 'uv.lock')  # plus the backend package, which holds only app code


def prepare():
    DEST.mkdir(parents=True, exist_ok=True)
    # Preserve the existing CLI project link; refresh only generated artifacts.
    for child in DEST.iterdir():
        if child.name == '.vercel':
            continue
        if child.is_dir():
            shutil.rmtree(child)
        else:
            child.unlink()
    env = {**os.environ, 'VITE_DEMO_API_URL': '', 'VITE_DEMO': '1'}
    env.pop('VERCEL', None)  # This build intentionally uses a same-origin API.
    subprocess.run(['npm', 'run', 'build:demo'], cwd=ROOT / 'web', env=env, check=True)
    for name in FILES:
        shutil.copy2(ROOT / name, DEST / name)
    shutil.copytree(ROOT / 'backend', DEST / 'backend', ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    shutil.copytree(ROOT / 'web' / 'dist-demo', DEST / 'public')
    with (DEST / 'pyproject.toml').open('a') as manifest:
        manifest.write('\n[tool.vercel]\nentrypoint = "app:app"\n')
    index = (DEST / 'public' / 'index.html').read_text()
    (DEST / '.python-version').write_text('3.13\n')
    (DEST / 'app.py').write_text(
        '\"\"\"Same-origin demo; assets are served by Vercel CDN.\"\"\"\n'
        'from fastapi import HTTPException\nfrom fastapi.responses import HTMLResponse\nfrom backend.demo_server import app\n'
        f'INDEX_HTML = {index!r}\n'
        '@app.get("/")\ndef home():\n    return HTMLResponse(INDEX_HTML)\n'
        '@app.get("/{path:path}")\ndef frontend(path: str):\n'
        '    if path.split("/", 1)[0] == "api" or "." in path.rsplit("/", 1)[-1]:\n'
        '        raise HTTPException(404, "Not found")\n'
        '    return HTMLResponse(INDEX_HTML)\n'
    )
    (DEST / 'vercel.json').write_text(json.dumps({
        '$schema': 'https://openapi.vercel.sh/vercel.json',
        'framework': 'fastapi',
        'functions': {'app.py': {'maxDuration': 60}},
        # the site's old address (before the rename to Stock Model Lab) sends every page to the new one
        'redirects': [{'source': '/:path*', 'has': [{'type': 'host', 'value': 'stock-model-statement-lab.vercel.app'}],
                       'destination': 'https://stock-model-lab.vercel.app/:path*', 'permanent': True}],
        'headers': [{'source': '/(.*)', 'headers': [
            {'key': 'X-Content-Type-Options', 'value': 'nosniff'},
            {'key': 'Referrer-Policy', 'value': 'strict-origin-when-cross-origin'},
        ]}],
    }, indent=2) + '\n')
    (DEST / '.vercelignore').write_text('.venv\n__pycache__\n*.pyc\n.env*\n.gitignore\n')
    print(f'Prepared deployment: {DEST}')
    print('Includes only calculation modules, locked dependencies and compiled demo assets.')


if __name__ == '__main__':
    prepare()
