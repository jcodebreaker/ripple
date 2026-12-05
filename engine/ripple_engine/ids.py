PRICED_IN = "shock:priced_in"
MAGNITUDE = "shock:magnitude"
ANALOGUES = "shock:analogues"
PLAYER_ID = "peer_buyers"


def exposure_slot(edge_id: str) -> str:
    return f"edge:{edge_id}:exposure"


def exists_slot(edge_id: str) -> str:
    return f"edge:{edge_id}:exists"


def sign_slot(edge_id: str) -> str:
    return f"edge:{edge_id}:sign"


def policy_slot(player_id: str) -> str:
    return f"player:{player_id}:policy"
