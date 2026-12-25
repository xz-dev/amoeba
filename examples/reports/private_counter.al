private 初值 = 0

private 下一次(当前) {
	return 当前 + 1
}

class 计数器() {
	private 次数 = 初值

	private 增加() {
		this.次数 = 下一次(当前=this.次数)
		return this.次数
	}

	取操作() {
		return this.增加
	}

	读数() {
		return this.次数
	}
}

private 自测() {
	return 下一次(当前=初值)
}
