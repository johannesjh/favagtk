# file_open_dialog.py
#
# Copyright 2022 johannesjh
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <http://www.gnu.org/licenses/>.

import gi

gi.require_versions({"Gtk": "4.0"})
from gi.repository import Gio, Gtk


class FileOpenDialog(Gtk.FileDialog):
    """File-Open Dialog for choosing a beancount file."""

    def __init__(self, *args, **kwargs):
        kwargs = {"title": "Open Beancount Files", "modal": True, **kwargs}
        super().__init__(*args, **kwargs)

        beancount = Gtk.FileFilter(
            name="Beancount files",
            patterns=["*.bean", "*.beancount"],
            mime_types=["text/x.beancount"],
        )
        plain = Gtk.FileFilter(name="Plaintext files", mime_types=["text/plain"])
        anything = Gtk.FileFilter(name="Any files", patterns=["*"])

        filters = Gio.ListStore(item_type=Gtk.FileFilter)
        for file_filter in (beancount, plain, anything):
            filters.append(file_filter)

        self.set_filters(filters)
        self.set_default_filter(beancount)
