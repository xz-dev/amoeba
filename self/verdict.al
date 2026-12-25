// 码 0 至 5：一致、共同错误、模型偏差、实现偏差、双方分别偏差、缺证。
判同(模型, 实现, 预期, 齐备) {
    if ¬齐备 { return 5 }
    if 模型 ≥ 预期 ∧ 预期 ≥ 模型 {
        if 实现 ≥ 预期 ∧ 预期 ≥ 实现 { return 0 }
        return 3
    }
    if 实现 ≥ 预期 ∧ 预期 ≥ 实现 { return 2 }
    if 模型 ≥ 实现 ∧ 实现 ≥ 模型 { return 1 }
    return 4
}

Same() { return 判同(模型=0, 实现=0, 预期=0, 齐备=true) }
Common() { return 判同(模型=1, 实现=1, 预期=0, 齐备=true) }
Model() { return 判同(模型=1, 实现=0, 预期=0, 齐备=true) }
Actual() { return 判同(模型=0, 实现=1, 预期=0, 齐备=true) }
Both() { return 判同(模型=1, 实现=2, 预期=0, 齐备=true) }
Missing() { return 判同(模型=0, 实现=0, 预期=0, 齐备=false) }
