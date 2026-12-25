// 普通函数构造读法。只有 syntax 头才启用它。
数学(符号, 原写法) {
	return {缩进=true, 别名=[{符号, 原写法}]}
}

入口() { return 合计(a=3, b=1) }

syntax 数学(符号="⊕", 原写法="+") {
	合计(a,b):
		if a > 0:
			return a ⊕ b
		return b

	syntax 数学(符号="⊕", 原写法="-") {
		差(a,b):
			return a ⊕ b
	}

	再算(a,b):
		return a ⊕ b
}

对照() {
	return [入口(), 差(a=3, b=1), 再算(a=3, b=1)]
}
