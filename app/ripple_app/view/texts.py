import re

from ripple_app.view.value_ids import token
from ripple_contracts.enums import EdgeType, ExposureBasis, RoleClass, ShockClass
from ripple_contracts.models import Edge, SpecNode, TextTemplate
from ripple_contracts.refs import MAGNITUDE, EdgeSlot
from ripple_contracts.value_refs import SlotValue

TOKEN = re.compile(r"\{\{([^{}]+)\}\}")
WATCH = {
    RoleClass.CLOUD_BUYER: "Its capital-spending guidance.",
    RoleClass.DEVICE_MAKER: "What it says about its suppliers.",
    RoleClass.CHIP_DESIGNER: "Its next guidance and any change in orders.",
    RoleClass.FOUNDRY: "Its monthly sales report.",
    RoleClass.MEMORY: "Memory prices and its next guidance.",
    RoleClass.EQUIPMENT: "Order bookings in its next report.",
    RoleClass.PACKAGING: "Its monthly sales and capacity plans.",
    RoleClass.SERVER_MAKER: "Its server orders and monthly sales.",
    RoleClass.NETWORKING: "Data-centre networking orders.",
    RoleClass.POWER_COOLING: "Data-centre construction plans.",
    RoleClass.COMPONENTS: "Its next guidance.",
}
HUB_WATCH: dict[str, str] = {
    ShockClass.KEY_PERSON_DEPARTURE: "Who the board names, and how fast.",
    ShockClass.CUSTOMER_SPEND_CUT: "Whether other big buyers follow.",
}
HUB_WHY: dict[str, str] = {
    ShockClass.KEY_PERSON_DEPARTURE: (
        "The shock starts here. Past departures of leaders at comparable companies set "
        "the size of the first move and of the drift that follows."
    ),
    ShockClass.CUSTOMER_SPEND_CUT: (
        "{hub} is the buyer cutting back. Its own shares react to the news, but what reaches "
        "its suppliers is the spending they lose."
    ),
}
LINKS: dict[str, str] = {
    EdgeType.SUPPLIER: "Sells to {src}",
    EdgeType.CUSTOMER: "Buys from {src}",
    EdgeType.RIVAL: "Competes with {src}",
}
SHARES: dict[str, str] = {
    EdgeType.SUPPLIER: "About {vid} of its sales come from {src}",
    EdgeType.CUSTOMER: "About {vid} of its purchases come from {src}",
    EdgeType.RIVAL: "Its products overlap with {src} by about {vid}",
}
OTHER_HUB_WATCH = "What the company says next."
OTHER_HUB_WHY = "The shock starts here."
OTHER_LINK = "Linked to {src}"
OTHER_SHARE = "Its link to {src} is about {vid}"


def literal(text: str) -> str:
    return text.replace("{", "(").replace("}", ")")


def template(text: str) -> TextTemplate:
    refs = list(dict.fromkeys(TOKEN.findall(text)))
    return TextTemplate(text=text, refs=refs)


def direction(median: float) -> str:
    if median < 0.0:
        return "falls"
    if median > 0.0:
        return "rises"
    return "barely moves"


def _share_sentence(edge: Edge, src: str, spend_cut: bool) -> str:
    if edge.exposure_basis == ExposureBasis.CLASS_PRIOR:
        return (
            f"The link to {src} is documented but its size is not disclosed, "
            "so it is set from a cautious prior"
        )
    sentence = SHARES.get(edge.type, OTHER_SHARE).format(
        vid=token(SlotValue(EdgeSlot(edge.ref, "exposure"))), src=src
    )
    if spend_cut and edge.type == EdgeType.SUPPLIER:
        sentence += f", which plans to cut spending by {token(SlotValue(MAGNITUDE))}"
    return sentence


def node_why(
    node: SpecNode, via: Edge | None, names: dict[str, str], shock_class: str, median: float
) -> TextTemplate:
    short = literal(node.entity.short_name)
    if node.hop == 0:
        return template(HUB_WHY.get(shock_class, OTHER_HUB_WHY).format(hub=short))
    if via is None:
        return template(f"{short} {direction(median)} with the whole sector.")
    src = literal(names[via.src_id])
    link = LINKS.get(via.type, OTHER_LINK).format(src=src)
    spend_cut = shock_class == ShockClass.CUSTOMER_SPEND_CUT and node.hop == 1
    share = _share_sentence(via, src, spend_cut)
    if node.hop > 1:
        return template(f"{link}, which is itself exposed to the shock. {share}.")
    return template(f"{link}. {share}. On balance it {direction(median)}.")


def node_watch(node: SpecNode, shock_class: str) -> TextTemplate:
    if node.hop == 0:
        return template(HUB_WATCH.get(shock_class, OTHER_HUB_WATCH))
    return template(WATCH[node.entity.role_class])
