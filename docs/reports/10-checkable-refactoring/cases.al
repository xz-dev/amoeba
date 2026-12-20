class 余额账(额度) {
	剩余 = 额度
	扣(量) {
		if this.剩余 ≥ 量 { this.剩余 = this.剩余 - 量 }
		return this.剩余
	}
}

class 用量账(额度) {
	已用 = 0
	消费(数量) {
		if 额度 ≥ this.已用 + 数量 { this.已用 = this.已用 + 数量 }
		return 额度 - this.已用
	}
}

class 留底账(额度) {
	剩余 = 额度
	扣(量) {
		if this.剩余 > 量 { this.剩余 = this.剩余 - 量 }
		return this.剩余
	}
}

class 审计账(额度) {
	剩余 = 额度
	扣(量) {
		回执 = 审计.记(量=量)
		if this.剩余 ≥ 量 { this.剩余 = this.剩余 - 量 }
		return this.剩余
	}
}

双账(额,量) {
	甲 = 余额账(额度=额)
	乙 = 用量账(额度=额)
	return [甲.扣(量=量),乙.消费(数量=0)]
}

同类(额,量) {
	甲 = 余额账(额度=额)
	乙 = 余额账(额度=额)
	return [甲.扣(量=量),乙.扣(量=0)]
}

同物(额,量) {
	甲 = 余额账(额度=额)
	乙 = 甲
	return [甲.扣(量=量),乙.扣(量=0)]
}

class 算余(总,已用) {
	读() {
		if 总 > 已用 { return 总 - 已用 }
		return 0
	}
}

class 截顶(可用,申请) {
	读() {
		if 可用 > 申请 { return 申请 }
		return 可用
	}
}

拆开的核准(总,已用,申请) {
	甲 = 算余(总=总,已用=已用)
	乙 = 截顶(可用=甲.读(),申请=申请)
	return 乙.读()
}

核准(总,已用,申请) {
	if 已用 ≥ 总 { return 0 }
	if 总 ≥ 已用 + 申请 { return 申请 }
	return 总 - 已用
}

漏项(金额) {
	if 金额 > 100 { return 1 }
	if 100 > 金额 { return 0 }
}

分段(金额) {
	if 金额 ≥ 100 { return 1 }
	if 金额 ≥ 200 { return 2 }
	return 0
}

简化(金额) {
	if 金额 ≥ 100 { return 1 }
	return 0
}

多问(金额) {
	if 审计.记(量=金额).超时 { return 0 }
	return 0
}

不问(金额) { return 0 }

超额(数,目标) {
	if 数 > 目标 { return 数 - 目标 }
	return 0
}

可用页(空闲,空闲标,非活跃,非活跃标) {
	return 超额(数=空闲,目标=空闲标) + 超额(数=非活跃,目标=非活跃标)
}

Linux选队(设备,核) {
	if 核 ≥ 设备 { return 设备 }
	return 核
}

FreeBSD选队(设备,核,上限) {
	请求 = 上限
	if 请求 > 设备 { 请求 = 设备 }
	if 请求 > 核 { 请求 = 核 }
	return 请求
}

OpenBSD选队(设备,核,向量) {
	if 向量 > 3 ∧ 核 > 1 {
		上限 = 向量 - 2
		if 上限 > 8 { 上限 = 8 }
		if 设备 > 上限 { return Linux选队(设备=上限,核=核) }
		return Linux选队(设备=设备,核=核)
	}
	return 1
}

输入批(旧长,批长) {
	if 旧长 > 10240 { return [旧长,批长,1] }
	if 旧长 > 6144 { return [旧长 + 批长,0,1] }
	return [旧长 + 批长,0,0]
}
