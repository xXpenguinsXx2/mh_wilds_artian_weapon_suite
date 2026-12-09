import base64
from functools import lru_cache

import flet as ft

from .app_paths import PATHS


WEAPON_ICON_FILES = {
    "Great Sword": "GS.png",
    "Long Sword": "LS.png",
    "Sword & Shield": "SnS.png",
    "Dual Blades": "DB.png",
    "Hammer": "Ha.png",
    "Hunting Horn": "HH.png",
    "Lance": "La.png",
    "Gunlance": "GL.png",
    "Switch Axe": "SA.png",
    "Charge Blade": "CB.png",
    "Insect Glaive": "IG.png",
    "Light Bowgun": "LBG.png",
    "Heavy Bowgun": "HBG.png",
    "Bow": "Bow.png",
}
ELEMENT_ICON_FILES = {
    name: f"{name}.png"
    for name in ("Fire", "Water", "Thunder", "Ice", "Dragon", "Poison", "Paralysis", "Sleep", "Blast")
}
ELEMENT_ICON_FILES["None / Non-elemental"] = "Non-elemental.png"


@lru_cache(maxsize=None)
def _encoded_icon(filename: str) -> str:
    path = PATHS.resources / "data" / "gui" / "images" / filename
    return base64.b64encode(path.read_bytes()).decode("ascii")


def weapon_icon(weapon: str, size: int = 24) -> ft.Image:
    return ft.Image(
        src_base64=_encoded_icon(WEAPON_ICON_FILES[weapon]),
        width=size, height=size, fit=ft.ImageFit.CONTAIN, exclude_from_semantics=True,
    )


def element_icon(element: str, size: int = 24) -> ft.Image:
    return ft.Image(
        src_base64=_encoded_icon(ELEMENT_ICON_FILES[element]),
        width=size, height=size, fit=ft.ImageFit.CONTAIN, exclude_from_semantics=True,
    )


def scope_icons(weapon: str, element: str, size: int = 24) -> list[ft.Image]:
    return [weapon_icon(weapon, size), element_icon(element, size)]


def weapon_option(weapon: str) -> ft.dropdown.Option:
    return ft.dropdown.Option(weapon, leading_icon=weapon_icon(weapon))


def element_option(element: str) -> ft.dropdown.Option:
    return ft.dropdown.Option(element, leading_icon=element_icon(element))
