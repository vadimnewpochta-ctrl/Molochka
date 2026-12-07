"""Заливка проекта на GitHub через REST API — без git и без установки пакетов.

Использование:
    set GITHUB_TOKEN=github_pat_...
    python scripts/push_github.py vadimnewpochta-ctrl/Molochka main

Токен: fine-grained, Repository access -> только этот репозиторий,
Permissions -> Contents: Read and write. После заливки токен можно отозвать.
"""
from __future__ import annotations

import base64
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
EXCLUDE_DIRS = {
    ".venv", ".git", "pgdata", "backups", "logs", "dist", "__pycache__",
    ".pytest_cache", ".pip-tmp", ".tmp", ".test_db", "exports", "1c_base", ".tools", "dist",
    ".build", ".verify", ".archive_tmp", "Переписка",
}
EXCLUDE_FILES = {".env", ".test_db", "ref_appendices.docx"}
EXCLUDE_SUFFIXES = {".pyc", ".dump", ".db", ".exe", ".zip", ".msi", ".zstd"}


def collect_files() -> list[Path]:
    files: list[Path] = []
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        parts = set(path.relative_to(ROOT).parts)
        if parts & EXCLUDE_DIRS:
            continue
        if path.name in EXCLUDE_FILES or path.suffix in EXCLUDE_SUFFIXES:
            continue
        files.append(path)
    return sorted(files)


def main() -> int:
    if len(sys.argv) < 2:
        print("Укажите репозиторий: python scripts/push_github.py owner/repo [branch]")
        return 1
    repo = sys.argv[1]
    branch = sys.argv[2] if len(sys.argv) > 2 else "main"
    token = os.getenv("GITHUB_TOKEN", "").strip()
    if not token:
        print("Не задан GITHUB_TOKEN")
        return 1

    api = f"https://api.github.com/repos/{repo}"
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    client = httpx.Client(headers=headers, timeout=60)

    info = client.get(api)
    if info.status_code != 200:
        print("Репозиторий недоступен:", info.status_code, info.text[:200])
        return 1
    print("репозиторий:", info.json()["full_name"], "| ветка:", branch)

    head_sha = None
    ref = client.get(f"{api}/git/ref/heads/{branch}")
    if ref.status_code == 200:
        head_sha = ref.json()["object"]["sha"]
        print("текущий коммит:", head_sha[:10])

    files = collect_files()
    print(f"файлов к загрузке: {len(files)}")

    def upload(path: Path) -> dict:
        content = base64.b64encode(path.read_bytes()).decode()
        for attempt in range(4):
            time.sleep(0.8)
            response = client.post(f"{api}/git/blobs",
                                   json={"content": content, "encoding": "base64"})
            if response.status_code == 201:
                return {
                    "path": str(path.relative_to(ROOT)).replace("\\", "/"),
                    "mode": "100644",
                    "type": "blob",
                    "sha": response.json()["sha"],
                }
            time.sleep(3 + attempt * 3)
        raise RuntimeError(f"не удалось загрузить {path}: {response.status_code} {response.text[:120]}")

    entries = []
    with ThreadPoolExecutor(max_workers=1) as pool:
        for index, entry in enumerate(pool.map(upload, files), start=1):
            entries.append(entry)
            if index % 25 == 0:
                print(f"  загружено {index}/{len(files)}")

    tree_payload: dict = {"tree": entries}
    if head_sha:
        tree_payload["base_tree"] = client.get(f"{api}/git/commits/{head_sha}").json()["tree"]["sha"]
    tree = client.post(f"{api}/git/trees", json=tree_payload)
    if tree.status_code != 201:
        print("дерево:", tree.status_code, tree.text[:300])
        return 1
    tree_sha = tree.json()["sha"]

    commit_payload: dict = {
        "message": "Учёт поставок сырья: приложение, тесты, документация, развёртывание",
        "tree": tree_sha,
    }
    if head_sha:
        commit_payload["parents"] = [head_sha]
    commit = client.post(f"{api}/git/commits", json=commit_payload)
    if commit.status_code != 201:
        print("коммит:", commit.status_code, commit.text[:300])
        return 1
    commit_sha = commit.json()["sha"]

    if head_sha:
        update = client.patch(f"{api}/git/refs/heads/{branch}", json={"sha": commit_sha, "force": True})
    else:
        update = client.post(f"{api}/git/refs", json={"ref": f"refs/heads/{branch}", "sha": commit_sha})
    if update.status_code not in (200, 201):
        print("ветка:", update.status_code, update.text[:300])
        return 1

    print("готово:", f"https://github.com/{repo}/tree/{branch}")
    print("коммит:", commit_sha)
    return 0


if __name__ == "__main__":
    sys.exit(main())
