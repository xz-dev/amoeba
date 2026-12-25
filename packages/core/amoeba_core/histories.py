"""有限历史的末次回复分组。宿主保证每个词都从同一初态确定重放。"""

from itertools import product

Command = tuple[str, int]
Word = tuple[Command, ...]


def _validate_word(word: Word) -> None:
    if type(word) is not tuple or not word:
        raise ValueError("expected a nonempty command tuple")
    for command in word:
        if (
            type(command) is not tuple
            or len(command) != 2
            or type(command[0]) is not str
            or not command[0].strip()
            or type(command[1]) is not int
            or command[1] < 0
        ):
            raise ValueError("expected (method, natural number)")


def separate(
    commands: Word,
    depth: int,
    replies: dict[Word, int | bool | None],
    *,
    observable: bool,
    deletable: bool,
    budget: int,
) -> dict:
    """按长度、命令顺序和从零起的删除位置取首个见证；预算计枚举的域行。"""
    _validate_word(commands)
    alphabet = set(commands)
    if len(alphabet) != len(commands):
        raise ValueError("duplicate command")
    if type(depth) is not int or depth < 1 or type(budget) is not int or budget < 0:
        raise ValueError("expected positive depth and nonnegative budget")

    gaps = []
    witnesses = {}
    checked = 0

    def report(groups=None):
        return {
            "status": "pending" if gaps else "complete",
            "groups": groups,
            "witnesses": list(witnesses.values()),
            "gaps": gaps,
            "checked": checked,
            "depth": depth,
            "budget": budget,
            "boundary": "仅限给定命令与深度内的回复分组；共写无人读仍有所有权风险，不能据此拆状态。",
        }

    if observable is not True or deletable is not True:
        gaps.append("permission")
        return report()
    if type(replies) is not dict:
        raise ValueError("expected a reply dictionary")
    # 先核原键；直接查表会把参数 True 当成 1。
    for word, answer in replies.items():
        _validate_word(word)
        if answer is not None and type(answer) not in (int, bool):
            raise ValueError("expected an integer, boolean or unknown reply")
        if "extra" not in gaps and (len(word) > depth or not alphabet.issuperset(word)):
            gaps.append("extra")

    for size in range(1, depth + 1):
        for word in product(commands, repeat=size):
            if checked == budget:
                gaps.append("budget")
                return report()
            checked += 1
            before = replies.get(word)
            if before is None:
                gap = "unknown" if word in replies else "missing"
                if gap not in gaps:
                    gaps.append(gap)
                continue
            target = word[-1][0]
            for index, (source, _) in enumerate(word[:-1]):
                edge = source, target
                if source == target or edge in witnesses:
                    continue
                shorter = word[:index] + word[index + 1 :]
                after = replies.get(shorter)
                if after is not None and (
                    type(before) is not type(after) or before != after
                ):
                    witnesses[edge] = {
                        "source": source,
                        "target": target,
                        "word": word,
                        "shorter": shorter,
                        "index": index,
                        "before": before,
                        "after": after,
                    }
    if gaps:
        return report()

    groups = [{name} for name in {method for method, _ in commands}]
    for edge in witnesses:
        joined = [group for group in groups if not group.isdisjoint(edge)]
        groups = [group for group in groups if group not in joined] + [
            set.union(*joined)
        ]
    by_method = {name: group for group in groups for name in group}
    for word, answer in replies.items():
        group = by_method[word[-1][0]]
        local = tuple(command for command in word if command[0] in group)
        projected = replies[local]
        if type(answer) is not type(projected) or answer != projected:
            gaps.append("projection")
            return report()
    return report(sorted(sorted(group) for group in groups))
