"""Demo backend API — sends user payloads to clients."""

from dataclasses import dataclass, asdict


@dataclass
class UserPayload:
    uid: str
    name: str


def serialize_user(user: UserPayload) -> dict:
    return {
        "uid": user.uid,
        "name": user.name,
    }


def get_user() -> dict:
    return serialize_user(UserPayload(uid="u-42", name="Ada Lovelace"))
