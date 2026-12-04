"""Publish a validated patch distribution from the repository's default branch."""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import zipfile
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from menu_texture import rebuild as rebuild_menu
from native_package import MENU_PATH, MENU_SHA256, stream_hash, write_native_zip
from package import fingerprint
from toolkit import RESOURCE_TYPES, original_at, parse_json, read_json
from talk import digest

VERSION = re.compile(r"v1\.0\.(0|[1-9][0-9]*)")
ASSET = "PTBR.zip"
CATEGORIES = {"talk": "Diálogos", "skit": "Conversas especiais", "database": "Textos e sistemas do jogo"}


class GitHub:
    def __init__(self, repository, token, opener=urlopen):
        if not re.fullmatch(r"[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+", repository):
            raise ValueError("identificador de repositório inválido")
        self.repository = repository
        self.base = f"https://api.github.com/repos/{repository}"
        self.token = token
        self.opener = opener

    def request(self, method, resource, data=None, *, missing=False):
        is_upload = isinstance(data, bytes)
        url = resource if is_upload else self.base + resource
        if is_upload:
            parsed = urlsplit(url)
            if (parsed.scheme, parsed.netloc) != ("https", "uploads.github.com") or not re.fullmatch(
                re.escape(f"/repos/{self.repository}/releases/") + r"[0-9]+/assets", parsed.path
            ) or parsed.query != f"name={ASSET}" or parsed.fragment:
                raise ValueError("URL de upload inesperada")
        if data is not None and not is_upload:
            data = json.dumps(data).encode("utf-8")
        request = Request(url, method=method, data=data, headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {self.token}",
            "X-GitHub-Api-Version": "2026-03-10",
            "Content-Type": "application/zip" if is_upload else "application/json",
        })
        try:
            with self.opener(request, timeout=60) as response:
                return json.load(response)
        except HTTPError as error:
            error.close()
            if missing and error.code == 404:
                return None
            raise ValueError(f"GitHub {method} {resource}: HTTP {error.code}") from error

    def releases(self):
        releases = []
        for index in range(1, 101):
            page = self.request("GET", f"/releases?per_page=100&page={index}")
            releases.extend(page)
            if len(page) < 100:
                return releases
        raise ValueError("histórico de releases excede o limite de consulta")


def notes(repository, tag, current, previous, previous_tag, installer_changed=False):
    web = f"https://github.com/{repository}"
    lines = [
        f"## Disgaea 5 Complete em português brasileiro · {tag}", "",
        f"[Baixar PTBR.zip]({web}/releases/download/{tag}/{ASSET})", "",
        "## O que mudou", "",
    ]
    for name, patch in current.items():
        old = previous.get(name, {}).get("edits", {})
        new = patch["edits"]
        added = new.keys() - old.keys()
        removed = old.keys() - new.keys()
        changed = [key for key in new.keys() & old.keys() if new[key] != old[key]]
        if added or removed or changed:
            lines.append(f"- {CATEGORIES[name]}: {len(added)} novos, {len(changed)} revisados, {len(removed)} removidos.")
        elif previous and patch["source"] != previous[name]["source"]:
            lines.append(f"- {CATEGORIES[name]}: reconstrução atualizada, com os textos preservados.")
    if installer_changed:
        lines.append("- Texturas do menu principal atualizadas.")
    if previous_tag:
        lines.extend(("", f"[Comparar versões]({web}/compare/{previous_tag}...{tag})"))
    lines.extend((
        "", "## Instalação", "",
        "Extraia PTBR.zip e copie a pasta Data para a instalação para PC. Faça backup dos arquivos que serão substituídos.",
        f"[Instruções de instalação]({web}/blob/{tag}/README.md#instalação)",
        "", "[Comunidade Vai Brasil](https://discord.gg/uFEwSMwUYb)",
    ))
    return "\n".join(lines) + "\n"


def same_content(previous, current):
    return previous.keys() == current.keys() and all(
        previous[name].get(field) == current[name].get(field)
        for name in current for field in ("source", "edits")
    )


def check_asset(asset, data):
    if (asset["name"] != ASSET or asset["state"] != "uploaded"
            or asset["digest"] != "sha256:" + digest(data) or asset["size"] != len(data)):
        raise ValueError("asset publicado diverge do ZIP validado")


def publish(api, commit, data, patches, get_previous, is_ancestor, is_current, installer_digest=None):
    if not re.fullmatch(r"[a-f0-9]{40}", commit):
        raise ValueError("commit de publicação inválido")
    if not is_current():
        raise ValueError("o commit de publicação já foi substituído no branch principal")
    releases = [item for item in api.releases() if VERSION.fullmatch(item["tag_name"])]
    published = sorted((item for item in releases if not item["draft"]),
                       key=lambda item: int(item["tag_name"].rsplit(".", 1)[1]))
    latest = published[-1] if published else None
    prior_tag = latest["tag_name"] if latest else None
    previous = {}
    installer_changed = False
    if latest:
        ref = api.request("GET", f"/git/ref/tags/{prior_tag}")
        if ref["object"]["type"] != "commit" or not is_ancestor(ref["object"]["sha"], commit):
            raise ValueError("a release anterior não pertence ao histórico do build")
        previous, prior_archive, prior_installer = get_previous(prior_tag)
        installer_changed = installer_digest != prior_installer
        assets = api.request("GET", f"/releases/{latest['id']}/assets?per_page=100")
        if len(assets) != 1:
            raise ValueError("a release anterior tem inventário de assets inesperado")
        check_asset(assets[0], prior_archive)
        if same_content(previous, patches) and not installer_changed:
            return prior_tag
    version = 0 if prior_tag is None else int(prior_tag.rsplit(".", 1)[1]) + 1
    tag = f"v1.0.{version}"
    drafts = [item for item in releases if item["draft"]]
    if len(drafts) > 1 or any(item["tag_name"] != tag or item["target_commitish"] != commit for item in drafts):
        raise ValueError("há um rascunho incompatível com a publicação atual")
    existing_tag = api.request("GET", f"/git/ref/tags/{tag}", missing=True)
    if existing_tag and (existing_tag["object"]["type"] != "commit" or existing_tag["object"]["sha"] != commit):
        raise ValueError(f"a tag {tag} já pertence a outro commit")
    body = notes(api.repository, tag, patches, previous, prior_tag, installer_changed)
    if drafts:
        release, = drafts
    else:
        release = api.request("POST", "/releases", {
            "tag_name": tag, "target_commitish": commit, "name": tag, "body": body, "draft": True,
        })
    assets_path = f"/releases/{release['id']}/assets?per_page=100"
    assets = api.request("GET", assets_path)
    if not assets:
        upload = release["upload_url"].split("{", 1)[0] + f"?name={ASSET}"
        api.request("POST", upload, data)
        assets = api.request("GET", assets_path)
    if len(assets) != 1:
        raise ValueError("o rascunho deve conter exatamente PTBR.zip")
    check_asset(assets[0], data)
    if not is_current():
        raise ValueError("o branch principal avançou. O ZIP permanece no rascunho")
    result = api.request("PATCH", f"/releases/{release['id']}", {"draft": False, "body": body})
    if result["draft"] or result["tag_name"] != tag:
        raise ValueError("a publicação não foi confirmada pelo GitHub")
    ref = api.request("GET", f"/git/ref/tags/{tag}")
    if ref["object"]["type"] != "commit" or ref["object"]["sha"] != commit:
        raise ValueError("a tag publicada diverge do commit validado")
    assets = api.request("GET", assets_path)
    if len(assets) != 1:
        raise ValueError("a release publicada tem inventário inesperado")
    check_asset(assets[0], data)
    return tag


def git(*args):
    return subprocess.check_output(["git", *args])


CHECKPOINTS = Path("translation-work/checkpoints")
# Native character selection pages. Their order and padding are data.
PRESERVED = {"database": frozenset(
    f"db:StringListDataBase.dat:{number}:text" for number in range(14000, 14101)
)}


def checkpoint_status(inventory, read):
    approved = {}
    pending = {}
    for name, expected in inventory["resources"].items():
        preserved = PRESERVED.get(name, frozenset())
        required = expected["entries"] - len(preserved)
        try:
            checkpoint = read(name)
        except FileNotFoundError:
            pending[name] = required
            continue
        if set(checkpoint) != {"source", "entries"} or checkpoint["source"] != expected["source"]:
            raise ValueError(f"checkpoint incompatível: {name}")
        entries = checkpoint["entries"]
        if not isinstance(entries, dict) or len(entries) > required or entries.keys() & preserved:
            raise ValueError(f"inventário de traduções inválido: {name}")
        if len(entries) == required:
            if fingerprint(entries.keys() | preserved) != expected["membership"]:
                raise ValueError(f"conjunto de IDs divergente: {name}")
            approved[name] = checkpoint
        else:
            pending[name] = required - len(entries)
    return approved, pending


def prepare_archive(approved, archive, fetch_lfs=False):
    expected_menu = read_json(Path(__file__).with_name("menu-release.json"))["sha256"]
    if expected_menu != MENU_SHA256:
        raise ValueError("inventário do menu diverge do reconstrutor")
    if fetch_lfs:
        subprocess.run(["git", "lfs", "pull", "--include=EN/" + MENU_PATH], check=True)
    originals = Path("EN")
    patches = {}
    for name, checkpoint in approved.items():
        adapter = RESOURCE_TYPES[name]
        _, raw = original_at(originals, adapter.native_path)
        if digest(raw) != checkpoint["source"]:
            raise ValueError(f"recurso original divergente: {name}")
        native = adapter(raw)
        edits = checkpoint["entries"]
        patches[name] = {"format": 1, "path": adapter.native_path, "source": checkpoint["source"],
                         "result": digest(native.rebuild(edits)), "edits": edits}
    with tempfile.TemporaryDirectory() as folder:
        menu = Path(folder) / "ANM_HI_EN.dat"
        rebuild_menu(originals / MENU_PATH, menu)
        write_native_zip(patches, originals, menu, archive, preserved=PRESERVED)
    return patches, expected_menu


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-only", type=Path, metavar="ZIP")
    args = parser.parse_args()
    inventory = read_json(Path(__file__).with_name("release-sources.json"))
    checkpoint_root = CHECKPOINTS / f"pc-{inventory['build']}"
    approved, pending = checkpoint_status(inventory, lambda name: read_json(checkpoint_root / f"{name}.json"))
    if pending:
        print("Entradas pendentes por recurso: " + json.dumps(pending, sort_keys=True))
        if args.build_only:
            raise SystemExit(1)
        return
    if args.build_only:
        prepare_archive(approved, args.build_only)
        return
    commit = os.environ["GITHUB_SHA"]
    api = GitHub(os.environ["GITHUB_REPOSITORY"], os.environ["GH_TOKEN"])
    branch = api.request("GET", "")["default_branch"]

    def current():
        ref = git("ls-remote", "--refs", "origin", f"refs/heads/{branch}").split()
        return bool(ref) and ref[0].decode("ascii") == commit

    def ancestor(parent, child):
        return subprocess.run(["git", "merge-base", "--is-ancestor", parent, child]).returncode == 0

    def previous(tag):
        metadata = parse_json(git("show", f"{tag}:translation-work/release-sources.json").decode("utf-8"))
        old_root = CHECKPOINTS / f"pc-{metadata['build']}"
        checkpoints, missing = checkpoint_status(metadata, lambda name: parse_json(
            git("show", f"{tag}:{(old_root / (name + '.json')).as_posix()}").decode("utf-8")
        ))
        if missing:
            raise ValueError(f"checkpoints incompletos na release {tag}")
        previous_menu_hash = parse_json(git("show", f"{tag}:translation-work/menu-release.json").decode("utf-8"))["sha256"]
        url = f"https://github.com/{api.repository}/releases/download/{tag}/{ASSET}"
        with urlopen(url, timeout=120) as response:
            data = response.read()
        with tempfile.TemporaryDirectory() as folder:
            archive = Path(folder) / ASSET
            archive.write_bytes(data)
            with zipfile.ZipFile(archive) as opened:
                if set(opened.namelist()) != {MENU_PATH, *(adapter.native_path for adapter in RESOURCE_TYPES.values())}:
                    raise ValueError(f"inventário inesperado na release {tag}")
                with opened.open(MENU_PATH) as member:
                    if stream_hash(member) != previous_menu_hash:
                        raise ValueError(f"menu divergente na release {tag}")
        return {name: {"source": value["source"], "edits": value["entries"]}
                for name, value in checkpoints.items()}, data, previous_menu_hash

    if not current():
        raise ValueError("o commit de publicação já foi substituído no branch principal")
    with tempfile.TemporaryDirectory() as folder:
        archive = Path(folder) / ASSET
        patches, menu_hash = prepare_archive(approved, archive, os.environ.get("GITHUB_ACTIONS") == "true")
        print(publish(api, commit, archive.read_bytes(), patches, previous, ancestor, current,
                      installer_digest=menu_hash))


if __name__ == "__main__":
    main()
