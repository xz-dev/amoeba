class 延后() {
	次数 = 0
	推进(量) {
		this.次数 = this.次数 + 1
		return 量
	}
	查看(值) {
		if this.次数 > 1 { return 值 + 1 }
		return 值
	}
}

class 共用计数() {
	计数 = 0
	甲(值) {
		this.计数 = this.计数 + 1
		return 值
	}
	乙(值) {
		this.计数 = this.计数 + 1
		return 值 + 1
	}
}

class 消费计数() {
	计数 = 0
	甲(值) {
		this.计数 = this.计数 + 1
		return 值
	}
	乙(值) {
		this.计数 = this.计数 + 1
		return 值 + 1
	}
	读取(值) {
		return this.计数
	}
}

保留(量) { return 量 }

特殊(数) {
	if 数 > 5 {
		if 7 > 数 { return 0 }
	}
	return 数
}

多一步(x,y) {
	return x + y + y
}

少一步(a,b) {
	return b + a
}

借位(宽,偏移) {
	return 宽 + 偏移
}

先选(左,右) {
	if 左 > 右 { return 左 }
	return 右
}

固定取前(甲,乙) { return 甲 }
