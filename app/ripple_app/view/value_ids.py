from ripple_contracts.value_refs import ValueRef


def token(ref: ValueRef) -> str:
    return "{{" + str(ref) + "}}"
