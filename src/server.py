# server.py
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

import http.client
import logging
import multiprocessing
import os
import socket
import time
import urllib.request
from threading import Thread
from typing import ClassVar
from urllib.error import HTTPError, URLError

from gi.repository import GLib, GObject

logger = logging.getLogger(__name__)
logger.setLevel(os.environ.get("LOGLEVEL", "INFO"))


def _run_fava(file, host, port):
    """
    Runs fava's web server. This is a module-level function so that it can be
    pickled, which is required for the "spawn" and "forkserver" start methods
    (the default on Linux since python 3.14).
    """
    from fava.application import app

    app.config["BEANCOUNT_FILES"] = [file]
    app.run(host=host, port=port, debug=False, use_reloader=False)


class Server(GObject.GObject):
    """
    Fava's web application and web server running in a separate process,
    provided as GObject with start and stop signals.
    """

    def __init__(self):
        GObject.GObject.__init__(self)

    __gsignals__: ClassVar[dict] = {
        "start": (GObject.SIGNAL_RUN_FIRST, None, (str,)),
        "stop": (GObject.SIGNAL_RUN_FIRST, None, ()),
        "error": (GObject.SIGNAL_RUN_FIRST, None, ()),
    }

    def start(self, file, preferred_port=0):
        """
        Starts the server in order to open the requested files.
        Existing server instances are stopped before the new server is started.
        A "start" signal is emitted once the server's URL is available.
        """
        self.stop()
        logger.info(f"Starting the web server with file {file}...")
        host = "127.0.0.1"
        port = self._find_free_port(host, preferred_port)
        self.port = port
        self.url = f"http://{host}:{port}/"
        # "spawn" avoids forking a multi-threaded GTK process
        self.process = multiprocessing.get_context("spawn").Process(
            target=_run_fava, args=(file, host, port)
        )
        self.process.start()

        # notify once the url is available
        def signal_that_server_started():
            logger.info(f"Server is now available a URL {self.url}.")
            self.emit("start", self.url)

        self.wait_until_available(signal_that_server_started)

    def stop(self):
        """
        Stops the webserver. A "stop" signal is then emitted.
        """
        logger.info("Stopping the web server...")
        try:
            self.process.terminate()
            self.process.join()
            self.url = None
            self.emit("stop")
        except AttributeError:
            pass

    def is_running(self):
        """
        Returns whether the server process is alive
        """
        try:
            return self.process.is_alive()
        except AttributeError:
            return False

    def _emit_error(self, url):
        """Emits the "error" signal, unless the server was stopped in the meantime"""
        if self.url == url:
            self.emit("error")

    def wait_until_available(self, cb, *args, timeout=120, period=0.1):
        """
        Waits in a background thread until self.url is available,
        then calls the `cb` function from the main thread.

        The wait loop repeatedly polls the url until it gets a response.
        It gives up if the server process died, if the server was stopped or
        restarted in the meantime, or if the timeout has elapsed.
        """
        url = self.url
        process = self.process

        def wait_loop():
            must_end = time.time() + timeout
            while time.time() < must_end:
                if self.url != url:
                    logger.info(f"Server for {url} was stopped or restarted.")
                    return
                if not process.is_alive():
                    logger.warning(f"Server for {url} died before becoming available.")
                    break
                if self.is_available(url):
                    # call the callback from the main thread
                    GLib.idle_add(cb, *args)
                    return
                time.sleep(period)
            else:
                logger.warning(f"Timeout waiting for server at {url}.")
            GLib.idle_add(self._emit_error, url)

        Thread(target=wait_loop, daemon=True).start()

    @staticmethod
    def is_available(url):
        """
        Returns whether the URL is available,
        i.e., if a request to that URL gets a response from the server.
        """
        try:
            with urllib.request.urlopen(url, timeout=1):
                logger.debug(f"Checking server URL: {url} is available.")
                return True
        except TimeoutError:
            # The server accepted the connection but is still busy,
            # e.g., loading a large beancount file. The webview can wait for it.
            logger.debug(f"Checking server URL: timeout reading from {url}...")
            return True
        except HTTPError:
            # the server responded, even if with an error status
            return True
        except URLError as e:
            if isinstance(e.reason, TimeoutError):
                return True
            # no response, so we keep polling
            logger.debug(f"Checking server URL: {url} is not (yet) available...")
            return False
        except (OSError, http.client.HTTPException) as e:
            logger.warning(
                f"An exception occurred while checking server URL: {url}...\n{e}"
            )
            return False

    @staticmethod
    def _find_free_port(host, preferred_port=0):
        """
        Returns a port number that is currently not used.
        The preferred port is returned if it is available. Using the same port
        across launches keeps the origin of the web view stable, so that fava's
        preferences in the browser's local storage are retained.
        Otherwise, the operating system picks a free port, which is a high
        number from the unprivileged ephemeral port range.
        """

        def try_bind(port):
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                try:
                    s.bind((host, port))
                except OSError:
                    return None
                return s.getsockname()[1]

        if preferred_port:
            if port := try_bind(preferred_port):
                return port
            logger.warning(f"Port {preferred_port} is not available.")

        # note: trying to bind to port 0 means asking for any free port
        return try_bind(0)
