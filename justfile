manifest := "org.gnome.gitlab.johannesjh.favagtk.json"
app_id := "org.gnome.gitlab.johannesjh.favagtk"

# list recipes
default:
    @just --list

# lint the flatpak manifest, see https://github.com/flathub-infra/flatpak-builder-lint
lint:
    flatpak run --command=flatpak-builder-lint org.flatpak.Builder manifest {{manifest}} --exceptions

# build the flatpak into _build and _repo
build:
    flatpak-builder --verbose --force-clean --repo=_repo _build {{manifest}}

# run the app inside the build sandbox
run: build
    flatpak-builder --verbose --run _build {{manifest}} favagtk

# create favagtk.flatpak
dist: build
    flatpak build-bundle --verbose _repo favagtk.flatpak {{app_id}}

# regenerate everything in requirements/ from the flatpak runtime
update-requirements:
    uv run requirements/update.py

# build and install into the user installation
install:
    flatpak-builder --user --install --force-clean _build {{manifest}}
