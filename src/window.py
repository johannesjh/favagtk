# window.py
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

import logging
import os
from collections.abc import Callable
from gettext import gettext as _
from pathlib import Path

import gi

gi.require_versions({"Adw": "1", "Gdk": "4.0", "Gtk": "4.0", "WebKit": "6.0"})


from gi.repository import Adw, Gdk, Gio, GLib, Gtk, WebKit

from . import PROFILE
from .file_open_dialog import FileOpenDialog
from .recents import RecentsPopover
from .server import Server
from .shortcuts import create_shortcuts_dialog

logger = logging.getLogger(__name__)
logger.setLevel(os.environ.get("LOGLEVEL", "DEBUG"))

ZOOM_STEPS = (0.5, 0.67, 0.8, 0.9, 1.0, 1.1, 1.2, 1.33, 1.5, 1.7, 2.0)


@Gtk.Template(resource_path="/io/github/johannesjh/favagtk/window.ui")
class FavagtkWindow(Gtk.ApplicationWindow):
    __gtype_name__ = "FavagtkWindow"

    # ui elements:
    header_bar = Gtk.Template.Child()
    primary_menu_button = Gtk.Template.Child()
    zoom_box = Gtk.Template.Child()
    zoom_label_button = Gtk.Template.Child()
    nav_box = Gtk.Template.Child()
    recents_popover: RecentsPopover = Gtk.Template.Child()
    search_bar = Gtk.Template.Child()
    search_entry = Gtk.Template.Child()
    stack = Gtk.Template.Child()
    start_view = Gtk.Template.Child()
    start_illustration = Gtk.Template.Child()
    loading_view = Gtk.Template.Child()
    error_view = Gtk.Template.Child()
    fava_view = Gtk.Template.Child()

    # webkit workaround from https://stackoverflow.com/a/60128243
    WebKit.WebView()
    webview = Gtk.Template.Child()

    def __init__(self, **kwargs):
        # Initialize the application window
        super().__init__(**kwargs)
        app = self.get_application()

        # set "devel" style class depending on build type
        if PROFILE == "devel":
            self.add_css_class("devel")

        # Initialize the fava server
        self.server = Server()
        self.server.connect("start", self.load_url)
        self.server.connect("error", self.show_error)

        # Show the start page's illustration in the current color scheme
        style_manager = Adw.StyleManager.get_default()
        style_manager.connect("notify::dark", self.update_start_illustration)
        self.update_start_illustration()

        # Configure the webkit widget
        settings = WebKit.Settings()
        settings.set_property("enable-developer-extras", True)
        settings.set_property("enable-back-forward-navigation-gestures", True)
        self.webview.set_settings(settings)
        self.webview.connect("load-changed", self.on_load_changed)
        self.webview.connect("load-failed", self.on_load_failed)
        self.webview.get_back_forward_list().connect("changed", self.update_navigation)

        # Configure actions
        action = Gio.SimpleAction(name="show-shortcuts")
        action.connect("activate", self.show_shortcuts)
        self.add_action(action)
        app.set_accels_for_action("win.show-shortcuts", ["<primary>question"])

        action = Gio.SimpleAction(name="open")
        action.connect("activate", self.show_file_open_dialog)
        self.add_action(action)
        app.set_accels_for_action("win.open", ["<primary>o"])

        action = Gio.SimpleAction.new("open_file", GLib.VariantType("s"))
        action.connect("activate", self.open_file_from_gvariant)
        self.add_action(action)

        action = Gio.SimpleAction(name="close")
        action.connect("activate", self.close_file_or_window)
        self.add_action(action)
        app.set_accels_for_action("win.close", ["<primary>w"])

        action = Gio.SimpleAction(name="search")
        action.set_enabled(False)
        action.connect("activate", self.search_start)
        self.add_action(action)
        # ctrl+f is not registered as an accelerator, see on_key_pressed

        action = Gio.SimpleAction(name="go-back")
        action.set_enabled(False)
        action.connect("activate", self.go_back)
        self.add_action(action)
        app.set_accels_for_action("win.go-back", ["<alt>Left"])

        action = Gio.SimpleAction(name="go-forward")
        action.set_enabled(False)
        action.connect("activate", self.go_forward)
        self.add_action(action)
        app.set_accels_for_action("win.go-forward", ["<alt>Right"])

        self.zoom_level = 1.0
        self.zoom_available = False
        for name, handler, accels in (
            (
                "zoom-in",
                self.zoom_in,
                ["<primary>plus", "<primary>equal", "<primary>KP_Add"],
            ),
            (
                "zoom-out",
                self.zoom_out,
                ["<primary>minus", "<primary>KP_Subtract"],
            ),
            ("zoom-reset", self.zoom_reset, ["<primary>0", "<primary>KP_0"]),
        ):
            action = Gio.SimpleAction(name=name)
            action.set_enabled(False)
            action.connect("activate", handler)
            self.add_action(action)
            app.set_accels_for_action(f"win.{name}", accels)

        # zoom controls in the primary menu
        self.primary_menu_button.get_popover().add_child(self.zoom_box, "zoom")

        # ctrl+scroll zooms the page, the capture phase is needed because
        # the webview would otherwise consume the scroll events
        scroll = Gtk.EventControllerScroll(
            flags=Gtk.EventControllerScrollFlags.VERTICAL
            | Gtk.EventControllerScrollFlags.DISCRETE
        )
        scroll.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        scroll.connect("scroll", self.on_scroll)
        self.add_controller(scroll)

        # ctrl+f: let the web page handle it first (e.g. fava's editor search),
        # and only open favagtk's search bar if the page does not handle it
        self.search_trigger = Gtk.ShortcutTrigger.parse_string("<primary>f")
        self.forwarded_key = None
        key = Gtk.EventControllerKey()
        key.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        key.connect("key-pressed", self.on_key_pressed)
        self.add_controller(key)

        action = Gio.SimpleAction.new_stateful(
            name="search_toggle",
            parameter_type=None,
            state=GLib.Variant.new_boolean(False),
        )
        action.set_enabled(False)
        action.connect("change-state", self.search_toggle)
        self.add_action(action)

        # handle the window's close button
        self.connect("close-request", self.close_window)

        # setup the search bar
        # note, this is a workaround for finding the search entry widget:
        # `self.search_entry = Gtk.Template.Child()` does not work, neither does
        # `self.get_template_child(Gtk.SearchEntry, "search_entry")`.
        self.search_entry = find_child(
            self.search_bar, lambda widget: isinstance(widget, Gtk.SearchEntry)
        )  # type: Gtk.SearchEntry
        assert self.search_entry is not None

        self.search_entry.connect("next-match", self.search_next)
        self.search_entry.connect("previous-match", self.search_previous)
        self.search_entry.connect("changed", self.search_changed)
        self.search_entry.connect("stop-search", self.search_stop)

        # load settings
        self.settings = Gio.Settings(schema_id="org.gnome.gitlab.johannesjh.favagtk")
        self.settings.bind(
            "window-width", self, "default-width", Gio.SettingsBindFlags.DEFAULT
        )
        self.settings.bind(
            "window-height", self, "default-height", Gio.SettingsBindFlags.DEFAULT
        )
        self.settings.bind(
            "window-maximized", self, "maximized", Gio.SettingsBindFlags.DEFAULT
        )
        self.set_zoom(self.settings.get_double("zoom-level"), save=False)
        if last_opened_file := self.settings.get_string("last-opened"):
            self.open_file(last_opened_file)

    def update_start_illustration(self, *args):
        """Shows the start page's illustration for the light or dark color scheme"""
        variant = "dark" if Adw.StyleManager.get_default().get_dark() else "light"
        self.start_illustration.set_paintable(
            Gtk.Svg.new_from_resource(
                f"/io/github/johannesjh/favagtk/start-{variant}.svg"
            )
        )

    def show_shortcuts(self, *args):
        """Handler for the show-shortcuts action."""
        create_shortcuts_dialog().present(self)

    def show_file_open_dialog(self, *args):
        """
        Handler for the open action.
        Shows the file open dialog and opens the requested beancount file.
        """
        self.recents_popover.popdown()  # hides the popover
        dialog = FileOpenDialog()

        def on_finish(dialog, result):
            try:
                file = dialog.open_finish(result)
            except GLib.Error as e:
                # the user dismissed the dialog, or the dialog failed
                if not e.matches(Gtk.DialogError.quark(), Gtk.DialogError.DISMISSED):
                    logger.warning(f"File open dialog failed: {e.message}")
                return
            logger.info(f"User chose file {file.get_path()}.")
            self.open_file(file)

        dialog.open(self, None, on_finish)

    def open_file_from_gvariant(self, _action, gvariant):
        self.recents_popover.popdown()  # hides the popover
        self.open_file(Gio.File.new_for_uri(gvariant.get_string()))

    def open_file(self, file):
        """
        Opens a beancount file using fava.
        Note: A previously opened file will be closed without saving
        simply because the old server instance is discarded and a new
        instance is started for the new file.
        """
        # Verify that the file parameter is not None
        if file is None:
            logger.warning("File could not be opened because it was None.")
            return

        # Convert from Gio.File to str
        if isinstance(file, Gio.File):
            file = file.get_path()

        # Verify that the file exists
        file = Path(file)
        if not file.is_file():
            logger.warning(
                f"File {file} could not be opened because it does not exist."
            )
            return

        # Remember the file name
        self.beancount_file = str(file)

        # Show filename as the window's title
        self.set_property("title", str(file.name))

        # Adds to the list of recently used files
        Gtk.RecentManager().add_item(file.as_uri())

        # Show the loading page until the web page is displayed
        self.loading_view.set_title(_("Opening “{}”…").format(file.name))
        self.stack.set_visible_child(self.loading_view)
        self.set_navigation_visible(False)
        self.set_zoom_available(False)

        # Instructs the server to load the beancount file.
        # Note: The server will then emit a "start" signal.
        # The application window, when handling this signal, will
        # instruct the webkit webview to load the URL.
        self.server.start(str(file), self.settings.get_uint("server-port"))
        self.settings.set_uint("server-port", self.server.port)

    def load_url(self, _server, url):
        """Loads the URL in the webview. The page is shown once it has loaded."""
        self.webview.load_uri(url)

    def _is_loading_current_url(self):
        """Whether the loading page is shown and the webview shows the server's URL"""
        url = getattr(self.server, "url", None)
        uri = self.webview.get_uri() or ""
        return (
            self.stack.get_visible_child() is self.loading_view
            and url is not None
            and uri.startswith(url)
        )

    def on_load_changed(self, _webview, event):
        """Displays the fava page once the webview has finished loading it"""
        if event == WebKit.LoadEvent.FINISHED and self._is_loading_current_url():
            self.stack.set_visible_child(self.fava_view)
            self.set_navigation_visible(True)
            self.set_zoom_available(True)
            self.lookup_action("search").set_enabled(True)
            self.lookup_action("search_toggle").set_enabled(True)

    def on_load_failed(self, _webview, _event, failing_uri, error):
        """Displays the error page if the webview failed to load the fava page"""
        if self._is_loading_current_url():
            logger.warning(f"Loading {failing_uri} failed: {error.message}")
            self.show_error()
        return False

    def show_error(self, *args):
        """Displays the error page"""
        name = Path(getattr(self, "beancount_file", None) or "").name
        self.error_view.set_title(_("Could Not Open “{}”").format(name))
        self.stack.set_visible_child(self.error_view)
        self.set_navigation_visible(False)
        self.set_zoom_available(False)

    def search_toggle(self, action: Gio.SimpleAction, state):
        """
        Handler for the search_toggle action.
        Starts or stops the search.
        """
        if state:
            self.search_start()
        else:
            self.search_stop()

    def search_start(self, *args):
        """
        Handler for the search action, and also called directly.
        Displays the search bar, allowing the user to start searching.
        """
        self.lookup_action("search_toggle").set_state(GLib.Variant.new_boolean(True))
        self.search_bar.set_search_mode(True)
        self.search_entry.select_region(0, -1)
        self.search_entry.grab_focus()

    def search_changed(self, search_entry):
        """
        Handler for when the user typed a search term.
        Instructs the webkit webview to search for the term.
        """
        find_controller = self.webview.get_find_controller()
        find_options = (
            WebKit.FindOptions.CASE_INSENSITIVE | WebKit.FindOptions.WRAP_AROUND
        )
        find_controller.search(self.search_entry.get_text(), find_options, 32)

    def search_previous(self, *args):
        """
        Handler for the search field's "previous match" keyboard shortcut.
        Instructs the webkit webview to jump to the previous match.
        """
        find_controller = self.webview.get_find_controller()
        find_controller.search_previous()

    def search_next(self, *args):
        """
        Handler for the search field's "next match" keyboard shortcut.
        Instructs the webkit webview to jump to the next match.
        """
        find_controller = self.webview.get_find_controller()
        find_controller.search_next()

    def search_stop(self, *args):
        """
        Handler for the search field's "stop search" signal,
        also called directly.
        Instructs the webkit webview to stop searching
        and hides the search bar.
        """
        self.lookup_action("search_toggle").set_state(GLib.Variant.new_boolean(False))
        self.search_bar.set_search_mode(False)
        find_controller = self.webview.get_find_controller()  # type: WebKit.FindController
        find_controller.search_finish()
        self.search_entry.set_text("")
        self.webview.grab_focus()

    @staticmethod
    def nearest_zoom_index(level):
        """Index of the zoom step that is nearest to the given zoom level"""
        return min(range(len(ZOOM_STEPS)), key=lambda i: abs(ZOOM_STEPS[i] - level))

    def zoom_in(self, *args):
        self.set_zoom(
            ZOOM_STEPS[
                min(self.nearest_zoom_index(self.zoom_level) + 1, len(ZOOM_STEPS) - 1)
            ]
        )

    def zoom_out(self, *args):
        self.set_zoom(ZOOM_STEPS[max(self.nearest_zoom_index(self.zoom_level) - 1, 0)])

    def zoom_reset(self, *args):
        self.set_zoom(1.0)

    def set_zoom(self, level, save=True):
        """Zooms the webview to the zoom step nearest to the given level"""
        self.zoom_level = ZOOM_STEPS[self.nearest_zoom_index(level)]
        self.webview.set_zoom_level(self.zoom_level)
        self.zoom_label_button.set_label(f"{round(self.zoom_level * 100)}%")
        if save:
            self.settings.set_double("zoom-level", self.zoom_level)
        self.update_zoom_actions()

    def set_zoom_available(self, available):
        """Enables zoom controls only while the fava page is displayed"""
        self.zoom_available = available
        self.update_zoom_actions()

    def update_zoom_actions(self):
        """Enables the zoom actions, depending on the current zoom level"""
        index = self.nearest_zoom_index(self.zoom_level)
        self.lookup_action("zoom-in").set_enabled(
            self.zoom_available and index < len(ZOOM_STEPS) - 1
        )
        self.lookup_action("zoom-out").set_enabled(self.zoom_available and index > 0)
        self.lookup_action("zoom-reset").set_enabled(self.zoom_available)

    def on_key_pressed(self, controller, _keyval, keycode, _state):
        """
        Handles ctrl+f: the webview gets the key press first, so that the web
        page (e.g. the editor's own search in fava) can handle it. Only if the
        page does not handle it, favagtk's search bar is opened.

        Webkit handles key events asynchronously, i.e., we cannot ask the page
        right away whether it handled the key. Instead, webkit puts the very
        same event into the event queue again if the page did not handle it,
        so that it arrives here a second time.
        """
        # only ctrl+f is of interest, and only if a search is possible
        event = controller.get_current_event()
        if (
            self.search_trigger.trigger(event, False) != Gdk.KeyMatch.EXACT
            or not self.lookup_action("search").get_enabled()
        ):
            return False

        # first time: pass the key to the webview, and stop it here so that the
        # key is neither handled twice nor handled by favagtk (yet)
        key_id = (event.get_time(), keycode)
        if self.get_focus() is self.webview and self.forwarded_key != key_id:
            self.forwarded_key = key_id
            controller.forward(self.webview)
            return True

        # second time (the webpage did not handle the key), or the focus is not
        # in the webview (e.g. in the search entry): open the search bar
        self.forwarded_key = None
        self.search_start()
        return True

    def on_scroll(self, controller, _dx, dy):
        """Zooms the page when scrolling while the ctrl key is pressed"""
        state = controller.get_current_event_state()
        mods = state & Gtk.accelerator_get_default_mod_mask()
        if mods != Gdk.ModifierType.CONTROL_MASK or not self.zoom_available:
            return False
        self.activate_action("win.zoom-in" if dy < 0 else "win.zoom-out", None)
        return True

    def set_navigation_visible(self, visible):
        """Shows or hides the back and forward buttons"""
        self.nav_box.set_visible(visible)
        self.update_navigation()

    def update_navigation(self, *args):
        """
        Enables the go-back and go-forward actions, depending on whether the
        webview's history has a previous or next page of the current server.
        Entries from previously opened files (other servers) do not count.
        """
        history = self.webview.get_back_forward_list()
        url = getattr(self.server, "url", None)

        def reachable(item):
            return (
                item is not None and url is not None and item.get_uri().startswith(url)
            )

        can_go_back = reachable(history.get_back_item())
        can_go_forward = reachable(history.get_forward_item())
        self.lookup_action("go-back").set_enabled(can_go_back)
        self.lookup_action("go-forward").set_enabled(can_go_forward)

    def go_back(self, *args):
        self.webview.go_back()

    def go_forward(self, *args):
        self.webview.go_forward()

    def close_file_or_window(self, *args):
        """Closes currently opened file, or closes the window if no file is open"""
        if self.server.is_running():
            self.close_file()
        else:
            self.close_window()

    def close_file(self, *args):
        """Closes the currently opened beancount file"""

        # forget the file name
        self.beancount_file = None

        # stop showing filename and dirname in the headerbar
        self.set_property("title", "Fava")

        # cancel ongoing searches
        self.search_stop()
        self.lookup_action("search").set_enabled(False)
        self.lookup_action("search_toggle").set_enabled(False)
        self.stack.set_visible_child(self.start_view)
        self.set_navigation_visible(False)
        self.set_zoom_available(False)

        # stop the server
        self.server.stop()

    def close_window(self, *args):
        """Closes the window"""

        # remember last-opened file name in settings
        beancount_file = getattr(self, "beancount_file", "") or ""
        self.settings.set_string("last-opened", beancount_file)

        # close beancount file and stop web server
        self.close_file()

        # close the window
        app = self.get_application()
        app.remove_window(self)


def find_child(widget: Gtk.Widget, criterion: Callable) -> Gtk.Widget | None:
    """
    Helper function to search for a child widget.
    Returns first matching widget amongst the widget itself and its descendants.
    """
    # if the criterion matches to this widget, then we are done
    if criterion(widget):
        return widget

    # collect a list of all child widgets
    children = []
    try:
        children += widget.get_children()
    except AttributeError:
        pass
    try:
        children += [widget.get_child()]
    except AttributeError:
        pass

    # return the first match amongst children and their children:
    for child in children:
        result = find_child(child, criterion)
        if isinstance(result, Gtk.Widget):
            return result

    # otherwise return None
    return None
