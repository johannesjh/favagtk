#!/usr/bin/env -S uv run --script
# /// script
# dependencies = ["req2flatpak>=0.5"]
# ///
"""Regenerate everything in requirements/ from the runtime."""

import dataclasses
import json
import os
import re
import subprocess
from pathlib import Path

import req2flatpak as r2f

os.chdir(Path(__file__).resolve().parent)
with open("../org.gnome.gitlab.johannesjh.favagtk.json") as manifest:
    version = json.load(manifest)["runtime-version"]

# 1. read the platforms from the runtimes (aarch64 via qemu)
platforms = [
    r2f.PlatformFactory.from_flatpak_runtime(f"org.gnome.Platform/{arch}/{version}")
    for arch in ["x86_64", "aarch64"]
]
for p in platforms:
    Path(f"gnome-platform-{p.arch}.json").write_text(
        json.dumps(dataclasses.asdict(p), indent=2) + "\n"
    )
p = platforms[0]
pkgs = "".join(
    f"{n}=={v}\n" for n, v in sorted(p.installed_packages.items()) if n != "setuptools"
)
Path("gnome-platform.txt").write_text(
    f"# from {p.runtime}\n" + re.sub(r"(?m)^(mako==.*)\.dev\d*$", r"\1", pkgs)
)
print("Wrote updated gnome-platform.txt")

# 2. resolve (uv knows manylinux up to 2_40, the runtime has glibc 2.44)
subprocess.run(
    ["uv", "pip", "compile", "--upgrade", "app.in", "-o", "app.txt"]
    + ["--python-version", ".".join(p.python_version[:2])]
    + ["--python-platform", "x86_64-manylinux_2_40"],
    check=True,
)
print("Ran uv pip compile")

# 3. generate the flatpak-builder module
reqs = r2f.RequirementsFilter.omit_installed(
    r2f.RequirementsParser.parse_file("app.txt"), p
)
downloads = {
    r2f.DownloadChooser.wheel_or_sdist(release, platform)
    for release in r2f.PypiClient.get_releases(reqs)
    for platform in platforms
}
r2f.FlatpakGenerator.write_build_module_as_json("app.json", reqs, downloads)
with Path("app.json").open("a") as f:
    f.write("\n")
print("Wrote updated app.json")

