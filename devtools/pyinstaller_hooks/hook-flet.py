from pathlib import Path

from PyInstaller.utils.hooks import get_package_paths

# Flet 0.28.3 includes unused MSVC debug runtimes in its Windows viewer.
# They are not dependencies of the release viewer and must not be redistributed.
debug_libraries = {
    "libc++.dll", "vccorlib140d.dll", "vcruntime140d.dll",
    "vcruntime140_1d.dll", "zlib.dll", "ucrtbased.dll",
}
app = Path(get_package_paths("flet_desktop")[1]) / "app"
datas = [
    (str(path), str(Path("flet_desktop") / "app" / path.relative_to(app).parent))
    for path in app.rglob("*")
    if path.is_file() and path.name.lower() not in debug_libraries
]
