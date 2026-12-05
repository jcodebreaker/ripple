FINAL = "final"


def effect_vid(entity_id: str, quantile: str, index: int | str) -> str:
    return f"n:{entity_id}:e:{quantile}:{index}"


def slot_vid(slot_id: str) -> str:
    return f"s:{slot_id}"


def share_vid(player_id: str, action_id: str) -> str:
    return f"p:{player_id}:{action_id}"


def token(value_id: str) -> str:
    return "{{" + value_id + "}}"
