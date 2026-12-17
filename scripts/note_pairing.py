"""One-to-one pairing by a list of rules, from the strictest to the loosest."""


def pair(left, right, rules, signature_left, signature_right):
    """Return pairs, unpaired items of each side and ambiguous sets.

    Each rule only sees what the stricter ones left. An item is paired when it
    and its candidate have no other option, or when the options are identical.
    Any other tie is reported, never resolved by order.
    """
    pairs, ambiguous = [], []
    left, right = list(left), list(right)
    for rule in rules:
        options = {a: [b for b in right if rule(a, b)] for a in left}
        options = {a: found for a, found in options.items() if found}
        used_left, used_right = set(), set()
        for lefts, rights in connected(options):
            same_left = len({signature_left(a) for a in lefts}) == 1
            same_right = len({signature_right(b) for b in rights}) == 1
            if same_left and same_right:  # Includes the simple case of one to one.
                count = min(len(lefts), len(rights))
                lefts, rights = lefts[:count], rights[:count]  # Extra copies stay unpaired.
                pairs.extend(zip(lefts, rights, strict=True))
            else:
                ambiguous.append((lefts, rights))
            used_left.update(lefts)
            used_right.update(rights)
        left = [a for a in left if a not in used_left]
        right = [b for b in right if b not in used_right]
    return pairs, left, right, ambiguous


def connected(options):
    """Split the candidate graph into sets of items that compete with each other."""
    waiting = list(options)
    while waiting:
        lefts = [waiting.pop(0)]
        rights = list(options[lefts[0]])
        grew = True
        while grew:
            grew = False
            for a in list(waiting):
                if any(b in rights for b in options[a]):
                    waiting.remove(a)
                    lefts.append(a)
                    rights.extend(b for b in options[a] if b not in rights)
                    grew = True
        yield lefts, rights
