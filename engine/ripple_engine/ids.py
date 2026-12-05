PRICED_IN = "shock:priced_in"
MAGNITUDE = "shock:magnitude"
ANALOGUES = "shock:analogues"
PLAYER_ID = "peer_buyers"
FINAL = "final"


def exposure_slot(edge_id: str) -> str:
    return f"edge:{edge_id}:exposure"


def exists_slot(edge_id: str) -> str:
    return f"edge:{edge_id}:exists"


def sign_slot(edge_id: str) -> str:
    return f"edge:{edge_id}:sign"


def policy_slot(player_id: str) -> str:
    return f"player:{player_id}:policy"


def effect_vid(entity_id: str, quantile: str, index: int | str) -> str:
    return f"n:{entity_id}:e:{quantile}:{index}"


def slot_vid(slot_id: str) -> str:
    return f"s:{slot_id}"


def share_vid(player_id: str, action_id: str) -> str:
    return f"p:{player_id}:{action_id}"


def token(value_id: str) -> str:
    return "{{" + value_id + "}}"
