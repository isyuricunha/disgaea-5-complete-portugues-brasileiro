"""Publish a validated patch distribution from the repository's default branch."""

import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from package import (DISTRIBUTION_FILES, INSTALLER, read_directory, read_zip, verify_payload,
                     verify_release_inventory, zip_distribution)
from toolkit import read_json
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
        elif previous and patch != previous[name]:
            lines.append(f"- {CATEGORIES[name]}: reconstrução atualizada, com os textos preservados.")
    if installer_changed:
        lines.append("- Ferramenta de reconstrução atualizada.")
    if previous_tag:
        lines.extend(("", f"[Comparar versões]({web}/compare/{previous_tag}...{tag})"))
    lines.extend((
        "", "## Instalação", "",
        "O patch exige os arquivos originais da edição para PC. Faça backup antes de copiar os arquivos reconstruídos.",
        f"[Instruções de instalação]({web}/blob/{tag}/README.md#instalação)",
        "", "[Comunidade Vai Brasil](https://discord.gg/uFEwSMwUYb)",
    ))
    return "\n".join(lines) + "\n"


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
        if previous == patches and not installer_changed:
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


def main():
    api = GitHub(os.environ["GITHUB_REPOSITORY"], os.environ["GH_TOKEN"])
    commit = os.environ["GITHUB_SHA"]
    info = api.request("GET", "")
    branch = info["default_branch"]

    def current():
        ref = git("ls-remote", "--refs", "origin", f"refs/heads/{branch}").split()
        return bool(ref) and ref[0].decode("ascii") == commit

    def ancestor(parent, child):
        return subprocess.run(["git", "merge-base", "--is-ancestor", parent, child]).returncode == 0

    def previous(tag):
        url = f"https://github.com/{api.repository}/releases/download/{tag}/{ASSET}"
        with urlopen(url, timeout=60) as response:
            data = response.read()
        expected = {name: git("show", f"{tag}:PTBR/{name}") for name in DISTRIBUTION_FILES}
        with tempfile.TemporaryDirectory() as folder:
            archive = Path(folder) / ASSET
            archive.write_bytes(data)
            if read_zip(archive) != expected:
                raise ValueError(f"o ZIP publicado diverge da árvore Git em {tag}")
        return verify_payload(expected), data, digest(expected[INSTALLER])

    with tempfile.TemporaryDirectory() as folder:
        source = Path("PTBR")
        archive = Path(folder) / ASSET
        payload = read_directory(source)
        patches = verify_release_inventory(payload, read_json(Path(__file__).with_name("release-sources.json")))
        zip_distribution(source, archive)
        print(publish(api, commit, archive.read_bytes(), patches, previous, ancestor, current,
                      installer_digest=digest(payload[INSTALLER])))


if __name__ == "__main__":
    main()
