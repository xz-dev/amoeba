差值(符号, 原写法) {
	return {别名=[{符号, 原写法, 覆盖=true}]}
}

private 反过来(值) {
	return ¬值
}

反向() {
	return {条件=[反过来(值=false), 反过来(值=true)]}
}
