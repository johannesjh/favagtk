# Favagtk's Flatpak Build

favagtk's flatpak build includes several modules to build and install all the dependencies that are required for favagtk.

- Flatpak build manifest, see `org.gnome.gitlab.johannesjh.favagtk.json`

- Python packages

  - The python dependencies of favagtk itself are declared in `requirements/app.in`.
  - `requirements/update.py` regenerates everything else from the flatpak runtime `org.gnome.Platform`. It is run with `just update-requirements`. It uses [uv](https://docs.astral.sh/uv/) to freeze python dependencies, and [req2flatpak](https://github.com/johannesjh/req2flatpak) to generate a flatpak build module for the python packages.
  - Generated files, which should not be edited manually:
    - `gnome-platform-x86_64.json` and `gnome-platform-aarch64.json` describe the python environment of the runtime (python version, compatible wheel tags, installed packages). `update.py` reads them from the installed runtimes, the aarch64 one via qemu.
    - `gnome-platform.txt` lists the python packages that ship with the runtime. They are used as constraints when resolving `app.in`.
    - `app.txt` lists the frozen dependencies.
    - `app.json` is the flatpak build module. It omits packages that the runtime already provides.


## Updating Dependency Versions

To update required dependency versions:

1. Update the version of `org.gnome.Platform` in the flatpak build manifest `org.gnome.gitlab.johannesjh.favagtk.json` (the `runtime-version`, which is the only place `update.py` reads) and in `.gitlab-ci.yml`.
2. Install that runtime version for `x86_64` and `aarch64`, e.g., `flatpak install --user org.gnome.Platform/aarch64/51`.
3. While you are at it, upgrade `pre-commit`, e.g., by executing `uv tool upgrade pre-commit`.
4. Update the list of additional python packages that are needed by favagtk by manually editing `app.in`.
5. Run `just update-requirements`. This probes the runtime, resolves python dependencies and regenerates `app.json`.


To update the blueprint compiler:

1. Check what version of blueprint is included in your target platform. E.g., `flatpak run org.gnome.Platform -c "blueprint-compiler --version"`.
2. Update the version of blueprint in the meson subproject, in `subprojects/blueprint-compiler.wrap`.
3. Optionally, in case you want to / or need to include a different version of blueprint than what is shipped with the target platform version, then edit `requirements/blueprint-compiler.json` and include this flatpak build module in the beginning of the flatpak build.

...then build and test favagtk.

