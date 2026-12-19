#!/usr/bin/env python3
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


def github_json(url: str):
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "automatic-MorphePatcher/1.0",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    token = os.getenv("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def read_json(path: str, default):
    p = Path(path)
    if not p.exists():
        return default
    return json.loads(p.read_text(encoding="utf-8"))


def output(values: dict):
    out = os.getenv("GITHUB_OUTPUT")
    if not out:
        return
    with open(out, "a", encoding="utf-8") as f:
        for k, v in values.items():
            f.write(f"{k}={str(v).lower() if isinstance(v, bool) else v}\n")


def main():
    resolved = read_json("build/resolved.json", {})
    original = read_json("build/original.json", {})
    state = read_json("state-youtube-music.json", {})
    force = os.getenv("FORCE", "false").lower() == "true"

    current_patch_prerelease = bool(resolved.get("patch_prerelease"))
    youtube_music_changed = state.get("youtube_music_version") != resolved["youtube_music_version"]

    # A release can exist and be signed yet contain only universal patches:
    # an APK with a -BETA manifest suffix was previously built that way.
    # Do not reuse a published APK unless the previous build attested that
    # every selected patch was actually applied.
    current_release_tracked = state.get("release_tag") == resolved["release_tag"]
    selected_count = state.get("selected_patch_count")
    applied_count = state.get("applied_patch_count")
    patch_integrity_verified = (
        isinstance(selected_count, int)
        and not isinstance(selected_count, bool)
        and selected_count > 0
        and applied_count == selected_count
    )
    repair_unverified_patches = current_release_tracked and not patch_integrity_verified

    # Intermediate dev/prerelease bumps do not deserve a rebuild by themselves.
    # A stable Morphe patch release does: this covers dev -> release promotion as
    # well as stable hotfixes. If a dev release introduces a new supported
    # YouTube Music target, youtube_music_changed still triggers an immediate build.
    stable_patch_changed = (
        not current_patch_prerelease
        and resolved["patch_version"] != state.get("patch_version")
    )

    build_reason = None
    if force:
        build_reason = "force"
    elif youtube_music_changed:
        build_reason = "youtube_music_version_changed"
    elif stable_patch_changed:
        build_reason = "stable_patch_changed"
    elif repair_unverified_patches:
        build_reason = "repair_unverified_patches"

    changed = build_reason is not None

    repo = os.getenv("GITHUB_REPOSITORY", "")
    release_exists = False
    asset_exists = False
    if repo:
        tag = urllib.parse.quote(resolved["release_tag"], safe="")
        try:
            release = github_json(f"https://api.github.com/repos/{repo}/releases/tags/{tag}")
            release_exists = True
            uploaded_assets = {a["name"] for a in release.get("assets", [])
                               if a.get("state") == "uploaded" and a.get("size", 0) > 0}
            asset_exists = {resolved["asset_name"], "build-info.json"} <= uploaded_assets
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise

    # Build only for one of the explicit reasons above. Force always rebuilds;
    # otherwise an already-published matching asset is reused.
    if current_release_tracked and not asset_exists:
        build_reason = build_reason or "repair_missing_release_asset"
        changed = True
    needs_build = changed and (force or not asset_exists or repair_unverified_patches)
    needs_notify = changed

    output({
        "changed": changed,
        "needs_build": needs_build,
        "needs_notify": needs_notify,
        "release_exists": release_exists,
        "asset_exists": asset_exists,
        "youtube_music_changed": youtube_music_changed,
        "stable_patch_changed": stable_patch_changed,
        "repair_unverified_patches": repair_unverified_patches,
        "build_reason": build_reason or "none",
    })
    print(json.dumps({
        "resolved": {
            "youtube_music_version": resolved["youtube_music_version"],
            "patch_version": resolved["patch_version"],
            "patch_prerelease": current_patch_prerelease,
            "original_channel": original.get("channel"),
        },
        "state": state,
        "force": force,
        "youtube_music_changed": youtube_music_changed,
        "stable_patch_changed": stable_patch_changed,
        "repair_unverified_patches": repair_unverified_patches,
        "build_reason": build_reason,
        "changed": changed,
        "release_exists": release_exists,
        "asset_exists": asset_exists,
        "needs_build": needs_build,
        "needs_notify": needs_notify,
    }, indent=2))


if __name__ == "__main__":
    main()
