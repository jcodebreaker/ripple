from pydantic import Field, model_validator

from ripple_contracts.enums import RoleClass, SeverityBucket
from ripple_contracts.registry import Rule


def check_format(field: str, text: str, keys: tuple[str, ...]) -> None:
    try:
        text.format(**dict.fromkeys(keys, "x"))
    except (KeyError, IndexError, ValueError) as error:
        raise ValueError(f"the wording for {field} has a bad placeholder: {error}") from error


class RoleName(Rule):
    when_role: RoleClass | None
    name: str


class ActionWording(Rule):
    label: str
    description: str


class PlayerWording(Rule):
    names: tuple[RoleName, ...] = Field(min_length=1)
    sees: str
    actions: tuple[ActionWording, ActionWording, ActionWording]

    @model_validator(mode="after")
    def _formats(self) -> "PlayerWording":
        check_format("what the player sees", self.sees, ("hub",))
        return self

    def name(self, roles: set[RoleClass]) -> str:
        for found in self.names:
            if found.when_role is None or found.when_role in roles:
                return found.name
        return self.names[-1].name


class TemplateWording(Rule):
    analogues: str
    magnitude: str | None
    player: PlayerWording | None


class Wording(Rule):
    exposure: dict[str, str]
    exists: str
    sign: str
    reach: str
    gain: str
    theme_gain: str
    priced_in: str
    assumed: str
    policy: str
    precedent: str
    rationales: dict[SeverityBucket, str]
    templates: dict[str, TemplateWording]

    @model_validator(mode="after")
    def _formats(self) -> "Wording":
        if set(self.rationales) != set(SeverityBucket):
            raise ValueError("the wording needs one rationale per severity bucket")
        for kind, text in self.exposure.items():
            check_format(f"the exposure of {kind}", text, ("src", "dst"))
        check_format("link existence", self.exists, ("src", "dst"))
        check_format("link sign", self.sign, ("src", "dst"))
        check_format("link reach", self.reach, ("src", "dst"))
        check_format("link gain", self.gain, ("src", "dst"))
        check_format("theme gain", self.theme_gain, ("hub",))
        check_format("assumed sizes", self.assumed, ("label",))
        check_format("policy", self.policy, ("name",))
        return self
