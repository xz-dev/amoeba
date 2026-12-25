传播(result, fallback, 改绑) {
    接收者 = result
    if 改绑 { 接收者 = fallback }
    if 接收者.failed { return 接收者 }
    return fallback
}

Success() { return 传播(result={failed=false, value=7}, fallback={failed=false, value=29}, 改绑=false) }
Failure() { return 传播(result={failed=true, value=7}, fallback={failed=false, value=29}, 改绑=false) }
Both() { return 传播(result={failed=true, value=7}, fallback={failed=true, value=29}, 改绑=false) }
Retarget() { return 传播(result={failed=true, value=7}, fallback={failed=false, value=29}, 改绑=true) }

// 读写模式：0 plain、1 same、2 convert。句形：0 后缀、1 显式原样、2 显式转换、3 裸问号。
// 结果：0 读拒绝、1 写拒绝、2 后备、3 原样失败、4 转换失败。
守卫(读法, 句形, 写法, 失败) {
    if 句形 ≥ 3 ∨ (0 ≥ 句形 ∧ 0 ≥ 读法) { return 0 }
    语义 = 句形
    if 0 ≥ 句形 { 语义 = 读法 }
    if 写法 > 0 ∧ (写法 > 语义 ∨ 语义 > 写法) { return 1 }
    if ¬失败 { return 2 }
    if 语义 ≥ 2 { return 4 }
    return 3
}

SamePlain() { return 守卫(读法=1, 句形=0, 写法=0, 失败=true) }
ConvertFailure() { return 守卫(读法=2, 句形=0, 写法=0, 失败=true) }
ConvertSuccess() { return 守卫(读法=2, 句形=0, 写法=0, 失败=false) }
PlainSame() { return 守卫(读法=0, 句形=1, 写法=1, 失败=true) }
PlainConvert() { return 守卫(读法=0, 句形=2, 写法=2, 失败=true) }
PlainSuccess() { return 守卫(读法=0, 句形=2, 写法=2, 失败=false) }
SameMismatch() { return 守卫(读法=0, 句形=1, 写法=2, 失败=true) }
ConvertMismatch() { return 守卫(读法=0, 句形=2, 写法=1, 失败=true) }
PlainSuffix() { return 守卫(读法=0, 句形=0, 写法=0, 失败=false) }
BareQuestion() { return 守卫(读法=2, 句形=3, 写法=0, 失败=false) }
