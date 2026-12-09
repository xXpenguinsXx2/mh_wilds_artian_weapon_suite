import json
import logging
import os
import threading
from datetime import datetime

import flet as ft

from .app_paths import PATHS
from .maintenance import start_install
from .ui_strings import ui_text
from .updates import BuildInfo, RELEASES_URL, ReleaseClient, UpdateCancelled, UpdateError

logger = logging.getLogger(__name__)


class UpdateView:
    def __init__(self, page, work_lock, show_error, show_status):
        self.page, self.work_lock = page, work_lock
        self.show_error, self.show_status = show_error, show_status
        self.build = BuildInfo.load()
        self.client = ReleaseClient()
        self.busy = False
        self.request_lock = threading.Lock()
        self.offer = None
        self.history = ft.Text("", selectable=True)
        self.status = ft.Text(
            ui_text("text_173") if self.build.candidate else ui_text("text_174"),
            selectable=True,
        )
        self.check_button = ft.TextButton(
            ui_text("button_073"), on_click=lambda _: self.check(manual=True),
        )
        self.controls = ft.Column([
            ft.Text(ui_text("text_172", version=self.build.version), size=22),
            self.status,
            self.history,
            ft.Row([
                self.check_button,
                ft.TextButton(ui_text("button_074"), on_click=lambda _: page.launch_url(RELEASES_URL + "/latest")),
            ]),
        ])

    def start(self):
        if PATHS.installed:
            previous = PATHS.state / "update-status.json"
            if previous.exists() and "ARTIAN_READY_FILE" not in os.environ:
                try:
                    value = json.loads(previous.read_text(encoding="utf-8"))
                    self.history.value = ui_text("text_184", state=value["state"], message=value["message"])
                except (OSError, ValueError, KeyError, TypeError) as ex:
                    logger.exception("Could not read previous update result")
                    self.history.value = ui_text("error_254", ex=ex)
            if not self.build.candidate:
                self.check(manual=False)

    def check(self, *, manual=False):
        if self.build.candidate:
            self.status.value = ui_text("text_173")
            if manual:
                self.show_status(self.status.value)
            return
        if not self.request_lock.acquire(blocking=False):
            if manual:
                self.show_status(ui_text("error_250"))
            return
        self.busy = True
        self.offer = None
        self.check_button.disabled = True
        self.status.value = ui_text("text_175")
        self.page.update()

        def run():
            try:
                self.offer = self.client.check(self.build)
                self.status.value = (
                    ui_text("text_176") if self.offer is None
                    else ui_text("text_177", version=self.offer.manifest["version"])
                )
                if manual and self.offer is None:
                    self.show_status(self.status.value)
            except (OSError, ValueError, UpdateError) as ex:
                logger.exception("Update check failed")
                self.status.value = ui_text("error_254", ex=ex)
                if manual:
                    self.show_error(self.status.value)
            finally:
                self.busy = False
                self.request_lock.release()
                self.check_button.disabled = False
                self.status.value = ui_text(
                    "text_185", time=datetime.now().astimezone().isoformat(timespec="seconds"),
                    result=self.status.value,
                )
                self.page.update()
            if self.offer is not None:
                if manual:
                    self.show_offer()
                else:
                    self.page.open(ft.SnackBar(
                        ft.Text(ui_text("text_177", version=self.offer.manifest["version"])),
                        action=ui_text("button_080"), on_action=lambda _: self.show_offer(),
                        duration=15000,
                    ))

        threading.Thread(target=run, daemon=True).start()

    def show_offer(self):
        if self.work_lock.locked():
            self.show_error(ui_text("error_250"))
            return
        offer = self.offer
        if offer is None:
            return
        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text(ui_text("text_177", version=offer.manifest["version"])),
            content=ft.Column([
                ft.Text(ui_text(
                    "text_178", current=self.build.version, version=offer.manifest["version"],
                    size=f"{offer.asset['size'] / 1024**2:.1f}",
                )),
                ft.Text(offer.notes, selectable=True),
            ], tight=True, scroll=ft.ScrollMode.AUTO, width=500, height=300),
            actions=[
                ft.TextButton(ui_text("button_075"), on_click=lambda _: self.page.close(dialog)),
                ft.TextButton(ui_text("button_074"), on_click=lambda _: self.page.launch_url(RELEASES_URL + "/latest")),
                ft.ElevatedButton(ui_text("button_076"), on_click=lambda _: self.download(offer, dialog)),
            ],
        )
        self.page.open(dialog)

    def download(self, offer, previous):
        if not self.request_lock.acquire(blocking=False):
            self.show_error(ui_text("error_250"))
            return
        self.page.close(previous)
        cancel = threading.Event()
        progress = ft.ProgressBar(value=0)
        message = ft.Text(ui_text("text_179"))
        restart = ft.ElevatedButton(ui_text("button_077"), disabled=True)
        cancel_button = ft.TextButton(ui_text("button_063"), on_click=lambda _: cancel.set())
        dialog = ft.AlertDialog(
            modal=True, title=ft.Text(ui_text("text_177", version=offer.manifest["version"])),
            content=ft.Column([message, progress], tight=True, width=420),
            actions=[cancel_button, restart],
        )
        self.page.open(dialog)
        self.busy = True
        self.check_button.disabled = True

        def update_progress(value):
            progress.value = value
            self.page.update()

        def run():
            try:
                package = self.client.download(offer, PATHS.cache / "updates", cancel, update_progress)
                message.value = ui_text("text_180")
                cancel_button.text = ui_text("button_075")
                cancel_button.on_click = lambda _: self.page.close(dialog)
                restart.disabled = False
                restart.on_click = lambda _: self.install(package)
            except UpdateCancelled:
                message.value = ui_text("text_181")
                cancel_button.on_click = lambda _: self.page.close(dialog)
            except (OSError, ValueError, UpdateError) as ex:
                logger.exception("Update download failed")
                message.value = ui_text("error_254", ex=ex)
                cancel_button.on_click = lambda _: self.page.close(dialog)
            finally:
                self.busy = False
                self.request_lock.release()
                self.check_button.disabled = False
                self.page.update()

        threading.Thread(target=run, daemon=True).start()

    def install(self, package):
        if not self.work_lock.acquire(blocking=False):
            self.show_error(ui_text("error_250"))
            return
        try:
            start_install(package)
        except (OSError, ValueError, UpdateError) as ex:
            self.work_lock.release()
            logger.exception("Could not start update installation")
            self.show_error(ui_text("error_254", ex=ex))
            return
        self.page.window.destroy()
