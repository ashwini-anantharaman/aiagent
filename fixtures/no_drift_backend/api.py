"""Backend with stable API — no renames between commits."""

from dataclasses import dataclass


@dataclass
class Item:
    item_id: str
    title: str


def serialize(item: Item) -> dict:
    return {"item_id": item.item_id, "title": item.title}
# stable
