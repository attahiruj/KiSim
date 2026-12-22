"""The `kisim` command, which copies the plugin into KiCad's plugin folder."""

import sys
from pathlib import Path

import pytest

from kisim import cli
from kisim.kicad import libraries

sys.path.insert(0, str(Path(__file__).parents[1] / "tools"))


@pytest.fixture
def plugins(tmp_path):
    return tmp_path / "11.0" / "plugins"


def _files(folder):
    return {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}


def test_install_copies_the_whole_plugin(plugins):
    import package

    target = cli.install(plugins)
    expected = {
        name[len("plugins/") :] for name in package.contents() if name.startswith("plugins/")
    }
    assert expected <= _files(target)
    assert not any("__pycache__" in name for name in _files(target))
    assert list(plugins.iterdir()) == [target]  # nothing temporary left behind
    assert libraries.library(target)[0].exists()  # KiSim finds its symbols there


def test_installing_again_replaces_the_old_copy(plugins):
    target = cli.install(plugins)
    (target / "kisim" / "removed_since.py").write_text("")
    cli.install(plugins)
    assert not (target / "kisim" / "removed_since.py").exists()
    assert (target / "plugin.json").exists()


def test_uninstall_removes_only_kisim(plugins):
    target = cli.install(plugins)
    (plugins / "other").mkdir()
    cli.uninstall(plugins)
    assert not target.exists()
    assert (plugins / "other").exists()
    with pytest.raises(cli.InstallError, match="not installed"):
        cli.uninstall(plugins)


@pytest.mark.parametrize("action", [cli.install, cli.uninstall])
def test_a_folder_that_is_not_kisims_is_left_alone(plugins, action):
    (plugins / "kisim").mkdir(parents=True)
    (plugins / "kisim" / "mine.txt").write_text("keep")
    with pytest.raises(cli.InstallError, match="not KiSim"):
        action(plugins)
    assert (plugins / "kisim" / "mine.txt").read_text() == "keep"


@pytest.mark.parametrize("action", [cli.install, cli.uninstall])
def test_a_development_link_is_left_alone(plugins, tmp_path, action):
    plugins.mkdir(parents=True)
    (tmp_path / "source").mkdir()
    (plugins / "kisim").symlink_to(tmp_path / "source")
    with pytest.raises(cli.InstallError, match="link"):
        action(plugins)
    assert (plugins / "kisim").is_symlink()


def test_install_refuses_beside_the_pcm_package(plugins):
    (plugins.parent / "3rdparty" / "plugins" / cli.PCM_FOLDER).mkdir(parents=True)
    with pytest.raises(cli.InstallError, match="Plugin and Content Manager"):
        cli.install(plugins)
    assert not (plugins / "kisim").exists()


def test_the_newest_supported_kicad_is_chosen(tmp_path, monkeypatch):
    monkeypatch.setenv("KICAD_DOCUMENTS_HOME", str(tmp_path))
    documents = cli.kicad_documents()
    (documents / "10.0").mkdir(parents=True)
    with pytest.raises(cli.InstallError, match="No KiCad 11"):
        cli.plugins_folder()
    (documents / "11.0").mkdir()
    (documents / "11.10").mkdir()
    (documents / "11.9").mkdir()
    assert cli.plugins_folder() == documents / "11.10" / "plugins"
