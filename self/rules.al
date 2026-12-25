// 小域：键 1..3 按字典序编号，0 代表空键。来源是互异正整数，不读取规则值。
// 环境 0 无、1 具名、2 空白。非法样本每次只改一项；整数标志由布尔检查报 expected_bool。
// 诊断码 1..5：ValueError、sealed_rule、ambiguous_syntax、unknown_override、closed_rule。
组合规则(规则, 封闭, 环境) {
    for 条 in 规则 {
        if 0 ≥ 条.键 { return 1 }
    }
    if 环境 ≥ 2 { return 1 }
    选中 = []
    for 键 in [1, 2, 3] {
        原数 = 0
        覆盖数 = 0
        原来源 = 0
        新来源 = 0
        允许 = false
        for 条 in 规则 {
            if 条.键 ≥ 键 ∧ 键 ≥ 条.键 {
                if 条.开放 ∧ ¬条.覆盖 { 允许 = true }
                if 条.覆盖 {
                    覆盖数 = 覆盖数 + 1
                    新来源 = 条.来源
                }
                if ¬条.覆盖 {
                    原数 = 原数 + 1
                    原来源 = 条.来源
                }
            }
        }
        if 原数 + 覆盖数 > 0 {
            已封闭 = false
            for 编号 in 封闭 {
                if 编号 ≥ 键 ∧ 键 ≥ 编号 { 已封闭 = true }
            }
            if 已封闭 {
                if 0 ≥ 环境 { return 2 }
                if 原数 + 覆盖数 > 1 { return 3 }
            }
            if ¬已封闭 {
                if 原数 > 1 ∨ 覆盖数 > 1 { return 3 }
                if 0 ≥ 原数 { return 4 }
                if 覆盖数 > 0 ∧ ¬允许 { return 5 }
            }
            if 覆盖数 > 0 { 原来源 = 新来源 }
            选中 = 选中.接上(元素=原来源)
        }
    }
    return 选中
}

Empty() { return 组合规则(规则=[], 封闭=[], 环境=0) }
Unsorted() { return 组合规则(规则=[{键=3, 来源=1, 开放=false, 覆盖=false}, {键=1, 来源=2, 开放=true, 覆盖=false}], 封闭=[], 环境=0) }
Original() { return 组合规则(规则=[{键=2, 来源=3, 开放=false, 覆盖=false}], 封闭=[1], 环境=0) }
OpenOverride() { return 组合规则(规则=[{键=2, 来源=1, 开放=true, 覆盖=false}, {键=1, 来源=3, 开放=false, 覆盖=false}, {键=2, 来源=2, 开放=false, 覆盖=true}], 封闭=[], 环境=0) }
OverrideFirst() { return 组合规则(规则=[{键=2, 来源=2, 开放=false, 覆盖=true}, {键=1, 来源=3, 开放=false, 覆盖=false}, {键=2, 来源=1, 开放=true, 覆盖=false}], 封闭=[], 环境=0) }
Unknown() { return 组合规则(规则=[{键=1, 来源=1, 开放=true, 覆盖=true}], 封闭=[], 环境=0) }
Closed() { return 组合规则(规则=[{键=2, 来源=2, 开放=false, 覆盖=false}, {键=2, 来源=1, 开放=true, 覆盖=true}], 封闭=[], 环境=1) }
TwoOriginals() { return 组合规则(规则=[{键=1, 来源=2, 开放=true, 覆盖=false}, {键=1, 来源=1, 开放=false, 覆盖=false}], 封闭=[], 环境=0) }
TwoOverrides() { return 组合规则(规则=[{键=3, 来源=2, 开放=false, 覆盖=true}, {键=3, 来源=1, 开放=false, 覆盖=true}], 封闭=[], 环境=0) }
Sealed() { return 组合规则(规则=[{键=2, 来源=1, 开放=true, 覆盖=false}], 封闭=[2], 环境=0) }
Switched() { return 组合规则(规则=[{键=1, 来源=2, 开放=false, 覆盖=false}], 封闭=[3, 1], 环境=1) }
SwitchedOverride() { return 组合规则(规则=[{键=3, 来源=1, 开放=false, 覆盖=true}], 封闭=[3], 环境=1) }
SwitchedMany() { return 组合规则(规则=[{键=1, 来源=2, 开放=true, 覆盖=false}, {键=1, 来源=1, 开放=false, 覆盖=true}], 封闭=[1], 环境=1) }
FirstConflict() { return 组合规则(规则=[{键=3, 来源=1, 开放=false, 覆盖=false}, {键=2, 来源=2, 开放=false, 覆盖=true}], 封闭=[3], 环境=0) }
InvalidKey() { return 组合规则(规则=[{键=0, 来源=1, 开放=false, 覆盖=false}], 封闭=[], 环境=0) }
InvalidOpened() { return 组合规则(规则=[{键=1, 来源=1, 开放=1, 覆盖=false}], 封闭=[], 环境=0) }
InvalidOverride() { return 组合规则(规则=[{键=1, 来源=1, 开放=false, 覆盖=0}], 封闭=[], 环境=0) }
BlankEnvironment() { return 组合规则(规则=[{键=1, 来源=1, 开放=false, 覆盖=false}], 封闭=[1], 环境=2) }
