from importlib import resources

PROMPT_NAMES = frozenset({"structurer", "planner", "link", "analogue", "player", "extractor"})


def load_prompt(name: str) -> str:
    if name not in PROMPT_NAMES:
        raise KeyError(name)
    return resources.files("ripple_research").joinpath("prompts", f"{name}.md").read_text("utf-8")
