import argparse
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dev", action="store_true", help="Enable the source-only GUI text editor")
    args = parser.parse_args()

    import flet as ft
    from src.skill_reroller import create_app

    if args.dev:
        if not (Path(__file__).resolve().parent / "devtools" / "gui_text_editor.py").is_file():
            parser.error("Developer mode is available only in the source checkout.")
        from devtools.gui_text_editor import TextEditor
        from src.skill_reroller.ui_strings import enable_text_tracking

        enable_text_tracking()
        ft.app(lambda page: create_app(page, developer=TextEditor()))
    else:
        ft.app(create_app)

if __name__ == "__main__":
    main()
