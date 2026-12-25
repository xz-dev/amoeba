from ./arithmetic.al import 加法
import ./extension.al as 实验

syntax 加法(符号="⊕", 原写法="+") {
	正算() { return 3 ⊕ 1 }

	syntax 加法(符号="⊕", 原写法="+"), 实验.差值(符号="⊕", 原写法="-") {
		改算() { return 3 ⊕ 1 }
	}

	复算() { return 3 ⊕ 1 }
}

原判() {
	if false { return 1 }
	return 0
}

language 实验.反向() {
	改判() {
		if false { return 1 }
		return 0
	}
}

复判() {
	if false { return 1 }
	return 0
}

对照() {
	return [正算(), 改算(), 复算(), 原判(), 改判(), 复判()]
}
