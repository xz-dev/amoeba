// 空格编码为 0，Tab 编码为 1；按字符位置比较，不折算列宽。
前缀(父, 子, 严格) {
    父长 = 0
    for 原 in 父 {
        父长 = 父长 + 1
        位置 = 0
        for 新 in 子 {
            位置 = 位置 + 1
            if 位置 ≥ 父长 ∧ 父长 ≥ 位置 {
                if 原 > 新 ∨ 新 > 原 { return false }
            }
        }
    }
    子长 = 0
    for 项 in 子 { 子长 = 子长 + 1 }
    if 严格 { return 子长 > 父长 }
    return 子长 ≥ 父长
}

同层(甲, 乙) {
    return 前缀(父=甲, 子=乙, 严格=false) ∧ 前缀(父=乙, 子=甲, 严格=false)
}

// 一个外块、至多一个内块和一行后继；显式外括号须由同行闭符收尾。
严格延长(父, 子, 内层, 后行, 显式, 闭符, 空体) {
    if 空体 ∨ ¬前缀(父=父, 子=子, 严格=true) { return false }
    for 内 in 内层 {
        if ¬前缀(父=子, 子=内, 严格=true) { return false }
    }
    if 闭符 { return 显式 }
    if 显式 { return false }
    for 下 in 后行 {
        for 内 in 内层 {
            if 同层(甲=内, 乙=下) { return true }
            if ¬前缀(父=下, 子=子, 严格=false) { return false }
        }
        if 同层(甲=子, 乙=下) { return true }
        return 同层(甲=父, 乙=下)
    }
    return true
}

Normal() { return 严格延长(父=[0, 1], 子=[0, 1, 0], 内层=[], 后行=[], 显式=false, 闭符=false, 空体=false) }
Boundary() { return 严格延长(父=[0, 1], 子=[0, 0, 1], 内层=[], 后行=[], 显式=false, 闭符=false, 空体=false) }
Sibling() { return 严格延长(父=[], 子=[0, 0], 内层=[], 后行=[[0, 0]], 显式=false, 闭符=false, 空体=false) }
Dedent() { return 严格延长(父=[], 子=[0, 0], 内层=[[0, 0, 0, 0]], 后行=[[0, 0]], 显式=false, 闭符=false, 空体=false) }
Intermediate() { return 严格延长(父=[], 子=[0, 0], 内层=[[0, 0, 0, 0]], 后行=[[0, 0, 0]], 显式=false, 闭符=false, 空体=false) }
Mixed() { return 严格延长(父=[], 子=[0, 0], 内层=[], 后行=[[0, 1]], 显式=false, 闭符=false, 空体=false) }
Closing() { return 严格延长(父=[], 子=[0, 0], 内层=[], 后行=[], 显式=true, 闭符=true, 空体=false) }
WrongParent() { return 严格延长(父=[0, 0], 子=[0, 0, 0, 0], 内层=[], 后行=[[0]], 显式=false, 闭符=false, 空体=false) }
EmptyBody() { return 严格延长(父=[], 子=[], 内层=[], 后行=[], 显式=false, 闭符=false, 空体=true) }

// 续行只比较已知目标类别：1 加法，2 类型并，0 不支持。中缀借用加法分组。
继续读(类型位, 目标, 次数, 中缀, 元数) {
    if 次数 > 1 ∨ 0 ≥ 目标 { return false }
    if 中缀 ∧ (元数 > 2 ∨ 2 > 元数 ∨ 目标 > 1) { return false }
    if 类型位 { return 目标 ≥ 2 }
    return 1 ≥ 目标
}

Alias() { return 继续读(类型位=false, 目标=1, 次数=1, 中缀=false, 元数=0) }
TypeJoin() { return 继续读(类型位=true, 目标=2, 次数=1, 中缀=false, 元数=0) }
Stop() { return 继续读(类型位=false, 目标=2, 次数=1, 中缀=false, 元数=0) }
Infix() { return 继续读(类型位=false, 目标=1, 次数=1, 中缀=true, 元数=2) }
Duplicate() { return 继续读(类型位=false, 目标=1, 次数=2, 中缀=false, 元数=0) }
InvalidTarget() { return 继续读(类型位=false, 目标=0, 次数=1, 中缀=false, 元数=0) }
Unary() { return 继续读(类型位=false, 目标=1, 次数=1, 中缀=true, 元数=1) }
