#!/usr/bin/env python3
"""Resolve YouTube Music independently of the YouTube and TikTok states."""
import html
import json
import re
import sys
import urllib.error
import urllib.parse
from pathlib import Path
from resolve import (PATCH_REPO, DESKTOP_REPO, get_json, get_text, version_key,
                     latest_patch_release, latest_desktop_release, find_asset, write_output)

MUSIC_PACKAGE = "com.google.android.apps.youtube.music"

def parse_music_supported_versions(readme: str):
    # Match only the YouTube Music section.
    marker = re.search(r"<summary>📦 YouTube Music(?=&nbsp;|</summary>)", readme)
    start = marker.start() if marker else -1
    if start < 0:
        raise RuntimeError("YouTube Music section not found in Morphe README")
    end = readme.find("</details>", start)
    if end < 0:
        end = min(len(readme), start + 20000)
    block = html.unescape(readme[start:end])

    support_marker = "**🎯 Supported versions:**"
    s = block.find(support_marker)
    if s < 0:
        raise RuntimeError("Supported versions table not found in Morphe README")
    support_block = next((line for line in block[s:].splitlines() if line.strip().startswith("|")), "")

    found = []
    for m in re.finditer(r"(🧪\s*)?(\d+\.\d+\.\d+(?:-[A-Z]+)?)(?![\w.-])", support_block):
        version = m.group(2)
        found.append({
            "version": version,
            "channel": "experimental" if m.group(1) else "stable",
        })
    if not found:
        raise RuntimeError("No YouTube Music versions found in Morphe supported versions table")

    by_version = {}
    for item in found:
        old = by_version.get(item["version"])
        if old is None or item["channel"] == "experimental":
            by_version[item["version"]] = item
    return sorted(by_version.values(), key=lambda x: version_key(x["version"]), reverse=True)



def release_versions(release):
    tag = urllib.parse.quote(release["tag_name"], safe="")
    return parse_music_supported_versions(
        get_text(f"https://raw.githubusercontent.com/{PATCH_REPO}/{tag}/README.md")
    )


def choose_release(state, stable_release, latest_release, stable_versions, latest_versions):
    """Choose a new target or a newer stable patch, otherwise keep the published bundle."""
    previous = state.get("youtube_music_version")
    stable_target, latest_target = stable_versions[0], latest_versions[0]
    # Stable wins a tie, even if a dev release was published more recently.
    best_release, best_versions, best_target = stable_release, stable_versions, stable_target
    if version_key(latest_target["version"]) > version_key(stable_target["version"]):
        best_release, best_versions, best_target = latest_release, latest_versions, latest_target
    if not previous or version_key(best_target["version"]) > version_key(previous):
        return best_release, best_versions, best_target

    stable_version = stable_release["tag_name"].removeprefix("v")
    prior_patch = state.get("patch_version", "0.0.0")
    previous_stable = state.get("last_stable_patch_version") or (
        prior_patch if "-" not in prior_patch else "0.0.0"
    )
    compatible = next((v for v in stable_versions if v["version"] == previous), None)
    if compatible and version_key(stable_version) > version_key(previous_stable):
        return stable_release, stable_versions, compatible

    # Ignore dev-only increments, and never silently downgrade an existing target.
    # Preserve the exact published bundle and its release tag.
    prior_tag = "v" + prior_patch
    for release, versions in ((stable_release, stable_versions), (latest_release, latest_versions)):
        if release["tag_name"] == prior_tag:
            break
    else:
        release = get_json(f"https://api.github.com/repos/{PATCH_REPO}/releases/tags/{urllib.parse.quote(prior_tag, safe='')}")
        versions = release_versions(release)
    target = next((v for v in versions if v["version"] == previous), None)
    if target is None:
        raise RuntimeError(f"Published target {previous} is missing from its exact patch bundle {prior_tag}")
    return release, versions, target


def main():
    stable_release = get_json(f"https://api.github.com/repos/{PATCH_REPO}/releases/latest")
    latest_release = latest_patch_release(PATCH_REPO)
    state_path = Path("state-youtube-music.json")
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
    stable_versions = release_versions(stable_release)
    latest_versions = (stable_versions if latest_release["tag_name"] == stable_release["tag_name"]
                       else release_versions(latest_release))
    patch_release, versions, target = choose_release(
        state, stable_release, latest_release, stable_versions, latest_versions
    )
    patch_tag = patch_release["tag_name"]
    patch_version = patch_tag.removeprefix("v")
    patch_prerelease = bool(patch_release.get("prerelease"))
    patch_label = "latest dev" if patch_prerelease else "latest release"
    mpp_url = find_asset(
        patch_release,
        lambda n: n.endswith(".mpp") and "sources" not in n and "javadoc" not in n,
        "MPP asset",
    )


    desktop_release = latest_desktop_release(DESKTOP_REPO)
    desktop_version = desktop_release["tag_name"].removeprefix("v")
    desktop_jar_url = find_asset(
        desktop_release,
        lambda n: n.endswith("-all.jar"),
        "Morphe Desktop all-in-one JAR",
    )

    release_tag = f"youtube-music-{target['version']}-morphe-{patch_version}"
    asset_name = f"YouTube-Music-Morphe-{target['version']}-patches-{patch_version}.apk"

    last_stable = state.get('last_stable_patch_version', '0.0.0')
    if not patch_prerelease:
        last_stable = patch_version

    resolved = {
        "patch_repo": PATCH_REPO,
        "last_stable_patch_version": last_stable,
        "latest_stable_patch_version": stable_release["tag_name"].removeprefix("v"),
        "patch_tag": patch_tag,
        "patch_version": patch_version,
        "patch_prerelease": patch_prerelease,
        "patch_label": patch_label,
        "mpp_url": mpp_url,
        "youtube_music_package": MUSIC_PACKAGE,
        "youtube_music_version": target["version"],
        "morphe_target_channel": target["channel"],
        "morphe_supported_versions": versions,
        "desktop_repo": DESKTOP_REPO,
        "desktop_version": desktop_version,
        "desktop_jar_url": desktop_jar_url,
        "release_tag": release_tag,
        "asset_name": asset_name,
    }

    Path("build").mkdir(exist_ok=True)
    Path("build/resolved.json").write_text(json.dumps(resolved, indent=2) + "\n", encoding="utf-8")

    write_output({
        "patch_version": patch_version,
        "patch_tag": patch_tag,
        "patch_prerelease": patch_prerelease,
        "patch_label": patch_label,
        "mpp_url": mpp_url,
        "youtube_music_version": target["version"],
        "morphe_target_channel": target["channel"],
        "desktop_version": desktop_version,
        "desktop_jar_url": desktop_jar_url,
        "release_tag": release_tag,
        "asset_name": asset_name,
    })

    print(
        f"Morphe patches={patch_version} ({'prerelease' if patch_prerelease else 'stable'}), "
        f"YouTube Music={target['version']} ({target['channel']} in Morphe), "
        f"Desktop={desktop_version}"
    )


if __name__ == "__main__":
    try:
        main()
    except (urllib.error.URLError, RuntimeError, KeyError, ValueError) as e:
        print(f"resolve_music.py: {e}", file=sys.stderr)
        sys.exit(1)
