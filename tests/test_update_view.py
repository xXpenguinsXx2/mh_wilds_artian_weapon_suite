import threading
from dataclasses import replace
from unittest.mock import Mock, patch

from src.skill_reroller.update_view import UpdateView
from src.skill_reroller.updates import BuildInfo, UpdateError, UpdateOffer


def view():
    page, error, status = Mock(), Mock(), Mock()
    with patch("src.skill_reroller.update_view.BuildInfo.load", return_value=BuildInfo(
        "0.2.0", "b" * 40, "windows-x64", "key", False,
    )):
        return UpdateView(page, threading.Lock(), error, status), page, error


def inline_thread(target, daemon):
    return Mock(start=target)


def test_available_update_does_not_download_until_explicit_consent():
    updates, page, _ = view()
    offer = UpdateOffer({"version": "0.2.1"}, b"", b"", {"size": 123}, "Release notes")
    with patch.object(updates.client, "check", return_value=offer), patch.object(
        updates.client, "download"
    ) as download, patch(
        "src.skill_reroller.update_view.threading.Thread", side_effect=inline_thread,
    ):
        updates.check(manual=True)
    download.assert_not_called()
    dialog = page.open.call_args.args[0]
    assert dialog.actions[-1].text == "Download and install"
    assert not updates.busy


def test_failed_recheck_does_not_reoffer_an_old_result():
    updates, page, error = view()
    updates.offer = UpdateOffer({"version": "0.2.1"}, b"", b"", {"size": 123}, "")
    with patch.object(updates.client, "check", side_effect=UpdateError("offline")), patch(
        "src.skill_reroller.update_view.threading.Thread", side_effect=inline_thread,
    ):
        updates.check(manual=True)
    error.assert_called_once()
    page.open.assert_not_called()
    assert updates.offer is None
    assert "offline" in updates.status.value
    assert "up to date" not in updates.status.value


def test_active_work_prevents_installation_or_shutdown():
    updates, page, error = view()
    updates.work_lock.acquire()
    with patch("src.skill_reroller.update_view.start_install") as install:
        updates.install("package")
    install.assert_not_called()
    page.window.destroy.assert_not_called()
    error.assert_called_once()


def test_helper_start_error_releases_work_lock_and_keeps_app_open():
    updates, page, error = view()
    with patch("src.skill_reroller.update_view.start_install", side_effect=UpdateError("read-only")):
        updates.install("package")
    assert not updates.work_lock.locked()
    page.window.destroy.assert_not_called()
    error.assert_called_once()


def test_candidate_checks_never_contact_github(tmp_path):
    updates, _, _ = view()
    updates.build = replace(updates.build, candidate=True)
    with (
        patch.object(updates.client, "check") as check,
        patch("src.skill_reroller.update_view.PATHS", installed=True, state=tmp_path),
    ):
        updates.start()
        updates.check(manual=True)
    check.assert_not_called()
    assert "do not self-update" in updates.status.value


def test_restart_consent_starts_helper_before_closing_and_blocks_new_work():
    updates, page, _ = view()
    with patch("src.skill_reroller.update_view.start_install") as install:
        page.window.destroy.side_effect = lambda: install.assert_called_once_with("package")
        updates.install("package")
    page.window.destroy.assert_called_once()
    assert updates.work_lock.locked()
